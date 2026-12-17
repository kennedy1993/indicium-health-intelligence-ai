"""Página: Dashboard epidemiológico."""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st

import ui_shared as ui
from src.analytics.aggregations import STATUS_LABELS
from src.analytics.indicators import IndicatorResult
from src.reports.charts import daily_cases_chart, monthly_cases_chart
from src.tools import analytics_tool, growth_tool, icu_tool, mortality_tool, vaccination_tool
from src.tools.analytics_tool import FilterArgs


@st.cache_data(ttl=600, show_spinner="Calculando indicadores…")
def load(filters_json: str) -> dict:
    """Executa as ferramentas determinísticas para o recorte (cacheado por filtro)."""
    ctx = ui.get_context()
    args = FilterArgs(**json.loads(filters_json))
    return {
        "summary": analytics_tool.epidemiological_summary(ctx, args),
        "growth": [growth_tool.calculate_growth(ctx, growth_tool.GrowthArgs(**args.model_dump(), window_days=w))
                   .model_dump(mode="json") for w in (7, 30)],
        "mortality": [r.model_dump(mode="json") for r in mortality_tool.calculate_mortality(ctx, args)],
        "icu": [r.model_dump(mode="json") for r in icu_tool.calculate_icu(ctx, args)],
        "vaccination": [r.model_dump(mode="json") for r in vaccination_tool.calculate_vaccination(ctx, args)],
    }


filters = ui.current_filters()
try:
    data = load(json.dumps(filters, default=str, sort_keys=True))
except ValueError as exc:
    st.error(f"Filtro inválido: {exc}", icon=":material/error:")
    st.stop()

summary = data["summary"]
g7, g30 = (IndicatorResult(**g) for g in data["growth"])
cfr = IndicatorResult(**data["mortality"][0])

st.caption(f"Recorte: **{summary['recorte']}** • Data de corte da base: **{summary['data_corte']}** • "
           f"Comparações usam dados consolidados até **{summary['consolidado_ate']}**")
if summary.get("supressao_lgpd"):
    st.warning(summary["aviso"], icon=":material/shield_lock:", title="Dados suprimidos (LGPD)")

# ------------------------------------------------------------------ KPIs
fmt = lambda v: "—" if v is None else f"{v:,.0f}".replace(",", ".")  # noqa: E731
with st.container(horizontal=True):
    st.metric("Total de casos no recorte", fmt(summary["total_casos"]), border=True,
              help="Casos de SRAG hospitalizados por data de primeiros sintomas.")
    st.metric("Casos recentes (30 dias consolidados)", fmt(summary["casos_ultimos_30_dias_consolidados"]),
              border=True, help="Dias do período não consolidado são excluídos.")
    st.metric("Variação 7 dias", g7.display_value(), border=True,
              help="Últimos 7 dias consolidados vs. 7 dias anteriores.")
    st.metric("Variação 30 dias", g30.display_value(), border=True,
              help="Últimos 30 dias consolidados vs. 30 dias anteriores.")
    st.metric("Óbitos por SRAG registrados", fmt(summary["obitos_srag_registrados"]), border=True,
              help="EVOLUCAO = 2. Casos sem desfecho não são contados como óbito nem como cura.")
    st.metric("Proporção de óbitos (desfecho conhecido)", cfr.display_value(), border=True,
              help=cfr.formula)

st.markdown(f"Tendência da média móvel de 7 dias: **{summary['tendencia_media_movel']}**")

# ------------------------------------------------- indicadores obrigatórios
st.subheader("Indicadores obrigatórios e disponibilidade")
cols = st.columns(4)
mandatory = [g30, cfr, IndicatorResult(**data["icu"][0]), IndicatorResult(**data["vaccination"][0])]
for col, ind in zip(cols, mandatory):
    with col:
        ui.indicator_card(ind)

with st.expander("Indicadores complementares (não substituem os obrigatórios)", icon=":material/add_chart:"):
    aux = data["mortality"][1:] + data["icu"][1:] + data["vaccination"][1:]
    cols = st.columns(max(len(aux), 1))
    for col, ind in zip(cols, aux):
        with col:
            ui.indicator_card(ind)

# ------------------------------------------------------------------ gráficos
st.subheader("Evolução dos casos")
daily = pd.DataFrame(summary["serie_diaria_30d"])
monthly = pd.DataFrame(summary["serie_mensal_12m"])
if daily.empty:
    st.info("Sem dados para o recorte selecionado.", icon=":material/info:")
else:
    daily["data"] = pd.to_datetime(daily["data"])
    with st.container(border=True):
        st.plotly_chart(daily_cases_chart(daily), alt="Casos diários de SRAG nos últimos 30 dias até a data de corte",
                        config={"displaylogo": False})
    with st.container(border=True):
        st.plotly_chart(monthly_cases_chart(monthly), alt="Casos mensais de SRAG nos últimos 12 meses",
                        config={"displaylogo": False})
    view = st.segmented_control("Tabela de dados", ["Diária", "Mensal", "Classificação final", "Faixa etária"],
                                default=None, key="table_view")
    if view == "Diária":
        st.dataframe(daily.assign(status=daily["status"].map(STATUS_LABELS)), hide_index=True,
                     alt="Tabela de casos diários")
    elif view == "Mensal":
        st.dataframe(monthly.assign(status=monthly["status"].map(STATUS_LABELS)), hide_index=True,
                     alt="Tabela de casos mensais")
    elif view == "Classificação final":
        st.dataframe(pd.DataFrame(summary["classificacao_final"]), hide_index=True, alt="Casos por classificação final")
    elif view == "Faixa etária":
        st.dataframe(pd.DataFrame(summary["faixa_etaria"]), hide_index=True, alt="Casos e óbitos por faixa etária")
