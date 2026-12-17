"""Gera docs/DATA_DICTIONARY.md a partir do CSV real e do dicionário oficial (PDF).

Para cada uma das colunas do CSV: significado (dicionário oficial do Ministério da
Saúde), tipo oficial e tipo observado, % de ausência medido no arquivo, relevância
para o projeto, tratamento aplicado e justificativa. Nenhum valor é digitado à mão:
os percentuais vêm do arquivo e as descrições, do PDF oficial.

Uso: ``python run.py dictionary``
"""

from __future__ import annotations

import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.config.settings import get_settings  # noqa: E402
from src.data.schema import KEPT_COLUMNS, REQUIRED_COLUMNS, exclusion_reason  # noqa: E402

OUT = ROOT / "docs" / "DATA_DICTIONARY.md"
PDF = ROOT / "Dicionario_de_Dados_SRAG_Hospitalizado.pdf"
FIELD_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,}$")


#: Campos presentes no CSV mas ausentes das tabelas do PDF oficial. Descrição inferida do
#: nome do campo e marcada como tal no documento gerado (não é apresentada como oficial).
INFERRED = {
    "CO_MUN_NOT": "Código IBGE do município da unidade notificadora",
    "ID_MN_RESI": "Nome do município de residência", "CO_MUN_RES": "Código IBGE do município de residência",
    "ID_REGIONA": "Nome da regional de saúde da notificação", "CO_REGIONA": "Código da regional de saúde da notificação",
    "ID_MUNICIP": "Nome do município da unidade notificadora", "COD_IDADE": "Idade codificada (formato SINAN)",
    "ID_PAIS": "Nome do país de residência", "CO_PAIS": "Código do país de residência",
    "ID_RG_RESI": "Nome da regional de saúde de residência", "CO_RG_RESI": "Código da regional de saúde de residência",
    "TABAG": "Tabagismo (fator de risco)", "ID_RG_INTE": "Nome da regional de saúde da internação",
    "CO_RG_INTE": "Código da regional de saúde da internação", "ID_MN_INTE": "Nome do município de internação",
    "CO_MU_INTE": "Código IBGE do município de internação", "NM_UN_INTE": "Nome da unidade de internação",
    "HISTO_VGM": "Histórico de viagem internacional", "PAIS_VGM": "País da viagem",
    "CO_PS_VGM": "Código do país da viagem", "LO_PS_VGM": "Local da viagem", "DT_VGM": "Data de ida da viagem",
    "DT_RT_VGM": "Data de retorno da viagem", "PCR_SARS2": "RT-PCR positivo para SARS-CoV-2",
    "PAC_COCBO": "Código CBO da ocupação do paciente", "PAC_DSCBO": "Descrição da ocupação do paciente",
    "DOSE_ADIC": "Data da dose adicional da vacina COVID-19", "DOS_RE_BI": "Data do reforço bivalente COVID-19",
    "FAB_COV_1": "Fabricante da 1ª dose COVID-19", "FAB_COV_2": "Fabricante da 2ª dose COVID-19",
    "FAB_ADIC": "Fabricante da dose adicional", "FAB_RE_BI": "Fabricante do reforço bivalente",
    "LOTE_ADIC": "Lote da dose adicional", "LOT_RE_BI": "Lote do reforço bivalente",
    "SURTO_SG": "Caso vinculado a surto de síndrome gripal", "CO_DETEC": "Codetecção de vírus respiratórios",
    "VG_OMS": "Linhagem/variante (classificação OMS)", "VG_OMSOUT": "Outra variante OMS (texto)",
    "VG_LIN": "Linhagem genômica (texto)", "VG_MET": "Método de sequenciamento genômico",
    "VG_METOUT": "Outro método de sequenciamento (texto)", "VG_DTRES": "Data do resultado genômico",
    "VG_ENC": "Amostra encaminhada para sequenciamento", "VG_REINF": "Suspeita de reinfecção (vigilância genômica)",
    "VG_CODEST": "Código do estudo genômico", "REINF": "Suspeita de reinfecção",
}


def _clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\n", " ")).strip()


def official_dictionary(pdf: Path) -> dict[str, dict[str, str]]:
    """Extrai {campo: {rotulo, tipo, descricao}} das tabelas do PDF oficial."""
    import pdfplumber

    out: dict[str, dict[str, str]] = {}
    if not pdf.exists():
        return out
    with pdfplumber.open(pdf) as doc:
        for page in doc.pages:
            for table in page.extract_tables():
                for row in table:
                    cells = [c or "" for c in row]
                    if len(cells) < 4:
                        continue
                    name = _clean(cells[-1])
                    if not FIELD_RE.match(name) or name in out:
                        continue
                    label = re.sub(r"^\d+\s*[-–]\s*", "", _clean(cells[0]))
                    out[name] = {"rotulo": label, "tipo": _clean(cells[1]), "descricao": _clean(cells[3])}
    return out


def observed_type(series: pd.Series) -> str:
    s = series.dropna()
    s = s[s.str.strip() != ""]
    if s.empty:
        return "vazio"
    sample = s.sample(min(len(s), 2000), random_state=0)
    if sample.str.match(r"^\d{4}-\d{2}-\d{2}").mean() > 0.95 or sample.str.match(r"^\d{2}/\d{2}/\d{4}$").mean() > 0.95:
        return "data"
    if sample.str.match(r"^-?\d+(\.\d+)?$").mean() > 0.95:
        return "numérico/código"
    return "texto"


def relevance(col: str) -> str:
    if col in REQUIRED_COLUMNS:
        return "Alta (obrigatória)"
    if col in KEPT:
        return "Média/alta (mantida)"
    return "Baixa para o escopo (excluída)"


KEPT = {k.source: k for k in KEPT_COLUMNS}


def main() -> Path:
    settings = get_settings()
    csv = settings.raw_csv_path
    df = pd.read_csv(csv, sep=";", dtype=str, keep_default_na=False, encoding="utf-8")
    official = official_dictionary(PDF)
    n = len(df)
    rows = []
    for col in df.columns:
        values = df[col].str.strip()
        missing = (values == "").mean() * 100
        info = official.get(col, {})
        meaning = info.get("rotulo") or "—"
        if info.get("descricao") and info["descricao"].lower() not in meaning.lower():
            meaning = f"{meaning}: {info['descricao']}"
        if not info:
            meaning = (f"{INFERRED[col]} (inferido do nome; ausente do PDF oficial)" if col in INFERRED
                       else "Campo não descrito no dicionário oficial em PDF.")
        kept = KEPT.get(col)
        if kept:
            treatment = f"Mantida como `{kept.target}`. {kept.treatment}"
            reason = kept.meaning + " — necessária para indicadores, filtros ou controle de qualidade."
        else:
            treatment = "Excluída na extração (não chega ao banco analítico)."
            reason = exclusion_reason(col) or "Fora do escopo dos indicadores."
        rows.append({
            "Coluna": col, "Significado (dicionário oficial)": meaning[:220],
            "Tipo oficial": info.get("tipo", "—") or "—",
            "Tipo observado": observed_type(df[col].replace("", pd.NA)),
            "% ausente": f"{missing:.2f}".replace(".", ","),
            "Relevância": relevance(col), "Tratamento": treatment, "Justificativa": reason,
        })

    kept_n = sum(1 for r in rows if r["Coluna"] in KEPT)
    header = (
        "# Dicionário de dados – SIVEP-Gripe / SRAG 2025\n\n"
        "> Gerado automaticamente por `scripts/build_data_dictionary.py` em "
        f"{datetime.now(timezone.utc):%d/%m/%Y %H:%M} UTC. Não edite à mão: rode `python run.py dictionary`.\n\n"
        + f"- **Arquivo analisado:** `{csv.name}` ({f'{n:,}'.replace(',', '.')} registros, {len(df.columns)} colunas).\n"
        + f"- **Significados e tipos oficiais:** `{PDF.name}` (Ministério da Saúde).\n"
        "- **% ausente:** proporção de células vazias medida no próprio arquivo.\n"
        f"- **Colunas mantidas:** {kept_n}; **excluídas:** {len(rows) - kept_n} "
        "(minimização de dados – LGPD art. 6º, III).\n\n"
        "## Critérios\n\n"
        "| Relevância | Critério |\n|---|---|\n"
        "| Alta (obrigatória) | Sem ela não é possível calcular os indicadores; a ausência no CSV interrompe o ETL. |\n"
        "| Média/alta (mantida) | Usada em indicadores auxiliares, filtros, datas de referência ou qualidade. |\n"
        "| Baixa para o escopo (excluída) | Não contribui para os indicadores ou traz risco de reidentificação. |\n\n"
        "Valores ausentes **nunca** são imputados: datas ausentes ficam nulas, categorias ausentes recebem "
        "rótulo explícito (“Não informado”, “Sem desfecho registrado”) e casos sem desfecho não entram no "
        "denominador da letalidade. Datas impossíveis (ex.: ano 2202) são anuladas e contadas no relatório do ETL.\n\n"
        "## Colunas mantidas\n\n"
    )
    table = pd.DataFrame(rows)

    def md(frame: pd.DataFrame) -> str:
        cols = list(frame.columns)
        lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
        for _, r in frame.iterrows():
            lines.append("| " + " | ".join(str(r[c]).replace("|", "/") for c in cols) + " |")
        return "\n".join(lines)

    kept_rows = table[table["Coluna"].isin(KEPT)]
    excl_rows = table[~table["Coluna"].isin(KEPT)]
    body = (header + md(kept_rows) + "\n\n## Colunas excluídas\n\n"
            + md(excl_rows.drop(columns=["Tratamento"])) + "\n")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(body, encoding="utf-8")
    print(f"Dicionário gerado: {OUT.relative_to(ROOT)} ({len(rows)} colunas, "
          f"{sum(1 for c in df.columns if c in official)} descritas no PDF oficial)")
    return OUT


if __name__ == "__main__":
    main()
