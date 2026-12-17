"""Esquema e codificações oficiais do SIVEP-Gripe (SRAG Hospitalizado).

Fonte: *Dicionário de Dados – Ficha de Registro Individual – Casos de SRAG
Hospitalizados* (Ministério da Saúde / SVS, 19/09/2022). Este módulo é a fonte
única de verdade para nomes de colunas, códigos de categorias e para a decisão
de manter ou excluir cada coluna (minimização de dados – LGPD).
"""

from __future__ import annotations

from dataclasses import dataclass, field

# --------------------------------------------------------------------------
# Codificações oficiais (dicionário de dados)
# --------------------------------------------------------------------------
YES_NO_IGN: dict[str, str] = {"1": "Sim", "2": "Não", "9": "Ignorado"}

SEXO: dict[str, str] = {"M": "Masculino", "F": "Feminino", "I": "Ignorado"}

TP_IDADE: dict[str, str] = {"1": "Dia", "2": "Mês", "3": "Ano"}

SUPORT_VEN: dict[str, str] = {
    "1": "Sim, invasivo",
    "2": "Sim, não invasivo",
    "3": "Não",
    "9": "Ignorado",
}

CLASSI_FIN: dict[str, str] = {
    "1": "SRAG por influenza",
    "2": "SRAG por outro vírus respiratório",
    "3": "SRAG por outro agente etiológico",
    "4": "SRAG não especificado",
    "5": "SRAG por covid-19",
}

CRITERIO: dict[str, str] = {
    "1": "Laboratorial",
    "2": "Clínico epidemiológico",
    "3": "Clínico",
    "4": "Clínico imagem",
}

EVOLUCAO: dict[str, str] = {
    "1": "Cura",
    "2": "Óbito",
    "3": "Óbito por outras causas",
    "9": "Ignorado",
}

#: Códigos de EVOLUCAO considerados desfecho conhecido.
OUTCOME_KNOWN_CODES: frozenset[str] = frozenset({"1", "2", "3"})
#: Óbito por SRAG (numerador principal da proporção de óbitos).
DEATH_SRAG_CODE = "2"
#: Óbito por outras causas (numerador complementar para óbito por todas as causas).
DEATH_OTHER_CODE = "3"

AGE_BANDS: list[tuple[int, int, str]] = [
    (0, 1, "<1 ano"),
    (1, 5, "1-4 anos"),
    (5, 10, "5-9 anos"),
    (10, 20, "10-19 anos"),
    (20, 40, "20-39 anos"),
    (40, 60, "40-59 anos"),
    (60, 80, "60-79 anos"),
    (80, 200, "80+ anos"),
]

UF_CODES: frozenset[str] = frozenset(
    "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split()
)


# --------------------------------------------------------------------------
# Colunas mantidas no banco analítico
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class KeptColumn:
    """Coluna original mantida (com o nome padronizado de destino)."""

    source: str
    target: str
    kind: str  # date | category | code | text | numeric | id
    meaning: str
    treatment: str
    mapping: dict[str, str] | None = field(default=None)


KEPT_COLUMNS: list[KeptColumn] = [
    KeptColumn("NU_NOTIFIC", "record_id", "id", "Número do registro da notificação",
               "Pseudonimizado com SHA-256 + salt (nunca persistido em claro)."),
    KeptColumn("DT_NOTIFIC", "dt_notificacao", "date", "Data de preenchimento da notificação",
               "Convertida de AAAA-MM-DD; datas fora do intervalo válido → nulo + flag."),
    KeptColumn("SEM_NOT", "se_notificacao", "numeric", "Semana epidemiológica da notificação",
               "Convertida para inteiro."),
    KeptColumn("DT_SIN_PRI", "dt_sintomas", "date", "Data dos primeiros sintomas",
               "Data de referência para séries temporais (padrão de vigilância)."),
    KeptColumn("SEM_PRI", "se_sintomas", "numeric", "Semana epidemiológica dos primeiros sintomas",
               "Convertida para inteiro."),
    KeptColumn("DT_DIGITA", "dt_digitacao", "date", "Data de digitação no sistema",
               "Usada para definir a data de corte/atualização da base."),
    KeptColumn("SG_UF_NOT", "uf_notificacao", "category", "UF da unidade notificadora",
               "Sigla validada contra a lista de UFs do IBGE."),
    KeptColumn("CO_MUN_NOT", "cod_mun_notificacao", "code", "Código IBGE do município notificador",
               "Mantido como texto (6 dígitos)."),
    KeptColumn("SG_UF", "uf_residencia", "category", "UF de residência",
               "Sigla validada; filtro territorial padrão (critério de residência)."),
    KeptColumn("CO_MUN_RES", "cod_mun_residencia", "code", "Código IBGE do município de residência",
               "Mantido como texto (6 dígitos)."),
    KeptColumn("ID_MN_RESI", "municipio_residencia", "text", "Nome do município de residência",
               "Maiúsculas, espaços normalizados."),
    KeptColumn("CS_SEXO", "sexo", "category", "Sexo", "Decodificado (M/F/I).", SEXO),
    KeptColumn("NU_IDADE_N", "idade_valor", "numeric", "Idade informada",
               "Combinada com TP_IDADE para derivar idade em anos."),
    KeptColumn("TP_IDADE", "idade_unidade", "category", "Unidade da idade (dia/mês/ano)",
               "Decodificado.", TP_IDADE),
    KeptColumn("HOSPITAL", "internado", "category", "Houve internação?", "Decodificado.", YES_NO_IGN),
    KeptColumn("DT_INTERNA", "dt_internacao", "date", "Data da internação",
               "Aceita AAAA-MM-DD e timestamp; datas impossíveis → nulo + flag."),
    KeptColumn("UTI", "uti", "category", "Internado em UTI?", "Decodificado.", YES_NO_IGN),
    KeptColumn("DT_ENTUTI", "dt_entrada_uti", "date", "Data de entrada na UTI", "Validada."),
    KeptColumn("DT_SAIDUTI", "dt_saida_uti", "date", "Data de saída da UTI", "Validada."),
    KeptColumn("SUPORT_VEN", "suporte_ventilatorio", "category", "Uso de suporte ventilatório",
               "Decodificado.", SUPORT_VEN),
    KeptColumn("CLASSI_FIN", "classificacao_final", "category", "Classificação final do caso",
               "Decodificado; vazio → 'Em investigação/sem classificação'.", CLASSI_FIN),
    KeptColumn("CRITERIO", "criterio_encerramento", "category", "Critério de encerramento",
               "Decodificado.", CRITERIO),
    KeptColumn("EVOLUCAO", "evolucao", "category", "Evolução do caso",
               "Decodificado; vazio → 'Sem desfecho registrado' (NÃO tratado como cura).", EVOLUCAO),
    KeptColumn("DT_EVOLUCA", "dt_evolucao", "date", "Data da alta ou óbito", "Validada."),
    KeptColumn("DT_ENCERRA", "dt_encerramento", "date", "Data de encerramento do caso", "Validada."),
    KeptColumn("VACINA", "vacina_gripe", "category", "Recebeu vacina contra gripe na última campanha?",
               "Decodificado. Status dos CASOS – não é cobertura populacional.", YES_NO_IGN),
    KeptColumn("VACINA_COV", "vacina_covid", "category", "Recebeu vacina COVID-19?",
               "Decodificado. Status dos CASOS – não é cobertura populacional.", YES_NO_IGN),
]

KEPT_SOURCE_COLUMNS: list[str] = [c.source for c in KEPT_COLUMNS]

#: Colunas mínimas cuja ausência invalida a extração.
REQUIRED_COLUMNS: list[str] = [
    "NU_NOTIFIC", "DT_NOTIFIC", "DT_SIN_PRI", "DT_DIGITA", "SG_UF", "CS_SEXO",
    "NU_IDADE_N", "TP_IDADE", "EVOLUCAO", "UTI", "CLASSI_FIN", "HOSPITAL",
]

# --------------------------------------------------------------------------
# Motivos de exclusão (agrupados) – usados na documentação e na auditoria
# --------------------------------------------------------------------------
EXCLUSION_GROUPS: dict[str, tuple[str, list[str]]] = {
    "identificacao": (
        "Quase-identificador ou dado pessoal sensível (LGPD art. 5º, II); "
        "desnecessário para indicadores agregados.",
        ["DT_NASC", "CS_RACA", "CS_ETINIA", "POV_CT", "TP_POV_CT", "CS_ESCOL_N",
         "PAC_COCBO", "PAC_DSCBO", "TEM_CPF", "ESTRANG", "CS_GESTANT", "PUERPERA",
         "CS_ZONA", "COD_IDADE"],
    ),
    "texto_livre": (
        "Texto livre pode conter informação identificável e não é usado nos indicadores.",
        ["OUTRO_DES", "MORB_DESC", "OUT_ANTIV", "RAIOX_OUT", "TOMO_OUT", "OUT_AMOST",
         "FLUASU_OUT", "FLUBLI_OUT", "DS_PCR_OUT", "DS_AN_OUT", "CLASSI_OUT", "OUT_ANIM",
         "SOR_OUT", "OUT_SOR", "OUT_TRAT", "VG_OMSOUT", "VG_METOUT", "VG_LIN"],
    ),
    "vacina_lotes": (
        "Lotes/fabricantes/datas individuais de vacina: rastreáveis e fora do escopo "
        "(cobertura vacinal exige base populacional SI-PNI).",
        ["DOSE_1_COV", "DOSE_2_COV", "DOSE_REF", "DOSE_2REF", "DOSE_ADIC", "DOS_RE_BI",
         "FAB_COV_1", "FAB_COV_2", "FAB_COVRF", "FAB_COVRF2", "FAB_ADIC", "FAB_RE_BI",
         "LOTE_1_COV", "LOTE_2_COV", "LOTE_REF", "LOTE_REF2", "LOTE_ADIC", "LOT_RE_BI",
         "FNT_IN_COV", "DT_UT_DOSE", "MAE_VAC", "DT_VAC_MAE", "M_AMAMENTA", "DT_DOSEUNI",
         "DT_1_DOSE", "DT_2_DOSE"],
    ),
    "clinico_detalhado": (
        "Sinais, sintomas, comorbidades, exames e tratamentos individuais: não são "
        "necessários para os indicadores do projeto e o sistema não faz diagnóstico.",
        ["NOSOCOMIAL", "AVE_SUINO", "FEBRE", "TOSSE", "GARGANTA", "DISPNEIA", "DESC_RESP",
         "SATURACAO", "DIARREIA", "VOMITO", "OUTRO_SIN", "DOR_ABD", "FADIGA", "PERD_OLFT",
         "PERD_PALA", "FATOR_RISC", "CARDIOPATI", "HEMATOLOGI", "SIND_DOWN", "HEPATICA",
         "ASMA", "DIABETES", "NEUROLOGIC", "PNEUMOPATI", "IMUNODEPRE", "RENAL", "OBESIDADE",
         "OBES_IMC", "OUT_MORBI", "TABAG", "ANTIVIRAL", "TP_ANTIVIR", "DT_ANTIVIR",
         "TRAT_COV", "TIPO_TRAT", "DT_TRT_COV", "RAIOX_RES", "DT_RAIOX", "TOMO_RES", "DT_TOMO"],
    ),
    "laboratorio": (
        "Resultados laboratoriais detalhados: a etiologia consolidada já está em CLASSI_FIN.",
        ["AMOSTRA", "DT_COLETA", "TP_AMOSTRA", "PCR_RESUL", "DT_PCR", "POS_PCRFLU",
         "TP_FLU_PCR", "PCR_FLUASU", "PCR_FLUBLI", "POS_PCROUT", "PCR_SARS2", "PCR_VSR",
         "PCR_PARA1", "PCR_PARA2", "PCR_PARA3", "PCR_PARA4", "PCR_ADENO", "PCR_METAP",
         "PCR_BOCA", "PCR_RINO", "PCR_OUTRO", "TP_TES_AN", "DT_RES_AN", "RES_AN",
         "POS_AN_FLU", "TP_FLU_AN", "POS_AN_OUT", "AN_SARS2", "AN_VSR", "AN_PARA1",
         "AN_PARA2", "AN_PARA3", "AN_ADENO", "AN_OUTRO", "TP_AM_SOR", "DT_CO_SOR", "TP_SOR",
         "DT_RES", "RES_IGG", "RES_IGM", "RES_IGA", "CO_DETEC", "SURTO_SG"],
    ),
    "vigilancia_genomica": (
        "Vigilância genômica/viagem: >99% ausente ou 100% vazio.",
        ["HISTO_VGM", "PAIS_VGM", "CO_PS_VGM", "LO_PS_VGM", "DT_VGM", "DT_RT_VGM",
         "VG_OMS", "VG_MET", "VG_DTRES", "VG_ENC", "VG_REINF", "VG_CODEST", "REINF"],
    ),
    "redundante_territorial": (
        "Redundante (nome/código de regional, país, internação) – território de análise "
        "é o de residência; nome da unidade de saúde não é necessário.",
        ["ID_REGIONA", "CO_REGIONA", "ID_MUNICIP", "ID_PAIS", "CO_PAIS", "ID_RG_RESI",
         "CO_RG_RESI", "SG_UF_INTE", "ID_RG_INTE", "CO_RG_INTE", "ID_MN_INTE",
         "CO_MU_INTE", "NM_UN_INTE"],
    ),
}


def exclusion_reason(column: str) -> str | None:
    """Retorna o motivo documentado da exclusão de uma coluna, se houver."""
    for _group, (reason, cols) in EXCLUSION_GROUPS.items():
        if column in cols:
            return reason
    return None
