"""Etapa de EXTRAÇÃO do pipeline ETL.

Lê o CSV original do SIVEP-Gripe em modo somente leitura, valida a estrutura e
registra metadados de proveniência (hash, tamanho, data de processamento).
O arquivo original nunca é modificado.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from src.data.schema import KEPT_SOURCE_COLUMNS, REQUIRED_COLUMNS


class SchemaValidationError(ValueError):
    """Estrutura do CSV incompatível com o dicionário de dados."""


@dataclass(frozen=True)
class SourceMetadata:
    """Proveniência do arquivo de origem."""

    path: str
    file_name: str
    sha256: str
    size_bytes: int
    n_rows: int
    n_columns: int
    columns: list[str]
    extracted_at: str


def file_sha256(path: Path, chunk_size: int = 1 << 20) -> str:
    """Calcula o SHA-256 do arquivo (identifica a versão dos dados)."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def read_header(path: Path) -> list[str]:
    """Lê apenas o cabeçalho do CSV."""
    return list(pd.read_csv(path, sep=";", nrows=0, encoding="utf-8").columns)


def validate_structure(columns: list[str]) -> None:
    """Garante que as colunas obrigatórias existam no arquivo."""
    missing = [c for c in REQUIRED_COLUMNS if c not in columns]
    if missing:
        raise SchemaValidationError(f"Colunas obrigatórias ausentes no CSV: {missing}")


def extract(path: Path) -> tuple[pd.DataFrame, SourceMetadata]:
    """Extrai somente as colunas necessárias, todas como texto.

    Ler como ``str`` evita conversões implícitas (ex.: códigos com zeros à
    esquerda, datas com inversão dia/mês). As conversões são feitas de forma
    explícita e documentada em :mod:`src.data.cleaning`.
    """
    if not path.exists():
        raise FileNotFoundError(path)
    columns = read_header(path)
    validate_structure(columns)
    usecols = [c for c in KEPT_SOURCE_COLUMNS if c in columns]
    df = pd.read_csv(
        path,
        sep=";",
        dtype=str,
        usecols=usecols,
        keep_default_na=False,
        encoding="utf-8",
    )
    meta = SourceMetadata(
        path=str(path),
        file_name=path.name,
        sha256=file_sha256(path),
        size_bytes=path.stat().st_size,
        n_rows=len(df),
        n_columns=len(columns),
        columns=columns,
        extracted_at=datetime.now(timezone.utc).isoformat(),
    )
    return df, meta
