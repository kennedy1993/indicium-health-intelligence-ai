"""Configuração centralizada da aplicação.

Todas as configurações vêm de variáveis de ambiente (arquivo ``.env``), validadas
por Pydantic. Nenhuma credencial é escrita no código.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


DEFAULT_SALT = "troque-este-salt-no-env"


class Settings(BaseSettings):
    """Configurações tipadas do projeto."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ------------------------------------------------------------------ LLM
    llm_provider: Literal["anthropic", "openai", "xai", "groq", "ollama", "none"] = "none"
    llm_model: str = ""
    llm_api_key: SecretStr | None = None
    llm_base_url: str | None = None
    llm_timeout_seconds: int = 120
    llm_max_tokens: int = 4000

    # ------------------------------------------------------------- Notícias
    news_api_key: SecretStr | None = None
    news_max_items: int = 25
    news_lookback_days: int = 60
    news_http_timeout: int = 20

    # --------------------------------------------------------------- Dados
    raw_data_path: Path | None = None
    database_url: str = "duckdb:///data/database/srag.duckdb"
    processed_dir: Path = Path("data/processed")
    reporting_delay_days: int = Field(
        default=14,
        description="Dias finais considerados não consolidados por atraso de notificação.",
    )
    min_cell_size: int = Field(
        default=5,
        description="Tamanho mínimo de célula para divulgar contagens filtradas (LGPD).",
    )
    pseudonymization_salt: SecretStr = SecretStr(DEFAULT_SALT)

    @field_validator("pseudonymization_salt", mode="before")
    @classmethod
    def _empty_salt(cls, v: object) -> object:
        """Valor vazio no .env não vira salt vazio: volta ao padrão (o ETL emite alerta)."""
        return DEFAULT_SALT if v in (None, "") else v

    @field_validator("llm_api_key", "llm_base_url", "news_api_key", "raw_data_path",
                     "icu_capacity_file", "vaccination_coverage_file", mode="before")
    @classmethod
    def _empty_is_none(cls, v: object) -> object:
        """Variáveis opcionais vazias no .env equivalem a "não configurado"."""
        return None if isinstance(v, str) and not v.strip() else v

    # ------------------------------------------------- Fontes complementares
    icu_capacity_file: Path | None = None
    vaccination_coverage_file: Path | None = None

    # ------------------------------------------------------------------ RAG
    embedding_model: str = "chroma-default"
    vector_store_dir: Path = Path("data/vector_store")

    # ---------------------------------------------------------- Governança
    audit_dir: Path = Path("logs/audit")
    reports_dir: Path = Path("reports")
    agent_max_steps: int = 20
    agent_timeout_seconds: int = 180
    max_question_chars: int = 1000

    # ------------------------------------------------------------- Helpers
    def resolve(self, path: Path | str) -> Path:
        """Resolve caminhos relativos a partir da raiz do projeto."""
        p = Path(path)
        return p if p.is_absolute() else PROJECT_ROOT / p

    @property
    def database_path(self) -> Path:
        """Caminho do arquivo DuckDB extraído de ``DATABASE_URL``."""
        url = self.database_url
        if not url.startswith("duckdb:///"):
            raise ValueError("Apenas DATABASE_URL no formato duckdb:///caminho é suportado.")
        return self.resolve(url.removeprefix("duckdb:///"))

    @property
    def raw_csv_path(self) -> Path:
        """Localiza o CSV bruto do SIVEP-Gripe sem modificá-lo.

        Ordem: ``RAW_DATA_PATH`` → ``data/raw/INFLUD*.csv`` → raiz do projeto.
        """
        if self.raw_data_path:
            return self.resolve(self.raw_data_path)
        for folder in (PROJECT_ROOT / "data" / "raw", PROJECT_ROOT):
            matches = sorted(folder.glob("INFLUD*.csv"))
            if matches:
                return matches[-1]
        raise FileNotFoundError(
            "CSV do SIVEP-Gripe não encontrado. Defina RAW_DATA_PATH ou copie para data/raw/."
        )

    @property
    def llm_enabled(self) -> bool:
        """Indica se há um provedor de LLM utilizável configurado."""
        if self.llm_provider == "none":
            return False
        if self.llm_provider == "ollama":
            return True
        return self.llm_api_key is not None and bool(self.llm_api_key.get_secret_value())

    @property
    def effective_llm_model(self) -> str:
        """Modelo efetivo (padrões por provedor quando LLM_MODEL não é informado)."""
        if self.llm_model:
            return self.llm_model
        defaults = {
            "anthropic": "claude-opus-5-5",
            "openai": "gpt-4o-mini",
            "xai": "grok-3-mini",
            "groq": "llama-3.3-70b-versatile",
            "ollama": "llama3.1",
            "none": "deterministic-template",
        }
        return defaults[self.llm_provider]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Retorna instância única (cacheada) das configurações."""
    return Settings()
