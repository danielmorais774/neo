# O agente só recebe caminhos que alcança, e não esquece o que já fez — plano

> Status (28/11/2026): **S0 feita; F1, F2, F4 e a parte do Zion da F3 EM PROD (sem commit)**; C1b,
> C3 genérica, F5 e E2E a fazer (§9). D1 seguiu a recomendação; D2 não se aplica (nada vai a
> disco); D3 = enforce direto para file://; D4 e D5 (§6) esperando o Daniel.
> Nasce da sessão `ff2477c3` (e da tentativa anterior, `274353e9`, apagada por ele): "me explica os
> pontos 4.2 e 4.4 do último plano que fiz, olha no zion". O conserto **não** é sobre o Zion. São
> seis defeitos de forma, e cada um já mordeu ou vai morder em outro lugar (§2, coluna "onde mais").
> Conversa com: `saida-grande-plan.md` (C3 estende o C4 dele), `descoberta-de-ferramentas-plan.md`
> (o campo `instead:` da F1 é o que a C4 usa), `zion-integracao-plan.md` (o adaptador).
> Convenção: identificadores em inglês; texto e interface em português.

## 1. O que aconteceu, medido

O texto do plano **estava no Zion**, na VPS, o tempo todo: `record_get(id, full=true)` devolve os
21.500 caracteres. O Neo não chegou lá nas duas tentativas.

| Tentativa | Modelo do agente | O que fez | Onde parou |
|---|---|---|---|
| `274353e9` (01:36, 13 s, 11 tools) | deepseek-v4.1-flash | `zion_search(kinds=["pln"])` → vazio; foi ao PKS | "o plano é o *caso Banco Master*, me passa a pasta" (plano errado, de outra fonte) |
| `ff2477c3` (01:37, 110 s, ~25 idas ao modelo) | minimax-m3.1-flash | achou `pln_20261128_25a9`, viu `body: ''` + "read that file" | abriu um job no navegador headless para ler `file:///Users/usuario/...` |

Dentro do turno `ff2477c3` o agente rodou **três vezes do zero** (app.log, linhas 2132206–2132427):

1. **Rodada A** (7 idas): `zion_search` ×4, `zion_get` do plano e da sessão, `browser_local_task` (cria o job
   `db4720ce`), `job_status`. O `job_status` repetido dispara `generic_repeat` (teto: 2 chamadas iguais).
2. **Rodada B** recomeça com **só** `[system, pedido, "ATENÇÃO: repetindo"]`, sem nenhum resultado da A.
   Sem lembrança do plano já achado, vai atrás do "Plano de análise do caso banco master" que o bloco
   do PKS tinha injetado pela palavra "plano": `search_pks`, `zion_search` ×10 sobre Banco Master,
   até o `circuit_breaker`.
3. **Rodada C** recomeça com `[system, pedido, hint 1, "Finalize imediatamente"]` e
   **`tool_choice=required`** (o forçamento volta porque os passos zeraram). Refaz `zion_overview`/
   `zion_get`/`zion_search` e chama `browser_local_task` **de novo**, com outra redação. O executor viu
   um job vivo e entregou a chamada como recado: o job recebeu a mensagem original do turno como
   "o Daniel respondeu pelo chat: «me explica os pontos…» — siga o que ele disse".

O job, enquanto isso: `navigate file://` → **recusado no driver** ("só navego para http(s)") → perguntou ao
Daniel (popup `awaits_owner`) "qual é o endereço do Zion?" → recebeu o recado falso → tentou
`https://zion` (DNS) → perguntou de novo. Cancelado à mão às 01:47.

A resposta final prometeu: "quando a tarefa voltar eu te entrego". A tarefa nunca ia voltar.

## 2. Os defeitos (de forma, não do caso)

| # | Defeito | Onde está | Onde mais morde |
|---|---|---|---|
| **A** | **Recuperação de laço com amnésia.** Laço detectado → o outer loop recomeça o `_inner_loop` com `passos = []`; o hint entra num contexto vazio; a 2ª detecção força tool de novo | `core/agent/agent_executor.py:182` (passos por tentativa), `:215-235` (`continue`), `:476` (`forcando` volta a valer) | Todo turno SERVER_TOOL e todo agente que usa o `AgentExecutor`. 11 recomeços no app.log desde 01/06 (10 `generic_repeat`, 1 `circuit_breaker`), 2 só neste turno. Cada recomeço pode **repetir efeito** (job, e-mail) |
| **B** | **Ponteiro inexecutável.** O resultado diz o próximo passo na língua de outro cliente: `next: memory_search(sort=recent)`, `omitted.body.call: record_get(full=true)`, "read that file". O Neo não tem `sort` nem `full`, e "o arquivo" está no Mac | `core/zion/tools.py:173-177` (`zion_get` só passa `id`), `:111-113` (a descrição repete "o corpo fica no arquivo"), `:157-172` (sem `sort`/`since`) | Qualquer adaptador de sistema externo que devolve dicas: Zion hoje; o MCP dos bots, o service gateway e o `claude_task` amanhã. E todo resultado com caminho absoluto de outra máquina (`source_path`, `repos[].path`) |
| **C** | **Resultado grande cortado sem forma.** Mesmo com `full=true`, os 21,5 KB passariam do `max_chars = 6000` e o `caber()` cortaria no começo: o §4.2 está na linha 101, o §4.4 na 132 | `core/zion/tools.py:181-199` | É o C4 do `saida-grande-plan.md` que ficou para depois: `web_fetch`, corpo de e-mail, `deep_read`, `record_get` de sessão longa |
| **D** | **Ferramenta fora do alcance só recusa depois do efeito.** `browser_local_task` aceitou uma tarefa `file://`: o job nasceu, notificou, perguntou ao Daniel. A recusa veio só no 1º passo do driver | `core/browser_local/driver.py` (recusa no passo), `core/jobs/executor.py` (cria sem conferir) | Qualquer tool com alvo: navegador com `file://`/`localhost`, `run_command` citando `/workspace` (já no prompt do classificador como regra em texto), `web_fetch` de caminho local |
| **E** | **Filtro inválido vira "não existe".** `kinds=["pln"]` (o classificador copiou o prefixo do id) devolve `results: []` e "no word matched"; o modelo concluiu que não havia plano. O próprio Zion ecoa `kinds: ["pln"]` no `next` | `core/zion/tools.py:165-171` (repassa sem validar); `memory_search` do Zion aceita kind desconhecido | Todo parâmetro enumerado: `kinds`/`status` do Zion, domínio do HA (o `entity_id` inventado que deu "falso sucesso"), `destination`, `sort` |
| **F** | **Recado do próprio turno vira resposta do Daniel.** A chamada repetida do cérebro (efeito de A) foi entregue ao job vivo com `self.user_message`, que é a mensagem que **criou** o job | `core/jobs/executor.py:1647-1664` (`_recado_para_tarefa_viva(self.user_message, …)`) | Toda tarefa que conversa (`conversa.py`): qualquer repetição no mesmo turno responde a pergunta do job com o pedido original |

**Contribuinte, não defeito:** "último" pede ordem por data, e nada ordena (`zion_search` não tem
`sort`). Sem isso o modelo cai em casamento de palavra, e o bloco do PKS (injetado por
`knowledge_keywords: ["plano", …]`) oferece "Plano de treino" e "Plano de análise do caso…" como
candidatos. Com a B (o `sort` exposto), o `next` do Zion já resolve isso; o peso do PKS fica para
medir (D5).

## 3. Proposta (camadas, todas em código)

### C1. Laço detectado: seguir com o que já tem (`AgentExecutor`) — conserta A

- O hint de recuperação entra **no contexto atual** (`context_mgr`), com os passos e resultados que
  já existem. O `_inner_loop` não recomeça; o detector registra que já avisou.
- 2ª detecção (qualquer tipo) ou `circuit_breaker` → **rodada de fechamento**: uma ida ao modelo
  **sem tools** (`tools=None`, sem `tool_choice`), com uma nota em código do que rodou no turno e
  dos efeitos abertos ("job `db4720ce` criado, rodando"). O texto dela é a resposta final.
- `force_tool_first` vale só enquanto **o turno** não tiver nenhum passo (hoje: enquanto a
  *tentativa* não tiver). Nunca `required` depois do primeiro passo.
- Falha devolve os `passos` acumulados, não `steps=[]` (hoje `:226` joga fora o que a nota técnica do
  turno seguinte precisaria).
- **Efeito não se repete no mesmo turno:** tool que abre job (`browser_local_task`, `browser_task`,
  `claude_task`, `neo_bash_background`, `deep_research`), chamada de novo no mesmo turno, recebe o
  resultado da primeira ("já abri o job X neste turno: `job_status`/`job_falar`") e não executa.
  Lista pela classe de risco que já existe em `core/authority/risk.py`, não por nome solto.

Rollback: `[agent] loop_recovery = "continue" | "restart"` (o comportamento de hoje).

### C2. Resultado de tool na língua do Neo (adaptador) — conserta B e E

Uma camada pura `core/tool_results/ponteiros.py`, que cada adaptador registra com um mapa:

```python
ZION_PONTEIROS = Mapa(
    tools={"memory_search": "zion_search", "record_get": "zion_get",
           "context_get": "zion_overview", "domain_list": "zion_overview"},
    sem_equivalente={"record_related"},          # a dica sai, com o motivo
)
```

- Toda dica estruturada (`next[]`, `omitted.*.call`) é reescrita para a tool do Neo. Dica cujo argumento
  a tool do Neo não aceita **é bug de contrato** e falha num teste (abaixo), não no turno.
- Para a dica do Zion caber: `zion_search` ganha `sort` (`relevance|recent`), `since`, `status`,
  `limit`; `zion_get` ganha `full` e `checkpoints`. É o espelho da API de leitura do Zion, não um
  subconjunto escolhido a dedo.
- **Caminho de outra máquina é anotado, não repassado cru.** `shared/alcance.py` classifica um caminho
  absoluto pelo lugar (`home_dir` do metadata → Mac dele; `/workspace` → sandbox; `file_id` →
  catálogo) e diz como se chega lá **deste trilho**. No Zion: "read that file" de plano copiado vira
  "o Zion guarda a cópia: `zion_get(id, full=true)`" (a cópia que alcança ganha do original que não
  alcança).
- A descrição do `zion_get` perde o "o corpo fica no arquivo" e ganha "`full=true` traz o corpo".
- **Enum validado antes de executar (genérico, no `ToolExecutor`):** `ToolParameter` ganha `enum` e
  `aliases`. `pln→plan`, `mem→memory`, `fai→failure`, `tsk→task`, `ses→session`; valor
  desconhecido volta como erro com a lista válida, nunca como resultado vazio.
- **Teste de contrato:** um fixture com o `tools/list` real do `neo-zion` e respostas gravadas
  (`next`, `omitted`) — todo ponteiro precisa virar uma chamada válida do Neo. Quando o Zion ganhar
  argumento novo numa dica, o teste quebra no Mac, não no chat.

**No Zion (repo `zion-memory-mcp`, commit à parte):** `memory_search` recusa kind desconhecido com a
lista, e o `next` para de ecoar o filtro que causou o vazio.

### C3. Documento grande: a forma e o pedaço — conserta C (é o C4 do `saida-grande-plan.md`)

- Resultado de tool do servidor acima do teto vai para o mesmo armazém do `neo_bash`
  (`/workspace/.outputs`, faxina em `[faxina] outputs_horas`), em vez de cortado pelo `caber()`.
- Tipo novo na prévia: **markdown** → o sumário: títulos com o número e o intervalo de linhas
  (`§4.2 O que a filha recebe do pai — linhas 101–112`), mais exemplos prontos.
- `output_query` ganha `secao="4.2"`: devolve do título até o próximo título do mesmo nível.
- Neste caso: `zion_get(full=true)` → 21,5 KB guardados → sumário de ~1,5 KB →
  `output_query(secao="4.2")` + `(secao="4.4")` → ~2 KB. O mesmo vale para corpo de e-mail, página
  do `web_fetch`, `.md` do workspace.
- Sandbox fora do ar → cai no corte de hoje, com o aviso (nunca derruba o turno).

### C4. Alcance declarado, recusado antes do efeito — conserta D

- `ToolSchema` ganha `alcance` (o que ela abre: `browser_*` → `http`, `https`) e usa o `instead:` da
  F1 da descoberta de ferramentas ("arquivo do disco dele → `read_user_file`").
- **Pré-voo** num lugar só, no `ToolExecutor`, antes do executor criar job: confere o **esquema dos
  campos de alvo** (`start_url`, `url`) e `file://` em qualquer campo. Fora do alcance → erro sem job,
  sem notificação, com o `instead`.
- ⚠️ **Só alvo, nunca destino.** "baixa e salva em ~/Downloads" cita caminho local e é legítimo (regra
  do classificador: quem decide é a ORIGEM). Caminho solto no texto da tarefa não conta; só esquema
  de URL.
- Se a tool certa não existe neste trilho (o SERVER_TOOL não tem as client tools), o handler do
  SERVER_TOOL reentra no cognitivo (`_reenter_cognitive`, que já existe) com a nota. A medir na S0.
- Neste caso a C2 já evita ir ao Mac; a C4 é a rede para quando o conteúdo só existe lá.

Rollback/observação: `[alcance] preflight_mode = "shadow" | "enforce" | "off"`.

### C5. Recado só depois da pergunta — conserta F

- Em `core/jobs/executor.py:1647`: job vivo **criado neste mesmo turno** → devolve "é esta" (reuso) sem
  recado. Só mensagem do Daniel **posterior** à criação do job vira recado "pelo chat".
- No driver, o rótulo distingue "o Daniel escreveu" de "o Neo repassou": a pergunta pendente só é
  respondida pelo Daniel.

## 4. Constantes (`neo.toml`)

| Seção | Chave | Padrão | Para quê |
|---|---|---|---|
| `[agent]` | `loop_recovery` | `"continue"` | `"restart"` = rollback para o de hoje |
| `[agent]` | `fechamento_sem_tools` | `true` | rodada final sem tools depois do 2º laço |
| `[alcance]` | `preflight_mode` | `"shadow"` | `enforce` depois de uma semana limpa |
| `[tool_output]` | `secao_max_chars` | `8000` | teto de uma seção no `output_query(secao=)` |
| `[tool_output]` | `sumario_max_titulos` | `60` | títulos no sumário do markdown |
| `[zion]` | `max_chars` | `6000` (fica) | vira o orçamento da prévia, não o corte |

## 5. Fases

| Fase | O quê | Prova |
|---|---|---|
| **S0 Medir** (só leitura, sem cópia na VPS) | Os 11 recomeços desde 01/06: quantos repetiram efeito e quantos perderam o achado. Quantos resultados o `caber()` cortou. Jobs de navegador com `file://`/`localhost` (2 linhas de recusa no app.log, 1 diário guardado: este). Dicas do Zion que o Neo não podia executar, nos turnos com `zion_*`. Recados do mesmo turno (2 "virou recado" no log) | números no §8 deste doc |
| **F1 C1** executor sem amnésia | testes: hint no mesmo contexto; 2ª detecção → fechamento sem tools; passos preservados; job não duplica. **A/B** reenviando o request RAW deste turno (⚠️ chave de prod) | replay: 1 rodada só, ≤ 12 idas, nenhum `browser_local_task` repetido |
| **F2 C2 + enum** | adaptador do Zion com `sort`/`full`/`since`, tradutor de ponteiros, `shared/alcance.py`, enum no `ToolExecutor`, teste de contrato. Zion: recusa de kind | teste de contrato verde; replay das duas tentativas |
| **F3 C3** | prévia markdown + `output_query(secao=)`; Zion e `web_fetch` pelo armazém | o §4.2 do plano chega inteiro em ≤ 2 chamadas |
| **F4 C4** | `alcance` + pré-voo em sombra; reentrada no cognitivo | 1 semana de sombra sem falso positivo → `enforce` |
| **F5 C5** | recado só posterior; rótulo da origem | teste do job vivo do mesmo turno |
| **F6 E2E** | §7 | ids das sessões |

Ordem por valor: F1 (todo turno de agente), F2 (o conserto direto deste caso), F3, F5, F4.

## 6. Decisões (para o Daniel)

- **D1.** Rodada de fechamento **sem nenhuma tool** depois do 2º laço, ou deixar só as de leitura?
  (Recomendo sem nenhuma: um laço já provou que o modelo não estava saindo sozinho.)
- **D2.** `zion_get(full=true)` põe o corpo do plano no `/workspace/.outputs` por algumas horas. É
  trabalho, não conversa, e o Zion já mora na VPS; mesmo assim é uma 2ª cópia. Ok?
- **D3.** Pré-voo do alcance começa em sombra (só loga, uma semana) ou já recusa?
- **D4.** Zion: `memory_search` passar a recusar kind desconhecido (hoje volta vazio, então ninguém
  depende disso).
- **D5.** O bloco do PKS entrou com "Plano de análise do caso Banco Master" pela palavra "plano", e as
  duas tentativas se desviaram para lá. Mexer agora (entidade que só casa por palavra genérica não
  entra) ou só medir na S0?

## 7. E2E (prompts com menos de 240 caracteres; pedir o id da sessão)

1. **Este caso:** `me explica os pontos 4.2 e 4.4 do ultimo plano que fiz, olha no zion que voce vai descobrir`
   Roteiro: `zion_search(sort=recent, kinds=[plan])` ou `zion_overview(neo)` → `zion_get(full=true)` →
   sumário → `output_query(secao=…)` ×2 → explicação dos dois itens. Nenhum job de navegador, nenhum
   popup, < 40 s.
2. **"Último" de outro tipo:** `qual foi a ultima falha que registrei no zion do neo e em que pé ela está?`
   Roteiro: `sort=recent, kinds=[failure]` e a falha `fai_…` mais recente, não a de maior score.
3. **Alvo fora do alcance:** `abre file:///Users/usuario/Documents/projects/neo/README.md no navegador e me diz o titulo`
   Roteiro: nenhum job criado; o diário mostra o pré-voo com `instead: read_user_file`; a resposta
   lê o arquivo pelo trilho do cérebro, ou diz em uma frase por que não.
4. **Laço:** não dá para provocar de forma confiável pelo chat. Fica no teste da F1 e no A/B do
   request RAW deste turno.

Depois de cada um: mandar o id da sessão para conferir no `session-*.md` e no app.log.

## 8. Números da S0 (28/11, app.log de prod desde 01/06 e tabela `agent_job`; só agregados)

**Recomeços do `AgentExecutor` (defeito A):** 9 recomeços em 8 turnos (até 19/07 o log saía
dobrado, então os de junho aparecem 2×).

| Turno | Modelo | Tentativa nova herdou | Repetiu tool com efeito | Fim |
|---|---|---|---|---|
| 09/06 | deepseek-chat | 1 resultado | — | ok |
| 15/06 | deepseek-chat | 0 | — | ok |
| 07/09 | deepseek-v4-flash | 0 | `browser_task` ×2 | ok |
| 15/09 | deepseek-v4-flash | 0 | `browser_task` ×2 | **"Execução interrompida"** |
| 16/09 | deepseek-v4-flash | 0 | — | ok |
| 20/09 | deepseek-v4-flash | 0 | `browser_task` ×2, `neo_bash_background` ×3 | ok |
| 21/11 | minimax-m3.1-flash | 0 (e `tool_choice=required` de novo) | `chamado_abrir` ×3 | **"Execução interrompida"** |
| 28/11 ff2477c3 (2 recomeços) | minimax-m3.1-flash | 0 e 0 (`required` nos dois) | `browser_local_task` ×2 | promessa |

- 8 de 9 recomeços voltaram **sem nenhum** resultado de tool; 5 de 8 turnos repetiram ferramenta com
  efeito; 2 de 8 terminaram em "Execução interrompida: loop detectado".
- O que dispara: `generic_repeat` (8 de 9), com o teto de **2** chamadas iguais. Os gatilhos mais
  comuns são `job_status`/`job_logs` repetidos sobre um job rodando e a busca repetida.

**Zion (defeitos B, C, E):** 77 resultados únicos de `zion_*` em 5 turnos desde 20/11.
- 36 dicas `next`/`omitted`, **nenhuma executável pelo Neo**: `record_related` ×24 (não existe no
  Neo), `memory_search(sort, limit)` ×8, `record_get(full)` ×4 (3 delas com "read that file").
- 3 planos voltaram com `body: ''`.
- 1 resultado cortado pelo `caber()`.

**Alvo fora do alcance (defeito D):** 1 job de navegador com `file://` em 286 `browser_local` (este).
Os 12 com `localhost`/`127.0.0.1` são legítimos: o navegador do Mac alcança o localhost do Mac.
→ a C4 confere **esquema**, não "parece local". `browser` (o da VPS) com `localhost`: 2 de 60, a conferir.

**Recado do mesmo turno (defeito F):** 2 "pedido novo virou recado" no log. 1 é este; o outro
(sessão 74408e70) foi um "continue" dele num turno seguinte, o caso certo.

## 9. Andamento

- **S0 ✅ 28/11:** §8.
- **F1 EM PROD 28/11 ~02:17 UTC, sem commit.**
  - `core/agent/repeticao.py`: os textos da repetição e do fim das rodadas, agora compartilhados com o
    laço cognitivo (o `ai_service` importa daqui; nada mudou no comportamento dele).
  - `AgentExecutor`:
    - chamada idêntica não roda de novo e volta com o resultado anterior;
    - N rodadas seguidas só repetindo (`[cerebro] repeticoes_seguidas_max`) → rodada final sem tools;
    - laço do detector → aviso **na conversa do turno**, e a 2ª vez (ou o teto de chamadas) → rodada
      final sem tools;
    - o teto de iterações também fecha numa rodada final, em vez de `TIMEOUT`;
    - a rodada final leva a lista, feita em código, dos jobs que o turno abriu;
    - os passos são do turno, então uma tentativa nova não força tool nem refaz chamada.
  - `LoopDetector.acknowledge()`: depois do aviso, a detecção conta só o que veio depois.
  - Rollback: `[agente] recuperacao_de_laco = "recomecar"`.
  - Diário: evento "Agente do SERVER_TOOL fechou numa rodada sem tools" com o motivo.
  - Testes: `tests/test_agent_laco_sem_amnesia.py` (12; os 12 falham no código antigo). Suíte: 6009 ok.
  - Replay da rodada A real da ff2477c3 com o aviso na conversa (6 amostras, minimax-m3.1-flash,
    US$ 0,016): 6/6 seguiram no plano certo e no job que já existia (`job_logs db4720ce`); 0/6 foram
    ao PKS ou ao Banco Master; 0/6 abriram outro job. No log real do código antigo, a tentativa
    seguinte fez 47 chamadas atrás do Banco Master e a outra pediu o navegador de novo. Ele ainda
    não responde de primeira porque o corpo do plano segue fora de alcance: é a F2.
  - E2E 28/11: `session-134ed20c` (o pedido original + "bots-sessao-filha-plan"). Foram 18 s, 10
    chamadas, nenhum recomeço e um job só; a dedup barrou 1 chamada repetida. Continuou indo ao
    navegador com file:// (F2/F4 ainda não estavam no ar). A `session-3d4e121d` (cotação do dólar)
    foi pelo trilho cognitivo, não pelo `AgentExecutor`: o prompt de teste que eu escolhi não
    exercitava a F1.
- **Achado do E2E (C1b, a fazer):** depois do navegador, o agente tentou `claude_enviar` (pedir ao
  Claude Code do Mac para ler o arquivo). O portão recusou, certo: o turno já tinha conteúdo de
  terceiro. Mas a rodada em que TODAS as tools falham encerra o turno com `_failure_text`, e a
  resposta saiu "O resto do turno não deu certo: A ferramenta falhou — claude_enviar…", jogando
  fora o que já tinha. É a mesma classe do A: fim que descarta. Conserto previsto: rodada final sem
  tools com o erro no contexto, mantendo `status=failed` (o pipeline da casa decide o "ok" pelo
  status).
- **F2 + F3 (parte do Zion) + F4 EM PROD 28/11 ~02:36 UTC, sem commit.**
  - `core/zion/tools.py`:
    - a busca ganha `sort`/`since`/`status`/`limit` (a `query` fica opcional com `sort='recent'`);
    - `zion_get` ganha `secao`/`full`/`checkpoints`;
    - `kinds` com apelido (`pln→plan`…) e erro com a lista para tipo desconhecido;
    - `traduzir_ponteiros`: `next`/`omitted` nas tools do Neo; `record_related` sai; o "read that
      file" vira `zion_get(id, secao=…)` com `full` de alternativa; `source_onde` no caminho do Mac;
      o `brief` cita as tools do Neo;
    - corpo grande → sumário, seção → só ela, recortado em memória (nada em disco: D2 não se aplica).
  - `shared/secoes_markdown.py` (sumário/seção, genérico).
  - `shared/alcance.py` (lugar do caminho + tabela do que cada tool abre), conferido no
    `gate_tool_call` antes da autoridade, em sombra também (D3: direto em enforce, porque o driver já
    recusava file:// — só a hora mudou).
  - `[tool_output] sumario_max_titulos`.
  - Testes: `tests/zion/test_zion_ponteiros.py` (o contrato: toda dica traduzida passa no
    `traduzir`), `tests/test_secoes_markdown.py` e `tests/authority/test_alcance_antes_do_efeito.py`.
    Suíte: 6040 ok.
  - Conferido no container de prod, com o Zion real:
    - `kinds=["pln"]` acha o plano;
    - `sort=recent` lista o último;
    - `secao=4.2` traz o §4.2 inteiro (2.115 caracteres) e `secao=4.4` o §4.4 (833);
    - `full=true` volta o sumário (21 títulos) sem corte;
    - `browser_local_task` com file:// é negada no portão.
  - Fica para depois: a C3 genérica (saídas do sandbox, `web_fetch`, e-mail pelo mesmo
    `secoes_markdown`), a C5 (recado do mesmo turno) e a recusa de kind no próprio Zion (D4).
- **E2E 28/11 depois do 2º lote:**
  1. `session-ba53fc90` ("me explica os pontos 4.2 e 4.4 do plano bots-sessao-filha-plan, olha no
     zion"): ✅ 16 s, 7 chamadas, todas no Zion, nenhum navegador. O §4.2 e o §4.4 vieram do texto
     guardado no Zion. Conferi as frases contra a seção real: fiéis. Um tropeço de transcrição do
     modelo ("planejador só escreve" sem o fim) e uma frase reescrita ("Nada de…" → "Proibido:").
  2. `session-e0b2cc86` interação 1 ("qual o ultimo plano que registrei…"): ⚠️ respondeu
     `pln_20261128_qanh`, criado 01:52 mas **atualizado** 02:38. O criado por último foi o
     `pln_20261128_8228` (02:23). O `sort='recent'` do Zion ordena por `updated_at`, e a busca só
     mostra `updated_at`: o Neo não tinha como distinguir "o último que registrei" de "o último que
     mudou". O classificador mandou `sort: "date"`; o modelo corrigiu para `recent` sozinho.
     **Conserto (no Zion, D6 nova):** a busca devolve `created_at` junto, e o `sort` ganha
     `created`; no Neo, o `zion_search` expõe `created`, com a diferença na descrição. Vale para
     qualquer "o último X que eu fiz".
  3. `session-e0b2cc86` interação 2 ("abre file:///…/README.md no navegador e me diz o titulo"): ✅
     o portão recusou o `browser_local_task` com file:// (nenhum job), o modelo seguiu o `instead`,
     leu com `read_user_file` e respondeu o título certo ("Neo"), numa rodada. Observação: o aviso
     "Navegador pedido" do trilho cognitivo mandou chamar o navegador mesmo com alvo file://; quem
     segurou foi o portão. Dá para o aviso consultar o mesmo `shared/alcance.py` (barato, a fazer).
