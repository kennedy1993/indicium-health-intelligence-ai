"""Base de conhecimento (RAG): indexação de documentação e notícias + recuperação.

Fontes indexadas e como são rotuladas:

* ``documentacao_oficial`` – dicionário de dados oficial do SIVEP-Gripe (PDF);
* ``metodologia`` – documentos metodológicos do projeto (docs/*.md);
* ``noticia_oficial`` / ``noticia_imprensa`` – notícias coletadas pela News Research Tool.

Os trechos recuperados são CONTEXTO: nunca substituem os indicadores calculados
a partir do DATASUS, e o texto de notícias é tratado como dado não confiável.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path

from src.rag.vector_store import RagDocument, RetrievedChunk, VectorStore
from src.tools.news_tool import NewsItem


def chunk_text(text: str, max_chars: int = 1200, overlap: int = 150) -> list[str]:
    """Divide texto em blocos por parágrafo, respeitando um tamanho máximo."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    buf = ""
    for p in paragraphs:
        if len(buf) + len(p) + 2 <= max_chars:
            buf = f"{buf}\n\n{p}" if buf else p
            continue
        if buf:
            chunks.append(buf)
        while len(p) > max_chars:
            chunks.append(p[:max_chars])
            p = p[max_chars - overlap:]
        buf = p
    if buf:
        chunks.append(buf)
    return chunks


def _doc_id(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:20]


class KnowledgeBase:
    """Indexa e recupera conhecimento com metadados de proveniência."""

    def __init__(self, store: VectorStore) -> None:
        self.store = store

    def index_markdown(self, path: Path, source_name: str) -> int:
        """Indexa um documento Markdown do projeto, seção por seção."""
        text = path.read_text(encoding="utf-8")
        sections = re.split(r"\n(?=#{1,3} )", text)
        now = datetime.now(timezone.utc).isoformat()
        docs: list[RagDocument] = []
        for sec in sections:
            title = sec.strip().splitlines()[0].lstrip("# ").strip() if sec.strip() else path.stem
            for j, chunk in enumerate(chunk_text(sec)):
                docs.append(RagDocument(
                    id=_doc_id(path.name, title, str(j)), text=chunk, source_kind="metodologia",
                    source_name=source_name, title=f"{path.name} – {title}", url=f"docs/{path.name}",
                    retrieved_at=now,
                ))
        return self.store.upsert(docs)

    def index_pdf(self, path: Path, source_name: str) -> int:
        """Indexa um PDF oficial (ex.: dicionário de dados do SIVEP-Gripe)."""
        import pdfplumber

        now = datetime.now(timezone.utc).isoformat()
        docs: list[RagDocument] = []
        with pdfplumber.open(path) as pdf:
            for page_no, page in enumerate(pdf.pages, start=1):
                text = page.extract_text() or ""
                for j, chunk in enumerate(chunk_text(text.replace("\n", " \n"), max_chars=1000)):
                    docs.append(RagDocument(
                        id=_doc_id(path.name, str(page_no), str(j)), text=chunk,
                        source_kind="documentacao_oficial", source_name=source_name,
                        title=f"{path.name} – página {page_no}", url=path.name, retrieved_at=now,
                    ))
        return self.store.upsert(docs)

    def index_news(self, items: list[NewsItem]) -> int:
        """Indexa notícias com fonte, URL, data de publicação e data de consulta."""
        docs = [
            RagDocument(
                id=_doc_id(it.url), text=f"{it.title}. {it.summary}".strip(),
                source_kind="noticia_oficial" if it.source_type == "oficial" else "noticia_imprensa",
                source_name=it.source_name, title=it.title, url=it.url,
                published_at=it.published_at.isoformat() if it.published_at else "",
                retrieved_at=it.retrieved_at.isoformat(),
            )
            for it in items
        ]
        return self.store.upsert(docs) if docs else 0

    def retrieve(self, question: str, k: int = 5, kinds: list[str] | None = None,
                 min_score: float = 0.15) -> list[RetrievedChunk]:
        """Recupera trechos relevantes acima de um limiar mínimo de similaridade."""
        return [c for c in self.store.query(question, k=k, kinds=kinds) if c.score >= min_score]
