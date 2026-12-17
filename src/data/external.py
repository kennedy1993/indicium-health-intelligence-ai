"""Integrações com fontes oficiais complementares.

* **IBGE – API de Agregados (SIDRA)**: população residente estimada
  (tabela 6579, variável 9324). Integração real, sem credencial.
* **Capacidade/ocupação de UTI**: adaptador para extrato oficial em CSV
  (``ICU_CAPACITY_FILE``) – ver ``data/external/icu_capacity.example.csv``.
* **Cobertura vacinal (SI-PNI)**: adaptador para extrato oficial em CSV
  (``VACCINATION_COVERAGE_FILE``) – ver ``data/external/vaccination_coverage.example.csv``.

Nenhum valor é inventado: se a fonte não estiver disponível, o retorno é ``None``
e o indicador correspondente é apresentado como indisponível.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
import pandas as pd
from pydantic import BaseModel

from src.analytics.indicators import IcuCapacityData, VaccinationData
from src.governance.monitoring import get_logger

log = get_logger(__name__)

IBGE_URL = "https://servicodados.ibge.gov.br/api/v3/agregados/6579/periodos/{year}/variaveis/9324"
IBGE_SOURCE = "IBGE – Estimativas da população residente (SIDRA, tabela 6579, variável 9324)"

UF_IBGE: dict[str, int] = {
    "RO": 11, "AC": 12, "AM": 13, "RR": 14, "PA": 15, "AP": 16, "TO": 17, "MA": 21, "PI": 22,
    "CE": 23, "RN": 24, "PB": 25, "PE": 26, "AL": 27, "SE": 28, "BA": 29, "MG": 31, "ES": 32,
    "RJ": 33, "SP": 35, "PR": 41, "SC": 42, "RS": 43, "MS": 50, "MT": 51, "GO": 52, "DF": 53,
}


class PopulationData(BaseModel):
    """População residente de referência."""

    population: int
    year: int
    locality: str
    source: str = IBGE_SOURCE
    retrieved_at: str


class IbgePopulationClient:
    """Cliente da API de agregados do IBGE com cache local em JSON."""

    def __init__(self, cache_file: Path, timeout: int = 20) -> None:
        self.cache_file = cache_file
        self.timeout = timeout

    def _cache(self) -> dict:
        if self.cache_file.exists():
            return json.loads(self.cache_file.read_text(encoding="utf-8"))
        return {}

    def get_population(self, year: int, uf: str | None = None, max_fallback_years: int = 3) -> PopulationData | None:
        """Obtém a população do Brasil (``uf=None``) ou de uma UF.

        Tenta o ano pedido e, se indisponível na API, até ``max_fallback_years``
        anos anteriores (documentado no retorno).
        """
        locality = "N1[all]" if uf is None else f"N3[{UF_IBGE[uf.upper()]}]"
        label = "Brasil" if uf is None else uf.upper()
        cache = self._cache()
        for y in range(year, year - max_fallback_years - 1, -1):
            key = f"{label}:{y}"
            if key in cache:
                return PopulationData(**cache[key])
            try:
                resp = httpx.get(IBGE_URL.format(year=y), params={"localidades": locality},
                                 timeout=self.timeout, follow_redirects=True)
                resp.raise_for_status()
                series = resp.json()[0]["resultados"][0]["series"][0]["serie"]
                value = series.get(str(y))
                if not value or not str(value).isdigit():
                    continue
                data = PopulationData(population=int(value), year=y, locality=label,
                                      retrieved_at=datetime.now(timezone.utc).isoformat())
                cache[key] = data.model_dump()
                self.cache_file.parent.mkdir(parents=True, exist_ok=True)
                self.cache_file.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
                return data
            except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
                log.warning("ibge_population_unavailable", extra={"year": y, "uf": label, "error": str(exc)})
        return None


def load_icu_capacity(path: Path | None, scope: str = "Brasil") -> IcuCapacityData | None:
    """Carrega extrato oficial de leitos de UTI (CSV), se configurado.

    Colunas: ``reference_date, scope, occupied_beds, total_beds, source``.
    Usa a linha mais recente do escopo solicitado.
    """
    if path is None or not Path(path).exists():
        return None
    df = pd.read_csv(path, dtype={"scope": str})
    df = df[df["scope"].str.upper() == scope.upper()]
    if df.empty:
        return None
    row = df.sort_values("reference_date").iloc[-1]
    return IcuCapacityData(
        occupied_beds=int(row["occupied_beds"]), total_beds=int(row["total_beds"]),
        reference_date=pd.Timestamp(row["reference_date"]).date(), source=str(row["source"]), scope=scope,
    )


def load_vaccination(path: Path | None, vaccine: str = "Influenza") -> VaccinationData | None:
    """Carrega extrato oficial de vacinação (CSV), se configurado.

    Colunas: ``metric_type, vaccinated, eligible_population, vaccine, target_group,
    reference_date, source, population_source``.
    """
    if path is None or not Path(path).exists():
        return None
    df = pd.read_csv(path)
    df = df[df["vaccine"].str.lower() == vaccine.lower()]
    if df.empty:
        return None
    row = df.sort_values("reference_date").iloc[-1]
    return VaccinationData(
        metric_type=row["metric_type"], vaccinated=int(row["vaccinated"]),
        eligible_population=int(row["eligible_population"]), vaccine=str(row["vaccine"]),
        target_group=str(row["target_group"]), reference_date=pd.Timestamp(row["reference_date"]).date(),
        source=str(row["source"]), population_source=str(row["population_source"]),
    )


def today() -> date:
    """Data atual (isolada para facilitar testes)."""
    return date.today()
