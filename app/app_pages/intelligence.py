"""Página: Central de inteligência (perguntas em linguagem natural ao agente)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import ui_shared as ui

EXAMPLES = [
    "Como está a evolução dos casos de SRAG nos últimos 30 dias?",
    "Houve aumento de casos em relação ao mês anterior?",
    "Qual é a proporção de óbitos entre os casos com desfecho conhecido?",
    "Quais notícias recentes ajudam a contextualizar o cenário epidemiológico?",
    "Gere um relatório epidemiológico atualizado.",
]

NODE_LABELS = {
    "input_guardrails": "Guardrails de entrada", "interpret_intent": "Interpretação da intenção",
    "compute_indicators": "Consulta ao banco e cálculo dos indicadores", "research_news": "Pesquisa de notícias",
    "retrieve_context": "Recuperação semântica (RAG)", "validate_consistency": "Validação de consistência",
    "generate_explanation": "Geração da explicação", "output_guardrails": "Guardrails de saída",
    "build_report": "Geração do relatório PDF", "finalize_audit": "Registro de auditoria",
}


def render_result(state: dict) -> None:
    """Exibe a resposta do agente separando dados, fontes e interpretação."""
    with st.status(f"Execução {state['execution_id']} – {len(state.get('nodes', []))} etapas", type="compact",
                   state="complete" if state["status"] == "completed" else "error"):
        for node in state.get("nodes", []):
            calls = [c for c in state.get("tool_calls", []) if _node_of(c["name"]) == node]
            with st.status(NODE_LABELS.get(node, node), type="step", state="complete"):
                for c in calls:
                    st.caption(f"`{c['name']}` – {c['status']} – {c['elapsed_ms']} ms")
    st.markdown(state["answer"])
    if state.get("violations"):
        st.warning("\n".join(f"- `{v['rule']}`: {v['detail']}" for v in state["violations"]),
                   title="Guardrails acionados", icon=":material/gpp_maybe:")
    inds = state.get("indicators", []) + state.get("auxiliary_indicators", [])
    if inds:
        with st.expander("Indicadores relacionados (dados quantitativos – DATASUS/IBGE)", icon=":material/analytics:"):
            st.dataframe(pd.DataFrame([{
                "Indicador": i["name"], "Valor": i["value"], "Unidade": i["unit"], "Situação": i["status"],
                "Numerador": i["numerator"], "Denominador": i["denominator"], "Fonte": i["source"],
            } for i in inds]), hide_index=True, alt="Indicadores calculados nesta execução")
    news = (state.get("news") or {}).get("items", [])
    if news:
        with st.expander(f"Notícias consultadas ({len(news)})", icon=":material/newspaper:"):
            for kind, title in (("oficial", "Fontes oficiais"), ("imprensa", "Imprensa")):
                items = [n for n in news if n["source_type"] == kind]
                if items:
                    st.markdown(f"**{title}**")
                    for n in items:
                        pub = (n.get("published_at") or "")[:10] or "data n/d"
                        st.markdown(f"- [{n['title']}]({n['url']}) — {n['source_name']} · publicado {pub} · "
                                    f"busca: {n.get('periodo_busca', '')}")
    chunks = state.get("rag_chunks", [])
    if chunks:
        with st.expander(f"Documentos recuperados pelo RAG ({len(chunks)})", icon=":material/library_books:"):
            for c in chunks:
                d = c["document"]
                st.markdown(f"**{d['title']}** · {d['source_kind']} · similaridade {c['score']:.2f}")
                st.caption(d["text"][:400] + "…")
    if state.get("report_path"):
        with open(state["report_path"], "rb") as fh:
            st.download_button("Baixar relatório PDF", fh.read(), file_name=state["report_path"].split("\\")[-1].split("/")[-1],
                               mime="application/pdf", icon=":material/download:", key=f"dl_{state['execution_id']}")


def _node_of(tool: str) -> str:
    return {"data_analytics": "compute_indicators", "case_growth_calculator": "compute_indicators",
            "mortality_rate_calculator": "compute_indicators", "icu_occupancy_calculator": "compute_indicators",
            "vaccination_coverage_calculator": "compute_indicators", "data_quality_validator": "compute_indicators",
            "news_research": "research_news", "knowledge_retrieval": "retrieve_context",
            "report_generator": "build_report"}.get(tool, "")


settings = ui.get_context().settings
llm_label = (f"{settings.llm_provider}/{settings.effective_llm_model}" if settings.llm_enabled
             else "nenhum (narrador determinístico)")
st.caption(f"LLM configurado: **{llm_label}** • Os números são sempre calculados por funções determinísticas; "
           "o LLM apenas redige a interpretação. Filtros da barra lateral são aplicados às perguntas.")

choice = st.pills("Exemplos de perguntas", EXAMPLES, key="example_pick")

for msg in st.session_state.chat:
    with st.chat_message(msg["role"], avatar=":material/person:" if msg["role"] == "user" else ":material/monitor_heart:"):
        if msg["role"] == "user":
            st.markdown(msg["content"])
        else:
            render_result(msg["state"])

prompt = st.chat_input("Pergunte sobre a situação epidemiológica de SRAG…", max_chars=settings.max_question_chars)
question = prompt or choice
if question and st.session_state.get("last_question") != question:
    st.session_state.last_question = question
    st.session_state.chat.append({"role": "user", "content": question})
    with st.chat_message("user", avatar=":material/person:"):
        st.markdown(question)
    with st.chat_message("assistant", avatar=":material/monitor_heart:"):
        with st.spinner("Consultando dados, notícias e documentação…"):
            state = ui.get_agent().ask(question, ui.current_filters())
        state = {k: v for k, v in state.items() if k != "context"}
        render_result(state)
    st.session_state.chat.append({"role": "assistant", "state": state})
