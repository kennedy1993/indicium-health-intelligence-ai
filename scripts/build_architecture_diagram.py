"""Gera diagrams/architecture.pdf (diagrama de arquitetura da solução).

Uso: ``python run.py diagram``
"""

from __future__ import annotations

import sys
from pathlib import Path

from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.reports.pdf_generator import _register_font as register_fonts  # noqa: E402

OUT = ROOT / "diagrams" / "architecture.pdf"
W, H = landscape(A3)

INK = HexColor("#191919")
MUTED = HexColor("#5c5c5c")
LAYER = {
    "ui": (HexColor("#e8f1fc"), HexColor("#257de0")),
    "agent": (HexColor("#eef0f8"), HexColor("#0e3d7e")),
    "guard": (HexColor("#fdeee6"), HexColor("#c2541b")),
    "tool": (HexColor("#f4f4f4"), HexColor("#5c5c5c")),
    "data": (HexColor("#e9f6ef"), HexColor("#1f8a4c")),
    "ext": (HexColor("#fff8e1"), HexColor("#a07800")),
    "out": (HexColor("#f3eefb"), HexColor("#6a3fb5")),
}


class Diagram:
    def __init__(self, c: canvas.Canvas, regular: str, bold: str) -> None:
        self.c, self.f, self.fb = c, regular, bold
        self.boxes: dict[str, tuple[float, float, float, float]] = {}

    def box(self, key: str, x: float, y: float, w: float, h: float, title: str,
            lines: list[str] | None = None, kind: str = "tool") -> None:
        fill, stroke = LAYER[kind]
        c = self.c
        c.setFillColor(fill)
        c.setStrokeColor(stroke)
        c.setLineWidth(1.2)
        c.roundRect(x, y, w, h, 6, stroke=1, fill=1)
        c.setFillColor(stroke)
        c.setFont(self.fb, 9.5)
        c.drawCentredString(x + w / 2, y + h - 14, title)
        c.setFillColor(INK)
        c.setFont(self.f, 7.4)
        for i, line in enumerate(lines or []):
            c.drawCentredString(x + w / 2, y + h - 27 - i * 9.5, line)
        self.boxes[key] = (x, y, w, h)

    def group(self, x: float, y: float, w: float, h: float, label: str, kind: str) -> None:
        _, stroke = LAYER[kind]
        c = self.c
        c.setStrokeColor(stroke)
        c.setDash(4, 3)
        c.setLineWidth(0.8)
        c.roundRect(x, y, w, h, 8, stroke=1, fill=0)
        c.setDash()
        c.setFillColor(stroke)
        c.setFont(self.fb, 8.5)
        c.drawString(x + 8, y + h - 12, label)

    def _anchor(self, key: str, side: str) -> tuple[float, float]:
        x, y, w, h = self.boxes[key]
        return {"top": (x + w / 2, y + h), "bottom": (x + w / 2, y), "left": (x, y + h / 2),
                "right": (x + w, y + h / 2)}[side]

    def arrow(self, a: str, sa: str, b: str, sb: str, label: str = "", both: bool = False) -> None:
        x1, y1 = self._anchor(a, sa)
        x2, y2 = self._anchor(b, sb)
        c = self.c
        c.setStrokeColor(MUTED)
        c.setFillColor(MUTED)
        c.setLineWidth(1)
        if sa in ("top", "bottom") and sb in ("top", "bottom") and abs(x1 - x2) > 1:
            my = (y1 + y2) / 2
            path = [(x1, y1), (x1, my), (x2, my), (x2, y2)]
        elif sa in ("left", "right") and sb in ("left", "right") and abs(y1 - y2) > 1:
            mx = (x1 + x2) / 2
            path = [(x1, y1), (mx, y1), (mx, y2), (x2, y2)]
        else:
            path = [(x1, y1), (x2, y2)]
        p = c.beginPath()
        p.moveTo(*path[0])
        for pt in path[1:]:
            p.lineTo(*pt)
        c.drawPath(p, stroke=1, fill=0)
        self._head(path[-2], path[-1])
        if both:
            self._head(path[1], path[0])
        if label:
            (ax, ay), (bx, by) = path[len(path) // 2 - 1], path[len(path) // 2]
            mx, my = (ax + bx) / 2, (ay + by) / 2
            c.setFont(self.f, 6.8)
            tw = c.stringWidth(label, self.f, 6.8)
            c.setFillColor(white)
            c.rect(mx - tw / 2 - 2, my - 3, tw + 4, 9, stroke=0, fill=1)
            c.setFillColor(MUTED)
            c.drawCentredString(mx, my - 0.5, label)

    def line(self, x1: float, y1: float, x2: float, y2: float, label: str = "", both: bool = False) -> None:
        """Seta reta entre duas coordenadas (ligação entre camadas)."""
        self.boxes["_a"], self.boxes["_b"] = (x1, y1, 0, 0), (x2, y2, 0, 0)
        self.arrow("_a", "bottom", "_b", "bottom", label, both)

    def _head(self, p0: tuple[float, float], p1: tuple[float, float]) -> None:
        import math

        ang = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
        s = 6
        pts = [p1, (p1[0] - s * math.cos(ang - 0.4), p1[1] - s * math.sin(ang - 0.4)),
               (p1[0] - s * math.cos(ang + 0.4), p1[1] - s * math.sin(ang + 0.4))]
        p = self.c.beginPath()
        p.moveTo(*pts[0])
        for pt in pts[1:]:
            p.lineTo(*pt)
        p.close()
        self.c.drawPath(p, stroke=0, fill=1)


def main() -> Path:
    regular, bold = register_fonts()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(OUT), pagesize=(W, H))
    c.setTitle("Indicium Health Intelligence AI – Arquitetura")
    c.setAuthor("Indicium Health Intelligence AI")
    d = Diagram(c, regular, bold)

    c.setFillColor(HexColor("#0e3d7e"))
    c.setFont(bold, 18)
    c.drawString(36, H - 44, "Indicium Health Intelligence AI – Arquitetura da solução")
    c.setFillColor(MUTED)
    c.setFont(regular, 9)
    c.drawString(36, H - 60, "Monitoramento de SRAG com indicadores determinísticos (DuckDB), agente LangGraph com "
                 "ferramentas autorizadas, RAG com metadados de fonte, guardrails e auditoria.")

    # Camada 1 – usuário e interface
    d.box("user", 36, 650, 120, 60, "Usuário", ["Profissional de saúde", "/ gestor"], "ui")
    d.group(190, 632, 560, 96, "Interface – Streamlit (app/)", "ui")
    d.box("st_dash", 200, 646, 128, 62, "Dashboard", ["KPIs, 4 indicadores,", "gráficos Plotly, filtros"], "ui")
    d.box("st_chat", 336, 646, 128, 62, "Central de Inteligência", ["chat com o agente"], "ui")
    d.box("st_rep", 472, 646, 128, 62, "Relatórios", ["gerar, visualizar,", "baixar PDF"], "ui")
    d.box("st_gov", 608, 646, 132, 62, "Governança", ["auditoria, guardrails,", "qualidade, ETL"], "ui")
    d.box("cli", 36, 548, 120, 54, "CLI (run.py)", ["etl · index · ask", "report · app"], "ui")
    d.arrow("user", "right", "st_dash", "left")
    d.arrow("user", "bottom", "cli", "top")

    # Camada 2 – orquestrador
    d.group(190, 380, 820, 232, "Orquestrador – LangGraph StateGraph (src/agents/)", "agent")
    d.line(400, 632, 400, 612, "pergunta + filtros")
    d.box("g_in", 204, 520, 104, 56, "1. Guardrail", ["de entrada"], "guard")
    nodes = [("g_int", "2. Interpretar", ["intenção, filtros,", "janelas (regras)"]),
             ("g_cmp", "3. Calcular", ["indicadores via", "ferramentas"]),
             ("g_news", "4. Notícias", ["pesquisa real +", "validação de fonte"]),
             ("g_rag", "5. RAG", ["recuperar trechos", "com metadados"]),
             ("g_val", "6. Validar", ["consistência e", "evidência"])]
    for i, (k, t, ls) in enumerate(nodes):
        d.box(k, 324 + i * 134, 520, 112, 56, t, ls, "agent")
    d.box("g_exp", 860, 430, 112, 56, "7. Explicar", ["LLM só redige", "(sem calcular)"], "agent")
    d.box("g_out", 716, 430, 128, 56, "8. Guardrail de saída", ["números, URLs, linguagem;", "reprovado → determinístico"], "guard")
    d.box("g_rep", 584, 430, 116, 56, "9. Relatório", ["PDF (se pedido)"], "agent")
    d.box("g_fin", 452, 430, 116, 56, "10. Finalizar", ["resposta + registro", "de auditoria"], "agent")
    d.box("g_stop", 204, 430, 180, 56, "Parada antecipada", ["bloqueio · fora de escopo", "limite de passos/tempo"], "guard")
    chain = ["g_in", "g_int", "g_cmp", "g_news", "g_rag", "g_val"]
    for a, b in zip(chain, chain[1:]):
        d.arrow(a, "right", b, "left")
    d.arrow("g_val", "bottom", "g_exp", "top")
    d.arrow("g_exp", "left", "g_out", "right")
    d.arrow("g_out", "left", "g_rep", "right")
    d.arrow("g_rep", "left", "g_fin", "right")
    d.arrow("g_in", "bottom", "g_stop", "top")
    d.arrow("g_stop", "right", "g_fin", "left")

    # LLM
    d.box("llm", 1030, 420, 120, 76, "LLM (opcional)", ["Anthropic · OpenAI", "· Ollama", "none → determinístico"], "ext")
    d.line(972, 458, 1030, 458, "", both=True)

    # Camada 3 – ferramentas
    d.group(36, 250, 1114, 108, "Ferramentas autorizadas (allowlist) – src/tools/", "tool")
    d.line(600, 380, 600, 358, "chamadas tipadas (Pydantic)")
    tools = [("t_an", "Data Analytics", ["resumo, séries"]), ("t_gr", "Growth", ["aumento 7 e 30 dias"]),
             ("t_mo", "Mortality", ["letalidade, mortalidade"]), ("t_icu", "ICU", ["ocupação de UTI"]),
             ("t_vac", "Vaccination", ["cobertura vacinal"]), ("t_dq", "Data Quality", ["validador"]),
             ("t_news", "News Research", ["RSS / NewsAPI"]), ("t_rep", "Report Generator", ["PDF + gráficos"])]
    for i, (k, t, ls) in enumerate(tools):
        d.box(k, 48 + i * 137, 262, 128, 70, t, ls, "tool")

    # Camada 4 – dados
    d.group(36, 40, 570, 190, "Dados (local)", "data")
    d.line(300, 250, 300, 230, "consultas parametrizadas + RAG")
    d.box("csv", 48, 140, 120, 62, "CSV Open DATASUS", ["INFLUD25 (somente", "leitura) + dicionário"], "data")
    d.box("etl", 180, 140, 128, 62, "ETL (src/data/)", ["validar → limpar →", "flags → pseudonimizar"], "data")
    d.box("duck", 320, 140, 132, 62, "DuckDB", ["srag_casos (minimizado)", "views · data_versions"], "data")
    d.box("repo", 320, 56, 132, 62, "SragRepository", ["consultas parametrizadas", "(sem SQL livre)"], "data")
    d.box("vec", 464, 140, 132, 62, "ChromaDB (vetorial)", ["docs oficiais + notícias", "fonte · URL · data"], "data")
    d.box("emb", 464, 56, 132, 62, "Embeddings", ["chroma-default (ONNX)", "ou OpenAI / Ollama"], "data")
    d.arrow("csv", "right", "etl", "left")
    d.arrow("etl", "right", "duck", "left")
    d.arrow("repo", "top", "duck", "bottom")
    d.arrow("emb", "top", "vec", "bottom")

    # Fontes externas
    d.group(624, 40, 260, 190, "Fontes externas (falha não interrompe)", "ext")
    d.line(797, 250, 797, 230, "HTTP com timeout")
    d.box("news", 636, 128, 236, 74, "Notícias reais", ["Google News RSS · gov.br/saúde", "Agência Fiocruz · OMS",
                                                   "texto sanitizado (anti-injeção)"], "ext")
    d.box("ibge", 636, 52, 236, 66, "IBGE API", ["população (mortalidade por", "100 mil hab.) com cache"], "ext")

    # Saídas e governança
    d.group(902, 40, 248, 190, "Saídas e governança", "out")
    d.line(1010, 250, 1010, 230, "")
    d.box("pdf", 914, 148, 224, 50, "Relatório PDF + gráficos", ["reports/ · reports/index.jsonl"], "out")
    d.box("audit", 914, 94, 224, 48, "Auditoria (append-only)", ["logs/audit/*.jsonl (nós 8 e 10)"], "out")
    d.box("logs", 914, 48, 224, 40, "Logs estruturados JSON", [], "out")

    c.setFillColor(MUTED)
    c.setFont(regular, 7.5)
    c.drawString(36, 22, "Indicadores são calculados apenas por código Python/SQL parametrizado; o LLM recebe o "
                 "contexto já validado e só redige o texto. Ocupação de UTI e cobertura vacinal ficam "
                 "“indisponíveis” sem fonte oficial (CNES / SI-PNI).")
    c.showPage()
    c.save()
    print(f"Diagrama gerado: {OUT.relative_to(ROOT)}")
    return OUT


if __name__ == "__main__":
    main()
