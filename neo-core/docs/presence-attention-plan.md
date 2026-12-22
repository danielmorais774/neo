# Plano — Presence + Attention Queue: o Neo sabe quando vale a pena falar com o Daniel

> Status: **F0, F1, F2 e F3 em prod** (24/11/2026; §14–§18). F1 com limiares PROVISÓRIOS até o
> relatório da F0 (~27/11). F3 (§18): porteiro + redator + bom dia + rotina + `voice`, falta o E2E.
> F4 em diante: só plano (v3).
> Convenção: **código, tabelas, campos, config e nomes técnicos em inglês**; a explicação em português.
> Flags: `NEO_PRESENCE_ENABLED` (sensores + registro) e `NEO_ATTENTION_ENABLED` (gate, gatekeeper, entrega).
> Constantes em `config/neo.toml`: `[presence]`, `[attention]`, `[attention.email]`,
> `[attention.routine]`, `[attention.external]` (regra da casa).

## 0. O que o Daniel pediu

1. Detectar quando ele **entra no Mac** (unlock, volta da ausência).
2. De manhã, o Neo **dá bom dia** e **oferece o resumo das notícias** (e o que mais tiver).
3. Coletar o máximo de sinais do desktop e do neo-core, e decidir **quando é relevante entrar em
   contato** com **cálculo determinístico** ou **modelo leve e barato**.
4. Uma **pilha de coisas que vão acontecendo** (a *attention queue*), falada **na primeira oportunidade**.
5. (23/11) **Todo push do desktop passa pela pilha**: o Neo avisa que terminou algo só quando ele
   está por perto. Começa com todas as notificações.
6. (23/11) **E-mail barato**: triagem determinística primeiro; o relevante vai direto ao LLM e o
   resto fica para o fim do dia.
7. (23/11) **Rotina do PKS**: ele volta da academia às 14h e o Neo pergunta como foi.
8. (24/11) **Modos de contato**: `stealth` (calado), `text` (só texto) e `voice` (abre o Modo Live
   e puxa o papo).
9. (24/11) **Várias caixas de e-mail**, cada uma com o *watch* configurável, incluindo um modo de **teste**.
10. (24/11) **Canal externo no Discord** (webhook) para o que for importante quando ele não está
    no Mac. O WhatsApp ainda não está ativo.
11. (24/11) **Preferências de contato no PKS**, configuradas conversando com o Neo, e **janelas de
    exclusão** (horários em que ele não fala) **aplicadas em código**.

## 1. O que já existe (reusar, não refazer)

| Peça | Onde | Serve para |
|------|------|-----------|
| Canal "app online" | `/ws/devices/online` (`api/routes/devices.py:444`) | Diz que o **app** está aberto. **Não** diz que o Daniel está na frente do Mac |
| Push por device | `/ws/devices/notifications/{id}` → `websocket.rs:272` → notch + popup | Entrega visual |
| Entrega proativa | `core/jobs/dispatcher.py` (`ProactiveDispatcher`, `texto_literal`, `_fanout`) | Grava na sessão + publica |
| Replay offline | tabela `user_notification` | O que chegou com o app fechado |
| Quiet hours | `core/scheduler/timing.py:370` (`in_quiet_hours`, `quiet_hours_end`) | Matemática de janela (reusar nas exclusion windows) |
| Parser de horário | `core/scheduler/nlp.py` ("todo dia útil às 8h" → cron) | Base do parser de rotina e de janela |
| Edição das 6h | regra da agenda `90c4a995` + `noticias_resumo` + `player_noticias` no notch | O "quer ouvir as notícias?" já tem o que tocar |
| Ilha nativa | `src-tauri/macos/NeoNotchHost.swift` (Swift, JSON por stdin/stdout) | Lugar natural dos **sensores** |
| Live sem janela | `notch_host::live_start()` (mesmo caminho da wake word, `lib.rs:636`) | Base do modo `voice` |
| E-mail | `core/mailbox` (`email_inbox`, `email_buscar`, credenciais no cofre) | Base do `email_triage` |
| Discord | a vigia da VPS já usa webhook (`docs/vps-vigia-ssh.md`, URL fora do repo) | Mesmo mecanismo, **outro canal e outro webhook** |
| Modelo barato | slot do classificador (`minimax-m3.1-flash@nebius`) | E-mail `direct`, digest diário, composer |

**Medido em 23/11 (não refazer):**
- O push sai por **5 caminhos**, cada um repetindo os mesmos 3 passos (`create_notification` +
  `broker.publish` + laço de `send_notification` por device): `core/jobs/dispatcher.py:605`,
  `core/release/notify.py:81`, `core/skills/whatsapp_messaging/pipeline.py:271`,
  `api/routes/whatsapp.py:164` e `core/events/router.py:378`. Não existe ponto único em que dê
  para segurar uma notificação.
- **O PKS tem rotina, mas sem hora.** Em prod: `routine` "Plano de treino de academia"
  (`routine_type=split`, `frequency_per_week={}`), `workout` "Treino de segunda-feira"
  (`weekday=monday`, `label=Peito e Tríceps`) e os outros dias, mais o `place` "Go Treinos".
  Nenhum campo diz **a que horas**. O campo `schedule` existe na ontologia (`ontology.py:131`),
  mas é texto livre e nunca foi preenchido.

## 2. Arquitetura

```
 Mac (sensors)                          neo-core (VPS)
 ─────────────                          ──────────────────────────────────────────────────────
 NeoNotchHost.swift                     POST /api/v1/presence/signal
  unlocked/locked ───────┐               │
  screen_wake/sleep      │  Rust         ▼
  idle / resumed         ├─► presence.rs ─► presence_signal (log) ──► PresenceState
  frontmost_app,         │   (debounce,                               (away / active / busy)
  mic_in_use, fullscreen │   offline buffer)                                 │ trigger
                         ┘                                                   ▼
 producers ──────────────────────► attention_item (QUEUE) ──► GATEKEEPER (código, puro)
  notification gate (5 produtores)   urgency 0–100              trigger × queue × ContactPolicy × budget
  noticias 6h · email_triage         expires_at, dedup key       │ fala? o quê? por qual canal? em qual modo?
  routine (PKS) · attention_add                                  ▼
                                    ContactPolicy (PKS) ──►  COMPOSER (1 chamada barata, fallback template)
                                    mode · exclusion windows       │
                                    external channel               ▼
                                                     ┌─ text  : sessão permanente + peek no notch + botões
                                                     ├─ voice : idem + Modo Live aberto, fala e escuta
                                                     ├─ stealth: nada (a fila só acumula)
                                                     └─ external: webhook do Discord (só urgente, fora do Mac)
                                                              │
                                                     reaction (accepted / ignored / missed) ──► weights
```

**A regra que organiza tudo** ([[feedback-decisao-em-codigo-nao-no-llm]]): **o código decide
SE, QUANDO, POR ONDE e EM QUE MODO falar; o modelo só escreve COMO.** O LLM nunca escolhe o
momento e nunca lê a política de contato para decidir. O modelo barato entra em três pontos:
resumir o e-mail `direct`, fazer o digest diário de e-mail e redigir o contato.

## 3. Sensores no Mac (neo-desktop-tauri)

### 3.1 O que o `NeoNotchHost.swift` observa

| Sinal | API macOS | `event` |
|-------|-----------|---------|
| Unlock / lock | `DistributedNotificationCenter`: `com.apple.screenIsUnlocked` / `com.apple.screenIsLocked` | `unlocked` / `locked` |
| Tela acordou / dormiu | `NSWorkspace.screensDidWakeNotification` / `screensDidSleepNotification` | `screen_wake` / `screen_sleep` |
| Mac acordou / vai dormir | `NSWorkspace.didWakeNotification` / `willSleepNotification` | `system_wake` / `system_sleep` |
| Troca de usuário | `sessionDidBecomeActive` / `sessionDidResignActive` | `session_active` / `session_inactive` |
| Protetor de tela | `com.apple.screensaver.didstart` / `didstop` | `screensaver_start` / `screensaver_stop` |
| Ociosidade | `CGEventSource.secondsSinceLastEventType(.combinedSessionState, .any)` a cada `[presence].sample_s` (30 s) | `idle` ao passar de `idle_s`, `resumed` quando cai |
| App em frente | `NSWorkspace.didActivateApplicationNotification` (só bundle id) | vai em `context.frontmost_app` |
| Mic em uso por outro app | lista de processos do CoreAudio (`kAudioHardwarePropertyProcessObjectList` + `kAudioProcessPropertyIsRunningInput`, macOS 14.2+). **Não** o `DeviceIsRunningSomewhere`: ver §14 | `context.mic_users` (bundle id), `context.neo_mic` |
| Tela cheia | janela frontal cobrindo a tela (`CGWindowListCopyWindowInfo`) | `context.fullscreen` |

stdout: `{"type":"presence","event":"unlocked","ts":…,"idle_s":…,"context":{"frontmost_app":"com.microsoft.VSCode","mic_in_use":false,"fullscreen":false}}`.

**Não coletar:** título de janela, URL, conteúdo de tela, SSID (pede permissão de localização).

### 3.2 `src-tauri/src/services/presence.rs`
- Novo braço `"presence"` no `spawn_reader` (`notch_host.rs`).
- **Debounce**: só o sinal **idêntico** (mesmo evento e contexto) em `debounce_s`. Na F0, `screen_wake` +
  `unlocked` **não** viram um sinal só: a ordem crua é o que se mede (§14). Juntar é da F1. A
  histerese do `idle`/`resumed` fica no Swift (um `idle` por pausa).
- `POST /api/v1/presence/signal` com o token de pareamento. Falhou: buffer em memória (máx. 50) e
  reenvio. Sinal com mais de `[presence].stale_signal_min` (10 min) vai com `late=true`: o core
  registra, mas não dispara saudação com ele.
- No boot do app: `app_opened` (abrir o app também é presença).
- ~~Metadata do turno ganha `presence_state`~~ → feito no **core** (F1, §15): o estado é calculado
  lá, e vai uma linha "Presença" no diário do turno. O desktop não precisa mandar nada.

### 3.3 Limitação de hoje (§13)
O app roda por `tauri dev` ([[neo-desktop-no-release-build]]) e **não sobe no login**. Sem ele não
há sensor nem notch: a fila acumula e sai quando o app voltar (`app_opened` conta como `arrival`).

## 4. Presence no core (`core/presence/`)

### 4.1 `presence_signal` (log, retenção 14 dias)
`id, user_id, device_id, event, device_ts, server_ts, idle_s, context_json, late`. A faxina corta o que passou de 14 dias.

### 4.2 `PresenceState` (`core/presence/state.py`, máquina de estados pura)

```
AWAY ──unlocked / resumed / app_opened──► ACTIVE
ACTIVE ──locked / screen_sleep / system_sleep / idle──► AWAY (since = ts do último input)
ACTIVE ⇄ BUSY   (mic_in_use, fullscreen, frontmost_app ∈ [presence].meeting_apps,
                 Live aberto, turno do Neo em andamento, routine window kind=focus)
UNKNOWN          sem sinal há mais de [presence].signal_valid_min (30 min), ou flag off
```

Na transição AWAY → ACTIVE: `away_for = now − since`, e sai **um** trigger:
- `first_of_day`: primeira chegada depois de `[attention].day_starts_h` (5h, fuso do Daniel);
- `arrival`: `away_for ≥ [presence].arrival_min` (15 min);
- nenhum: ausência curta.

Com vários devices, vale o estado do device mais ativo. Na fase 1, só o Mac manda sinal.

## 5. Attention queue (`core/attention/`)

### 5.1 `attention_item`

| coluna | para quê |
|--------|----------|
| `source` | `notification` (do gate, com `notification_class`), `email`, `news`, `reminder`, `routine`, `system` |
| `dedup_key` | `email:<mailbox>:<uid>`, `news:2026-11-24`, `job:<id>`. Mesma chave `pending` → atualiza, não duplica |
| `title`, `line` | o que o composer recebe. **Sem corpo de e-mail**: remetente + assunto + motivo |
| `ref_json` | ponteiro (uid, job_id, file_id do mp3, notification_id) |
| `urgency` | 0–100, calculada pelo produtor |
| `trigger` | `any` (padrão), `arrival`, `morning` |
| `not_before`, `expires_at` | janela de validade |
| `status` | `pending → delivered → accepted / ignored`, ou `dismissed` / `expired` |
| `delivered_at`, `channel`, `contact_id` | qual contato levou o item |

`attention_contact` (cada vez que o Neo falou sozinho): `trigger, item_ids, channel, mode, text,
reaction, reaction_at, decision_reason`. É a base do budget e do aprendizado (§8.4).

### 5.2 Notification gate: **todo push do desktop passa pela fila**

**Um ponto só:** `core/notifications/delivery.py: deliver(db, broker, user_id, notif, notification_class)`,
com os 3 passos que hoje estão copiados em 5 lugares. Os 5 produtores passam a chamá-lo
(mudança mecânica). O gate mora dentro dele:

```
grava user_notification                      (sempre: histórico e replay não mudam)
grava na sessão, se for o caso               (sempre: o cérebro precisa saber)
class == realtime                       ──►  push agora                       (fila de música, teste)
flag off ou PresenceState == UNKNOWN    ──►  push agora                       (fail-open, igual a hoje)
mode == stealth ou exclusion window(all)──►  attention_item, sem push
ACTIVE                                  ──►  push agora + item já `delivered` (conta no budget)
AWAY ou BUSY                            ──►  attention_item, sem push
```

| `notification_class` | quem | urgency |
|----------------------|------|---------|
| `awaits_owner` | liberação `waiting` (`release/notify.py`), job perguntando (`publicar_durante`) | 85 |
| `message` | WhatsApp "fulano te mandou mensagem" | 60 |
| `result` | job concluído (`dispatcher.dispatch`), disparo `notify` da agenda | ok 45 · falhou 60 |
| `realtime` | `events/router.py` (fila de música), `/debug/test-notification` | não entra: sempre imediato |

**Na volta**, o que foi segurado sai **num contato só** ("enquanto você estava fora: terminou X, a
liberação Y espera você, o João mandou mensagem"), e não como N popups. A `user_notification`
segurada ganha `attention_item_id`, e o replay offline do desktop **pula** essas.

### 5.3 Tools da fila
- `attention_add(text, trigger="arrival")`: "quando eu voltar, me lembra de ligar pro João". Urgency 90.
- `attention_list()`: "o que você tem pra me falar?" entrega o pendente já, inclusive o digest de e-mail.
- `attention_dismiss(id | source)`: "esquece os e-mails".

## 6. ContactPolicy: modos, janelas de exclusão e canal externo

### 6.1 Onde mora: **no PKS, escrita só por tool tipada**

Pedido do Daniel: configurar conversando ("não me chama entre 22h e 7h", "fica quieto até as
15h"), e o Neo **guarda no PKS**. Duas coisas valem ao mesmo tempo:
- **Fonte única no PKS:** entidade `preference` "Preferências de contato do Neo", com campos
  `value_json` estruturados (abaixo). O Neo "sabe" das preferências na conversa pela recuperação
  normal do PKS.
- **Escrita só por tool tipada, nunca pelo planner do PKS.** Os campos `contact_*` são
  **reservados**: um guard no writer (no molde do `ledger_guard.py`) recusa que o
  `memory_planner` (LLM) grave ou sobrescreva esses campos. Quem escreve são as tools do §6.5, que
  validam em código. O gatekeeper lê do PKS com cache, que é invalidado na escrita.

```json
contact_mode:      {"mode": "text", "until": null, "set_by": "chat", "set_at": "…"}
contact_windows:   [{"id": "w1", "days": ["mon","tue","wed","thu","fri","sat","sun"],
                     "start": "22:00", "end": "07:00", "scope": "all", "label": "dormindo"}]
contact_external:  {"channel": "discord", "min_urgency": 90, "when": "away_or_offline",
                     "detail": "title_only", "max_per_day": 5}
```

### 6.2 Modos (`contact_mode.mode`)

| modo | o que faz |
|------|-----------|
| `stealth` | **Calado.** Nenhum contato proativo, nenhum push (só `realtime`), nem voz nem Discord. A fila continua acumulando, e o que é agendado (notícias das 6h) continua sendo gerado. Na saída do stealth (manual ou no `until`), sai **um** contato: "enquanto você estava no modo silencioso: …" |
| `text` | Contato em texto: mensagem na sessão permanente + peek no notch com som e botões. Sem voz. **Padrão.** |
| `voice` | Contato em texto **e** o Neo **abre o Modo Live e puxa o papo**: o notch fala o texto do composer com o TTS e já fica escutando. A resposta do Daniel vira um turno Live normal |

- `until`: "fica quieto até as 15h" → `stealth` com `until=15:00`. Quando expira, volta ao modo
  anterior (`previous_mode` guardado junto).
- **Rebaixamento automático em código (`voice → text`)**: BUSY (reunião, mic em uso), janela com
  `scope=voice`, engine de TTS fora do ar (o monitor de engines já sabe), ou Live já aberto. O
  contato sai em texto, e o `decision_reason` registra o porquê.
- **Onde troca:** pelo chat (§6.5), por um seletor rápido no notch/tray (`PUT /api/v1/attention/mode`)
  e no painel. Todos gravam no mesmo campo do PKS. O notch mostra um ícone do modo atual.

**Mecânica do `voice`:** mensagem nova Rust → notch
`{"type":"live_start","greeting":{"text":…,"contact_id":…}}`. O Swift fala a saudação e abre o
mic, como o Live da wake word. O auto-off do Live (60 s/15 s, [[neo-live-idle-auto-off]]) fecha
se ele não responder, e isso vira `reaction=ignored`. A resposta vai para a **sessão permanente**
com `metadata.attention_contact_id`, para o cérebro saber a que ele está respondendo
(conferir na F3 se o turno do notch já cai na sessão permanente).

### 6.3 Janelas de exclusão (`contact_windows`): **aplicadas em código**

O gatekeeper confere a janela **antes** de qualquer outra regra. Nem urgência alta fura uma
janela `all`; só a lista `[attention].window_bypass_classes`, vazia por padrão.

| `scope` | efeito |
|---------|--------|
| `all` | nenhum contato nem push; segura tudo na fila e entrega no fim da janela |
| `voice` | contato só em texto (`voice → text`) |
| `external` | nada para o Discord (ex.: fim de semana) |

- A matemática reusa `in_quiet_hours`/`quiet_hours_end` (janela que vira a meia-noite já é tratada).
- Rotina com `kind=sleep` (§7.2) gera uma janela `all` derivada, que aparece no `contact_policy_get` como "da rotina".
- O quiet hours de cada tarefa da agenda continua valendo para ela. Isto é o global do Daniel.

### 6.4 Canal externo: Discord por webhook

O WhatsApp não está ativo. Então o canal externo é um **canal novo no Discord** com um
**webhook só dele**, separado do canal da vigia (aquele é de segurança).

- **Quando:** `urgency × weight ≥ contact_external.min_urgency` **e** (desktop offline **ou** AWAY há
  mais de `[attention.external].away_min`, 30 min) **e** a ausência não é esperada (fora de janela de
  rotina `out`) **e** fora de `stealth` e de janela `all`/`external` **e** dentro de `max_per_day`.
- **O que vai:** `detail=title_only` por padrão ("Neo: a liberação do Forms espera você" / "Neo:
  e-mail da Gupy sobre entrevista"). Sem corpo de e-mail e sem conteúdo de conversa. O Discord é
  serviço externo, e o que sai para lá fica lá.
- **URL do webhook no cofre** (credencial `discord-webhook-neo`), nunca no repo, no toml, no log
  ou na memória. Igual à vigia.
- **Mão única:** não dá para responder pelo Discord. A mensagem diz "te conto quando você voltar
  ao Mac", e o item **continua `pending`** para entrar no contato da volta.
- `core/attention/channels.py`: interface `ExternalChannel.send(text) -> bool`, com
  `DiscordWebhookChannel` agora e o WhatsApp (`/notify`) depois, sem mexer no gatekeeper.

### 6.5 Tools de política (o Daniel configura conversando)

| tool | exemplo | validação em código |
|------|---------|---------------------|
| `contact_mode_set(mode, until?)` | "fica quieto até as 15h", "pode falar por voz" | `mode ∈ {stealth,text,voice}`; `until` pelo parser de horário, devolvido resolvido para confirmar |
| `contact_window_add(when, scope="all", label?)` | "não me chama de 22h às 7h", "fim de semana nada no Discord" | parser de faixa (dias + início/fim); recusa janela vazia ou de 24 h × 7 sem confirmação |
| `contact_window_remove(id \| label)` | "pode tirar a regra do almoço" | — |
| `contact_external_set(min_urgency?, when?, detail?, enabled?)` | "só me manda no Discord se for muito urgente" | faixas fixas: `min_urgency ∈ [70, 100]` |
| `contact_policy_get()` | "quais são minhas regras de contato?" | devolve modo, janelas (as declaradas e as da rotina) e o canal externo, em português |

O parser (`core/attention/when.py`) estende o `core/scheduler/nlp.py` com **faixa de horário**
("de 22h às 7h", "seg a sex das 12h às 14h", "fim de semana"). O mesmo parser serve à rotina (§7.2).
Texto que não parseia volta como erro para o Neo perguntar de novo. **Nunca grava aproximado.**

## 7. Producers (cálculo determinístico)

Cada producer é uma função pura `fact → AttentionItem | None`, testável sem rede.

| producer | quando roda | urgency |
|----------|-------------|---------|
| **Notification gate** | push com o Daniel AWAY/BUSY/stealth/janela (§5.2) | pela classe |
| **News** | job `noticias` com `origem=agenda` terminou ok | 40, `trigger=morning`, expira às 12h |
| **Reminder** | `attention_add` | 90, `trigger=arrival` |
| **Routine** | `arrival` que bate com uma janela de rotina (§7.2) | 40, `trigger=arrival`, 1 por rotina por dia |
| **Email** | `email_triage` (§7.1) | pelo bucket |
| **System** (F7) | vigia da VPS, saldo da chave OpenRouter abaixo do piso | 70 |

### 7.1 E-mail: várias caixas, funil de 3 etapas, LLM só na ponta

**A preocupação do Daniel:** chega muito e-mail, a maioria inútil. Chamar LLM a cada 5 min seria o
maior gasto do sistema. Por isso a triagem é **em código**, e o modelo só vê o que sobra.

#### 7.1.1 `email_watch`: uma linha por caixa, com modo `test`

| coluna | para quê |
|--------|----------|
| `credential` | a credencial de e-mail do cofre (`email-pessoal-do-usuario`, `email-pessoal-do-neo`, a do suporte…) |
| `mode` | `off` · `test` · `on` |
| `folder`, `last_uid`, `interval_min` | por onde ler e de onde continuar (padrão `[attention.email].interval_min` = 5) |
| `rules_json` | overrides da caixa: `vip`, `blocked`, `terms`, `transactional_domains` (somam com os globais do toml) |
| `last_run_at`, `last_error`, `stats_json` | saúde: o painel mostra "rodou há 3 min, 12 novos, 0 erros" |

- **`off`**: nada.
- **`test` (shadow)**: roda **só a etapa 1** (zero LLM) e grava cada decisão em
  `email_triage_log` (`mailbox, uid, from, subject, bucket, matched_rule, ts`). Não cria
  `attention_item`, não entrega, não chama modelo. Ao ligar o `test`, faz um **backfill dos últimos
  `[attention.email].backfill_days` (14) dias**, para já haver o que conferir.
- **`on`**: funil completo.
- **Onde configura:** tela "Caixas vigiadas" no neo-panel (lista as credenciais de e-mail do cofre
  com o seletor `off/test/on`, contagem por bucket do `test`, lista de `direct`/`digest` com o
  motivo, botão "promover para on") e pelo chat: `email_watch_set(mailbox, mode)`,
  `email_watch_status()`, `email_rule_add(kind=vip|blocked|term, value, mailbox?)`.
- **Regra para ligar `on`:** a caixa ter passado por `test` com a lista conferida pelo Daniel. A
  tool recusa `off → on` direto e devolve "rode em test primeiro".
- `email_triage_log` tem retenção de 14 dias e guarda só remetente e assunto.

#### 7.1.2 O funil

```
a cada interval_min: UIDs > last_uid, SÓ CABEÇALHO (IMAP, custo ~0)
        │
        ▼
 STAGE 1 — rules (código, 0 LLM) ──► 4 buckets
        ├── drop .......... descarta calado; só conta (promoção, social, newsletter, marketing)
        ├── direct ........ VIP, termo forte, resposta em thread dele → STAGE 2 já
        ├── digest ........ gente de verdade, sem sinal forte → lote do fim do dia
        └── transactional . banco, entrega, GitHub, 2FA → só a contagem por remetente, no digest
        │
        ▼
 STAGE 2 — direct: 1 chamada barata POR e-mail (cabeçalho + 600 chars do corpo)
        → {"summary": "1 linha", "needs_action": bool, "due": "today|week|none"} → item, urgency 70–90
        │
        ▼
 STAGE 3 — digest: 1 chamada barata POR DIA, com o lote de TODAS as caixas (cabeçalho + 200 chars cada)
        → escolhe até 5 que merecem ser ditos e escreve o resumo → 1 item "e-mails do dia", urgency 40
```

**Stage 1 — regras, na ordem (a primeira que bate decide):**

| # | regra | bucket |
|---|-------|--------|
| 1 | remetente em `blocked`, ou reputação `junk` | drop |
| 2 | remetente em `vip`, contato do PKS, ou reputação `important` | direct |
| 3 | `In-Reply-To`/`References` batem com mensagem da pasta Enviados (thread dele) | direct |
| 4 | termo forte de `terms` no assunto/remetente (entrevista, proposta, oferta, vaga, processo seletivo, recrutador, "next steps") ou domínio de ATS (greenhouse, lever, gupy, workable, ashby) | direct ([[daniel-busca-emprego-2026-11]]) |
| 5 | Gmail Promoções/Social/Fóruns (`X-GM-LABELS`), `List-Unsubscribe`, `Precedence: bulk/list` | drop |
| 6 | domínio em `transactional_domains`, `Auto-Submitted`, `noreply@` | transactional |
| 7 | o resto | digest |

**`email_sender_reputation`** (100% código), aprendida com o que o Daniel faz **no próprio Gmail**:
as flags IMAP `\Answered`, `\Flagged` e `\Seen` dos últimos 30 dias, relidas 1x por dia, por caixa.
- Respondeu ou deu estrela 2+ vezes → `important`.
- 10+ e-mails sem abrir nenhum → `junk`.
- Perguntou ao Neo sobre o remetente, ou aceitou o item → +1 important.
- Regra fixa (`vip`/`blocked`) vence a aprendida. O painel mostra a tabela e deixa desfazer.

**Custo esperado** (medir no `test`): ~150 e-mails/dia → 0 chamadas no stage 1, ordem de 3–10 no
stage 2 e 1 no stage 3. Teto `[attention.email].llm_per_day` (20). Passou do teto, o `direct` vira
item por template ("Fulano mandou: «assunto»") e o digest ainda sai.

**Digest:** fecha às `[attention.email].digest_h` (17h) ou na primeira `arrival` depois disso.
`attention_list` adianta. **Privacidade:** a fila guarda remetente, assunto e o resumo de 1 linha;
o corpo lido nos stages 2 e 3 não é gravado.

### 7.2 Rotina: o PKS diz o que ele faz, a presence diz quando ele voltou

**Objetivo:** ele volta da academia às 14h e o Neo pergunta "e aí, como foi o treino de peito?".
Quem decide que ele voltou **da academia** é o código. O modelo recebe o fato pronto.

**1. A rotina ganha hora.** Campo `schedule` da entidade `routine`, estruturado (`value_json`):
```json
{"days": ["mon","tue","wed","thu","fri"], "start": "12:00", "end": "14:00",
 "place": "Go Treinos", "kind": "out"}
```
- `kind`: `out` (sai do Mac: academia, almoço), `focus` (está no Mac e não quer ser interrompido:
  vira BUSY) ou `sleep` (vira janela de exclusão `all`).
- **Quem escreve:** `routine_set(activity, when, place?)`, pelo mesmo parser do §6.5. O campo
  `schedule` também é **reservado** no guard do writer: o planner do PKS não grava horário de
  rotina por conta própria.
- A rotina de treino já cadastrada não tem hora. Na primeira saudação depois do deploy, o Neo
  pergunta uma vez "que horas você costuma ir pra academia?", e a resposta passa pela tool.

**2. `core/presence/routine.py`, puro:**
- `routine_for_day(pks, date) → [Window(activity, start, end, kind, place, detail)]`. O `detail`
  segue o que o PKS liga à rotina **naquele dia da semana** (segunda → `workout` "Treino de
  segunda-feira" → `label` "Peito e Tríceps").
- `returned_from(away_start, away_end, windows) → Window | None`: casa se a ausência cobre ≥ 50% da
  janela **e** a volta cai a até `[attention.routine].slack_min` (45 min) do `end`.

**3. Onde entra:**
- **Arrival:** achou → `attention_item(source=routine, trigger=arrival, urgency=40,
  ref_json={"activity":"academia","detail":"Peito e Tríceps"})`. Uma vez por rotina por dia.
- **Bom dia:** o composer recebe a rotina do dia ("hoje: academia 12h, treino de costas").
- **Gatekeeper:** `focus` = BUSY. Durante uma janela `out` a ausência é **esperada**: não vai pro
  Discord. `sleep` = janela `all`.
- **A resposta dele** ("foi bom, subi pro supino 80") segue o fluxo normal, e o aprendizado do PKS registra.

**4. Rotina observada (F6, depois de ~3 semanas de `presence_signal`):** ausências recorrentes (mesma
faixa de 30 min, mesmo dia da semana, ≥ 3 das últimas 4 semanas, sem rotina cobrindo) viram o item
"percebi que você sai seg–sex 12h–14h; é a academia?". **Só grava com o "sim" dele.**
→ **Revisto no §20.7 (25/11):** o `presence_signal` só guarda 14 dias, então as saídas vão para um
rollup próprio; e a pergunta não chuta o que é ("é a academia?"), só pergunta se é uma rotina.

## 8. Gatekeeper (`core/attention/gatekeeper.py`)

Função pura `decide(trigger, presence, items, policy, recent_contacts, now, settings) → Decision(speak, items, channel, mode, reason)`.

### 8.1 Ordem das guardas (a primeira que barra decide, e o `reason` diz qual)
1. Janela de exclusão `all` ativa → segura (entrega em `window_end`).
2. `mode == stealth` → segura (entrega na saída do stealth).
3. Presence `UNKNOWN` → não fala proativo; o push segue o fail-open do gate (§5.2).
4. BUSY → só urgência ≥ 95, e só peek **mudo** em texto.
5. Budget: `[attention].min_gap_min` (30 min) entre contatos, `max_per_hour` (2), `max_per_day` (8).
   Urgência ≥ 95 fura o intervalo, mas não o teto do dia.
6. AWAY/offline com item ≥ `contact_external.min_urgency` → canal externo (§6.4), se as guardas dele passarem.

### 8.2 Triggers
1. `first_of_day`: **sempre** vira contato (é a saudação): "bom dia" + oferta das notícias + rotina
   do dia + o que tiver na fila. Uma vez por dia.
2. `arrival`: fala se houver item com `urgency × weight ≥ [attention].arrival_threshold` (50).
3. `new_item` com ele ACTIVE: interrompe se `≥ [attention].interrupt_threshold` (75). **Exceção:**
   push do gate com ele ACTIVE sai na hora, como hoje (começamos com todas). O limiar só passa a
   valer para eles quando a F6 tiver dado de reação por classe.
4. `break`: ACTIVE de novo depois de 3–15 min de `idle`, ou fim de um turno com o Neo. Entrega o que
   passa de `arrival_threshold`.
5. `window_end` / `mode_exit`: fim de janela `all` ou saída do stealth. Um contato com o acumulado.
6. `tick` (5 min): expira itens e reavalia o que esperava sair de BUSY.

### 8.3 O que entra no contato
Ordem: `urgency × weight`, decrescente. No máximo `[attention].items_per_contact` (3) com detalhe; o
resto vira "e mais 4 coisas menores". Item `trigger=morning` só entra no `first_of_day`.

### 8.4 Aprendizado (determinístico)
`reaction`: **accepted** (respondeu, clicou num botão ou tocou o resumo em até 2 min; no `voice`,
falou de volta), **ignored** (fechou o peek, ou o Live fechou por silêncio), **missed** (saiu de novo
em < 1 min; o item volta para `pending`). Por `source` (e por `notification_class`):
`weight = clamp(0.5, 1.5, EMA(accepted=1.2, ignored=0.8))`. O painel mostra os pesos e deixa zerar.

## 9. Composer e entrega

- **Composer** (`core/attention/composer.py`): uma chamada barata recebe `trigger`, hora, `mode`,
  itens (title + line), rotina do dia e persona, e devolve 1–3 frases. No `voice`, sai frase falada
  sem markdown (mesma instrução do Live). **Fallback em template** se falhar ou passar de 6 s.
- **Entrega** pelo `ProactiveDispatcher` com `texto_literal`:
  1. grava na **sessão permanente** com `metadata={"source":"attention","attention_item_ids":[…],"attention_contact_id":…}`;
  2. `text`: peek no notch com **botões sem LLM**: `Ouvir resumo` → `player_noticias tocar` local ·
     `Ver` → abre o chat no item · `Depois` → `not_before = +1h`;
  3. `voice`: o mesmo, mais `live_start` com a saudação (§6.2);
  4. `external`: `ExternalChannel.send(title_only)`, e o item continua `pending`.
- O "sim", falado ou digitado, segue o fluxo normal do cérebro, que vê a mensagem proativa no histórico.

## 10. Fases

| Fase | Entrega | Pronto quando |
|------|---------|---------------|
| **F0 — Medir** | Sensores no Swift + `presence.rs` + `POST /presence/signal` + `presence_signal`. **Nada fala.** | 2–3 dias de sinais reais: o `unlocked` sempre chega? Existe `screen_wake` sem unlock? Qual `idle_s` separa "lendo" de "saiu"? O `mic_in_use` acusa reunião? Calibrar os limiares **com esses números** ([[feedback-medir-no-diario-antes-de-concluir]]) |
| **F1 — PresenceState** | máquina de estados + triggers + `presence_state` no metadata + timeline no painel | Testes com as sequências da F0; a timeline bate com o dia do Daniel |
| **F2 — Gate + fila + ContactPolicy** | `delivery.py` (5 produtores migrados), `attention_item`/`attention_contact`, classes, replay pulando o que está na fila; `ContactPolicy` no PKS + guard dos campos reservados + parser `when.py` + tools `contact_*`/`attention_*`; modos `stealth` e `text`; janelas de exclusão | Mac bloqueado + job termina = nenhum popup, e o unlock traz **um** contato; "fica quieto até as 15h" segura tudo até 15h e entrega o acumulado; janela 22h–7h segura em código mesmo com item urgente; com `tauri dev` parado, entrega como hoje; fila de música nunca é segurada |
| **F3 — Gatekeeper + bom dia + rotina + `voice`** | `gatekeeper.py`, composer, botões, `routine_set` + `routine.py`, `live_start` com saudação, rebaixamento `voice → text` | Primeiro unlock depois das 5h: bom dia + notícias + rotina do dia; em `voice`, o Live abre falando e a resposta cai na sessão permanente; voltar da academia → "como foi o treino de <label do dia>?" |
| **F4 — E-mail em `test`** | `email_watch`, stage 1, `email_sender_reputation`, `email_triage_log`, backfill de 14 dias, tela "Caixas vigiadas", tools `email_watch_*` | Cada caixa em `test` mostra os buckets e os motivos; o Daniel corrige VIP/blocked/terms **antes de qualquer LLM** |
| **F5 — E-mail `on` + Discord** | stages 2 e 3, teto diário; `ExternalChannel` + `DiscordWebhookChannel`, credencial no cofre, `contact_external_*` | 1 semana medindo chamadas/dia; liberação esperando com o Mac fora → mensagem no Discord só com o título, e o item entregue de novo na volta |
| **F6 — BUSY completo + aprendizado** | meeting apps, `focus`, `reaction`, pesos por source/classe, limiar por classe no gate, **rotina observada** (revista no §20.7, fase V4) | Reunião com mic ligado não recebe peek; contatos ignorados derrubam o peso; padrão de ausência vira pergunta |
| **F7 — Mais producers** | clima no bom dia (PKS→GPS), system (vigia VPS, saldo da chave), opcionalmente Google Calendar | — |
| **F8 — E2E + 1 semana** | roteiro abaixo + métricas | aceite por source, contatos/dia, bom-dia falso, chamadas de LLM/dia |

**Roteiro de E2E, para colar no chat (pedir o id da sessão em cada um):**
1. Bloquear o Mac depois das 5h e desbloquear → bom dia + oferta das notícias.
2. `fica quieto até daqui a 20 minutos` → pedir uma pesquisa longa → nada até os 20 min → um contato com o resultado.
3. `não me chama de 22h às 7h` → `quais são minhas regras de contato?` → a janela aparece resolvida.
4. `pode falar comigo por voz` → bloquear 20 min → desbloquear → o Live abre falando; responder por voz.
5. `vou pra academia de seg a sex das 12h às 14h` → num dia útil, sair às 12h e voltar perto das 14h → a pergunta do treino.
6. Caixa pessoal em `test` → `como tá a triagem da minha caixa pessoal?` → buckets e exemplos.

## 11. Riscos e gotchas previstos

- **Reload em prod** ([[neo-dev-topology-prod-tunnel]]): salvar é deploy. Nenhuma dependência
  nova no core (IMAP, cron e parser já são próprios; o webhook é um POST com `httpx`). Migrations aditivas.
- **Swift recompila no `cargo build`**, e o notch é re-assinado com o cert local
  ([[neo-notch-mic-tcc-signing]]). Observer novo não pede TCC; o "running somewhere" do CoreAudio
  não pede acesso ao mic. Conferir na F0.
- **`screenIsUnlocked` não chega em todo caminho** (Touch ID com a tela já acordada). Por isso a
  presence combina unlock **e** ociosidade: `resumed` também vale como `arrival`.
- **PKS como fonte da política:** o risco é o planner (LLM) reescrever uma regra numa conversa
  qualquer. Por isso existem os campos reservados + o guard + escrita só por tool. Teste: uma
  conversa que **menciona** horário de dormir não pode alterar `contact_windows`.
- **`voice` que fala sozinho na sala:** começa só no `first_of_day` e no `arrival` (ele acabou de
  sentar). Nunca em `new_item` de urgência média. E rebaixa para texto com mic em uso.
- **Proatividade que irrita** é o modo de falha principal. Começar conservador: o padrão é `text`,
  e o e-mail só fica `on` depois do `test` conferido.
- **Privacidade** ([[feedback-no-conversation-copies-on-vps]]): a fila e o `email_triage_log`
  guardam remetente, assunto e motivo, nunca o corpo. O Discord só recebe o título. O
  `presence_signal` não guarda título de janela. A URL do webhook fica no cofre.
- **5 usuários no banco**: todo endpoint resolve o usuário pelo token do device, nunca por "o único usuário".

## 12. Mapa de nomes (pt → código)

| conceito | código |
|----------|--------|
| presença / sinal / estado | `presence`, `presence_signal`, `PresenceState` (`away`/`active`/`busy`/`unknown`) |
| pauta / pilha | `attention_item` (fila), `attention_contact` (cada fala proativa) |
| porteiro / redator | `Gatekeeper` (`decide`), `Composer` |
| portão de notificações | `core/notifications/delivery.py: deliver()`, `notification_class` |
| modos de contato | `contact_mode`: `stealth` / `text` / `voice` |
| zona de exclusão | `contact_windows` (`scope`: `all` / `voice` / `external`) |
| canal externo | `ExternalChannel`, `DiscordWebhookChannel`, `contact_external` |
| funil de e-mail | `email_triage` (stages 1–3), buckets `drop` / `direct` / `digest` / `transactional` |
| vigia por caixa | `email_watch` (`off` / `test` / `on`), `email_triage_log`, `email_sender_reputation` |
| rotina | `routine.schedule` (`kind`: `out` / `focus` / `sleep`), `routine_set`, `returned_from` |

## 13. Decisões em aberto (do Daniel)

1. **Modo padrão** ao ligar: `text` (recomendado) ou `voice`?
2. **Stealth total?** Em `stealth`, nem urgência ≥ 95 passa, nem para o Discord (recomendado: sim, calado é calado).
3. **Caixas para começar em `test`**: a pessoal (`email-pessoal-do-usuario`), a do Neo e quais mais.
4. **Discord**: criar o canal e o webhook e me dizer o nome da credencial no cofre; e se `title_only` basta.
5. **App no login**: LaunchAgent que sobe o `tauri dev` (ou só o sensor) no login, ou aceitar que sem o app não há presence.
6. **E-mail**: lista inicial de VIP, blocked e terms além dos de vaga; o digest às 17h serve?
7. **Rotina e janelas iniciais**: horário da academia, outras saídas fixas (almoço?), sono, e janelas de `focus`.
   Dá para falar direto ao Neo quando a F2/F3 subir, mas uma lista inicial ajuda a semear.

## 14. F0 — o que foi feito (24/11)

**Caminho:** `NeoNotchHost.swift` (`PresenceMonitor` + `MicUsage`) → stdout `{"type":"presence",…}` →
`notch_host.rs` → `services/presence.rs` → `POST /api/v1/presence/signal` (`api/routes/presence.py`) →
`core/presence/signals.py` → tabela `presence_signal` (migration `k4l5m6n7o8p0`).

| Peça | O quê |
|------|-------|
| Swift | eventos do sistema (§3.1); ociosidade por `.hidSystemState` (só input de hardware); `idle` ao passar de `idle_emit_s` e `resumed` com a **duração exata da pausa** (do último input antes ao primeiro depois, independe do passo); amostra em `idle_sample_s` (2 s) enquanto ocioso; `context` quando mic ou tela cheia mudam; `heartbeat` depois de `heartbeat_s` sem sinal (e um na partida) |
| Rust | `app_opened` no boot; descarta só a repetição idêntica; lote com `X-Device-Token`; buffer em memória (`buffer_max`, o mais velho sai) com reenvio 15 s → 120 s; aplica a config da resposta e repassa ao notch (`presence_config`, reenviada quando o notch sobe) |
| Core | só aparelho pareado (401 sem token, em qualquer modo de auth); eventos e chaves de contexto em lista fechada (título de janela/URL nunca entram); `late` pelo relógio do core (`stale_signal_min`); poda de `retention_days` junto com a gravação, 1x por hora |
| Config | `[presence]` no `neo.toml` volta em **toda resposta**: o desktop não tem constante própria além dos padrões de partida |
| Flag | `NEO_PRESENCE_ENABLED` (padrão off). Off → `enabled=false`, o desktop descarta e só pergunta de novo depois de `heartbeat_s` |

**Desvios do texto do plano, medidos:**
- **Mic por processo, não `DeviceIsRunningSomewhere`.** Aquele só diz "alguém", e o alguém é quase
  sempre o próprio Neo (o sidecar da wake word fica com o mic aberto) ou o **`com.apple.CoreSpeech`
  (`corespeechd`, o "E aí, Siri"), que aparece com o mic aberto em parte do tempo** (24/11: presente
  às 11h, ausente depois do sono das 11h38). A lista de
  processos do CoreAudio dá pid + bundle id **sem pedir permissão**. O que é do Neo (o notch, o app
  que o subiu e os descendentes dele) vira `neo_mic`; o resto vai cru em `mic_users`. Quem decide
  que `CoreSpeech` não é reunião é a F1 (lista no `neo.toml`), não o sensor.
- **Live dentro do app (webview):** a captura é do processo de áudio do WebKit, que talvez não
  descenda do app; por isso o contexto leva `neo_live` à parte. Conferir nos dados da F0.
- **Sem fusão `screen_wake` + `unlocked`** no Rust (acima).

**Primeira medição (24/11, 11h38 → 11h42, fechar e abrir a tampa):** `screen_sleep` → `locked` →
`system_sleep` no mesmo segundo; na volta `screen_wake` + `system_wake` e o `unlocked` 2 s depois;
`resumed` 10 s depois, no primeiro toque. Todos chegaram ao core em até 1 s (a rede voltou antes do
unlock), nenhum `late`.
- **O contador de ociosidade do macOS (`.hidSystemState`) NÃO anda com o Mac dormindo:** 610 s ao
  dormir, 617 s ao acordar 4 min depois. O `resumed` está certo (880 s) porque a pausa é medida no
  relógio de parede (`idleSince` → primeiro input). **Na F1: ausência = diferença de `device_ts`,
  nunca o `idle_s` de um sinal pós-sono.**
- O `unlocked` veio com `idle_s` 619 (desbloqueio sem input contado: Touch ID/Watch). Por isso a
  chegada da F1 não pode exigir input junto do unlock.

**Ligar a medição (uma vez):**
```sh
ssh contabo-neo 'docker exec neo-core alembic upgrade head'          # cria presence_signal
# .env da RAIZ: NEO_PRESENCE_ENABLED=true, depois:
ssh contabo-neo 'cd ~/Documents/projects/neo && docker compose up -d --no-deps neo-core'
```
O desktop já manda (está no `tauri dev`); com a flag off, o log mostra
`[presence] NEO_PRESENCE_ENABLED desligado no core`.

**Conferir que está gravando (minutos depois):** bloquear e desbloquear o Mac, e
`docker exec neo-postgres psql -U neo -d neodb -c "select event, device_ts, idle_s, context_json->>'frontmost_app' from presence_signal order by id desc limit 10"`.

**Relatório (depois de 2–3 dias):** `docker exec neo-core python3 scripts/presence_report.py --days 3`.
Responde as perguntas da F0: unlock sem wake e wake sem unlock; pausas por faixa **com** e **sem**
bloqueio (o limiar de `away` da F1 sai daí); pausa com bloqueio cuja volta não teve `unlocked`;
episódios de mic aberto por outro app com o app em frente; buracos > 30 min sem sinal.

## 15. F1 — o que foi feito (24/11)

**Código:** `core/presence/state.py` (máquina pura: `Machine.feed/advance`, `replay`, `segments`,
`combine`), `core/presence/tracker.py` (estado ao vivo por usuário + `timeline`), rotas
`GET /api/v1/presence/state` e `GET /api/v1/presence/timeline?day=AAAA-MM-DD` (`require_owner`), linha
"Presença" no diário do turno (`AIService._log_presence`), tela **Presença** no painel
(`neo-panel/src/PresencePanel.tsx`, em Diagnóstico). Testes: `tests/test_presence_state.py`, com o
**dia real da F0** (29 sinais) reproduzido transição por transição.

**Regras que vieram dos dados da F0, não do papel:**
- **Bloqueado é um fato à parte do estado.** `resumed` chega com o Mac bloqueado (mexer no mouse na
  tela de bloqueio). Só `unlocked`/`session_active` desfazem.
- **`heartbeat` nunca é chegada.** Com o Mac "dormindo" desde 12h23 chegaram heartbeats às 12h33 e
  12h49 (*dark wake*).
- **A saída é o último input, não a hora do lock.** O Mac bloqueou sozinho às 12h23 depois de 18 min
  parado: a ausência começou às 12h05. Como o idle do macOS para no sono e o Touch ID não zera, a
  hora da saída nunca recua para antes da última transição.
- **Ocupado não vira ausente por ociosidade** (vídeo em tela cheia, reunião ouvindo); quando deixa de
  estar ocupado, a pausa recomeça dali.
- **`unknown` só a partir de presente** (estava aqui e os sinais pararam). Saiu e bloqueou: o silêncio
  é esperado, continua `away`.
- **`first_of_day`** = a primeira volta do dia (depois de `day_starts_h`) que seja chegada de verdade
  (≥ `arrival_min` fora) **ou** cuja ausência atravesse o início do dia. Uma vez por dia. Sinal
  atrasado (`late`) dispara o gatilho marcado `late` (não fala) e **consome** o bom dia.
- **Ocupado** = mic aberto por app fora de `mic_ignore` (o `corespeechd` liga e desliga sozinho),
  tela cheia, app em `meeting_apps` em frente, ou Live aberto (`neo_live`).

**Estado ao vivo:** uma `Machine` por aparelho em memória. O core roda `--reload`, então antes de usar
um usuário a máquina é refeita de `presence_signal` das últimas 36 h (o que também lembra se o bom dia
já saiu). A rota chama `ensure` **antes** de gravar o lote (senão ele seria aplicado duas vezes). Falha
do tracker nunca derruba a gravação: o log é a fonte.

**F1 só registra.** Gatilho vai para o log do core: `[presence] gatilho first_of_day às … (fora 54 min)`.
O diário do turno ganha `### Presença` com uma linha (`ativo desde 12:59; último gatilho: …`) — no
diário, **não no prompt**: o que o cérebro vê é decisão da F3.

**Limiares (`[presence]` no neo.toml), todos PROVISÓRIOS:** `away_idle_s` 300, `arrival_min` 15,
`signal_valid_min` 30, `day_starts_h` 5, `meeting_apps`, `mic_ignore`. Fuso: `SCHEDULER_TIMEZONE`.
**Primeira leitura (24/11):** pausas de 7, 10 e 13 min sem bloquear (provavelmente lendo a resposta de
um agente) viraram `away` com 300 s. O relatório da F0 decide se o limiar sobe; mudar o toml basta.

**Ficou para depois:** "turno do Neo em andamento" como BUSY (o core sabe; entra no gate da F2, onde
importa) e janela de rotina `focus` (F3).

## 16. F2 — o que foi feito (24/11)

**Modo `NEO_ATTENTION_MODE`** (`off` | `shadow` | `on`, padrão `off`; exige `NEO_PRESENCE_ENABLED`) em vez
do `NEO_ATTENTION_ENABLED` do plano: o mesmo degrau do portão de auth, medir antes de segurar. `off` =
envio de sempre; `shadow` = envia, mas grava em `attention_item` (status `shadow`) o que TERIA segurado;
`on` = segura e entrega na volta.

**Ponto único:** `core/notifications/delivery.py: deliver()`. O produtor continua gravando a
`user_notification` e montando a mensagem; só o "enviar" passou para lá, **pelos mesmos canais de antes**
(a liberação nunca usou o broker; o WhatsApp sem missão nunca usou o WebSocket). Erro no portão = envia.
Produtores migrados — **7, não 5**: jobs (`dispatcher._fanout`), liberação (`release/notify._push`, 3
usos), suporte (`suporte/merge.py`, usa o `_push` da liberação — o plano não o conhecia), WhatsApp
(`pipeline._notify`, `executor` card "Aprovar mensagem", `api/routes/whatsapp`) e eventos (fila de
música, `realtime`). Ficam de fora: os envios de teste (`/debug/test-notification`) e as notificações
que só gravam linha sem push ao vivo (missão concluída/falhou/atualização do WhatsApp).

**Ordem das guardas** (`core/attention/gate.py`): `realtime` → janela `all` → `stealth` → presença
`unknown` (envia) → `away`/`busy` (segura) → `active` (envia). Janela e silêncio vêm ANTES do fail-open
(o §5.2 tinha o contrário): com o app fechado, o reenvio ao reabrir furaria o silêncio pedido.

**A volta** (`core/attention/release.py`): quando ele está disponível (presente, fora de janela e de
silêncio), sai **um contato** por template ("Enquanto você estava fora: • …"; o redator com LLM é da F3),
salvo na conversa aberta do desktop (`metadata.source=attention`), e **cada notificação segurada entra no
chat em silêncio** (`payload.attention_quiet`: o desktop põe a bolha sem popup nem notch) — o resultado
inteiro de um job não some. Exceção: `awaits_owner` (liberação, aprovar mensagem) volta COM popup, porque
o card com os botões é o jeito de agir. Quem chama: a rota de presença a cada lote (`arrived` quando a
máquina disparou chegada), as tools que tiram o silêncio ou uma janela, e o laço (`[attention].tick_s`).
O desktop não usa o stream gRPC de notificações; mesmo assim o replay dele (`get_pending_notifications`)
pula o que tem `held_by`.

**Política de contato no PKS** (`core/attention/policy.py`): entidade `preference` "Preferências de
contato do Neo", campos `contact_mode` e `contact_windows` (json). **Reservados**:
`core/pks/reserved_guard.py` barra no `writer.py` qualquer operação do planner que toque esses campos ou a
entidade (no molde do `ledger_guard`). Padrão sem nada gravado: `[attention].default_mode` (`text`, §13.1).
Silêncio total, nem urgência fura (§13.2).

**Parser** (`core/attention/when.py`): faixas ("de 22h às 7h", "seg a sex das 12h às 14h", "fim de
semana", "terça e quinta das 2 às 4 da tarde") e prazos ("até as 15h", "até amanhã às 8h30", "daqui a
20 minutos", "por meia hora"). Não entendeu = `WhenError` com dica; janela de 24 h × 7 exige confirmação.

**Tools** (`modules/attention/`, destravadas pela skill `skills/contato` por palavra-chave):
`contact_mode_set`, `contact_window_add`, `contact_window_remove`, `contact_policy_get`, `attention_add`
(lembrete para a próxima chegada), `attention_list`, `attention_dismiss`. **HTTP** (para o seletor do
notch/painel na F3): `GET /api/v1/attention/policy`, `PUT /api/v1/attention/mode`, `GET /api/v1/attention/items`.

**Banco:** migration `l5m6n7o8p9q1` (`attention_item`, `attention_contact`, `user_notification.held_by`).
**Roda ANTES do código:** o modelo `UserNotification` ganhou `held_by`, e sem a coluna toda consulta de
notificação quebra. `[attention]` no neo.toml: `tick_s`, `items_per_contact`, `item_ttl_h`,
`window_bypass_classes`, `default_mode` e as urgências por classe.

**Ficou para a F3:** o modo `voice` (por ora sai em texto), o redator, o "turno do Neo em andamento"
como BUSY, o seletor no notch e o `contact_external` (Discord, F5).

## 17. Teste rápido e o Amphetamine (24/11)

**Testar sem esperar.** Bloquear o Mac 16 min para ver uma chegada é lento demais. Agora:
- `POST /api/v1/presence/simulate` `{"event":"leave"}` / `{"event":"return","away_min":16}`: sinal
  SIMULADO (`context.synthetic`) pelo mesmo caminho (log → máquina → entrega da fila). A volta finge
  `away_min` minutos fora, então a chegada e o contato saem na hora. Simulação nunca é (nem consome) o
  bom dia de verdade; uma entrada real depois de uma pausa desfaz uma saída simulada esquecida
  (`Machine.synthetic_lock`); o relatório de calibração ignora os simulados.
- `POST /api/v1/attention/test` `{"notification_class":"result"}`: notificação de teste pelo `deliver()`
  de verdade; devolve se segurou ou enviou, e por quê. `GET /api/v1/attention/contacts`: os últimos contatos.
- Tela **Presença** › "Testar sem esperar": os mesmos botões, a fila e os últimos contatos.
- `scripts/attention_e2e.py`: o roteiro inteiro (saída → resultado segurado → volta com resumo →
  resultado enviado), **1,7 s** na primeira rodada, com o popup e a bolha aparecendo no Mac.

**O Amphetamine** (mantém o Mac acordado) segura `PreventUserIdleSystemSleep` e
`PreventUserIdleDisplaySleep`. Efeito: o Mac não apaga a tela nem dorme sozinho, então **não bloqueia
sozinho** — a saída só é vista pela ociosidade (`away_idle_s`) ou se ele bloquear/fechar a tampa. As
travas NÃO zeram o contador de ociosidade: medido por 2,5 min às 18h16, o idle subiu até 191 s sem
nenhuma entrada (cursor, tecla, clique, rolagem). O "mover o cursor" dele não estava ligado.

**Achado em aberto:** das 17h17 às 17h48 alguma entrada de hardware chegou a cada ~61 s (pares
`idle`/`resumed` de 61 s, regulares como relógio). Com isso o Neo o viu ATIVO o tempo todo, e um
resultado de tarefa às 17h23 saiu como popup (`presence:active`). O registro de energia do macOS não
mostra ninguém declarando atividade nessa janela (só o `rcd` às 16h56). Para pegar a causa da próxima
vez, o `resumed` agora leva `resumed_by` (`move`/`key`/`click`/`scroll`/`other`): se for só `move`
em intervalo fixo, é cursor fantasma, e a F1 passa a não contar movimento puro como volta.

**Dois consertos achados no mesmo dia:**
- **Sinal duplicado** (`app_opened` gravado 2x): o core gravou durante um reload, a RESPOSTA se perdeu e o
  buffer do desktop reenviou. O `record()` agora é idempotente (mesmo usuário, aparelho, evento e
  `device_ts` não grava de novo), com `CAST` explícito em todo parâmetro do `INSERT … SELECT` (sem tipo,
  o Postgres os toma por texto e a coluna `uuid` recusa).
- **App em frente vazio** logo depois que o notch sobe: era o PRÓPRIO Neo em frente — em `tauri dev` ele é
  um binário solto, sem bundle id. O sensor cai no nome do processo (`localizedName`), e usa o dono da
  janela da frente (`CGWindowList`, sem ler título) quando o `NSWorkspace` ainda não respondeu.

## 18. F3 — recorte, desenho e o que foi feito (24/11)

A F3 do §10 é grande e mexe em três lugares (core, Rust, Swift). Sai em **três entregas**, cada uma
testável sozinha, nesta ordem:

| Etapa | O quê | Onde | Pronto quando |
|-------|-------|------|---------------|
| **F3a — Gatekeeper + redator + bom dia** | `core/attention/gatekeeper.py` (puro), `composer.py` (modelo barato + template), `release.py` passa a perguntar ao gatekeeper; bom dia com a edição das 6h; orçamento de contatos; turno do Neo = ocupado (+ gatilho `break`); botões no contato e rotas de reação; bom dia simulado | core | 1º unlock do dia → "bom dia" + oferta das notícias + o que tiver na fila; contato não sai em menos de `min_gap_min`; resultado de tarefa no meio de um turno espera o fim do turno |
| **F3b — Rotina** | `core/presence/routine.py` (puro), tool `routine_set`, campo `schedule` reservado, item `routine` na chegada, rotina do dia no bom dia, `focus` = ocupado, `sleep` = janela `all` | core | "vou pra academia de seg a sex das 12h às 14h" grava a hora; voltar perto das 14h → "como foi o treino de <label do dia>?" |
| **F3c — `voice` e botões no desktop** | contato com `payload.attention_voice` → `notch_host::live_greet` → o notch fala a saudação e já escuta; ações `attention_news` (toca o player local) e `attention_later` no Rust | desktop | em `voice`, o Live abre falando e a resposta cai na conversa aberta; "Ouvir resumo" toca as notícias sem LLM |

### 18.1 Gatekeeper (`decide`, puro)

Entra: gatilho, presença (estado + motivos de ocupado), turno do Neo em andamento, itens pendentes,
política, horários dos contatos recentes, relógio, se o bom dia está devido. Sai:
`Decision(speak, item_ids, mode, muted, reason, downgrade)`. Ordem (a primeira que barra decide):

1. janela `all` → segura; 2. `stealth` → segura; 3. `away` → segura (canal externo é F5);
4. `busy` (inclusive turno do Neo) → só item com nota ≥ `urgent_threshold`, em texto **mudo**;
5. itens elegíveis pelo gatilho do item: `morning` só no bom dia, `arrival` só se houve chegada
   depois do último contato, `any` sempre;
6. fala? bom dia → sempre; senão, algum item com nota ≥ `arrival_threshold`. Item menor pega carona no
   próximo contato (ou expira);
7. orçamento (fora o bom dia): `min_gap_min` desde o último contato e `max_per_hour` (urgente fura os
   dois), `max_per_day` (ninguém fura). Barrado = continua na fila; o laço tenta de novo;
8. modo: o da política; `voice` rebaixa para `text` se o gatilho não estiver em `voice_triggers`
   (só bom dia e chegada: o Neo não fala sozinho na sala no meio do trabalho), ocupado, janela
   `voice` ou presença `unknown`. O `reason` diz o porquê.

Nota de um item = `urgency × weight`; `weight` = 1 até a F6 (aprendizado).

### 18.2 Desvios do papel, e por quê

- **Notícias: consulta, não produtor.** O bom dia olha o último job `noticias` da agenda concluído hoje
  ("24 fontes, 18 tópicos, áudio de 295s"). Sem acoplar o despachante de jobs à fila; o item
  `morning` continua existindo para outros produtores.
- **`arrival_threshold` = 40, não 50.** Com 50, resultado de tarefa ok (45) nunca abriria contato na
  volta — regressão do que a F2 já faz em prod. Fica no toml.
- **Bom dia devido**: o gatilho `first_of_day` saiu (não atrasado, não simulado) e ainda não houve
  contato de bom dia hoje. Segurado (janela, silêncio, ocupado), ele sai no próximo momento livre, até
  `greeting_max_delay_min` depois da chegada; passou disso, vira contato comum.
- **Turno do Neo = ocupado, menos para `awaits_owner`.** Card de liberação nasce DENTRO do turno e é o
  que destrava o turno: segurar seria travar. O resto (resultado, mensagem) espera o fim do turno, e o
  fim do turno é o gatilho `break`. Só conta turno vindo do desktop/notch (stream gRPC), com teto
  `turn_busy_max_min`.
- **Redator num slot próprio** (`attention_composer`, Settings › Modelos), padrão Haiku 5.5 pelo
  OpenRouter: escreve prosa curta em pt-BR rápido e barato. O MiniMax do classificador tem raciocínio
  obrigatório (p50 2,5 s, cauda > 6 s) e estouraria o prazo. Falhou, demorou mais que
  `composer_timeout_s` ou devolveu algo fora do formato → template. Recebe só título + linha de cada
  item (nunca corpo de e-mail).
- **O cérebro vê o contato pelo histórico**, não por nota nova no prompt: o contato é gravado na
  conversa aberta como mensagem do Neo. "sim" depois de "quer ouvir as notícias?" já tem contexto.
- **TTS fora do ar**: o core não sabe (o monitor de engines é do desktop). O notch mostra o texto se a
  fala falhar (`voice.onError`).

### 18.3 O que foi feito (24/11)

**Core (F3a + F3b):**
- `core/attention/gatekeeper.py` (puro: `decide`, `greeting_due`, `arrived_since`), `composer.py`
  (template + slot `attention_composer`, Haiku 5.5: 0,8–2,7 s medidos em prod), `facts.py` (edição
  das 6h pelo job da agenda, primeiro nome do dono no PKS).
- `release.py`: o contato passa pelo porteiro e pelo redator; bom dia com botão **Ouvir resumo**
  (`attention_news`) e a skill `noticias` ARMADA na conversa por 2 turnos (`extra_metadata.active_skill`:
  um "sim" à oferta não casa palavra-chave nenhuma); **Depois** (`attention_later`) quando há itens;
  ocupado+urgente sai mudo (`config.play_sound=false`); `voice` leva `payload.attention_voice`.
  O laço visita também quem mandou sinal nas últimas 24 h (bom dia segurado sem item na fila).
- **Orçamento só para o proativo puro**: item DEVIDO (`notification`, `reminder`) fura intervalo e
  tetos — notificação segurada é push adiado; sem isso a F3 atrasaria o que a F2 já entregava.
- Turno do Neo: `core/presence/turns.py`, marcado no `ExecuteTask` do gRPC (desktop e notch); o fim do
  stream chama a fila com `break`. Portão: segura `result`/`message`, nunca `awaits_owner`.
- Rotina: `core/presence/routine.py` (puro) + `routine_store.py` (PKS). Tools `routine_set` /
  `routine_clear` (skill `contato` v2); `schedule` reservado no `reserved_guard`; rotina `sleep` vira
  janela `all` derivada (origem "rotina", não é regravada nem removível pela tool de janela); `focus` =
  ocupado no portão e no porteiro; na chegada, `returned_from` cria o item do "como foi?" (1 por rotina
  por dia, `dedup_key routine:<id>:<dia>`). Rotina de treino SEM hora: o bom dia pergunta a hora uma vez
  (a cada 30 dias no máximo). Em 24/11 as duas rotinas de treino do PKS estão sem hora.
- Rota `POST /api/v1/attention/contacts/{id}/action` (`news`/`open`/`later`/`dismiss`, token do aparelho):
  grava `reaction` e, no "Depois", devolve os itens à fila por `later_min`.
- Bom dia simulado: `POST /api/v1/presence/simulate {"event":"return","away_min":20,"greeting":true}`
  (marcado `simulated` no `decision_reason`; não consome o bom dia de verdade).
- `[attention]` no neo.toml ganhou: `arrival_threshold`, `urgent_threshold`, `min_gap_min`,
  `max_per_hour`, `max_per_day`, `voice_triggers`, `greeting_max_delay_min`, `turn_busy_max_min`,
  `composer`, `composer_timeout_s`, `composer_max_chars`, `later_min`, `urgency_routine`,
  `routine_slack_min`, `routine_min_cover`.
- Testes: `tests/test_attention_f3.py` (26). Suíte: 5584 passam.

**Desktop (F3c):** `websocket.rs` — contato com `attention_voice` → `notch_host::live_greet(texto)`
(`{"type":"live_start","greeting":{"text"}}`); o popup sai também (botões; fica se a voz falhar).
`NeoNotchHost.swift` — `LiveSession.greet` abre o Live e fala a saudação como resposta de turno; a captura
que sobe DEPOIS da fala começar nasce muda (`micMuted = speaking`), senão o Neo transcreveria a própria
voz. `commands/mod.rs` — `attention_news` toca o player local (`noticias_player::run tocar`) e registra a
reação; `attention_later` chama a rota de ação. `cargo test --lib`: 152 passam.

**Não feito na F3 (fica para depois):** seletor de modo no notch/tray (a rota `PUT /attention/mode` já
existe); nota de presença no prompt (o contato no histórico bastou); `ignored` quando o Live fecha por
silêncio (aprendizado é F6).

## 19. Onde o Neo fala sozinho: canal "Neo" fixo × conversa da tarefa (fusão com a agenda) — SUBSTITUÍDO (25/11)

> **Substituído por `docs/canais-plan.md`** (25/11): o Daniel redefiniu os canais como agregadores de
> sessões em blocos (#geral, que também é o Live, e #agenda). Daqui vale o diagnóstico do §19.1; o
> canal único com histórico cortado no dia (§19.3–§19.6) e as decisões do §19.7 foram trocados pelo
> modelo de blocos (`canais-plan.md` §3–§7 e §13).

Cruza este plano com `docs/agenda-conversa-por-tarefa-plan.md` (revisão 1). Nada implementado.

### 19.1 O problema, medido no código

- **O contato da F2/F3 cai em qualquer conversa.** `release.py` grava em `sessao_do_desktop()` = a
  conversa desktop ativa mais recente. O bom dia entra no meio da conversa sobre o port do GTA e vira
  contexto dela.
- **As notificações seguradas também.** Elas voltam como `chat_message` "em silêncio", e o
  `ChatPage.tsx` (handler `onNotification`) põe **todo** `chat_message` na conversa aberta, sem olhar
  `payload.session_id`. É o D4 da agenda. O resultado de tarefa agendada ainda vem com `session_id` vazio.
- **A resposta por voz vai para outro lugar.** O Live aberto pela saudação manda o turno para
  `state.session_id` (a conversa aberta no desktop), que não é necessariamente a sessão em que o contato
  foi gravado.

É a mesma doença que a agenda diagnosticou: o Neo fala "em qualquer sessão".

### 19.2 As três saídas

| opção | a favor | contra |
|-------|---------|--------|
| **A. conversa aberta** (hoje) | um "sim" ali tem contexto | suja o assunto da conversa; contradiz a decisão 6 da agenda (bolha só na dona) |
| **B. sessão nova por contato** | isolado | 5–8 conversas novas por dia na lista; a resposta precisa achar a sessão; nenhuma continuidade entre dias |
| **C. canal fixo "Neo"** (o `#geral` do Discord) | um lugar previsível; a resposta tem contexto; casa com "tarefa = conversa própria" da agenda | conversa infinita: o contexto do turno precisa ser cortado pelo código (como o §3.2 da agenda) |

**Recomendação: C.** A agenda já escolheu o modelo "cada coisa tem a sua conversa e nada cai na
aberta"; o canal é a peça que falta para o que não pertence a conversa nenhuma.

### 19.3 O modelo fundido

Três lugares, uma regra de entrega:

- **Canal "Neo"**: um por usuário, fixo, nunca expira. Tudo que o Neo diz SOZINHO e não pertence a uma
  conversa: bom dia, "enquanto você estava fora", "como foi o treino?", lembrete da volta, digest de
  e-mail (F4/F5), alertas do sistema (F7).
- **Conversa da tarefa** (agenda F1): o resultado de cada disparo.
- **Conversa de origem**: o resultado de um job que ele pediu numa conversa volta para ela
  (`job.session_id`), como o core já faz.
- **A regra de entrega** é a decisão 6 da agenda, generalizada: a bolha só entra na conversa dona; fora
  dela, sai popup/notch e uma marca de não lido no lugar dono.

| o quê | gravado em | aparece como |
|-------|-----------|--------------|
| bom dia, volta, rotina, lembrete, digest | canal Neo | popup/notch (ou Live em `voice`); não lido no canal |
| resultado de tarefa agendada | conversa da tarefa | popup/notch; marca no filtro Agenda |
| resultado de job pedido numa conversa | a conversa de origem | popup; bolha só se ela estiver aberta |
| o que o portão segurou (qualquer dos dois acima) | continua na conversa dona | **uma linha** no contato do canal, com link para a dona |
| card que espera decisão (`awaits_owner`) | o dele | popup com botões, sempre |
| fila de música (`realtime`) | — | na hora |

**Contato com links**: "Enquanto você estava fora: • Portwatch: XCL subiu ↗ • Pesquisa de notebooks
pronta ↗". O item da fila já guarda `ref.session_id` (o `deliver()` grava); com a agenda F1 ele deixa de
ser vazio. A mensagem do canal leva `metadata.attention_links: [{label, session_id}]`, e o desktop
desenha um chip que dispara `neo-load-session` (o Histórico da tarefa ou a conversa de origem).

### 19.4 O canal de volta

- **Voz.** A saudação leva o `session_id` do canal: `{"type":"live_start","greeting":{"text","session_id"}}`.
  A `LiveSession` do Swift guarda esse id enquanto aquele Live estiver aberto, o evento `prompt` o leva
  junto, e o `run_agent_message` do Rust aceita a sessão por parâmetro em vez de `state.session_id`.
  Fechou o Live, acabou o vínculo. O Live da wake word continua indo para a conversa aberta (§19.7.4).
- **Texto.** O clique no popup ou no notch abre o canal (`neo-load-session`). Responder ali é um turno
  normal, com contexto. A skill armada (notícias, §18.3) é armada na sessão do canal.
- **Resposta no lugar errado** ("sim" digitado na conversa do GTA). Duas saídas:
  - **(a)** nada: o Neo pergunta "sim o quê?";
  - **(b)** uma nota montada pelo código no turno de qualquer conversa, até `open_question_min` depois
    de um contato do canal que terminou em pergunta (oferta das notícias, "como foi o treino?") ainda
    sem resposta: "Há 3 min, no canal Neo, você perguntou: …".

  Recomendo começar por (a) e medir: (b) é barato se acontecer.

### 19.5 Contexto do turno no canal (conversa infinita)

Vale a regra do §3.2 da agenda: **o turno nunca recebe meses de histórico bruto.** No canal, o turno
recebe:

- o histórico desde o início do dia (`day_starts_h`), com teto de `[attention].channel_history_max`
  mensagens (`get_history` ganha um `since`);
- um bloco montado pelo código ("Hoje no canal"): os contatos do dia, o que ainda está na fila e a
  pergunta em aberto.

A continuidade entre dias ("ontem você disse que o treino foi bom") vem do PKS, que aprende com a
resposta dele pelo caminho normal, e não do histórico do canal.

### 19.6 Onde o canal aparece no desktop

```
┌ Conversas ────────────────┐┌─ Neo ─────────────────────────────── avisos e conversa do dia ┐
│ ◉ Neo                  2  ││ ── hoje, 25/11 ──                                             │
│ ───────────────────────── ││ 07:42  Bom dia, Daniel! As notícias de hoje estão prontas      │
│   port do GTA 6           ││        (18 assuntos, 5 min). Quer ouvir? Hoje: academia 12h–14h│
│   planilha do mercado     ││        (Perna).                       [ Ouvir resumo ]         │
│   currículo inglês        ││ 07:43  você: sim                                              │
│   …                       ││ 14:06  E aí, como foi o treino de Perna? Enquanto você estava │
│                           ││        fora: • Portwatch: XCL subiu ↗  • Pesquisa pronta ↗     │
└───────────────────────────┘└───────────────────────────────────────────────────────────────┘
```

- **Na lista**: o canal fica fixo no topo da coluna de conversas, com contador de não lidos. As
  conversas de tarefa continuam fora da lista (botão Histórico, revisão 1 da agenda).
- **No core**: uma sessão `service="neo-desktop-tauri"` com `extra_metadata.channel="neo"`, criada
  pelo código na primeira vez (`core/attention/channel.py: channel_session(db, user_id)`).
  - o serviço desktop dá a permanência que já existe (`_is_user_owned_chat`) e a presença na lista;
  - `/desktop/sessions` devolve o canal com `pinned: true`, sempre primeiro;
  - `sessao_do_desktop()` passa a ignorar o canal, que não é "a conversa aberta";
  - "Novo chat" nunca cria nem troca o canal;
  - apagar o canal = esvaziar.

### 19.7 Decisões para o Daniel

1. Canal fixo (C)? E o nome: "Neo" ou "Geral"?
2. No topo da lista de conversas (recomendado) ou como filtro na coluna da direita, ao lado de Agenda?
3. Resposta no lugar errado: (a) começar sem nada (recomendado) ou (b) já com a nota da pergunta em
   aberto?
4. "Ei Neo" sem saudação: continua na conversa aberta (recomendado) ou vai para o canal quando a janela
   principal não está na tela?
5. Contexto do canal: só o dia (desde as 5h) com teto de 30 mensagens (recomendado)?
6. Resultado de tarefa entregue na hora (não segurado): também ganha uma linha no canal (o canal vira o
   "feed" de tudo), ou só popup + marca na Agenda (recomendado: o canal só recebe o que o porteiro
   decidiu falar)?

### 19.8 Ordem, encaixando os dois planos

1. **Agenda F1** (core): conversa da tarefa e `session_id` no payload. Sem isso os links do canal
   apontam para o nada.
2. **Regra da bolha** (desktop): `chat_message` só na conversa dona. É pré-requisito dos dois planos e
   vale a pena adiantar, porque a F2/F3 já empurra notificação segurada para a conversa aberta.
3. **Presence F3d — canal Neo**:
   - core: `channel_session`, contato gravado no canal, links, skill armada no canal, contexto cortado;
   - desktop: item fixo na lista e chips de link;
   - Rust/Swift: Live da saudação preso ao canal.
4. **Agenda F2–F4** (memória e estado, Histórico e marca de novo, tools e painel).
5. **E2E juntos**: bom dia no canal → "sim" por voz no canal → tarefa da agenda segurada durante a
   ausência → linha com link no contato da volta → o link abre o Histórico da tarefa.

Até o passo 3, o comportamento da F3 em prod continua o do §18: o contato cai na conversa desktop mais
recente.

## 20. Volta longa, retomada do trabalho, uso de apps e rotina genérica (25/11) — SÓ PLANO

Pedido do Daniel (25/11):
- o Neo parou de cumprimentar quando ele passa muito tempo longe;
- ele sai deixando sessões do Claude Code e do Antigravity abertas, e na volta o Neo devia lembrar o
  que ele estava fazendo ("e aí, vai continuar a implementação X?");
- medir o uso de apps de trabalho (Figma, Adobe…) pelo tempo de uso;
- **tudo o mais determinístico possível**, código comum;
- volta longa = **40 min** por enquanto;
- voltando de uma rotina conhecida, isso entra na conversa **de um jeito natural, não robótico**;
- o Neo é **genérico**: nada no código ou no prompt pode supor o perfil do Daniel (academia, treino).
  Ele pega o resumo da vida da pessoa, não procura uma coisa específica.

### 20.1 O que foi medido (25/11)

**Volta com a fila vazia = silêncio, por desenho.** Fora do bom dia, o porteiro só fala com item de
nota ≥ `arrival_threshold` (`gatekeeper.py`, `nothing_to_say`). O `_SYSTEM` do redator proíbe
cumprimentar fora do `first_of_day` e proíbe "bem-vindo de volta". As voltas de 25/11 (logs do
neo-core + `attention_contact`):

| volta (local) | fora | resultado |
|---------------|------|-----------|
| 08:02 | 7h32 | bom dia ✅, mas pelo template: a chave do OpenRouter estourou o limite (US$ 23) às 08:02. Caiu no bloco do #geral |
| 08:31 | 17 min | calado (`nothing_to_say`) |
| 09:55 | 27 min | calado |
| 14:36 | 2h43 | só o item do Portwatch, sem saudação |
| 17:13 | 32 min | calado |
| 19:42 | 40 min | calado |
| 22:14 | 58 min | calado |

Com o limite de 40 min, as voltas das 19:42 e das 22:14 teriam falado, e a das 14:36 teria saudação +
retomada.

**O app em frente não é registrado a cada troca.** O Swift só atualiza `frontmostApp` na
`didActivateApplicationNotification`, e o valor vai no próximo sinal. O `context` só sai quando o mic
ou a tela cheia mudam. Em 24 h foram 46 `context` e 57 `heartbeat` (a cada 10 min). Dá para saber
"que app estava em frente às 22:20", mas não "quanto tempo ficou no Figma". → a V2 precisa de um
acumulador no Mac. Apps vistos em 24 h: Brave 115 sinais, `com.apple.loginwindow` 89, VSCode 58,
`neo-desktop` 30, Edge 23, Antigravity 15.

**Fontes das sessões de agente no Mac** (conferidas em 25/11):
- **Claude Code:** `~/.claude/sessions/<pid>.json` (`status` busy/idle, `statusUpdatedAt`, `name`,
  `cwd`) + o jsonl (`ai-title`, `last-prompt`). O desktop já lê isso: `claude_sessoes.rs` (fichas) e
  `trabalho.rs` (`trabalho.contexto`, que o core nunca chama). Havia 4 sessões abertas.
- **Antigravity:** `~/.gemini/antigravity/conversation_summaries.db` (SQLite) com `title`,
  `workspace_uris`, `status` (`CASCADE_RUN_STATUS_IDLE`, …), `not_fully_idle`,
  `last_user_input_time`, `last_modified_time` e `step_count`. Ex.: "Prototipagem de Novos Temas para
  Notch Island". Os artefatos ficam em `brain/<id>/` (não usados aqui).
- **Zion** (só no setup do Daniel): `goal` + `next_steps` por sessão, escritos pelo próprio agente.
  O neo-core já lê o Zion pelo `neo-zion` só leitura.

**Código preso ao perfil do Daniel:** a lista está no §20.6.

### 20.2 Desenho: quem decide o quê

O código decide tudo, menos a frase:
- **se** fala: volta ≥ 40 min **e** tem assunto;
- **o assunto e a ordem**: rotina → trabalho → fila, no máximo 3;
- **a pergunta**: no máximo uma por contato;
- **a abertura**: pelo tempo fora e pela hora, sem repetir as dos últimos contatos.

O redator (slot `attention_composer`) só costura os fatos em 1–3 frases. O template de reserva tem
variações, e quem escolhe a variação é o código.

```
Mac (Swift + Rust)                                     core
 ├ app em frente + ociosidade → acumulador ──app_usage (5 min)──▶ app_usage_bucket ─▶ bloco antes da saída,
 │                                                                                   total do dia
 ├ saída (lock / sono / pausa longa) → FOTO das sessões de agente (fica no Mac)
 └ trabalho.retomada ◀──── chegada ≥ 40 min ── tracker → release → porteiro → fatos → redator
      (foto × agora) ──── work[] (título, projeto, o que mudou) ──────────────────────▶   │
                                                                              contato no #geral
```

### 20.3 V1 — Volta longa (core)

- `[attention] long_return_min = 40.0`. Gatilho de contato novo, `long_return`: uma chegada (`arrival`)
  com `away_for_s ≥ long_return_min × 60`. O `first_of_day` continua ganhando: ele é a volta longa da
  manhã.
- **Assunto obrigatório.** É calculado antes do `decide` e entra no `Situation` como `topics`. Conta
  como assunto:
  - item da fila elegível;
  - volta de rotina (`returned_from`);
  - sessão de agente com novidade (§20.5);
  - bloco de uso antes da saída ≥ `[activity] block_min_min` (20).

  Sem nenhum desses: `long_return:no_subject`, e o Neo fica calado (decisão 5 no §20.9).
- **Não precisa de item ≥ 40** (fura o `below_threshold`). Continua respeitando a janela `all`, o
  `stealth`, o ocupado, o orçamento (`min_gap_min`, `max_per_hour`, `max_per_day`) e a pergunta em
  aberto do #geral (D1).
- **Segurado** (ele voltou e já entrou numa reunião), o `long_return` vale por
  `long_return_max_delay_min` (20). Passou disso, a saudação perde o sentido: sai só o que é devido
  (os itens).
- Entra em `voice_triggers`.
- **No redator:** a regra "nos outros, NÃO cumprimente" vira "em `long_return`, cumprimente curto e
  informal, nunca 'bem-vindo de volta'".

### 20.4 V1 — Rotina conhecida na volta, de forma natural

"Rotina conhecida" = rotina do PKS com `schedule`, gravada pela `routine_set`. Isso inclui a rotina
observada depois que ele confirma (§20.7). Quem decide que ele voltou dela continua sendo o
`returned_from`. O que muda é como ela entra no contato:

- **Um contato só.** Volta de rotina + volta longa = o mesmo contato. A rotina vira o 1º assunto e é a
  pergunta do contato ("como foi o almoço?"). O trabalho vem depois como afirmação ("a sessão dos temas
  da notch terminou enquanto isso"), sem segunda pergunta.
- **Volta de rotina com menos de 40 min** (um café de 30 min) continua como hoje: o item `routine`
  (urgência 40) abre o contato na chegada.
- **Artigo guardado, não adivinhado.** A `routine_set` ganha o campo `phrase` ("a academia", "o
  almoço", "a aula de inglês"), que o cérebro preenche ao chamar a tool. O template usa
  `Como foi {phrase}?`. Sem `phrase`, o template não cita a rotina pelo nome ("E aí, como foi lá?");
  quem cita é o redator.
- **O detalhe do dia** (membros com `weekday`/`label`, ex. "Peito e Tríceps") continua entrando como
  `detail`, sem caso especial de treino.

**Contra o tom robótico, em código:**
1. **Abertura decidida pelo código.** `greeting` = `none` (40–90 min fora), `light` ("e aí") ou `warm`
   (≥ 3 h, "opa, voltou"), pela hora e pelo tempo fora. O redator recebe o valor, não escolhe.
2. **Os 3 últimos contatos** vão no JSON do redator (`recent`), com a regra "não repita abertura nem
   estrutura destes".
3. **Recusa em código** (`_clean`): texto com marca robótica é descartado e sai o template. As marcas
   ficam em `[attention] composer_banned`: "bem-vindo de volta", "notificação", "enquanto você estava
   fora:", "•", mais de um "?".
4. **Template com 4–6 variações por abertura.** O código escolhe a menos usada nos últimos N contatos,
   e o `decision_reason` grava `opener=<id>`.
5. **Sem lista na volta longa.** No máximo 3 assuntos; o resto vira "e mais duas coisas", e as
   notificações seguradas entram em silêncio, como já é hoje.

Alvo (escrito pelo redator só com os fatos):
- rotina + trabalho: "E aí, como foi o almoço? Enquanto isso a sessão dos temas da notch terminou, e a
  da barra de interações tá parada do jeito que você deixou."
- só uso de app: "Opa, voltou! Antes de sair você passou 1h10 no Figma. Vai continuar por lá?"
- trabalho + fila: "E aí! A sessão do port terminou enquanto você tava fora. E chegou a atualização do
  Portwatch."

### 20.5 V3 — Retomada do trabalho: sessões de agente

**Foto na saída, comparação na volta, tudo no Mac.**

**A foto.** O `presence.rs` já vê cada sinal. Em `locked`, `system_sleep`, `screen_sleep`, ou num
`idle` com `idle_s ≥ away_idle_s` (o número vem na config do core), ele chama `agentes::foto()`:
`[{source, id, title, project, status, last_user_input_ms, last_activity_ms}]`.
- Guardada em memória e em `app_data_dir/work_snapshot.json`, para sobreviver ao reload do app.
- Uma foto por saída. Uma saída nova só sobrescreve a foto se houve volta entre as duas.

**Os leitores** (`[activity] agent_sources`). Todos devolvem a mesma forma; fonte vazia ou com erro
some sem quebrar as outras.
- `claude_code`: reaproveita o `claude_sessoes.rs` (registro + jsonl: título, cwd, status). Ficam de
  fora as sessões dos jobs do próprio Neo (`~/Neo/claude/*`); os `claude -p` nem entram no registro.
- `antigravity`: `/usr/bin/sqlite3 -readonly -json` no `conversation_summaries.db`, sem dependência
  nova no Rust. Abrir em `mode=ro` por causa do WAL.
  - `CASCADE_RUN_STATUS_IDLE` = parado; outro status, ou `not_fully_idle`, = rodando.
  - Só as conversas com `last_modified_time` nas últimas `agent_recent_h` (12) horas.
- Depois: `codex` (`~/.codex/sessions`) e Cursor, com a mesma forma.

**`trabalho.retomada {since_ms}`.** Ação nova do canal de controle (como a `claude.situacao`). Compara
a foto com o agora e devolve um `change` por sessão:
- `finished`: rodando na foto, parada agora;
- `running`: ainda rodando;
- `last_driven`: a sessão em que ele escreveu por último antes de sair.

Cada sessão vai só com título, projeto (nome da pasta), fonte, `change` e minutos. Nada de prompt nem
de resposta.

**No core**, `core/attention/work.py` (puro):
- ordena `finished` > `running` > `last_driven`, desempata pela recência e corta em
  `[attention] work_max` (2);
- é chamado com `_broadcaster().request(device_id, "trabalho.retomada", …)` e prazo de
  `work_timeout_s` (3). Mac fora ou atrasado → o contato sai sem o trabalho.

**Privacidade** ([[feedback-no-conversation-copies-on-vps]]): a foto fica no Mac. Os títulos passam
pela VPS só no contato (redator) e só ficam no texto do contato, que já é conversa. Não há tabela com
títulos.

**O título envelhece** (`ambiente-de-trabalho-plan.md`: a `neo-a4` tinha o título de uma tarefa
antiga). Com o Zion ligado (decisão 2), o `goal` da sessão do Zion mais recente no mesmo `cwd` toma o
lugar do título.

### 20.6 V0 — Tirar o perfil do Daniel do código e do prompt

A decisão de falar já é genérica: janelas, silêncio, presença, ocupado e orçamento. O que está preso
ao Daniel é o conteúdo:

| onde | hoje | vira |
|------|------|------|
| `release.py` `_ask_routine` | casa "academia"/"treino" no nome da rotina e devolve `"academia"` literal | sai; quem pergunta passa a ser a rotina observada (§20.7) |
| `composer.py` `_routine_question` | `is_workout` → "como foi o treino de {detail}" | uma forma só: `phrase` + `detail` |
| `composer.py`, template | "Que horas você costuma **ir pra** {x}?" (supõe que a pessoa sai) | sai junto com o `_ask_routine` |
| `composer.py` `_SYSTEM` | exemplos "treino de perna" e "liberação do Forms… CPF"; chama o usuário de "ele" | exemplos com marcadores neutros (`<atividade>`, `<tarefa>`); fala de "você"/"a pessoa", sem gênero |
| `routine.py` / `routine_store.py` | `Member.is_workout` (tipo `workout`) | sai; o membro do dia é o `label`, de qualquer tipo |
| `modules/attention/tools.py` (`routine_set`, `contact_window_*`) e `skills/contato/SKILL.md` | exemplos e palavras-chave de academia | exemplos variados (aula, almoço, buscar o filho, plantão, foco) e chaves genéricas ("minha rotina", "costumo", "todo dia às", "de seg a sex", "toda segunda") |
| `facts.py` `news_today` | já genérico: só fala se existe o job `noticias` da agenda | fica |

Pronto quando `grep -rniE "academia|treino|workout" core modules skills/contato` só achar teste e doc.

### 20.7 V4 — Rotina observada (determinística)

**Rollup das saídas.** Tabela `presence_absence(user_id, start, end, reason)`:
- saídas ≥ `[activity] absence_min_min` (20), tiradas das faixas `away` da máquina de estados
  (`segments`);
- gravadas pelo laço uma vez por dia, com backfill dos 14 dias de `presence_signal` que existem;
- retenção `absence_retention_days` (120), porque o `presence_signal` só guarda 14.

**Detector puro**, `core/presence/observed.py`:
- classes de dia: seg–sex, sábado, domingo e cada dia da semana;
- agrupa as saídas que começam a até `cluster_min` (30) uma da outra;
- vira candidato com ≥ `min_occurrences` (6) **e** presente em ≥ `min_ratio` (0,6) dos dias da classe
  nas últimas `lookback_weeks` (4) semanas;
- a janela vai da mediana dos inícios à mediana dos fins;
- saída que cruza o `day_starts_h` vira candidato `sleep`.

**A pergunta.** Um candidato que nenhuma rotina com `schedule` cobre vira **uma** pergunta, no bom dia
ou numa volta longa (conta como assunto). No máximo uma a cada `ask_every_days` (7):
- "Reparei que nos dias de semana você costuma sair perto do meio-dia e voltar umas 14h. É alguma
  rotina?" (sem chutar o que é);
- a resposta segue o caminho normal: o cérebro chama a `routine_set` com `source=observed`;
- "não é nada"/"não quero" → a tool `routine_dismiss(pattern_id)` grava a recusa na política (campo
  reservado), e esse padrão não volta.

Só grava com o "sim" dele (§7.2.4 continua valendo). Sem dados suficientes (hoje são 2 dias), o
detector roda em sombra: a tela Presença mostra os candidatos.

### 20.8 V2 — Uso de apps (Mac → core), determinístico

**No Swift** (`PresenceSensor`):
- **Acumulador** `[bundle: segundos]`. A cada troca de app (`didActivateApplication`) e a cada `tick`,
  credita o tempo desde a última marca ao app em frente, **só se** o Mac não está bloqueado **e**
  (`idle < usage_idle_s` **ou** ocupado: vídeo em tela cheia, reunião). `usage_idle_s` = 120, ou seja,
  ler sem mexer conta por 2 min.
- **Envio.** A cada `usage_flush_s` (300) e em toda saída (lock, sono):
  `emit("app_usage", extra: ["usage": [{"app": bundle, "name": localizedName, "s": 412}], "span_s": 300])`.
- Nunca título de janela nem URL (regra do §3.1).
- Os números vêm na `presence_config`, mandada pelo core.

**No core:**
- **Recepção.** `signals.py` ganha o evento `app_usage` em `EVENTS` e a chave `usage` (lista de
  `{app, name, s}`, até 15 itens, `s ≤ span_s`).
  - Não vai para o `presence_signal`: vai para `app_usage_bucket(user_id, device_id, bucket_start,
    app, name, seconds)`, com PK nos 4 primeiros.
  - O UPSERT **substitui** o valor, para o reenvio do buffer ser idempotente.
  - Retenção `[activity] retention_days` (35).
- **Catálogo** em `[activity.categories]` no neo.toml, com `*` para prefixo:
  - `design`: `com.figma.Desktop`, `com.adobe.*`, `com.bohemiancoding.sketch3`, `com.seriflabs.*`,
    `com.pixelmatorteam.*`, `com.canva.*`…
  - `code`: `com.microsoft.VSCode`, `com.google.antigravity`, `com.todesktop.*` (Cursor),
    `com.jetbrains.*`, `com.apple.dt.Xcode`, terminais (`co.zeit.hyper`, `com.googlecode.iterm2`,
    `com.apple.Terminal`)…
  - `office`, `video` (Premiere, Final Cut, DaVinci), `audio` (Logic, Ableton), `3d` (Blender), `data`…
  - `chat` (Slack, WhatsApp, Discord, Telegram), `browser` (Brave, Chrome, Edge, Safari, Firefox),
    `meeting` (= `presence.meeting_apps`);
  - `ignore`: `com.apple.loginwindow`, o próprio Neo (`neo-desktop`, `NeoNotificationHost`),
    `com.apple.finder`, Ajustes. Em 25/11 o `loginwindow` foi o 2º "app" mais visto (89 sinais).
  - App fora do catálogo conta pelo nome ("Revit") com a categoria `other`. O resumo cita o app de
    maior tempo, seja qual for; a categoria só muda a palavra ("no design", "no código").
- **Cálculo**, `core/presence/activity.py` (puro):
  - `block_before(buckets, departure)`: anda para trás a partir da saída enquanto houver uso (um
    buraco > `block_gap_min`, 15, encerra o bloco). Entram os apps com ≥ `block_share` (0,25) do bloco
    ou ≥ 10 min. Devolve `{start, end, minutes, apps: [{name, category, minutes}]}`;
  - `day_totals(buckets, day)`: minutos por categoria e os apps de maior tempo.
- **Onde aparece:**
  - fato `before_leave` na volta longa, só com bloco ≥ `block_min_min` e o app principal fora de
    `browser`/`chat` ("1h no Brave" não diz nada);
  - `yesterday` no bom dia (decisão 4);
  - tool `activity_summary(period)` para o cérebro ("quanto tempo fiquei no Figma hoje?"), só leitura;
  - barras por app na tela Presença.
- **Verificação:** comparar 1 dia com o Tempo de Uso do macOS (Ajustes › Tempo de Uso). Erro ≤ 10%
  nos 3 apps principais.

**Limite:** o navegador não diz o site. Figma aberto no navegador conta como "Brave" (decisão 3).

### 20.9 Fases, números e decisões

| fase | entrega | onde | pronto quando |
|------|---------|------|---------------|
| **V0** | §20.6 | core | grep limpo; a suíte passa; o bom dia não fala mais de academia |
| **V1** | §20.3 + §20.4 | core | sair ≥ 40 min e voltar → contato com saudação curta + assunto; com rotina gravada, "como foi {phrase}?" no mesmo contato; o template não repete abertura em 3 contatos seguidos |
| **V2** | §20.8 | Swift + Rust + core | 1 dia de `app_usage_bucket` bate com o Tempo de Uso; voltar depois de 40 min no Figma ou no VSCode → o contato cita o app e o tempo |
| **V3** | §20.5 | Rust + core | sair com uma sessão do Claude rodando e voltar depois de ela terminar → "a sessão X terminou"; o mesmo com o Antigravity |
| **V4** | §20.7 | core | backfill + detector em sombra na tela Presença; a pergunta só depois de ≥ 3 semanas de dados — **sombra feita 26/11 (§20.13)** |
| **V5** | botão "Continuar" e Zion | conforme as decisões 1 e 2 | — |

Ordem: V0 → V1 → V2 → V3 → V4 (o rollup da V4 sobe cedo, em sombra; a pergunta, tarde). A V1 sozinha
só tem fila e rotina como assunto: com a fila vazia o Neo continua calado. É a V2 que garante assunto
quase sempre (ele estava fazendo alguma coisa antes de sair), por isso ela vem logo depois.

**Números novos no neo.toml** ([[feedback-constantes-no-neo-toml]]):
- `[attention]`: `long_return_min = 40`, `long_return_max_delay_min = 20`, `work_max = 2`,
  `work_timeout_s = 3`, `composer_banned = [...]`, `composer_recent = 3`;
- `[activity]`: `usage_idle_s = 120`, `usage_flush_s = 300`, `retention_days = 35`,
  `block_gap_min = 15`, `block_min_min = 20`, `block_share = 0.25`,
  `agent_sources = ["claude_code", "antigravity"]`, `agent_recent_h = 12`, `absence_min_min = 20`,
  `absence_retention_days = 120`, `cluster_min = 30`, `min_occurrences = 6`, `min_ratio = 0.6`,
  `lookback_weeks = 4`, `ask_every_days = 7`, e a tabela `[activity.categories]`.

**Decisões (25/11):**
1. **Botão "Continuar": NÃO, por enquanto** (Daniel, 25/11). Ele quer, primeiro, uma interação
   humana e um lembrete do que estava fazendo; o Neo ajudar de fato na volta vem depois. A V3 só
   **cita** a sessão, sem botão nem envio. A V5 fica em aberto.
2. **Zion** como fonte do "onde parou" (`goal`/`next_steps`): opcional em `agent_sources`, desligado
   por padrão (o Neo é genérico) e ligado no Daniel. Adotado o recomendado, a confirmar na V3.
3. **Navegador** (domínio da aba ativa → categoria): fica para depois da V2.
4. **Bom dia com uma linha de ontem** ("ontem: 5h de código, 1h20 no Figma"): sim, na V2.
5. **Volta longa sem assunto nenhum: calado** (adotado o recomendado; feito na V1).

### 20.10 V0 + V1 — o que foi feito (25/11, em prod, sem commit)

**V0 (genérico):**
- Saíram o `_ask_routine` (palavra "academia" no código), o `is_workout` e o "como foi o treino".
- A pergunta da volta é uma só: "como foi <phrase>?"; sem `phrase`, "como foi lá?".
- A `routine_set` ganhou `phrase`. `clean_phrase` (em `routine_store.py`) só aceita frase que comece
  com artigo, ou a própria atividade se ela já vier com artigo.
- A tool `routine_set` e a skill `contato` (v3) ganharam exemplos variados (aula, almoço, escola,
  foco) e palavras-chave genéricas ("de seg a sex", "toda segunda", "costumo sair").
- O teste `test_prompt_e_codigo_sem_perfil_de_ninguem` falha se "academia/treino/workout/forms/cpf"
  voltar ao código da atenção ou da rotina.

**V1 (volta longa):**
- `gk.LONG_RETURN` + `gk.long_return_due` (fora ≥ `long_return_min`, há ≤
  `long_return_max_delay_min`, sem contato desde a volta).
- No `decide`: sem assunto → `long_return:no_subject`. Qualquer item elegível é assunto (não precisa
  de nota ≥ 40). O campo `topics` já existe para a V2/V3.
- A rotina de que ele voltou entra no MESMO contato, como a pergunta.
- **Quantas perguntas cabem é decisão de código** (`questions_allowed`): 1 com rotina, ou com a oferta
  das notícias no bom dia; senão 0. Texto do redator com mais "?" do que isso é recusado.
- `_greeting` em `release.py`: `day` / `light` / `warm` (≥ `long_return_warm_min`, 180) / `none`.
- `pick_opener`: escolhe a abertura menos usada nos contatos recentes e nunca repete a última. O
  `decision_reason` grava `opener=…` e `away=Nmin`.
- `recent_contacts` passou a devolver o `text`: os 3 últimos vão ao redator (`composer_recent`).
- `composer_banned` pega marcas de texto robótico: "bem-vind", "chegou uma notificação", "•",
  "enquanto você estava fora:".
- O prompt do redator ficou genérico: fala de "você", sem gênero, não oferece o que não está nos
  fatos ("quer que eu…") e não comenta quanto tempo a pessoa ficou fora.

**Medido (A/B no container, slot `attention_composer` = Haiku, 5 cenários):**
- prompt antigo: 11/15 saíram pelo redator, mas passaram ofertas inventadas ("Quer que eu te passe
  mais detalhes?") e um "Bem-vindo... não, não posso dizer isso";
- prompt novo, rodada 1: 14/15, ainda citando o tempo fora ("você ficou fora uns 58 minutos");
- prompt novo final: 13/15 e depois 8/10, sem tempo fora e sem oferta. Só a notificação de teste
  (título "Notificação de teste") cai no template.
- Script: `scratchpad/ab_redator.py`, roda por `docker exec -i neo-core python -` (stdin).

**E2E simulado:** `scripts/attention_e2e.py --away-min 45`. Contato `long_return` com
`away=45min; opener=l1`. O redator respondeu "Oi, tudo bem? Chegou uma notificação… Quer que eu te
conte o resto depois?", a recusa pegou e saiu o template "E aí! Enquanto isso: Teste do portão: …".

**Testes:** `tests/test_attention_long_return.py` (16). Suíte: 5755 passam. As 2 falhas de
`tests/suporte` (regras do Zion) já existiam antes.

**Falta:** a volta real de ≥ 40 min. Com a fila vazia e sem rotina com hora, ele continua calado até
a V2 dar assunto.

**Bug achado no 1º teste (25/11 23:38, session-db01231f), existia desde a F2:** as 9 tools da skill
`contato` são user-scoped, mas os prefixos `contact_`/`attention_`/`routine_` não estavam em
`_SKILL_OWNED_TOOL_PREFIXES` (`core/router/intent_router.py`). O classificador via `routine_set` e
roteava SERVER_TOOL; ali roda a executora global, sem usuário, e veio "routine_set requer um usuário
identificado". Corrigido: os três prefixos entraram na lista, e a frase volta para o cérebro (a
palavra-chave "de seg a sex" carrega a skill). Testes em `tests/router/test_brain_skill_guard.py`.

**O que o PKS já tinha da rotina dele (25/11):** "Plano de treino de academia" com campos livres que a
memória gravou (`departure_time` 13:00, `return_time` 14:20, `training_days` seg–sex,
`unavailable_window` 12:00–14:20), e "Rotina matinal" (`wake_up_time` 07:40). O código da presença
NÃO lê esses campos: só o `schedule` estruturado da `routine_set`. Interpretar chave inventada pela
memória seria frágil (cada vez um nome). Fica assim: a `routine_set` grava o horário na MESMA entidade
(`_match` acha "academia" no nome), e a V4 pega o que ninguém disse. Também há entidades `routine` que
são monitoramentos (Portwatch): sem `schedule`, a presença as ignora.

**Reteste (26/11, session-246f161d):**
- "Almoço" foi criada com `phrase` "o almoço" (seg a sex, 12:00–13:00);
- "a academia" foi gravada na entidade que já existia (`criada: False`, seg a sex, 13:00–14:20).

O verificador de promessa leu "pergunto como foi quando você voltar" como trabalho pendente. Ele
sintetizou "criar evento na agenda e lembrete", e saiu uma segunda resposta sobrando. Correção: as tools
que registram compromisso que o SISTEMA cumpre depois (`routine_set`, `attention_add`, `contact_*`,
`schedule_create`/`update`) vão como "ações já despachadas" ao verificador (`_standing_commitments` em
`ai_service.py`, o mesmo mecanismo dos jobs). Medido no container: o passo extra é intermitente (0/4
sem a linha, 0/4 com).

### 20.11 V2 — o que foi feito (26/11, em prod, sem commit)

**Mac (Swift, `PresenceMonitor`):**
- Acumulador por app em frente. Credita o tempo desde a última marca na troca de app
  (`didActivateApplication`) e a cada `tick`.
- Só conta tempo com uso de verdade: bloqueado não conta; ocioso conta até `usage_idle_s` (120 s);
  ocupado (tela cheia, mic de outro app) conta inteiro.
- `app_usage` (`{usage: [{app, name, s}], span_s}`) sai a cada `usage_flush_s` (300 s) e ANTES de toda
  saída (lock, sono, protetor). A volta zera a marca (o sono nunca conta).
- Vai por `emitEvent` direto, sem mexer no `lastEmit`: o core tira o uso da máquina de estados, então
  ele não pode atrasar o `heartbeat` (senão o tracker veria silêncio e iria a `unknown`).
- `usage_flush_s` = 0 desliga. É o padrão até a primeira resposta do core, então um core sem a V2 não
  recebe nada.

**Rust (`presence.rs`):** `Config` ganhou `usage_idle_s`/`usage_flush_s` e repassa ao notch na
`presence_config`.

**Core:**
- `signals.py`: evento `app_usage` (em `USAGE_EVENTS`) e chave `usage` limpa (só `app`, `name`, `s`;
  qualquer outra chave, como título de janela, cai).
- `api/routes/presence.py`: separa o `app_usage` ANTES do tracker. Ele não vai para o
  `presence_signal`: vira balde em `app_usage_bucket` antes de a volta ser avaliada.
- `core/presence/activity.py` (puro): `Catalog` (exato ganha de prefixo; `ignore` não conta),
  `block_before` (anda para trás a partir da saída; buraco > `block_gap_min` encerra), `work_apps`
  (fora `neutral_categories`), `day_totals`/`totals`, `yesterday_line`, `fmt_minutes`.
- `core/presence/activity_store.py`: UPSERT idempotente, leitura e poda. Engole a tabela ausente (avisa
  uma vez).
- Porteiro: na volta longa, o bloco antes da saída vira `topics=1`, e a volta com a fila vazia passa a
  falar. Redator: `before_leave` ("Antes de sair você passou 1h10 no Figma. Vai continuar por lá?"; com
  rotina, sem a pergunta) e `yesterday` no bom dia ("Ontem foram 5h de código e 1h20 de design.").
- Tool `activity_summary(period, app)` na skill `contato` (v4), com o prefixo `activity_` na lista do
  classificador e a classe LEITURA no `risk.py`.
- `[activity]` no neo.toml: números, rótulos das categorias, nomes de exibição (o VS Code se chama "Code"
  no Mac) e o catálogo de bundle ids. O mesmo catálogo é o padrão do `ajustes.py`, porque o teste exige
  as mesmas chaves.
- Migration `wa1c2t3v4u5s` (`app_usage_bucket`, PK usuário+aparelho+início+app). **Quem roda em prod é
  o Daniel.** Até lá, o uso que chega é descartado com um aviso só.

**Testes:** `tests/test_activity.py` (10); Rust `presence::tests` (4); `swiftc -typecheck` limpo.
Suíte: 5771 passam (as 2 de `tests/suporte` já falhavam).

**Falta:**
- migration em prod;
- conferir 1 dia contra o Tempo de Uso do macOS;
- a volta real de ≥ 40 min;
- barras por app na tela Presença do painel (não feito).

Migration rodada pelo Daniel em 26/11. 1º balde 00:02–00:07: 5 apps, somando os 300 s da janela.

### 20.12 V3 — o que foi feito (26/11, em prod, sem commit)

Só **cita** as sessões, sem botão nem envio (decisão 1 do §20.9).

**Mac (Rust, `services/retomada.rs`):**
- `observar(sinal)` é chamado em todo `presence::submit`. O 1º evento de saída de uma pausa (`idle`,
  `locked`, sono, protetor) tira a FOTO numa thread à parte; uma volta (`resumed`, `unlocked`,
  `app_opened`) rearma. A foto fica em memória e em `~/Library/Application Support/com.neo.desktop/
  work_snapshot.json`: não sai do Mac.
- Leitores:
  - `claude_code`: `fichas_vivas` do `claude_sessoes.rs`, sem as tarefas do próprio Neo e as vazias;
  - `antigravity`: `/usr/bin/sqlite3 -json "file:…conversation_summaries.db?immutable=1"`, só as
    conversas das últimas 12 h.
- `trabalho.retomada {since_ms}` compara a foto com o agora: `finished` / `running` / `last_driven` (a
  sessão mexida por último até 3 h antes da saída). Volta só título (≤ 80), pasta, fonte e minutos.
- Medido neste Mac: 9 sessões (5 Claude + 4 Antigravity) em 185 ms no build de debug.
- **Gotcha:** com o Antigravity aberto, `sqlite3 -readonly` dá "unable to open database file (14)":
  a trava é dele (`journal_mode=delete`). Aberto como `immutable=1` funciona.

**Core:**
- `core/attention/work.py` (puro): `pick` (terminou > rodando > onde parou; `work_max` 2) e `note` (só
  contagens no `decision_reason`, nunca título).
- `release._work_since`: na volta longa, pede `trabalho.retomada` ao aparelho presente, com prazo de
  `work_timeout_s` (5 s). Mac fora ou desktop antigo → lista vazia.
- A sessão vira assunto (`topics`). No contato, a sessão ganha do "antes de sair" (é mais específica).
  Sessões no mesmo estado viram uma frase só, e a pergunta ("Vai continuar?") vai para o fim.

**Redator, medido no container (cenários com `work`):**
- 1ª rodada: 12/12 pelo redator, mas com "faz uns 55 minutinhos que você saiu" e "Quer que eu te
  lembre…". Conserto em código: o redator não recebe mais `away_min` (não comenta o que não sabe), e
  "quer que eu" entrou no `composer_banned`. A primeira letra é posta em maiúscula.
- 2ª rodada: 9/12 pelo redator, sem tempo fora e sem oferta.

**E2E simulado:** `attention_e2e.py --away-min 45` → `work=running:2`, com o texto "E aí! Duas
sessões ainda estão rodando: …". A saída simulada não passa pelo Mac, então não há foto: o
`finished` só aparece numa saída real.

**Testes:** Rust `retomada::tests` (5, mais o `foto_real_do_mac` com `--ignored`); core
`tests/test_attention_work.py` (5). Suíte: 5777 passam.

**Falta:** a volta real (sair com uma sessão rodando e voltar depois de ela terminar).

### 20.13 V4 — o que foi feito (26/11, em prod em sombra, sem commit)

Rollup + backfill + detector, em sombra na tela Presença. **A pergunta ainda não existe** (§20.7: só
depois de ≥ `ask_after_days` dias observados, 21). Mais as barras por app da V2 na mesma tela.

**Conferido antes (dados de 25–26/11):**
- O bom dia das 08:59 saiu sem a linha de ontem: o `app_usage_bucket` só começou às 00:02 de 26/11,
  então 25/11 estava vazio. Por desenho; a de amanhã já tem dado.
- A volta da noite (8h30 fora) foi `first_of_day`, não `long_return`: a V3 (sessões de agente) só entra
  na volta longa, então o E2E real da V3 continua pendente.

**Core:**
- `core/presence/observed.py` (puro):
  - `absences(segmentos por aparelho)`: fora = nenhum aparelho presente e pelo menos um `away`
    (mesma regra do `combine`). Volta < `absence_merge_gap_min` (5) junta duas saídas; saída em curso
    fica de fora; só ≥ `absence_min_min` (20).
  - `known_minutes`: minutos com estado conhecido e minutos fora por **dia lógico** (vira às
    `day_starts_h`, 5h: a 0h30 é da noite anterior).
  - `detect`: classes `daily`, `weekdays` e cada dia. Grupo por início (`cluster_min` 30, um por dia: o
    mais longo), candidato com ≥ `min_occurrences` (6) **e** ≥ `min_ratio` (0,6) dos dias observados
    da classe nas `lookback_weeks` (4). Janela = mediana dos inícios → mediana dos fins; `sleep` quando
    a maioria atravessa o começo do dia seguinte. Estados: `candidate`, `forming` (≥ 2 dias),
    `covered` (rotina com `schedule` já cobre), `dismissed`.
  - **Desempate entre classes** (achado nos testes): fica o de maior status, depois a maior fração,
    depois mais dias de prova e, com a mesma prova, a classe **mais estreita**. Sem isso, almoço só nos
    dias de semana virava "todos os dias" (71%) em vez de "dias de semana" (100%), e sem fim de semana
    observado o rótulo dizia mais do que os dados.
  - **Recusa** (`pattern_id` = classe:tipo:início em meia hora) vale para as classes que se contêm e
    para inícios a até `cluster_min`: recusar "dias de semana 12:00" não deixa o mesmo padrão voltar
    como "todos os dias 12:30". A tool `routine_dismiss` ainda não existe (vem com a pergunta).
- `core/presence/observed_store.py`: `rollup` refaz a máquina com TODO o log que existe (sem os sinais
  `synthetic`) e regrava as saídas a partir do 1º dia lógico inteiro do log (o que é mais velho ficou
  de passadas anteriores). Idempotente. `rollup_loop` (de hora em hora, 1 passada por dia lógico,
  90 s depois do boot) ligado no `api/main.py`. Sem as tabelas: avisa uma vez no log e o relatório
  vem com "migration pa7b8s9e0n1c pendente".
- Migration `pa7b8s9e0n1c`: `presence_absence(user_id, start_ts, end_ts, reason)` e
  `presence_day(user_id, day, known_min, away_min, rolled_at)`. Só hora de saída e de volta.
- Rotas (`require_owner`): `GET /presence/observed[?refresh=true]` e `GET /presence/activity?day=`
  (totais + `activity.hourly`: minutos por hora e o app de maior tempo).
- `[activity]` no neo.toml/ajustes: `absence_min_min`, `absence_merge_gap_min`,
  `absence_retention_days`, `cluster_min`, `min_occurrences`, `min_ratio`, `lookback_weeks`,
  `day_min_known_min` (120: dia com o Mac desligado não conta contra o padrão), `ask_after_days`.

**Painel** (tela Presença): `PresenceActivityCard` (faixa por hora + barras por app; navegador,
conversa e reunião marcados "não vira lembrete") e `PresenceObservedCard` (padrões, saídas dos
últimos 7 dias, dias do rollup, botão "Refazer agora").

**Medido:** dry-run no log de prod → 7 saídas em 25/11 (11:32–14:36, 00:18→08:58 a noite…), 1 dia
observado, nenhum padrão (precisa de 2 dias). SQL testado em prod com tabelas TEMPORÁRIAS (somem ao
fechar a conexão): 2 rollups seguidos dão 7/1, `due` segura a 2ª passada, relatório certo.
Testes: `tests/test_observed.py` (13) + `hourly` no `test_activity.py`. Suíte: 5855 passam.

**Migration rodada** 26/11 12h19; o 1º rollup gravou 7 saídas e 1 dia (25/11).

**Falta:** conferir 1 dia de barras com o Tempo de Uso; com ≥ 21 dias, a
pergunta (porteiro + redator + `routine_dismiss` + `routine_set source=observed`).

## 21. O que ele está esperando, e um job = um item (26/11) — EM PROD

### 21.1 O caso (sessão `64d10267`, Sistema X)

| hora | o que houve |
|---|---|
| 20:10:12 | Daniel no chat: "continua e responde a proxima" → job `e6cf9bf3` |
| 20:10:42 | aviso do meio ("A tela está na Questão 1… vou enviar essa e seguir") — **segurado** `awaits_owner` |
| 20:10:59 | resultado da Q4 — **segurado** |
| 20:12:31 | pergunta da Q5 (job `c753359a`) — **segurada** `awaits_owner` |
| 20:12:56 | Daniel responde a pergunta **pelo painel da aba** |
| 20:13:08 | resultado da Q5 — **segurado** |
| 22:19:52 | volta longa: contato + **3 popups no mesmo segundo** (contato, aviso da Q4, pergunta da Q5 já respondida) |

Os sinais do Mac diziam `active` às 20:10. O `busy` veio da rotina **"lazer" (foco,
20:00–21:50)**, que o `gate_decision` transforma em ocupado. Quatro defeitos somados:

1. **Ocupado segurava o que ele estava esperando.** Ele estava digitando naquela
   conversa: o resultado era a resposta, não uma interrupção. E segurado, nem a bolha
   entrava no chat aberto.
2. **Aviso do meio saía como `awaits_owner`** (`publicar_durante` não distinguia aviso
   de pergunta) e voltou com popup. A pergunta, já respondida, voltou com popup também.
3. **Cada mensagem de job era um item**: 2 jobs viraram 4 itens, e a pergunta velha
   continuava "em aberto" depois do resultado.
4. **O redator deixou os 4 itens de fora** ("Você tinha parado no Claude Code em…
   Quer continuar daí?"). E o host de notificação do Mac desenhava **todo cartão no
   mesmo retângulo**: os três popups ficaram um em cima do outro.

### 21.2 O que mudou

- **`awaited` no portão** (`gate.decide`, guarda 5): `busy` + mensagem dele na conversa
  da notificação há menos de `[attention].awaited_min` (15 min; 0 desliga) → sai
  (`reason = "awaited"`). Quem mede é `delivery._awaited` (última mensagem `user` da
  sessão; o painel da aba grava ali). Ausente, janela, silêncio e turno do Neo
  continuam segurando. Refeito com os dados da noite: aviso, pergunta e resultado
  saem na hora; 20:40 (27 min sem falar) volta a segurar.
- **Só a pergunta espera o dono**: `publicar_durante(..., pergunta=True)` é o único
  `awaits_owner`; o aviso é `result`.
- **Um job = um item**: o dispatcher manda `dedup_key="job:<id>"` no `deliver()`; na
  fila, o mais novo manda (linha, classe, urgência e motivo; antes a urgência ficava
  no maior). Se a mensagem nova do job sai direto, o que estava segurado dele entra no
  chat em silêncio antes dela e o item fecha com canal `superseded`
  (`delivery._flush_superseded`). O "Depois" não ressuscita um item cujo job já tem
  outro pendente (bateria no índice único).
- **Na volta, um popup por item, e só se ainda espera** (`release._popup_rows`): só a
  notificação mais nova de um item `awaits_owner`; se é pergunta de job e há mensagem
  dele na conversa depois dela, já foi respondida e entra em silêncio.
- **Redator não pode esquecer os itens** (`composer.mentions_items`): cada um dos 2
  primeiros itens precisa de uma palavra do título no texto (começo de 5 letras, sem
  acento); senão sai o template (`composer=template:items`).
- **Pilha no host do Mac** (`NeoNotificationHost.swift`, `relayoutStack`): o cartão
  novo entra no primeiro lugar livre do canto sem mexer nos que estão na tela; ao
  sair um, os de baixo sobem.

**27/11, o turno também deixa passar o que ele espera** (`gate.decide`, guarda 6). Pedindo as
notícias já prontas no #geral, a ferramenta criou o job "Resumo de notícias: entrega do guardado"
na conversa do turno. O resultado foi segurado com `neo_turn` e, no fim do turno, saiu de novo como
contato "Chegou enquanto eu respondia" no bloco "Enquanto você estava fora", com popup, 6 s depois
de o texto já estar no bloco do bom dia. Na fila de prod, as 3 vezes em que algo foi segurado com
`neo_turn` eram resultado da conversa em que ele tinha acabado de escrever: o mesmo "entrega do
guardado" em 25/11 e 27/11, e o Sistema X do §21.1. Agora `awaited` também é medido no turno
(`delivery.gate_decision`). Resultado de outra conversa no meio do turno continua esperando o fim
dele. Em prod, sem commit.

**Não mexido, de propósito:** a rotina "lazer" como `focus` é escolha do Daniel
(confirmada 26/11: com o `awaited`, o que ele pede no lazer chega; o resto espera); o
"(no caminho, 1 passo falhou e eu contornei)" vem do `driver._honest` (decisão do
browser local); a sujeira do texto de saída do navegador fica com ele.

**Falta:** E2E (job do navegador durante a rotina de foco, e volta com item segurado).

## 22. Saudação na ilha, bom dia sem a agenda e entrega confirmada (27/11) — EM PROD

**O caso (sessão 306d6a51, contato `1c6ec69c`, 27/11 08:22).** Duas falhas no texto e uma
na entrega:

1. O redator escreveu "Bom dia, Daniel. As notícias de hoje estão prontas, são 18 tópicos e
   quase 5 minutos de áudio. Quer ouvir?". A trava `mentions_items` (§21) recusou, porque o
   texto não citava o resultado do Portwatch guardado 2 min antes (`composer=template:items`).
2. O template escreveu tudo o que o código entregou: a rotina do dia inteira (cada janela, com
   o detalhe), as horas de ontem e a primeira linha crua do resultado (markdown, cortada no
   meio da palavra). 468 caracteres.
3. O Mac acordou sozinho às 08:19 (dark wake), reconectou e voltou a dormir. Às 08:22:09 ele
   desbloqueou, o bom dia disparou e às 08:22:14 o core empurrou pela conexão das 08:19, já
   morta. O item saiu da fila em memória, o `send_json` falhou, o app reconectou às 08:22:24 e
   ninguém reenviou (`delivered_at` vazio). O gatilho do bom dia é o desbloqueio, justamente o
   momento em que a conexão costuma estar velha.

**Bom dia (`core/attention/release.py`).** Só saudação e notícias. `[attention]
greeting_routine` e `greeting_yesterday` (ambos `false`) religam a rotina do dia e as horas de
ontem. O que ficou guardado não entra no texto do bom dia: cada item volta com o próprio popup
(`_own_popups`, até `items_per_contact`; o resto entra no chat em silêncio). Sem item no
texto, a trava não cobra nada e o botão "Depois" não aparece. `_short` (linha do item nos
outros contatos) tira o markdown (marcador de lista/título, `**`, `__`, crase; o `_` de nome de
arquivo fica) e corta entre palavras.

**Ilha (`core/attention/island.py`, puro).** Contato sem item guardado no texto, em modo
`text`, com até `[attention.island] max_chars` (160) e sem quebra de linha ganha
`payload.attention_island = {text, hold_s, icon, busy_wait_s, contact_id}`. Tempo na tela =
`hold_base_s` + `hold_ms_per_char` × caracteres, entre `hold_min_s` e `hold_max_s` (4–9 s).
Ícone pelo tipo: `morning` (bom dia), `routine` (volta de rotina), `return` (o resto); o Swift
traduz para SF Symbols (`sun.max.fill`, `clock.arrow.circlepath`, `figure.walk.arrival`).

**Desktop.** `websocket.rs`: notificação que o popup mostraria e que tem `attention_island` vai
para `notch_host::island_greet`, que manda `{"type":"greet",…}` à ilha e guarda a notificação.
A ilha responde na hora `greet_status` = `shown` | `queued` | `declined`; sem resposta em 4 s
(processo travado), ou com `declined`, sai o popup de sempre: a saudação nunca some por causa
da ilha. `greet_open` (clique) vira a ação `open_channel` do popup (abre o bloco no #geral).

`NeoNotchHost.swift`, `GreetController`: um painel próprio por cima da ilha, como o chip do
Live, sem mexer na máquina de estados dela. Nasce do quadro ATUAL da ilha (preto sobre preto:
parece a ilha crescendo), cresce com a curva do tema, mostra o ícone e o × nas asas do recorte
(6 pt da borda da câmera real, `NotchGeometry`), o texto embaixo, e volta ao quadro da ilha
antes de sumir. Ícone e × saem de trás da câmera (no Zen em cascata). Mouse em cima pausa o
tempo; × fecha; clique no resto abre o bloco. Live ligado, ilha em peek/expandida ou turno
digitado em voo: espera até `busy_wait_s` (60 s), depois `declined`. Tela cheia: `declined`.
Enquanto a saudação está na tela, o hover da ilha fica suspenso (`saudacaoNaTela`).

**Entrega confirmada (`core/notifications/device_notif_broadcaster.py`, rota
`/ws/devices/notifications`).** O desktop conecta com `ack=1` e confirma cada notificação
(`{"type":"ack","id":…}`); a confirmação grava o `delivered_at`. Até confirmar, ela fica na lista
do aparelho (por `device_id`, não por conexão), inclusive a que chega no intervalo sem conexão
(o `push_now` tenta todos os aparelhos pareados). Na conexão seguinte, a fila nova já nasce com
o que não foi confirmado e ainda tem até `[notifications] replay_window_s` (600 s), sob o mesmo
lock do envio. O desktop lembra os últimos 200 ids e não mostra duas vezes (confirma de novo).
A rota agora lê e envia juntas: o cliente que fecha derruba o envio na hora. Conserto junto: a
conexão velha que morria depois da nova desregistrava a NOVA (`disconnect` só tira a própria
fila). Aparelho sem `ack=1` segue como antes. A lista vive em memória (reload do neo-core apaga).

**1º E2E (27/11 14:41):** "Simular bom dia" saiu na ilha e a confirmação gravou o
`delivered_at` 0,24 s depois. Os cliques seguintes foram segurados pela pergunta em aberto do
#geral (D1, canais-plan §13): o "Quer ouvir?" do primeiro travava os testes por
`open_question_min`. Agora o contato simulado não passa por essa trava (o de verdade, sim).

**Cabeçalho cheio (27/11, pedido dele: "ficou muito vago").** A faixa da câmera tem as duas
asas ocupadas: ícone + nome na ponta esquerda (`title` em `island.py`: a rotina pelo nome que
ela deu, a saudação pela hora no bom dia, "De volta" na volta, "Neo" no resto) e, na ponta
direita, o × com um anel do tempo que falta (para com o mouse em cima) e, ao lado dele, o
**Ouvir** no bom dia com notícias (`action: "news"` → `greet_action` → a ação
`attention_news` do popup: toca as notícias e registra a reação) ou a hora nos outros. A
largura sai das duas asas e do texto (`GreetLayout`).

**O "Ouvir" demorava 21 s (27/11 18:08 UTC).** As notícias estavam prontas no servidor,
mas não no Mac: o `noticias_player::preparar` baixava as 18 faixas uma por uma e só então
mandava `player_load`. Agora (desktop): o contato que oferece as notícias dispara o
`prefetch` assim que chega (`offers_news` em `websocket.rs`); os downloads correm 6 de cada
vez (`DOWNLOADS_JUNTOS`, ordem mantida), gravam em `.part` e renomeiam (o player nunca pega
faixa pela metade) e uma preparação por vez (`PREPARO`): o "Ouvir" no meio do prefetch espera
e acha o cache pronto. Na ilha, o "Ouvir" não fecha mais a saudação: ela vira "Preparando as
notícias, só um momento…" com um indicador no lugar do botão e fecha no `greet_done` (player
começou; erro = o motivo por 5 s; prazo 60 s). Depois de fechar com o ponteiro em cima, a ilha
não abre pelo hover até ele sair (`esperaSair`): antes ela expandia sozinha por baixo do clique.

**Teste do reenvio:** "Simular bom dia em 15 s" no cartão de teste (`delay_s` em
`POST /presence/simulate`, tarefa no servidor). Sem o atraso, o envio saía em menos de 1 s e
chegava antes de o Wi-Fi cair (dois testes de 27/11, 14:51 e 14:55 UTC).

**Falta:** E2E pelo Wi-Fi desligado no meio do envio
(reenvio); medir o bom dia real de 28/11 (`delivered_at` preenchido, "reenviando N" no log se a
conexão estiver velha).

## 23. Histórico do plano

- 23/11 v1: presença, pauta, porteiro, bom dia.
- 23/11 v2: todo push passa pela fila (gate único, começa com todas); e-mail virou funil
  (regras → `direct` por e-mail / digest diário) com reputação tirada das flags do Gmail; rotina do
  PKS com horário estruturado; rotina observada.
- 24/11 v3: **nomes técnicos em inglês** (arquivo renomeado de `presenca-e-pauta-plan.md`); **modos
  `stealth`/`text`/`voice`** (o `voice` abre o Live e puxa o papo); **ContactPolicy no PKS**, escrita
  só por tool tipada, com campos reservados; **janelas de exclusão aplicadas em código**; **canal
  externo no Discord** por webhook (o WhatsApp entra depois pela mesma interface); **`email_watch`
  por caixa com modo `test`** (shadow, zero LLM, backfill de 14 dias) antes do `on`.
- 24/11 **F0 implementada**: sensores no Swift, `presence.rs`, rota e `presence_signal`; mic por processo
  (o `corespeechd` abre o mic em parte do tempo); relatório `scripts/presence_report.py` (§14).
- 24/11 **F1 implementada**: máquina de estados pura com regras tiradas do dia real da F0, estado
  ao vivo refeito do log, gatilhos só no log, linha no diário do turno, tela Presença no painel (§15).
- 24/11 **F2 implementada**: `deliver()` único (7 produtores), portão com `NEO_ATTENTION_MODE`
  off/shadow/on, fila + contato na volta com o segurado em silêncio, política no PKS com campos
  reservados, parser de faixas e prazos, 7 tools pela skill `contato` (§16).
- 24/11 **teste rápido** (simulação de saída/volta, notificação de teste, botões no painel,
  `scripts/attention_e2e.py`) e medição do Amphetamine; `resumed_by` no sensor (§17).
- 24/11 **F3 implementada** (§18): porteiro puro, redator (Haiku com template de reserva), bom dia com
  as notícias e skill armada, orçamento só para o proativo, turno do Neo como ocupado, rotina com hora
  no PKS (`routine_set`, foco, sono, "como foi o treino?"), `voice` abrindo o Live falando, botões.
- 25/11 §19 (canal "Neo") substituído por `docs/canais-plan.md`.
- 25/11 **§20, só plano**: volta longa (40 min) com assunto obrigatório; rotina conhecida costurada no
  mesmo contato; retomada do trabalho pelas sessões de agente (foto na saída, no Mac); uso de apps por
  acumulador no Mac e catálogo de categorias; rotina observada com rollup próprio; tirar o perfil do
  Daniel (academia/treino) do código e do prompt. Fases V0–V5.
- 25/11 **V0 + V1 em prod** (§20.10): rotina genérica com `phrase`, volta longa de 40 min com assunto
  obrigatório, abertura e número de perguntas decididos em código, prompt do redator medido por A/B.
  Botão "Continuar" descartado por enquanto (decisão 1).
- 26/11 **§21 em prod**: o que ele está esperando passa o ocupado (`awaited_min`), aviso do meio
  deixa de ser `awaits_owner`, um job = um item (`job:<id>`), um popup por item na volta e só se
  ainda espera, redator obrigado a citar os itens, pilha de cartões no host do Mac.
- 27/11 **§22 em prod**: bom dia só com saudação e notícias (rotina do dia e horas de ontem atrás
  de chave), itens guardados no popup de cada um, saudação curta na ilha da notch
  (`attention_island` + `GreetController`), entrega ao desktop com confirmação e reenvio na
  reconexão (`ack=1`).
- 27/11: o turno do Neo deixa passar o que ele espera (`awaited`): o "entrega do guardado" das
  notícias voltava depois do turno como contato no "Enquanto você estava fora", com popup.
