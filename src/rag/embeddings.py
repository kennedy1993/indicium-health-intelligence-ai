"""Fábrica de modelos de embeddings (configurável via ``EMBEDDING_MODEL``).

Opções:

* ``chroma-default`` – all-MiniLM-L6-v2 em ONNX (local, sem custo; baixa ~80 MB na 1ª execução);
* ``openai:<modelo>`` – ex.: ``openai:text-embedding-3-small`` (requer ``LLM_API_KEY`` da OpenAI);
* ``ollama:<modelo>`` – ex.: ``ollama:nomic-embed-text`` (servidor Ollama local);
* ``hashing`` – embeddings léxicos determinísticos (offline; usado nos testes automatizados).
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections.abc import Callable, Sequence

Embedder = Callable[[Sequence[str]], list[list[float]]]


def _tokens(text: str) -> list[str]:
    folded = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    words = re.findall(r"[a-z0-9]+", folded)
    return words + [f"{a}_{b}" for a, b in zip(words, words[1:])]


def hashing_embedder(dim: int = 384) -> Embedder:
    """Embeddings por hashing de unigramas/bigramas (determinístico, offline)."""
    def embed(texts: Sequence[str]) -> list[list[float]]:
        out = []
        for text in texts:
            vec = [0.0] * dim
            for tok in _tokens(text):
                h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
                vec[h % dim] += 1.0 if (h >> 8) % 2 else -1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append([v / norm for v in vec])
        return out
    return embed


def get_embedder(spec: str, api_key: str | None = None) -> Embedder:
    """Cria a função de embeddings a partir da especificação textual."""
    if spec == "hashing":
        return hashing_embedder()
    if spec == "chroma-default":
        from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

        ef = DefaultEmbeddingFunction()
        return lambda texts: [list(map(float, v)) for v in ef(list(texts))]
    if spec.startswith("openai:"):
        from langchain_openai import OpenAIEmbeddings

        emb = OpenAIEmbeddings(model=spec.split(":", 1)[1], api_key=api_key)
        return lambda texts: emb.embed_documents(list(texts))
    if spec.startswith("ollama:"):
        from langchain_ollama import OllamaEmbeddings

        emb = OllamaEmbeddings(model=spec.split(":", 1)[1])
        return lambda texts: emb.embed_documents(list(texts))
    raise ValueError(f"EMBEDDING_MODEL não suportado: {spec}")
