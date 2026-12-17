"""Health Intelligence Orchestrator – nós do grafo LangGraph.

Decisão arquitetural: a INTERPRETAÇÃO da intenção e a SELEÇÃO de ferramentas
são determinísticas (regras auditáveis e testáveis). Assim, nenhuma ferramenta
pode ser acionada por instrução injetada em texto externo, e todo cálculo é
feito por funções Python. O LLM atua somente na redação das explicações, a
partir de um contexto já validado, e sua saída passa por guardrails.
"""

from __future__ import annotations

import re
import time
import unicodedata
import uuid
from datetime import date, timedelta

from src.agents.llm import get_chat_model
from src.agents.narrative import NarrativeSections, deterministic_narrative, llm_narrative
from src.agents.state import AgentState, Intent
from src.analytics.indicators import IndicatorResult
from src.data.database import CaseFilter
from src.data.external import UF_IBGE
from src.data.validation import QualityReport
from src.governance.audit import AuditLogger, AuditRecord, ToolCall
from src.governance.guardrails import (
    OUT_OF_SCOPE_MESSAGES,
    check_llm_output,
    check_user_input,
    numbers_from_context,
)
from src.governance.monitoring import get_logger
from src.tools import report_tool
from src.tools.context import ToolContext
from src.tools.news_tool import NewsItem, NewsSearchResult
from src.tools.registry import ALLOWED_TOOLS, build_tools

log = get_logger(__name__)

MANDATORY_KEYS = ["growth_7d", "growth_30d", "case_fatality", "icu_occupancy", "vaccination_coverage"]

TOPIC_RULES: dict[str, str] = {
    "growth": r"aument|cresc|evolu|variac|tendenc|compar|subi|caiu|queda|reduc|mes anterior|semana anterior",
    "mortality": r"obito|mort|letal|falec",
    "icu": r"\buti\b|leito|ocupac|terapia intensiva",
    "vaccination": r"vacin|imuniz|cobertura vacinal",
    "news": r"noticia|imprensa|contextualiz|reportage|manchete",
    "report": r"relatorio|\breport\b|\bpdf\b",
    "quality": r"qualidade|confiab|limitac|atraso|consolidad|completude",
    "methodology": r"metodolog|como (e|foi|sao|foram) calculad|definic|o que significa|dicionario|formula",
    "summary": r"situac|panorama|cenario|resumo|visao geral|casos|como esta",
}
DOMAIN_TERMS = r"srag|sindrome respirat|influenza|gripe|covid|vsr|sincicial|respirat|epidemiolog|casos|" \
               r"hospitaliz|internac|datasus|sivep|surto|virus|obito|uti|vacin|indicador|noticia|relatorio"

UF_NAMES = {
    "acre": "AC", "alagoas": "AL", "amapa": "AP", "amazonas": "AM", "bahia": "BA", "ceara": "CE",
    "distrito federal": "DF", "espirito santo": "ES", "goias": "GO", "maranhao": "MA", "mato grosso do sul": "MS",
    "mato grosso": "MT", "minas gerais": "MG", "para": "PA", "paraiba": "PB", "parana": "PR", "pernambuco": "PE",
    "piaui": "PI", "rio de janeiro": "RJ", "rio grande do norte": "RN", "rio grande do sul": "RS", "rondonia": "RO",
    "roraima": "RR", "santa catarina": "SC", "sao paulo": "SP", "sergipe": "SE", "tocantins": "TO",
}


def fold(text: str) -> str:
    """Minúsculas sem acentos."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def interpret_intent(question: str, ui_filters: dict | None = None) -> Intent:
    """Interpreta a pergunta com regras determinísticas e auditáveis."""
    q = fold(question)
    topics = [t for t, pat in TOPIC_RULES.items() if re.search(pat, q)]
    in_scope = bool(re.search(DOMAIN_TERMS, q)) or bool(topics)
    if "report" in topics:
        topics = sorted(set(topics) | {"summary", "growth", "mortality", "icu", "vaccination", "news", "quality"})
    if not topics and in_scope:
        topics = ["summary"]
    if "summary" in topics:
        topics = sorted(set(topics) | {"growth", "mortality", "icu", "vaccination"})
    windows: list[int] = []
    if re.search(r"\b7 dias\b|semana", q):
        windows.append(7)
    if re.search(r"\b30 dias\b|\bmes\b|mensal|ultimo mes", q):
        windows.append(30)
    filters: dict = {}
    m = re.search(r"\b(?:em|no|na|de|do|da|uf|estado)\s+(" + "|".join(UF_IBGE) + r")\b", question)
    if m:
        filters["uf"] = m.group(1)
    else:
        for name in sorted(UF_NAMES, key=len, reverse=True):
            if re.search(rf"\b{name}\b", q):
                filters["uf"] = UF_NAMES[name]
                break
    if re.search(r"\bmulheres\b|sexo feminino", q):
        filters["sexo"] = "Feminino"
    elif re.search(r"\bhomens\b|sexo masculino", q):
        filters["sexo"] = "Masculino"
    m = re.search(r"(<1 ano|\d{1,2}-\d{1,2} anos|80\+ anos)", q)
    if m:
        filters["faixa_etaria"] = m.group(1)
    filters.update({k: v for k, v in (ui_filters or {}).items() if v not in (None, "")})
    news_period = "ambos" if re.search(r"recente|atual|hoje|ultimas noticias", q) else "base"
    return Intent(topics=topics, windows=sorted(set(windows)) or [7, 30], filters=filters,
                  in_scope=in_scope, news_period=news_period)


class HealthIntelligenceOrchestrator:
    """Implementa os nós do grafo e mantém as dependências."""

    def __init__(self, ctx: ToolContext | None = None, model=None, use_llm: bool = True) -> None:
        self.ctx = ctx or ToolContext()
        self.settings = self.ctx.settings
        self.tools = build_tools(self.ctx)
        self.model = model if model is not None else (get_chat_model(self.settings) if use_llm else None)
        self.auditor = AuditLogger(self.settings.resolve(self.settings.audit_dir))

    # ------------------------------------------------------------ helpers
    def _call_tool(self, name: str, args: dict) -> tuple[object, dict]:
        """Executa uma ferramenta autorizada, medindo tempo e capturando erros."""
        if name not in ALLOWED_TOOLS:
            raise PermissionError(f"Ferramenta não autorizada: {name}")
        start = time.perf_counter()
        try:
            result = self.tools[name].invoke(args)
            call = ToolCall(name=name, args=_jsonable(args), elapsed_ms=_ms(start))
        except Exception as exc:  # erro registrado e devolvido ao fluxo
            log.exception("tool_failed", extra={"tool": name})
            return None, ToolCall(name=name, args=_jsonable(args), status="error", elapsed_ms=_ms(start),
                                  error=f"{type(exc).__name__}: {exc}").model_dump()
        return result, call.model_dump()

    @staticmethod
    def _step(state: AgentState, node: str) -> dict:
        return {"nodes": [node], "steps": state.get("steps", 0) + 1}

    def _filter_args(self, state: AgentState) -> dict:
        return dict(state.get("intent", {}).get("filters", {}))

    # -------------------------------------------------------------- nodes
    def node_input_guardrails(self, state: AgentState) -> dict:
        """1. Valida a entrada do usuário."""
        res = check_user_input(state["question"], self.settings.max_question_chars)
        update = self._step(state, "input_guardrails")
        update["violations"] = [v.model_dump() | {"stage": "input"} for v in res.violations]
        update["sanitized_question"] = (res.sanitized_text or "")[: self.settings.max_question_chars]
        if not res.allowed:
            update["status"] = "blocked"
            update["evidence_sufficient"] = False
            update["answer"] = "**Solicitação não processada.**\n\n" + "\n".join(
                f"- {v.detail}" for v in res.violations if v.severity == "block")
        return update

    def node_interpret(self, state: AgentState) -> dict:
        """2–3. Interpreta a intenção e identifica os indicadores necessários."""
        update = self._step(state, "interpret_intent")
        intent = interpret_intent(state["sanitized_question"], state.get("ui_filters"))
        try:
            CaseFilter(**intent.filters)
        except ValueError as exc:
            update["errors"] = [f"Filtro inválido descartado: {exc}"]
            intent.filters = {}
        update["intent"] = intent.model_dump()
        if not intent.in_scope:
            update["status"] = "out_of_scope"
            update["evidence_sufficient"] = False
            update["answer"] = ("A pergunta está fora do escopo desta ferramenta, dedicada ao monitoramento de "
                                "SRAG e doenças respiratórias com base no SIVEP-Gripe. Exemplos: evolução de casos, "
                                "proporção de óbitos, notícias de contexto ou geração de relatório.")
        return update

    def node_compute(self, state: AgentState) -> dict:
        """4–5. Consulta o banco e executa os cálculos determinísticos."""
        update = self._step(state, "compute_indicators")
        topics = set(state["intent"]["topics"])
        fargs = self._filter_args(state)
        calls, errors, indicators, aux = [], [], [], []
        summary, call = self._call_tool("data_analytics", fargs)
        calls.append(call)
        if summary is None:
            errors.append("Falha ao consultar o banco de dados.")
        wanted = {"growth": "growth" in topics, "mortality": "mortality" in topics,
                  "icu": "icu" in topics, "vaccination": "vaccination" in topics}
        if wanted["growth"]:
            for w in state["intent"]["windows"]:
                res, call = self._call_tool("case_growth_calculator", fargs | {"window_days": w})
                calls.append(call)
                if res:
                    indicators.append(res)
        for flag, tool in (("mortality", "mortality_rate_calculator"), ("icu", "icu_occupancy_calculator"),
                           ("vaccination", "vaccination_coverage_calculator")):
            if wanted[flag]:
                res, call = self._call_tool(tool, fargs)
                calls.append(call)
                for r in res or []:
                    (indicators if r["key"] in MANDATORY_KEYS else aux).append(r)
        quality, call = self._call_tool("data_quality_validator", fargs)
        calls.append(call)
        update.update(summary=summary or {}, indicators=indicators, auxiliary_indicators=aux,
                      quality=quality or {}, tool_calls=calls, errors=errors)
        return update

    def node_news(self, state: AgentState) -> dict:
        """6–7. Pesquisa notícias reais e valida as fontes."""
        update = self._step(state, "research_news")
        intent = state["intent"]
        topics = set(intent["topics"])
        if not topics & {"news", "report", "summary"}:
            update["news"] = {"items": [], "skipped": True}
            return update
        cut = date.fromisoformat(state["summary"]["data_corte"]) if state.get("summary") else date.today()
        searches = [("base", cut - timedelta(days=45), cut + timedelta(days=7))]
        if intent["news_period"] in ("recente", "ambos"):
            today = date.today()
            searches.append(("recente", today - timedelta(days=self.settings.news_lookback_days), today))
        items, calls, errors, note = [], [], [], []
        for label, start, end in searches:
            res, call = self._call_tool("news_research", {"start": start, "end": end})
            calls.append(call)
            if res is None:
                errors.append(f"Pesquisa de notícias ({label}) indisponível.")
                continue
            result = NewsSearchResult(**res)
            errors.extend(result.errors)
            for it in result.items:
                if it.url.startswith(("http://", "https://")):
                    items.append(it.model_dump(mode="json") | {"periodo_busca": label})
            note.append(f"{label}: publicadas entre {start:%d/%m/%Y} e {end:%d/%m/%Y} "
                        f"({len(result.items)} itens; {result.blocked_items} bloqueados por guardrail)")
        # Validação de fontes: remove duplicatas por URL e limita a quantidade.
        seen, valid = set(), []
        for it in items:
            if it["url"] not in seen:
                seen.add(it["url"])
                valid.append(it)
        cap = self.settings.news_max_items
        recent = [it for it in valid if it["periodo_busca"] == "recente"]
        base = [it for it in valid if it["periodo_busca"] != "recente"]
        if recent and base:  # reserva espaço para os dois períodos de busca
            n_recent = min(len(recent), cap // 2)
            valid = base[: cap - n_recent] + recent[:n_recent]
        else:
            valid = valid[:cap]
        try:
            self.ctx.knowledge.index_news([NewsItem(**{k: v for k, v in it.items() if k != "periodo_busca"})
                                           for it in valid])
        except Exception as exc:
            errors.append(f"Indexação RAG das notícias falhou: {type(exc).__name__}")
        update.update(news={"items": valid, "note": "; ".join(note)}, tool_calls=calls, errors=errors)
        return update

    def node_retrieve(self, state: AgentState) -> dict:
        """RAG – recupera documentação e notícias relevantes."""
        update = self._step(state, "retrieve_context")
        kinds = ["documentacao_oficial", "metodologia"]
        if set(state["intent"]["topics"]) & {"news", "report", "summary"}:
            kinds += ["noticia_oficial", "noticia_imprensa"]
        res, call = self._call_tool("knowledge_retrieval", {"question": state["sanitized_question"], "k": 6})
        chunks = [c for c in (res or []) if c["document"]["source_kind"] in kinds]
        update.update(rag_chunks=chunks, tool_calls=[call])
        if res is None:
            update["errors"] = ["Recuperação semântica (RAG) indisponível."]
        return update

    def node_validate(self, state: AgentState) -> dict:
        """8–9. Verifica consistência/disponibilidade e consolida o contexto validado."""
        update = self._step(state, "validate_consistency")
        problems: list[str] = []
        for ind in state.get("indicators", []) + state.get("auxiliary_indicators", []):
            if ind["status"] == "disponivel":
                if ind["value"] is None:
                    problems.append(f"{ind['key']}: status disponível sem valor")
                if ind["unit"] == "%" and not ind["key"].startswith("growth") and not (0 <= ind["value"] <= 100):
                    problems.append(f"{ind['key']}: proporção fora de [0,100]")
                if (ind["numerator"] is not None and ind["denominator"] and not ind["key"].startswith("growth")
                        and ind["unit"] == "%" and ind["numerator"] > ind["denominator"]):
                    problems.append(f"{ind['key']}: numerador maior que denominador")
        topics = set(state["intent"]["topics"])
        inds = state.get("indicators", [])
        requested = [i for i in inds if
                     (i["key"].startswith("growth") and "growth" in topics)
                     or (i["key"] == "case_fatality" and "mortality" in topics)
                     or (i["key"] == "icu_occupancy" and "icu" in topics)
                     or (i["key"] == "vaccination_coverage" and "vaccination" in topics)]
        summary = state.get("summary") or {}
        evidence = bool(summary) and (summary.get("total_casos") or 0) > 0 and not problems
        if requested and all(i["status"] != "disponivel" for i in requested):
            only_unavailable = topics & {"icu", "vaccination"} and not topics & {"growth", "mortality", "summary"}
            if only_unavailable:
                evidence = False
        quality = state.get("quality") or {}
        cut = summary.get("data_corte")
        context = {
            "pergunta": state["sanitized_question"],
            "hoje": date.today().isoformat(),
            "data_corte": _br(cut),
            "consolidado_ate": _br(summary.get("consolidado_ate")),
            "dias_desde_corte": quality.get("days_since_cut"),
            "recorte": summary.get("recorte"),
            "resumo": {k: summary.get(k) for k in ("total_casos", "casos_ultimos_30_dias_consolidados",
                                                   "obitos_srag_registrados")} | {
                "tendencia": summary.get("tendencia_media_movel")},
            "serie_mensal": [{"mes": m["rotulo"], "casos": m["casos"], "status": m["status"],
                              "variacao_pct": m["variacao_mensal_pct"]}
                             for m in summary.get("serie_mensal_12m", []) if m["status"] != "sem_cobertura"],
            "indicadores": [_ind_ctx(i) for i in state.get("indicators", []) + state.get("auxiliary_indicators", [])],
            "qualidade": [i["message"] for i in quality.get("issues", [])],
            "noticias_pesquisadas": not (state.get("news") or {}).get("skipped", False),
            "noticias": [{"id": f"N{n + 1}", "titulo": it["title"], "fonte": it["source_name"],
                          "tipo": it["source_type"], "publicado_em": _br(it.get("published_at")) if it.get("published_at") else "",
                          "periodo_busca": it.get("periodo_busca"), "resumo": it.get("summary", "")[:300]}
                         for n, it in enumerate((state.get("news") or {}).get("items", [])[:12])],
            "documentos": [{"id": f"D{n + 1}", "titulo": c["document"]["title"],
                            "tipo": c["document"]["source_kind"], "trecho": c["document"]["text"][:600]}
                           for n, c in enumerate(c for c in state.get("rag_chunks", [])
                                                 if not c["document"]["source_kind"].startswith("noticia"))],
        }
        update.update(consistency={"problems": problems, "requested_indicators": [i["key"] for i in requested]},
                      evidence_sufficient=evidence, context=context)
        if problems:
            update["errors"] = [f"Inconsistência: {p}" for p in problems]
        return update

    def node_explain(self, state: AgentState) -> dict:
        """10–11. Envia o contexto validado ao LLM (ou narrador determinístico)."""
        update = self._step(state, "generate_explanation")
        ctx = state["context"]
        if self.model is not None:
            try:
                narrative = llm_narrative(self.model, ctx, state["sanitized_question"])
                origin = f"LLM ({self.settings.llm_provider}/{self.settings.effective_llm_model})"
                update.update(narrative=narrative.model_dump(), narrative_origin=origin)
                return update
            except Exception as exc:
                log.exception("llm_failed")
                update["errors"] = [f"LLM indisponível ({type(exc).__name__}); usado narrador determinístico."]
        update.update(narrative=deterministic_narrative(ctx).model_dump(),
                      narrative_origin="Narrador determinístico (sem LLM)")
        return update

    def node_output_guardrails(self, state: AgentState) -> dict:
        """12. Valida a resposta antes da apresentação."""
        update = self._step(state, "output_guardrails")
        narrative = NarrativeSections(**state["narrative"])
        allowed_numbers = numbers_from_context(state["context"])
        allowed_urls = {it["url"] for it in (state.get("news") or {}).get("items", [])}
        res = check_llm_output(narrative.full_text(), allowed_numbers, allowed_urls)
        violations = [v.model_dump() | {"stage": "output", "origin": state["narrative_origin"]}
                      for v in res.violations]
        update["violations"] = violations
        if not res.allowed and state["narrative_origin"].startswith("LLM"):
            update["narrative"] = deterministic_narrative(state["context"]).model_dump()
            update["narrative_origin"] = "Narrador determinístico (resposta do LLM reprovada nos guardrails)"
        return update

    def node_report(self, state: AgentState) -> dict:
        """13. Produz o relatório PDF (quando solicitado)."""
        update = self._step(state, "build_report")
        start = time.perf_counter()
        try:
            news_items = [NewsItem(**{k: v for k, v in it.items() if k != "periodo_busca"})
                          for it in (state.get("news") or {}).get("items", [])]
            path = report_tool.generate_pdf_report(
                self.ctx, execution_id=state["execution_id"],
                case_filter=CaseFilter(**self._filter_args(state)),
                indicators=[IndicatorResult(**i) for i in state.get("indicators", [])],
                auxiliary=[IndicatorResult(**i) for i in state.get("auxiliary_indicators", [])],
                narrative=NarrativeSections(**state["narrative"]),
                narrative_origin=state["narrative_origin"], news=news_items,
                news_period_note=("Notícias pesquisadas por data de publicação – "
                                  + (state.get("news") or {}).get("note", "")),
                quality=QualityReport(**state["quality"]) if state.get("quality") else None,
            )
            update["report_path"] = str(path)
            update["tool_calls"] = [ToolCall(name="report_generator", args={"execution_id": state["execution_id"]},
                                             elapsed_ms=_ms(start)).model_dump()]
        except Exception as exc:
            log.exception("report_failed")
            update["errors"] = [f"Falha ao gerar relatório: {type(exc).__name__}: {exc}"]
            update["tool_calls"] = [ToolCall(name="report_generator", status="error", elapsed_ms=_ms(start),
                                             error=str(exc)).model_dump()]
        return update

    def node_finalize(self, state: AgentState) -> dict:
        """14. Compõe a resposta final e registra a execução para auditoria."""
        update: dict = {"nodes": ["finalize_audit"]}
        status = state.get("status") or "completed"
        if state.get("steps", 0) > self.settings.agent_max_steps:
            status = "aborted_max_steps"
        elif time.time() - state["started_at"] > self.settings.agent_timeout_seconds:
            status = "aborted_timeout"
        answer = state.get("answer")
        if not answer:
            if state.get("narrative"):
                answer = NarrativeSections(**state["narrative"]).to_markdown()
                if not state.get("evidence_sufficient", True):
                    answer = ("> **Evidências insuficientes:** os dados necessários para responder plenamente "
                              "não estão disponíveis; veja os indicadores marcados como indisponíveis.\n\n" + answer)
                answer += f"\n\n_Origem do texto interpretativo: {state.get('narrative_origin')}._"
            else:
                answer = "Não foi possível concluir a análise. Consulte os erros registrados na auditoria."
                status = "failed" if status == "completed" else status
        update.update(answer=answer, status=status)
        try:
            version = self.ctx.repo.data_version().get("data_version") if status not in ("blocked",) else None
        except Exception:
            version = None
        record = AuditRecord(
            execution_id=state["execution_id"], request=state.get("sanitized_question") or state["question"][:300],
            intent=state.get("intent", {}), nodes_executed=state.get("nodes", []) + ["finalize_audit"],
            tools_used=[ToolCall(**c) for c in state.get("tool_calls", [])],
            queries=[q.model_dump() for q in self.ctx.repo.query_log[-60:]] if "repo" in self.ctx.__dict__ else [],
            indicators=[{k: i.get(k) for k in ("key", "status", "value", "unit", "numerator", "denominator",
                                                "formula", "period_start", "period_end", "source")}
                        for i in state.get("indicators", []) + state.get("auxiliary_indicators", [])],
            sources=[{"name": it["source_name"], "url": it["url"], "type": it["source_type"],
                      "published_at": it.get("published_at")} for it in (state.get("news") or {}).get("items", [])]
            + [{"name": c["document"]["source_name"], "url": c["document"]["url"], "type": c["document"]["source_kind"]}
               for c in state.get("rag_chunks", [])],
            validation={"consistency": state.get("consistency", {}),
                        "quality_issues": [i["code"] for i in (state.get("quality") or {}).get("issues", [])]},
            guardrail_violations=state.get("violations", []),
            llm={"provider": self.settings.llm_provider if self.model else "none",
                 "model": self.settings.effective_llm_model if self.model else "deterministic-template",
                 "narrative_origin": state.get("narrative_origin")},
            data_version=version, evidence_sufficient=state.get("evidence_sufficient", True),
            report_path=state.get("report_path"),
            elapsed_ms=round((time.time() - state["started_at"]) * 1000, 1),
            errors=state.get("errors", []), status=status,
        )
        self.auditor.write(record)
        return update

    # -------------------------------------------------------------- routing
    def should_continue(self, state: AgentState) -> bool:
        """Condição de parada: bloqueio, fora de escopo, limite de passos ou de tempo."""
        if state.get("status") in ("blocked", "out_of_scope"):
            return False
        if state.get("steps", 0) >= self.settings.agent_max_steps:
            return False
        return time.time() - state["started_at"] <= self.settings.agent_timeout_seconds


def new_state(question: str, ui_filters: dict | None = None) -> AgentState:
    """Estado inicial de uma execução."""
    return AgentState(execution_id=uuid.uuid4().hex[:12], started_at=time.time(), question=question,
                      ui_filters=ui_filters or {}, steps=0, nodes=[], tool_calls=[], violations=[], errors=[])


def _br(d: object) -> str:
    """Converte data ISO (str/date) para dd/mm/aaaa."""
    if not d:
        return "…"
    try:
        return date.fromisoformat(str(d)[:10]).strftime("%d/%m/%Y")
    except ValueError:
        return str(d)


def _ind_ctx(i: dict) -> dict:
    period = f"{_br(i.get('period_start'))} a {_br(i.get('period_end'))}"
    if i.get("comparison_start"):
        period += f"; comparado a {_br(i['comparison_start'])} a {_br(i['comparison_end'])}"
    return {"chave": i["key"], "nome": i["name"], "status": i["status"], "valor": i["value"], "unidade": i["unit"],
            "numerador": i["numerator"], "denominador": i["denominator"], "formula": i["formula"],
            "periodo": period, "fonte": i["source"], "notas": i["notes"], "extras": i.get("extras", {})}


def _jsonable(d: dict) -> dict:
    return {k: (v.isoformat() if isinstance(v, date) else v) for k, v in d.items()}


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


__all__ = ["HealthIntelligenceOrchestrator", "interpret_intent", "new_state", "OUT_OF_SCOPE_MESSAGES"]
