"""Agregações temporais com tratamento explícito de cobertura e consolidação.

Cada ponto das séries recebe um ``status``:

* ``consolidado`` – dentro da cobertura e fora da janela de atraso;
* ``nao_consolidado`` – últimos N dias antes do corte (atraso de notificação);
* ``sem_cobertura`` – fora do intervalo coberto pelo arquivo (≠ zero casos).

Datas dentro da cobertura sem registros recebem 0 casos (zero verdadeiro).
"""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

STATUS_LABELS = {
    "consolidado": "Consolidado",
    "nao_consolidado": "Não consolidado (atraso de notificação)",
    "parcial": "Mês parcial",
    "sem_cobertura": "Sem cobertura no arquivo",
}


def _as_series(daily: pd.DataFrame) -> pd.Series:
    if daily.empty:
        return pd.Series(dtype="float64")
    s = daily.assign(data=pd.to_datetime(daily["data"])).groupby("data")["casos"].sum()
    return s.sort_index()


def daily_series(
    daily: pd.DataFrame,
    data_cut: date,
    days: int = 30,
    reporting_delay_days: int = 14,
    coverage_start: date | None = None,
) -> pd.DataFrame:
    """Série diária dos últimos ``days`` dias até a data de corte.

    Inclui média móvel de 7 dias calculada apenas sobre dias consolidados.
    """
    s = _as_series(daily)
    cut = pd.Timestamp(data_cut)
    idx = pd.date_range(cut - pd.Timedelta(days=days - 1), cut, freq="D")
    if coverage_start is None and len(s):
        coverage_start = s.index.min().date()
    out = pd.DataFrame({"data": idx})
    out["casos"] = s.reindex(idx).fillna(0).astype(float).values
    consolidated_until = cut - pd.Timedelta(days=reporting_delay_days)
    out["status"] = "consolidado"
    out.loc[out["data"] > consolidated_until, "status"] = "nao_consolidado"
    if coverage_start is not None:
        mask = out["data"] < pd.Timestamp(coverage_start)
        out.loc[mask, "status"] = "sem_cobertura"
        out.loc[mask, "casos"] = float("nan")
    full = s.reindex(pd.date_range(idx[0] - pd.Timedelta(days=6), cut, freq="D")).fillna(0)
    ma = full.rolling(7).mean().reindex(idx)
    out["media_movel_7d"] = ma.values
    out.loc[out["status"] != "consolidado", "media_movel_7d"] = float("nan")
    return out


def monthly_series(
    daily: pd.DataFrame,
    data_cut: date,
    months: int = 12,
    reporting_delay_days: int = 14,
    coverage_start: date | None = None,
) -> pd.DataFrame:
    """Série mensal dos últimos ``months`` meses até o mês da data de corte."""
    s = _as_series(daily)
    if coverage_start is None and len(s):
        coverage_start = s.index.min().date()
    cut_period = pd.Period(data_cut, freq="M")
    periods = pd.period_range(cut_period - (months - 1), cut_period, freq="M")
    monthly = s.groupby(s.index.to_period("M")).sum() if len(s) else pd.Series(dtype=float)
    consolidated_until = pd.Timestamp(data_cut) - pd.Timedelta(days=reporting_delay_days)
    rows = []
    for p in periods:
        start, end = p.start_time, p.end_time.normalize()
        if coverage_start is None or end < pd.Timestamp(coverage_start):
            status, value = "sem_cobertura", float("nan")
        else:
            value = float(monthly.get(p, 0))
            if end > consolidated_until:
                status = "nao_consolidado"
            elif start < pd.Timestamp(coverage_start):
                status = "parcial"
            else:
                status = "consolidado"
        rows.append({"ano_mes": str(p), "rotulo": p.strftime("%m/%Y"), "casos": value, "status": status})
    out = pd.DataFrame(rows)
    out["variacao_mensal_pct"] = (out["casos"].pct_change(fill_method=None) * 100).round(1)
    both_consolidated = (out["status"] == "consolidado") & (out["status"].shift(1) == "consolidado")
    out.loc[~both_consolidated, "variacao_mensal_pct"] = float("nan")
    return out


def trend_label(daily_df: pd.DataFrame) -> str:
    """Tendência qualitativa com base na média móvel consolidada (última vs. 7 dias antes)."""
    ma = daily_df.dropna(subset=["media_movel_7d"])["media_movel_7d"]
    if len(ma) < 8:
        return "indeterminada (poucos dias consolidados)"
    last, ref = ma.iloc[-1], ma.iloc[-8]
    if ref == 0:
        return "indeterminada"
    change = (last - ref) / ref * 100
    if change > 10:
        return f"crescimento (média móvel {change:+.0f}% em 7 dias)"
    if change < -10:
        return f"redução (média móvel {change:+.0f}% em 7 dias)"
    return f"estabilidade (média móvel {change:+.0f}% em 7 dias)"


def consolidated_until(data_cut: date, reporting_delay_days: int) -> date:
    """Última data considerada consolidada."""
    return data_cut - timedelta(days=reporting_delay_days)
