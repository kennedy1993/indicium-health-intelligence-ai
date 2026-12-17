"""TOOL 6 – News Research Tool.

Pesquisa notícias REAIS (sem simulação) em:

* feeds RSS oficiais: Ministério da Saúde (gov.br), Agência Fiocruz, OMS;
* Google News RSS (agregador de imprensa) com operadores ``after:``/``before:``
  para buscar notícias contemporâneas ao período da base;
* NewsAPI.org (opcional, se ``NEWS_API_KEY`` estiver configurada).

Cada item é sanitizado contra prompt injection indireto, classificado por tipo
de fonte e armazenado com data de publicação e data de consulta. Se a rede
falhar, a ferramenta retorna lista vazia com o erro registrado – nunca inventa.
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Literal
from urllib.parse import quote_plus, urlparse

import feedparser
import httpx
from pydantic import BaseModel, Field

from src.governance.guardrails import sanitize_external_text
from src.governance.monitoring import get_logger

log = get_logger(__name__)

SourceType = Literal["oficial", "imprensa"]

USER_AGENT = "IndiciumHealthIntelligence/1.0 (+monitoramento epidemiologico; contato via repositorio)"

RELEVANCE_TERMS = [
    "srag", "sindrome respiratoria", "influenza", "gripe", "covid", "sars-cov", "virus sincicial",
    "vsr", "infogripe", "respiratori", "h3n2", "h1n1", "bronquiolite", "metapneumovirus",
]

OFFICIAL_DOMAINS = {
    "gov.br": "Governo Federal / Ministério da Saúde",
    "saude.gov.br": "Ministério da Saúde",
    "fiocruz.br": "Fiocruz",
    "who.int": "Organização Mundial da Saúde",
    "paho.org": "OPAS",
    "datasus.gov.br": "DATASUS",
}


class FeedConfig(BaseModel):
    """Feed RSS consultado."""

    name: str
    url: str
    source_type: SourceType
    filter_relevance: bool = True


OFFICIAL_FEEDS: list[FeedConfig] = [
    FeedConfig(name="Ministério da Saúde", url="https://www.gov.br/saude/pt-br/assuntos/noticias/RSS",
               source_type="oficial"),
    FeedConfig(name="Agência Fiocruz", url="https://agencia.fiocruz.br/rss.xml", source_type="oficial"),
    FeedConfig(name="Organização Mundial da Saúde", url="https://www.who.int/rss-feeds/news-english.xml",
               source_type="oficial"),
]

DEFAULT_QUERY = '(SRAG OR "síndrome respiratória aguda grave" OR InfoGripe OR influenza OR "vírus sincicial") Brasil'


class NewsItem(BaseModel):
    """Notícia coletada (com proveniência)."""

    title: str
    url: str
    source_name: str
    source_type: SourceType
    published_at: datetime | None = None
    retrieved_at: datetime
    summary: str = ""
    feed: str


class NewsSearchResult(BaseModel):
    """Resultado de uma pesquisa de notícias."""

    query: str
    start: date | None = None
    end: date | None = None
    items: list[NewsItem] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    blocked_items: int = 0
    feeds_consulted: list[str] = Field(default_factory=list)
    retrieved_at: datetime


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


#: Termos que indicam tema fora do escopo (ex.: gripe aviária em aves/produção animal).
EXCLUSION_TERMS = ["aviaria", "aves", "frango", "granja", "suino", "veterinar"]
#: Termos fortemente associados à vigilância de SRAG (aumentam a prioridade).
STRONG_TERMS = ["srag", "infogripe", "sindrome respiratoria aguda grave", "internac", "hospitaliz",
                "boletim", "vigilancia"]


def is_relevant(text: str) -> bool:
    """Verifica se o texto trata de doenças respiratórias humanas."""
    folded = _fold(text)
    if any(term in folded for term in EXCLUSION_TERMS):
        return False
    return any(term in folded for term in RELEVANCE_TERMS)


def relevance_score(text: str) -> int:
    """Pontuação simples de aderência ao tema SRAG (para ordenação)."""
    folded = _fold(text)
    return sum(term in folded for term in STRONG_TERMS)


def classify_source(url: str, source_name: str) -> SourceType:
    """Classifica a fonte como oficial (domínio governamental/institucional) ou imprensa."""
    host = urlparse(url).netloc.lower()
    if any(host == d or host.endswith("." + d) for d in OFFICIAL_DOMAINS):
        return "oficial"
    folded = _fold(source_name)
    if any(k in folded for k in ("ministerio da saude", "fiocruz", "secretaria", "opas", "organizacao mundial")):
        return "oficial"
    return "imprensa"


def _parse_date(entry: dict) -> datetime | None:
    for key in ("published_parsed", "updated_parsed"):
        if entry.get(key):
            return datetime(*entry[key][:6], tzinfo=timezone.utc)
    for key in ("published", "updated", "dc_date"):
        if entry.get(key):
            try:
                return parsedate_to_datetime(entry[key])
            except (TypeError, ValueError):
                try:
                    return datetime.fromisoformat(entry[key].replace("Z", "+00:00"))
                except ValueError:
                    pass
    return None


class NewsResearcher:
    """Coleta, filtra e sanitiza notícias de fontes reais."""

    def __init__(self, cache_dir: Path, timeout: int = 20, news_api_key: str | None = None,
                 max_items: int = 25, client: httpx.Client | None = None) -> None:
        self.cache_dir = cache_dir
        self.timeout = timeout
        self.news_api_key = news_api_key
        self.max_items = max_items
        self._client = client

    # ---------------------------------------------------------------- HTTP
    def _get(self, url: str, **params) -> httpx.Response:
        client = self._client or httpx.Client(timeout=self.timeout, follow_redirects=True,
                                              headers={"User-Agent": USER_AGENT})
        try:
            resp = client.get(url, params=params or None)
            resp.raise_for_status()
            return resp
        finally:
            if self._client is None:
                client.close()

    # --------------------------------------------------------------- feeds
    def _parse_feed(self, content: bytes, feed: FeedConfig, now: datetime) -> list[tuple[NewsItem, bool]]:
        parsed = feedparser.parse(content)
        out: list[tuple[NewsItem, bool]] = []
        for e in parsed.entries:
            title = e.get("title", "").strip()
            link = e.get("link", "").strip()
            if not title or not link.startswith("http"):
                continue
            source_name = feed.name
            src = e.get("source")
            if isinstance(src, dict) and src.get("title"):
                source_name = src["title"]
            elif " - " in title and feed.name == "Google News":
                source_name = title.rsplit(" - ", 1)[-1]
            if feed.name == "Google News" and title.endswith(f" - {source_name}"):
                title = title[: -len(f" - {source_name}")].strip()  # evita "Título - Veículo — Veículo"
            summary_raw = e.get("summary", "") or e.get("description", "")
            check_title = sanitize_external_text(title, 300)
            check_sum = sanitize_external_text(summary_raw)
            blocked = not (check_title.allowed and check_sum.allowed)
            item = NewsItem(
                title=check_title.sanitized_text or "[título removido – conteúdo suspeito]",
                url=link, source_name=source_name,
                source_type=feed.source_type if feed.source_type == "oficial" else classify_source(
                    src.get("href", link) if isinstance(src, dict) else link, source_name),
                published_at=_parse_date(e), retrieved_at=now,
                summary=check_sum.sanitized_text or "", feed=feed.name,
            )
            out.append((item, blocked))
        return out

    def search(self, query: str = DEFAULT_QUERY, start: date | None = None, end: date | None = None,
               include_official: bool = True) -> NewsSearchResult:
        """Pesquisa notícias no intervalo [start, end] (por data de publicação)."""
        now = datetime.now(timezone.utc)
        end = end or now.date()
        start = start or (end - timedelta(days=60))
        result = NewsSearchResult(query=query, start=start, end=end, retrieved_at=now)

        feeds: list[FeedConfig] = []
        if include_official:
            feeds.extend(OFFICIAL_FEEDS)
        gquery = f"{query} after:{start.isoformat()} before:{(end + timedelta(days=1)).isoformat()}"
        feeds.append(FeedConfig(
            name="Google News",
            url=f"https://news.google.com/rss/search?q={quote_plus(gquery)}&hl=pt-BR&gl=BR&ceid=BR:pt-419",
            source_type="imprensa", filter_relevance=True,
        ))
        collected: list[NewsItem] = []
        for feed in feeds:
            try:
                resp = self._get(feed.url)
                result.feeds_consulted.append(feed.name)
                for item, blocked in self._parse_feed(resp.content, feed, now):
                    if blocked:
                        result.blocked_items += 1
                        continue
                    if feed.filter_relevance and not is_relevant(f"{item.title} {item.summary}"):
                        continue
                    if item.published_at and not (start <= item.published_at.date() <= end):
                        continue
                    collected.append(item)
            except (httpx.HTTPError, ValueError) as exc:
                result.errors.append(f"{feed.name}: {type(exc).__name__}: {exc}")
                log.warning("news_feed_failed", extra={"feed": feed.name, "error": str(exc)})

        if self.news_api_key:
            collected.extend(self._newsapi(query, start, end, now, result))

        # Deduplicação por URL/título e priorização: oficiais primeiro, depois mais recentes.
        seen: set[str] = set()
        unique: list[NewsItem] = []
        for it in collected:
            key = re.sub(r"\W+", "", _fold(it.title))[:80]
            if it.url in seen or key in seen:
                continue
            seen.update({it.url, key})
            unique.append(it)
        unique.sort(key=lambda i: (-relevance_score(f"{i.title} {i.summary}"), i.source_type != "oficial",
                                   -(i.published_at.timestamp() if i.published_at else 0)))
        result.items = unique[: self.max_items]
        self._save(result)
        return result

    def _newsapi(self, query: str, start: date, end: date, now: datetime,
                 result: NewsSearchResult) -> list[NewsItem]:
        try:
            resp = self._get("https://newsapi.org/v2/everything", q="SRAG OR influenza OR \"síndrome respiratória\"",
                             language="pt", sortBy="publishedAt", pageSize=30,
                             **{"from": start.isoformat(), "to": end.isoformat(), "apiKey": self.news_api_key})
            result.feeds_consulted.append("NewsAPI")
        except httpx.HTTPError as exc:
            result.errors.append(f"NewsAPI: {type(exc).__name__}")
            return []
        items = []
        for art in resp.json().get("articles", []):
            title = sanitize_external_text(art.get("title") or "", 300)
            desc = sanitize_external_text(art.get("description") or "")
            if not (title.allowed and desc.allowed):
                result.blocked_items += 1
                continue
            url = art.get("url") or ""
            name = (art.get("source") or {}).get("name") or "NewsAPI"
            items.append(NewsItem(
                title=title.sanitized_text, url=url, source_name=name,
                source_type=classify_source(url, name),
                published_at=datetime.fromisoformat(art["publishedAt"].replace("Z", "+00:00"))
                if art.get("publishedAt") else None,
                retrieved_at=now, summary=desc.sanitized_text or "", feed="NewsAPI",
            ))
        return [i for i in items if is_relevant(f"{i.title} {i.summary}")]

    def _save(self, result: NewsSearchResult) -> None:
        """Persiste a pesquisa (rastreabilidade das fontes consultadas)."""
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        stamp = result.retrieved_at.strftime("%Y%m%dT%H%M%S")
        path = self.cache_dir / f"news_{stamp}.json"
        path.write_text(json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2), encoding="utf-8")

    def latest_cached(self) -> NewsSearchResult | None:
        """Última pesquisa persistida (usada quando a rede está indisponível)."""
        files = sorted(self.cache_dir.glob("news_*.json"))
        if not files:
            return None
        return NewsSearchResult(**json.loads(files[-1].read_text(encoding="utf-8")))
