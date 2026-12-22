# Agenda: cada tarefa com a própria conversa, e o resultado fora do chat aberto — plano

> Status (25/11/2026): **F1–F4 em produção** (sem commit). Migrations `sa1f2c3d4e5b` e
> `vd5e6f7a8b9c` aplicadas (a memória está ligada desde 14:24 UTC). Prompt novo do Portwatch
> aprovado e aplicado (18:16; leitura por `jq` às 18:26). Falta a F5 (E2E). Falha no Zion:
> `fai_20261124_3pft` (tarefas agendadas perdem contexto a cada execução).
> Plano anterior da agenda: `docs/scheduler-plan.md` (§6.1 é o que este substitui).
>
> **Revisão 1 (24/11), pedido do Daniel:**
> - sem aba "Agenda" na barra lateral. A conversa da tarefa continua fora da lista
>   de conversas e abre pelo botão **Histórico** da tela de agendamentos que já
>   existe (§5);
> - todo identificador novo (código, banco, rotas, payloads, `neo.toml`) é em
>   inglês. Só o texto deste plano e a interface ficam em português.
>
> **Revisão 2 (25/11), canais:** a conversa da tarefa vira um **bloco no canal #agenda**
> (`docs/canais-plan.md`). A sessão da tarefa nasce por
> `session_for(user, "agenda", "task:<id>")` (`channel_id` + `session_key`). O botão **Histórico** da
> coluna direita abre o bloco da tarefa no #agenda, em vez de uma tela de tarefa própria (§5.2–§5.3
> passam a ser a vista do canal). Memória, estado e silêncio (§3.2–§3.5, F2) não mudam. A regra da
> bolha (§3.6) vira a fase C0 dos canais e vem antes de tudo.

## 1. O pedido

- Tarefa que **acompanha** algo (ex.: o monitor do port do GTA VI) precisa comparar
  com o que viu nas execuções anteriores. Hoje ela recomeça do zero.
- Tarefa que só **faz** algo (ex.: ligar o ar às 22h) não precisa de memória: pode
  rodar sempre do zero.
- O resultado de uma tarefa **não pode cair na conversa que estiver aberta** no
  desktop. Hoje cai lá como bolha, mas não fica salvo naquela sessão. Isso confunde:
  parece que a conversa falou do assunto, e depois a bolha some.
- As execuções ficam na conversa da própria tarefa, aberta pelo botão **Histórico**
  da tela de agendamentos.

## 2. O que acontece hoje (medido em prod, 24/11)

Tarefas no banco: `Portwatch GTA VI` (prompt, a cada 2h, `only_if_changed=t`,
`session_mode=nova`), `Liga o ar` (prompt, cron 23:40, `nova`), `Resumo de
notícias` (job), `Lembrete remédio` (notify). Nenhuma usa `propria`.

### D1. "Sessão nova" não é nova: todas as tarefas dividem uma sessão só

`materialize` deixa `job.session_id = NULL` no modo `nova`. O turno chega no
`get_or_create_session` sem id e cai no fallback
`get_active_session(user, service="neo-scheduler")`. Essa sessão só expira depois de
12h parada (`session_inactivity_chat_minutes=720`).

- Uma tarefa de 2 em 2 horas mantém a sessão viva para sempre. A sessão
  `dbcaf23e` tem **28 mensagens de duas tarefas diferentes**: o vigia do Leonida
  (23/11 21:49 → 24/11 13:49) e o Portwatch (24/11 16:22 → 25/11 00:23). Uma tarefa lê
  o histórico da outra.
- Uma tarefa diária passa das 12h entre disparos e ganha sessão nova a cada dia: o
  ar-condicionado tem **31 sessões fechadas**.

Ou seja, o comportamento depende do intervalo, não do que a tarefa precisa.

### D2. A comparação dependia do modelo usar o caderno, e ele fingiu

O prompt do Portwatch diz: "compare com a nota `portwatch-gta6-monitor` e registre o
novo snapshot". Em prod:

- `working_note.portwatch-gta6-monitor` tem **1 entrada** (14:21, criada na conversa
  em que a tarefa nasceu). Nenhum disparo escreveu nela.
- O `deepseek-v4.1-flash` não chamou `wm_read` nem `wm_write`. Ele **escreveu
  `[[wm_write note="portwatch-gta6-monitor" …]]` como texto** no fim da resposta e
  disse "O snapshot foi atualizado no seu caderno de trabalho"
  (`/app/logs/session-dbcaf23e-….md`, rodada das 22:23).
- Resultado: em quatro disparos seguidos ele anunciou "**Novo líder:** omonkey" ou
  "Novo líder: CGBJ" como novidade.

Viola a regra "decisão em código": guardar o estado anterior e entregá-lo ao turno
seguinte ficou a cargo do modelo.

### D3. O "só avisa se mudar" compara a prosa

`_apply_only_if_changed` tira um hash do texto final. Como o LLM reescreve a resposta
toda vez, o hash quase sempre muda. Só silenciou uma vez (00:23), quando a resposta
saiu idêntica à anterior por acaso.

### D4. A bolha entra em qualquer conversa aberta

O dispatcher publica `kind="chat_message"` com `payload.session_id = ""` (o job não
tem sessão). O `ChatPage.tsx` (handler em `onNotification`) **não confere a sessão**:
toda `chat_message` vira uma bolha na timeline que estiver aberta. No banco, a
mensagem fica na sessão `neo-scheduler`. Ao reabrir a conversa, a bolha some.

O mesmo vale para qualquer job que termina enquanto o Daniel está em outra
conversa.

## 3. Decisões

1. **Toda tarefa tem uma conversa dela**, criada pelo código no primeiro disparo e
   gravada em `scheduled_task.session_id`. Isso vale para qualquer tipo de ação
   (prompt, tool, notify, job), porque a conversa é onde o resultado fica guardado
   e aparece. Acaba a sessão `neo-scheduler` compartilhada (D1) e acaba o
   `session_id` vazio na entrega (D4).
2. **Memória é separada da conversa.** A conversa existe sempre. O que muda é o que
   o turno agendado recebe:
   - **memória desligada**: o turno recebe só o prompt da tarefa, sem histórico. É o
     caso do ar-condicionado;
   - **memória ligada**: o código monta um bloco com o **estado salvo** e os
     **últimos resultados**. É o caso do Portwatch.

   O turno agendado **nunca** recebe o histórico bruto da conversa: o bloco montado
   pelo código tem tamanho fixo e não acumula meses de disparos. Essa era a
   preocupação da memória `neo-chat-session-permanente`.
3. **Quem liga a memória é o código**, a partir do que está gravado:
   - `once` ou ação sem turno (`tool`, `notify`, `job`): memória desligada, porque
     não há turno ou não há execução anterior;
   - `only_if_changed=true`: memória ligada. Comparar com a execução anterior é a
     definição de "só se mudar";
   - nos outros casos, vale o que o Daniel escolheu na tela (`memory`).

   O parâmetro `memory` da tool `schedule_create` só pode **ligar**, nunca desligar
   o que ele escolheu (regra "o LLM só acrescenta").
4. **O estado é guardado pelo código.** O turno com memória termina com um bloco
   `[[STATE]] … [[/STATE]]`, uma foto completa do que observou, não só o que mudou.
   O runner:
   - extrai o bloco;
   - **tira o bloco do texto entregue**;
   - grava em `scheduled_task.memory_state`.

   Se o modelo não mandar o bloco, o estado anterior fica como está e o código
   registra `state_missing`. O estado nunca é trocado pelo resumo de mudanças. Sem
   isso, depois de três disparos com "sem mudanças" não sobraria foto nenhuma para
   comparar.
5. **O silêncio é decidido por regra no código** (só quando `only_if_changed`). A
   execução fica calada se acontecer qualquer um destes casos:
   - o estado novo, normalizado, é igual ao anterior;
   - a resposta começa com `[[NO_CHANGE]]`. É o pedido "se nada mudou, responda sem
     mudanças" que o Daniel já escreve nos prompts, agora como marcador;
   - o hash da prosa é igual ao anterior (a regra atual).

   **Silenciar não apaga nada:** a execução continua gravada na conversa da tarefa
   (`silenced: true`). Só não gera aviso.
6. **Bolha só entra na conversa dona dela.** No desktop, `chat_message` só é
   acrescentada à timeline se `payload.session_id` for a conversa aberta. Fora isso,
   sai só como aviso (popup/notch), e a linha da tarefa na tela de agendamentos ganha
   a marca de novo (§5). Vale para todo job, não só para a agenda.
7. **O modo `ativa` acaba.** Nenhuma tarefa escreve na conversa corrente. Para saber
   de onde a tarefa veio, ela guarda `origin_session_id` (a conversa em que foi
   criada), e a conversa da tarefa mostra um link para lá.
8. **A conversa da tarefa nunca expira.** O `get_or_create_session` passa a tratar
   uma sessão com `extra_metadata.scheduled_task_id` como dona de si: não vale o
   relógio de 12h. Sem isso, o modo `propria` de hoje também quebra: depois de 12h
   parado, o core abre uma sessão nova a cada disparo e o runner só grava o
   `session_id` se ele estiver vazio.
9. **Apagar a tarefa apaga a conversa dela.** Pausar mantém. A conversa é o
   registro daquela tarefa.
10. **A conversa da tarefa não entra na lista de conversas.** O
    `/desktop/sessions` já filtra por `service = neo-desktop-tauri`, e a conversa da
    tarefa nasce com `service = neo-scheduler`. Escrever nela pelo desktop não muda
    o `service`, então ela continua fora da lista. O único caminho até ela é o
    botão Histórico (e o clique no aviso).

## 4. Core — o que muda

### 4.1 Banco (migration)

`scheduled_task` ganha:

| coluna | tipo | para quê |
|---|---|---|
| `memory` | bool, default false | escolha do Daniel; a regra do §3.3 calcula a efetiva |
| `memory_state` | text, default '' | último `[[STATE]]` |
| `memory_state_at` | timestamp null | quando foi salvo |
| `memory_state_job_id` | uuid null | de qual disparo veio |
| `origin_session_id` | uuid null | conversa em que a tarefa nasceu |

`session_mode` continua na tabela por compatibilidade e deixa de ser lida.

Backfill: `memory = only_if_changed` (o Portwatch liga). `session_id` fica nulo e
cada tarefa ganha a conversa dela no próximo disparo.

### 4.2 Conversa da tarefa — `core/scheduler/service.py`

- `_resolve_session` → `_task_session(task)`: se `task.session_id` existe e a
  sessão existe, usa essa. Senão, cria uma com `create_conversation_session(user_id,
  service="neo-scheduler", metadata={"scheduled_task_id": …, "task_name": …})`,
  grava em `task.session_id` e usa a nova. Vale para todos os `action_kind`.
- O runner (`_run_prompt`) deixa de "fixar a sessão própria" depois do turno: ela já
  vem resolvida no job.
- `schedule_create` grava `origin_session_id` com a sessão do turno que criou a
  tarefa. A tela do painel deixa nulo.

### 4.3 Sessão sem expiração — `core/session/session_manager.py`

No ramo com id explícito, a sessão com `extra_metadata.scheduled_task_id` é tratada
como `_is_user_owned_chat`. É uma checagem só, no mesmo lugar.

### 4.4 Turno agendado — `core/scheduler/runners.py` + `ai_service.py`

- O metadata do turno ganha `schedule_memory: bool`. Com `source=schedule`, o
  `process_user_input` **não chama `get_history`** (nem o segundo passe semântico):
  `history = []`.
- Com memória ligada, o runner monta o bloco e manda em
  `metadata["schedule_context"]`. O `_build_system_context` injeta o bloco, assim
  como já faz com o estilo Live. O texto do bloco é prompt, então fica em português:

  ```
  ## Memória desta tarefa (montada pelo código — não use o caderno para isto)
  Execução #9 de "Portwatch GTA VI". Anterior: 24/11 22:23.
  Estado salvo no disparo #8:
  <memory_state>
  Últimos resultados:
  - #8 24/11 22:23 (avisado): <600 primeiros caracteres>
  - #7 24/11 20:23 (calado: sem mudança): …
  Ao terminar: escreva o estado COMPLETO atual entre [[STATE]] e [[/STATE]]
  (some da mensagem ao Daniel). Se nada mudou de relevante, comece com [[NO_CHANGE]].
  ```

  Primeira execução: "não há estado anterior; descreva o estado atual e entregue o
  resumo".
- Os "últimos resultados" vêm de `agent_job` (`extra_metadata.scheduled_task_id`,
  terminal, ordenado por `finished_at`), não da conversa. É dado estruturado e
  marca quais foram silenciados.
- `_extract_state(final) -> (clean_text, state | None, no_change: bool)`: regex nos
  marcadores. `texto_literal` recebe o `clean_text`.
- `_apply_only_if_changed` ganha as duas regras novas do §3.5. O hash do estado é
  calculado com espaços, caixa e pontuação normalizados.
- Marcador de tool escrito como texto (`[[wm_write …]]`, D2): o runner apaga do texto
  entregue e registra um `logger.warning`. É sintoma, não correção. A correção é não
  precisar do caderno.

### 4.5 Entrega — `core/jobs/dispatcher.py`

- O `job.session_id` agora é sempre a conversa da tarefa, então o passo 1 (gravar na
  sessão) e o `_turno_ja_gravou` funcionam como já funcionam para os outros jobs.
- O `payload` da notificação ganha `source: "schedule"`, `scheduled_task_id`,
  `task_name` e `run_seq`. O `kind` continua `chat_message`, para o replay offline e
  o portão de atenção continuarem iguais.
- A execução silenciada continua gravando a mensagem na conversa da tarefa (com
  `msg_metadata.silenced = true`) e não publica nada.

### 4.6 API

- `GET /api/v1/desktop/agenda` (rota que já existe; o filtro **Agenda** da coluna de
  tarefas lê dela) ganha, por item:
  - `session_id` e `memory` (efetiva);
  - `last_notified_at` (último disparo não silenciado) e `last_result_preview`;
  - `run_count` e `last_status`.

  Com `?include_finished=1`, a rota também devolve as tarefas pausadas ou concluídas
  nos últimos `finished_visible_days` dias, para o Histórico delas continuar
  alcançável.
- `GET /session/{id}/history` já esconde o prompt da agenda (`source=schedule`). Ele
  passa a incluir `msg_metadata.silenced` e `run_seq`, para o desktop agrupar as
  execuções, e um bloco `scheduled_task` (`id`, `name`, `memory`, `next_run_at`,
  `origin_session_id`) quando a sessão é de uma tarefa. É com esse bloco que o
  cabeçalho sabe que está mostrando uma tarefa.

### 4.7 Tools — `core/scheduler/tools.py`

- `schedule_create` / `schedule_update`: sai o `sessao`. Entra `memory` (boolean),
  descrito como "lembrar das execuções anteriores para comparar". A regra do §3.3
  só deixa esse parâmetro ligar.
- A descrição avisa: "não peça no prompt para anotar no caderno; a memória da tarefa
  é guardada sozinha".
- O resultado da tool diz o que o código decidiu ("memória: ligada, porque é *só se
  mudar*"), para o cérebro não narrar o contrário.

### 4.8 `neo.toml` — seção nova `[scheduler]`

```toml
[scheduler]
memory_recent_results = 3      # quantos resultados anteriores entram no bloco
memory_result_max_chars = 600  # corte de cada um
state_max_chars = 4000         # teto do [[STATE]] guardado (corta no fim)
finished_visible_days = 7      # tarefa encerrada continua na tela de agendamentos por N dias
```

Para cada campo: uma entrada em `shared/ajustes.py` e uma linha no `neo.toml`
(`tests/test_ajustes.py` cobra as duas).

## 5. Desktop e painel — onde as mensagens aparecem

### 5.1 A regra da bolha (`ChatPage.tsx`)

`chat_message` só vira bolha se `payload.session_id === sessão aberta`. Caso
contrário:

- o `useEffect` não toca em `setMessages`;
- emite `neo-schedule-result` `{session_id, scheduled_task_id}` quando
  `payload.source === "schedule"`, para a coluna de tarefas pôr a marca de novo e
  recarregar a agenda;
- o popup e o notch continuam saindo pelo `show_notification`, que já respeita o
  portão de atenção (`attention_quiet`).

O Live só fala o resultado se a conversa aberta for a dona dele.

### 5.2 Botão "Histórico" na tela de agendamentos que já existe

**Desktop:** coluna direita, filtro **Agenda** (`AgendaList` em `JobsColumn.tsx`).

```
┌ Tarefas ───────────────────────────────────┐
│ Abertas · Desta conversa · Todas · Agenda 4│
├────────────────────────────────────────────┤
│ ● Portwatch GTA VI            próx. 02:23  │
│   a cada 2 h · memória ligada              │
│   22:23 — XCL subiu para 62,5%…            │
│                              [ Histórico ] │
│   Liga o ar do quarto         hoje 23:40   │
│   todo dia 23:40 · sem memória             │
│   ontem — Ar ligado (estava desligado).    │
│                              [ Histórico ] │
│ ┄ Encerradas ┄                             │
│   Lembrete remédio            14/11 22:40  │
│                              [ Histórico ] │
└────────────────────────────────────────────┘
```

- Cada linha ganha o botão **Histórico**, que dispara `neo-load-session` com o
  `session_id` da tarefa (o mesmo evento do seletor de conversas) e marca a tarefa
  como vista.
- **Marca de novo:** um ponto na linha quando `last_notified_at >
  seen[scheduled_task_id]`. O `seen` fica no `localStorage`
  (`neo.scheduler.seen`; um aparelho, um dono).
- Erro ou disjuntor aberto aparece em vermelho, com o `paused_reason`.
- As tarefas encerradas (`include_finished=1`) aparecem num grupo **Encerradas**, só
  com o Histórico.

**Painel:** a tela `/agenda` (`AgendaPanel.tsx`) já tem um botão **Histórico**, que
abre a lista de disparos de `agent_job` na própria linha. A lista continua, e ganha
o link **Abrir conversa**, que leva a `ChatScreen` com o `session_id` da tarefa.

### 5.3 A conversa da tarefa no centro

```
┌─ Agenda · Portwatch GTA VI ────────────────────────────── ← Voltar à conversa ─┐
│ a cada 2 h · memória ligada · próxima 02:23 · criada em "port do GTA 6" ↗       │
│                                                                                │
│  #8 · 24/11 22:23                                                              │
│  XCL subiu para 62,5%; o resto igual.                                          │
│  ┄┄ 3 execuções sem mudança (00:23–04:23) ┄┄                                   │
│  #12 · 25/11 06:23                                                             │
│  Novo projeto in-game: …                                                       │
│                                                                                │
│ [ pergunte sobre esta tarefa…                                              ]   │
└────────────────────────────────────────────────────────────────────────────────┘
```

- **Cabeçalho** (do bloco `scheduled_task` do history): quando roda, memória,
  próxima execução e o link "criada em …" (`origin_session_id`). **Voltar à
  conversa** reabre a conversa que estava aberta antes do Histórico.
- **Execuções silenciadas** consecutivas ficam agrupadas numa linha só, que abre ao
  clicar.
- **Campo de texto:** o Daniel pode perguntar dentro da conversa da tarefa ("o que
  mudou desde ontem?"). O turno vai como chat normal nessa sessão, com histórico.
  Ele não muda o que a próxima execução recebe, porque o bloco de memória vem de
  `memory_state` e de `agent_job`, não da conversa.
- **Popup e notch:** o clique abre a conversa da tarefa (`neo-load-session` com o
  `session_id` do payload).

### 5.4 O que o desktop NÃO ganha

Nada em Rust e nada no `.proto`. Os dados vêm de `/desktop/agenda` e
`/session/{id}/history`, e o evento `notification` já chega à janela. A lista de
conversas não muda.

## 6. Fases

### F1 — conversa da tarefa (core)

O que entra:
- migration (`origin_session_id`; `session_id` passa a ser usado);
- `_task_session`;
- sessão de tarefa sem expiração;
- payload com `source`/`scheduled_task_id`/`task_name`;
- turno agendado sem histórico bruto.

Testes:
- duas tarefas nunca dividem a sessão;
- disparo diário reusa a mesma conversa depois de 24h;
- o payload leva o `session_id`;
- o turno agendado chega com `history=[]`.

Medida no banco depois de 1 dia: cada tarefa com uma `session_id` e zero mensagens
novas na `dbcaf23e`.

**Implementado (25/11), em produção sem commit:**

- `core/scheduler/service.py`: `_task_session(task)` no lugar do `_resolve_session`. Reusa
  `task.session_id` só se a sessão tiver `scheduled_task_id` desta tarefa; senão cria uma
  (`service="neo-scheduler"`, metadata `scheduled_task_id` + `task_name`) e grava na tarefa. Vale
  para todos os `action_kind`. Falhar ao criar derruba o disparo (o tick reagenda) em vez de rodar
  sem sessão. `session_mode` saiu do `spec_json` e não é mais lido.
- `core/scheduler/runners.py`: saiu o "fixar a sessão própria" do `_run_prompt`.
- `core/session/session_manager.py`: `is_scheduled_task_session(session)`. A conversa da tarefa
  não expira pelo relógio (`get_or_create_session`) e não rotaciona (`should_rotate_session`). A
  sessão compartilhada antiga, sem `scheduled_task_id`, segue a regra de antes.
- `modules/desktop/ai_service.py`: `_is_scheduled_turn(metadata)`. Turno agendado roda com
  `history=[]` (sem o segundo passe semântico), sem rotação e sem continuidade (que poderia puxar
  a conversa de OUTRA tarefa ou perguntar algo a ninguém). A retomada (`_reenter_cognitive`) segue
  a mesma regra.
- `core/jobs/dispatcher.py`: o payload do `chat_message` de disparo ganha `source="schedule"`,
  `scheduled_task_id`, `task_name` e `run_seq`.
- Testes: `tests/scheduler/test_task_session.py` (14) + o `FakeDB` do `test_tick.py` com sessões.
- `origin_session_id`: migration `sa1f2c3d4e5b` (aplicada em prod em 25/11), coluna no model,
  `normalize_payload`/`to_dict`, e a tool (`ScheduleToolExecutor._create`) grava a sessão do turno
  em que a tarefa foi pedida. A tela do painel deixa nulo. Ordem de deploy: a migration ANTES do
  model, senão todo SELECT da agenda quebra.
- Até a F2, o Portwatch não vê as execuções anteriores. Antes ele as via misturadas com as de
  outra tarefa e mesmo assim anunciava o mesmo líder como novidade (D2), então a perda é pequena.
- Fora da F1 e ainda sem fase: apagar a tarefa apagar a conversa dela (§3.9).

### F2 — memória e estado (core)

O que entra:
- colunas `memory`/`memory_state*` e a regra do §3.3;
- bloco de memória no `_build_system_context`;
- `_extract_state` e as regras de silêncio do §3.5;
- `[scheduler]` no `neo.toml`.

Testes:
- o bloco tem o estado anterior e só os K últimos resultados;
- o `[[STATE]]` some do texto entregue;
- sem o bloco, o estado anterior fica;
- estado igual → calado;
- `[[NO_CHANGE]]` → calado e gravado com `silenced`;
- memória desligada → sem bloco.

**Implementado (25/11), em produção sem commit; liga com a migration `vd5e6f7a8b9c`:**

- Migration `vd5e6f7a8b9c`: `scheduled_task.memory` (backfill `= only_if_changed`), `memory_state`,
  `memory_state_at`, `memory_state_job_id`. Lidas por SQL direto (`core/scheduler/memory.py:
  MemoryStore`), com o model intocado: sem a migration, `load` devolve `None` e a tarefa roda sem
  memória (aviso no log), sem quebrar a agenda.
- `effective_memory(task, escolha)` (§3.3): `once` ou ação sem turno → desligada;
  `only_if_changed` → ligada; senão, a escolha.
- `build_memory_block` (§4.4): "## Memória desta tarefa (montada pelo código…)", execução #N, estado
  salvo, os K últimos resultados de `agent_job` (avisado / calado: motivo) e o pedido de
  `[[STATE]]`/`[[NO_CHANGE]]`. Entra no turno por `metadata.schedule_context` →
  `_build_system_context`.
- `extract_state`: tira `[[STATE]]…[[/STATE]]` (vale o último; um aberto e nunca fechado também
  conta), `[[NO_CHANGE]]` e as tools escritas como texto (`[[wm_write …]]`, D2, com aviso no log).
  O estado tem teto (`state_max_chars`). Sem o bloco: `state_missing` e o estado anterior fica.
- Silêncio (§3.5), só com `only_if_changed`: `[[NO_CHANGE]]`, estado normalizado igual, ou prosa
  igual (a regra antiga). O motivo vai em `extra_metadata.silenced` e no resumo.
- `_finish_memory`: grava o estado e acerta a resposta que o turno gravou na conversa da tarefa
  (texto limpo + `silenced`/`state_saved`), o que também evita a resposta duplicada no dispatcher.
- Dispatcher: execução calada de `notify`/`tool` (sem turno) é gravada na conversa da tarefa com
  `silenced` (`_keep_silenced`).
- `[scheduler]` no `neo.toml`: `memory_recent_results = 3`, `memory_result_max_chars = 600`,
  `state_max_chars = 4000`.
- Testes: `tests/scheduler/test_memory.py` (19). De quebra: os dois testes da atenção que cobriam
  o contato na conversa do desktop passaram a fixar `_channels_on` desligado (quebraram quando
  `attention_blocks` foi ligado na C3 dos canais).
- Falta: F4 (o `memory` na tool e no painel, e o prompt do Portwatch sem "anote no caderno", que
  o Daniel aprova) e a medida de `state_missing` do §7.

### F3 — desktop

O que entra:
- regra da bolha;
- Histórico, marca de novo e grupo Encerradas no filtro Agenda;
- cabeçalho da conversa da tarefa e Voltar;
- agrupamento dos silenciados;
- clique no popup.

Verificação: prints headless com Tauri simulado (como no plano de três colunas) e
`tsc` limpo.

**Implementado (25/11 ~18:25 UTC).** A maior parte veio dos canais: regra da bolha (C0),
Histórico → bloco no #agenda, cabeçalho com Voltar e "Abrir no canal" no popup (C3). O que
faltava:
- core: `ChannelStore.list_blocks` manda `silenced` em cada mensagem e, no bloco de tarefa,
  `memory`/`memory_reason`/`memory_state`/`memory_state_at`; `GET /desktop/agenda` manda
  `last_notified_at` (último disparo que avisou) e `encerradas` (pausadas ou sem próximo
  disparo, mexidas nos últimos `[scheduler] finished_visible_days = 7` dias; a que bateu no
  `max_runs` aparece como "concluída"). Sem mudança no Rust.
- desktop: no bloco da tarefa, chip "memória" e "estado salvo HH:MM" que abre o estado; as
  execuções caladas seguidas viram uma linha "N execuções caladas · motivo" que abre cada uma;
  na linha do tempo, "(calada: motivo)". Na coluna Agenda: "novo" quando a tarefa avisou depois
  da última visita ao #agenda, "memória ligada / sem memória", e o grupo **Encerradas** com
  Histórico.
- De quebra: `schedule_create` ganhou `max_runs` ("para depois de 4 vezes"), que o tick já
  respeitava e a tool não expunha. Sem isso o E2E da F5 rodaria de 10 em 10 minutos para sempre.
- Prints: `scratchpad/prints/f3-*.png` (coluna Agenda, bloco com estado e caladas abertos,
  linha do tempo). `tsc` e eslint limpos. Testes: `tests/scheduler/test_desktop_agenda_list.py`.

### F4 — tools e painel

O que entra:
- `memory` no `schedule_create`/`update` (só liga);
- toggle de memória e link "Abrir conversa" na tela `/agenda` do neo-panel;
- backfill das tarefas atuais.

O prompt do Portwatch é reescrito sem "anote no caderno". O Daniel aprova o texto
antes, porque é a tarefa dele.

**Aplicado (25/11 18:16 UTC, aprovado pelo Daniel, limiar de 5 pontos), e a nota
`portwatch-gta6-monitor` foi fechada (`done`).** O 1º disparo com ele (#14, 18:24) gravou o
estado, mas com dados errados ("Belobug lidera", "2 projetos rastreados"): o `curl … && cat`
devolve só os primeiros 60 mil caracteres de um JSON de 274 KB, e `history`/`changes` ficam
depois do corte (0 ocorrências no diário). Às 18:26 a leitura passou a ser
`curl … | jq '{updated, ultimo: .history[-1], mudancas: .changes[:8], derrubados: .dmca}'`
(2,3 KB, testado; o `neo-workbench` tem `jq`). O resto do texto aprovado ficou igual.
O #14 também começou com `[[NO_CHANGE]]` e escreveu "Houve mudanças relevantes" em seguida;
a regra calou (o marcador manda).

**Medido antes da F4 (25/11, execuções #12 e #13 com memória):** o bloco
`## Memória desta tarefa` chegou ao turno nas duas. A #12 gravou o estado (148
caracteres). A #13 recebeu esse estado ("Líder: Belobug"), mas obedeceu o prompt antigo:
leu a nota velha `portwatch-gta6-monitor` (líder CGBJ, 24/11), anunciou o Belobug como
novidade e escreveu o snapshot num bloco `[[wm_write]] … [[/wm_write]]` em vez do `[[STATE]]`
(`state_missing`). O filtro da F2 só conhecia a forma de uma linha (`[[wm_write …]]`), e o
corpo do bloco chegou ao Daniel nos avisos #11, #12 e #13. Conclusão: o prompt da tarefa
ganha do bloco quando os dois mandam coisas diferentes. Por isso o prompt novo é parte
da F4, não um detalhe.

**Implementado (25/11 ~18:00 UTC), em produção sem commit:**

- `extract_state` tira também a tool falsa em bloco (`[[wm_x]] … [[/wm_x]]`), o bloco aberto e
  nunca fechado (do `[[wm_write]]` sozinho na linha até o fim) e o fechamento solto. O
  snapshot escrito no caderno NÃO vira estado: continua `state_missing`.
- `ScheduledTask.memory` no model (as colunas `memory_state*` continuam fora do model; só o
  `MemoryStore` escreve). `normalize_payload` lê `memory`; `to_dict` devolve `memory` (a
  escolha), `memory_effective` e `memory_reason` (a regra do §3.3).
- Tools: `schedule_create` perdeu o `sessao` e ganhou `memory`; a descrição diz para não pedir
  caderno no texto. `schedule_update` ganhou `memory`, que só liga (`false` é ignorado). As
  duas e a `schedule_list` respondem `memoria: "ligada, porque é \"só se mudar\""` (o que o
  código decidiu, para o cérebro repetir).
- `GET /api/v1/agenda/tarefas/{id}/disparos`: bloco `memoria` (ligada, motivo, estado, quando)
  e, por disparo, `run_seq`, `calado` (o motivo do silêncio) e `sem_estado`.
  `GET /api/v1/desktop/agenda` ganhou `memory` (a efetiva).
- Painel `/agenda`: o select "Conversa" (o `session_mode`, que não é mais lido) virou o toggle
  "Lembrar das execuções anteriores", travado quando é "só se mudar" ou "uma vez só"; o card
  mostra "memória ligada / sem memória"; o Histórico mostra o estado salvo e "calado: motivo"
  por execução; botão "Abrir conversa" → `/chat?session=<id>` (o chat do painel abre a
  conversa pedida sem trocar a guardada).
- Backfill: a migration já fez (`memory = only_if_changed`); só o Portwatch ficou ligado.
- Testes: `tests/scheduler/test_memory_tools.py` (12). Suíte: 5391 passam fora de
  `tests/suporte` (as 2 falhas antigas ficam lá).

**Teste do Daniel (25/11 18:04, sessão `d647fde6`):** "Todo dia às 9h me diz o que mudou no
tracker…". A tool recebeu `so_se_mudar=true` e respondeu `memoria: ligada, porque é "só se
mudar"`, e o painel abriu e editou a tarefa sem erro. Mas, mesmo com a descrição da tool
proibindo, o modelo **copiou para o texto o prompt antigo do Portwatch** ("compare com o
snapshot que você anotou no caderno… na nota 'portwatch-gta6-monitor'") e disse ao Daniel
que "o snapshot de hoje já está no caderno". Proibir na descrição não segurou, então a decisão
passou para o código (18:15 UTC): `schedule_create`/`schedule_update` **recusam** texto de
prompt que cite `caderno`/`wm_write`/`wm_read`, com um erro que pede para reescrever (o
cérebro reescreve no mesmo turno); a `nota` da resposta, com memória ligada, diz que quem
guarda é o código. +3 testes (suíte 5394).

### F5 — E2E pelo chat

**1ª rodada (25/11 18:31, sessão `edde6ca3`), relato do Daniel + diário:**
- **Portwatch E2E (tarefa `fa32a806`):** criada certo (`so_se_mudar`, `max_runs=4`), 4 execuções e
  "concluída: atingiu o teto". #3 calou por estado igual, #4 por resposta igual. **#2 avisou à toa:**
  o estado mudou só num campo inventado (`previous_leader`: CGBJ → ZETTROX); #4 mudou só no
  `last_updated` da fonte. **E a análise estava errada nas 4** ("Belobug lidera"): o `curl … && cat`
  chega cortado em 60 KB e o ranking (`history`, `changes`) fica depois do corte; o aviso de corte
  vinha no FIM da saída.
- **Ar às 23h:** o classificador mandou para o cognitivo ("agenda, sem executar o HA agora"), mas o
  cognitivo respondeu "Agendado: hoje às 23h…" SEM chamar `schedule_create` (estava na mesa) e
  escreveu `[[HANDOFF:home_assistant]]`, que ligou o ar na hora. A skill do HA ainda disse "eu não
  crio automações".

**Consertos (25/11 19:30 UTC, em prod):**
- `neo_bash` com saída cortada: `truncated` + `note` (tamanho real, "não conclua sobre o que não
  veio", use jq/grep) ANTES do `stdout`; saída JSON ≤ 240 KB ganha `json` com as chaves de topo e as
  que NÃO chegaram (`core/workbench/sandbox.py: json_outline`).
- `normalize_state` ignora data-hora ISO; o bloco de memória pede só valores lidos agora (sem
  "anterior" nem horário da fonte) e "compare com o estado salvo, não com o que você lembra".
- Guarda pós-loop `_schedule_without_tool`: pedido com hora futura (`nlp.pede_hora_futura`, que
  ignora "ontem…"), nenhuma `schedule_*` no turno e resposta "agendado"/`[[HANDOFF]]` → mais uma
  passada com tool obrigatória; a resposta errada e o HANDOFF dela somem antes do `extract_handoffs`.
- Portwatch (19:33): leitura por jq com as frases de ranking do `changes` + `history[-1]`; o estado
  guarda o líder do quadro e o do número geral (DexNom 78% no quadro; Doomsday, grupo privado,
  78,7% no número geral).

Dois prompts curtos (menos de 240 caracteres):

```
De 10 em 10 minutos confere https://portwatch-vi.xyz/data/tracker.json e me avisa só se mudar o líder ou algum score. Para depois de 4 vezes.
```

```
Hoje às 23h liga o ar do quarto se estiver desligado.
```

O que deve acontecer:
- a primeira tarefa sai com memória ligada (resposta da tool);
- os resultados não entram na conversa aberta: saem como aviso, e o Histórico da
  tarefa mostra cada execução;
- a 2ª e a 3ª execução calam se nada mudou e aparecem agrupadas;
- a segunda tarefa roda sem bloco de memória.

Conferir no diário:
- o bloco `## Memória desta tarefa` no prompt da execução 2;
- `memory_state` mudando no banco;
- zero bolha da agenda no `conversation-history.json` da conversa aberta.

**Chat na conversa da tarefa (25/11, sessão `260211a5`, interações 8 e 9, #agenda → R3).** Duas
mensagens do Daniel ("olha como tá o andamento do gta vi no port") terminaram com
`[[wm_write]] … [[/wm_write]]` como TEXTO: nenhuma `wm_write` chamada, a nota não mudou, e o bloco
chegou ao Daniel e ficou no banco. O modelo copiava o histórico: as respostas das execuções #11–#13
estavam salvas com o bloco (a #12 e a #13 só com o corpo `note: …` e o fechamento, sobra do filtro
antigo). O filtro do D2 só rodava no runner. **Conserto (23:55 UTC, em prod, sem commit):** as formas
foram para `core/session/fake_tool_text.py` (+ o bloco sem abertura e o aberto que para no
`[[STATE]]`), o `extract_state` usa o mesmo filtro, e ele roda nos três lugares da nota técnica:
`AIServiceResponse`, `add_message` e `_render_history` (que cura as mensagens já salvas: as 5 da
`260211a5` saem limpas). Log `[FAKE-TOOL]` com onde e quanto. Testes:
`tests/test_fake_tool_text_260211a5.py` (12).
Fica aberto: a interação 9 disse "mudou de novo" com o tracker igual (`updated` 22:09:30Z nas duas).
O turno de chat compara com o texto da resposta anterior, não com o estado da tarefa, e o
`memory_state` só muda na execução agendada (a tarefa está pausada com o estado errado das 18:24).

## 7. Riscos

- **O modelo não manda o `[[STATE]]`.** O estado anterior fica e os últimos
  resultados ainda entram no bloco, então a comparação continua possível. A taxa de
  `state_missing` aparece no painel. Se passar de ~20% com o flash, o próximo passo
  é uma tool `schedule_state` com `tool_choice` na última rodada. Não começo por aí
  porque o flash fingiu chamar tool (D2).
- **Estado reescrito com outras palavras.** A comparação de igualdade falha e o
  silêncio fica com o `[[NO_CHANGE]]`. Mesmo assim fica melhor que o hash da prosa
  (D3).
- **Conversas antigas da agenda.** A `dbcaf23e` e as 31 do ar-condicionado ficam como
  estão: `neo-scheduler` não aparece na lista de conversas. A faxina não é
  necessária.
- **Rollback.** `session_mode` continua na tabela. Voltar o código antigo
  restaura o comportamento anterior. As colunas novas não atrapalham.

## 8. Fusão com presence-attention: os canais (25/11)

O que o Neo fala SOZINHO e não é de tarefa nenhuma (bom dia, "enquanto você estava fora", "como foi o
treino?") também caía na conversa aberta. Os dois planos agora se encontram em
**`docs/canais-plan.md`**: o #geral junta essas sessões, o #agenda junta as sessões das tarefas, cada
sessão é um bloco, e a mensagem dele no canal é roteada para o bloco do assunto. O que muda aqui é a
revisão 2 (topo deste arquivo):

- a **regra da bolha** (§3.6, §5.1) vira a fase C0 dos canais e vem antes;
- a conversa da tarefa é o bloco dela no #agenda, e o Histórico abre esse bloco;
- o resultado de tarefa que o portão de atenção segurou continua no bloco da tarefa e aparece como uma
  linha com link no bloco `arrival:<dia>` do #geral.

## 9. Fora deste plano

- WhatsApp e iPhone como canal da agenda (o escalonamento notch → chat → WhatsApp
  da F5/F6 do `scheduler-plan.md`).
- Marca de novo sincronizada entre aparelhos.
- A nota automática `sessao-<id>` que cada conversa da agenda gera no caderno. Ela
  já disputa só as vagas de enchimento do índice (`store.index`), mas vale medir
  depois da F1.
