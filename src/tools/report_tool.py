"""TOOL 7 – Report Generator (PDF + histórico de relatórios)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from src.analytics.aggregations import daily_series, monthly_series
from src.analytics.indicators import IndicatorResult
from src.agents.narrative import NarrativeSections
from src.data.database import CaseFilter
from src.data.validation import QualityReport
from src.reports.charts import daily_cases_chart, monthly_cases_chart, save_png
from src.reports.pdf_generator import NewsRef, PdfReportGenerator, ReportData
from src.tools.context import ToolContext
from src.tools.news_tool import NewsItem

METHODOLOGY_NOTES = [
    "Contagem temporal pela data de primeiros sintomas (DT_SIN_PRI), padrão da vigilância de SRAG.",
    "Data de referência = data de corte da base (maior DT_DIGITA), e não a data de hoje.",
    "Janela de consolidação: os últimos {delay} dias antes do corte são exibidos, mas excluídos das comparações.",
    "Taxa de aumento: ((casos atuais − anteriores) / anteriores) × 100, com janelas de mesma duração; "
    "período anterior com zero casos → variação indefinida (não é infinito).",
    "Proporção de óbitos: EVOLUCAO = 2 / EVOLUCAO ∈ {{1,2,3}}; casos sem desfecho NÃO são tratados como sobreviventes.",
    "Ocupação de UTI e cobertura vacinal exigem fontes oficiais externas (capacidade de leitos; SI-PNI + população); "
    "sem elas, os indicadores são apresentados como indisponíveis.",
    "Todos os valores numéricos são calculados por funções Python determinísticas e testadas; o LLM apenas redige a interpretação.",
    "Contagens de recortes com menos de {min_cell} casos são suprimidas (minimização de dados – LGPD).",
]

BASE_LIMITATIONS = [
    "A base contém apenas casos de SRAG hospitalizados notificados ao SIVEP-Gripe (não inclui síndrome gripal leve).",
    "A base é preliminar: registros podem ser atualizados, reclassificados ou encerrados em versões posteriores.",
    "A cobertura temporal do arquivo é inferior a 12 meses; meses sem cobertura são indicados no gráfico mensal.",
    "Notícias são contexto complementar e não substituem os dados oficiais; correlação temporal não implica causalidade.",
]


def generate_pdf_report(
    ctx: ToolContext,
    *,
    execution_id: str,
    case_filter: CaseFilter,
    indicators: list[IndicatorResult],
    auxiliary: list[IndicatorResult],
    narrative: NarrativeSections,
    narrative_origin: str,
    news: list[NewsItem],
    news_period_note: str,
    quality: QualityReport | None,
) -> Path:
    """Gera o PDF com conteúdo já validado e registra no histórico."""
    s = ctx.settings
    repo = ctx.repo
    cut = repo.data_cut_date()
    daily = repo.daily_counts(case_filter.model_copy(update={"start": None, "end": None}))
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%d_%H%M%S")
    out_dir = s.resolve(s.reports_dir)
    charts_dir = out_dir / "charts"
    daily_png = save_png(daily_cases_chart(daily_series(daily, cut, 30, s.reporting_delay_days)),
                         charts_dir / f"daily_{stamp}_{execution_id}.png")
    monthly_png = save_png(monthly_cases_chart(monthly_series(daily, cut, 12, s.reporting_delay_days)),
                           charts_dir / f"monthly_{stamp}_{execution_id}.png")
    version = repo.data_version()
    data = ReportData(
        generated_at=now, execution_id=execution_id,
        data_version={k: str(v) for k, v in version.items()},
        scope=case_filter.describe(),
        executive_summary=narrative.executive_summary or "—",
        situation=narrative.situation or "—",
        interpretation="\n\n".join(x for x in (narrative.interpretation, narrative.news_context) if x) or "—",
        narrative_origin=narrative_origin,
        indicators=indicators, auxiliary_indicators=auxiliary,
        daily_chart_png=daily_png, monthly_chart_png=monthly_png,
        news=[NewsRef(title=n.title, url=n.url, source_name=n.source_name, source_type=n.source_type,
                      published_at=n.published_at.isoformat() if n.published_at else "",
                      retrieved_at=n.retrieved_at.isoformat()) for n in news],
        news_period_note=news_period_note,
        limitations=BASE_LIMITATIONS,
        methodology=[m.format(delay=s.reporting_delay_days, min_cell=s.min_cell_size) for m in METHODOLOGY_NOTES],
        quality_issues=[i.message for i in quality.issues] if quality else [],
    )
    path = PdfReportGenerator().generate(data, out_dir / f"relatorio_srag_{stamp}_{execution_id}.pdf")
    with (out_dir / "index.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "file": path.name, "generated_at": now.isoformat(), "execution_id": execution_id,
            "data_version": version.get("data_version"), "data_cut_date": str(version.get("data_cut_date")),
            "scope": case_filter.describe(), "narrative_origin": narrative_origin,
        }, ensure_ascii=False) + "\n")
    return path


def report_history(ctx: ToolContext) -> list[dict]:
    """Histórico de relatórios gerados (mais recentes primeiro)."""
    index = ctx.settings.resolve(ctx.settings.reports_dir) / "index.jsonl"
    if not index.exists():
        return []
    rows = [json.loads(line) for line in index.read_text(encoding="utf-8").splitlines() if line.strip()]
    return list(reversed(rows))
