"""Gerador do relatório epidemiológico em PDF (ReportLab).

Estrutura (15 seções obrigatórias): título/data, resumo executivo, situação
epidemiológica, quatro indicadores obrigatórios, gráficos diário e mensal,
interpretação, notícias, fontes e links, limitações, observações metodológicas
e aviso de uso.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)
from xml.sax.saxutils import escape

from src.analytics.indicators import IndicatorResult

PRIMARY = colors.HexColor("#0e3d7e")
ACCENT = colors.HexColor("#257de0")
MUTED = colors.HexColor("#666666")
LIGHT = colors.HexColor("#eef4fc")

DISCLAIMER = (
    "Este relatório é produzido por uma ferramenta automatizada de monitoramento e apoio informacional. "
    "Não realiza diagnósticos, não recomenda tratamentos e não substitui a avaliação epidemiológica ou "
    "médica especializada nem as orientações oficiais das autoridades de saúde."
)

STATUS_PT = {"disponivel": "Disponível", "indisponivel": "Indisponível", "dados_insuficientes": "Dados insuficientes"}


def _register_font() -> tuple[str, str]:
    """Registra fonte TTF com suporte a Unicode (DejaVu do matplotlib ou Arial)."""
    candidates = []
    try:
        import matplotlib

        base = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
        candidates.append((base / "DejaVuSans.ttf", base / "DejaVuSans-Bold.ttf"))
    except ImportError:  # pragma: no cover
        pass
    candidates.append((Path("C:/Windows/Fonts/arial.ttf"), Path("C:/Windows/Fonts/arialbd.ttf")))
    candidates.append((Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
                       Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")))
    for regular, bold in candidates:
        if regular.exists() and bold.exists():
            pdfmetrics.registerFont(TTFont("ReportSans", str(regular)))
            pdfmetrics.registerFont(TTFont("ReportSans-Bold", str(bold)))
            return "ReportSans", "ReportSans-Bold"
    return "Helvetica", "Helvetica-Bold"


class NewsRef(BaseModel):
    """Notícia citada no relatório."""

    title: str
    url: str
    source_name: str
    source_type: str
    published_at: str = ""
    retrieved_at: str = ""


class ReportData(BaseModel):
    """Conteúdo validado do relatório."""

    title: str = "Relatório Epidemiológico de SRAG – Indicium HealthCare"
    generated_at: datetime
    execution_id: str
    data_version: dict = Field(default_factory=dict)
    scope: str = "Brasil"
    executive_summary: str
    situation: str
    interpretation: str
    narrative_origin: str = "deterministic-template"
    indicators: list[IndicatorResult]
    auxiliary_indicators: list[IndicatorResult] = Field(default_factory=list)
    daily_chart_png: Path | None = None
    monthly_chart_png: Path | None = None
    news: list[NewsRef] = Field(default_factory=list)
    news_period_note: str = ""
    limitations: list[str] = Field(default_factory=list)
    methodology: list[str] = Field(default_factory=list)
    quality_issues: list[str] = Field(default_factory=list)


def _p(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(text).replace("\n", "<br/>"), style)


#: Seções 4–7 do relatório: (número, título, prefixos das chaves dos indicadores).
INDICATOR_SECTIONS = [
    (4, "Taxa de aumento de casos", ("growth_",)),
    (5, "Taxa de mortalidade", ("case_fatality", "population_mortality")),
    (6, "Taxa de ocupação de UTI", ("icu_",)),
    (7, "Taxa de vacinação", ("vaccination_",)),
]


def _br_date(iso: str) -> str:
    """AAAA-MM-DD... → DD/MM/AAAA (ou 'n/d')."""
    d = (iso or "")[:10]
    return f"{d[8:10]}/{d[5:7]}/{d[:4]}" if len(d) == 10 and d[4] == "-" else "n/d"


def _fmt_num(v: float | None, decimals: int = 0) -> str:
    if v is None:
        return "—"
    s = f"{v:,.{decimals}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _period(ind: IndicatorResult) -> str:
    if ind.period_start and ind.period_end:
        txt = f"{ind.period_start:%d/%m/%Y} a {ind.period_end:%d/%m/%Y}"
    elif ind.period_end:
        txt = f"até {ind.period_end:%d/%m/%Y}"
    else:
        txt = "—"
    if ind.comparison_start and ind.comparison_end:
        txt += f"\nvs. {ind.comparison_start:%d/%m/%Y} a {ind.comparison_end:%d/%m/%Y}"
    return txt


class PdfReportGenerator:
    """Monta o PDF a partir de um :class:`ReportData` já validado."""

    def __init__(self) -> None:
        self.font, self.font_bold = _register_font()
        ss = getSampleStyleSheet()
        f, fb = self.font, self.font_bold
        self.st = {
            "title": ParagraphStyle("t", parent=ss["Title"], fontName=fb, fontSize=18, textColor=PRIMARY,
                                    alignment=TA_LEFT, spaceAfter=4),
            "subtitle": ParagraphStyle("s", parent=ss["Normal"], fontName=f, fontSize=9, textColor=MUTED),
            "h1": ParagraphStyle("h1", parent=ss["Heading2"], fontName=fb, fontSize=13, textColor=PRIMARY,
                                 spaceBefore=12, spaceAfter=6, keepWithNext=1),
            "h2": ParagraphStyle("h2", parent=ss["Heading3"], fontName=fb, fontSize=10.5, textColor=ACCENT,
                                 spaceBefore=6, spaceAfter=3),
            "body": ParagraphStyle("b", parent=ss["Normal"], fontName=f, fontSize=9.5, leading=13.5),
            "small": ParagraphStyle("sm", parent=ss["Normal"], fontName=f, fontSize=8, leading=10.5,
                                    textColor=MUTED),
            "cell": ParagraphStyle("c", parent=ss["Normal"], fontName=f, fontSize=7.8, leading=9.8),
            "cellb": ParagraphStyle("cb", parent=ss["Normal"], fontName=fb, fontSize=7.8, leading=9.8),
            "box": ParagraphStyle("box", parent=ss["Normal"], fontName=f, fontSize=8.5, leading=11.5,
                                  textColor=colors.HexColor("#5a3d00")),
        }

    def _footer(self, canvas, doc) -> None:
        canvas.saveState()
        canvas.setFont(self.font, 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(1.8 * cm, 1.1 * cm, "Indicium Health Intelligence AI – uso informacional; "
                                              "não substitui avaliação epidemiológica ou médica.")
        canvas.drawRightString(A4[0] - 1.8 * cm, 1.1 * cm, f"Página {doc.page}")
        canvas.setStrokeColor(ACCENT)
        canvas.setLineWidth(2)
        canvas.line(1.8 * cm, A4[1] - 1.2 * cm, A4[0] - 1.8 * cm, A4[1] - 1.2 * cm)
        canvas.restoreState()

    def _indicator_table(self, inds: list[IndicatorResult]) -> Table:
        st = self.st
        head = ["Indicador", "Valor", "Período analisado", "Num. / Denom.", "Fonte",
                "Atualizado em", "Situação"]
        rows = [[Paragraph(f'<font color="white">{h}</font>', st["cellb"]) for h in head]]
        for ind in inds:
            decimals = 0 if ind.numerator is None or float(ind.numerator).is_integer() else 2
            nd = (f"{_fmt_num(ind.numerator, decimals)} / {_fmt_num(ind.denominator)}"
                  if ind.numerator is not None and ind.denominator is not None else "—")
            rows.append([
                _p(ind.name, st["cell"]), _p(ind.display_value(), st["cellb"]), _p(_period(ind), st["cell"]),
                _p(nd, st["cell"]), _p(ind.source, st["cell"]),
                _p(ind.last_update.strftime("%d/%m/%Y") if ind.last_update else "—", st["cell"]),
                _p(STATUS_PT[ind.status], st["cellb"]),
            ])
        t = Table(rows, colWidths=[3.2 * cm, 2.2 * cm, 2.4 * cm, 2.5 * cm, 2.4 * cm, 2.3 * cm, 2.4 * cm],
                  repeatRows=1)
        style = [
            ("BACKGROUND", (0, 0), (-1, 0), PRIMARY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c8d3e0")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]
        for i, ind in enumerate(inds, start=1):
            if ind.status != "disponivel":
                style.append(("TEXTCOLOR", (6, i), (6, i), colors.HexColor("#a35200")))
        t.setStyle(TableStyle(style))
        return t

    def _indicator_details(self, ind: IndicatorResult) -> list:
        st = self.st
        items = [Paragraph(escape(ind.name), st["h2"]),
                 _p(f"Valor: {ind.display_value()}   |   Situação: {STATUS_PT[ind.status]}", st["body"]),
                 _p(f"Fórmula: {ind.formula}", st["small"]),
                 _p(f"Numerador: {ind.numerator_definition}", st["small"]),
                 _p(f"Denominador: {ind.denominator_definition}", st["small"])]
        for n in ind.notes:
            items.append(_p(f"• {n}", st["small"]))
        return [KeepTogether(items)]

    def generate(self, data: ReportData, output: Path) -> Path:
        """Gera o PDF e retorna o caminho."""
        output.parent.mkdir(parents=True, exist_ok=True)
        st = self.st
        doc = SimpleDocTemplate(str(output), pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm,
                                topMargin=1.7 * cm, bottomMargin=1.7 * cm, title=data.title,
                                author="Indicium Health Intelligence AI")
        dv = data.data_version
        story: list = [
            Paragraph("1. " + escape(data.title), st["title"]),
            _p(f"Gerado em {data.generated_at:%d/%m/%Y %H:%M} (UTC)  •  Execução {data.execution_id}  •  "
               f"Recorte: {data.scope}", st["subtitle"]),
            _p(f"Versão dos dados: {dv.get('data_version', 'n/d')}  •  Data de corte da base: "
               f"{_br_date(str(dv.get('data_cut_date', '')))}  •  Texto interpretativo: {data.narrative_origin}", st["subtitle"]),
            Spacer(1, 8),
        ]
        box = Table([[_p("AVISO: " + DISCLAIMER, st["box"])]], colWidths=[17.4 * cm])
        box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fff4dc")),
                                 ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#e0a100")),
                                 ("LEFTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 6),
                                 ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        story += [box,
                  Paragraph("2. Resumo executivo", st["h1"]), _p(data.executive_summary, st["body"]),
                  Spacer(1, 4), self._indicator_table(data.indicators),
                  Paragraph("3. Situação epidemiológica", st["h1"]), _p(data.situation, st["body"])]
        # Seções 4–7: um indicador obrigatório por seção, seguido do complementar correspondente.
        all_inds = data.indicators + data.auxiliary_indicators
        for number, title, prefixes in INDICATOR_SECTIONS:
            group = [i for i in all_inds if i.key.startswith(prefixes)]
            heading = Paragraph(f"{number}. {title}", st["h1"])
            if not group:
                story += [heading, _p("Indicador não calculado nesta execução.", st["body"])]
            for n, ind in enumerate(group):
                block = self._indicator_details(ind)[0]._content
                story.append(KeepTogether(([heading] if n == 0 else []) + list(block)))
        story.append(PageBreak())
        charts = ((8, "Gráfico diário dos últimos 30 dias", data.daily_chart_png,
                   "Casos por data de início dos sintomas até a data de corte. Trecho cinza: período não "
                   "consolidado por atraso de notificação."),
                  (9, "Gráfico mensal dos últimos 12 meses", data.monthly_chart_png,
                   "Meses sem cobertura no arquivo não são zero; o mês hachurado ainda não está consolidado."))
        for number, title, png, caption in charts:
            story.append(Paragraph(f"{number}. {title}", st["h1"]))
            if png and Path(png).exists():
                story += [Image(str(png), width=17.4 * cm, height=7.8 * cm), _p(caption, st["small"]), Spacer(1, 8)]
            else:
                story.append(_p(f"Gráfico indisponível. {caption}", st["small"]))
        story += [Paragraph("10. Interpretação dos indicadores", st["h1"]), _p(data.interpretation, st["body"])]
        story.append(Paragraph("11. Notícias relevantes", st["h1"]))
        if data.news_period_note:
            story.append(_p(data.news_period_note, st["small"]))
        if data.news:
            for n in data.news:
                tag = "Fonte oficial" if n.source_type == "oficial" else "Imprensa"
                story.append(Paragraph(
                    f"• <b>{escape(n.title)}</b> — {escape(n.source_name)} ({tag}; publicado em "
                    f"{_br_date(n.published_at)})", st["body"]))
        else:
            story.append(_p("Nenhuma notícia foi recuperada (fontes indisponíveis ou sem resultados).", st["body"]))
        story.append(Paragraph("12. Fontes e links consultados", st["h1"]))
        sources = [
            ("Open DATASUS – SRAG 2025 (SIVEP-Gripe), arquivo " + str(dv.get("source_file", "")),
             "https://opendatasus.saude.gov.br/"),
            ("Dicionário de Dados SIVEP-Gripe – SRAG Hospitalizado (MS/SVS, 19/09/2022)", "PDF fornecido com a base"),
        ]
        sources += [(f"{n.source_name}: {n.title}", n.url) for n in data.news]
        for name, url in sources:
            if url.startswith(("http://", "https://")):
                # Link clicável com texto curto (URLs do Google News têm centenas de caracteres).
                shown = url.split("/")[2] + ("/…" if len(url) > 60 else url[len(url.split("/")[2]) + 8:])
                ref = f"<link href='{escape(url)}' color='#257de0'>{escape(shown)}</link>"
            else:
                ref = f"<font color='#257de0'>{escape(url)}</font>"
            story.append(Paragraph(f"• {escape(name)}<br/><font size=7>{ref}</font>", st["small"]))
        story.append(Paragraph("13. Limitações dos dados", st["h1"]))
        for item in data.limitations + data.quality_issues:
            story.append(_p(f"• {item}", st["body"]))
        story.append(Paragraph("14. Observações metodológicas", st["h1"]))
        for item in data.methodology:
            story.append(_p(f"• {item}", st["body"]))
        story += [Paragraph("15. Aviso", st["h1"]), _p(DISCLAIMER, st["body"])]
        doc.build(story, onFirstPage=self._footer, onLaterPages=self._footer)
        return output
