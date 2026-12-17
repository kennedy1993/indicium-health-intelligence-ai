"""Registro das ferramentas LangChain disponíveis ao orquestrador.

Somente ferramentas desta lista podem ser executadas (controle de uso de ferramentas).
"""

from __future__ import annotations

from datetime import date

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from src.tools import analytics_tool, growth_tool, icu_tool, mortality_tool, quality_tool, vaccination_tool
from src.tools.context import ToolContext
from src.tools.news_tool import DEFAULT_QUERY


class NewsArgs(BaseModel):
    """Argumentos da pesquisa de notícias."""

    start: date | None = Field(default=None, description="Início do período de publicação")
    end: date | None = Field(default=None, description="Fim do período de publicação")


class RagArgs(BaseModel):
    """Argumentos da recuperação semântica."""

    question: str = Field(description="Pergunta ou tema a recuperar")
    k: int = Field(default=5, ge=1, le=10)


def build_tools(ctx: ToolContext) -> dict[str, BaseTool]:
    """Cria todas as ferramentas autorizadas, indexadas pelo nome."""
    tools: list[BaseTool] = [
        analytics_tool.build(ctx),
        growth_tool.build(ctx),
        mortality_tool.build(ctx),
        icu_tool.build(ctx),
        vaccination_tool.build(ctx),
        quality_tool.build(ctx),
        StructuredTool.from_function(
            func=lambda start=None, end=None: ctx.news.search(DEFAULT_QUERY, start, end).model_dump(mode="json"),
            name="news_research",
            description="Pesquisa notícias reais (RSS oficiais, Google News, NewsAPI) sobre SRAG e doenças respiratórias.",
            args_schema=NewsArgs,
        ),
        StructuredTool.from_function(
            func=lambda question, k=5: [c.model_dump() for c in ctx.knowledge.retrieve(question, k)],
            name="knowledge_retrieval",
            description="Recupera trechos da documentação oficial, metodologia e notícias indexadas (RAG).",
            args_schema=RagArgs,
        ),
    ]
    return {t.name: t for t in tools}


ALLOWED_TOOLS = frozenset({
    "data_analytics", "case_growth_calculator", "mortality_rate_calculator", "icu_occupancy_calculator",
    "vaccination_coverage_calculator", "data_quality_validator", "news_research", "knowledge_retrieval",
    "report_generator",
})
