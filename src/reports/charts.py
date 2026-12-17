"""Gráficos obrigatórios (Plotly): evolução diária (30 dias) e mensal (12 meses).

Convenções visuais:

* azul (``#257de0``) = casos consolidados;
* cinza tracejado/hachurado = período NÃO consolidado (atraso de notificação) –
  apresentado, mas visualmente distinto para não parecer definitivo;
* laranja (``#f47230``) = média móvel de 7 dias (somente dias consolidados);
* meses fora da cobertura do arquivo aparecem como "sem dados" (não como zero).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go

BLUE = "#257de0"
BLUE_LIGHT = "#84b9f3"
ORANGE = "#f47230"
GRAY = "#8a8a8a"
TEXT = "#191919"
TEXT_2 = "#666666"
GRID = "#e9e9e9"
FONT = "Inter, Segoe UI, Arial, sans-serif"


def _base_layout(fig: go.Figure, title: str, y_title: str) -> go.Figure:
    fig.update_layout(
        title={"text": title, "x": 0, "font": {"size": 16, "color": TEXT}},
        font={"family": FONT, "color": TEXT, "size": 12},
        plot_bgcolor="#ffffff", paper_bgcolor="#ffffff",
        margin={"l": 60, "r": 30, "t": 70, "b": 60},
        legend={"orientation": "h", "y": -0.18, "x": 0, "font": {"color": TEXT_2}},
        hovermode="x unified",
        bargap=0.25,
        separators=",.",
    )
    fig.update_xaxes(showgrid=False, linecolor="#cccccc", tickfont={"color": TEXT_2})
    fig.update_yaxes(title=y_title, gridcolor=GRID, zeroline=True, zerolinecolor="#cccccc",
                     tickfont={"color": TEXT_2}, rangemode="tozero", separatethousands=True)
    return fig


def daily_cases_chart(ds: pd.DataFrame, title: str = "Evolução diária de casos de SRAG – últimos 30 dias") -> go.Figure:
    """Linha temporal diária com período não consolidado destacado e média móvel."""
    fig = go.Figure()
    cons = ds[ds["status"] == "consolidado"]
    noncons = ds[ds["status"] == "nao_consolidado"]
    # Conecta o último ponto consolidado ao trecho não consolidado (continuidade visual).
    bridge = pd.concat([cons.tail(1), noncons]) if not cons.empty else noncons
    fig.add_trace(go.Scatter(
        x=cons["data"], y=cons["casos"], name="Casos (consolidado)", mode="lines+markers",
        line={"color": BLUE, "width": 2}, marker={"size": 8, "color": BLUE, "line": {"color": "#fff", "width": 2}},
        hovertemplate="%{x|%d/%m/%Y}: <b>%{y:,.0f}</b> casos<extra>consolidado</extra>",
    ))
    if not noncons.empty:
        fig.add_trace(go.Scatter(
            x=bridge["data"], y=bridge["casos"], name="Casos (não consolidado – atraso de notificação)",
            mode="lines+markers", line={"color": GRAY, "width": 2, "dash": "dash"},
            marker={"size": 8, "color": "#ffffff", "line": {"color": GRAY, "width": 2}, "symbol": "circle"},
            hovertemplate="%{x|%d/%m/%Y}: %{y:,.0f} casos<extra>não consolidado</extra>",
        ))
        x0 = noncons["data"].min() - pd.Timedelta(hours=12)
        x1 = noncons["data"].max() + pd.Timedelta(hours=12)
        fig.add_vrect(x0=x0, x1=x1, fillcolor="#f2f2f2", opacity=0.7, line_width=0, layer="below")
        fig.add_annotation(x=x0, y=1.0, yref="paper", xanchor="left", yanchor="bottom", showarrow=False,
                           text="Não consolidado", font={"size": 11, "color": TEXT_2})
    ma = ds.dropna(subset=["media_movel_7d"])
    if not ma.empty:
        fig.add_trace(go.Scatter(
            x=ma["data"], y=ma["media_movel_7d"], name="Média móvel 7 dias", mode="lines",
            line={"color": ORANGE, "width": 2},
            hovertemplate="Média móvel 7d: %{y:,.0f}<extra></extra>",
        ))
        last = ma.iloc[-1]
        fig.add_annotation(x=last["data"], y=last["media_movel_7d"], text="Média 7d", showarrow=False,
                           xanchor="left", xshift=6, font={"size": 11, "color": TEXT})
    nocov = ds[ds["status"] == "sem_cobertura"]
    if not nocov.empty:
        fig.add_annotation(x=nocov["data"].iloc[len(nocov) // 2], y=0, text="Fora da cobertura do arquivo",
                           showarrow=False, yanchor="bottom", font={"size": 11, "color": TEXT_2})
    _base_layout(fig, title, "Casos (data de primeiros sintomas)")
    fig.update_xaxes(tickformat="%d/%m", dtick=86400000 * 3)
    return fig


def monthly_cases_chart(ms: pd.DataFrame, title: str = "Evolução mensal de casos de SRAG – últimos 12 meses") -> go.Figure:
    """Barras mensais por status (consolidado, parcial, não consolidado, sem cobertura)."""
    fig = go.Figure()
    styles = {
        "consolidado": ("Mês consolidado", BLUE, ""),
        "parcial": ("Mês parcial (início da cobertura)", BLUE_LIGHT, ""),
        "nao_consolidado": ("Mês não consolidado (atraso de notificação)", "#d9d9d9", "/"),
    }
    for status, (label, color, pattern) in styles.items():
        sub = ms[ms["status"] == status]
        if sub.empty:
            continue
        text = [
            f"{v:,.0f}".replace(",", ".") + (f"<br>({p:+.0f}%)" if pd.notna(p) else "")
            for v, p in zip(sub["casos"], sub["variacao_mensal_pct"])
        ]
        fig.add_trace(go.Bar(
            x=sub["rotulo"], y=sub["casos"], name=label,
            marker={"color": color, "line": {"color": "#ffffff", "width": 2},
                    "pattern": {"shape": pattern, "fgcolor": GRAY, "size": 6}, "cornerradius": 4},
            text=text, textposition="outside", textfont={"size": 10, "color": TEXT},
            hovertemplate="%{x}: <b>%{y:,.0f}</b> casos<extra>" + label + "</extra>",
        ))
    nocov = ms[ms["status"] == "sem_cobertura"]
    if not nocov.empty:
        fig.add_trace(go.Bar(x=nocov["rotulo"], y=[0] * len(nocov), name="Sem cobertura no arquivo",
                             marker={"color": "#ffffff"}, showlegend=False, hoverinfo="skip"))
        for lab in nocov["rotulo"]:
            fig.add_annotation(x=lab, y=0, text="sem dados", showarrow=False, yanchor="bottom",
                               textangle=-90, font={"size": 10, "color": TEXT_2})
    fig.update_xaxes(categoryorder="array", categoryarray=list(ms["rotulo"]))
    _base_layout(fig, title, "Casos (data de primeiros sintomas)")
    fig.update_layout(hovermode="closest", uniformtext={"minsize": 9, "mode": "show"})
    ymax = ms["casos"].max(skipna=True)
    if pd.notna(ymax) and ymax > 0:
        fig.update_yaxes(range=[0, ymax * 1.2])
    return fig


def save_png(fig: go.Figure, path: Path, width: int = 1000, height: int = 450) -> Path:
    """Exporta o gráfico como PNG (para o relatório PDF)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.write_image(str(path), width=width, height=height, scale=2)
    return path
