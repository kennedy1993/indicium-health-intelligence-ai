"""Etapa de TRANSFORMAÇÃO do pipeline ETL.

Regras documentadas em ``docs/METHODOLOGY.md``. Princípios:

* Nenhum registro é descartado por ter campos ausentes.
* Ausência é preservada como ausência (ex.: caso sem desfecho NÃO vira "cura").
* Datas são convertidas com formato explícito; datas impossíveis viram nulo e
  são contabilizadas no relatório de transformação.
* Identificadores são pseudonimizados; colunas não necessárias não são carregadas.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from src.data.schema import (
    AGE_BANDS,
    DEATH_OTHER_CODE,
    DEATH_SRAG_CODE,
    KEPT_COLUMNS,
    OUTCOME_KNOWN_CODES,
    UF_CODES,
)

MIN_PLAUSIBLE_DATE = pd.Timestamp("2019-01-01")
MAX_AGE_YEARS = 120

DATE_COLUMNS = [c.target for c in KEPT_COLUMNS if c.kind == "date"]

#: Rótulo atribuído a campos vazios por coluna (ausência explícita).
MISSING_LABELS: dict[str, str] = {
    "evolucao": "Sem desfecho registrado",
    "classificacao_final": "Em investigação/sem classificação",
}
DEFAULT_MISSING_LABEL = "Não informado"
INVALID_CODE_LABEL = "Código inválido"


@dataclass
class TransformReport:
    """Contabiliza o efeito de cada regra de transformação (auditoria)."""

    input_rows: int = 0
    output_rows: int = 0
    exact_duplicates_removed: int = 0
    id_duplicates_removed: int = 0
    invalid_dates: dict[str, int] = field(default_factory=dict)
    invalid_codes: dict[str, int] = field(default_factory=dict)
    invalid_ages: int = 0
    invalid_ufs: int = 0
    inconsistencies: dict[str, int] = field(default_factory=dict)
    data_cut_date: str | None = None

    def to_dict(self) -> dict:
        """Serializa para JSON."""
        return self.__dict__.copy()


# --------------------------------------------------------------------------
# Funções unitárias (testáveis isoladamente)
# --------------------------------------------------------------------------
def normalize_text(series: pd.Series) -> pd.Series:
    """Remove espaços extras e converte strings vazias em ``NA``."""
    s = series.astype("string").str.strip().str.replace(r"\s+", " ", regex=True)
    return s.mask(s == "", pd.NA)


def parse_dates(
    series: pd.Series,
    max_date: pd.Timestamp | None = None,
    min_date: pd.Timestamp = MIN_PLAUSIBLE_DATE,
) -> tuple[pd.Series, int]:
    """Converte datas com formatos explícitos e invalida valores impossíveis.

    Formatos aceitos (verificados no arquivo): ``AAAA-MM-DD``, timestamp
    ``AAAA-MM-DD HH:MM:SS[.f]`` (truncado para a data) e ``DD/MM/AAAA``.
    ``dayfirst`` genérico NÃO é usado, pois inverte dia/mês em datas ISO.

    Returns:
        Série de datas (``datetime64``) e quantidade de valores não vazios
        que foram invalidados (formato inválido ou fora do intervalo plausível).
    """
    s = normalize_text(series)
    present = s.notna()
    iso_prefix = s.str.extract(r"^(\d{4}-\d{2}-\d{2})", expand=False)
    parsed = pd.to_datetime(iso_prefix, format="%Y-%m-%d", errors="coerce")
    br_mask = parsed.isna() & s.str.match(r"^\d{2}/\d{2}/\d{4}$", na=False)
    if br_mask.any():
        parsed.loc[br_mask] = pd.to_datetime(s[br_mask], format="%d/%m/%Y", errors="coerce")
    out_of_range = parsed < min_date
    if max_date is not None:
        out_of_range |= parsed > max_date
    parsed = parsed.mask(out_of_range)
    invalid = int((present & parsed.isna()).sum())
    return parsed.astype("datetime64[ns]"), invalid


def decode_category(
    series: pd.Series, mapping: dict[str, str], missing_label: str = DEFAULT_MISSING_LABEL
) -> tuple[pd.Series, pd.Series, int]:
    """Decodifica códigos oficiais.

    Aceita códigos numéricos com sufixo decimal (ex.: ``"9.0000000000"``).

    Returns:
        (rótulos, códigos normalizados, quantidade de códigos inválidos)
    """
    s = normalize_text(series)
    codes = s.str.replace(r"\.0+$", "", regex=True)
    labels = codes.map(mapping)
    invalid_mask = codes.notna() & labels.isna()
    labels = labels.mask(invalid_mask, INVALID_CODE_LABEL).fillna(missing_label)
    codes = codes.mask(invalid_mask, pd.NA)
    return labels.astype("string"), codes.astype("string"), int(invalid_mask.sum())


def age_in_years(value: pd.Series, unit_code: pd.Series) -> tuple[pd.Series, int]:
    """Converte idade (valor + unidade dia/mês/ano) para anos (float).

    Idades negativas ou acima de ``MAX_AGE_YEARS`` são invalidadas.
    """
    v = pd.to_numeric(normalize_text(value), errors="coerce")
    factor = normalize_text(unit_code).map({"1": 1 / 365.25, "2": 1 / 12, "3": 1.0})
    years = (v * pd.to_numeric(factor, errors="coerce")).astype("float64")
    invalid_mask = years.notna() & ((years < 0) | (years > MAX_AGE_YEARS))
    return years.mask(invalid_mask), int(invalid_mask.sum())


def age_band(years: pd.Series) -> pd.Series:
    """Classifica idade em faixas etárias padronizadas."""
    labels = pd.Series(pd.NA, index=years.index, dtype="string")
    for low, high, label in AGE_BANDS:
        labels = labels.mask((years >= low) & (years < high), label)
    return labels.fillna(DEFAULT_MISSING_LABEL)


def pseudonymize(series: pd.Series, salt: str) -> pd.Series:
    """Pseudonimiza identificadores com SHA-256 + salt (irreversível sem o salt)."""
    def _hash(x: object) -> str | None:
        if x is None or x is pd.NA or (isinstance(x, float) and np.isnan(x)):
            return None
        return hashlib.sha256(f"{salt}:{x}".encode()).hexdigest()[:24]

    return normalize_text(series).map(_hash).astype("string")


def normalize_place_name(series: pd.Series) -> pd.Series:
    """Padroniza nomes de municípios (maiúsculas, sem espaços duplicados)."""
    s = normalize_text(series).str.upper()
    return s.map(lambda x: re.sub(r"\s+", " ", x) if isinstance(x, str) else x).astype("string")


# --------------------------------------------------------------------------
# Transformação completa
# --------------------------------------------------------------------------
def transform(raw: pd.DataFrame, salt: str) -> tuple[pd.DataFrame, TransformReport]:
    """Aplica todas as regras de transformação documentadas.

    Args:
        raw: DataFrame bruto (todas as colunas como texto).
        salt: segredo usado na pseudonimização do identificador.

    Returns:
        DataFrame analítico e relatório das regras aplicadas.
    """
    report = TransformReport(input_rows=len(raw))
    df = raw.copy()

    # R1 – Duplicidades exatas (linha inteira idêntica).
    before = len(df)
    df = df.drop_duplicates()
    report.exact_duplicates_removed = before - len(df)

    # R2 – Duplicidades pelo identificador: mantém a versão digitada mais recente.
    if "NU_NOTIFIC" in df.columns:
        before = len(df)
        df = (
            df.assign(_dig=pd.to_datetime(df["DT_DIGITA"].str[:10], format="%Y-%m-%d", errors="coerce"))
            .sort_values("_dig")
            .drop_duplicates(subset="NU_NOTIFIC", keep="last")
            .drop(columns="_dig")
            .sort_index()
        )
        report.id_duplicates_removed = before - len(df)

    # Data de corte = maior data de digitação válida (não a data de hoje).
    digita, _ = parse_dates(df["DT_DIGITA"])
    data_cut = digita.max()
    report.data_cut_date = None if pd.isna(data_cut) else data_cut.date().isoformat()

    out = pd.DataFrame(index=df.index)
    for col in KEPT_COLUMNS:
        if col.source not in df.columns:
            continue
        s = df[col.source]
        if col.kind == "id":
            out[col.target] = pseudonymize(s, salt)
        elif col.kind == "date":
            out[col.target], n_inv = parse_dates(s, max_date=data_cut)
            if n_inv:
                report.invalid_dates[col.target] = n_inv
        elif col.kind == "category" and col.mapping:
            labels, codes, n_inv = decode_category(
                s, col.mapping, MISSING_LABELS.get(col.target, DEFAULT_MISSING_LABEL)
            )
            out[col.target] = labels
            out[f"{col.target}_cod"] = codes
            if n_inv:
                report.invalid_codes[col.target] = n_inv
        elif col.kind == "category":  # UFs
            uf = normalize_text(s).str.upper()
            invalid = uf.notna() & ~uf.isin(UF_CODES)
            report.invalid_ufs += int(invalid.sum())
            out[col.target] = uf.mask(invalid, pd.NA).astype("string")
        elif col.kind == "numeric" and col.target.startswith("se_"):
            out[col.target] = pd.to_numeric(normalize_text(s), errors="coerce").astype("Int64")
        elif col.kind == "text":
            out[col.target] = normalize_place_name(s)
        else:
            out[col.target] = normalize_text(s)

    # Campos derivados -----------------------------------------------------
    out["idade_anos"], report.invalid_ages = age_in_years(df["NU_IDADE_N"], df["TP_IDADE"])
    out["faixa_etaria"] = age_band(out["idade_anos"])
    out = out.drop(columns=["idade_valor"], errors="ignore")

    evol = out["evolucao_cod"]
    out["desfecho_conhecido"] = evol.isin(OUTCOME_KNOWN_CODES).fillna(False).astype(bool)
    out["obito_srag"] = (evol == DEATH_SRAG_CODE).fillna(False).astype(bool)
    out["obito_outras_causas"] = (evol == DEATH_OTHER_CODE).fillna(False).astype(bool)
    out["uti_sim"] = (out["uti_cod"] == "1").fillna(False).astype(bool)
    out["uti_informado"] = out["uti_cod"].isin(["1", "2"]).fillna(False).astype(bool)
    out["ano_mes_sintomas"] = out["dt_sintomas"].dt.strftime("%Y-%m").astype("string")

    # Inconsistências (mantidas e sinalizadas, não descartadas) -------------
    inc = {
        "evolucao_antes_sintomas": out["dt_evolucao"] < out["dt_sintomas"],
        "internacao_antes_sintomas": out["dt_internacao"] < out["dt_sintomas"],
        "saida_uti_antes_entrada": out["dt_saida_uti"] < out["dt_entrada_uti"],
        "sintomas_apos_notificacao": out["dt_sintomas"] > out["dt_notificacao"],
        "obito_sem_data_evolucao": out["obito_srag"] & out["dt_evolucao"].isna(),
    }
    flags = pd.Series("", index=out.index, dtype="string")
    for name, mask in inc.items():
        mask = mask.fillna(False)
        report.inconsistencies[name] = int(mask.sum())
        flags = flags.mask(mask, flags + name + ";")
    out["flags_qualidade"] = flags.mask(flags == "", pd.NA)

    report.output_rows = len(out)
    return out.reset_index(drop=True), report
