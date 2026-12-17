"""Definição do grafo LangGraph do Health Intelligence Orchestrator.

Fluxo::

    START → input_guardrails ─┬─(bloqueado)──────────────────────────────┐
                              └→ interpret ─┬─(fora de escopo)──────────────┤
                                            └→ compute → news → retrieve →  │
                                               validate → explain →         │
                                               output_guardrails ─┬→ report ┤
                                                                  └─────────┤
                                                                   finalize_audit → END

Após cada nó, ``should_continue`` aplica as condições de parada (bloqueio,
fora de escopo, limite de passos e de tempo), desviando para ``finalize``.
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from src.agents.orchestrator import HealthIntelligenceOrchestrator, new_state
from src.agents.state import AgentState

PIPELINE = ["input_guardrails", "interpret", "compute", "news", "retrieve", "validate", "explain",
            "output_guardrails"]


def build_graph(orch: HealthIntelligenceOrchestrator):
    """Compila o grafo de estados."""
    g = StateGraph(AgentState)
    g.add_node("input_guardrails", orch.node_input_guardrails)
    g.add_node("interpret", orch.node_interpret)
    g.add_node("compute", orch.node_compute)
    g.add_node("news", orch.node_news)
    g.add_node("retrieve", orch.node_retrieve)
    g.add_node("validate", orch.node_validate)
    g.add_node("explain", orch.node_explain)
    g.add_node("output_guardrails", orch.node_output_guardrails)
    g.add_node("report", orch.node_report)
    g.add_node("finalize", orch.node_finalize)

    g.add_edge(START, "input_guardrails")
    for current, nxt in zip(PIPELINE, PIPELINE[1:]):
        g.add_conditional_edges(
            current,
            lambda s, _n=nxt: _n if orch.should_continue(s) else "finalize",
            {nxt: nxt, "finalize": "finalize"},
        )
    g.add_conditional_edges(
        "output_guardrails",
        lambda s: "report" if ("report" in s["intent"]["topics"] and orch.should_continue(s)) else "finalize",
        {"report": "report", "finalize": "finalize"},
    )
    g.add_edge("report", "finalize")
    g.add_edge("finalize", END)
    return g.compile()


class HealthIntelligenceAgent:
    """Fachada de uso: ``agent.ask("pergunta")``."""

    def __init__(self, orchestrator: HealthIntelligenceOrchestrator | None = None) -> None:
        self.orchestrator = orchestrator or HealthIntelligenceOrchestrator()
        self.graph = build_graph(self.orchestrator)

    def ask(self, question: str, filters: dict | None = None) -> AgentState:
        """Executa o fluxo completo e retorna o estado final."""
        limit = self.orchestrator.settings.agent_max_steps + 5
        return self.graph.invoke(new_state(question, filters), config={"recursion_limit": limit})
