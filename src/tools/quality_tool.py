"""TOOL 8 – Data Quality Validator (wrapper LangChain)."""

from __future__ import annotations

from langchain_core.tools import StructuredTool

from src.data.validation import DataQualityValidator, QualityReport
from src.tools.analytics_tool import FilterArgs
from src.tools.context import ToolContext


def validate_quality(ctx: ToolContext, args: FilterArgs) -> QualityReport:
    """Executa a validação de qualidade, atualidade e limitações estatísticas."""
    f = args.to_filter()
    return DataQualityValidator(ctx.repo, ctx.settings.reporting_delay_days).run(f if f.describe() != "Brasil, todo o período" else None)


def build(ctx: ToolContext) -> StructuredTool:
    """Cria a ferramenta LangChain."""
    return StructuredTool.from_function(
        func=lambda **kw: validate_quality(ctx, FilterArgs(**kw)).model_dump(mode="json"),
        name="data_quality_validator",
        description="Verifica completude, inconsistências, atualidade e atraso de notificação da base.",
        args_schema=FilterArgs,
    )
