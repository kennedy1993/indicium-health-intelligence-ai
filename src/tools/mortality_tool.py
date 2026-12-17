"""TOOL 3 – Mortality Rate Calculator."""

from __future__ import annotations

from langchain_core.tools import StructuredTool

from src.analytics.indicators import IndicatorResult, case_fatality, population_mortality_rate
from src.data.external import IBGE_SOURCE
from src.tools.analytics_tool import FilterArgs
from src.tools.context import ToolContext


def calculate_mortality(ctx: ToolContext, args: FilterArgs, include_population: bool = True) -> list[IndicatorResult]:
    """Proporção de óbitos entre casos com desfecho conhecido e, se possível, taxa populacional."""
    f = args.to_filter()
    repo = ctx.repo
    cut = repo.data_cut_date()
    outcomes = repo.outcome_counts(f)
    period_start = f.start
    period_end = f.end or cut
    if period_start is None:
        daily = repo.daily_counts(f)
        period_start = daily["data"].min().date() if not daily.empty else None
    cfr = case_fatality(outcomes, cut, period_start, period_end)
    cfr.extras["recorte"] = f.describe()
    if f.is_demographic_subset() and outcomes["desfecho_conhecido"] < ctx.settings.min_cell_size:
        cfr.status, cfr.value = "dados_insuficientes", None
        cfr.notes.append("Recorte abaixo da célula mínima (LGPD): valor suprimido.")
    results = [cfr]
    # Taxa populacional apenas para Brasil ou UF inteira (denominador populacional compatível).
    if include_population and not f.is_demographic_subset():
        pop = ctx.ibge.get_population(cut.year, f.uf)
        results.append(population_mortality_rate(
            deaths=outcomes["obitos_srag"],
            population=pop.population if pop else None,
            population_year=pop.year if pop else None,
            population_source=pop.source if pop else IBGE_SOURCE,
            data_cut=cut, period_start=period_start, period_end=period_end,
            locality=f.uf or "Brasil",
        ))
    return results


def build(ctx: ToolContext) -> StructuredTool:
    """Cria a ferramenta LangChain."""
    return StructuredTool.from_function(
        func=lambda **kw: [r.model_dump(mode="json") for r in calculate_mortality(ctx, FilterArgs(**kw))],
        name="mortality_rate_calculator",
        description="Calcula a proporção de óbitos por SRAG entre casos com desfecho conhecido e a taxa "
                    "de óbitos por 100 mil habitantes (população IBGE).",
        args_schema=FilterArgs,
    )
