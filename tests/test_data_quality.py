"""Testes de ETL, qualidade de dados e banco (dados sintéticos)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from src.data import cleaning as C
from src.data.database import CaseFilter, SragRepository
from src.data.ingestion import SchemaValidationError, validate_structure
from src.data.pipeline import run_etl
from src.data.schema import EXCLUSION_GROUPS, KEPT_SOURCE_COLUMNS, REQUIRED_COLUMNS
from src.data.validation import DataQualityValidator

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ datas
class TestDates:
    def test_iso_is_not_day_month_swapped(self):
        s, invalid = C.parse_dates(pd.Series(["2025-06-12"]))
        assert s.iloc[0] == pd.Timestamp("2025-06-12")  # 12 de junho, não 6 de dezembro
        assert invalid == 0

    def test_brazilian_and_timestamp_formats(self):
        s, _ = C.parse_dates(pd.Series(["26/07/2022", "2025-05-14 00:00:00.000000000"]))
        assert list(s) == [pd.Timestamp("2022-07-26"), pd.Timestamp("2025-05-14")]

    def test_invalid_and_impossible_dates(self):
        s, invalid = C.parse_dates(pd.Series(["2202-06-07", "1695-01-17", "abc", "2025-02-30", ""]),
                                   max_date=pd.Timestamp("2025-06-26"))
        assert s.isna().all()
        assert invalid == 4  # vazio não conta como inválido

    def test_missing_preserved(self):
        s, invalid = C.parse_dates(pd.Series(["", None]))
        assert s.isna().all() and invalid == 0


# ------------------------------------------------------------- categorias
class TestCategories:
    def test_decode_and_invalid_code(self):
        labels, codes, invalid = C.decode_category(pd.Series(["1", "2", "7", "", "9.0000000000"]),
                                                   {"1": "Sim", "2": "Não", "9": "Ignorado"})
        assert list(labels) == ["Sim", "Não", C.INVALID_CODE_LABEL, C.DEFAULT_MISSING_LABEL, "Ignorado"]
        assert invalid == 1
        assert pd.isna(codes.iloc[2])

    def test_age_conversion(self):
        years, invalid = C.age_in_years(pd.Series(["6", "30", "200", "x"]), pd.Series(["2", "3", "3", "3"]))
        assert years.iloc[0] == pytest.approx(0.5)
        assert years.iloc[1] == 30
        assert pd.isna(years.iloc[2]) and invalid == 1
        assert pd.isna(years.iloc[3])

    def test_age_band(self):
        bands = C.age_band(pd.Series([0.2, 4, 65, None]))
        assert list(bands) == ["<1 ano", "1-4 anos", "60-79 anos", C.DEFAULT_MISSING_LABEL]

    def test_pseudonymization(self):
        h = C.pseudonymize(pd.Series(["123", "123", "456"]), "s")
        assert h.iloc[0] == h.iloc[1] != h.iloc[2]
        assert "123" not in h.iloc[0]
        assert C.pseudonymize(pd.Series(["123"]), "outro").iloc[0] != h.iloc[0]


# -------------------------------------------------------------- transformação
def _raw(rows: list[dict]) -> pd.DataFrame:
    base = {c: "" for c in KEPT_SOURCE_COLUMNS}
    return pd.DataFrame([base | r for r in rows]).astype(str)


class TestTransform:
    def test_duplicates_removed_with_latest_version_kept(self):
        raw = _raw([
            {"NU_NOTIFIC": "1", "DT_SIN_PRI": "2025-01-01", "DT_DIGITA": "2025-01-02", "EVOLUCAO": "", "TP_IDADE": "3", "NU_IDADE_N": "30"},
            {"NU_NOTIFIC": "1", "DT_SIN_PRI": "2025-01-01", "DT_DIGITA": "2025-01-10", "EVOLUCAO": "2", "TP_IDADE": "3", "NU_IDADE_N": "30"},
            {"NU_NOTIFIC": "2", "DT_SIN_PRI": "2025-01-03", "DT_DIGITA": "2025-01-04", "EVOLUCAO": "1", "TP_IDADE": "3", "NU_IDADE_N": "30"},
            {"NU_NOTIFIC": "2", "DT_SIN_PRI": "2025-01-03", "DT_DIGITA": "2025-01-04", "EVOLUCAO": "1", "TP_IDADE": "3", "NU_IDADE_N": "30"},
        ])
        out, rep = C.transform(raw, "s")
        assert rep.exact_duplicates_removed == 1
        assert rep.id_duplicates_removed == 1
        assert len(out) == 2
        assert bool(out.sort_values("dt_sintomas").iloc[0]["obito_srag"]) is True

    def test_missing_outcome_is_not_cure(self):
        raw = _raw([{"NU_NOTIFIC": "1", "DT_SIN_PRI": "2025-01-01", "DT_DIGITA": "2025-01-02",
                     "EVOLUCAO": "", "TP_IDADE": "3", "NU_IDADE_N": "40"}])
        out, _ = C.transform(raw, "s")
        assert out.loc[0, "evolucao"] == "Sem desfecho registrado"
        assert not out.loc[0, "desfecho_conhecido"]
        assert not out.loc[0, "obito_srag"]

    def test_records_with_missing_fields_are_kept(self):
        raw = _raw([{"NU_NOTIFIC": str(i), "DT_SIN_PRI": "2025-01-01", "DT_DIGITA": "2025-01-02"} for i in range(5)])
        out, rep = C.transform(raw, "s")
        assert len(out) == 5 and rep.output_rows == 5

    def test_inconsistency_flagged_not_dropped(self):
        raw = _raw([{"NU_NOTIFIC": "1", "DT_SIN_PRI": "2025-01-10", "DT_INTERNA": "2025-01-01",
                     "DT_DIGITA": "2025-01-12"}])
        out, rep = C.transform(raw, "s")
        assert "internacao_antes_sintomas" in out.loc[0, "flags_qualidade"]
        assert rep.inconsistencies["internacao_antes_sintomas"] == 1

    def test_no_raw_identifier_in_output(self):
        raw = _raw([{"NU_NOTIFIC": "31735451969802", "DT_SIN_PRI": "2025-01-01", "DT_DIGITA": "2025-01-02"}])
        out, _ = C.transform(raw, "s")
        assert "NU_NOTIFIC" not in out.columns and "DT_NASC" not in out.columns
        assert "31735451969802" not in out.to_csv()


# ------------------------------------------------------------------ esquema
class TestSchema:
    def test_kept_and_excluded_do_not_overlap(self):
        excluded = {c for _, cols in EXCLUSION_GROUPS.values() for c in cols}
        assert not excluded & set(KEPT_SOURCE_COLUMNS)

    def test_missing_required_column(self):
        with pytest.raises(SchemaValidationError):
            validate_structure([c for c in REQUIRED_COLUMNS if c != "EVOLUCAO"])

    @pytest.mark.skipif(not list(ROOT.glob("INFLUD*.csv")), reason="CSV original não disponível")
    def test_every_real_column_is_documented(self):
        from src.data.ingestion import read_header

        header = read_header(sorted(ROOT.glob("INFLUD*.csv"))[-1])
        excluded = {c for _, cols in EXCLUSION_GROUPS.values() for c in cols}
        undocumented = [c for c in header if c not in excluded and c not in KEPT_SOURCE_COLUMNS]
        assert undocumented == []


# --------------------------------------------------------------- ETL + banco
class TestEtlAndDatabase:
    def test_etl_report(self, etl_run):
        assert etl_run["status"] == "success"
        tr = etl_run["report"]["transform"]
        assert tr["exact_duplicates_removed"] == 1
        assert tr["invalid_dates"]["dt_internacao"] >= 1
        assert tr["data_cut_date"] == "2025-06-26"

    def test_etl_is_idempotent(self, settings, etl_run):
        again = run_etl(settings)
        assert again["status"] == "skipped_already_loaded"

    def test_queries(self, ctx):
        repo: SragRepository = ctx.repo
        total = repo.count_cases()
        assert total == 3000
        assert repo.count_cases(CaseFilter(uf="SP")) < total
        outcomes = repo.outcome_counts()
        assert outcomes["desfecho_conhecido"] == outcomes["curas"] + outcomes["obitos_srag"] + outcomes["obitos_outras"]
        assert repo.data_cut_date().isoformat() == "2025-06-26"
        assert {"data", "casos"} <= set(repo.daily_counts().columns)
        assert repo.query_log  # consultas registradas para auditoria

    def test_free_text_not_loaded(self, ctx):
        cols = set(ctx.repo.quality_profile()["coluna"])
        assert not {"outro_des", "OUTRO_DES", "dt_nasc"} & cols

    def test_invalid_filter_rejected(self):
        with pytest.raises(ValueError):
            CaseFilter(uf="XX")
        with pytest.raises(ValueError):
            CaseFilter(cod_municipio="12a")

    def test_repository_has_no_arbitrary_sql(self, ctx):
        public = [m for m in dir(ctx.repo) if not m.startswith("_")]
        assert not any(m in public for m in ("execute", "sql", "raw_query", "query"))

    def test_quality_validator(self, ctx):
        from datetime import date

        rep = DataQualityValidator(ctx.repo, 14, today=date(2026, 12, 17)).run()
        codes = {i.code for i in rep.issues}
        assert "STALE_DATA" in codes
        assert rep.consolidated_until.isoformat() == "2025-06-12"
        assert 0 < rep.completeness_pct["evolucao_cod"] < 100


# ------------------------------------------------- configuração e extratos
class TestSettingsAndExternal:
    def test_empty_env_values_are_unset(self, monkeypatch):
        from src.config.settings import DEFAULT_SALT, Settings

        for k in ("PSEUDONYMIZATION_SALT", "ICU_CAPACITY_FILE", "RAW_DATA_PATH", "LLM_API_KEY"):
            monkeypatch.setenv(k, "")
        s = Settings(_env_file=None)
        assert s.pseudonymization_salt.get_secret_value() == DEFAULT_SALT
        assert s.icu_capacity_file is None and s.raw_data_path is None and s.llm_api_key is None
        assert not s.llm_enabled

    def test_example_templates_have_no_values(self):
        from src.data.external import load_icu_capacity, load_vaccination

        icu = ROOT / "data" / "external" / "icu_capacity.example.csv"
        vac = ROOT / "data" / "external" / "vaccination_coverage.example.csv"
        assert load_icu_capacity(icu, "Brasil") is None
        assert load_vaccination(vac) is None

    def test_official_extract_loaded(self, tmp_path):
        from src.data.external import load_icu_capacity, load_vaccination

        icu = tmp_path / "icu.csv"
        icu.write_text("reference_date,scope,occupied_beds,total_beds,source\n"
                       "2025-06-01,SP,10,20,Fonte sintética\n2025-06-20,SP,15,20,Fonte sintética\n", encoding="utf-8")
        cap = load_icu_capacity(icu, "SP")
        assert cap.occupied_beds == 15 and load_icu_capacity(icu, "RJ") is None
        vac = tmp_path / "vac.csv"
        vac.write_text("metric_type,vaccinated,eligible_population,vaccine,target_group,reference_date,"
                       "source,population_source\ndoses_aplicadas,90,100,Influenza,60+,2025-06-01,Sintética,Sintética\n", encoding="utf-8")
        assert load_vaccination(vac).metric_type == "doses_aplicadas"


def test_env_example_has_no_secrets():
    """O .env.example é publicado: chaves e salt devem estar vazios."""
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    values = dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))
    for key in ("LLM_API_KEY", "NEWS_API_KEY", "PSEUDONYMIZATION_SALT"):
        assert values.get(key, "").strip() == "", f"{key} preenchida no .env.example"
