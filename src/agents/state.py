"""Estado tipado do grafo LangGraph e modelo de intenção."""

from __future__ import annotations

import operator
from typing import Annotated, Literal, TypedDict

from pydantic import BaseModel, Field

IndicatorKey = Literal["summary", "growth", "mortality", "icu", "vaccination", "news", "report",
                       "quality", "methodology"]


class Intent(BaseModel):
    """Intenção interpretada a partir da pergunta (validada)."""

    topics: list[IndicatorKey] = Field(default_factory=list)
    windows: list[Literal[7, 30]] = Field(default_factory=lambda: [7, 30])
    filters: dict = Field(default_factory=dict)
    in_scope: bool = True
    news_period: Literal["base", "recente", "ambos"] = "base"
    method: str = "rules"


class AgentState(TypedDict, total=False):
    """Estado compartilhado entre os nós do grafo.

    Campos com ``Annotated[list, operator.add]`` acumulam valores entre nós.
    """

    execution_id: str
    started_at: float
    question: str
    sanitized_question: str
    ui_filters: dict
    intent: dict
    summary: dict
    indicators: list[dict]
    auxiliary_indicators: list[dict]
    news: dict
    rag_chunks: list[dict]
    quality: dict
    consistency: dict
    context: dict
    narrative: dict
    narrative_origin: str
    answer: str
    report_path: str | None
    evidence_sufficient: bool
    status: str
    steps: int
    nodes: Annotated[list[str], operator.add]
    tool_calls: Annotated[list[dict], operator.add]
    violations: Annotated[list[dict], operator.add]
    errors: Annotated[list[str], operator.add]
