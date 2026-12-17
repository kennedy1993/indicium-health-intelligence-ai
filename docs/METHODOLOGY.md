# Metodologia dos indicadores

Este documento descreve como cada indicador é calculado, o que entra no numerador e no
denominador, como são tratados ausentes e atrasos, e quando um indicador é declarado
**indisponível**. Todos os cálculos são feitos por código Python sobre consultas SQL
parametrizadas no DuckDB (`src/analytics/indicators.py`). O LLM nunca calcula indicadores.

## 1. Fonte e unidade de análise

- **Fonte:** SIVEP-Gripe, Open DATASUS – SRAG hospitalizado 2025 (`INFLUD25_DATASUS-Versao26-06-2025.csv`).
- **Unidade:** uma notificação de SRAG hospitalizado (deduplicada por `NU_NOTIFIC`).
- **Data de referência das séries:** data dos primeiros sintomas (`DT_SIN_PRI`), padrão da vigilância
  epidemiológica e do InfoGripe.
- **Data de corte:** maior data de digitação (`DT_DIGITA`) presente no arquivo. Todos os períodos
  são relativos a ela, não à data de hoje.
- **Cobertura temporal:** o arquivo contém sintomas a partir de 29/12/2024. Não há histórico anterior,
  então meses fora da cobertura aparecem como “sem dados”, nunca como zero.

## 2. Atraso de notificação e janela de consolidação

Casos dos últimos dias ainda estão sendo digitados. Uma queda nas últimas semanas costuma ser
artefato de atraso, não melhora real. Por isso:

- os últimos `REPORTING_DELAY_DAYS` dias (padrão 14) antes da data de corte são **não consolidados**;
- as comparações de crescimento usam, por padrão, apenas o período consolidado;
- os gráficos mostram os dias e o mês não consolidados com cor e traço distintos;
- o validador de qualidade compara os 14 dias finais com os 14 anteriores e emite o alerta
  `REPORTING_DELAY` quando a queda é compatível com atraso.

## 3. Indicadores obrigatórios

### 3.1 Taxa de aumento de casos (7 e 30 dias)

```
((casos período atual − casos período anterior) / casos período anterior) × 100
```

- **Período atual:** os N dias (N = 7 ou 30) que terminam no último dia consolidado
  (data de corte − 14 dias).
- **Período anterior:** os N dias imediatamente anteriores, de mesmo tamanho.
- **Dias sem notificação** dentro da cobertura contam como zero; dias fora da cobertura impedem o cálculo.
- **Período anterior com zero casos:** a variação percentual é indefinida. O indicador fica
  `dados_insuficientes` e a variação absoluta é informada.
- **Modo não consolidado** (opcional, `consolidated=False`): usa a janela até a data de corte e
  inclui um alerta explícito de subnotificação.

### 3.2 Taxa de mortalidade (letalidade hospitalar)

```
(óbitos por SRAG / casos com desfecho conhecido) × 100
```

- **Óbito por SRAG:** `EVOLUCAO = 2`.
- **Desfecho conhecido:** `EVOLUCAO ∈ {1 cura, 2 óbito por SRAG, 3 óbito por outras causas}`.
- **Excluídos do denominador:** `EVOLUCAO = 9` (ignorado) e vazio (sem desfecho registrado). Esses
  casos **não são tratados como sobreviventes**. A quantidade excluída é informada junto com o indicador.
- **Complementar:** a proporção de óbitos por qualquer causa (`2 + 3`) aparece nos detalhes.
- **Mortalidade populacional** (auxiliar): `(óbitos por SRAG / população residente) × 100.000`, com
  população do IBGE (API de agregados, tabela 6579). Só é calculada para Brasil ou UF, e só sem
  filtro de sexo ou faixa etária (não há denominador populacional oficial carregado para esses recortes).

Interpretação: a letalidade **hospitalar** de SRAG não é a letalidade da doença na população.
O SIVEP-Gripe registra apenas casos hospitalizados (e óbitos), que já são os mais graves.

### 3.3 Taxa de ocupação de UTI

```
(leitos de UTI ocupados / total de leitos de UTI disponíveis) × 100
```

O CSV do SIVEP-Gripe informa se o paciente com SRAG foi para a UTI, mas **não informa a capacidade
de leitos** nem a ocupação por outras causas. Sem uma fonte oficial de capacidade (CNES/Ministério
da Saúde ou secretarias estaduais), o indicador é **indisponível**. Não é usada nenhuma aproximação
a partir de pacientes de SRAG em UTI.

Para habilitar o indicador, configure `ICU_CAPACITY_FILE` apontando para um extrato oficial com o
cabeçalho de `data/external/icu_capacity.example.csv`:
`reference_date, scope, occupied_beds, total_beds, source`.

**Indicador auxiliar, com rótulo explícito:** “Proporção de casos de SRAG internados em UTI (NÃO é
ocupação de leitos)” = casos com `UTI = 1` / casos com UTI informada (`1` ou `2`).

### 3.4 Taxa de vacinação da população

```
(população vacinada / população elegível) × 100
```

O CSV informa apenas o status vacinal **dos casos de SRAG**, não da população. Sem extrato oficial
(SI-PNI / LocalizaSUS) o indicador é **indisponível**.

- Para habilitar, configure `VACCINATION_COVERAGE_FILE` com o cabeçalho de
  `data/external/vaccination_coverage.example.csv`.
- `metric_type` precisa ser `pessoas_vacinadas` ou `esquema_completo`. Com `doses_aplicadas`, o
  indicador fica `dados_insuficientes`, porque doses não equivalem a pessoas.
- Cobertura acima de 100% é mantida, mas recebe nota sobre a defasagem da estimativa populacional.

**Indicador auxiliar, com rótulo explícito:** “Proporção de casos de SRAG vacinados contra gripe
(NÃO é cobertura vacinal)”.

## 4. Gráficos

| Gráfico | Conteúdo | Distinções visuais |
|---|---|---|
| Diário (30 dias) | casos por data de sintomas + média móvel de 7 dias | consolidado (azul), não consolidado (cinza tracejado), fora da cobertura (sem valor); a média móvel só aparece no período consolidado |
| Mensal (12 meses) | casos por mês de sintomas | consolidado, parcial (mês de início da cobertura), não consolidado, sem dados; a variação mensal só é calculada entre dois meses consolidados |

## 5. Filtros e privacidade

- Filtros: UF de residência, município de residência, período (datas de sintomas), faixa etária e sexo.
- Recortes com menos de `MIN_CELL_SIZE` casos (padrão 5) têm as contagens suprimidas.

## 6. Status dos indicadores

| Status | Significado |
|---|---|
| `disponivel` | Calculado com dados suficientes. |
| `dados_insuficientes` | A fonte existe, mas o cálculo seria enganoso (denominador zero, doses em vez de pessoas, janela fora da cobertura). |
| `indisponivel` | A fonte necessária não está configurada. O valor fica vazio e nunca é estimado. |

## 7. Resultados de referência (arquivo de 26/06/2025)

Valores obtidos com `python run.py ask` sobre o arquivo original, com consolidação de 14 dias
(último dia consolidado: 12/06/2025):

| Indicador | Valor | Detalhe |
|---|---|---|
| Aumento de casos – 7 dias | −18,21% | 9.845 casos (06–12/06) vs 12.037 (30/05–05/06) |
| Aumento de casos – 30 dias | +25,15% | 50.834 casos (14/05–12/06) vs 40.617 (14/04–13/05) |
| Letalidade hospitalar | 7,96% | 9.885 óbitos / 124.188 casos com desfecho conhecido |
| Mortalidade populacional | 4,63 por 100 mil | população IBGE 2025: 213.421.037 |
| Ocupação de UTI | indisponível | sem fonte oficial de leitos |
| Cobertura vacinal | indisponível | sem extrato SI-PNI |
| Casos de SRAG que foram para UTI (auxiliar) | 29,42% | 42.519 / 144.540 |
| Casos vacinados contra gripe (auxiliar) | 32,14% | 48.055 / 149.529 |
