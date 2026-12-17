"""TOOL 5 – Vaccination Coverage Calculator."""

from __future__ import annotations

from langchain_core.tools import StructuredTool

from src.analytics.indicators import IndicatorResult, vaccination_coverage, vaccination_status_among_cases
from src.data.external import load_vaccination
from src.tools.analytics_tool import FilterArgs
from src.tools.context import ToolContext


def calculate_vaccination(ctx: ToolContext, args: FilterArgs) -> list[IndicatorResult]:
    """Cobertura vacinal (SI-PNI + população) + status vacinal auxiliar entre os casos."""
    f = args.to_filter()
    cut = ctx.repo.data_cut_date()
    path = ctx.settings.resolve(ctx.settings.vaccination_coverage_file) if ctx.settings.vaccination_coverage_file else None
    coverage = vaccination_coverage(load_vaccination(path), cut)
    aux = vaccination_status_among_cases(ctx.repo.vaccination_status_counts(f), cut)
    aux.extras["recorte"] = f.describe()
    if f.is_demographic_subset() and aux.denominator is not None and aux.denominator < ctx.settings.min_cell_size:
        aux.status, aux.value = "dados_insuficientes", None
    return [coverage, aux]


def build(ctx: ToolContext) -> StructuredTool:
    """Cria a ferramenta LangChain."""
    return StructuredTool.from_function(
        func=lambda **kw: [r.model_dump(mode="json") for r in calculate_vaccination(ctx, FilterArgs(**kw))],
        name="vaccination_coverage_calculator",
        description="Calcula a cobertura vacinal populacional a partir de fonte oficial (indisponível se não "
                    "configurada) e o status vacinal registrado entre os casos de SRAG.",
        args_schema=FilterArgs,
    )
