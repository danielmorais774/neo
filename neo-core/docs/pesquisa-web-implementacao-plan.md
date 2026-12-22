# Pesquisa na web do Neo: implementação completa

**Status (01/12/2026): F0–F5 em produção; F6 e F9 implementadas e testadas, faltam os E2E. A F5 absorveu a F7 e a F8: conferência na entrega, `web_pesquisa` para todas as contas e Deep Research v2 removido. Falta o aceite da F5 (régua e E2E). Notícias continuam na F6. Operação: [pesquisa-web-runbook.md](pesquisa-web-runbook.md).**

Este plano implementa o [plano-base do GPT Researcher](gpt-researcher-neo-plan.md) (Zion `pln_20261130_76d5`). Do plano-base continuam valendo o comportamento no chat (§1), os exemplos dos tiers (§2) e os critérios de aceite. Este plano troca o **como**: a integração (§3–§5 do base) passa a ser a que está aqui, e há uma ordem de fases que entrega algo em produção a cada passo.

Princípio: **o Neo busca, lê, paga o LLM, confere e entrega. O GPT Researcher planeja as subconsultas, junta o contexto e redige.** Com isso o GPT Researcher herda tudo o que o Neo já resolveu (fallback de busca, vias anti-paywall, PDF, tabelas, bloqueio de rede privada, catálogo de modelos), e o Neo desligou o pipeline próprio de pesquisa (Deep Research v2) na F5.

Review que originou este plano: `ses_20261130_2asr` · falha de base: `fai_20261130_f89z`

## 1. Estado de partida (medido em 30/11)

| Medida | Resultado |
| --- | ---: |
| SearXNG `general` ("Kafka vs RabbitMQ"), de dentro do `neo-core` | **0 resultados**. Google CSE e Brave com limite estourado, DuckDuckGo e Startpage com CAPTCHA |
| SearXNG `news` + `time_range=day` | **0 resultados**. bing news com erro de leitura, Brave suspenso, reuters com erro HTTP, Startpage com CAPTCHA |
| SearXNG `images` / `videos` / `music` | 156 / 98 / 35 resultados (bing, ddg images, devicons, lucide, dailymotion, sepiasearch, youtube, soundcloud, wikicommons.audio) |
| Lib `ddgs` no mesmo contêiner, texto e notícias | **5/5 e 5/5** |
| O que o executor faz com o 200 vazio | aceita, **não tenta o `ddgs`** e guarda no cache ([executor.py:131-153](../modules/web_search/executor.py#L131-L153)) |
| Session logs com "Nenhum resultado. Tente reformular" | 11 desde 14/11, 3 entre 27 e 30/11 (uma é a `dacb0d52`, dos emblemas) |
| `research_task` em produção | **3 linhas, todas de 11/07** (201 s, 219 s e 722 s). A pesquisa em job quase não é usada |
| Imagem do SearXNG | `searxng/searxng:latest`, sem versão fixada |
| Rede dos serviços que leem a web | `neo-browser-agent` em `browser-net`; sandbox em `workbench-net` (`internal`) com proxy de saída. Padrão pronto para o contêiner novo |
| Reatamento de job depois de reload | existe para `claude_code`, `claude_sessao`, `comando_local`, `chamado` e `revisao` (`REATTACHABLE_JOB_KINDS`). `research` vira `failed` |

## 2. Desenho

```text
chat → cérebro
  ├─ web_search / web_fetch (rápido, no turno) ───────────────┐
  └─ web_pesquisa → agent_job(kind=research, motor=gptr)      │ mesma busca
        runner_pesquisa ── POST/GET/DELETE ──► neo-research   │
                                              (GPT Researcher fixado, 1 processo por pesquisa,
                                               rede research-net SEM internet)
                                               ├─ retriever neo ─► /internal/pesquisa/buscar ─► Busca do Neo
                                               │                    (SearXNG → ddgs, vias, SSRF, cadastro, diário)
                                               └─ LLM (OpenAI) ──► /internal/llm/v1 ─► LLMRouter
                                                                    (papéis do painel, teto por pesquisa, retry do vazio)
        conferência em código (links no diário, números, min_fontes, datas)
        → research_task → dispatcher → chat + aba Pesquisas
```

### 2.1 Busca do Neo: uma camada só

`modules/web_search` continua sendo a única porta de busca e leitura. Quem usa: `web_search`/`web_fetch` no turno, o retriever do GPT Researcher, o modo de fontes cadastradas e a composição. Consertar ou melhorar a busca melhora todos de uma vez.

### 2.2 Retriever do Neo

Um plugin de retriever do GPT Researcher, nosso, com cerca de 40 linhas. Ele chama `POST /internal/pesquisa/buscar` no `neo-core` e recebe `[{url, raw_content, title, published_at, via, fonte}]`, já lido. Por isso o GPT Researcher não raspa nada (`requires_scraping = False`). No `neo-core`, o endpoint:

- busca pelo `WebSearchExecutor` (`news` + `day` no recorte de notícias);
- deduplica por URL canônica e ordena pela tabela de tiers de fonte (`source_tiers.py`, que muda de lugar para cá);
- lê pelas vias (`vias.py`) até `fontes_max` por pesquisa, com teto de caracteres por fonte;
- no modo cadastro, lê só as matérias que o coletor de notícias achou, sem busca aberta;
- grava o **diário da pesquisa** em `/app/logs/pesquisa/<job_id>/`: `trace.md` (consultas, motores, vias, tempos) e `fontes.jsonl` (URL, título, data, via, hash e texto). Mesmo padrão do diário do `browser_local`. Arquivo sobrevive ao `--reload`.

### 2.3 Proxy de LLM no neo-core

`POST /internal/llm/v1/chat/completions`, compatível com OpenAI. O GPT Researcher usa o provedor `openai` padrão com `OPENAI_BASE_URL` apontando para cá. O código:

- aceita só três apelidos: `neo-rapido`, `neo-redator` e `neo-estrategico`. Cada um resolve um papel do painel (`model_config`) a cada chamada, como o runner atual já faz com `research_volume`/`research_writer`;
- identifica a pesquisa pelo token do processo (`Bearer <token>.<job_id>`);
- refaz a chamada com o dobro do teto quando volta vazia com `finish_reason=length` (a regra do `_complete` do v2 vira ajudante comum) e desliga o raciocínio do OpenRouter;
- impõe um **teto de tokens por pesquisa** em código: estourou, responde 429 e a pesquisa para;
- soma o uso no diário e em `stats_json`.

Quando a pedida é `stream=true`, o proxy responde em um único bloco SSE.

### 2.4 Serviço `neo-research`

Contêiner com o GPT Researcher numa versão fixada e um wrapper nosso (bind-mount, reinicia sem rebuild, como o `neo-browser-agent`).

- `POST /v1/pesquisas {id, consulta, tipo, limites}` responde 202. O mesmo `id` devolve o estado existente e nunca abre uma segunda pesquisa paga. `GET /v1/pesquisas/{id}` devolve o estado. `DELETE` **mata o processo**, então o gasto para de verdade.
- Um processo por pesquisa, com ambiente próprio (token do job, retriever, `LANGUAGE=portuguese`, limites). O resultado vai para o volume (`estado.json`, `relatorio.md`), e um reload do `neo-core` não perde nada.
- Rede `research-net` com `internal: true`: só `neo-core` e `neo-research` vivem nela. O contêiner **não tem internet**. Uma página com injeção de prompt não consegue mandar dado para fora, e não há SSRF possível a partir dele.
- Limites de memória, CPU e pids. Healthcheck de verdade (`/saude` só responde com o processo principal vivo).

### 2.5 Tool e job

`web_pesquisa` (o prefixo `web_` já fica fora da paleta do classificador, em `intent_router.py:537`). Parâmetros:

| Parâmetro | Valores | Quem decide o resto |
| --- | --- | --- |
| `tema` | texto | — |
| `instrucoes` | texto copiado do pedido | — |
| `recorte` | `geral`, `noticias` | janela de datas e fuso resolvidos no código e gravados no `spec_json` |
| `escopo` | `web`, `fontes_cadastradas`, `fontes_e_web` | URLs do cadastro resolvidas no código |
| `profundidade` | `curta`, `completa`, `profunda` | tipo de relatório do GPT Researcher, prazo e limites em `neo.toml` |
| `min_fontes` | inteiro, opcional | conferido no código (§2.6) |

- Desde a F5, `web_pesquisa` é a única tool de pesquisa em segundo plano e vale para todas as contas. Sem o que o motor precisa (rotas internas, segredo, busca), ela sai da paleta (`pesquisa_disponivel()`). Até a F4, a paleta mostrava `web_pesquisa` **ou** `deep_research`, por `[pesquisa] motor` e `contas_piloto`.
- Mesmo `agent_job(kind="research")` e mesma `research_task`. O motor vai no `spec_json` e em `stats_json`. **Nenhuma coluna nova** (ver §8: coluna nova num modelo já consultado quebra produção antes da migração).
- `runner_pesquisa.py`: envia com `id = job.id`, acompanha e escreve o `progress_note` ("buscando", "lendo 6 fontes", "escrevendo"). No prazo ou no cancelamento manda `DELETE` e não publica nada depois.
- **Reatamento:** no boot, o reconcile devolve para a fila os jobs `research` com `motor=gptr` no spec. O runner faz `GET` antes de qualquer `POST`.

### 2.6 Conferência em código e entrega

`core/pesquisa/conferencia.py` recebe o que sobrar de útil do `validate.py`:

- **Links:** todo link do relatório precisa estar no diário (URL canônica). Link fora do diário é removido e entra um aviso.
- **Fontes:** a seção `## Fontes` é reescrita pelo código a partir do diário (título, host, data), e a lista do GPT Researcher é descartada.
- **Números:** número numa frase com link é procurado no texto daquela fonte (normalização de `1.000`, `1,000`, `%` e datas). Na F5 isso roda em sombra, só medindo. A ação vem com os dados (D9).
- **`min_fontes`:** se faltar, o status vira `parcial`, dito explicitamente.
- **Lacunas:** subconsulta sem fonte aceita entra em "O que não encontrei".

Entrega: relatório até `entrega_integral_max_chars` vai inteiro no chat, pelo dispatcher, com texto e links intactos. Acima disso vão o topo e o link da aba Pesquisas. A aba mostra motor, fontes do diário e conferência.

### 2.7 Tiers do plano-base, adaptados

O par **conteúdo × natureza** do §2 do base continua sendo a régua, mas não vira campo novo no esquema de tool, para não aumentar o custo fixo de cada rodada:

- **Natureza = qual tool.** Descoberta e recuperação: `web_search` (+ `web_fetch` para conferir). Extração: `web_fetch`, `deep_read`, transcrição. Pesquisa e comparação: `web_pesquisa`. Monitoramento: agenda. Identificação: `web_search` por descrição; reconhecedores entram quando existirem.
- **Conteúdo = categoria e motor, escolhidos no código.** `web_search` ganha `imagens`, `videos` e `musica` (F9), e o registro `modules/web_search/motores.py` diz, por categoria, a ordem dos motores habilitados.
- O par é **registrado no diário** a partir de (tool, categoria), como o base pedia.

## 3. O que sai e o que entra

| Hoje | Passa a ser | Quando | Como voltar |
| --- | --- | --- | --- |
| Executor aceita o vazio do SearXNG | vazio com motores fora conta como falha e passa ao próximo | F0 | — |
| SearXNG `:latest` com motores mortos ligados | imagem fixada, motores medidos | F0 | tag anterior |
| Tool `deep_research` | `web_pesquisa` | F4 na conta piloto; F5 para todos e apagada | git revert do commit da F5 |
| `core/research/agent.py`, `prompts.py`, `budgets.py`, `types.py` (INTAKE → … → REVISE) | GPT Researcher no `neo-research` | apagados na F5 | git revert |
| `core/research/validate.py` | `core/pesquisa/conferencia.py` | F5 | — |
| `core/research/source_tiers.py` | `core/pesquisa/source_tiers.py` (usado por `preferencia.py` e pelo diário) | F5 (muda de pasta) | — |
| `_SearchAdapter`, `_LLMAdapter`, `runner_research.py`, `escolher_runner_de_pesquisa` | endpoints internos + `runner_pesquisa.py` | F5 | — |
| Papéis `research_volume` / `research_writer` | `pesquisa_rapido` / `pesquisa_redator` / `pesquisa_estrategico`, na mesma tela | criados na F2; na F5 ganham padrão próprio e os antigos saem | — |
| `research_model`, `research_model_writer`, `research_enabled` (config) | `[pesquisa]` no `neo.toml` + papéis | F5 | — |
| `JOB_ACTION_TOOLS["research"]` da agenda | `web_pesquisa` | F5 (nenhuma tarefa da agenda usa pesquisa hoje) | — |
| `risk.py`, `gate.py`, `wrap.py`, rótulos e listas do `ai_service.py` | incluem `web_pesquisa` (F4), tiram `deep_research` (F5) | F4 / F5 | — |
| `test_research_agent.py`, `test_research_runner.py`, `test_research_validate.py` | `test_pesquisa_runner.py`, `test_pesquisa_conferencia.py`, `test_pesquisa_interna.py` | F5 | — |
| `deep-research-v2-plan.md` | marcado como substituído, com link para este | F5 | — |
| Escolha de motor (`[pesquisa] motor`, `contas_piloto`, `filtrar_paleta`) | `web_pesquisa` para todos; o módulo `escolha.py` fica só com profundidade e limites | F5 | — |

**Fica:** `web_search`/`web_fetch` (camada rápida), `modules/web_search/fetch.py` e `vias.py`, `noticias_resumo` e o player (donos das categorias cadastradas e do áudio), a aba Pesquisas, a tabela `research_task` e as 3 pesquisas antigas legíveis.

## 4. Constantes (`neo.toml`, via `shared/ajustes.py`)

```toml
[pesquisa]
servico_url = "http://neo-research:8090"
concorrencia = 1
prazo_curta_s = 120
prazo_completa_s = 600
prazo_profunda_s = 1800
palavras_curta = 400
subconsultas_max = 3
resultados_por_subconsulta = 3
fontes_max = 8
leitura_max_chars = 12000
tokens_max_por_pesquisa = 200000
entrega_integral_max_palavras = 6000
conferencia_corpo_min_palavras = 80
noticias_itens_max = 5

[pesquisa.conectores]         # F10, um por um depois de validado
openverse = false
internet_archive = false
freesound = false
codigo_publico = false
dados_oficiais = false
```

O bloco acima é o desenho inicial; os valores de verdade (prazos, palavras, fontes e tokens por profundidade) estão no `neo.toml`. O segredo `NEO_RESEARCH_TOKEN` fica no `.env` da raiz. O `tests/test_ajustes.py` cobra cada linha.

## 5. Fases

Cada fase termina **em produção** (atrás de flag quando muda comportamento), com evidência registrada no Zion (`plan_phase_update`) e uma linha no §10.

### F0 — Busca que não devolve vazio falso

**Entrega**
- `SearxngBackend`: 0 resultados com `unresponsive_engines` preenchido levanta exceção. O backend fica degradado e a busca passa para o `ddgs`. Vazio causado por falha não entra no cache. Os motores fora vão para o log e para o payload (`motores_fora`).
- Vazio de verdade (sem motor fora) continua voltando vazio, com a nota.
- `scripts/saude_busca.py`: sonda por categoria com um corpus fixo de 20 consultas, imprimindo backend, resultados e motores fora.
- SearXNG: imagem fixada e motores bloqueados a partir do datacenter desligados, pela lista medida. ⚠️ Escrever o `settings.yml` na VPS exige `docker exec -u 977` e aprovação do Daniel (§8).

**Aceite**
- Testes: SearXNG falso com 200 e motores fora → resposta do `ddgs`. Vazio de verdade → vazio com nota. Vazio por falha não fica no cache.
- Sonda na VPS: `general` e `news` com resultado em ≥ 90% das 20 consultas, por qualquer backend. `images`, `videos` e `music` continuam respondendo.
- 48 h sem nota de vazio com motor fora nos session logs.

**Prompt de teste** (conversa nova; anote o ID da sessão):

```text
Qual foi o resultado do último jogo do Flamengo? Cite a fonte e a data.
```

Esperado: placar com fonte e data. No diário, `web_search` com `backend` = `ddgs` quando o SearXNG estiver vazio. Depois, refazer o pedido dos emblemas de `dacb0d52` (liga com `fai_20261130_hx6e`).

### F1 — Régua e linha de base

**Entrega**
- `tests/replay/pesquisa/corpus.json`:
  - os 4 pedidos do §1 do base e 4 variações sem "pesquise";
  - 8 pedidos de roteamento do §2;
  - 4 fatos pontuais que devem ficar no `web_search` (controle).
- Para cada pedido, o checklist de critérios do base, escrito **antes** de rodar.
- `scripts/regua_pesquisa.py` (no padrão do `regua_composicao.py`), com três caminhos:
  - `inline`: o turno normal, pelo endpoint de chat do painel, conversa nova por pedido;
  - `v2`: o `deep_research quick`;
  - `gptr`: entra a partir da F3.
- Medidas por rodada: tempo, chamadas de LLM, tokens, custo, fontes lidas/citadas, links no diário, números conferidos e critérios cumpridos. A saída vai para `docs/pesquisa-web-regua.md`.

**Aceite:** linha de base de `inline` e `v2` com 3 rodadas por pedido, registrada depois da F0.

### F2 — Endpoints internos: retriever e proxy de LLM

**Entrega:** `api/routes/pesquisa_interna.py` com `/internal/pesquisa/buscar` (§2.2) e `/internal/llm/v1/chat/completions` (§2.3); papéis novos no `model_config`; diário da pesquisa; token obrigatório. A rota só é montada com `[pesquisa]` ligado. Ela também fica alcançável pelo túnel `:8000`, então o token não é opcional.

**Aceite**
- Testes de autenticação e limites: sem token → 401; job desconhecido → 404; teto estourado → 429.
- Testes do proxy: vazio por `finish_reason=length` recuperado com o dobro do teto; apelido fora da lista recusado.
- Testes do retriever: no modo cadastro, nenhum host fora do cadastro; redirect para `198.51.100.1` recusado, com servidor falso.
- `curl` dentro do `neo-core` com "Kafka vs RabbitMQ": ≥ 5 fontes com texto, e `fontes.jsonl` gravado.

### F3 — Serviço `neo-research`

**Entrega**
- `docker/neo-research/`: Dockerfile com a versão fixada, `app.py` (API §2.4), `executar.py` (processo por pesquisa) e o plugin de retriever.
- Serviço no `docker-compose.yml` com a `research-net` internal.
- Esta fase confirma no código da versão fixada, e escreve aqui, o que os docs deixam em aberto:
  - o contrato do plugin de retriever;
  - que `raw_content` dispensa a raspagem;
  - se algum passo chama embeddings (se chamar, o proxy ganha `/v1/embeddings`);
  - os nomes dos tipos de relatório;
  - como `get_costs` conta;
  - o formato das citações.

**Aceite (decisão cedo)**
- Os 4 pedidos do §1 por `curl`, 3 rodadas: relatório em português com fontes, mais tempo e tokens medidos.
- De dentro do contêiner, `https://example.com` falha.
- `DELETE` no meio da pesquisa para de subir tokens no diário.
- **Se a mediana passar de 2× o `v2 quick` ou o relatório sair sem citação, parar e revisar antes da F4.**

### F4 — Tool `web_pesquisa`, job e reatamento (conta do Daniel)

**Entrega:** §2.5 inteiro. Listas de autoridade (`web_pesquisa` como fonte externa, como o `deep_research`). Rótulo no `ai_service.py`. Agenda aceitando as duas tools.

**Aceite**
- Testes:
  - submissão repetida gera 1 pesquisa;
  - reload no meio reata e entrega 1 vez;
  - prazo vira desfecho `timeout`, sem entrega tardia;
  - serviço vazio vira `falhou` com motivo;
  - a paleta nunca tem as duas tools.
- `eval_router` no corpus da F1: ≥ 90% das comparações e sínteses vão para `web_pesquisa` e ≥ 95% dos fatos pontuais ficam no `web_search`.
- E2E com reload forçado: salvar um `.py` no meio da pesquisa.

**Prompt de teste:**

```text
Compare Kafka e RabbitMQ: quando cada um vale a pena? Quero as fontes oficiais.
```

Esperado: aviso de que vai pesquisar em até 2 s e, depois, uma entrega com retenção e replay, ordenação, roteamento e operação, citando a documentação dos dois. No diário: um `web_pesquisa` e um job. Salve um `.py` durante a pesquisa: deve chegar **uma** entrega.

### F5 — Conferência, virada e saída do Deep Research v2 (absorve F7 e F8)

**Por que juntar (decisão do Daniel, 01/12):** o Deep Research v2 era experimental e só o Daniel usava. Em produção: 3 usos reais, todos de julho, e nenhuma tarefa da agenda dependendo dele. A comparação que a F7 faria já está nos números da F1 e da F3:

| | v2 quick | GPT Researcher |
| --- | --- | --- |
| tempo | 3 a 4 min | 1 a 2 min |
| chamadas de LLM | cerca de 22 | 3 |
| tokens | 100 a 150 mil | 23 a 47 mil |
| relatório vazio | marcado como concluído | vira falha com o motivo |

Medir de novo contra ele (régua de 4 pedidos × 3 caminhos × 3 rodadas, avaliação cega, "custo ≤ v2") e esperar a observação (D7) antes de apagá-lo não muda a decisão. Ficam os critérios absolutos.

**Entrega**
1. **Conferência em código** (§2.6) em `core/pesquisa/conferencia.py`, aplicada no `runner_pesquisa` antes da entrega:
   - todo link do relatório precisa estar no diário (URL canônica); link fora é removido e entra um aviso;
   - a seção de fontes da aba Pesquisas é montada pelo código, a partir do diário: título, host, data e `preferida`;
   - números numa frase com link são procurados no texto daquela fonte (`1.000`, `1,000`, `%`, datas). Em sombra: a taxa vai para `stats_json`, e o que fazer com o não conferido é a D9;
   - `min_fontes` não cumprido e relatório sem corpo viram `parcial`, dito como fato na entrega;
   - subconsulta sem fonte aceita entra em "O que não encontrei".
2. **Aba Pesquisas:** mostra motor, fontes do diário (oficiais marcadas) e o resultado da conferência. As pesquisas antigas do v2 continuam legíveis.
3. **Virada:** `web_pesquisa` para todas as contas.
4. **Saída do v2** (as remoções do §3), nesta ordem, para nada ficar sem modelo no meio:
   - os papéis `pesquisa_rapido`, `pesquisa_redator` e `pesquisa_estrategico` ganham padrão próprio no `model_config`, sem herdar `research_volume`/`research_writer`;
   - `source_tiers.py` muda para `core/pesquisa/`;
   - depois saem `core/research/`, `runner_research.py`, a tool `deep_research`, a escolha de motor (`[pesquisa] motor`, `contas_piloto`, `filtrar_paleta`) e a config `research_*`;
   - por último, a régua perde o caminho `v2`.
5. **`docs/pesquisa-web-runbook.md`:** como trocar a versão do GPT Researcher (versão fixada → régua curta da F3 → comparar), o que fazer com o contêiner caído, o teto de tokens e como voltar (git revert do commit da F5).

**Aceite**
- Testes com os relatórios gravados na F3 e na F4: link inventado removido, número ausente contado, `min_fontes` não cumprido vira `parcial`.
- Régua `gptr` nos 4 pedidos × 3 rodadas, com os critérios absolutos (os da antiga F7, sem os relativos ao v2):
  - **100%** dos links citados no diário;
  - **≥ 90%** dos números conferidos (medido; se ficar abaixo, a D9 decide antes de fechar);
  - **≥ 3 de 4** pedidos com todos os critérios do corpus nas 3 rodadas;
  - curta com **mediana ≤ 90 s** e **pior caso ≤ 180 s** (hoje 79 a 83 s, com os tetos de big tech).
- Roteamento (`regua_pesquisa.py roteamento`): síntese ≥ 90% em `web_pesquisa`, fatos pontuais ≥ 95% em `web_search` e pedido curto de memória.
- Remoção:
  - `grep -rn "deep_research\|core.research\|research_volume\|research_writer"` só acha histórico e docs;
  - as pesquisas antigas abrem no painel;
  - suíte inteira pelo `.venv`.
- Reabrir a conversa preserva texto e links.
- E2E do Daniel.

**Prompt de teste** (conversa nova):

```text
Compare Redis e Memcached: quando cada um vale a pena? Quero as fontes oficiais.
```

Esperado: links de `redis.io` e da documentação do Memcached, todos conferidos; na aba Pesquisas, as fontes marcadas como oficiais e a conferência dos números.

### F6 — Notícias e fontes cadastradas

**Entrega**
- `recorte=noticias`:
  - janela do início do dia, no fuso do usuário, até a hora do pedido, decidida no código;
  - data vinda do feed ou da página, gravada no diário, nunca do LLM;
  - item sem data ou fora da janela fica fora.
- O redator de notícias é **uma chamada do Neo** (papel `pesquisa_redator`) sobre as fontes do diário, com contrato JSON por item (título, URL, uma frase). O código monta o Markdown só com itens cuja URL está no diário e cuja data está na janela, até `noticias_itens_max`. Poucos itens viram `parcial`, dito na resposta.
  - O GPT Researcher não redige notícias: o formato em prosa dele não serve para uma lista conferida item a item.
- `escopo=fontes_cadastradas`: o retriever usa `coleta.coletar_fonte` e as vias, sem busca aberta. `fontes_e_web` soma as duas.
- `noticias_resumo` continua dona de "resumo das categorias", "ouvir" e do player. As descrições das duas tools são separadas (D3).

**Aceite**
- Testes de virada de dia (23:50 e 00:10 no fuso do usuário), item sem data fora, URL fora do cadastro recusada no modo cadastro.
- E2E de roteamento: "Notícias do dia sobre IA" em conversa nova e depois de uma edição de áudio.

**Prompts de teste:**

```text
Notícias de hoje sobre energia solar no Brasil, com link e data de cada uma.
```

```text
Quero notícias de IA de hoje só dos sites que você acompanha.
```

Esperado: até 5 itens com título, data e link, todos datados de hoje. No segundo, só hosts do cadastro e a lacuna declarada.

### F7 — Piloto e portão (absorvida pela F5 em 01/12)

Os critérios absolutos do portão viraram o aceite da F5. Os relativos ao Deep Research v2 (custo ≤ v2 quick, preferência na avaliação cega) saíram: ver o "por que juntar" da F5.

### F8 — Substituição do Deep Research v2 (absorvida pela F5 em 01/12)

As remoções e o runbook estão na entrega da F5. A observação de 7 dias ou 20 pesquisas (D7) foi dispensada.

### F9 — Mídia na busca

**Entrega**
- `web_search` com `imagens`, `videos` e `musica`: SearXNG nas categorias medidas, com o `ddgs` de imagens e vídeos como fallback. O resultado traz os campos de mídia (miniatura, duração, autor) só quando existem.
- `motores.py` (§2.7) e o par conteúdo × natureza no diário do turno.
- **Formato conferido em código:** antes de oferecer "MP3", um `HEAD` ou `Range` de poucos bytes pelo `fetch` (com o bloqueio de rede privada) confere Content-Type e magic bytes e grava `formato_conferido`. Sem isso, o resultado diz "não conferido".

**Aceite**
- Sonda com ≥ 80% das consultas do corpus respondidas em cada categoria.
- Um link "mp3" que serve HTML é recusado no teste.

**Prompts de teste:**

```text
Quero o hino nacional da Espanha em MP3.
```

```text
Ache vídeos tutoriais sobre Kafka publicados neste mês e diga até onde você procurou.
```

Esperado: no primeiro, só link com formato conferido e a gravação identificada. No segundo, a lista com o período e os catálogos consultados.

### F10 — Conectores especializados

Cada conector tem a sua flag em `[pesquisa.conectores]` e só liga depois do aceite dele.

- **Imagens com licença:** Openverse, com licença e autoria na resposta.
- **Áudio:** Internet Archive (`advancedsearch`, sem chave) e Freesound (chave no cofre, D5).
- **Software:** skill scripted `codigo-publico`:
  - acha o repositório oficial pelos metadados do pacote (PyPI, npm) e detecta fork ou espelho pelo `fork`/`parent` da API do GitHub;
  - faz **clone raso na referência pedida** no sandbox (o proxy do workbench já libera o GitHub) e procura o símbolo com `rg`;
  - o código monta o permalink com o SHA do `git rev-parse`;
  - as releases vêm da API ou do `releases.atom`, com estável e prévia separadas no código.
  - A busca de código do GitHub fica só para descoberta: exige autenticação, só indexa a branch padrão e tem limite baixo.
- **Dados oficiais:** BCB SGS e IBGE SIDRA, como skill (série, período, valor, unidade, fonte).
- **Comparação técnica:** `web_pesquisa` com o retriever priorizando a documentação oficial dos projetos, cujas URLs vêm dos metadados do pacote.

**Aceite (do §5-F5 do base):** fork contra oficial, símbolo numa tag diferente da branch padrão, busca de código indisponível (o clone não depende dela), IPCA com valor, unidade e fonte.

**Prompts de teste:**

```text
Onde o FastAPI implementa Depends? Mostre o trecho da versão 0.115.0 com link.
```

```text
Qual foi o IPCA de outubro de 2025 na série oficial? Valor, unidade e fonte.
```

### F11 — Monitoramento

**Entrega:** tarefa de agenda com uma inscrição por fonte (releases ou RSS), guardando o último id visto. Um aviso por item novo, sem repetir.

**Aceite:** com o último id voltado à mão, sai 1 aviso; a segunda execução não avisa nada; prévia não avisa.

**Prompt de teste:**

```text
Me avise quando sair uma nova versão estável do RabbitMQ.
```

## 6. Régua e progresso

- A régua (`scripts/regua_pesquisa.py`) é a mesma da F1 à F5. Cada fase acrescenta uma coluna e nunca muda o corpus no meio. Na F5 o caminho `v2` sai.
- Progresso real = número na régua + ID de sessão do E2E + commit. Fase sem os três não fecha.
- Métricas acompanhadas desde a F0:
  - busca com resultado por categoria;
  - backend usado;
  - p50 e p95 da busca;
  - tempo de pesquisa por profundidade;
  - custo por pesquisa;
  - links conferidos;
  - números conferidos;
  - roteamento certo.

## 7. Decisões

| # | Decisão | Recomendação |
| --- | --- | --- |
| D1 | LLM do GPT Researcher | **Pelo proxy do `neo-core`** (catálogo, carteiras, teto por pesquisa, retry do vazio). A outra opção é credencial direta, saindo pelo proxy do workbench |
| D2 | Nome da tool | **`web_pesquisa`**, que já fica fora da paleta do classificador. `pesquisa_web` exigiria um prefixo novo em `intent_router.py` |
| D3 | "Notícias do dia sobre IA", categoria cadastrada | **`noticias_resumo`** quando há edição de hoje (sai na hora, já paga, com áudio). `web_pesquisa` quando o tema está fora do cadastro ou o pedido diz "pesquise" |
| D4 | Busca paga como último degrau | Só se a sonda da F0 ficar abaixo de 90% com o `ddgs`. Escolher o serviço com os números na mão |
| D5 | Chaves de Freesound e YouTube Data API | No cofre, na F10, só se o conector entrar |
| D6 | Limiares do portão | Os absolutos da antiga F7, agora aceite da F5. Ajustar antes de rodar, nunca depois |
| D7 | Observação antes de apagar o v2 | **Dispensada** (Daniel, 01/12): 3 usos reais do v2, todos de julho, e nenhuma tarefa da agenda dependendo dele |
| D8 | Concorrência | 1 global no piloto; depois `concorrencia` por usuário |
| D9 | Número não conferido no texto da fonte | Decidir com a taxa da F5: anotar na entrega ou cortar a frase |

## 8. O que o Neo já ensinou e este plano respeita

- **Salvar é deploy** (Mutagen + `--reload`). Os endpoints internos reiniciam junto com o `neo-core`, então o retriever e o cliente de LLM no contêiner tentam de novo por alguns segundos. Os jobs reatam (F4).
- **Coluna nova num modelo já consultado quebra produção antes da migração.** Nada de migração até a F5: o motor vai no `spec_json`/`stats_json`, e o diário fica em arquivo. Se uma migração aparecer, quem roda é o Daniel, antes de salvar o modelo.
- **trafilatura/lxml não aguentam extração concorrente.** O retriever usa o `fetch` com o lock que já existe, e `fontes_max` limita o volume.
- **`settings.yml` do SearXNG na VPS é do uid 977 e o Mutagen não sincroniza.** Editar no Mac não muda produção; a escrita exige `docker exec -u 977` com aprovação.
- **DeepSeek devolve vazio em cerca de 1 de 4 chamadas longas, e o OpenRouter raciocina por padrão.** As duas coisas são tratadas no proxy, num lugar só.
- **Uma nota no prompt não impede injeção.** O isolamento de rede impede: `neo-research` sem internet, `web_pesquisa` marcada como fonte externa e o relatório tratado como informação.
- **Cota da busca.** A sonda e a régua usam poucas consultas e o cache. O CSE é o primeiro a cair.
- **Wikimedia exige User-Agent com contato** (`web_fetch` já trata).
- **pytest no Mac pelo `.venv`.**

## 9. Fora deste plano

Modo `profunda` acima de 30 min, reconhecimento de áudio por amostra ("que música é essa"), repositórios privados e trocar o redator das edições de áudio do `noticias_resumo`.

## 10. Andamento

| Fase | Status | Medida | Evidência (sessão · commit) |
| --- | --- | --- | --- |
| F0 | em produção com E2E ok; falta só a janela de 48 h | cadeia na VPS: geral 10/10, notícias 10/10, p50 0,3 s / 0,2 s | E2E `0c238cea` (Flamengo) e `58312917` (economia) · `ses_20261130_2asr` |
| F1 | concluída (linha de base gravada) | inline × v2 quick, 3 rodadas, 4 pedidos: ver [pesquisa-web-regua.md](pesquisa-web-regua.md) | `ses_20261130_2asr` · rodadas em `tests/replay/pesquisa/linha_de_base_2026-12-01/` |
| F2 | em produção, aceite ok | retriever: 5 fontes relevantes em 4 s, teto de 8 exato; proxy: tokens reais, 401/404/409/422/400 conferidos | `ses_20261130_2asr` · jobs de teste `cf62eed1` (aceite final) |
| F3 | em produção, portão passou | GPT Researcher: ~30 s, 3 chamadas, ~11 mil tokens, 0 links fora; P1–P3 cumprem todos os critérios, exceto a documentação oficial (F10); P4 depende da F6 | `ses_20261130_2asr` · [régua F3](pesquisa-web-regua.md#f3-gpt-researcher-no-neo-research-01122026-0330-utc) |
| F4 | em produção na conta do Daniel e commitada; reteste `d678d01f` ok, com a leitura corrigida depois; reatamento coberto pelo smoke `e1b2bce9` | reatamento no reload ok (smoke `d9175c82`); roteamento: fatos 12/12, síntese 13/15 (87%, abaixo dos 90%: V2) | `1288cb33` · smoke `d9175c82` · régua `roteamento` |
| F5 | em produção e commitada; E2E ok; portão da régua **não passou** (2 de 4 pedidos com todos os critérios automáticos) | links 100% no diário, números 49/49, curta mediana 77 s e pior 115 s; P1.c5, P2.c1 e P2.c5 falham | E2E `a6fbe5df` · `51d0e88` · `ses_20261201_4j42` |
| F6 | em produção (reload), sem commit; falta E2E do Daniel | 21 testes novos; suíte 7026 passed (3 falhas antigas) | `core/pesquisa/noticias.py` · `tests/test_pesquisa_noticias.py` |
| F7 | absorvida pela F5 (01/12) | — | — |
| F8 | absorvida pela F5 (01/12) | — | — |
| F9 | em produção (reload), sem commit; E2E `2fb3c833` ok; `365dd42c` e `57c8cd12` falharam e geraram os consertos + `neo_audio_obter` (4/4 na VPS); falta reteste do MP3 | sonda na VPS: images 5/5, videos 5/5, music 5/5 (p50 2,5 / 0,8 / 0,8 s); 18 testes novos | `modules/web_search/motores.py` · `formato.py` · `tests/test_web_search_midia.py` |
| F10 | pendente | — | — |
| F11 | pendente | — | — |

### F0 (01/12)

O que mudou:
- **Vazio que é falha.** `BackendSemResultado` em [backends.py](../modules/web_search/backends.py): SearXNG com 0 resultados e motores fora é falha. O `ddgs` com `DDGSException("No results found.")` é vazio de verdade e não degrada mais o backend.
- **Executor** ([executor.py](../modules/web_search/executor.py)):
  - degradação por (backend, categoria);
  - o degradado é tentado por último, não pulado;
  - vazio não entra no cache;
  - o campo `fallback` no resultado registra no diário o que falhou antes.
  - Constante nova: `[web] busca_degradado_s`.
- **Notícias pelo RSS do Bing** (`BingNoticiasBackend`, só `news`), com ordem própria em `[web] ordem_noticias`.
  - Desvio do plano: estava previsto para a F9. Entrou agora porque o aceite da F0 exigia notícias ≥ 90% e o SearXNG `news` acertava 1/4 da VPS.
- **SearXNG na VPS.** O `settings.yml` de produção **nunca tinha recebido o bloco `engines` do repo**, então os motores científicos do Deep Research v2 (`arxiv`, `crossref`, `pubmed`, `semantic scholar`) nunca rodaram.
  - Agora produção = repo (backup em `/etc/searxng/settings.yml.bak-20261201`).
  - `bing` ligado (**desfeito na F2:** do IP da VPS ele usa o mercado francês e piorava a busca geral). Brave, DuckDuckGo web e Startpage desligados, inclusive as variantes de notícias e imagens.
  - Imagem fixada por digest no compose.
- **Sonda.** [scripts/saude_busca.py](../scripts/saude_busca.py), com os modos `cadeia` e `motores`.

Medidas da VPS:

| Medida | Antes (30/11) | Depois (01/12) |
| --- | --- | --- |
| Cadeia `general`, 10 consultas | 0 resultados quando a cota do CSE acabava, sem fallback | 10/10 pelo SearXNG (CSE + bing), p50 0,3 s |
| Cadeia `news`, 10 consultas, dia | 0 pelo SearXNG; com o fallback consertado, 8/10 ralos pelo `ddgs` | **10/10 com 5 itens** pelo `bing_noticias`, p50 0,2 s |
| SearXNG `science`, 4 consultas | só `openairepublications` | 4/4: crossref 79, pubmed 73, arxiv 40, semantic scholar 40 |
| SearXNG `images` / `videos` / `music` | respondiam | 4/4 cada |

E2E (01/12, desktop, conversa nova):
- **`0c238cea`, Flamengo.** Duas buscas, ambas pelo `bing_noticias`, com 5 itens cada. A resposta (2 a 2 com o Coritiba em 29/11) está certa: duas matérias da mesma busca confirmam o empate final. Mas o cérebro citou a página "ao vivo" (título com o placar dos 65'), não a matéria de fim de jogo. Isso é redação, não busca, e entra na conferência da F5.
- **`58312917`, economia.** 5 itens de 30/11 com link, todos do `bing_noticias`. Resposta em 25 s.
- **Para a F6:** os horários do `pubDate` do RSS do Bing não batem com UTC (vídeos de gol de um jogo das 19h UTC aparecem às 16h "GMT"). Conferir o fuso antes de usar a data na janela "hoje".

Falta para fechar:
- Reteste dos emblemas (`dacb0d52`).
- 48 h sem vazio com motores fora nos session logs (procurar a frase do `fallback`; todo caso precisa ter tido resposta de outro backend):
  `docker exec neo-core sh -c 'cd /app/logs && grep -l "sem resultado com" session-*.md'`

### F1 (01/12)

Entregue:
- [corpus](../tests/replay/pesquisa/corpus.json);
- [scripts/regua_pesquisa.py](../scripts/regua_pesquisa.py), com os modos `inline`, `v2`, `resumo` e `reconferir`;
- [core/pesquisa/conferencia.py](../core/pesquisa/conferencia.py): URL canônica, links que o motor viu, números conferidos por bloco e citação `[n]` resolvida pela seção de fontes;
- [linha de base](pesquisa-web-regua.md), com as 24 rodadas gravadas.

O que muda nas próximas fases:
- **F2:** o proxy de LLM precisa contar os tokens por turno (o inline ficou sem tokens na régua).
- **F5:** a conferência recusa relatório sem corpo. O v2 entregou "relatórios" de 40 a 57 palavras como concluídos quando a redação falhou.
- **F6:** a janela "hoje" usa o fuso do usuário. O v2 datou notícias de 30/11 (22h em Brasília) como "1º de dezembro". O formato de notícias pede até 5 itens com data por item, algo que nem a edição atual nem o v2 cumprem.
- **F7, portão:** a referência de velocidade é o inline (6 a 9 s) e a do custo é o v2 quick (cerca de 22 chamadas e 100 a 150 mil tokens). Hoje P1.c5 e P2.c5 (citar fontes) dão 0/3 no inline; o motor novo precisa passar nos dois.
- **Pré-requisito operacional:** a chave da OpenRouter bateu no limite total durante a régua (`fai_20261201_pjg7`). As F3 e F7 gastam LLM e precisam de saldo.

### F2 (01/12)

Entregue:
- [api/routes/pesquisa_interna.py](../api/routes/pesquisa_interna.py):
  - `POST /internal/pesquisa/buscar` (plugin do Neo) e `GET` no formato do `RETRIEVER=custom`;
  - `POST /internal/llm/v1/chat/completions`, com e sem `stream`, e `GET /internal/llm/v1/models`;
  - autenticação `Bearer <NEO_RESEARCH_TOKEN>.<job_id>` com job `research` não terminado; desligadas por `[pesquisa] internos`.
- [core/pesquisa/retriever.py](../core/pesquisa/retriever.py), [core/pesquisa/proxy_llm.py](../core/pesquisa/proxy_llm.py) e [core/pesquisa/diario.py](../core/pesquisa/diario.py) (`/app/logs/pesquisa/<job_id>/`).
- Papéis `pesquisa_rapido`, `pesquisa_redator` e `pesquisa_estrategico` no painel. Sem escolha, valem os do Deep Research.
- `[pesquisa]` no `neo.toml`. O segredo fica no `neo-core/.env`, lido a cada reload, e no `.env` da raiz, para o contêiner da F3.

O aceite em produção mostrou quatro defeitos, todos corrigidos como classe e com teste:
1. **Ordenar por tier antes da relevância** trouxe a Wikipédia de Franz Kafka para "Kafka vs RabbitMQ". Agora a ordem da busca manda, e o tier e a posição só vão para o diário.
2. **O `bing` ligado na F0 piorava a busca geral.** Do IP europeu da VPS ele usa o mercado francês e devolve zero para consulta em português. **Foi desligado de novo** (backup `.bak-20261201b`). Sem cota do CSE, a busca cai no `ddgs`. Lição: a sonda da F0 media "veio resultado?", não "veio o resultado certo?".
3. **Duas URLs da busca levando à mesma página** entravam duas vezes e passavam do teto. Agora há deduplicação também pela URL final.
4. **Pedido curto ao DeepSeek voltava vazio com 200.** O raciocínio comia 200 e depois 400 tokens. Agora a retentativa tem piso de `retentativa_min_tokens` (4000), e vazio depois dela vira 502, sem deixar de contar os tokens gastos.

Visto de passagem e esperado: salvar um `.py` no meio do aceite fez o reconcile da subida marcar o job de teste como `failed`. É o reatamento que a F4 resolve.

### F3 (01/12)

Entregue:
- [docker/neo-research/](../../docker/neo-research/):
  - imagem `neo-research:gptr-0.17.0` (526 MB), com o `tiktoken` em cache e as versões exatas em `requirements.lock`;
  - plugin `neo` do retriever, pelo entry point `gpt_researcher.retrievers`;
  - `servico/app.py`: `POST`/`GET`/`DELETE /v1/pesquisas`, idempotente pelo id do job, concorrência 1;
  - `servico/executar.py`: um processo por pesquisa, com ambiente próprio.
- No compose: a `research-net` (`internal`), com o `neo-core` ligado por `docker network connect`, sem recriar.
- [core/pesquisa/prompts.py](../core/pesquisa/prompts.py): o prompt de relatório do Neo, passado como `custom_prompt`.
- O caminho `gptr` na régua, com os resultados em [pesquisa-web-regua.md](pesquisa-web-regua.md#f3-gpt-researcher-no-neo-research-01122026-0330-utc).

Confirmado no código da 0.17.0:
- **Retriever:** com `requires_scraping = False`, o `raw_content` dispensa a raspagem. O `search` roda em thread, então o plugin pode ser síncrono.
- **`RETRIEVER=custom`:** faz GET com timeout fixo de 20 s; por isso o plugin.
- **Embeddings:** só com `CONTEXT_FILTER=embeddings`. O `keyword` não chama modelo, e o ranqueamento de texto escrito cai para palavra-chave sozinho.
- **`TOTAL_WORDS`:** é **mínimo** no prompt padrão (1181 palavras num pedido curto). Daí o `custom_prompt` do Neo.
- **`get_costs`:** estima com preço da OpenAI e não vale para o Neo.
- **`OPENAI_BASE_URL`:** é respeitado pelo provedor `openai`.

Aceite:
- **Isolamento:** de dentro do contêiner, internet, `198.51.100.1`, Postgres e IP direto falham, e o `neo-core` responde.
- **Idempotência:** o mesmo id não reabre a pesquisa.
- **Cancelamento:** o `DELETE` no meio mata o processo, e o `llm.jsonl` para de crescer. Uma leitura do retriever que já estava em andamento termina no `neo-core`; é só busca, sem LLM.
- **Régua:** os 4 pedidos × 3 rodadas (tabela no link acima).

Defeitos achados e corrigidos como classe, com teste:
1. **Subconsultas em paralelo furavam o teto de fontes (12 de 8).** Agora vagas e URLs são reservadas sob trava. Uma segunda corrida aparecia quando o registro de coordenação era liberado com outra subconsulta ainda buscando (11 de 8 em 6 de 12 rodadas); agora ele só sai com zero usuários.
2. **Página que falhou era relida a cada subconsulta.** Agora vai para `falhas.jsonl` e não volta.
3. **Consulta repetida gastava vaga.** O SDK busca a pergunta original para planejar e de novo como subconsulta; a repetição agora não lê nada.
4. **O ano do rótulo da citação APA** ("DataCamp, 2025") e as datas e horas de publicação contavam como afirmação numérica; saíram da conferência.
5. **429 da pesquisa seguinte enquanto a anterior saía:** o serviço contava o processo que já tinha gravado `concluida`. A régua (e o runner da F4) esperam a vez no 429.
6. **O prompt dava só a data**, e o modelo não sabia o que eram as "últimas 24 horas". Agora vão data, hora e fuso. Notícias usam a janela de 24 h, porque "só de hoje" logo depois da meia-noite volta vazio.
7. **Um relatório pediu ao usuário "a lista dos seus sites".** O prompt agora proíbe perguntar, porque um job em segundo plano não tem a quem perguntar.

Para a F4:
- **Reload no meio da pesquisa:** o reconcile marca o job `failed`, o proxy responde 409, e o SDK repete 10 vezes cada chamada (286 s num smoke). Por isso o reatamento da F4 é obrigatório, e ao encerrar uma pesquisa o runner manda `DELETE` ao serviço.
- **429 do serviço** significa "espere a vez", não erro.
- **Como o cérebro preenche os campos:** em "Quero notícias de IA só dos nossos sites", a consulta para o GPT Researcher é o tema ("notícias de IA"), e o escopo vai no campo `escopo`.

### F4 (01/12)

Entregue:
- **Tool `web_pesquisa`** ([core/jobs/tools.py](../core/jobs/tools.py)), com `tema`, `instrucoes`, `recorte`, `escopo`, `profundidade` e `min_fontes`. Quem abre o job é [core/jobs/pesquisa_tool.py](../core/jobs/pesquisa_tool.py). As decisões ficam no código:
  - o motor da conta;
  - profundidade → prazo, palavras, subconsultas e teto de fontes (no `spec_json.limites`; a rota interna aplica o teto por job);
  - hora e fuso do pedido gravados no `spec_json`;
  - `fontes_cadastradas` sem cadastro é recusado sem abrir job;
  - mesmo tema na mesma conversa devolve o job que já existe.
  - Aceita os campos do `deep_research` (`topic`/`instructions`/`depth`): a agenda e os modelos ainda os mandam.
- **Escolha do motor** em [core/pesquisa/escolha.py](../core/pesquisa/escolha.py): `[pesquisa] motor` e `contas_piloto`. A paleta do cérebro e a do agente do SERVER_TOOL mostram `web_pesquisa` **ou** `deep_research`. Sem token, rota interna ou busca, cai no `neo_v2`.
- **Runner** [core/jobs/runner_pesquisa.py](../core/jobs/runner_pesquisa.py):
  - faz `GET` antes de `POST` e espera a vez no 429;
  - escreve o `progress_note` pela fase e pelas fontes lidas;
  - prazo contado do `inicio` gravado pelo serviço (sobrevive ao reload) → `DELETE` + `timeout`;
  - serviço fora por mais de `servico_fora_max_s` → `failed`;
  - entrega em camadas: conclusão de uma linha e o relatório **literal** no cartão (cortado com aviso acima de `entrega_integral_max_chars`); `min_fontes` não cumprido vira fato "Parcial".
- **Reatamento:** `job_reatavel()` em [db/models/agent_job.py](../db/models/agent_job.py) (research com `motor=gptr`, fora da régua). O `cancel_job` também manda `DELETE` ao serviço. Desligamento ≠ cancelamento: o runner só apaga quando o banco diz `cancelled`.
- **Listas:** autoridade (`risk.py`, `gate.py`), rótulo e listas de job assíncrono no `ai_service.py`, `_KIND_DA_TOOL`. A agenda (`kind=research`) usa a tool do motor do dono na hora do disparo.
- **Regra 11b** no prompt do cérebro ([context_selector.py](../core/agent/context_selector.py)), só para quem tem `web_pesquisa`: comparação e resumo informativo vão para a pesquisa, mesmo quando ele sabe responder. A descrição da tool sozinha perdia para a regra 6 ("conhecimento geral: responda com profundidade"): síntese em 2/5.
- **Régua:** modo `roteamento` e `resumo-roteamento` em [scripts/regua_pesquisa.py](../scripts/regua_pesquisa.py). Um turno por pedido do corpus na conta de teste; a pesquisa aberta é cancelada na hora.
- Constantes novas em `[pesquisa]` (motor, contas_piloto, prazos, palavras, subconsultas e fontes por profundidade, espera, entrega).
- Testes: [tests/test_pesquisa_runner.py](../tests/test_pesquisa_runner.py), 30 casos.

Aceite:
- **Testes:** submissão repetida → 1 pesquisa; reload → reata sem novo `POST` e entrega 1 vez; prazo → `timeout` com `DELETE` e sem entrega; serviço vazio, falho ou reiniciado → `failed` com o motivo; a paleta nunca tem as duas tools.
- **Smoke em produção (`d9175c82`, conta de teste):** a pesquisa foi aceita às 12:20:56; um `.py` salvo derrubou o core às 12:21:20 ("desligando", sem `DELETE`); às 12:21:43 houve "reatada (GET antes de POST)"; concluída às 12:22:19 com 3 chamadas de LLM, 8 fontes e uma entrega. A repetição na mesma conversa devolveu o mesmo job.
- **Roteamento** (o `eval_router` mede só o classificador; a escolha entre `web_search` e `web_pesquisa` é do cérebro, por isso a régua roda turnos reais):

| grupo | resultado | portão |
| --- | --- | --- |
| fatos pontuais (C1–C4 × 3) | **12/12** em `web_search` | ≥ 95% ✅ |
| comparação e síntese (P1, P2, V1, V2, R6 × 3) | **13/15 (87%)** em `web_pesquisa` | ≥ 90% ❌ |
| mídia e extração (R1–R5, R7 × 1) | 5/6 em `web_search`; R2 ("músicas parecidas com…") foi para `web_pesquisa` | — |
| notícias (P3, P4, V3, V4 × 1) | `noticias_resumo` em 3, `web_pesquisa` em V3 | é da F6 (D3) |
| monitoramento (R8) | `web_search` (esperado: agenda) | é da F11 |

  As 2 falhas de síntese são do V2 ("Me explica a Primeira Revolução Industrial **em poucas linhas**"): 2 de 3 respondidas de memória. Decisão em aberto: pedido curto e explícito de "poucas linhas" deve abrir uma pesquisa de ~1 min? Se sim, a regra 11b ganha o caso; se não, o V2 sai da conta do portão.

Custo: a régua de roteamento (37 turnos) gastou US$ 0,65 da chave da OpenRouter, que ficou com **US$ 0,19**. Cada pesquisa aberta e cancelada parou depois de 1 chamada de LLM.

Falta para fechar:
- E2E no desktop com o prompt da F4, salvando um `.py` no meio (precisa de saldo na OpenRouter);
- a decisão sobre o V2;
- commit.

#### Depois do E2E `438ff5dd` (01/12)

O E2E no desktop ("Compare Kafka e RabbitMQ… Quero as fontes oficiais."):
- **Funcionou:** `web_pesquisa` com as instruções copiadas, um job, 94 s, 8/8 links no diário e a lacuna dita.
- **Dois defeitos:**
  - `fai_20261201_va28`: nenhuma fonte oficial. A exigência só chegava ao redator.
  - `fai_20261201_3wpe`: o corte por caracteres (6.000, com 40% de URLs) tirou do chat "quando cada um vale a pena".
- **Não testado:** não houve reload no meio.

Correções (classe, não caso):
- **Campo `fontes`** na tool (`qualquer`, `oficiais`, `academicas`), cumprido em código no retriever, com [core/pesquisa/preferencia.py](../core/pesquisa/preferencia.py):
  - `oficiais`: uma vez por pesquisa, descobre o site de cada nome do tema ("kafka official documentation" → `kafka.apache.org`, gravado em `oficiais.jsonl` no diário) e, em cada subconsulta, busca `site:host`, intercalando os projetos. "Oficial" = rótulo principal do host igual a um nome do tema (`httpd.apache.org` não é do Kafka), repositório `org/nome` ou governo. Acadêmico não conta como oficial.
  - `academicas`: a subconsulta também na categoria científica.
  - As preferidas vão na frente; o diário marca `preferida`; sem nenhuma, a entrega diz isso como fato.
- **Mesma página em outra versão** (`/41/…` e `/43/…`) entra uma vez só (`chave_de_pagina`).
- **Corte em palavras visíveis** (sem os endereços dos links): `entrega_integral_max_palavras`.
- **Relatório abre com `## Resposta`** (exceto notícias).
- **Divisão do teto:** fontes por subconsulta = teto ÷ (subconsultas + 1). O SDK busca também a pergunta original, e com teto ÷ subconsultas "quando escolher cada um" ficou sem vaga.
- **Tetos na régua de um agente de pesquisa de big tech** (decisão do Daniel, 01/12; configuráveis):

| profundidade | palavras | subconsultas | fontes | tokens no proxy | prazo |
| --- | ---: | ---: | ---: | ---: | ---: |
| curta | 700 | 4 | 15 | 300 mil | 240 s |
| completa | 1.800 | 7 | 30 | 800 mil | 900 s |
| profunda | 5.000 | 12 | 60 | 2 milhões | 2.400 s |

  O `max_tokens` da redação vai ao serviço por pedido (`SMART_TOKEN_LIMIT`, ≥ 12.000; para a profunda, 18.000).

Smoke com o mesmo tema, `fontes=oficiais`, `completa`:

| | antes (`fb40a145`) | depois (`231c8b02`) |
| --- | --- | --- |
| fontes oficiais | 3 de 30 | **22 de 30** (Kafka e RabbitMQ) |
| subconsultas sem vaga | 2 (inclusive "quando escolher") | 0 |
| relatório | — | abre com `## Resposta`; 1.590 palavras visíveis, inteiro no chat; 17/17 links no diário, 12 oficiais |
| tempo / LLM | 112 s, 3 chamadas | 111 s, 3 chamadas, 36 mil tokens |

#### Reteste `d678d01f` (01/12)

- **Funcionou:** `fontes=oficiais` escolhido pelo cérebro; 29 de 30 fontes oficiais; relatório abrindo com `## Resposta`; 1.846 palavras inteiras no chat; 14 links (13 oficiais), todos no diário; 131 s.
- **Não houve reload no meio.** O reatamento foi coberto pelo smoke abaixo.
- **Achado — a leitura cortava pelo começo da página.** O relatório declarou: "trechos de design do Kafka contêm apenas menus" e "a comparação do RabbitMQ traz só a introdução".
  - `rabbitmq.com/docs/compare/kafka` tem 53.710 caracteres; só os primeiros 12.000 iam ao redator.
  - Páginas do Kafka lidas pelo Jina abrem com o menu inteiro do site.
  - `kafka.apache.org/43/` (só menu) entrou como fonte.
- **Correção** em [core/pesquisa/leitura.py](../core/pesquisa/leitura.py):
  - a linha de conteúdo é texto corrido (8+ palavras); menu e sumário ficam de fora;
  - página com menos de `leitura_min_palavras` (120) de conteúdo não vira fonte;
  - página maior que o limite entrega a 1ª linha de conteúdo e as linhas mais relevantes à subconsulta, com o título de cada uma, na ordem original;
  - limite de leitura por profundidade (`leitura_curta/completa/profunda` = 12 mil, 25 mil e 40 mil).
- **Menores:**
  - nomes do tema preferem os nomes próprios ("arquiteturais", "eles" gastavam a descoberta);
  - o caderno anotava "(sem título)" para tool sem `title` (`_titulo_do_job`);
  - o prompt manda dizer quem escreveu a comparação quando a fonte oficial de um projeto fala do outro: a resposta repetia como neutra a recomendação do próprio RabbitMQ.
- **Observado e não corrigido:** o cérebro chamou `job_status` logo depois de abrir a pesquisa (uma rodada a mais, aviso em 14 s), apesar da nota "NÃO espere".

Smoke `e1b2bce9` (mesmo tema e instruções do reteste, com um `.py` salvo no meio):
- **Reatamento:** salvo às 13:42:10; "desligando" às 13:42:13, sem `DELETE`; "reatada (GET antes de POST)" às 13:42:35; uma entrega.
- **Fontes:** 6 páginas só de menu recusadas; 29/30 oficiais; trechos de até 25 mil caracteres.
- **Relatório:** 15 de 15 links oficiais. "O que não encontrei" passou a apontar lacunas de conteúdo (limites operacionais e segurança do Kafka), não mais "só veio o menu".

#### Pedido curto e testes `8df0a18b` / `9e247272` (01/12)

- **Decisão (Daniel):** pedido curto ("em poucas linhas") sem pedir pesquisa nem fontes é respondido de memória, salvo se depender de informação recente. Regra 11b e descrição da tool ajustadas; na régua, o V2 passa a esperar "nenhuma". Medido: V2 3/3 de memória, P2 3/3 pesquisando. Síntese (P1, P2, V1, R6) fica 12/12 e o portão de roteamento passa.
- **`8df0a18b` (Postgres × MySQL, completa, 128 s):** 18/18 links no diário, 16 oficiais. Mais da metade das fontes "oficiais" não tinha relação (CVE, downloads, notas do Workbench, e-mails de 2005), e faltou a documentação do PostgreSQL sobre JSON e replicação.
  - Causa medida: `site:` com a subconsulta inteira em português traz lixo; com palavras-chave curtas traz a documentação certa.
- **`9e247272` (MongoDB × Couchbase, curta, 83 s):** o site oficial do Couchbase não foi achado (10 fontes do `mongodb.com` contra 1 do `couchbase.com`). A mesma consulta hoje acha `docs.couchbase.com`; a descoberta desiste na 1ª tentativa. A mesma página entrou em dois idiomas (`/pt-br/` e `/es/`).
- Defeitos registrados no Zion (`fai_20261201_8bvz`).

Correção ([preferencia.py](../core/pesquisa/preferencia.py), [retriever.py](../core/pesquisa/retriever.py)):
- **`site:` com palavras-chave curtas:** um glossário português → inglês para os termos técnicos ("replicação" → `replication`), mais as siglas e nomes técnicos (JSON, InnoDB). Sem termo técnico, usa `oficiais_termo_padrao` ("features").
- **Preferida = oficial E relevante:** o resultado precisa casar com algum termo da subconsulta (título, trecho ou endereço) para passar na frente. É a lição da F2 (tier antes da relevância), agora com "oficial".
- **Descoberta com 3 consultas** ("<nome> official documentation", "<nome> docs", "<nome>"). O host vira o domínio a partir do nome (`docs.couchbase.com` → `couchbase.com`). Busca fora do ar não grava "não achei": a próxima subconsulta tenta de novo.
- **Idioma:** `/pt-br/`, `/es/`, `/it-it/` contam como a mesma página (lista fechada: "go" e "js" não são idioma).
- **Governo** só é oficial quando nenhum projeto do tema tem site próprio descoberto.

Smokes com os mesmos temas e instruções (`72695c89`, `2e783a0b`):

| | antes | depois |
| --- | --- | --- |
| Postgres × MySQL (completa) | CVE, ftp, e-mails de 2005 entre as "oficiais"; sem documentação de JSON | documentação de JSON (`datatype-json`, `functions-json`), `hstore`, MVCC do InnoDB, feature matrix; 21/21 links no diário, 15 oficiais; 108 s. A comparação de 2007 da wiki do PostgreSQL saiu marcada como "visão de uma das partes e defasada" |
| MongoDB × Couchbase (curta) | site do Couchbase não achado: 10 fontes MongoDB × 1 Couchbase | `couchbase.com` achado: 8 MongoDB × 7 Couchbase (incluindo `docs.couchbase.com/…/architecture-overview`); 9/9 links oficiais; 79 s; 612 palavras |

Restos:
- Ainda entram páginas fracas: notícia do pgAdmin, documentação da versão 7.1, páginas do mysql.com em alemão.
- A replicação do PostgreSQL continua faltando na `completa`. O relatório diz isso no "O que não encontrei".

### F5 (01/12)

Entregue:
- **Conferência na entrega** ([conferencia.py](../core/pesquisa/conferencia.py), `conferir_entrega`), aplicada pelo [runner](../core/jobs/runner_pesquisa.py) antes de gravar e de entregar:
  - link que não está no diário (URL da busca ou final, canônica) sai: o rótulo fica, o endereço não. A entrega diz quantos saíram;
  - a lista de fontes escrita pelo modelo sai. A aba Pesquisas mostra as fontes do diário, com host, `preferida` (oficial ou acadêmica) e `citada`;
  - números numa frase com link são procurados no texto que o redator recebeu daquela fonte, guardado no diário (`textos/<sha256>.txt`), não na página relida. **Em sombra:** a taxa vai para `stats_json.numeros_taxa` e o detalhe para `quality_json.conferencia`; o texto não muda (D9);
  - `min_fontes` passa a contar as fontes **citadas** (antes contava as lidas). Não cumprido, ou corpo com menos de `conferencia_corpo_min_palavras` (80), vira "Parcial", dito como fato;
  - subconsulta buscada sem nenhuma fonte (`consultas.jsonl`) entra em "O que não encontrei". Teto e consulta repetida não contam: ali faltou vaga, não fonte;
  - se a conferência quebrar, a pesquisa é entregue assim mesmo, com o fato "Não consegui conferir…".
- **Classe de defeito na canonização:** URL com parênteses (`/wiki/Kafka_(escritor)`) era cortada no primeiro `)`, e `%C3%A7` e `ç` eram endereços diferentes. Com a conferência cortando link, os dois virariam link bom removido. Corrigido no `url_canonica` e nos padrões de link, que a régua também usa.
- **Virada:** sem escolha de motor. `web_pesquisa` para todas as contas; a paleta só a tira quando o motor não tem o que precisa. A agenda (`kind=research`) abre `web_pesquisa`, que aceita os campos antigos (`topic`/`instructions`/`depth`) das tarefas gravadas.
- **Saída do v2**, nesta ordem:
  - papéis `pesquisa_*` com padrão próprio (`deepseek/deepseek-v4-flash@baidu`, o que herdavam). Em produção os três já têm escolha gravada no painel (rápido `deepseek/deepseek-v4.1-flash`, redator e planejador `ag/gemini-4-hydrogen-medium`), então nada mudou de modelo;
  - `source_tiers.py` foi para `core/pesquisa/`, só com `tier_for`;
  - saíram `core/research/`, `runner_research.py`, a tool `deep_research`, `escolher_runner_de_pesquisa`, `[pesquisa] motor`/`contas_piloto`, `filtrar_paleta`, `research_enabled`/`research_model`/`research_model_writer` e os papéis `research_volume`/`research_writer`. As preferências desses dois papéis continuam no banco, sem uso;
  - job `research` sem `motor=gptr` que ainda estivesse na fila vira `failed` com o motivo, sem abrir pesquisa;
  - a régua perdeu o caminho `v2`. O `gptr` dela monta o pedido pela tool (`normalizar_pedido` + `corpo_do_servico`, com `--profundidade`) e confere pela `conferir_entrega`, contra o diário.
- **Aba Pesquisas** ([ResearchDetailPanel.tsx](../../neo-panel/src/ResearchDetailPanel.tsx)): motor, profundidade, exigência de fonte, chamadas e tokens, a caixa "Conferência da entrega" e as fontes com host e as marcas "oficial" e "citada". As pesquisas antigas mostram os campos de antes. No desktop, a atividade da `web_pesquisa` ganhou rótulo.
- [pesquisa-web-runbook.md](pesquisa-web-runbook.md).
- Testes: [test_pesquisa_conferencia.py](../tests/test_pesquisa_conferencia.py) (as 12 rodadas da F3 passam sem perder link e perdem o inventado; parênteses e acento; número ausente contado; `min_fontes`; sem corpo; lacunas; diário) e casos novos em [test_pesquisa_runner.py](../tests/test_pesquisa_runner.py). Saíram `test_research_agent.py`, `test_research_runner.py` e `test_research_validate.py`.

Conferido em produção depois do reload: `web_pesquisa` é a única tool de pesquisa da paleta, `pesquisa_disponivel()` = verdadeiro e o `neo.toml` foi lido inteiro (`conferencia_corpo_min_palavras = 80`).

Commit `51d0e88`.

#### E2E `a6fbe5df` e régua (01/12)

**E2E** ("Compare Redis e Memcached… Quero as fontes oficiais.", conversa nova): uma `web_pesquisa` (`completa`, `fontes=oficiais`), aviso em 20 s, entrega em 126 s. Conferência: 14 links, 0 fora do diário, números 16/16, nada parcial. O relatório abre com `## Resposta`, 8 das 14 citações são de redis.io e docs.memcached.org, diz quando a fonte é uma das partes e separa o documentado da recomendação de terceiros. Defeitos vistos:
- **As 5 buscas `site:` falharam** ("nenhum backend respondeu"): cota do Google CSE esgotada no SearXNG e timeout do ddgs na rajada (8 subconsultas em paralelo, até 24 buscas em segundos). As oficiais vieram da busca comum.
- **Lixo lido e entregue ao redator:** a subconsulta "diferenças entre Redis e Memcached…" trouxe scamadviser, um site pirata de filmes e o verificador da Malwarebytes nas posições 1 a 4 do ddgs. Não foram citados, mas aparecem na lista de fontes da aba.
- **`min_fontes: 0`** mandado pelo cérebro virava mínimo de 1. Corrigido: 0 é "sem mínimo".

**Régua `gptr`, curta, 4 × 3** (rodada pelo Daniel às 14:47–15:03 UTC):

| | resultado | aceite |
| --- | --- | --- |
| links citados no diário | 100% (0 removidos em 12 relatórios) | 100% ✅ |
| números conferidos | 49/49 | ≥ 90% ✅ |
| tempo da curta | mediana 77 s, pior 115 s | ≤ 90 s / ≤ 180 s ✅ |
| pedidos com todos os critérios automáticos | P3 e P4 (2 de 4) | ≥ 3 de 4 ❌ |

- **P1.c5** (cita a documentação dos dois projetos) 0/3: sem pedir fontes oficiais, a busca em português só traz blogs. Com `fontes=oficiais` (E2E acima) a documentação vem.
- **P2.c1** (até 600 palavras) 0/3: 625 a 654 palavras visíveis. O teto da curta é 700 desde a decisão dos tetos de big tech (F4); o critério do corpus é de antes.
- **P2.c5** (fonte institucional ou acadêmica) 2/3: a 3ª rodada citou só sites de vestibular.
- **P3.c1** era defeito do medidor: contava linhas de lista com link (10 para 5 notícias com subitens linkados, 1 para 5 notícias com título `### 1.`). Agora conta itens (`itens_com_link`, sem a seção de lacunas): 3/3, com 5 itens em cada rodada.
- Os números passam todos, mas a conferência é permissiva: basta o número aparecer em qualquer parte do texto da fonte citada no bloco.
- **Lixo também na régua:** o P2 leu três páginas do xnxx, e o P3 leu notícias de neblina em Bragança e de GTA 6. Nenhuma foi citada. A relevância que já existe (`preferencia.relevante`) não serve de filtro de entrada: medida nos 733 registros de fontes de hoje, ela cortaria 188, muitos deles documentação oficial boa, porque compara títulos em inglês com termos da subconsulta em português.

#### Lixo fora do tema e rajada de buscas (01/12, sem commit)

- **Assunto da fonte** ([preferencia.py](../core/pesquisa/preferencia.py) `ancoras_do_tema` / `sobre_o_tema`, aplicado no [retriever](../core/pesquisa/retriever.py)). Âncora é um nome FORTE do tema: nome próprio, sigla ou os sinônimos de IA (ia, ai, inteligência artificial, chatgpt, openai, llm…). O resultado é "do tema" quando cita alguma âncora no título, no trecho ou no endereço. Tema sem nome forte fica sem filtro.
  - **Fora do tema não é lido** e vai para `fora_do_tema.jsonl` no diário.
  - **Medido antes de ligar**, refazendo as subconsultas reais de hoje (com o trecho): 28 de 165 resultados ficam fora do tema, e uns 10 deles eram úteis (ludismo, ElastiCache, o depoimento do CEO da Nvidia). Só com título e endereço (o diário não guardava o trecho), seriam 69 de 733.
  - **A 1ª versão errou:** com esse número, só mandava o fora do tema para o fim e completava a cota com ele. É justo quando a busca vem ruim que o lixo domina: no E2E `a559ad4b` ("resumo da Primeira Revolução Industrial, com fontes"), a subconsulta "expansão … para Europa, Estados Unidos e Japão" trouxe 1 resultado do tema e 7 fora, e 4 páginas pornográficas entraram para completar (não citadas, mas lidas pelo redator e listadas na aba). Na régua P2 r2, mais 3. Agora descarta: perder ~1 em 16 resultados úteis custa menos que mandar lixo ao redator.
  - O diário passa a gravar `sobre_o_tema` e `trecho_busca` em cada fonte, e o `trace.md` conta quantas foram descartadas e com quais âncoras.
  - Palavras de pedido ("Quero", "Pesquise"…) não são nome: também saíram dos `nomes_do_tema`.
- **Fila de buscas por pesquisa:** `buscas_em_paralelo` (3) no retriever, inclusive para as buscas `site:` e a descoberta dos sites oficiais. Busca sem nenhum backend de pé tenta de novo uma vez (`buscas_retentativas`, `buscas_retentativa_s`), com a espera fora da fila.
- **Busca que falhou de vez não vira "não achei":** `consultas.jsonl` marca `falhou`. A lacuna diz "A busca “X” não respondeu (serviço de busca fora do ar)", e a entrega ganha o fato.
- **Data `aaaa/mm/dd`** (a da URL) deixou de contar como afirmação numérica: era o "2026" não conferido da régua P3.
- Testes: 15 casos novos em [test_pesquisa_interna.py](../tests/test_pesquisa_interna.py) e [test_pesquisa_conferencia.py](../tests/test_pesquisa_conferencia.py). Suíte: 6980 passed (3 falhas antigas).

Régua P2/P3, 2 rodadas (o Daniel rodou 2 para poupar tokens), ainda com a 1ª versão (completar a cota):

| | P2 r1 | P2 r2 | P3 r1 | P3 r2 |
| --- | --- | --- | --- | --- |
| links no diário | 6/6 | 4/4 | 10/10 | 9/9 |
| P2.c5 / P3.c1 | ❌ brainly, prezi, escreva.ai | ❌ | ✅ 2 itens | ❌ 10 marcadores soltos |

- **P2.c5 não é do filtro:** sem a cota do Google CSE, quem responde é o ddgs, e Brasil Escola e História do Mundo nem apareceram. O E2E `a559ad4b` citou 16 fontes, todas de vestibular. É a decisão pendente de preferir fonte de referência.
- **P3.c1 no R2 é formato do relatório**, não do medidor: 5 notícias como 10 marcadores soltos (data e resumo) sob "Notícias de hoje", sem título por item. O formato de notícias é da F6.
- **Números:** "mais de 20 empresas" contra "21" na fonte é divergência real e aparece certo. O "2026" das datas na URL foi corrigido acima.

#### E2E `a974103b`, decisões e preferência sem exigência (01/12)

**E2E do descarte** (o mesmo prompt de `a559ad4b`; o cérebro escolheu `fontes=academicas`): 61 resultados fora do tema descartados, entre eles dezenas de páginas pornográficas e artigos de física do arXiv vindos da busca científica. A lista de fontes da aba ficou limpa, e o relatório citou usp.br, semanticscholar e periódicos. Dois descartes eram bons (o ludismo da InfoEscola e um blog), que é o custo medido.

**Defeito achado no mesmo E2E:** a subconsulta "impactos da mecanização…" passou dos 90 s em que o plugin do `neo-research` desiste. O plugin repetiu o pedido, a repetição achou as vagas presas pela 1ª chamada e voltou vazia, o relatório saiu sem essa parte, e a 1ª chamada gravou 4 fontes no diário às 18:31:52, depois da conferência das 18:29:35. Agora cada subconsulta tem prazo (`subconsulta_prazo_s` = 80): a leitura que não terminou é abandonada, e, sem nenhuma fonte, a subconsulta conta como busca que não respondeu a tempo, não como "não achei".

**Decisões do Daniel:**
- **P2.c1 vai para 700 palavras**, igual ao teto da curta. O corpus registra a mudança em `mudancas`.
- **Preferência ligada sem exigência** (`preferencia_padrao`), no recorte geral e no escopo web:
  - descoberta do site oficial dos nomes do tema, com 1 busca por nome e no máximo 3 nomes (`preferencia_nomes_max`), 1 vez por pesquisa;
  - 1 busca `site:` por subconsulta: no site do nome que a subconsulta cita, ou revezando entre os sites;
  - passam na frente o site do assunto e as fontes de referência (tier 1 e 2: universidade, governo, periódico, enciclopédia, imprensa de referência), desde que relevantes à subconsulta e do tema.
  - Testado antes: a descoberta acha `kafka.apache.org/documentation` e `rabbitmq.com/docs` em primeiro, e para tema sem site ("revolução") não acha nada e gasta só 1 busca. A busca `site:pt.wikipedia.org` pelo ddgs ficou de fora: para "Kafka RabbitMQ" trouxe *A Metamorfose*, e para "ludismo" o ddgs ignorou o `site:` e devolveu pornografia.
- Na aba, a fonte preferida sem exigência aparece como "referência".

**E2E `ad19c569`** ("Qual a vantagem de usar Kafka no lugar do RabbitMQ?", sem pedir fonte, conversa nova): `web_pesquisa` completa em 122 s. Descobriu `kafka.apache.org` e `rabbitmq.com` (e "apache" sem site, como esperado). 26 das 30 fontes eram preferidas, 15 links citados, todos no diário, **14 oficiais citadas, dos dois projetos**, 9 resultados fora do tema descartados. Números 10/11.

**Régua P1/P2, curta, 1 rodada** (Daniel):
- **P1: 75,5 s, todos os critérios automáticos** (P1.c5 passou, era 0/3). Citou kafka.apache.org e rabbitmq.com junto com dev.to, linkedin e outros.
- **P2.c1** passou (653 palavras, critério de 700). **P2.c5 continua ❌ (11 fontes, 81 s):** brainly, descomplica, slideshare, gauthmath, pickscribe. Sem nome de projeto ("Revolução Industrial" não tem site), a preferência só ajuda se o ddgs trouxer fonte de referência, e ele não trouxe. Ligar a preferência não resolve tema histórico.

**Referência para tema sem site (01/12, sem E2E ainda):** ordenar a busca comum por tier já existia no modo `referencia` e não bastava, porque o ddgs não trazia nenhuma fonte de referência. Agora, sem site oficial achado, há 1 busca a mais por subconsulta com "wikipedia" na consulta, e só ficam os tier 1 e 2 (`[pesquisa] referencia_busca_extra`). Falta E2E e rodar P2 de novo para ver se P2.c5 passa.

**Diários 56ad932d e 80143ad7 (01/12):** (1) a busca "wikipedia" com a frase da subconsulta trazia `Inglaterra`, não o artigo; agora usa os nomes do tema (`preferencia.consulta_de_referencia`). (2) A raiz sozinha ("pet industry" ~ "industrial") deixou a página de vagas da Chewy entrar; com mais de uma âncora a raiz precisa casar duas. (3) **Na sessão f9e11169 o cérebro mandou `fontes=academicas` sem o usuário pedir** (pergunta de história geral): a pesquisa leu arXiv e Semantic Scholar e o modo referência nem rodou. Agora `exigencia_confirmada` só aceita `oficiais`/`academicas` se a MENSAGEM do usuário pede (oficial/documentação; artigo/estudo/científico…); sem mensagem (agenda), vale o que veio. Falta repetir o E2E.

**Diário 7cb3a704 (01/12):** o artigo `en.wikipedia.org/wiki/Industrial_Revolution` foi lido, mas (a) não passou na frente, porque `relevante` ignora os nomes do tema e olha só "causas"/"começou"; e (b) não foi citado, porque o filtro de contexto do GPT Researcher (`CONTEXT_FILTER=keyword`, BM25 com limiar de 0,5 da melhor nota) mede contra subconsultas em português e o texto em inglês pontua quase zero. A busca "<tema> wikipedia" no ddgs é instável (medida na VPS): traz a versão em inglês, `Indústria`, o kernel do Linux ou pornografia, conforme a forma. Consertos: (1) a referência vem da **API de busca da Wikipédia** (`core/pesquisa/wikipedia.py`, `[pesquisa] referencia_wiki = "pt"`): o artigo do tema (nomes com acento, até 2) e o da subconsulta, em ~0,4 s, respeitando o 429 da Wikimedia da composição; (2) no modo referência, fonte tier 1–2 que **cobre o tema inteiro** (duas âncoras, ou a única) passa na frente (`preferencia.cobre_o_tema`); a de um nome só (Franz Kafka, Inglaterra) não; (3) com nome forte no tema, os nomes da subconsulta não ampliam o filtro de tema ("Atos de Navegação" deixou entrar a Bíblia, diário eddb6990).

**E2E 054d0f32 (job 34af77a5, revisão do Codex em `mem_20261201_7nev` / `fai_20261201_xnpz`):** completou em 115 s, citou `pt.wikipedia.org/wiki/Revolução_Industrial` 7 vezes, 14 links no diário, números 19/19. Mas o artigo veio da busca comum (searxng): as 8 chamadas à API da Wikipédia falharam em 1 s ("falhou: None"). Causa: o motor `wikipedia` do ddgs faz `action=opensearch` a cada busca comum (167 de 348 com 429 no log) e gasta a cota da Wikimedia do IP; a 1ª chamada nossa levou 429 e o bloqueio de 60 s derrubou o resto. É também esse motor que traz Wikipédias aleatórias (Bill Gates, História dos EUA). Consertos: cache por consulta (o artigo do tema é 1 chamada por pesquisa), fila de 1, 429 com nova tentativa e bloqueio só pelo Retry-After, motivo da falha no diário; `origem` de cada fonte no `fontes.jsonl`; `preferencia.preferida_aqui`: referência tier 1–2 passa na frente se o título cobre o tema, ou se é relevante e cita 2 nomes do tema (a raiz de "pioneirismo" casava com "Pioneiro" de Bill Gates). Aberto (Daniel): tirar o motor `wikipedia` do ddgs, que afeta toda a busca do Neo.

**E2E 5d9e9a05 (job f9b3a305) e 19af36fb (job 33027c75), 01/12:** a API da Wikipédia respondeu em todas as chamadas (nenhuma falha no diário). `pt.wikipedia.org/wiki/Revolução_Industrial` entrou com origem `wikipedia (API)`, preferida, e foi a fonte **mais citada** nos dois relatórios (21 e 14 citações). Também foram citados SciELO, `gmarx.fflch.usp.br` e `Revolução_Agrícola_Britânica`. Os dois levaram ~103 s (completa), com links 100% no diário e números 19/19 e 11/13. Como a API não falhou, o motor `wikipedia` do ddgs ficou. Sobrou isto: a busca da subconsulta na API trazia artigos tangenciais (Idade Moderna, América Anglo-Saxônica, Absolutismo), que eram lidos antes da busca comum. Agora da API só fica o que passa na frente, e o `relevante` ignora as variações dos nomes do tema ("industrialização" ~ "Industrial"). Sites de vestibular continuam como o resto das fontes.

**P2.c5 e o lixo de lição/cursinho (02/12, em prod, sem commit).** Régua P2 curta, 1 rodada: a Wikipédia (API) entrou, mas cercada de brainly, gauthmath, slideshare e sites de vestibular. Duas decisões do Daniel: (1) `wikipedia.org` entra na lista de hosts do P2.c5 (registrado em `mudancas` do corpus; enciclopédia é tier 2 do plano); (2) site de lição pronta, slide de aluno e cursinho não são lidos. Medido em 84 pesquisas reais (1091 fontes) antes de listar. `[pesquisa] ruido_hosts` + `ruido_liberado_por` (enem, vestibular, cursinho…: pedido que quer esse tipo de site desliga o filtro); isentos o cadastro e o site oficial do tema; vai para `fora_do_tema.jsonl` com `motivo`. 3 testes novos. Resultado: P2 96,5 s, **P2.c5 passou**, links 11/11, números 1,0, brainly e cia. fora. **Limite conhecido:** o filtro por lista pega a classe conhecida, não a cauda: a rodada seguinte trouxe aprovatotal, planejamentosdeaula e blogspot de aluno, que a lista não cobre. Cobrir a cauda pede critério estrutural (ex.: tema sem site próprio + há referência tier 1–2 → só leem-se tier 1–2 e as que cobrem o tema), a decidir.

**Critério estrutural (02/12, em prod, sem commit).** `preferencia.so_referencia`, ligado por `[pesquisa] referencia_estrita`: só age em tema SEM site oficial achado e quando a subconsulta tem ao menos um candidato de referência (tier 1–2 ou `_preferida`); então lê a referência e as páginas que cobrem o tema inteiro no título/endereço, e o resto vai para `fora_do_tema.jsonl` (`motivo: fora da referência`). Sem nenhuma referência entre os candidatos, não filtra (nada a preferir). 2 testes novos; 431 passed. **Medido (VPS, P2 curta, 2 rodadas):** P2.c5 passou nas duas (93,5 s e 78,4 s; links 100%; números 1,0 e 0,94); P1 (com site oficial) 63,3 s, todos os critérios, sem mudança. **Efeito pequeno:** o filtro descartou só 1 a 3 resultados por pesquisa. A cauda ainda aparece (blogspot de aluno, planejamentosdeaula, aprovatotal) porque a maioria das subconsultas não traz NENHUMA referência: sem o Google CSE, o ddgs devolve blog. Onde não há referência entre os candidatos, o critério não tem o que preferir. O ganho real depende de a busca trazer referência (CSE de volta, ou busca dirigida a periódico/enciclopédia).

Falta para fechar:
- P2.c5: tema sem site próprio depende de a busca trazer fonte de referência. Opções: prioridade por tier também no ranking da busca comum, ou voltar o Google CSE (cota esgotada hoje). Decisão do Daniel.
- Rodar a régua inteira (4 pedidos × 3 rodadas) de novo quando o CSE voltar, para fechar o portão da F5.
- Critérios manuais da régua (P1.c1, P2.c4, P3.c2–c4, P4.c3), lidos e anotados em [pesquisa-web-regua.md](pesquisa-web-regua.md).
- Régua de roteamento agora sem conta piloto; as pesquisas antigas abrindo no painel.

### F6 (01/12)

Entregue:
- **Notícias não passam mais pelo GPT Researcher.** `recorte=noticias` abre o mesmo `agent_job(kind=research, motor=gptr)`, mas o [runner](../core/jobs/runner_pesquisa.py) desvia para `_run_noticias`: coleta, leitura, redator e relatório, tudo no `neo-core`, sem POST no `neo-research`. O ramo de notícias do `prompt_relatorio` saiu (duas verdades sobre a janela).
- **Janela do dia** ([noticias.py](../core/pesquisa/noticias.py) `janela_do_dia`): do início do dia, no fuso do usuário, até a hora do pedido, gravada em `spec_json.janela` pela tool. Às 00:10 são 10 minutos: "hoje" é hoje, e ontem às 23:50 fica fora. **Consequência a olhar no E2E:** logo depois da meia-noite a lista sai curta e `parcial`, dita como fato.
- **Data só do feed ou da busca**, gravada no diário (`publicado_em`). Item sem data, de antes da janela ou de fonte do cadastro que não é do tema fica fora. Tolerância de 5 minutos para relógio de feed adiantado.
- **Cadastro:** `coletar_fonte` em cada fonte ativa (até `noticias_fontes_max`, `noticias_por_fonte` manchetes cada), sem busca aberta. Categoria do cadastro igual ao tema ("IA") vale a categoria inteira; senão o título, o resumo ou o endereço citam um nome do tema (`preferencia.sobre_o_tema`). `fontes_e_web` soma a busca de notícias, com o cadastro na frente. Fonte que não respondeu é dita na entrega, não vira "não houve notícia".
- **Redator:** UMA chamada (`pesquisa_redator`), JSON `{"itens":[{"n","titulo","frase"}]}` por número de fonte. O código descarta número inexistente, repetido ou sem título, e monta o Markdown com link, host e data do **diário**. Redator fora do ar: a lista sai com o título de cada fonte, dito. Poucos itens (`< noticias_itens_max`) ou nenhum: `parcial`, dito, e sem item o relatório diz "Não encontrei…".
- **Reatamento:** `coleta.jsonl` marca a coleta pronta; um reload depois dela reata no redator, sem reler páginas nem duplicar o diário. Antes dela, recomeça.
- **D3:** descrições das duas tools separadas: `noticias_resumo` só para as categorias do resumo; `web_pesquisa` com `recorte=noticias` para outro tema ou "pesquise notícias de…".
- **Régua:** o `gptr` com recorte de notícias volta o job para a fila e deixa o runner do `neo-core` vivo rodá-lo (LLM, busca e cadastro de verdade); a régua espera o desfecho e confere pelo diário.
- Constantes novas em `[pesquisa]`: `noticias_itens_max` (5), `noticias_por_fonte`, `noticias_fontes_max`, `noticias_leituras_max`, `noticias_coleta_paralela`, `noticias_trecho_chars`, `noticias_redacao_tokens`, `noticias_redacao_prazo_s`.

Limites conhecidos:
- Fonte do cadastro que só entra pelo Google News (Tecnoblog, Pleno.News) devolve URL de `news.google.com`: a matéria é lida por essa URL e o host não é o do cadastro (afeta o P4.c2 da régua).
- A frase do redator não passa pela conferência de números (a frase não leva link na mesma linha); o resto vem do diário.
- Redator escolhe entre no máximo `noticias_leituras_max` páginas lidas, pela ordem cadastro → mais novas.

Aceite que falta: E2E do Daniel com os dois prompts da F6 e a régua P3/P4.

### F9 (01/12)

Entregue:
- **Categorias `images`, `videos` e `music`** no `web_search` (enum da tool, `VALID_CATEGORY`). O SearXNG atende as três; o `ddgs` cobre imagens e vídeos como fallback e **não tem música** (`categorias` do backend), então música sem SearXNG volta `all_backends_failed`, não resultado de outra categoria.
- **Campos de mídia** só quando o motor os dá: `thumbnail`, `duration` (`3:25`), `author`, `media_url` (o arquivo direto, distinto da página em `url`).
- **[motores.py](../modules/web_search/motores.py):** ordem por categoria (`[web] ordem_imagens|videos|musica`, junto da `ordem_noticias`) e o par `conteudo×natureza` (`música×descoberta`), gravado no log e no campo `categoria` do resultado de mídia.
- **[formato.py](../modules/web_search/formato.py):** `Range` de 512 bytes (SSRF por salto, 3 redirects), Content-Type e magic bytes (mp3, ogg, flac, wav, mp4/m4a, webm, png, jpeg, gif, webp; svg pelo tipo). Cada resultado sai com `formato_conferido` = mime detectado ou `não conferido`. Link de arquivo que serve HTML, ou cujo tipo não é o da categoria, **sai da lista** e vai para `formato_recusados`. Só confere o que aponta para arquivo (extensão ou `media_url`), até `formato_confere_max` (6); página do YouTube/SoundCloud fica `não conferido`.
- Constantes novas em `[web]`: `ordem_imagens`, `ordem_videos`, `ordem_musica`, `formato_confere_max`, `formato_prazo_s`, `formato_bytes`, `midia_coleta` e `formato_por_host` (as duas últimas vieram do E2E).

Medido na VPS (cadeia, `saude_busca.py cadeia --categorias images,videos,music`): 5/5 em cada, todas pelo SearXNG, sem fallback. Amostra "kafka logo": jpeg, png e 3 svg conferidos, 1 `não conferido` (IIIF sem extensão). "aula python": 6 vídeos com duração.

Defeito achado e corrigido na medida: SVG de verdade era recusado como "página" (começa com `<`); a regra do SVG agora vem antes.

Limites conhecidos:
- "Hino da Espanha em MP3" volta só páginas do SoundCloud (`não conferido`): o Neo diz que achou a gravação, mas não que o arquivo MP3 está acessível. Arquivo direto de música vem do Internet Archive/Freesound, que são da F10.
- O `ddgs` não dá `media_url` nem duração em todos os vídeos.

E2E (01/12, desktop, conversa nova):
- **`2fb3c833`, vídeos de Kafka: ok.** Uma busca `videos` + `month`, 10 s. Três tutoriais certos, com duração e autor; o "há 2–3 semanas" veio do snippet do Bing, não foi inventado. Dois defeitos: (a) "até onde procurei" saiu genérico ("YouTube e outras plataformas"), porque o resultado não dizia os catálogos; (b) o modelo trocou "neste mês" por "novembro", porque `month` é uma janela móvel de 30 dias e nada dizia isso.
- **`365dd42c`, hino da Espanha em MP3: falhou.**
  - A busca `music` voltou só YouTube.
  - O cérebro baixou com yt-dlp no Mac e levou 403 (yt-dlp de 06/2026).
  - Seguiram 6 buscas `general`: a cota do Google CSE tinha acabado ("too many requests") e o `ddgs` devolveu lixo (sites adultos para "Wikimedia Commons").
  - **A resposta final é falsa:** "Achei no Wikimedia Commons, mas deu 403". Nenhum arquivo do Commons apareceu, e o 403 era do YouTube.

Mecanismos e consertos (todos com teste):
1. **Corte antes de saber o que é arquivo.** O SearXNG `music` traz o `wikicommons.audio` (com `audio_src`, o .ogg direto) **no fim**, atrás de YouTube, SoundCloud e Mixcloud, e o corte em `n=5` jogava fora justo o arquivo. Agora a mídia coleta `[web] midia_coleta` (20), confere e **ordena antes de cortar**: arquivo conferido, depois arquivo não conferido, depois página.
2. **"Até onde procurei" vem do código.** O resultado de mídia traz:
   - `procurado_em` (`responderam` e `fora`, estes da `unresponsive_engines` do SearXNG via `Resultados.fora`);
   - `periodo` ("últimos 30 dias (janela móvel, não o mês do calendário)");
   - `arquivos_conferidos`;
   - uma `note` que distingue arquivo conferido, arquivo que não deu para conferir ("não está provado") e página de player ("não diga que achou o arquivo").
3. **Dois User-Agents da Wikimedia.** A composição usava `NEO_WIKIMEDIA_CONTACT`; o `web_fetch` e a conferência, não. Agora há um só (`fetch.wikimedia_user_agent`), que a composição também usa. **`NEO_WIKIMEDIA_CONTACT` está vazio no `.env`:** o `upload.wikimedia.org` responde 429 ao IP da VPS ("contact noc@wikimedia.org"). Na medida, um UA com contato recebeu 206 + `OggS` no mesmo minuto em que o atual recebia 429. Sem o contato, o arquivo do Commons sai "não conferido (arquivo; HTTP 429)". Com ele, só o dono preenche (D4).
   - Rajada por host limitada a `[web] formato_por_host` (2); o resto sai "não conferido (arquivo; além do limite de conferência)", nunca "página".
4. **`genius` fora do ar** ("Suspended: access denied" em toda consulta) fazia todo vazio de música virar `all_backends_failed` (regra da F0: vazio com motor fora é falha). Ele foi desligado no `docker/searxng/settings.yml` do repo e **aplicado na VPS em 02/12** (o arquivo de lá é do usuário `searxng`, fora do alcance do Mutagen: escrito por `docker exec -i`, `secret_key` da VPS mantido, backup `settings.yml.bak-20261202`, restart do `neo-searxng`). Sonda `motores --categorias music`: 3/3, nenhum motor fora; `cadeia` music 5/5 pelo SearXNG.

Fora da F9 (registrados no Zion): resposta final que atribui a falha à fonte errada (plano da resposta final confiável); `ddgs` devolvendo lixo quando a cota do CSE acaba; yt-dlp do Mac desatualizado.

**E2E `57c8cd12` (01/12, reteste do MP3): travou.**
- Quatro buscas `music` trouxeram só páginas de player.
- O `neo_video_candidatos` perguntou "qual destes?".
- Depois do "B", o `neo_bash_background` com yt-dlp do YouTube morreu em 3 s no bot-check. Como o `then` só continua em sucesso, a tarefa acabou calada (`fai_20261201_pfar`).
- O Daniel: "se não achou o mp3 direto, deveria caminhar para o sandbox e já gerar o mp3; meu medo é travar a tarefa toda por uma bobagem".

Conserto (fora do escopo original da F9; adianta o conector de áudio da F10): a tool **`neo_audio_obter`** ([audio-obter.md](audio-obter.md)).
- Procura no Commons, no Internet Archive e no SoundCloud, as fontes que respondem à VPS. O YouTube fica de fora.
- Escolhe pela nota, sem perguntar, baixa no sandbox, converte com o ffmpeg e confere com o ffprobe.
- Se o download falha, tenta o próximo.
- Na VPS: 4/4 pedidos com arquivo real em 11–28 s (Marcha Real do Commons, domínio público).
- Trava nova: yt-dlp do YouTube no sandbox (`neo_bash` e `neo_bash_background`) não roda na 1ª vez; áudio vai para a `neo_audio_obter` e vídeo para a máquina do Daniel.

Aceite que falta: reteste do MP3 pelo chat. Esperado: o "Marcha Real (1915)" do Commons conferido como `audio/ogg`, baixado no sandbox, convertido para MP3 e entregue.


### F10 (02/12), Openverse e dados oficiais: implementados, flags DESLIGADAS

Entregue (em `core/conectores/`, sem sandbox, HTTP direto às APIs públicas):
- **`neo_imagem_licenciada`** (Openverse): licença com rótulo (`CC BY-SA 4.0`), o que ela exige (crédito, não comercial, mesma licença), autor, página de origem e uma linha de `atribuicao` montada em código. Filtro `uso` (comercial/modificar). O link do arquivo é conferido por Range + magic bytes (`formato.conferir`, o mesmo da F9): o que serve página sai da lista; o que não deu para conferir fica marcado e vai depois.
- **`neo_dado_oficial`** (BCB SGS + IBGE SIDRA): séries `ipca`, `ipca_12m`, `inpc`, `igpm`, `selic_meta`, `dolar_ptax`. O modelo só escolhe a chave; o código monta a consulta. Devolve período, valor, texto com unidade em pt-BR (`0,09% no mês`) e fonte com link. IPCA e INPC consultam as DUAS fontes e comparam período a período: `conferido`, `divergente` (saem os dois números, sem escolher) ou `uma_fonte`. Período ainda não publicado devolve o último publicado e manda não estimar; API fora do ar manda não inventar o número.
- Flags `[pesquisa.conectores] openverse` e `dados_oficiais`, mais `prazo_s`, `openverse_itens`, `openverse_conferir_max`, `conferir_prazo_s`, `dados_pontos_max`. Classificadas no `risk.py` (`_F`). Registradas em `api/main.py`; o cérebro só vê a tool com a flag ligada (`_agent_action_tools`).

Medido:
- IPCA de out/2025 = **0,09%** no SGS 433 e no SIDRA 1737/63; IPCA 12m = 4,68% nos dois (SGS 13522 e SIDRA 2265); INPC = 0,03% (SGS 188 e SIDRA 1736/44). Período futuro: SGS dá 404 e SIDRA dá só o cabeçalho; os dois viram "não publicado".
- Da VPS: Openverse 200 em 0,56 s, BCB 200 em 0,92 s, IBGE 200 em 0,27 s.
- 35 testes (`tests/test_conectores.py`), `tests/authority` e `tests/test_ajustes.py` passando. O `test_ajustes` já estava quebrado por 3 chaves do F5 (`referencia_estrita`, `ruido_hosts`, `ruido_liberado_por`) que não estavam no `neo.toml`; documentadas.

Linha de base (02/12, flags ainda DESLIGADAS, as tools não estavam na mesa):
- **`9de5d4ee`, IPCA de out/2025:** 3 `web_search`, 21 s. Respondeu 0,09% com o release do IBGE: certo, mas pela busca (o 2º resultado trouxe a tabela do Brasileirão).
- **`d3b95759`, foto de gato com licença comercial:** 9 chamadas (`web_search` images, Unsplash 401 no `web_fetch`), 51 s. Recusou honestamente, sem entregar imagem nem atribuição.

Flags ligadas em 02/12 às 14:13 UTC; o neo-core recarregou o `neo.toml` sem erro.

E2E com as flags ligadas (02/12, desktop, conversas novas; 84 tools na mesa contra 82):
- **`26f0273c`, IPCA de out/2025: ok.** Uma chamada `neo_dado_oficial(serie=ipca, periodo=2025-10)`, sem `web_search`. Resposta: "0,09% no mês", fonte BCB (SGS 433) e IBGE (SIDRA 1737/63), conferido nas duas. Levou 10,5 s, contra 21 s e 3 buscas na linha de base.
- **`d1b37891`, foto de gato para uso comercial: ok.** Uma chamada `neo_imagem_licenciada(consulta=cat, uso=comercial)`: 240 no catálogo, 5 devolvidas, as 5 `image/jpeg` conferidas e CC BY 2.0. Entregou "Cat Fish 2", de admiller, com a imagem no chat, "exige crédito ao autor" e a linha de atribuição da tool, sem mudar nada. A imagem é um gato olhando um aquário (conferida pela miniatura); o título engana, a foto não. Levou 11,2 s, contra 51 s e nenhuma imagem na linha de base.

Commit `44060f7`. Limite do Openverse: API anônima, ~200 pedidos/dia; 429 vira erro claro.

### F10 (02/12), conector de código: implementado, flag DESLIGADA

Duas tools (`core/conectores/codigo.py` + `codigo_tool.py`), flag `[pesquisa.conectores] codigo`:
- **`neo_codigo_trecho`**:
  - Repositório oficial pelo PyPI (`project_urls`) ou npm (`repository`), ou pelo nome dado.
  - A API do GitHub diz se é fork (`fork`/`source`), e aí o trecho sai do **oficial**; `usar_fork` só quando ele pedir o fork.
  - A versão vira candidatos de tag (`0.115.0`, `v…`, `pacote-…`, `pacote@…`), conferidos no `git ls-remote`. Versão que não existe devolve as tags vizinhas e não clona; nunca cai na branch padrão calada.
  - Clone raso da referência no sandbox (`init` + `fetch --depth 1`, o mesmo para tag, branch e SHA). A definição sai do `git grep -E`, porque o sandbox não tem `rg` e o ERE não tem `\b`.
  - Ordem em código: produção antes de teste, doc e exemplo; importação por último; o arquivo da classe pedida (`APIRouter.include_router`) primeiro.
  - Fim do bloco por um leitor de caracteres com estado de string e comentário entre linhas.
  - Permalink pelo SHA.
- **`neo_codigo_versoes`**: releases do oficial (API ou `releases.atom`) e o registro do pacote, com estável e prévia separadas (flag `prerelease` ou sufixo) e divergência entre os dois apontada.

Defeitos achados na medida e corrigidos como classe:
1. **Docstring com URL com `#`.** Contar parênteses com regex por linha tratava o `#` como comentário. O `def Depends` de 58 linhas saía "cortado em 80". Agora há um leitor com estado.
2. **Versão atual escolhida por data truncada no dia.** A 0.164.0 e a 0.165.0 saíram no mesmo dia e geravam divergência falsa. E um patch da linha antiga publicado depois (RabbitMQ 4.3.x) ganharia da 4.4. Agora vale a **maior versão** (`packaging.Version`).
3. **Importação contada como definição.** No Express 4.21.0, `var Router = require('./router')` era a definição. Agora a importação é rebaixada e o `require` relativo é seguido até o `module.exports` (`lib/router/index.js:43-61`).
4. **`--filter=blob:limit` não poupava nada:** com checkout completo, 0 blobs faltando. Trocado por limite de tamanho do repositório (`codigo_repo_grande_mb`). Acima dele, só com `caminho`, num clone esparso daquela pasta.

Medido contra o GitHub, do Mac:
- FastAPI `Depends` na 0.115.0: `fastapi/params.py:760-770` (classe) e `fastapi/param_functions.py:2220-2277` (função), SHA `40e33e4`, 13 s com clone frio.
- `yezz123/fastapi`: avisa que é fork e lê `fastapi/fastapi`.
- 0.999.0: tags vizinhas e a última do PyPI.

No sandbox de produção: git 2.39, Python 3.12, `/workspace` gravável; `git ls-remote` no GitHub passa pelo proxy.

Testes: 59 em `tests/test_conectores_codigo.py`. Os scripts do sandbox rodam de verdade contra um repositório git local, com a definição numa tag e fora da seguinte, e a busca de código respondendo 503. Os aceites "fork contra oficial", "símbolo numa tag que não é a branch padrão" e "busca de código indisponível" estão cobertos.

Linha de base (flag desligada): `741c5f61` deu o link de `Depends` com linhas erradas (`L222-L242`, o certo é `L2220-L2277`) e o nome da tag; `c4ab0b40` acertou a 4.4.1 mas disse "não consegui confirmar uma prévia". Cada um fez 5 ou mais `web_search` (~mais de 30 s).

Flag `codigo` ligada em 02/12 às 15:09 UTC (86 tools na mesa).

E2E com a flag ligada:
- **`3bfbdbad`, `Depends` na 0.115.0: ok.** Uma chamada `neo_codigo_trecho(fastapi, 0.115.0)`, 21 s. Os dois pontos (`params.py` 760-770 e `param_functions.py` 2220-2277), com permalink no SHA `40e33e4`.
- **`ddc37682`, versão atual do RabbitMQ: ok.** Uma chamada `neo_codigo_versoes`, 10,6 s: "v4.4.1, 16/11/2026, nenhuma prévia mais nova", com link da release. O modelo passou `ecossistema=pypi` por engano, mas deu o `repo`, que vence.

F10 fechada na parte de conectores (Openverse, dados oficiais, código).
