# Arquitetura

Diagrama: [`diagrams/architecture.pdf`](../diagrams/architecture.pdf) (gerado por `python run.py diagram`).

## Camadas

| Camada | Pasta | Responsabilidade |
|---|---|---|
| Configuração | `src/config/` | `Settings` (pydantic-settings) lê `.env`; caminhos relativos à raiz do projeto |
| Dados | `src/data/` | extração, validação de estrutura, limpeza, pseudonimização, flags de qualidade, carga DuckDB, repositório parametrizado, fontes externas (IBGE, extratos oficiais) |
| Análise | `src/analytics/` | indicadores (funções puras e testadas) e séries diária/mensal com status de consolidação |
| Ferramentas | `src/tools/` | 8 ferramentas LangChain `StructuredTool` com argumentos Pydantic |
| RAG | `src/rag/` | embeddings plugáveis, ChromaDB persistente, chunking e recuperação com metadados de fonte |
| Agente | `src/agents/` | grafo LangGraph, estado tipado, interpretação por regras, narrador LLM ou determinístico |
| Governança | `src/governance/` | guardrails, auditoria JSONL e logs estruturados |
| Relatórios | `src/reports/` | gráficos Plotly (tela e PNG) e PDF (ReportLab) |
| Interface | `app/` | Streamlit multipágina (Dashboard, Central de Inteligência, Relatórios, Governança) |

## Fluxo do agente (LangGraph)

```
input_guardrails → interpret → compute → news → retrieve → validate → explain
      │                                                                 │
      └── (bloqueado / fora de escopo / limite) ──────────┐             ▼
                                                          │     output_guardrails
                                                          │             │
                                                          │    report (se pedido)
                                                          ▼             ▼
                                                        finalize (resposta + auditoria)
```

| Nó | O que faz |
|---|---|
| `input_guardrails` | valida tamanho, injeção, SQL e escopo (diagnóstico, prescrição, dados individuais) |
| `interpret` | extrai tópicos, janelas (7/30 dias), filtros (UF por sigla ou nome, sexo, faixa etária) e período de notícias, por regras determinísticas |
| `compute` | chama `data_quality_validator`, `data_analytics` e as ferramentas dos tópicos |
| `news` | pesquisa notícias no período da base (corte − 45 dias a corte + 7) e, se pedido, no período recente; indexa no RAG |
| `retrieve` | recupera trechos da documentação oficial e das notícias, com fonte e URL |
| `validate` | verifica consistência (indicador disponível tem valor, proporções entre 0 e 100, numerador ≤ denominador) e suficiência de evidência; monta o contexto do LLM com datas em dd/mm/aaaa |
| `explain` | LLM (Anthropic, OpenAI ou Ollama) ou narrador determinístico redige 5 seções |
| `output_guardrails` | verifica números, URLs e linguagem; reprovado leva ao narrador determinístico |
| `report` | gera o PDF (só quando o pedido é de relatório) |
| `finalize` | compõe a resposta e grava o `AuditRecord` |

A interpretação e a escolha de ferramentas são determinísticas de propósito: o comportamento fica
reprodutível e auditável, e não depende de *function calling* do modelo. O LLM atua só na redação.

## Ferramentas

| Ferramenta | Função |
|---|---|
| `data_analytics` | resumo do recorte, séries diária e mensal, classificação final e faixa etária |
| `case_growth_calculator` | aumento de casos em 7 ou 30 dias |
| `mortality_rate_calculator` | letalidade hospitalar e mortalidade populacional |
| `icu_occupancy_calculator` | ocupação de UTI (fonte oficial) e proporção auxiliar |
| `vaccination_coverage_calculator` | cobertura vacinal (fonte oficial) e proporção auxiliar |
| `news_research` | notícias reais (Google News RSS, gov.br/saúde, Agência Fiocruz, OMS; NewsAPI opcional) |
| `knowledge_retrieval` | busca semântica na base vetorial |
| `data_quality_validator` | completude, atraso, inconsistências, defasagem da base |
| `report_generator` | PDF com gráficos, indicadores, notícias, fontes e limitações (acionado pelo nó `report`) |

## Armazenamento

| Artefato | Local | Versionado no Git |
|---|---|---|
| CSV original | raiz ou `data/raw/` | não |
| Banco analítico | `data/database/srag.duckdb` | não |
| Relatório de ETL | `data/processed/etl_report_*.json` | não |
| Base vetorial | `data/vector_store/` | não |
| Cache de notícias e IBGE | `data/external/` | não |
| Auditoria | `logs/audit/*.jsonl` | não |
| Relatórios PDF | `reports/` | não |
