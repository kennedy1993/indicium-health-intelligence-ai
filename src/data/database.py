"""Camada de persistência (DuckDB) e repositório de consultas autorizadas.

* A carga é atômica: os dados são gravados em uma tabela de staging e trocados
  dentro de uma transação, então uma falha nunca corrompe a tabela vigente.
* O repositório expõe SOMENTE consultas pré-definidas e parametrizadas. Não há
  método que aceite SQL arbitrário vindo do usuário ou do LLM.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path

import duckdb
import pandas as pd
from pydantic import BaseModel, Field, field_validator

from src.data.schema import UF_CODES

CASES_TABLE = "srag_casos"

DDL_METADATA = """
CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id VARCHAR PRIMARY KEY,
    started_at TIMESTAMP,
    finished_at TIMESTAMP,
    status VARCHAR,
    source_file VARCHAR,
    source_sha256 VARCHAR,
    data_version VARCHAR,
    rows_in BIGINT,
    rows_out BIGINT,
    report_json VARCHAR,
    error VARCHAR
);
CREATE TABLE IF NOT EXISTS data_versions (
    data_version VARCHAR PRIMARY KEY,
    source_sha256 VARCHAR,
    source_file VARCHAR,
    data_cut_date DATE,
    loaded_at TIMESTAMP,
    n_rows BIGINT,
    is_current BOOLEAN
);
"""


class CaseFilter(BaseModel):
    """Filtros permitidos (validados) para consultas aos casos."""

    uf: str | None = None
    cod_municipio: str | None = None
    faixa_etaria: str | None = None
    sexo: str | None = None
    start: date | None = None
    end: date | None = None

    @field_validator("uf")
    @classmethod
    def _valid_uf(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        v = v.upper().strip()
        if v not in UF_CODES:
            raise ValueError(f"UF inválida: {v}")
        return v

    @field_validator("cod_municipio")
    @classmethod
    def _valid_mun(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        if not v.isdigit() or len(v) not in (6, 7):
            raise ValueError("Código de município deve ter 6 ou 7 dígitos (IBGE).")
        return v[:6]

    @field_validator("sexo")
    @classmethod
    def _valid_sex(cls, v: str | None) -> str | None:
        if v in (None, ""):
            return None
        if v not in {"Masculino", "Feminino", "Ignorado"}:
            raise ValueError("Sexo deve ser Masculino, Feminino ou Ignorado.")
        return v

    def is_demographic_subset(self) -> bool:
        """Indica se há recorte demográfico/territorial fino (aplica regra de célula mínima)."""
        return any([self.cod_municipio, self.faixa_etaria, self.sexo])

    def describe(self) -> str:
        """Descrição legível do recorte."""
        parts = []
        if self.uf:
            parts.append(f"UF={self.uf}")
        if self.cod_municipio:
            parts.append(f"município={self.cod_municipio}")
        if self.faixa_etaria:
            parts.append(f"faixa={self.faixa_etaria}")
        if self.sexo:
            parts.append(f"sexo={self.sexo}")
        if self.start or self.end:
            parts.append(f"período={self.start or '…'}→{self.end or '…'}")
        return ", ".join(parts) or "Brasil, todo o período"


class QueryLog(BaseModel):
    """Registro de uma consulta executada (para auditoria)."""

    name: str
    params: dict = Field(default_factory=dict)
    rows: int = 0


class Database:
    """Gerencia o arquivo DuckDB."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connect(self, read_only: bool = False) -> Iterator[duckdb.DuckDBPyConnection]:
        """Abre conexão (somente leitura por padrão nas consultas analíticas)."""
        if read_only and not self.path.exists():
            raise FileNotFoundError(
                f"Banco {self.path} não encontrado. Execute 'python run.py etl' primeiro."
            )
        con = duckdb.connect(str(self.path), read_only=read_only)
        try:
            yield con
        finally:
            con.close()

    def exists(self) -> bool:
        """Verifica se o banco e a tabela de casos existem."""
        if not self.path.exists():
            return False
        with self.connect(read_only=True) as con:
            return bool(
                con.execute(
                    "SELECT count(*) FROM information_schema.tables WHERE table_name = ?",
                    [CASES_TABLE],
                ).fetchone()[0]
            )

    # ------------------------------------------------------------------ carga
    def init_metadata(self) -> None:
        """Cria tabelas de metadados (idempotente)."""
        with self.connect() as con:
            con.execute(DDL_METADATA)

    def is_version_loaded(self, sha256: str) -> bool:
        """Indica se uma versão do arquivo já foi carregada com sucesso."""
        self.init_metadata()
        with self.connect() as con:
            row = con.execute(
                "SELECT count(*) FROM data_versions WHERE source_sha256 = ? AND is_current",
                [sha256],
            ).fetchone()
        return bool(row[0]) and self.exists()

    def load_cases(
        self,
        df: pd.DataFrame,
        data_version: str,
        sha256: str,
        source_file: str,
        data_cut: str | None,
    ) -> None:
        """Carrega os casos de forma atômica (staging + swap em transação)."""
        self.init_metadata()
        with self.connect() as con:
            con.register("df_stage", df)
            con.execute("BEGIN TRANSACTION")
            try:
                con.execute(f"DROP TABLE IF EXISTS {CASES_TABLE}_staging")
                con.execute(f"CREATE TABLE {CASES_TABLE}_staging AS SELECT * FROM df_stage")
                con.execute(f"DROP VIEW IF EXISTS vw_casos_diarios")
                con.execute(f"DROP VIEW IF EXISTS vw_casos_mensais")
                con.execute(f"DROP TABLE IF EXISTS {CASES_TABLE}")
                con.execute(f"ALTER TABLE {CASES_TABLE}_staging RENAME TO {CASES_TABLE}")
                con.execute(
                    f"""
                    CREATE VIEW vw_casos_diarios AS
                    SELECT dt_sintomas AS data, uf_residencia, count(*) AS casos
                    FROM {CASES_TABLE} WHERE dt_sintomas IS NOT NULL
                    GROUP BY ALL
                    """
                )
                con.execute(
                    f"""
                    CREATE VIEW vw_casos_mensais AS
                    SELECT ano_mes_sintomas AS ano_mes, uf_residencia, count(*) AS casos,
                           sum(obito_srag::INT) AS obitos_srag
                    FROM {CASES_TABLE} WHERE dt_sintomas IS NOT NULL
                    GROUP BY ALL
                    """
                )
                # Índices para filtros frequentes (DuckDB usa ART indexes).
                con.execute(f"CREATE INDEX idx_dt ON {CASES_TABLE}(dt_sintomas)")
                con.execute(f"CREATE INDEX idx_uf ON {CASES_TABLE}(uf_residencia)")
                con.execute("UPDATE data_versions SET is_current = FALSE")
                con.execute(
                    "INSERT OR REPLACE INTO data_versions VALUES (?, ?, ?, ?, ?, ?, TRUE)",
                    [data_version, sha256, source_file, data_cut,
                     datetime.now(timezone.utc).replace(tzinfo=None), len(df)],
                )
                con.execute("COMMIT")
            except Exception:
                con.execute("ROLLBACK")
                raise
            finally:
                con.unregister("df_stage")

    def record_run(self, run: dict) -> None:
        """Registra (upsert) uma execução do pipeline."""
        self.init_metadata()
        with self.connect() as con:
            con.execute(
                "INSERT OR REPLACE INTO pipeline_runs VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                [
                    run["run_id"], run.get("started_at"), run.get("finished_at"),
                    run.get("status"), run.get("source_file"), run.get("source_sha256"),
                    run.get("data_version"), run.get("rows_in"), run.get("rows_out"),
                    json.dumps(run.get("report"), ensure_ascii=False, default=str),
                    run.get("error"),
                ],
            )


class SragRepository:
    """Consultas autorizadas e parametrizadas sobre os casos de SRAG."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.query_log: list[QueryLog] = []

    # -------------------------------------------------------------- helpers
    @staticmethod
    def _where(f: CaseFilter | None) -> tuple[str, list]:
        f = f or CaseFilter()
        clauses: list[str] = ["dt_sintomas IS NOT NULL"]
        params: list = []
        if f.uf:
            clauses.append("uf_residencia = ?")
            params.append(f.uf)
        if f.cod_municipio:
            clauses.append("cod_mun_residencia = ?")
            params.append(f.cod_municipio)
        if f.faixa_etaria:
            clauses.append("faixa_etaria = ?")
            params.append(f.faixa_etaria)
        if f.sexo:
            clauses.append("sexo = ?")
            params.append(f.sexo)
        if f.start:
            clauses.append("dt_sintomas >= ?")
            params.append(f.start)
        if f.end:
            clauses.append("dt_sintomas <= ?")
            params.append(f.end)
        return " AND ".join(clauses), params

    def _query(self, name: str, sql: str, params: list) -> pd.DataFrame:
        with self.db.connect(read_only=True) as con:
            df = con.execute(sql, params).df()
        self.query_log.append(
            QueryLog(name=name, params={"params": [str(p) for p in params]}, rows=len(df))
        )
        return df

    # ------------------------------------------------------------ consultas
    def data_version(self) -> dict:
        """Versão vigente dos dados (hash, data de corte, linhas)."""
        df = self._query(
            "data_version",
            "SELECT * FROM data_versions WHERE is_current ORDER BY loaded_at DESC LIMIT 1",
            [],
        )
        if df.empty:
            return {}
        rec = df.iloc[0].to_dict()
        rec["data_cut_date"] = pd.Timestamp(rec["data_cut_date"]).date()
        rec["loaded_at"] = str(rec["loaded_at"])
        return rec

    def data_cut_date(self) -> date:
        """Data de corte (última digitação) – referência temporal dos indicadores."""
        version = self.data_version()
        if version:
            return version["data_cut_date"]
        df = self._query("data_cut", f"SELECT max(dt_digitacao) AS d FROM {CASES_TABLE}", [])
        return pd.Timestamp(df["d"].iloc[0]).date()

    def count_cases(self, f: CaseFilter | None = None) -> int:
        """Total de casos no recorte."""
        where, params = self._where(f)
        df = self._query("count_cases", f"SELECT count(*) AS n FROM {CASES_TABLE} WHERE {where}", params)
        return int(df["n"].iloc[0])

    def daily_counts(self, f: CaseFilter | None = None) -> pd.DataFrame:
        """Casos por data de primeiros sintomas."""
        where, params = self._where(f)
        return self._query(
            "daily_counts",
            f"SELECT dt_sintomas AS data, count(*) AS casos FROM {CASES_TABLE} "
            f"WHERE {where} GROUP BY 1 ORDER BY 1",
            params,
        )

    def outcome_counts(self, f: CaseFilter | None = None) -> dict[str, int]:
        """Contagens para a proporção de óbitos (desfecho conhecido)."""
        where, params = self._where(f)
        df = self._query(
            "outcome_counts",
            f"""SELECT count(*) AS total,
                       sum(desfecho_conhecido::INT) AS desfecho_conhecido,
                       sum(obito_srag::INT) AS obitos_srag,
                       sum(obito_outras_causas::INT) AS obitos_outras,
                       sum((evolucao_cod = '1')::INT) AS curas,
                       sum((evolucao_cod = '9')::INT) AS ignorados
                FROM {CASES_TABLE} WHERE {where}""",
            params,
        )
        return {k: int(v or 0) for k, v in df.iloc[0].to_dict().items()}

    def icu_use_counts(self, f: CaseFilter | None = None) -> dict[str, int]:
        """Casos internados em UTI entre os casos com informação de UTI (auxiliar)."""
        where, params = self._where(f)
        df = self._query(
            "icu_use_counts",
            f"""SELECT sum(uti_sim::INT) AS uti_sim, sum(uti_informado::INT) AS uti_informado,
                       count(*) AS total
                FROM {CASES_TABLE} WHERE {where}""",
            params,
        )
        return {k: int(v or 0) for k, v in df.iloc[0].to_dict().items()}

    def vaccination_status_counts(self, f: CaseFilter | None = None) -> dict[str, int]:
        """Status vacinal registrado entre os CASOS (não é cobertura populacional)."""
        where, params = self._where(f)
        df = self._query(
            "vaccination_status_counts",
            f"""SELECT sum((vacina_gripe_cod = '1')::INT) AS gripe_sim,
                       sum((vacina_gripe_cod IN ('1','2'))::INT) AS gripe_informado,
                       sum((vacina_covid_cod = '1')::INT) AS covid_sim,
                       sum((vacina_covid_cod IN ('1','2'))::INT) AS covid_informado,
                       count(*) AS total
                FROM {CASES_TABLE} WHERE {where}""",
            params,
        )
        return {k: int(v or 0) for k, v in df.iloc[0].to_dict().items()}

    def classification_breakdown(self, f: CaseFilter | None = None) -> pd.DataFrame:
        """Distribuição por classificação final (etiologia)."""
        where, params = self._where(f)
        return self._query(
            "classification_breakdown",
            f"SELECT classificacao_final, count(*) AS casos FROM {CASES_TABLE} "
            f"WHERE {where} GROUP BY 1 ORDER BY 2 DESC",
            params,
        )

    def age_breakdown(self, f: CaseFilter | None = None) -> pd.DataFrame:
        """Distribuição por faixa etária."""
        where, params = self._where(f)
        return self._query(
            "age_breakdown",
            f"SELECT faixa_etaria, count(*) AS casos, sum(obito_srag::INT) AS obitos_srag "
            f"FROM {CASES_TABLE} WHERE {where} GROUP BY 1 ORDER BY 1",
            params,
        )

    def filter_options(self) -> dict[str, list]:
        """Valores disponíveis para os filtros da interface."""
        ufs = self._query(
            "filter_ufs",
            f"SELECT DISTINCT uf_residencia AS v FROM {CASES_TABLE} WHERE uf_residencia IS NOT NULL ORDER BY 1",
            [],
        )["v"].tolist()
        ages = self._query(
            "filter_ages", f"SELECT DISTINCT faixa_etaria AS v FROM {CASES_TABLE} ORDER BY 1", []
        )["v"].tolist()
        return {"ufs": ufs, "faixas": ages, "sexos": ["Masculino", "Feminino", "Ignorado"]}

    def municipalities(self, uf: str) -> pd.DataFrame:
        """Municípios de residência de uma UF (código + nome)."""
        uf = CaseFilter(uf=uf).uf
        return self._query(
            "municipalities",
            f"SELECT cod_mun_residencia AS codigo, any_value(municipio_residencia) AS nome "
            f"FROM {CASES_TABLE} WHERE uf_residencia = ? AND cod_mun_residencia IS NOT NULL "
            f"GROUP BY 1 ORDER BY 2",
            [uf],
        )

    def quality_profile(self) -> pd.DataFrame:
        """Percentual de nulos por coluna da tabela analítica."""
        with self.db.connect(read_only=True) as con:
            cols = [r[0] for r in con.execute(f"DESCRIBE {CASES_TABLE}").fetchall()]
            exprs = ", ".join(f'avg(("{c}" IS NULL)::INT) AS "{c}"' for c in cols)
            row = con.execute(f"SELECT {exprs} FROM {CASES_TABLE}").df().iloc[0]
        self.query_log.append(QueryLog(name="quality_profile", rows=len(cols)))
        return pd.DataFrame({"coluna": row.index, "pct_nulos": (row.values * 100).round(2)})

    def flag_counts(self) -> dict[str, int]:
        """Contagem de registros com flags de qualidade."""
        df = self._query(
            "flag_counts",
            f"SELECT flags_qualidade, count(*) AS n FROM {CASES_TABLE} "
            f"WHERE flags_qualidade IS NOT NULL GROUP BY 1",
            [],
        )
        counts: dict[str, int] = {}
        for flags, n in zip(df["flags_qualidade"], df["n"]):
            for flag in str(flags).strip(";").split(";"):
                counts[flag] = counts.get(flag, 0) + int(n)
        return counts

    def pipeline_history(self, limit: int = 20) -> pd.DataFrame:
        """Histórico de execuções do pipeline."""
        return self._query(
            "pipeline_history",
            "SELECT run_id, started_at, finished_at, status, data_version, rows_in, rows_out, error "
            "FROM pipeline_runs ORDER BY started_at DESC LIMIT ?",
            [limit],
        )
