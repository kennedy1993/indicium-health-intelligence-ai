"""Indicadores epidemiológicos – funções puras, determinísticas e testáveis.

Nenhum indicador é calculado pelo LLM. Cada função retorna um
:class:`IndicatorResult` com valor, unidade, numerador, denominador, período,
fonte, data de atualização e situação de disponibilidade. Quando os dados
necessários não existem, o indicador é retornado como ``indisponivel`` com a
justificativa – nunca com um valor estimado.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

import pandas as pd
from pydantic import BaseModel, Field

Status = Literal["disponivel", "indisponivel", "dados_insuficientes"]

SIVEP_SOURCE = "SIVEP-Gripe / Open DATASUS – SRAG hospitalizado (INFLUD25)"


class IndicatorResult(BaseModel):
    """Resultado padronizado e auditável de um indicador."""

    key: str
    name: str
    status: Status
    value: float | None = None
    unit: str = "%"
    numerator: float | None = None
    denominator: float | None = None
    numerator_definition: str = ""
    denominator_definition: str = ""
    formula: str = ""
    period_start: date | None = None
    period_end: date | None = None
    comparison_start: date | None = None
    comparison_end: date | None = None
    source: str = SIVEP_SOURCE
    last_update: date | None = None
    notes: list[str] = Field(default_factory=list)
    extras: dict = Field(default_factory=dict)

    def display_value(self) -> str:
        """Valor formatado para exibição (pt-BR)."""
        if self.status != "disponivel" or self.value is None:
            return "Indisponível" if self.status == "indisponivel" else "Dados insuficientes"
        sign = "+" if self.key.startswith("growth") and self.value > 0 else ""
        return f"{sign}{self.value:.1f}".replace(".", ",") + (f" {self.unit}" if self.unit != "%" else "%")


# --------------------------------------------------------------------------
# Funções matemáticas elementares
# --------------------------------------------------------------------------
def percent_change(current: float, previous: float) -> float | None:
    """Variação percentual. Retorna ``None`` quando o período anterior é zero.

    Divisão por zero não tem valor definido: o indicador deve ser reportado como
    "dados insuficientes" junto com a variação absoluta, e não como infinito.
    """
    if current < 0 or previous < 0:
        raise ValueError("Contagens não podem ser negativas.")
    if previous == 0:
        return None
    return (current - previous) / previous * 100


def safe_proportion(numerator: float, denominator: float) -> float | None:
    """Proporção percentual; ``None`` se o denominador for zero."""
    if numerator < 0 or denominator < 0:
        raise ValueError("Numerador e denominador não podem ser negativos.")
    if numerator > denominator:
        raise ValueError("Numerador maior que o denominador.")
    if denominator == 0:
        return None
    return numerator / denominator * 100


# --------------------------------------------------------------------------
# 5.1 – Taxa de aumento de casos
# --------------------------------------------------------------------------
def case_growth(
    daily: pd.DataFrame,
    data_cut: date,
    window_days: int,
    reporting_delay_days: int,
    consolidated: bool = True,
) -> IndicatorResult:
    """Variação percentual de casos (janela atual vs. janela anterior equivalente).

    Args:
        daily: colunas ``data`` e ``casos`` (por data de primeiros sintomas).
        data_cut: data de corte da base.
        window_days: 7 ou 30 (qualquer inteiro positivo é aceito).
        reporting_delay_days: dias finais descartados quando ``consolidated``.
        consolidated: se True, as janelas terminam em ``data_cut - atraso``.
    """
    if window_days <= 0:
        raise ValueError("window_days deve ser positivo.")
    end = data_cut - timedelta(days=reporting_delay_days if consolidated else 0)
    cur_start = end - timedelta(days=window_days - 1)
    prev_end = cur_start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=window_days - 1)

    s = pd.Series(dtype="float64")
    if not daily.empty:
        s = daily.assign(data=pd.to_datetime(daily["data"]).dt.date).groupby("data")["casos"].sum()
    coverage_start = min(s.index) if len(s) else None
    current = float(s[(s.index >= cur_start) & (s.index <= end)].sum()) if len(s) else 0.0
    previous = float(s[(s.index >= prev_start) & (s.index <= prev_end)].sum()) if len(s) else 0.0

    res = IndicatorResult(
        key=f"growth_{window_days}d",
        name=f"Taxa de aumento de casos ({window_days} dias vs. {window_days} dias anteriores)",
        status="disponivel",
        numerator=current - previous,
        denominator=previous,
        numerator_definition=f"Casos na janela atual ({current:.0f}) − casos na janela anterior ({previous:.0f})",
        denominator_definition="Casos na janela anterior (por data de primeiros sintomas)",
        formula="((casos período atual − casos período anterior) / casos período anterior) × 100",
        period_start=cur_start, period_end=end,
        comparison_start=prev_start, comparison_end=prev_end,
        last_update=data_cut,
        extras={"casos_periodo_atual": current, "casos_periodo_anterior": previous,
                "variacao_absoluta": current - previous, "janela_consolidada": consolidated},
    )
    if consolidated:
        res.notes.append(
            f"Os últimos {reporting_delay_days} dias antes do corte ({data_cut:%d/%m/%Y}) foram excluídos "
            "por atraso de notificação; a comparação usa apenas o período consolidado."
        )
    else:
        res.notes.append("ATENÇÃO: janela inclui período não consolidado; a queda recente tende a ser artefato de atraso.")
    if coverage_start is None or prev_start < coverage_start:
        res.status = "dados_insuficientes"
        res.notes.append("A janela de comparação começa antes do início da cobertura da base.")
        return res
    value = percent_change(current, previous)
    if value is None:
        res.status = "dados_insuficientes"
        res.notes.append("Sem casos no período anterior: variação percentual indefinida (divisão por zero). "
                         "Use a variação absoluta.")
        return res
    res.value = round(value, 2)
    if previous < 20:
        res.notes.append("Base de comparação pequena (<20 casos): variação percentual instável.")
    return res


# --------------------------------------------------------------------------
# 5.2 – Taxa de mortalidade (proporção de óbitos entre casos)
# --------------------------------------------------------------------------
def case_fatality(
    outcomes: dict[str, int],
    data_cut: date,
    period_start: date | None = None,
    period_end: date | None = None,
    min_denominator: int = 1,
) -> IndicatorResult:
    """Proporção de óbitos por SRAG entre os casos com desfecho conhecido.

    Numerador: ``EVOLUCAO = 2`` (óbito por SRAG). Denominador: ``EVOLUCAO ∈ {1,2,3}``.
    Casos sem desfecho (vazio) ou ignorados (9) NÃO entram no denominador – não são
    tratados como sobreviventes. A taxa de mortalidade POPULACIONAL não é calculada
    aqui (exigiria população de referência e cobertura completa de óbitos).
    """
    deaths = outcomes.get("obitos_srag", 0)
    other = outcomes.get("obitos_outras", 0)
    known = outcomes.get("desfecho_conhecido", 0)
    total = outcomes.get("total", 0)
    res = IndicatorResult(
        key="case_fatality",
        name="Proporção de óbitos por SRAG entre casos com desfecho conhecido",
        status="disponivel",
        numerator=deaths, denominator=known,
        numerator_definition="Casos com EVOLUCAO = 2 (óbito por SRAG)",
        denominator_definition="Casos com EVOLUCAO ∈ {1 cura, 2 óbito SRAG, 3 óbito outras causas}",
        formula="(óbitos por SRAG / casos com desfecho conhecido) × 100",
        period_start=period_start, period_end=period_end, last_update=data_cut,
        extras={
            "total_casos": total,
            "casos_sem_desfecho_ou_ignorado": total - known,
            "completude_desfecho_pct": round(known / total * 100, 2) if total else None,
            "obitos_outras_causas": other,
            "proporcao_obitos_todas_causas_pct": (
                round(safe_proportion(deaths + other, known), 2) if known else None
            ),
        },
        notes=[
            "Indicador hospitalar (letalidade entre casos de SRAG hospitalizados), não taxa de mortalidade populacional.",
            "Casos recentes têm maior chance de estar sem desfecho; a proporção pode mudar com a atualização da base.",
        ],
    )
    if known < max(min_denominator, 1):
        res.status = "dados_insuficientes"
        res.notes.append("Nenhum caso com desfecho conhecido no recorte.")
        return res
    res.value = round(safe_proportion(deaths, known), 2)
    return res


def population_mortality_rate(
    deaths: int,
    population: int | None,
    population_year: int | None,
    population_source: str,
    data_cut: date,
    period_start: date | None,
    period_end: date | None,
    locality: str,
) -> IndicatorResult:
    """Óbitos por SRAG registrados por 100 mil habitantes (complementar).

    Usa população oficial do IBGE. Inclui apenas óbitos de casos hospitalizados
    notificados ao SIVEP-Gripe no período (subestima a mortalidade total).
    """
    res = IndicatorResult(
        key="population_mortality",
        name=f"Óbitos por SRAG por 100 mil habitantes ({locality}, período da base)",
        status="indisponivel", unit="por 100 mil hab.",
        numerator=deaths, denominator=population,
        numerator_definition="Óbitos por SRAG (EVOLUCAO = 2) entre casos notificados no período",
        denominator_definition=f"População residente estimada ({population_year or 'n/d'})",
        formula="(óbitos por SRAG / população residente) × 100.000",
        period_start=period_start, period_end=period_end, last_update=data_cut,
        source=f"{SIVEP_SOURCE}; {population_source}",
        notes=["Não é anualizada; cobre apenas o período da base e óbitos com desfecho já registrado.",
               "Óbitos ainda sem desfecho registrado não estão incluídos (subestimação)."],
    )
    if not population:
        res.notes.append("População oficial indisponível (API do IBGE inacessível); indicador não calculado.")
        return res
    res.status = "disponivel"
    res.value = round(deaths / population * 100_000, 2)
    return res


# --------------------------------------------------------------------------
# 5.3 – Taxa de ocupação de UTI
# --------------------------------------------------------------------------
class IcuCapacityData(BaseModel):
    """Dados oficiais de capacidade/ocupação de leitos de UTI."""

    occupied_beds: int = Field(ge=0)
    total_beds: int = Field(gt=0)
    reference_date: date
    source: str
    scope: str = "Brasil"


ICU_UNAVAILABLE_REASON = (
    "O CSV do SIVEP-Gripe registra pacientes com SRAG internados em UTI, mas não contém a "
    "capacidade de leitos nem a ocupação total de UTI (todas as causas). O 'Registro de Ocupação "
    "Hospitalar' do Ministério da Saúde foi descontinuado e o CNES informa capacidade, não ocupação. "
    "Configure ICU_CAPACITY_FILE com um extrato oficial (leitos ocupados e existentes) para habilitar o indicador."
)


def icu_occupancy(capacity: IcuCapacityData | None, data_cut: date | None = None) -> IndicatorResult:
    """Taxa de ocupação de UTI = leitos ocupados / leitos disponíveis × 100.

    Retorna ``indisponivel`` quando não há fonte oficial de capacidade configurada.
    Pacientes de SRAG em UTI NÃO são usados como substituto da ocupação total.
    """
    res = IndicatorResult(
        key="icu_occupancy",
        name="Taxa de ocupação de leitos de UTI",
        status="indisponivel",
        numerator_definition="Leitos de UTI ocupados (todas as causas) – fonte oficial de ocupação",
        denominator_definition="Leitos de UTI existentes/disponíveis – fonte oficial (ex.: CNES)",
        formula="(leitos de UTI ocupados / total de leitos de UTI disponíveis) × 100",
        source="Não configurada",
        last_update=data_cut,
    )
    if capacity is None:
        res.notes.append(ICU_UNAVAILABLE_REASON)
        return res
    if capacity.occupied_beds > capacity.total_beds:
        res.status = "dados_insuficientes"
        res.notes.append("Fonte inconsistente: leitos ocupados maiores que leitos disponíveis.")
        return res
    res.status = "disponivel"
    res.numerator = capacity.occupied_beds
    res.denominator = capacity.total_beds
    res.value = round(safe_proportion(capacity.occupied_beds, capacity.total_beds), 2)
    res.source = capacity.source
    res.period_start = res.period_end = capacity.reference_date
    res.last_update = capacity.reference_date
    res.extras["escopo"] = capacity.scope
    return res


def icu_admission_proportion(icu: dict[str, int], data_cut: date) -> IndicatorResult:
    """Indicador AUXILIAR: proporção de casos de SRAG que foram para UTI.

    Não é taxa de ocupação – descreve gravidade entre os casos notificados.
    """
    res = IndicatorResult(
        key="icu_admission_share",
        name="Proporção de casos de SRAG internados em UTI (auxiliar – NÃO é ocupação de leitos)",
        status="disponivel",
        numerator=icu.get("uti_sim", 0), denominator=icu.get("uti_informado", 0),
        numerator_definition="Casos com UTI = 1 (Sim)",
        denominator_definition="Casos com UTI ∈ {1 Sim, 2 Não}",
        formula="(casos em UTI / casos com informação de UTI) × 100",
        last_update=data_cut,
        notes=["Mede gravidade entre os casos de SRAG; não informa capacidade nem ocupação hospitalar."],
    )
    value = safe_proportion(res.numerator, res.denominator) if res.denominator else None
    if value is None:
        res.status = "dados_insuficientes"
    else:
        res.value = round(value, 2)
    return res


# --------------------------------------------------------------------------
# 5.4 – Taxa de vacinação da população
# --------------------------------------------------------------------------
class VaccinationData(BaseModel):
    """Dados oficiais de vacinação com definição explícita do numerador."""

    metric_type: Literal["pessoas_vacinadas", "esquema_completo", "doses_aplicadas"]
    vaccinated: int = Field(ge=0)
    eligible_population: int = Field(gt=0)
    vaccine: str
    target_group: str
    reference_date: date
    source: str
    population_source: str


VACCINATION_UNAVAILABLE_REASON = (
    "O CSV do SIVEP-Gripe informa apenas o status vacinal dos CASOS hospitalizados, não da população. "
    "A cobertura vacinal exige o número de pessoas vacinadas (SI-PNI / Ministério da Saúde) e a "
    "população elegível (IBGE ou estimativa oficial do PNI). Configure VACCINATION_COVERAGE_FILE com "
    "um extrato oficial para habilitar o indicador."
)


def vaccination_coverage(data: VaccinationData | None, data_cut: date | None = None) -> IndicatorResult:
    """Cobertura vacinal = pessoas vacinadas (definição da fonte) / população elegível × 100.

    Doses aplicadas NÃO são aceitas como numerador: uma pessoa pode receber
    várias doses; nesse caso o indicador fica ``dados_insuficientes``.
    """
    res = IndicatorResult(
        key="vaccination_coverage",
        name="Taxa de vacinação da população",
        status="indisponivel",
        numerator_definition="Pessoas vacinadas conforme definição da fonte oficial",
        denominator_definition="População elegível de referência",
        formula="(população vacinada / população elegível) × 100",
        source="Não configurada",
        last_update=data_cut,
    )
    if data is None:
        res.notes.append(VACCINATION_UNAVAILABLE_REASON)
        return res
    res.source = f"{data.source}; população: {data.population_source}"
    res.period_end = res.last_update = data.reference_date
    res.extras.update(vacina=data.vaccine, grupo_alvo=data.target_group, tipo_metrica=data.metric_type)
    if data.metric_type == "doses_aplicadas":
        res.status = "dados_insuficientes"
        res.notes.append("A fonte informa DOSES aplicadas, não pessoas vacinadas: cobertura não pode ser "
                         "calculada sem deduplicar pessoas. Valor não apresentado.")
        return res
    res.status = "disponivel"
    res.numerator = data.vaccinated
    res.denominator = data.eligible_population
    res.value = round(data.vaccinated / data.eligible_population * 100, 2)
    res.numerator_definition = (
        "Pessoas com esquema vacinal completo" if data.metric_type == "esquema_completo"
        else "Pessoas vacinadas (ao menos uma dose, conforme a fonte)"
    )
    if res.value > 100:
        res.notes.append("Cobertura acima de 100%: indica defasagem da estimativa populacional ou "
                         "vacinação de não residentes; interpretar com cautela.")
    return res


def vaccination_status_among_cases(v: dict[str, int], data_cut: date) -> IndicatorResult:
    """Indicador AUXILIAR: % de casos de SRAG com registro de vacina contra gripe."""
    res = IndicatorResult(
        key="vaccination_among_cases",
        name="Casos de SRAG com vacina contra gripe registrada (auxiliar – NÃO é cobertura populacional)",
        status="disponivel",
        numerator=v.get("gripe_sim", 0), denominator=v.get("gripe_informado", 0),
        numerator_definition="Casos com VACINA = 1 (vacinado na última campanha)",
        denominator_definition="Casos com VACINA ∈ {1 Sim, 2 Não}",
        formula="(casos vacinados / casos com informação vacinal) × 100",
        last_update=data_cut,
        extras={"covid_sim": v.get("covid_sim", 0), "covid_informado": v.get("covid_informado", 0)},
        notes=["Descreve apenas pessoas hospitalizadas por SRAG; não estima cobertura vacinal "
               "nem efetividade da vacina."],
    )
    value = safe_proportion(res.numerator, res.denominator) if res.denominator else None
    if value is None:
        res.status = "dados_insuficientes"
    else:
        res.value = round(value, 2)
    return res
