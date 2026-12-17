"""TOOL 1 – Data Analytics Tool (consultas epidemiológicas autorizadas)."""

from __future__ import annotations

from datetime import date, timedelta

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from src.analytics.aggregations import daily_series, monthly_series, trend_label
from src.data.database import CaseFilter
from src.tools.context import ToolContext


class FilterArgs(BaseModel):
    """Argumentos de filtro aceitos pelas ferramentas (validados)."""

    uf: str | None = Field(default=None, description="Sigla da UF de residência (ex.: SP)")
    cod_municipio: str | None = Field(default=None, description="Código IBGE (6 dígitos) do município")
    faixa_etaria: str | None = Field(default=None, description="Faixa etária padronizada (ex.: '60-79 anos')")
    sexo: str | None = Field(default=None, description="Masculino, Feminino ou Ignorado")
    start: date | None = Field(default=None, description="Data inicial (primeiros sintomas)")
    end: date | None = Field(default=None, description="Data final (primeiros sintomas)")

    def to_filter(self) -> CaseFilter:
        """Converte para o filtro validado do repositório."""
        return CaseFilter(**self.model_dump())


def epidemiological_summary(ctx: ToolContext, args: FilterArgs) -> dict:
    """Resumo epidemiológico do recorte (totais, séries e distribuições).

    Aplica a regra de célula mínima (``MIN_CELL_SIZE``) quando há recorte
    demográfico fino, suprimindo contagens pequenas (LGPD).
    """
    s = ctx.settings
    f = args.to_filter()
    repo = ctx.repo
    cut = repo.data_cut_date()
    daily = repo.daily_counts(f)
    total = int(daily["casos"].sum()) if not daily.empty else 0
    ds = daily_series(daily, cut, 30, s.reporting_delay_days)
    ms = monthly_series(daily, cut, 12, s.reporting_delay_days)
    cons_end = cut - timedelta(days=s.reporting_delay_days)
    recent_consolidated = int(ds[(ds["status"] == "consolidado")]["casos"].sum())
    outcomes = repo.outcome_counts(f)
    suppressed = f.is_demographic_subset() and total < s.min_cell_size
    result = {
        "recorte": f.describe(),
        "data_corte": cut.isoformat(),
        "consolidado_ate": cons_end.isoformat(),
        "total_casos": None if suppressed else total,
        "casos_ultimos_30_dias_consolidados": None if suppressed else recent_consolidated,
        "obitos_srag_registrados": None if suppressed else outcomes["obitos_srag"],
        "tendencia_media_movel": trend_label(ds),
        "serie_diaria_30d": ds.assign(data=ds["data"].dt.date.astype(str)).to_dict("records"),
        "serie_mensal_12m": ms.to_dict("records"),
        "classificacao_final": repo.classification_breakdown(f).to_dict("records"),
        "faixa_etaria": repo.age_breakdown(f).to_dict("records"),
        "supressao_lgpd": suppressed,
    }
    if suppressed:
        result["serie_diaria_30d"] = result["serie_mensal_12m"] = []
        result["classificacao_final"] = result["faixa_etaria"] = []
        result["aviso"] = (f"Recorte com menos de {s.min_cell_size} casos: contagens suprimidas para "
                           "evitar reidentificação (LGPD).")
    return result


def build(ctx: ToolContext) -> StructuredTool:
    """Cria a ferramenta LangChain."""
    return StructuredTool.from_function(
        func=lambda **kw: epidemiological_summary(ctx, FilterArgs(**kw)),
        name="data_analytics",
        description="Consulta o banco DuckDB do SIVEP-Gripe e retorna resumo epidemiológico agregado "
                    "(totais, série diária de 30 dias, série mensal de 12 meses, distribuições).",
        args_schema=FilterArgs,
    )
