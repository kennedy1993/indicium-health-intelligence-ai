"""TOOL 2 – Case Growth Calculator."""

from __future__ import annotations

from typing import Literal

from langchain_core.tools import StructuredTool
from pydantic import Field

from src.analytics.indicators import IndicatorResult, case_growth
from src.tools.analytics_tool import FilterArgs
from src.tools.context import ToolContext


class GrowthArgs(FilterArgs):
    """Argumentos da taxa de aumento de casos."""

    window_days: Literal[7, 30] = Field(default=7, description="Janela de comparação: 7 ou 30 dias")
    consolidated: bool = Field(default=True, description="Excluir dias não consolidados (recomendado)")


def calculate_growth(ctx: ToolContext, args: GrowthArgs) -> IndicatorResult:
    """Calcula a variação percentual de casos entre janelas comparáveis."""
    f = args.to_filter()
    # A janela é definida pela data de corte; filtros de período não se aplicam aqui.
    f.start = f.end = None
    repo = ctx.repo
    res = case_growth(repo.daily_counts(f), repo.data_cut_date(), args.window_days,
                      ctx.settings.reporting_delay_days, args.consolidated)
    res.extras["recorte"] = f.describe()
    if f.is_demographic_subset() and (res.extras["casos_periodo_atual"] < ctx.settings.min_cell_size):
        res.status = "dados_insuficientes"
        res.value = None
        res.notes.append("Recorte com contagem abaixo da célula mínima (LGPD): valor suprimido.")
    return res


def build(ctx: ToolContext) -> StructuredTool:
    """Cria a ferramenta LangChain."""
    return StructuredTool.from_function(
        func=lambda **kw: calculate_growth(ctx, GrowthArgs(**kw)).model_dump(mode="json"),
        name="case_growth_calculator",
        description="Calcula a taxa de aumento de casos (últimos 7 ou 30 dias vs. período anterior equivalente).",
        args_schema=GrowthArgs,
    )
