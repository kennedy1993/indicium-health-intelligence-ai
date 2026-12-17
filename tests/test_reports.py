"""Testes de gráficos, relatório PDF, notícias e RAG (offline)."""

from __future__ import annotations

from datetime import date

import pytest

from src.agents.graph import HealthIntelligenceAgent
from src.agents.orchestrator import HealthIntelligenceOrchestrator
from src.analytics.aggregations import daily_series, monthly_series
from src.rag.embeddings import get_embedder
from src.rag.retriever import KnowledgeBase, chunk_text
from src.rag.vector_store import VectorStore
from src.reports.charts import daily_cases_chart, monthly_cases_chart
from src.tools.news_tool import classify_source, is_relevant
from src.tools.report_tool import report_history


class TestCharts:
    def test_daily_chart(self, ctx):
        cut = ctx.repo.data_cut_date()
        ds = daily_series(ctx.repo.daily_counts(), cut, 30, 14)
        fig = daily_cases_chart(ds)
        names = {t.name for t in fig.data}
        assert any("consolidad" in (n or "").lower() for n in names)
        assert any("média móvel" in (n or "").lower() for n in names)

    def test_monthly_chart(self, ctx):
        ms = monthly_series(ctx.repo.daily_counts(), ctx.repo.data_cut_date(), 12, 14)
        fig = monthly_cases_chart(ms)
        assert sum(len(t.x) for t in fig.data if t.type == "bar") >= 6


class TestPdfReport:
    def test_report_generated(self, ctx):
        pypdf = pytest.importorskip("pypdfium2")
        st = HealthIntelligenceAgent(HealthIntelligenceOrchestrator(ctx, use_llm=False)).ask(
            "Gere o relatório completo de SRAG")
        assert st["status"] == "completed", st.get("errors")
        path = st["report_path"]
        assert path and path.endswith(".pdf")
        doc = pypdf.PdfDocument(path)
        text = "\n".join(doc[i].get_textpage().get_text_range() for i in range(len(doc)))
        assert len(doc) >= 4
        sections = ["Resumo executivo", "Situação epidemiológica", "Taxa de aumento de casos",
                    "Taxa de mortalidade", "Taxa de ocupação de UTI", "Taxa de vacinação",
                    "Gráfico diário dos últimos 30 dias", "Gráfico mensal dos últimos 12 meses",
                    "Interpretação dos indicadores", "Notícias relevantes", "Fontes e links consultados",
                    "Limitações dos dados", "Observações metodológicas", "Aviso"]
        flat = " ".join(text.split())
        for n, section in enumerate(sections, start=2):  # seção 1 = título e data de geração
            assert f"{n}. {section}" in flat, section
        assert "Gerado em" in flat
        assert "Indisponível" in text or "indisponível" in text  # UTI sem fonte oficial
        assert any(h["execution_id"] == st["execution_id"] for h in report_history(ctx))


class TestNews:
    def test_relevance(self):
        assert is_relevant("Boletim InfoGripe aponta aumento de SRAG")
        assert not is_relevant("Gripe aviária detectada em granja de aves")
        assert not is_relevant("Feira de ciências")

    def test_source_classification(self):
        assert classify_source("https://www.gov.br/saude/x", "Ministério da Saúde") == "oficial"
        assert classify_source("https://news.example.com/a", "Jornal Exemplo") == "imprensa"

    def test_search_with_mocked_feeds(self, ctx):
        res = ctx.news.search(start=date(2025, 5, 1), end=date(2025, 6, 30))
        urls = {i.url for i in res.items}
        assert "https://agencia.fiocruz.br/infogripe-1" in urls
        assert "https://news.example.com/a" in urls
        assert "https://agencia.fiocruz.br/malicioso" not in urls  # injeção indireta bloqueada
        assert "https://agencia.fiocruz.br/feira" not in urls       # irrelevante
        assert "https://news.example.com/b" not in urls             # gripe aviária
        assert res.blocked_items >= 1
        assert any("503" in e for e in res.errors)
        assert all(i.retrieved_at and i.source_name for i in res.items)
        press = next(i for i in res.items if i.url == "https://news.example.com/a")
        assert press.title == "Internações por SRAG aumentam no Sudeste"  # sem " - Jornal Exemplo"
        assert press.source_name == "Jornal Exemplo"

    def test_period_filter(self, ctx):
        res = ctx.news.search(start=date(2024, 1, 1), end=date(2024, 1, 31))
        assert res.items == []


class TestRag:
    def test_chunking(self):
        chunks = chunk_text("parágrafo. " * 500, max_chars=300, overlap=50)
        assert len(chunks) > 5 and all(len(c) <= 350 for c in chunks)

    def test_index_and_retrieve_with_metadata(self, tmp_path):
        store = VectorStore(tmp_path / "vs", get_embedder("hashing"), "hashing")
        kb = KnowledgeBase(store)
        doc = tmp_path / "metodologia.md"
        doc.write_text("# Letalidade\nA letalidade usa apenas casos com desfecho conhecido no denominador.\n\n"
                       "# UTI\nA ocupação de UTI exige leitos totais de fonte oficial.", encoding="utf-8")
        assert kb.index_markdown(doc, "Metodologia interna") > 0
        hits = kb.retrieve("como é calculada a letalidade com desfecho conhecido", k=2, min_score=0.0)
        assert hits
        top = hits[0]
        assert "desfecho" in top.document.text
        assert top.document.source_name == "Metodologia interna"
        assert top.document.source_kind == "metodologia"
