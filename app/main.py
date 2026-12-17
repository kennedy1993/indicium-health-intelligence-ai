"""Indicium Health Intelligence AI – ponto de entrada do dashboard Streamlit.

Execute com: ``streamlit run app/main.py`` (ou ``python run.py app``).
"""

from __future__ import annotations

from datetime import date, timedelta

import streamlit as st

import ui_shared as ui

st.set_page_config(page_title="Indicium Health Intelligence", page_icon=":material/monitor_heart:", layout="wide")

if "filters" not in st.session_state:
    st.session_state.filters = {}
if "chat" not in st.session_state:
    st.session_state.chat = []

page = st.navigation(
    [
        st.Page("app_pages/dashboard.py", title="Dashboard", icon=":material/dashboard:", default=True,
                help="Indicadores epidemiológicos de SRAG, disponibilidade das fontes e gráficos diário e mensal."),
        st.Page("app_pages/intelligence.py", title="Central de inteligência", icon=":material/forum:",
                help="Perguntas em linguagem natural ao agente, com indicadores, fontes e etapas executadas."),
        st.Page("app_pages/reports.py", title="Relatórios", icon=":material/picture_as_pdf:",
                help="Gere relatórios epidemiológicos em PDF e consulte o histórico com a versão dos dados."),
        st.Page("app_pages/governance.py", title="Governança", icon=":material/policy:",
                help="Trilha de auditoria, violações de guardrails, qualidade dos dados e histórico do ETL."),
    ],
    position="top",
)

# ----------------------------------------------------------------- sidebar
with st.sidebar:
    st.markdown("## :material/monitor_heart: Indicium Health Intelligence")
    st.caption("Monitoramento de SRAG – Indicium HealthCare Inc.")
    try:
        version = ui.data_version()
        opts = ui.filter_options()
    except FileNotFoundError:
        st.error("Banco de dados não encontrado. Execute `python run.py setup`.", icon=":material/error:")
        st.stop()
    cut = date.fromisoformat(version["data_cut_date"])
    st.markdown("### Filtros")
    uf = st.selectbox("Estado (UF de residência)", ["Todos"] + opts["ufs"], key="f_uf")
    mun = "Todos"
    if uf != "Todos":
        mun_map = ui.municipalities(uf)
        mun = st.selectbox("Município de residência", ["Todos"] + list(mun_map), key="f_mun")
    period = st.date_input("Período (primeiros sintomas)", value=(date(2024, 12, 29), cut),
                           min_value=date(2024, 12, 1), max_value=cut, format="DD/MM/YYYY", key="f_period")
    faixa = st.selectbox("Faixa etária", ["Todas"] + [f for f in opts["faixas"] if f != "Não informado"],
                         key="f_age")
    sexo = st.segmented_control("Sexo", ["Todos", "Feminino", "Masculino"], default="Todos", key="f_sex")
    start, end = (period if isinstance(period, tuple) and len(period) == 2 else (None, None))
    st.session_state.filters = {
        "uf": None if uf == "Todos" else uf,
        "cod_municipio": None if mun == "Todos" else ui.municipalities(uf)[mun],
        "faixa_etaria": None if faixa == "Todas" else faixa,
        "sexo": None if sexo in (None, "Todos") else sexo,
        "start": start if start and start > date(2024, 12, 29) else None,
        "end": end if end and end < cut else None,
    }
    st.divider()
    st.caption(f"**Versão dos dados:** {version['data_version']}  \n"
               f"**Data de corte:** {cut:%d/%m/%Y}  \n"
               f"**Consolidado até:** {cut - timedelta(days=ui.get_context().settings.reporting_delay_days):%d/%m/%Y}")
    st.caption("Ferramenta de apoio informacional. Não realiza diagnóstico nem recomenda tratamentos.")

page.run()
