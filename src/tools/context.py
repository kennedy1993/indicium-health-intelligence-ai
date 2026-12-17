"""Contêiner de dependências compartilhado pelas ferramentas e pelo agente."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property

from src.config.settings import Settings, get_settings
from src.data.database import Database, SragRepository
from src.data.external import IbgePopulationClient
from src.rag.embeddings import get_embedder
from src.rag.retriever import KnowledgeBase
from src.rag.vector_store import VectorStore
from src.tools.news_tool import NewsResearcher


@dataclass
class ToolContext:
    """Instancia (de forma preguiçosa) os serviços usados pelas ferramentas."""

    settings: Settings = field(default_factory=get_settings)

    @cached_property
    def repo(self) -> SragRepository:
        """Repositório de consultas autorizadas."""
        return SragRepository(Database(self.settings.database_path))

    @cached_property
    def news(self) -> NewsResearcher:
        """Pesquisador de notícias."""
        key = self.settings.news_api_key.get_secret_value() if self.settings.news_api_key else None
        return NewsResearcher(
            cache_dir=self.settings.resolve("data/external/news"),
            timeout=self.settings.news_http_timeout,
            news_api_key=key or None,
            max_items=self.settings.news_max_items,
        )

    @cached_property
    def ibge(self) -> IbgePopulationClient:
        """Cliente de população do IBGE."""
        return IbgePopulationClient(self.settings.resolve("data/external/ibge_population_cache.json"),
                                    timeout=self.settings.news_http_timeout)

    @cached_property
    def knowledge(self) -> KnowledgeBase:
        """Base de conhecimento vetorial (RAG)."""
        api_key = self.settings.llm_api_key.get_secret_value() if self.settings.llm_api_key else None
        embedder = get_embedder(self.settings.embedding_model, api_key)
        store = VectorStore(self.settings.resolve(self.settings.vector_store_dir), embedder,
                            self.settings.embedding_model)
        return KnowledgeBase(store)
