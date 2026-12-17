"""Banco vetorial (ChromaDB persistente) com metadados de proveniência."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import chromadb
from pydantic import BaseModel

from src.rag.embeddings import Embedder

SourceKind = Literal["documentacao_oficial", "metodologia", "noticia_oficial", "noticia_imprensa"]


class RagDocument(BaseModel):
    """Trecho indexado, com metadados obrigatórios de proveniência."""

    id: str
    text: str
    source_kind: SourceKind
    source_name: str
    title: str
    url: str = ""
    published_at: str = ""
    retrieved_at: str = ""


class RetrievedChunk(BaseModel):
    """Trecho recuperado com escore de similaridade (1 − distância cosseno)."""

    document: RagDocument
    score: float


class VectorStore:
    """Wrapper do ChromaDB. Os embeddings são calculados pelo ``Embedder`` configurado."""

    def __init__(self, directory: Path, embedder: Embedder, model_name: str) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self.client = chromadb.PersistentClient(path=str(directory))
        self.embed = embedder
        safe = re.sub(r"[^a-zA-Z0-9_-]", "_", model_name)[:40]
        self.collection = self.client.get_or_create_collection(
            name=f"srag_knowledge_{safe}",
            metadata={"hnsw:space": "cosine", "embedding_model": model_name},
            embedding_function=None,
        )

    def upsert(self, docs: list[RagDocument], batch_size: int = 64) -> int:
        """Insere/atualiza documentos (idempotente pelo ``id``)."""
        for i in range(0, len(docs), batch_size):
            batch = docs[i: i + batch_size]
            self.collection.upsert(
                ids=[d.id for d in batch],
                documents=[d.text for d in batch],
                embeddings=self.embed([d.text for d in batch]),
                metadatas=[d.model_dump(exclude={"id", "text"}) for d in batch],
            )
        return len(docs)

    def query(self, text: str, k: int = 5, kinds: list[str] | None = None) -> list[RetrievedChunk]:
        """Busca semântica, opcionalmente restrita a tipos de fonte."""
        if self.collection.count() == 0:
            return []
        where = {"source_kind": {"$in": kinds}} if kinds else None
        res = self.collection.query(
            query_embeddings=self.embed([text]), n_results=min(k, self.collection.count()), where=where,
        )
        out = []
        for i, doc_id in enumerate(res["ids"][0]):
            meta = res["metadatas"][0][i]
            out.append(RetrievedChunk(
                document=RagDocument(id=doc_id, text=res["documents"][0][i], **meta),
                score=round(1 - float(res["distances"][0][i]), 4),
            ))
        return out

    def count(self) -> int:
        """Quantidade de trechos indexados."""
        return self.collection.count()
