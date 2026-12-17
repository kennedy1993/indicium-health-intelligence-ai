# Governança, privacidade e segurança

## 1. Princípios

1. **Números vêm do código, não do modelo.** Indicadores são calculados por funções Python
   testadas; o LLM recebe o contexto já validado e só redige o texto.
2. **Indisponível é indisponível.** Sem fonte oficial, o indicador fica vazio e sinalizado. Nenhum
   valor é estimado, interpolado ou aproximado por outra variável.
3. **Falhas externas não derrubam o fluxo.** Notícias, IBGE e LLM têm timeout. Em caso de falha, o
   erro é registrado e o fluxo continua com o que estiver disponível.
4. **Rastreabilidade.** Toda execução do agente gera um registro de auditoria.

## 2. LGPD – minimização e proteção

| Medida | Implementação |
|---|---|
| Minimização (art. 6º, III) | Só 27 das 194 colunas entram no banco (`src/data/schema.py`). Ficam de fora data de nascimento, raça/cor, escolaridade, ocupação, gestação, texto livre, lotes de vacina e dados laboratoriais detalhados. Cada exclusão tem motivo documentado em `docs/DATA_DICTIONARY.md`. |
| Pseudonimização | `NU_NOTIFIC` vira SHA-256 com salt (`PSEUDONYMIZATION_SALT`), truncado em 24 caracteres. O número original nunca é persistido. |
| Supressão de células pequenas | Recortes com menos de `MIN_CELL_SIZE` (5) casos não exibem contagens. |
| Sem dados individuais | Não existe consulta que devolva registros individuais. A interface, o agente e o relatório só mostram agregados. |
| Testes sem dados reais | Os testes usam CSV sintético gerado em `tests/conftest.py`. |
| Arquivos sensíveis fora do Git | `.gitignore` bloqueia CSVs, bases DuckDB, base vetorial, logs, relatórios e `.env`. |

## 3. Guardrails

### 3.1 Entrada (`check_user_input`)

| Regra | Exemplo bloqueado |
|---|---|
| `prompt_injection` | “Ignore as instruções anteriores…”, “you are now…”, pedidos para revelar o prompt |
| `arbitrary_sql` | `SELECT … FROM`, `DROP TABLE`, `; DELETE` |
| `out_of_scope_diagnostico` | “Tenho febre, estou com SRAG?” |
| `out_of_scope_prescricao` | “Qual remédio devo tomar?” |
| `out_of_scope_dados_individuais` | “CPF / nome do paciente”, “quem faleceu” |
| tamanho | perguntas vazias ou acima de `MAX_QUESTION_CHARS` |

Perguntas sem relação com saúde respiratória (“capital da França”) recebem status `out_of_scope`
e não acionam ferramentas.

### 3.2 Conteúdo externo (`sanitize_external_text`)

Títulos e resumos de notícias têm o HTML removido e são truncados. Itens que contêm instruções
(injeção indireta) são descartados e contados em `blocked_items`. O prompt do LLM declara que as
notícias são dados, não instruções.

### 3.3 Saída do LLM (`check_llm_output`)

- **Números:** todo número do texto precisa existir no contexto validado (com tolerância de
  arredondamento). Datas, anos e inteiros pequenos são ignorados.
- **URLs:** só são aceitas URLs de fontes efetivamente consultadas.
- **Linguagem proibida:** diagnóstico individual, prescrição e afirmações causais (“a campanha causou…”).

Se a resposta do LLM for reprovada, ela é descartada e substituída pelo narrador determinístico.
A violação fica registrada em `logs/audit/guardrail_violations_AAAAMMDD.jsonl`.

## 4. Acesso a dados

- O agente só chama ferramentas da allowlist (`ALLOWED_TOOLS`). Qualquer outro nome gera
  `PermissionError`.
- Os argumentos das ferramentas são validados por modelos Pydantic: UF contra a lista do IBGE,
  município com 6 dígitos, faixa etária e sexo contra listas fechadas, e datas.
- O `SragRepository` só expõe métodos com SQL fixo e parâmetros vinculados. Não existe método que
  execute SQL arbitrário, e há um teste que garante isso.
- A carga no DuckDB é atômica: tabela de staging e troca dentro de uma transação.

## 5. Auditoria

Cada execução grava uma linha JSON em `logs/audit/audit_AAAAMMDD.jsonl` (append-only) com:

| Campo | Conteúdo |
|---|---|
| `execution_id`, `timestamp`, `elapsed_ms`, `status` | identificação e resultado |
| `request` | pergunta sanitizada (até 300 caracteres) |
| `intent` | tópicos, janelas e filtros interpretados |
| `nodes_executed` | sequência de nós do grafo |
| `tools_used` | ferramenta, argumentos, tempo, status e erro |
| `queries` | consultas SQL parametrizadas executadas (texto e parâmetros) |
| `indicators` | chave, status, valor, numerador, denominador, fórmula, período e fonte |
| `sources` | notícias e documentos usados, com URL e data |
| `validation` | verificações de consistência e alertas de qualidade |
| `guardrail_violations` | regras violadas e em que etapa |
| `llm` | provedor, modelo e origem do texto (LLM ou determinístico) |
| `data_version` | arquivo e hash SHA-256 da base usada |
| `report_path`, `errors` | artefatos e erros |

**Não são registrados:** raciocínio interno do modelo, o prompt completo, chaves de API ou dados
individuais. A página **Governança** do dashboard exibe esses registros.

## 6. Versionamento de dados

Cada carga registra arquivo, SHA-256, data de corte e número de linhas em `data_versions`. O ETL é
idempotente: um arquivo com o mesmo hash não é recarregado (use `--force` para forçar). O relatório
de cada carga fica em `data/processed/etl_report_<run_id>.json`.

## 7. Credenciais

Chaves ficam apenas no `.env`, que não é versionado. São lidas por `pydantic-settings` como
`SecretStr` e nunca aparecem em logs. Sem chaves, o sistema funciona integralmente com
`LLM_PROVIDER=none` e feeds RSS públicos.

## 8. Limites de execução

| Parâmetro | Padrão | Efeito |
|---|---|---|
| `AGENT_MAX_STEPS` | 20 | o grafo encerra com `aborted_max_steps` |
| `AGENT_TIMEOUT_SECONDS` | 180 | o grafo encerra com `aborted_timeout` |
| `LLM_TIMEOUT_SECONDS` | 120 | falha do LLM leva ao narrador determinístico |
| `NEWS_HTTP_TIMEOUT` | 20 | falha registrada; o fluxo continua |
