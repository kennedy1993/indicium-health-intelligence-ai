"""Recursos compartilhados entre as páginas do dashboard (cache e filtros)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from src.agents.graph import HealthIntelligenceAgent  # noqa: E402
from src.analytics.indicators import IndicatorResult  # noqa: E402
from src.tools.context import ToolContext  # noqa: E402

STATUS_BADGE = {
    "disponivel": ("Disponível", "green", ":material/check_circle:"),
    "indisponivel": ("Indisponível", "orange", ":material/block:"),
    "dados_insuficientes": ("Dados insuficientes", "gray", ":material/help:"),
}


@st.cache_resource
def get_context() -> ToolContext:
    """Contêiner de serviços (compartilhado entre sessões)."""
    return ToolContext()


@st.cache_resource
def get_agent() -> HealthIntelligenceAgent:
    """Agente LangGraph compilado (compartilhado entre sessões)."""
    from src.agents.orchestrator import HealthIntelligenceOrchestrator

    return HealthIntelligenceAgent(HealthIntelligenceOrchestrator(get_context()))


@st.cache_data(ttl=600)
def data_version() -> dict:
    """Versão vigente dos dados."""
    return {k: str(v) for k, v in get_context().repo.data_version().items()}


@st.cache_data(ttl=600)
def filter_options() -> dict:
    """Opções de filtro disponíveis na base."""
    return get_context().repo.filter_options()


@st.cache_data(ttl=600)
def municipalities(uf: str) -> dict[str, str]:
    """Municípios (nome → código) de uma UF."""
    df = get_context().repo.municipalities(uf)
    return dict(zip(df["nome"].fillna(df["codigo"]), df["codigo"]))


def current_filters() -> dict:
    """Filtros ativos (definidos na barra lateral)."""
    return dict(st.session_state.get("filters", {}))


def indicator_card(ind: IndicatorResult | dict, help_extra: str = "") -> None:
    """Cartão padronizado de indicador com situação de disponibilidade."""
    ind = ind if isinstance(ind, IndicatorResult) else IndicatorResult(**ind)
    label, color, icon = STATUS_BADGE[ind.status]
    with st.container(border=True, height="stretch"):
        st.markdown(f"**{ind.name}**")
        st.markdown(f"### {ind.display_value()}")
        st.badge(label, color=color, icon=icon)
        details = []
        if ind.numerator is not None and ind.denominator is not None:
            details.append(f"Numerador/denominador: {ind.numerator:,.0f} / {ind.denominator:,.0f}".replace(",", "."))
        if ind.period_start or ind.period_end:
            ps = ind.period_start.strftime("%d/%m/%Y") if ind.period_start else "…"
            pe = ind.period_end.strftime("%d/%m/%Y") if ind.period_end else "…"
            details.append(f"Período: {ps} a {pe}")
        details.append(f"Fonte: {ind.source}")
        st.caption("  \n".join(details))
        if ind.notes:
            with st.expander("Metodologia e notas", icon=":material/info:"):
                st.caption(f"Fórmula: {ind.formula}")
                for n in ind.notes:
                    st.caption(f"• {n}")
                if help_extra:
                    st.caption(help_extra)
