"""Testes dos indicadores epidemiológicos e agregações (dados sintéticos)."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from src.analytics import aggregations as A
from src.analytics import indicators as I

CUT = date(2025, 6, 26)


def daily_frame(values: dict[date, int]) -> pd.DataFrame:
    return pd.DataFrame({"data": pd.to_datetime(list(values)), "casos": list(values.values())})


def constant_series(start: date, end: date, value: int) -> dict[date, int]:
    return {start + timedelta(days=i): value for i in range((end - start).days + 1)}


# ---------------------------------------------------------------- básicos
class TestPercentChange:
    def test_increase(self):
        assert I.percent_change(150, 100) == pytest.approx(50.0)

    def test_decrease(self):
        assert I.percent_change(50, 100) == pytest.approx(-50.0)

    def test_previous_zero_is_undefined(self):
        assert I.percent_change(10, 0) is None
        assert I.percent_change(0, 0) is None

    def test_negative_counts_rejected(self):
        with pytest.raises(ValueError):
            I.percent_change(-1, 10)


class TestSafeProportion:
    def test_basic(self):
        assert I.safe_proportion(1, 4) == pytest.approx(25.0)

    def test_zero_denominator(self):
        assert I.safe_proportion(0, 0) is None

    def test_numerator_above_denominator_rejected(self):
        with pytest.raises(ValueError):
            I.safe_proportion(5, 4)


# ---------------------------------------------------------- taxa de aumento
class TestCaseGrowth:
    def test_seven_day_growth_consolidated_window(self):
        values = constant_series(date(2025, 4, 1), CUT, 10)
        end = CUT - timedelta(days=14)
        for i in range(7):  # janela atual (consolidada) com 20 casos/dia
            values[end - timedelta(days=i)] = 20
        res = I.case_growth(daily_frame(values), CUT, 7, 14)
        assert res.status == "disponivel"
        assert res.value == pytest.approx(100.0)
        assert res.period_end == end
        assert res.period_start == end - timedelta(days=6)
        assert res.comparison_end == end - timedelta(days=7)
        assert res.extras["casos_periodo_atual"] == 140
        assert res.extras["casos_periodo_anterior"] == 70

    def test_thirty_day_window(self):
        values = constant_series(date(2025, 1, 1), CUT, 5)
        res = I.case_growth(daily_frame(values), CUT, 30, 14)
        assert res.value == pytest.approx(0.0)
        assert (res.period_end - res.period_start).days == 29

    def test_non_consolidated_tail_is_ignored(self):
        values = constant_series(date(2025, 3, 1), CUT, 10)
        for i in range(7):  # queda artificial por atraso de notificação
            values[CUT - timedelta(days=i)] = 0
        consolidated = I.case_growth(daily_frame(values), CUT, 7, 14, consolidated=True)
        raw = I.case_growth(daily_frame(values), CUT, 7, 14, consolidated=False)
        assert consolidated.value == pytest.approx(0.0)
        assert raw.value == pytest.approx(-100.0)
        assert any("ATENÇÃO" in n for n in raw.notes)

    def test_previous_period_zero(self):
        values = constant_series(date(2025, 1, 1), CUT, 0)
        end = CUT - timedelta(days=14)
        values[end] = 5
        res = I.case_growth(daily_frame(values), CUT, 7, 14)
        assert res.status == "dados_insuficientes"
        assert res.value is None
        assert res.extras["variacao_absoluta"] == 5

    def test_window_before_coverage(self):
        values = constant_series(CUT - timedelta(days=20), CUT, 3)
        res = I.case_growth(daily_frame(values), CUT, 30, 14)
        assert res.status == "dados_insuficientes"

    def test_empty_series(self):
        res = I.case_growth(pd.DataFrame(columns=["data", "casos"]), CUT, 7, 14)
        assert res.status == "dados_insuficientes"

    def test_invalid_window(self):
        with pytest.raises(ValueError):
            I.case_growth(daily_frame({CUT: 1}), CUT, 0, 14)


# ------------------------------------------------------------ mortalidade
class TestCaseFatality:
    def test_excludes_unknown_outcomes_from_denominator(self):
        outcomes = {"total": 1000, "desfecho_conhecido": 800, "obitos_srag": 80, "obitos_outras": 20}
        res = I.case_fatality(outcomes, CUT)
        assert res.value == pytest.approx(10.0)  # 80/800, e NÃO 80/1000
        assert res.denominator == 800
        assert res.extras["casos_sem_desfecho_ou_ignorado"] == 200
        assert res.extras["proporcao_obitos_todas_causas_pct"] == pytest.approx(12.5)

    def test_no_known_outcome(self):
        res = I.case_fatality({"total": 10, "desfecho_conhecido": 0, "obitos_srag": 0}, CUT)
        assert res.status == "dados_insuficientes"
        assert res.value is None

    def test_population_rate(self):
        res = I.population_mortality_rate(50, 1_000_000, 2025, "IBGE", CUT, None, CUT, "Brasil")
        assert res.value == pytest.approx(5.0)
        assert res.unit == "por 100 mil hab."

    def test_population_rate_without_population(self):
        res = I.population_mortality_rate(50, None, None, "IBGE", CUT, None, CUT, "Brasil")
        assert res.status == "indisponivel"


# ------------------------------------------------------------------- UTI
class TestIcu:
    def test_unavailable_without_official_source(self):
        res = I.icu_occupancy(None, CUT)
        assert res.status == "indisponivel"
        assert res.value is None
        assert "capacidade" in res.notes[0]

    def test_valid_capacity(self):
        cap = I.IcuCapacityData(occupied_beds=75, total_beds=100, reference_date=CUT, source="CNES teste")
        res = I.icu_occupancy(cap, CUT)
        assert res.status == "disponivel" and res.value == pytest.approx(75.0)

    def test_inconsistent_capacity(self):
        cap = I.IcuCapacityData(occupied_beds=120, total_beds=100, reference_date=CUT, source="x")
        assert I.icu_occupancy(cap, CUT).status == "dados_insuficientes"

    def test_zero_beds_rejected_by_validation(self):
        with pytest.raises(ValueError):
            I.IcuCapacityData(occupied_beds=0, total_beds=0, reference_date=CUT, source="x")

    def test_auxiliary_icu_share_is_labeled(self):
        res = I.icu_admission_proportion({"uti_sim": 30, "uti_informado": 100}, CUT)
        assert res.value == pytest.approx(30.0)
        assert "NÃO é ocupação" in res.name


# --------------------------------------------------------------- vacinação
class TestVaccination:
    def _data(self, **kw):
        base = dict(metric_type="pessoas_vacinadas", vaccinated=600, eligible_population=1000,
                    vaccine="Influenza", target_group="60+", reference_date=CUT, source="SI-PNI teste",
                    population_source="IBGE teste")
        base.update(kw)
        return I.VaccinationData(**base)

    def test_unavailable(self):
        assert I.vaccination_coverage(None, CUT).status == "indisponivel"

    def test_persons(self):
        res = I.vaccination_coverage(self._data(), CUT)
        assert res.value == pytest.approx(60.0)

    def test_doses_are_not_people(self):
        res = I.vaccination_coverage(self._data(metric_type="doses_aplicadas", vaccinated=3000), CUT)
        assert res.status == "dados_insuficientes"
        assert res.value is None

    def test_above_100_flagged(self):
        res = I.vaccination_coverage(self._data(vaccinated=1100), CUT)
        assert res.value == pytest.approx(110.0)
        assert any("acima de 100%" in n for n in res.notes)

    def test_status_among_cases_is_auxiliary(self):
        res = I.vaccination_status_among_cases({"gripe_sim": 1, "gripe_informado": 4}, CUT)
        assert res.value == pytest.approx(25.0)
        assert "NÃO é cobertura" in res.name


# ------------------------------------------------------------- agregações
class TestAggregations:
    def test_daily_series_zero_fill_and_status(self):
        values = {CUT - timedelta(days=40): 3, CUT - timedelta(days=5): 2}
        ds = A.daily_series(daily_frame(values), CUT, 30, 14)
        assert len(ds) == 30
        assert ds["casos"].sum() == 2
        assert (ds["casos"] == 0).sum() == 29  # dias sem registro = zero (dentro da cobertura)
        assert set(ds["status"]) == {"consolidado", "nao_consolidado"}
        assert ds[ds["status"] == "nao_consolidado"]["media_movel_7d"].isna().all()

    def test_daily_series_outside_coverage_is_not_zero(self):
        values = {CUT - timedelta(days=10): 4}
        ds = A.daily_series(daily_frame(values), CUT, 30, 14)
        nocov = ds[ds["status"] == "sem_cobertura"]
        assert len(nocov) == 19 and nocov["casos"].isna().all()

    def test_monthly_series(self):
        values = constant_series(date(2024, 12, 29), CUT, 1)
        ms = A.monthly_series(daily_frame(values), CUT, 12, 14)
        assert len(ms) == 12
        status = dict(zip(ms["ano_mes"], ms["status"]))
        assert status["2024-07"] == "sem_cobertura"
        assert status["2024-12"] == "parcial"
        assert status["2025-06"] == "nao_consolidado"
        assert status["2025-03"] == "consolidado"
        # Variação não é calculada contra mês parcial
        assert pd.isna(ms.set_index("ano_mes").loc["2025-01", "variacao_mensal_pct"])
        assert ms.set_index("ano_mes").loc["2025-03", "variacao_mensal_pct"] == pytest.approx(10.7, abs=0.1)

    def test_trend_label(self):
        values = constant_series(date(2025, 4, 1), CUT, 10)
        ds = A.daily_series(daily_frame(values), CUT, 30, 14)
        assert A.trend_label(ds).startswith("estabilidade")
