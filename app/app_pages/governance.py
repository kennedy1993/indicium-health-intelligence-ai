"""Página: Governança (auditoria, guardrails, qualidade de dados, ETL)."""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st

import ui_shared as ui
from src.data.validation import DataQualityValidator

ctx = ui.get_context()
auditor = ui.get_agent().orchestrator.auditor

section = st.segmented_control(
    "Seção", ["Auditoria", "Guardrails", "Qualidade dos dados", "Pipeline ETL"], default="Auditoria",
    key="gov_section", label_visibility="collapsed",
)

if section == "Auditoria":
    df = auditor.summary_frame()
    if df.empty:
        st.info("Nenhuma execução registrada.", icon=":material/info:")
    else:
        with st.container(horizontal=True):
            st.metric("Execuções", len(df), border=True)
            st.metric("Bloqueadas", int((df["status"] == "blocked").sum()), border=True)
            st.metric("Sem evidência suficiente", int((~df["evidência_suficiente"].astype(bool)).sum()), border=True)
            st.metric("Tempo médio (ms)", f"{df['tempo_ms'].mean():,.0f}".replace(",", "."), border=True)
        st.dataframe(df, hide_index=True, alt="Execuções do agente registradas na auditoria")
        exec_id = st.selectbox("Detalhar execução", df["execution_id"].tolist(), key="audit_pick")
        record = next(r for r in auditor.read() if r["execution_id"] == exec_id)
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("**Ferramentas executadas**")
            st.dataframe(pd.DataFrame(record["tools_used"]), hide_index=True, alt="Ferramentas da execução")
            st.markdown("**Rastreabilidade dos indicadores**")
            st.dataframe(pd.DataFrame(record["indicators"]), hide_index=True, alt="Como cada indicador foi calculado")
        with c2:
            st.markdown("**Consultas executadas (parametrizadas)**")
            st.dataframe(pd.DataFrame(record["queries"]), hide_index=True, alt="Consultas ao banco")
            st.markdown("**Fontes consultadas**")
            st.dataframe(pd.DataFrame(record["sources"]), hide_index=True, alt="Fontes da execução")
        with st.expander("Registro completo (JSON)", icon=":material/data_object:"):
            st.json(record, expanded=False)

elif section == "Guardrails":
    rows = auditor.read(prefix="guardrail_violations")
    st.caption("Violações registradas: entradas bloqueadas (diagnóstico, prescrição, SQL, injeção) e saídas do LLM "
               "reprovadas (números sem lastro, URLs desconhecidas, linguagem causal/clínica).")
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, alt="Violações de guardrails")
    else:
        st.success("Nenhuma violação registrada.", icon=":material/verified_user:")

elif section == "Qualidade dos dados":
    rep = DataQualityValidator(ctx.repo, ctx.settings.reporting_delay_days).run()
    with st.container(horizontal=True):
        st.metric("Registros", f"{rep.total_records:,}".replace(",", "."), border=True)
        st.metric("Data de corte", rep.data_cut_date.strftime("%d/%m/%Y"), border=True)
        st.metric("Dias desde o corte", rep.days_since_cut, border=True)
        st.metric("Consolidado até", rep.consolidated_until.strftime("%d/%m/%Y"), border=True)
    for issue in rep.issues:
        {"critical": st.error, "warning": st.warning}.get(issue.severity, st.info)(
            issue.message, icon=":material/report:")
    st.markdown("**Completude de campos-chave (%)**")
    st.dataframe(pd.DataFrame(rep.completeness_pct.items(), columns=["Campo", "% preenchido"]), hide_index=True,
                 alt="Completude dos campos-chave")
    st.markdown("**Percentual de nulos na tabela analítica**")
    st.dataframe(ctx.repo.quality_profile(), hide_index=True, alt="Percentual de nulos por coluna")

else:
    hist = ctx.repo.pipeline_history()
    st.dataframe(hist, hide_index=True, alt="Histórico de execuções do pipeline ETL")
    reports = sorted(ctx.settings.resolve(ctx.settings.processed_dir).glob("etl_report_*.json"))
    if reports:
        st.markdown("**Último relatório de transformação**")
        st.json(json.loads(reports[-1].read_text(encoding="utf-8")), expanded=False)
