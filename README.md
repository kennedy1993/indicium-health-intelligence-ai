# Indicium Health Intelligence AI

Monitoramento de **Síndrome Respiratória Aguda Grave (SRAG)** com dados abertos do SIVEP-Gripe
(Open DATASUS). O sistema calcula indicadores epidemiológicos de forma determinística, busca
notícias reais para dar contexto, explica os resultados com um agente LangGraph e gera relatórios
PDF auditáveis.

> Projeto da certificação **Artificial Intelligence Engineer – Indicium**. A Indicium HealthCare Inc.
> é um cliente fictício. Ferramenta informacional: não substitui avaliação epidemiológica ou médica.

## Sumário

- [Problema e objetivos](#problema-e-objetivos)
- [O que o sistema entrega](#o-que-o-sistema-entrega)
- [Arquitetura](#arquitetura)
- [Tecnologias utilizadas](#tecnologias-utilizadas)
- [Fontes de dados](#fontes-de-dados)
- [Pipeline ETL](#pipeline-etl)
- [Dicionário resumido de dados](#dicionário-resumido-de-dados)
- [Instalação](#instalação)
- [Configuração (.env)](#configuração-env)
- [Como executar](#como-executar)
- [Como gerar relatórios](#como-gerar-relatórios)
- [Indicadores e metodologia](#indicadores-e-metodologia)
- [Agente e ferramentas](#agente-e-ferramentas)
- [Notícias e RAG](#notícias-e-rag)
- [Governança, LGPD e guardrails](#governança-lgpd-e-guardrails)
- [Testes](#testes)
- [Estrutura do projeto](#estrutura-do-projeto)
- [Limitações conhecidas](#limitações-conhecidas)
- [Documentação complementar](#documentação-complementar)

## Problema e objetivos

**Problema.** Equipes de saúde precisam acompanhar a SRAG para planejar leitos, insumos e campanhas.
Os dados públicos existem (SIVEP-Gripe), mas chegam como um CSV de 194 colunas, com códigos, datas
inconsistentes, campos vazios e atraso de notificação nas semanas mais recentes. Calcular indicadores
corretos exige cuidado metodológico, e um assistente de IA sem controle pode inventar números ou
confundir notícia com evidência.

**Objetivos.**

1. Transformar o CSV em uma base analítica confiável, minimizada e versionada.
2. Calcular os quatro indicadores pedidos com fórmulas explícitas, e declarar como indisponível o
   que os dados não permitem calcular.
3. Contextualizar os números com notícias reais e documentação oficial, citando as fontes.
4. Oferecer perguntas em linguagem natural, dashboard e relatório PDF.
5. Garantir rastreabilidade (auditoria), segurança (guardrails) e privacidade (LGPD).

## O que o sistema entrega

- **ETL** do CSV do SIVEP-Gripe para DuckDB: validação de estrutura, limpeza de datas e códigos,
  deduplicação, pseudonimização, flags de inconsistência e versionamento por hash.
- **Quatro indicadores obrigatórios**: aumento de casos (7 e 30 dias), mortalidade (letalidade
  hospitalar), ocupação de UTI e cobertura vacinal. Os dois últimos ficam **indisponíveis** sem
  fonte oficial, e o sistema diz isso em vez de estimar.
- **Dois gráficos**: casos diários dos últimos 30 dias e mensais dos últimos 12 meses, distinguindo
  período consolidado, não consolidado e sem cobertura.
- **Agente LangGraph** com 8 ferramentas autorizadas, guardrails de entrada e saída e auditoria.
- **Notícias reais** (RSS do Google News, gov.br/saúde, Agência Fiocruz e OMS) com sanitização
  contra injeção de prompt.
- **RAG** (ChromaDB) com o dicionário oficial, a documentação do projeto e as notícias, sempre com
  fonte, URL e data.
- **Relatório PDF** com as 15 seções pedidas: título e data, resumo, situação, uma seção por
  indicador, os dois gráficos, interpretação, notícias, fontes, limitações, metodologia e aviso.
- **Dashboard Streamlit**: Dashboard, Central de Inteligência, Relatórios e Governança, com filtros
  por UF, município, período, faixa etária e sexo.

## Arquitetura

Diagrama completo: [diagrams/architecture.pdf](diagrams/architecture.pdf).

```
Usuário → Streamlit / CLI → Orquestrador LangGraph ─┬─ Ferramentas → DuckDB (SragRepository)
                                │                    ├─ News Research → RSS / NewsAPI
                     guardrails │ entrada/saída      ├─ RAG → ChromaDB (docs + notícias)
                                │                    └─ IBGE API (população)
                                ├─ LLM (opcional): só redige o texto
                                └─ Relatório PDF + auditoria JSONL
```

O princípio central: **o código calcula, o LLM só redige**. Os indicadores saem de funções Python
testadas sobre consultas SQL parametrizadas. O LLM recebe o contexto já validado, e qualquer número
que ele escreva fora desse contexto leva à rejeição da resposta. Detalhes em
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Tecnologias utilizadas

| Camada | Tecnologia | Por quê |
|---|---|---|
| Linguagem | Python 3.12 | ecossistema de dados e IA |
| Banco analítico | DuckDB | SQL colunar local e rápido, sem servidor; 165 mil linhas em segundos |
| Dados | pandas | limpeza e transformação |
| Agente | LangGraph + LangChain | grafo de estados explícito, com nós auditáveis e condição de parada |
| LLM | Anthropic, OpenAI, xAI (Grok), Groq ou Ollama | provedor trocável por variável de ambiente |
| RAG | ChromaDB + embeddings ONNX locais | base vetorial persistente que funciona sem chave de API |
| Validação | Pydantic + pydantic-settings | argumentos de ferramentas e configuração tipados |
| Notícias | httpx + feedparser | RSS com timeout e tratamento de falhas |
| Gráficos | Plotly + Kaleido | gráficos interativos no dashboard e PNG no PDF |
| Relatório | ReportLab | PDF com layout profissional |
| Interface | Streamlit | dashboard multipágina |
| Testes | pytest | 109 testes com dados sintéticos |

## Fontes de dados

| Fonte | Uso | Acesso |
|---|---|---|
| SIVEP-Gripe / Open DATASUS – SRAG 2025 | casos, óbitos, UTI e vacinação dos casos | CSV local |
| Dicionário de Dados SIVEP-Gripe (Ministério da Saúde) | significados das colunas e RAG | PDF local |
| IBGE – API de agregados (tabela 6579) | população para mortalidade por 100 mil hab. | API pública, com cache |
| Google News RSS, gov.br/saúde, Agência Fiocruz, OMS | notícias de contexto | RSS público |
| NewsAPI | notícias (opcional) | requer `NEWS_API_KEY` |
| CNES / SI-PNI | leitos de UTI e cobertura vacinal | extrato oficial em CSV (opcional) |

## Pipeline ETL

Comando: `python run.py etl`. Código em `src/data/`.

1. **Extração:** lê o cabeçalho, verifica as colunas obrigatórias e carrega só as 27 colunas
   necessárias, todas como texto. O arquivo original não é alterado.
2. **Versionamento:** calcula o SHA-256 do arquivo. Se essa versão já estiver carregada, o ETL não
   repete a carga (use `--force` para forçar).
3. **Limpeza:**
   - remove duplicatas exatas e, para o mesmo número de notificação, mantém a digitação mais recente;
   - converte datas nos formatos AAAA-MM-DD, DD/MM/AAAA e timestamp, e anula datas impossíveis
     (ex.: ano 2202);
   - decodifica categorias pelo dicionário oficial e marca códigos inválidos;
   - converte a idade para anos e cria faixas etárias.
4. **Qualidade:** marca inconsistências sem apagar registros (internação antes dos sintomas, óbito
   sem data de evolução etc.).
5. **Privacidade:** pseudonimiza o número de notificação (SHA-256 com salt).
6. **Carga:** grava no DuckDB numa tabela temporária e troca de forma atômica; cria views diárias e
   mensais e registra a execução.
7. **Relatório de carga:** `data/processed/etl_report_<id>.json`, com linhas lidas e gravadas,
   duplicatas, datas inválidas e inconsistências.

Na base de 26/06/2025: 165.397 registros, 92 datas impossíveis anuladas e 1.440 inconsistências
sinalizadas.

## Dicionário resumido de dados

| Coluna original | Nome no banco | Uso |
|---|---|---|
| `NU_NOTIFIC` | `record_id` | identificador pseudonimizado |
| `DT_SIN_PRI` | `dt_sintomas` | data de referência das séries |
| `DT_DIGITA` | `dt_digitacao` | define a data de corte |
| `SG_UF`, `CO_MUN_RES`, `ID_MN_RESI` | `uf_residencia`, `cod_mun_residencia`, `municipio_residencia` | filtros territoriais |
| `CS_SEXO`, `NU_IDADE_N`, `TP_IDADE` | `sexo`, `idade_valor`, `idade_unidade` (derivados: `idade_anos`, `faixa_etaria`) | filtros demográficos |
| `HOSPITAL`, `UTI`, `DT_ENTUTI`, `SUPORT_VEN` | `internado`, `uti`, `dt_entrada_uti`, `suporte_ventilatorio` | indicador auxiliar de UTI |
| `EVOLUCAO`, `DT_EVOLUCA` | `evolucao`, `dt_evolucao` | mortalidade |
| `CLASSI_FIN`, `CRITERIO` | `classificacao_final`, `criterio_encerramento` | etiologia (influenza, COVID-19, VSR…) |
| `VACINA`, `VACINA_COV` | `vacina_gripe`, `vacina_covid` | indicador auxiliar de vacinação |

As 194 colunas, com significado, tipo, % de ausência, relevância, tratamento e justificativa, estão
em [docs/DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md).

## Instalação

Requisitos: Python 3.12 e cerca de 1 GB livre (o CSV tem aproximadamente 155 MB).

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    |  Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env               # edite conforme a seção abaixo
```

Dados de entrada (não versionados):

1. Baixe o CSV de SRAG 2025 no [Open DATASUS](https://opendatasus.saude.gov.br/) (conjunto “SRAG 2025 –
   Banco de Dados de Síndrome Respiratória Aguda Grave”, arquivo `INFLUD25_*.csv`).
2. Coloque-o em `data/raw/` (ou na raiz do projeto, ou aponte `RAW_DATA_PATH`).
3. Opcional: coloque o `Dicionario_de_Dados_SRAG_Hospitalizado.pdf` na raiz para indexá-lo no RAG
   e gerar o dicionário de dados.

O arquivo original nunca é alterado: o ETL só lê.

## Configuração (.env)

| Variável | Padrão | Descrição |
|---|---|---|
| `LLM_PROVIDER` | `none` | `anthropic`, `openai`, `xai` (Grok), `groq`, `ollama` ou `none` (narrador determinístico, sem custo) |
| `LLM_MODEL` | por provedor | ex.: `claude-opus-5-5`, `gpt-4o-mini`, `llama3.1` |
| `LLM_API_KEY` | – | chave do provedor (não necessária para Ollama ou `none`) |
| `LLM_BASE_URL` | – | endpoint do Ollama ou compatível |
| `NEWS_API_KEY` | – | opcional, [NewsAPI](https://newsapi.org); sem ela são usados só feeds RSS públicos |
| `DATABASE_URL` | `duckdb:///data/database/srag.duckdb` | banco analítico |
| `EMBEDDING_MODEL` | `chroma-default` | `chroma-default` (ONNX local), `hashing` (offline), `openai:<modelo>`, `ollama:<modelo>` |
| `RAW_DATA_PATH` | autodetectado | caminho do CSV |
| `REPORTING_DELAY_DAYS` | `14` | dias finais tratados como não consolidados |
| `MIN_CELL_SIZE` | `5` | supressão de contagens pequenas (LGPD) |
| `PSEUDONYMIZATION_SALT` | – | **defina** um valor aleatório longo |
| `ICU_CAPACITY_FILE` | – | extrato oficial de leitos de UTI (modelo em `data/external/icu_capacity.example.csv`) |
| `VACCINATION_COVERAGE_FILE` | – | extrato oficial de vacinação (modelo em `data/external/vaccination_coverage.example.csv`) |

Todas as variáveis, com comentários, estão em [.env.example](.env.example). Nenhuma chave fica no código.

**Como obter credenciais:**

- Anthropic: crie uma chave no [Console](https://console.anthropic.com) e use `LLM_PROVIDER=anthropic`.
- OpenAI: crie uma chave em [platform.openai.com](https://platform.openai.com) e use `LLM_PROVIDER=openai`.
- Grok (xAI): crie a chave em [console.x.ai](https://console.x.ai) e use `LLM_PROVIDER=xai`.
- Groq: crie a chave em [console.groq.com](https://console.groq.com) e use `LLM_PROVIDER=groq`.
- Ollama (local, sem custo): instale o [Ollama](https://ollama.com), rode `ollama pull llama3.1` e use
  `LLM_PROVIDER=ollama` com `LLM_BASE_URL=http://localhost:11434`.

## Como executar

```bash
python run.py setup                 # ETL + indexação RAG + diagrama (primeira vez)
python run.py app                   # abre o dashboard em http://localhost:8501
```

Comandos individuais:

| Comando | Função |
|---|---|
| `python run.py etl [--force]` | carrega o CSV no DuckDB (idempotente pelo hash do arquivo) |
| `python run.py index` | indexa o dicionário oficial e a documentação em `docs/` no ChromaDB |
| `python run.py ask "pergunta" [--uf SP]` | consulta o agente pelo terminal |
| `python run.py report [--uf SP]` | gera o relatório PDF completo em `reports/` |
| `python run.py dictionary` | regenera `docs/DATA_DICTIONARY.md` a partir do CSV e do PDF oficial |
| `python run.py diagram` | regenera `diagrams/architecture.pdf` |
| `python run.py app` | inicia o Streamlit |

Exemplos de perguntas para a Central de Inteligência:

- “Como está a evolução dos casos de SRAG nos últimos 30 dias?”
- “Qual a taxa de mortalidade em SP?”
- “Qual a ocupação de UTI?” (resposta: indisponível, com o motivo)
- “Quais as notícias recentes sobre SRAG?”
- “Gere o relatório completo”

## Como gerar relatórios

- **Pelo dashboard:** página **Relatórios** → botão de gerar. O PDF aparece na tela, pode ser
  baixado e fica no histórico. Os filtros da barra lateral (UF, município, período, faixa etária,
  sexo) definem o recorte.
- **Pelo terminal:** `python run.py report` (Brasil) ou `python run.py report --uf SP`.
- **Pela Central de Inteligência:** peça “Gere o relatório completo”.

Os PDFs ficam em `reports/` e o histórico em `reports/index.jsonl`. Cada relatório registra a versão
dos dados, a data de corte, a origem do texto (LLM ou narrador determinístico) e o identificador da
execução, que pode ser localizado na auditoria.

## Indicadores e metodologia

| Indicador | Fórmula | Situação com o CSV atual |
|---|---|---|
| Aumento de casos (7 e 30 dias) | (atual − anterior) / anterior × 100, em janelas consolidadas | disponível |
| Mortalidade (letalidade hospitalar) | óbitos por SRAG / casos **com desfecho conhecido** × 100 | disponível |
| Ocupação de UTI | leitos ocupados / leitos totais × 100 | **indisponível** sem fonte oficial (CNES) |
| Cobertura vacinal | pessoas vacinadas / população elegível × 100 | **indisponível** sem extrato SI-PNI |

Decisões principais:

- **Data de referência:** data dos primeiros sintomas; **data de corte:** última digitação no arquivo.
- **Atraso de notificação:** os 14 dias finais não entram nas comparações; nos gráficos aparecem em cinza tracejado.
- **Casos sem desfecho** não são contados como sobreviventes: ficam fora do denominador da letalidade.
- **UTI e vacinação:** o CSV traz o status *dos pacientes*, não a capacidade de leitos nem a
  população vacinada. Esses dados aparecem só como indicadores auxiliares, rotulados “NÃO é ocupação”
  e “NÃO é cobertura”.

**Resultados esperados** com o arquivo de 26/06/2025 (consolidado até 12/06/2025):

| Indicador | Valor |
|---|---|
| Aumento – 7 dias | −18,21% (9.845 vs 12.037 casos) |
| Aumento – 30 dias | +25,15% (50.834 vs 40.617 casos) |
| Letalidade hospitalar | 7,96% (9.885 / 124.188) |
| Mortalidade populacional | 4,63 por 100 mil hab. (IBGE 2025) |
| Ocupação de UTI | indisponível |
| Cobertura vacinal | indisponível |

Metodologia completa em [docs/METHODOLOGY.md](docs/METHODOLOGY.md) e dicionário das 194 colunas
em [docs/DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md).

## Agente e ferramentas

Grafo LangGraph: `input_guardrails → interpret → compute → news → retrieve → validate → explain →
output_guardrails → [report] → finalize`, com parada antecipada para bloqueio, fora de escopo,
limite de passos ou tempo.

| Ferramenta | Papel |
|---|---|
| Data Analytics | resumo do recorte e séries |
| Case Growth Calculator | aumento em 7 e 30 dias |
| Mortality Rate Calculator | letalidade e mortalidade populacional |
| ICU Occupancy Calculator | ocupação de UTI (fonte oficial) |
| Vaccination Coverage Calculator | cobertura vacinal (fonte oficial) |
| News Research | notícias reais com validação de fonte |
| Report Generator | relatório PDF |
| Data Quality Validator | completude, atraso, inconsistências, defasagem |

Sem LLM configurado, um narrador determinístico gera o texto a partir de modelos. Com LLM, a
resposta passa pelos guardrails de saída e, se reprovada, volta ao narrador determinístico.

## Notícias e RAG

- **Fontes:** Google News RSS (com filtro de data por `after:`/`before:`), gov.br/saúde, Agência
  Fiocruz e OMS. NewsAPI é opcional.
- As notícias são buscadas em dois períodos: o da base (data de corte − 45 dias até + 7) e, quando
  a pergunta pede algo “recente”, os últimos 60 dias. O relatório informa os dois períodos.
- **Filtros:** relevância (SRAG, influenza, VSR, InfoGripe…), exclusão de ruído (gripe aviária,
  veterinária) e deduplicação. Itens com instruções embutidas são descartados.
- **Base vetorial:** ChromaDB persistente com metadados `source_kind`, `source_name`, `url`,
  `published_at` e `retrieved_at`. A resposta cita os trechos usados ([D1], [N1]).
- Se uma fonte cair, o erro é registrado e o fluxo continua. Nenhuma notícia é simulada.

## Governança, LGPD e guardrails

- **Minimização:** só 27 das 194 colunas entram no banco; identificadores, texto livre e dados
  clínicos detalhados são excluídos na extração.
- **Pseudonimização** do número de notificação (SHA-256 com salt) e **supressão** de células com menos de 5 casos.
- **Guardrails de entrada:** injeção de prompt, SQL, diagnóstico, prescrição e dados individuais.
- **Guardrails de saída:** números sem lastro no contexto, URLs desconhecidas e linguagem causal ou clínica.
- **Sem SQL livre:** o repositório só expõe consultas fixas e parametrizadas; ferramentas fora da
  allowlist geram `PermissionError`.
- **Auditoria JSONL** por execução: nós, ferramentas, consultas, indicadores, fontes, violações,
  versão dos dados e modelo. O raciocínio interno do modelo não é registrado.

Detalhes em [docs/GOVERNANCE.md](docs/GOVERNANCE.md).

## Testes

```bash
python -m pytest -q
```

São 109 testes. Todos usam **dados sintéticos** (gerados em `tests/conftest.py`), feeds RSS simulados
por `httpx.MockTransport`, embeddings offline e modelo de chat falso. Não há chamadas pagas nem dados
reais de pacientes. Os testes cobrem:

| Arquivo | Escopo |
|---|---|
| `test_indicators.py` | crescimento, divisão por zero, letalidade, UTI, vacinação, séries |
| `test_data_quality.py` | datas, códigos, idade, pseudonimização, deduplicação, ETL idempotente, filtros, ausência de SQL livre, configuração |
| `test_guardrails.py` | injeção, SQL, escopo, sanitização, números e URLs sem lastro, linguagem proibida |
| `test_agents.py` | intenção, grafo completo, bloqueios, fallback do LLM, allowlist, auditoria |
| `test_reports.py` | gráficos, PDF, histórico, notícias (injeção e ruído), RAG com metadados |

## Estrutura do projeto

```
├── app/                    # Streamlit: main.py, ui_shared.py, app_pages/
├── src/
│   ├── config/             # Settings (.env)
│   ├── data/               # ingestão, limpeza, schema, DuckDB, validação, fontes externas
│   ├── analytics/          # indicadores e agregações
│   ├── tools/              # ferramentas do agente
│   ├── rag/                # embeddings, ChromaDB, retriever
│   ├── agents/             # LangGraph, estado, narrativa, LLM
│   ├── governance/         # guardrails, auditoria, logs
│   └── reports/            # gráficos e PDF
├── scripts/                # geração do dicionário de dados e do diagrama
├── tests/                  # pytest com dados sintéticos
├── docs/                   # DATA_DICTIONARY, METHODOLOGY, GOVERNANCE, ARCHITECTURE
├── diagrams/architecture.pdf
├── data/                   # raw, processed, database, vector_store, external (não versionados)
├── reports/                # PDFs gerados (não versionados)
├── logs/audit/             # auditoria (não versionada)
├── run.py                  # CLI
├── requirements.txt
└── .env.example
```

## Limitações conhecidas

- **Cobertura curta:** o arquivo cobre cerca de 6 meses (sintomas a partir de 29/12/2024). Os
  meses anteriores no gráfico de 12 meses aparecem como “sem dados”.
- **Dados defasados:** a base termina em 26/06/2025. O sistema mostra a data de corte em todas as
  telas e emite o alerta `STALE_DATA`.
- **Atraso de notificação:** mesmo após 14 dias, semanas recentes ainda podem ser revisadas para cima.
- **Apenas casos hospitalizados:** a letalidade é hospitalar, não populacional.
- **22,65% dos casos sem desfecho** registrado, o que reduz o denominador da letalidade.
- **UTI e cobertura vacinal** dependem de extratos oficiais que não acompanham o CSV.
- **Notícias:** a disponibilidade dos feeds muda (o RSS da OPAS retornou 403 nos testes e foi
  removido). Notícias dão contexto e não são evidência causal.
- **Interpretação por regras:** perguntas muito livres podem não ter os filtros reconhecidos;
  nesse caso, use os filtros da barra lateral.

## Documentação complementar

| Documento | Conteúdo |
|---|---|
| [docs/DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md) | as 194 colunas: significado, tipo, % ausente, relevância, tratamento, justificativa |
| [docs/METHODOLOGY.md](docs/METHODOLOGY.md) | fórmulas, numeradores, denominadores, consolidação, status |
| [docs/GOVERNANCE.md](docs/GOVERNANCE.md) | LGPD, guardrails, auditoria, credenciais, limites |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | camadas, fluxo do agente, ferramentas, armazenamento |
| [diagrams/architecture.pdf](diagrams/architecture.pdf) | diagrama de arquitetura |
