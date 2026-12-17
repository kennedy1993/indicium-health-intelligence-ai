"""Validador de qualidade de dados (TOOL 8 – Data Quality Validator).

Verifica completude, consistência, atualidade e limitações estatísticas da base,
retornando um relatório estruturado que acompanha toda resposta do agente.
"""

from __future__ import annotations

from datetime import date

import pandas as pd
from pydantic import BaseModel, Field

from src.data.database import CaseFilter, SragRepository

KEY_COLUMNS = ["dt_sintomas", "evolucao_cod", "uti_cod", "classificacao_final_cod", "uf_residencia", "idade_anos"]


class QualityIssue(BaseModel):
    """Um achado de qualidade."""

    severity: str  # info | warning | critical
    code: str
    message: str


class QualityReport(BaseModel):
    """Resultado consolidado da validação."""

    data_cut_date: date | None = None
    reference_today: date
    days_since_cut: int | None = None
    total_records: int = 0
    completeness_pct: dict[str, float] = Field(default_factory=dict)
    flag_counts: dict[str, int] = Field(default_factory=dict)
    reporting_delay_days: int
    consolidated_until: date | None = None
    issues: list[QualityIssue] = Field(default_factory=list)

    @property
    def has_critical(self) -> bool:
        """Indica se há achado crítico."""
        return any(i.severity == "critical" for i in self.issues)


def detect_reporting_delay(daily: pd.DataFrame, cut: date, delay_days: int) -> float | None:
    """Razão entre a média diária da janela não consolidada e das 4 semanas anteriores.

    Valores muito abaixo de 1 indicam atraso de notificação (subnotificação recente),
    e não necessariamente queda real de casos.
    """
    if daily.empty:
        return None
    s = daily.set_index(pd.to_datetime(daily["data"]))["casos"]
    cut_ts = pd.Timestamp(cut)
    recent = s[s.index > cut_ts - pd.Timedelta(days=delay_days)]
    base = s[(s.index <= cut_ts - pd.Timedelta(days=delay_days))
             & (s.index > cut_ts - pd.Timedelta(days=delay_days + 28))]
    if base.empty or base.mean() == 0:
        return None
    full_recent = recent.reindex(
        pd.date_range(cut_ts - pd.Timedelta(days=delay_days - 1), cut_ts), fill_value=0
    )
    return float(full_recent.mean() / base.mean())


class DataQualityValidator:
    """Executa verificações de qualidade sobre a base analítica."""

    def __init__(self, repo: SragRepository, reporting_delay_days: int, today: date | None = None):
        self.repo = repo
        self.delay = reporting_delay_days
        self.today = today or date.today()

    def run(self, f: CaseFilter | None = None) -> QualityReport:
        """Executa todas as verificações e devolve o relatório."""
        cut = self.repo.data_cut_date()
        report = QualityReport(
            data_cut_date=cut,
            reference_today=self.today,
            days_since_cut=(self.today - cut).days if cut else None,
            reporting_delay_days=self.delay,
            consolidated_until=(pd.Timestamp(cut) - pd.Timedelta(days=self.delay)).date() if cut else None,
        )
        report.total_records = self.repo.count_cases(f)

        profile = self.repo.quality_profile().set_index("coluna")["pct_nulos"]
        report.completeness_pct = {
            c: round(100 - float(profile.get(c, 100.0)), 2) for c in KEY_COLUMNS if c in profile
        }
        report.flag_counts = self.repo.flag_counts()

        # Atualidade -----------------------------------------------------
        if report.days_since_cut is not None and report.days_since_cut > 30:
            report.issues.append(QualityIssue(
                severity="warning", code="STALE_DATA",
                message=(f"A base tem data de corte em {cut:%d/%m/%Y} ({report.days_since_cut} dias "
                         "antes de hoje). Os indicadores descrevem o período da base, não a situação atual."),
            ))
        # Atraso de notificação -----------------------------------------
        ratio = detect_reporting_delay(self.repo.daily_counts(f), cut, self.delay)
        if ratio is not None and ratio < 0.8:
            report.issues.append(QualityIssue(
                severity="warning", code="REPORTING_DELAY",
                message=(f"Nos últimos {self.delay} dias antes do corte a média diária equivale a "
                         f"{ratio:.0%} das 4 semanas anteriores: padrão típico de atraso de notificação. "
                         f"Dados após {report.consolidated_until:%d/%m/%Y} são tratados como não consolidados."),
            ))
        # Completude ------------------------------------------------------
        evol = report.completeness_pct.get("evolucao_cod")
        if evol is not None and evol < 85:
            report.issues.append(QualityIssue(
                severity="warning", code="OUTCOME_INCOMPLETE",
                message=(f"Apenas {str(round(evol, 1)).replace(".", ",")}% dos casos têm evolução com código válido. Casos sem "
                         "desfecho são excluídos do denominador da proporção de óbitos (não são tratados como cura)."),
            ))
        uti = report.completeness_pct.get("uti_cod")
        if uti is not None and uti < 90:
            report.issues.append(QualityIssue(
                severity="info", code="ICU_FIELD_INCOMPLETE",
                message=f"Campo UTI preenchido com código válido em {str(round(uti, 1)).replace(".", ",")}% dos casos.",
            ))
        if report.flag_counts:
            total_flags = sum(report.flag_counts.values())
            report.issues.append(QualityIssue(
                severity="info", code="INCONSISTENCIES_FLAGGED",
                message=(f"{total_flags:,}".replace(",", ".") + " inconsistências de datas foram sinalizadas (registros mantidos): "
                         + ", ".join(f"{k}={v}" for k, v in sorted(report.flag_counts.items()))),
            ))
        # Recorte pequeno (estatística + LGPD) ----------------------------
        if f and report.total_records < 30:
            report.issues.append(QualityIssue(
                severity="warning", code="SMALL_SAMPLE",
                message=(f"Recorte com apenas {report.total_records} casos: variações percentuais "
                         "são instáveis e devem ser interpretadas com cautela."),
            ))
        if report.total_records == 0:
            report.issues.append(QualityIssue(
                severity="critical", code="NO_DATA", message="Nenhum caso encontrado no recorte solicitado.",
            ))
        return report
