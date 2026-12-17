"""TOOL 4 – ICU Occupancy Calculator."""

from __future__ import annotations

from langchain_core.tools import StructuredTool

from src.analytics.indicators import IndicatorResult, icu_admission_proportion, icu_occupancy
from src.data.external import load_icu_capacity
from src.tools.analytics_tool import FilterArgs
from src.tools.context import ToolContext


def calculate_icu(ctx: ToolContext, args: FilterArgs) -> list[IndicatorResult]:
    """Ocupação de UTI (fonte oficial de leitos) + indicador auxiliar de uso de UTI entre casos."""
    f = args.to_filter()
    cut = ctx.repo.data_cut_date()
    capacity_path = ctx.settings.resolve(ctx.settings.icu_capacity_file) if ctx.settings.icu_capacity_file else None
    capacity = load_icu_capacity(capacity_path, scope=f.uf or "Brasil")
    occupancy = icu_occupancy(capacity, cut)
    aux = icu_admission_proportion(ctx.repo.icu_use_counts(f), cut)
    aux.extras["recorte"] = f.describe()
    if f.is_demographic_subset() and aux.denominator is not None and aux.denominator < ctx.settings.min_cell_size:
        aux.status, aux.value = "dados_insuficientes", None
    return [occupancy, aux]


def build(ctx: ToolContext) -> StructuredTool:
    """Cria a ferramenta LangChain."""
    return StructuredTool.from_function(
        func=lambda **kw: [r.model_dump(mode="json") for r in calculate_icu(ctx, FilterArgs(**kw))],
        name="icu_occupancy_calculator",
        description="Calcula a taxa de ocupação de leitos de UTI a partir de fonte oficial de capacidade "
                    "(indisponível se não configurada) e a proporção auxiliar de casos de SRAG em UTI.",
        args_schema=FilterArgs,
    )
