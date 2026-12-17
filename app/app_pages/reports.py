"""Página: Relatórios (geração de PDF e histórico)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

import ui_shared as ui
from src.tools.report_tool import report_history

ctx = ui.get_context()
version = ui.data_version()

with st.container(border=True):
    st.markdown("**Gerar relatório epidemiológico**")
    st.caption(f"Recorte atual: filtros da barra lateral • Versão dos dados: `{version['data_version']}` • "
               f"Data de corte: {version['data_cut_date']}")
    if st.button("Gerar relatório PDF", type="primary", icon=":material/picture_as_pdf:"):
        with st.status("Gerando relatório…", expanded=True) as status:
            st.write("Calculando indicadores, pesquisando notícias e validando conteúdo…")
            state = ui.get_agent().ask("Gere um relatório epidemiológico atualizado de SRAG", ui.current_filters())
            if state.get("report_path"):
                status.update(label="Relatório gerado", state="complete")
                st.session_state.last_report = state["report_path"]
            else:
                status.update(label="Falha ao gerar relatório", state="error")
                st.error("\n".join(state.get("errors", [])) or "Erro desconhecido.")

if st.session_state.get("last_report") and Path(st.session_state.last_report).exists():
    path = Path(st.session_state.last_report)
    st.download_button("Baixar último relatório", path.read_bytes(), file_name=path.name, mime="application/pdf",
                       icon=":material/download:", type="primary")
    with st.expander("Pré-visualizar", icon=":material/visibility:"):
        st.pdf(str(path), height=700, alt="Pré-visualização do relatório epidemiológico")

st.subheader("Histórico de relatórios")
history = report_history(ctx)
if not history:
    st.info("Nenhum relatório gerado ainda.", icon=":material/info:")
else:
    df = pd.DataFrame(history)
    df["generated_at"] = pd.to_datetime(df["generated_at"]).dt.strftime("%d/%m/%Y %H:%M UTC")
    st.dataframe(df.rename(columns={"file": "Arquivo", "generated_at": "Gerado em", "execution_id": "Execução",
                                    "data_version": "Versão dos dados", "data_cut_date": "Data de corte",
                                    "scope": "Recorte", "narrative_origin": "Texto interpretativo"}),
                 hide_index=True, alt="Histórico de relatórios gerados")
    reports_dir = ctx.settings.resolve(ctx.settings.reports_dir)
    pick = st.selectbox("Baixar relatório do histórico", [h["file"] for h in history], key="hist_pick")
    target = reports_dir / pick
    if target.exists():
        st.download_button("Baixar selecionado", target.read_bytes(), file_name=pick, mime="application/pdf",
                           icon=":material/download:", key="dl_hist")
