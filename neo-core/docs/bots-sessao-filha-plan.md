# O Neo delega para si mesmo: a sessão filha (degrau antes do repasse entre bots)

> Status (28/11/2026): **S0 medida; S1 EM PRODUÇÃO em `mode = "shadow"`, sem commit** (§13).
> Falta o Daniel rodar a migration `bs1f2l3h4a5d` para a delegação de verdade ("à parte, …" ou
> `mode = "on"`). **D12–D19 confirmadas pelo Daniel em 28/11, todas como recomendado** (§10).
> Revisão 1 (28/11, perguntas dele): composição do prompt medida (§2), briefing em três camadas
> (§4.2), kit fechado e prompt de trabalho na filha (§4.3), fim da etapa por estado (§4.5).
> Revisão 2 (28/11): o repasse e a tela usam a entrega em camadas de
> `resposta-final-e-bastidores-plan.md` (F1–F7 em prod): conclusão, resultado e bastidores
> (`core/jobs/camadas.py`), linha de pensamento que se recolhe na entrega, voz só da conclusão.
> Fica entre `bots-plan.md` (parte 1, bots por @) e `bots-repasse-plan.md` (parte 2, corridas):
> monta, com **um bot só, o próprio Neo**, as peças que a O2 do repasse precisa (corrida, etapa,
> sessão isolada, modo de turno, executor, repasse), sem as peças de risco (planejador, portão MCP,
> corpos CLI, paralelo, cartão de aprovação).
> Convenção: identificadores (código, banco, `neo.toml`, payloads) em inglês; texto e interface em
> português.

## 1. O pedido (Daniel, 27/11)

No canal ele escreve "monta um documento pdf sobre a primeira revolução industrial em 4 páginas no
máximo". O bloco que recebeu a mensagem **não faz o trabalho nele mesmo**: abre uma **sessão filha**,
que pesquisa, escreve, gera o PDF e confere. Ao bloco (o **pai**) voltam só a resposta formatada e o
arquivo.

Se depois ele pede uma alteração ("deixa em 3 páginas e põe uma linha do tempo no fim"), o pai
**leva o pedido à sessão filha onde o PDF foi feito**, ela altera lá, e o pai repassa a resposta.

O pai é delegador e repassador. A sujeira do trabalho (rodadas de ferramenta, saídas do sandbox,
caminhos, tentativas) fica na filha. É o desenho dos bots com o Neo chamando a si mesmo: o `@neo`
à parte é o primeiro bot.

## 2. Por que agora, e por que assim

- **O que faz o contexto subir (medido em 28/11 no diário, 66 turnos de trabalho com 4+ rodadas,
  21 dias, `ler_rodadas` dentro do container, só números):**

  | fatia | em toda rodada? | % de tudo que foi enviado | % no pico (última rodada) |
  |---|---|---|---|
  | esquemas das tools (81 na mesa; 73 com esquema = 78 mil caracteres, ~19,5 mil tokens) | sim | **46,6%** | 48,5% |
  | prompt de sistema `[0]` (~38 mil caracteres) | sim | **23,2%** | 24,5% |
  | blocos de sistema (workbench, arquivos, skills, casa, deep_read, avisos: ~18 mil) | sim | 12,7% | 13,3% |
  | trabalho do turno (chamadas e resultados de tool, acumulando) | cresce | 16,2% | 12,3% |
  | histórico de turnos anteriores | sim | **1,1%** | 1,2% |
  | o pedido | sim | 0,2% | 0,2% |

  **O maior responsável é o custo fixo por rodada** (~135 mil caracteres, ~34 mil tokens, 83% do
  total), multiplicado pelo número de rodadas: um turno de 17 rodadas manda ~2,3 milhões de
  caracteres só de parte fixa. Os resultados de tool só dominam em turno muito longo (36 rodadas:
  50%). O histórico quase não pesa: o `tool_trace` guardado tem 1,2 mil caracteres em média e o
  orçamento de histórico tem teto. No prompt `[0]` do turno de 28/11 entram, por exemplo, 9,7 mil de
  exemplos de nome errado, 4,3 mil de preferências de comunicação, 3,3 mil de "como escrever o
  comando" do Mac, 2,3 mil de arquivos de outras conversas e 2 mil de duas playlists recuperadas da
  memória, nada disso útil para montar um PDF.
- **Consequência para este plano:** uma filha com o mesmo prompt e as mesmas 81 tools **não
  economizaria quase nada**. O ganho vem de a filha rodar em **modo de trabalho**: kit fechado de
  tools (13 tools de documento = 16 mil caracteres, contra 78 mil) e prompt de trabalho (~15 mil,
  contra ~56 mil de `[0]` + blocos). Estimativa: ~31 mil caracteres por rodada, contra ~135 mil
  (≈ 4×). É também o desenho dos bots: lista fechada de tools por bot.
- **O que ainda suja o pai** (menor, mas real): o corpo do bloco alimenta a R3 do roteador
  (`content_tsv`), o caderno e o resgate semântico da sessão.
- **Medido em prod (27/11, 30 dias, só agregados):**

  | onde | respostas | com tools | com 4+ tools | com arquivo | rastro guardado (média · p90 · máx) |
  |---|---|---|---|---|---|
  | conversas do desktop (`neo-desktop-tauri`) | 910 | 372 | 83 | 76 | 1.159 · 2.410 · 32.982 caracteres |
  | canais (`neo-channel`) | 48 | 12 | 0 | 1 | 418 · 555 · 753 |
  | agenda (`neo-scheduler`, com canal) | 33 | 24 | 5 | 0 | 780 · 1.483 · 2.520 |

  **O trabalho pesado ainda mora nas conversas, não nos canais** (0 turnos com 4+ tools no canal em
  30 dias). Começar pelo canal, como ele pediu, é o lugar certo para aprender; o ganho grande vem
  quando a S5 estender às conversas.
- **Quase tudo já existe** (§3). O que falta é juntar essas peças com nome de bot, e é exatamente o
  que a O2 do repasse ia montar de uma vez, com o planejador e os envelopes juntos.

## 3. O que já existe e vira peça

| peça | onde | papel aqui |
|---|---|---|
| turno inteiro sem ninguém na frente, numa sessão própria | `core/scheduler/runners.py: _run_prompt` | molde do turno da filha (`process_user_input` com `metadata.source`, `unattended`, timeout) |
| `agent_job` + `JobManager` | `core/jobs/manager.py` | a etapa roda como job: claim, heartbeat, reconciliação, semáforo |
| entrega na sessão de origem | `core/jobs/dispatcher.py: dispatch` | o repasse: grava no pai e publica `chat_message` com `session_id` do bloco; `files` vai junto |
| entrega em camadas | `core/jobs/camadas.py`, `entrega.conclusao` no dispatcher (usada sem redator) | o repasse declara `conclusao` + `relatorio` + `bastidores` + `cerebro`; o dispatcher monta o `msg_metadata.delivery`, a notificação e a linha da fila de atenção |
| andamento vira pensamento | `papel_da_mensagem` (resposta com `async_job` no `tool_trace` = `progress`), `groupTrail` + `ThoughtLine` no desktop | a "faixa" da filha: a resposta "Continuo à parte" é andamento do job da etapa e se recolhe no ⓘ quando o repasse chega |
| bastidores para o cérebro | `nota_de_bastidores` em `session_manager._render_history` | o pai sabe que a tarefa foi feita na filha (id da sessão e da etapa) sem isso aparecer no balão |
| voz só da conclusão | `useLiveMode`, notch, "Enquanto você estava fora" | no Live, o repasse fala uma ou duas frases, não o texto inteiro |
| "passou do orçamento, vira tarefa" | `JobManager.adopt_running` (`neo_bash` > 120 s), `comando_local` (> 90 s) | a espera curta do pai antes de soltar o trabalho em segundo plano |
| turno que não aprende nem se emociona | `_learns_from_turn`, guardas de `source == "schedule"` (birra, afeto) | o modo de turno `bot_step` generaliza essas guardas |
| tools client-side fora da mesa | `metadata.unattended` | a filha não pede nada ao Mac |
| classificador com `onde` e `tipo_tarefa` | `core/router/intent_router.py` | sinal da porta de delegação (§5.1) |
| roteador do canal + juiz de contexto | `core/channels/router.py`, `judge.py` | o bloco continua escolhido como hoje; o juiz também confere a alteração fraca (§5.4) |
| registro de arquivos | `core/files/ledger.py` (`file_link`, `versao_de`) | o PDF da filha aparece em "ARQUIVOS DESTA CONVERSA" do pai; a alteração vira versão |
| lista Conversas filtrada por `service` | `api/routes/desktop.py` | sessão filha com `service = "neo-bot-step"` já fica fora da lista |
| `awaited` no portão de atenção | `core/notifications/delivery.py: _awaited` | o repasse é o que ele está esperando |

## 4. O desenho

```
 Daniel no #geral ──► roteador do canal (igual) ──► bloco = sessão PAI
                                                     │ mensagem salva, PKS/extração (igual, uma vez)
                                                     │ classificador (igual)
                                                     ▼
                                            porta de delegação (código)
                                   fica no pai ◄──┤├──► delega
                                                     │ bot_run + bot_step(bot="neo")
                                                     │ sessão FILHA (service neo-bot-step)
                                                     │ agent_job(kind="bot_step")
                                                     ▼
                         turno da filha (modo bot_step): pesquisa, sandbox, file_save, confere
                                                     │ resposta final + arquivos
                                                     ▼
                         repasse (código): neo_answer@1 → mensagem no PAI com o arquivo,
                         sem tool_trace, sem server_steps, sem redator
```

### 4.1 O caminho de um pedido novo

| passo | onde | o quê |
|---|---|---|
| 1 rota | `core/channels/router.py` | igual: o roteador escolhe o bloco |
| 2 mensagem | `ai_service` | igual: salva no bloco pai; extração de preferência e PKS rodam aqui, uma vez |
| 3 porta | `core/bots/self/delegate.py` (puro) | `should_delegate(decision, text, settings) → Gate(delegate, why)` (§5.1). Só em turno de canal nas S1–S4 |
| 4 corrida | `core/bots/self/run.py` | cria `bot_run`, `bot_step(bot="neo", key="main")`, a sessão filha e o `agent_job(kind="bot_step", session_id=<pai>)`. A mensagem dele entra na filha como 1ª mensagem, com `msg_metadata.relayed_from = <id no pai>` |
| 5 espera curta | turno do pai | espera até `inline_wait_s` com status "À parte: …" (o `progress_note` do job). Terminou dentro: a resposta do pai **é** o repasse. Passou: o pai responde "Continuo à parte e te entrego aqui." (texto fixo, sem LLM) e o job segue. Essa resposta grava `tool_trace = [{tool: "delegate", async_job: true, job_id}]`: o `papel_da_mensagem` a marca como `progress` e o desktop a desenha como linha de pensamento, que se recolhe no ⓘ do repasse |
| 6 turno da filha | runner `bot_step` → `process_user_input(session=filha)` | modo de turno `bot_step` (§4.3), com o histórico da filha |
| 7 repasse | `core/bots/self/relay.py` + dispatcher | só quando a etapa está `delivered` (§4.5): o envelope `neo_answer@1` (§6) vira `extra_metadata.entrega` em camadas do job (`conclusao` = a conclusão da filha conferida por `problemas_da_conclusao`, ou "Pronto: <título>." se falhar; `relatorio` = o texto da filha, aberto; `bastidores` = "feito à parte" + sessão filha; `cerebro` = "alteração desta tarefa vai à sessão filha <id>") + `files`. O dispatcher grava no pai com `msg_metadata.delivery` e `msg_metadata.bot_step`; o relay grava o `file_link delivered` no pai |

**Um dono da entrega por vez.** `spec.delivery = "inline"` enquanto o pai espera: o dispatcher não
entrega. Na hora em que a espera estoura, o pai troca para `"dispatch"` com `UPDATE` condicional; se
o job já tinha terminado nesse meio, o próprio pai entrega. Nunca duas respostas (o `_turno_ja_gravou`
continua como rede).

### 4.2 O que a filha recebe do pai: o briefing

"faz um pdf daquela forma que você me disse antes" não serve à filha como está: ela não tem o
"antes". Passar as últimas falas também não basta (o "antes" pode estar 30 mensagens atrás ou em
outra conversa). Medido em 60 dias: 68 pedidos de arquivo, 5 deles apontando para algo dito antes;
55 de 695 mensagens no total. Pouco, mas são exatamente os que quebram.

O briefing tem três camadas, e só a primeira é escrita por modelo:

1. **A tarefa reescrita** (LLM, slot `planner`, chamada pequena, não o cérebro de 135 mil
   caracteres). Entra: a mensagem dele, as últimas `parent_context_messages` falas do pai (só texto),
   a lista de arquivos do pai e, se preciso, até `brief_max_rounds` chamadas de `conversation_recall`
   / `file_list` (só leitura). Sai em JSON com schema: `task` (objetivo, formato, restrições,
   decisões de conteúdo), `refs` (ids das mensagens e arquivos em que se apoiou) e `unresolved`
   (o que não achou). É o "planejador só escreve o `task`" do repasse.
2. **As fontes, íntegras** (código). Para cada `ref`, o código confere que existe e é dele, e anexa
   o **texto literal** da mensagem (teto `brief_ref_max_chars`) e o arquivo. Se a reescrita resumir
   mal "a forma que você disse", a filha ainda lê a forma original. O modelo escreve, o código
   entrega, como no `_entrega` do dispatcher.
3. **A guarda do que não pode cair** (código). Números com unidade ("4 páginas", "no máximo"),
   formato (pdf, docx, planilha) e nomes próprios da mensagem dele precisam estar no `task`; o que
   faltar entra como "Restrições do pedido original: …", copiado da mensagem. O pedido literal vai
   sempre junto.

**`unresolved` não vazio → o pai pergunta**, com a dúvida que o planejador escreveu ("qual forma: a
do resumo em tópicos de ontem ou a do relatório da semana passada?"), e a filha não nasce. Sem
chute.

A filha também pode perguntar no meio (`ask_parent`): a etapa vai a `asking`, a pergunta aparece no
bloco pai, e a resposta dele volta à filha pela F1/F3 (§5.2).

Nada de caderno do pai, bloco-ponte ou histórico bruto do pai.

### 4.3 O modo de turno `bot_step` (a parede que a B2 e a O2 reaproveitam)

`metadata.source = "bot_step"`, com `bot`, `run_id`, `step_id` e `user_id` explícitos.

| peça do turno | na filha | por quê |
|---|---|---|
| histórico | o da própria filha | a alteração precisa do PDF, dos caminhos no `/workspace` e do que já foi tentado |
| PKS | lê (é o Neo: `memory: owner`), **não grava** | o que ele disse já foi aprendido no pai |
| extração de preferência | não (`_learns_from_turn` falso) | o pedido seria aprendido duas vezes (o furo da agenda, `fai_20261125_56bi`) |
| afeto, birra, límbico, registro | não | já passaram pelo pedido no pai |
| rotação, continuidade, roteador do canal | não | a filha não é bloco de canal |
| tools | **kit fechado pelo tipo da tarefa** (`[bots.self.kits]`: documento = sandbox + arquivo + web + `deep_read` + caderno, 13 tools, 16 mil caracteres, mais `file_stage`, `search_pks` e `job_status`, que a S0 achou nos turnos reais) + `step_deliver` + `ask_parent`; tools de skill só pelo `skill_read`. Nunca client-side, nada que age fora (e-mail, WhatsApp, Home Assistant, agenda, envio), nunca a própria delegação | os esquemas são 47% do que vai ao modelo (§2); `can_act: false`; profundidade 1 (D5 dos bots) |
| prompt de sistema | **prompt de trabalho**: tom em poucas linhas, workbench, arquivos, continuação, o briefing (§4.2). Sem exemplos de nome, comando do Mac, casa, e-mail, arquivos de outras conversas, documentos recuperados | o `[0]` de hoje é 23% e quase nada dele serve à tarefa |
| classificador | reaproveita a decisão do pai (`metadata.precomputed_decision`) | não pagar 2,5 s duas vezes |
| caderno | nota da sessão da filha | o resultado do job entra no caderno pelo `_note_result` com a sessão do pai, como hoje |
| modelo | o do chat que o pai usaria (`metadata.model`) | o `BOT.md` do `@neo` só na B0 |

Uma função só decide o que liga e desliga (`TurnMode.of(metadata)`), no lugar dos `source ==
"schedule"` espalhados. O turno agendado vira mais um modo da mesma tabela.

### 4.4 A alteração vai à filha

"deixa em 3 páginas e põe uma linha do tempo no fim", escrita no bloco pai:

1. o roteador do canal põe a mensagem no bloco pai (igual);
2. `core/bots/self/followup.py` (puro, no molde do roteador) escolhe entre as filhas do bloco (§5.2);
3. achou a filha X: novo `bot_run` (a origem é esta mensagem), com uma etapa `resumes_step_id = <etapa
   do PDF>` e a **mesma** `session_id`; a mensagem é copiada para a filha (`relayed_from`);
4. o turno da filha roda com o histórico dela inteiro, altera, `file_save` grava a versão nova
   (`versao_de` no ledger);
5. o repasse volta ao pai com o arquivo novo, pelo mesmo caminho do §4.1.

Uma pergunta **sobre** o resultado ("quem foi James Watt?") não é alteração: fica no pai e a porta
decide de novo (conversa → o pai responde; tarefa nova → filha nova).

### 4.5 Quando a filha terminou: o fim é um estado, não uma mensagem

O turno do Neo solta várias falas até a conclusão, e a última `is_final` não é confiável:

| o que aparece | por que não é a conclusão |
|---|---|
| fala intermediária da cascata ou do `[[HANDOFF:continuar]]` | vira bolha persistente, mas a cadeia continua |
| "Parei este turno aqui…" (`_CYCLE_CLOSING_MESSAGE`) | terminador forçado do orquestrador |
| "Comecei, te aviso quando terminar" | o trabalho está num job (`neo_bash` adotado > 120 s, `deep_read`, navegador); o resultado vem num turno de continuação (`then`) |
| "Não consegui responder agora —" (`TURN_FAILED_REPLY`) | falha do turno |
| aviso ou pergunta no meio de job (`publicar_durante`) | o job segue |
| nada (`final` vazio) | turno pediu tool do Mac sem ninguém na frente |

Por isso a etapa só é entregue quando o **código** vê todas as condições:

1. **o turno da filha acabou** normal: sem terminador forçado, sem prefixo de falha;
2. **nada aberto na filha**: nenhum `agent_job` com `session_id = <filha>` fora de estado terminal,
   nenhum `then` pendurado (o `_ultimo_job_sem_continuacao` já existe), etapa fora de `asking`;
3. **o envelope veio**: a filha chamou `step_deliver(text, files, status)` (o precursor do
   `envelope_out` da O5), validado no `neo_answer@1` (§6).

E a transição é única: `UPDATE bot_step SET status = 'delivered' WHERE id = … AND status IN
('running', 'waiting')`. Uma segunda entrega é recusada.

O que o código faz quando falta alguma condição:

- **job aberto na filha** → etapa em `waiting` (a faixa mostra "esperando: <job>"). O resultado do job
  cai **só na filha** (política de entrega nova `session`: grava na sessão, nunca publica bolha nem
  popup), e o `then` padrão da filha é "termine e entregue com `step_deliver`".
- **turno acabou sem `step_deliver` e nada aberto** → no máximo `nudge_max` (1) turno de cobrança na
  filha, com texto fixo: "Você não entregou. Chame `step_deliver` com a resposta final e os
  arquivos, ou com `status = failed` e o motivo." (o deepseek-v4.1-flash já escreveu tool como
  texto, `[[wm_write]]`, na agenda: confiar só na tool seria frágil).
- **ainda sem envelope** → entrega `partial` montada pelo código: a última resposta normal da filha +
  os arquivos que a filha gravou desde o início da etapa (pelo ledger), com o aviso "entrega parcial"
  no pai. Nunca calado.
- **`step_timeout_s`, heartbeat perdido, `--reload`** → `failed`; o pai diz que caiu e oferece tentar
  de novo.

Nada do que a filha fala no meio chega ao pai: o pai mostra só a faixa (do `progress_note`) e, no
fim, o envelope.

### 4.6 Na tela (desktop)

- No bloco: a mensagem dele → a **linha de pensamento** "À parte: PDF primeira revolução industrial"
  com o ponto pulsando (a `ThoughtLine` da resposta final e bastidores, com `AGENT_NAME` do kind
  `bot_step`) → o repasse: a conclusão, o cartão de resultado aberto com o texto da filha, o arquivo,
  o selo **"feito à parte"**, **Abrir a sessão** e **Continuar nesta tarefa**. A linha de pensamento
  some e vai para o ⓘ, junto com a sessão filha e a duração.
- **O `ChannelView` ainda não desenha trilha nem cartão** (fora do plano da resposta final, §11
  dele): a S2 leva `groupTrail`, `ThoughtLine` e `DeliveryParts` para os blocos do canal.
- **Abrir a sessão** abre a filha no chat só para leitura, pelo mesmo caminho do "abrir o original".
- **Continuar nesta tarefa** marca a próxima mensagem para a filha (a F1 do §5.2), como o ícone de
  bloco novo marca o bloco.
- No compositor do canal, ao lado do ícone de bloco novo: **à parte** (força delegar a próxima
  mensagem) e, no repasse, **faz aqui mesmo** (a próxima vai sem delegação). Os dois contam na medida.
- No Live, a voz fala só a conclusão (já é assim para toda entrega em camadas); o texto inteiro fica
  no cartão.

## 5. As decisões em código

### 5.1 A porta: quem delega

Afordância ∧ âncora, como as guardas medidas no corpus:

- **A alteração vem antes da porta.** Se o bloco tem filha recente, a mensagem passa primeiro pela
  §5.2; só o que não for da filha chega aqui.
- **Delega** quando `decision.intent ∈ {DIRECT_RESPONSE, SERVER_TOOL}` ∧ `onde == "sandbox"` ∧
  **âncora no texto**: um artefato (pdf, docx, documento, planilha, xlsx, csv, apresentação, slides,
  relatório, gráfico, imagem, áudio, mp3, zip, vídeo, legenda, tabela) ou verbo de produção (monta,
  gera, cria, escreve, converte, compila, compara, pesquisa…) numa mensagem de 6 palavras ou mais.
  O léxico mora em `[bots.self]`, não no código. **Sem `tipo_tarefa`**: na S0 o classificador chamou
  "baixa o vídeo do YouTube … e me manda aqui" de `simples` (§9, S0).
- **Nunca delega:** `onde ∈ {maquina, navegador}` (precisa do Mac; o navegador local já é job),
  `CLIENT_TOOL`, `HOME_ASSISTANT`, `WHATSAPP_MESSAGING`, agenda, música, pedido que mistura produzir e
  agir ("monta o pdf e manda pro João", D15), turno agendado, turno `bot_step` (sem recursão).
- **Explícito ganha:** ícone **à parte** (`delegate = "force"`) e **faz aqui mesmo** (`"never"`).
- **Modo** `[bots.self] mode = "off" | "shadow" | "on"`. Em `shadow` a porta decide e grava em
  `msg_metadata.delegate` e no diário, mas o turno roda no pai como hoje.

### 5.2 A alteração: qual filha

Candidatas: as etapas do bloco (`bot_run.origin_session_id = <pai>`), uma por filha, as
`followup_max_candidates` mais recentes. A primeira regra que serve decide; todas ficam no diário.

| regra | quando |
|---|---|
| **F1** você escolheu | **Continuar nesta tarefa** (`pick = step:<id>`) |
| **F2** cita a tarefa | nome do arquivo da filha, ou palavra rara do título dela (a mesma conta de IDF do `route_evidence` da R3) |
| **F3** continua a filha em foco | a última fala do pai é repasse da filha X, há até `followup_focus_min`, e a mensagem **não** é de agir (o classificador diz `onde ∈ {maquina, navegador}`, Home Assistant, WhatsApp ou agenda). **Certa** com verbo de edição ou de refazer (muda, coloca, tira, faz, agora, de novo, refaz, embeleza…), queixa do resultado (sumiu, cortou, erro, não tá, faltou, veio…) ou citação do artefato (o pdf, esse arquivo, nele); senão **fraca** |
| **F4** nada serviu | fica no pai; a porta (§5.1) decide de novo |

**Por que a F3 tem o padrão invertido** (S0, 28/11): das 21 mensagens que ele mandou até 30 min
depois de receber um arquivo (45 dias), todas chegaram em menos de 9 min e ~15 continuavam a mesma
tarefa ("quero a do brazil no meio", "cortou a cabeça", "baixa de novo", "dar uma embelezada no xls
ai e me retorna so ele", "o R.A sumiu nesse ultimo arquivo…"). Só 3 eram outra coisa, e as 3 eram
de agir ("abre no meu navegador o mapa…", "pega essa imagem… e coloca no meu perfil do geekhunter").
Exigir verbo no começo pegaria ~5 das 15.

**Fraca → juiz.** O juiz de contexto (slot `channel_router`) recebe a mensagem e a filha candidata
(título, último repasse) e vota `filha | pai`. Aceite em código: alta sempre; média só com o repasse
há até `followup_focus_min`. Com duas ou mais candidatas e sem certeza, o pai **pergunta** com chips
("no PDF da revolução industrial" · "tarefa nova"), sem chute (D17).

## 6. Dados (já com os nomes do repasse)

Uma migration, duas tabelas: o subconjunto de `bots-repasse-plan.md` §3 que este degrau usa. As
outras colunas entram na O1–O5, sem renomear nada.

- `bot_run`: `id, user_id, origin_session_id, origin_message_id, text, status (running · answered ·
  failed · cancelled), created_at, finished_at`. Ficam para depois: `plan`, `approved_at`.
- `bot_step`: `id, run_id, key ("main"), bot ("neo"), kind ("bot"), session_id, job_id,
  resumes_step_id, input jsonb (texto + contexto do §4.2), output jsonb (`neo_answer@1`), status
  (ready · running · delivered · failed · cancelled), rounds, error, created_at, finished_at`.
  Ficam para depois: `depends_on`, `condition`, `body`, `output_schema`, `gate_token_hash`, `scopes`,
  `tokens`.
- **Sessão filha:** `conversation_session` com `service = "neo-bot-step"`, `channel_id` nulo,
  `session_metadata = {run_id, step_id, parent_session_id, bot: "neo", title}`. Fora da lista
  Conversas pelo filtro de `service` que já existe. Remover o bloco pai esconde as filhas junto.
- **Envelope `neo_answer@1`** (`neo-core/bots/schemas/neo_answer@1.json`): `{conclusion, text, files:
  [{file_id, name}]}`, `additionalProperties: false`, `conclusion` com o teto `conclusion_max_chars`
  do `[delivery]` (vira a camada conclusão), `text` com teto `relay_max_chars` (vira o `relatorio`), até 10 arquivos, cada
  `file_id` conferido (existe e é do usuário), mais `status` (`done` · `partial` · `failed`). Vem da
  tool `step_deliver` (tool de servidor comum no modo `bot_step`); na O5 ela vira o `envelope_out` do
  portão MCP, com o mesmo schema.
- **Briefing:** `bot_step.input = {text, task, refs, quotes, constraints}` (§4.2), guardado para a S0
  e a S4 conferirem o que a filha recebeu.
- **Mensagem do repasse no pai:** `msg_metadata.bot_step = {run_id, step_id, child_session_id,
  title}` + `files`. No histórico que o modelo do pai lê, entra como `[feito à parte: <título>] …`
  (como o `[@pesquisa] …` dos bots).
- Migration em prod: quem roda é o Daniel.

## 7. Constantes (`[delegation]` no `neo.toml`)

A seção era `[bots.self]` no rascunho; `self` como nome de campo do pydantic quebra a mesclagem
do toml com os padrões (`shared/ajustes.py: ler`), então ficou `[delegation]`.

| chave | valor | para quê | fase |
|---|---|---|---|
| `mode` | `"off"` | `off` · `shadow` (decide e escreve o briefing no diário, em segundo plano) · `on` | S1 |
| `step_timeout_s` | 900 | teto da etapa, somando cobrança e espera dos jobs da filha | S1 |
| `parent_context_messages` | 6 | falas do pai que o planejador do briefing lê | S1 |
| `parent_context_max_chars` | 4000 | teto desse contexto | S1 |
| `parent_search_messages` | 3 | mensagens mais antigas do pai achadas pelas palavras do pedido (`content_tsv`) | S1 |
| `brief_timeout_s` | 20 | prazo do planejador | S1 |
| `brief_ref_max_chars` | 3000 | teto de cada fonte citada, íntegra | S1 |
| `relay_max_chars` | 6000 | teto do texto repassado (o cartão) | S1 |
| `max_running_per_user` | 2 | filhas rodando ao mesmo tempo | S1 |
| `nudge_max` | 1 | turnos de cobrança sem `step_deliver` | S1 |
| `quiet_poll_s` | 5 | de quanto em quanto tempo a etapa confere os jobs da filha | S1 |
| `in_chat` | false | S5: vale também nas conversas | S5 |
| `min_words_for_verb` | 6 | verbo de produção sem artefato só conta a partir daqui | S1 |
| `artifact_terms`, `produce_verbs` | listas (padrão no `ajustes.py`) | léxico da porta | S1 |
| `kits` | `{document = [...]}` (padrão no `ajustes.py`) | lista fechada de tools por tipo de tarefa | S1 |
| `inline_wait_s` | 90 | quanto o pai espera antes de soltar em segundo plano | S2 |
| `followup_focus_min`, `followup_max_candidates`, `judge_followup`, `edit_verbs` | 30, 3, true, lista | a alteração (F1–F4) | S3 |

O slot do planejador é novo no painel: **Canais → Briefing da tarefa à parte**
(`delegation_planner`, padrão Haiku 5.5 no OpenRouter).

## 8. Como isto vira o repasse entre bots

| peça daqui | onde entra depois |
|---|---|
| `bot_run` / `bot_step` (subconjunto) | O2 ganha `plan`, `depends_on`, `condition`, `output_schema`… nas mesmas tabelas |
| modo de turno `bot_step` | B2 (paredes) e O2: o turno de qualquer bot é este modo com a persona e a lista do `BOT.md` |
| etapa = `agent_job` + runner de turno | o executor da O2, sem mudança |
| repasse literal + `neo_answer@1` | o repasse em código e os envelopes da O2; com uma etapa, a junção é o próprio repasse; com duas ou mais entra a junção LLM |
| alteração na filha (F1–F4) | refazer uma etapa e o "você no meio" da O3; "pede pro @grana refazer com 12 parcelas" é a F1 com a menção |
| porta de delegação | o leitor da O1: com menção, a forma vem dos @; sem menção, a porta decide se é `@neo` à parte |
| faixa e selo na tela | as telas de corrida da O6 |

Não entra aqui: planejador, validador de grafo, cartão de aprovação (nada age), portão MCP, corpos
CLI, paralelo, mapa, condição.

## 9. Fases

| fase | entrega | pronto quando |
|---|---|---|
| **S0 medir** | ✅ 28/11, só leitura. (b) composição do prompt (§2). (a) porta × 630 interações de 30 dias (235 sessões, diário): com `tipo_tarefa`, precisão 83% (30/36) e cobertura 29%; **sem `tipo_tarefa`, 78% (38/49) e 37%** (adotada). Os perdidos são quase todos música (`onde` nulo pelo atalho), "tenta de novo" de trabalho anterior (vai pela F3) e conversa; 3 dos 11 falsos positivos são continuação (vão pela F3 antes da porta). (c) 21 mensagens depois de arquivo, ~15 continuam a tarefa (F3 invertida, §5.2). (e) 88 turnos com 4+ tools: o kit `document` + `file_stage` + `search_pks` + `job_status` cobre 30 dos 34 que salvaram arquivo (88%); fora do kit, quase só navegador (14), e-mail (4), Zion (4), cadastros (6). (d) o briefing vai medido na S1 em `shadow` (sem gastar a chave agora) | ✅ |
| **S1 filha no core** ✅ em prod (shadow) | migration, `core/bots/self/` (`delegate.py`, `brief.py`, `run.py`, `relay.py`), runner `bot_step` no `JobManager`, `TurnMode` com kit e prompt de trabalho, `step_deliver`, fim por estado (§4.5), política de entrega `session`, `file_link` no pai, `mode = "shadow"` | testes em `tests/bots/self/` (cada linha da tabela do §4.5 vira um teste); em `shadow` o diário diz o que delegaria e o briefing que escreveria; com `force` o pedido do PDF volta ao bloco com o arquivo, o bloco sem `tool_trace`, e a rodada da filha ≤ 1/3 da rodada do pai no diário |
| **S2 espera curta e tela** | `inline_wait_s`, dono único da entrega, `groupTrail` + `ThoughtLine` + `DeliveryParts` no `ChannelView`, selo, **Abrir a sessão**, ícones **à parte** e **faz aqui mesmo** | o PDF de 4 páginas sai numa bolha só quando cabe em 90 s; acima disso, "Continuo à parte" e o repasse depois, sem duplicar |
| **S3 alteração** | `followup.py` (F1–F4), juiz na F3 fraca, `resumes_step_id`, versão do arquivo, chips com duas candidatas | "deixa em 3 páginas" vai à mesma filha e volta com a versão 2; "quem foi James Watt?" fica no pai |
| **S4 ligar e medir** | `mode = "on"` nos canais por uma semana | delegações, acerto da porta (quantos **faz aqui mesmo** / **à parte** corrigiram), acerto da alteração, tempo a mais, falhas |
| **S5 conversas** | `in_chat = true` | é onde está o trabalho pesado hoje (83 turnos com 4+ tools em 30 dias); só depois da S4 |

## 10. Decisões (confirmadas pelo Daniel em 28/11, todas como recomendado)

| # | pergunta | recomendação |
|---|---|---|
| D12 | quem decide delegar? | a porta em código (classificador + âncora do §5.1) e os dois ícones; nunca o modelo do pai |
| D13 | o pai espera a filha? | até 90 s, numa bolha só; depois disso solta em segundo plano e entrega no bloco |
| D14 | o que a filha vê do pai? | o pedido, as últimas 6 falas (só texto) e a lista de arquivos; nada de trace |
| D15 | a filha pode agir (e-mail, casa, Mac, envio)? | não. Pedido que mistura produzir e agir fica no pai, como hoje, até a O1 (sequencial: `@neo` à parte, depois o envio no pai) |
| D16 | dá para escrever direto na sessão filha? | abrir sim, só leitura; escrever pelo bloco (a F1 leva) |
| D17 | alteração ambígua? | uma candidata: o juiz, e sem certeza fica no pai; duas ou mais: pergunta com chips |
| D18 | a filha usa o Neo inteiro ou um kit? | kit fechado por tipo de tarefa e prompt de trabalho; sem isso a filha custa o mesmo que o pai (§2) |
| D19 | como saber que a filha acabou? | estado em código (turno normal + nada aberto + `step_deliver`), uma cobrança, depois entrega parcial; nunca pela última fala |

## 11. Riscos

- **Turno sem ninguém na frente:** `user_id` explícito na etapa; tool user-scoped nova precisa do
  prefixo no registro do SERVER_TOOL (quebrou três vezes, a última com a skill contato,
  `fai_20261126_keas`).
- **A filha precisa do Mac no meio:** com `unattended` o turno cai em CLIENT_TOOL e a etapa falha. A
  porta não delega `onde = maquina`; se escapar, o repasse diz o que faltou e oferece **faz aqui
  mesmo**.
- **Portão de atenção:** o `awaited` mede pela mensagem dele na sessão há até 15 min (`awaited_min`).
  Filha que passa disso com ele ocupado seria segurada: o repasse vai com `awaited` explícito (ele
  pediu). Também não pode virar "Chegou enquanto eu respondia" (`fai_20261127_b25m`).
- **Duas respostas:** dono único da entrega (§4.1) mais o `_turno_ja_gravou`.
- **`--reload` no meio:** o job cai e a reconciliação marca a etapa `failed`; o repasse diz que caiu
  e oferece tentar de novo, sem retomar sozinho.
- **Roteador do canal:** o repasse ainda põe palavras no corpo do bloco (R3). O teto
  `relay_max_chars` limita; o trabalho inteiro fica fora.
- **Custo:** sem `usage` no core não há teto em dinheiro; até lá, `step_timeout_s`, rodadas e
  `max_running_per_user`. A filha sem o histórico do bloco deve sair mais barata por rodada; a S0
  confere.
- **Dois turnos no desktop** dividem o `stream_tx` do Rust (canais C4): a filha roda no core e só manda
  eventos; o pai é o único turno com stream.

## 12. E2E (prompts com menos de 240 caracteres; pedir o id da sessão do bloco)

1. No #geral: "monta um pdf sobre a primeira revolução industrial em no máximo 4 páginas" → faixa
   "À parte", repasse com o PDF; o bloco sem `tool_trace`; **Abrir a sessão** mostra o trabalho.
2. Logo depois: "deixa em 3 páginas e põe uma linha do tempo no fim" → a mesma filha (F3), PDF v2 no
   bloco.
3. "quem foi James Watt?" → responde no pai, sem filha.
4. "liga o ar do quarto" → não delega (a porta registra o porquê).

## 13. Como ficou a S1 (28/11)

**Publicado em prod em `mode = "shadow"`**, sem commit. Desenvolvido numa cópia, com a conferência de
3 vias antes de copiar (nenhum dos arquivos tinha mudado no repo). 32 testes novos em
`tests/bots/delegation/`; a suíte do repo passa inteira (6.113).

**O que roda agora (sombra):** em todo turno de canal, a porta decide e grava em
`msg_metadata.delegate` da mensagem dele (`mode`, `delegate`, `why`, `kit`). Quando delegaria, o
briefing roda **em segundo plano** (o turno não espera) pelo slot novo `delegation_planner` e vai
para a mesma chave e para o diário ("Sessão filha — porta (sombra)": tarefa, fontes citadas,
restrições que faltavam, pergunta). O turno segue no pai como antes. A sombra não toca as tabelas
novas: mede antes da migration.

**Forçar agora:** a mensagem que começa com **"à parte, …"** (ou "a parte:") delega mesmo na sombra,
como o prefixo "sobre o treino, …" da R1 escolhe o bloco. Precisa da migration.

**Código:**

- `core/bots/self/`: `gate.py` (porta), `brief.py` (planejador, fontes íntegras, guarda),
  `envelope.py` (`neo_answer@1`), `completion.py` (fim por estado), `relay.py` (camadas),
  `store.py` (SQL), `tools.py` (`step_deliver`), `runner.py` (a etapa), `delegate.py` (lado do pai).
- `ai_service.py`: `_is_bot_step_turn` (sem aprender, afeto, birra, rotação, continuidade);
  `_delegation_plan` + `_delegate_turn` como ramo do despacho; na filha, `_bot_step_work_prompt`
  (1,3 mil caracteres no lugar dos ~38 mil), sem esclarecimento, catálogo de skill, mídia, casa e
  handoff de skill (só a continuação), e `_bot_step_toolset` (kit `document`, 19 tools, + `step_deliver`).
  A filha pula o classificador (`force_intent = DIRECT_RESPONSE`).
- `core/jobs/manager.py`: `bot_step` roda fora do semáforo (`set_bot_step_runner`, ligado no
  `api/main.py`). `dispatcher.py`: job aberto DENTRO da filha grava só nela, sem bolha nem popup.
  `camadas.py`: `delegate` → kind `bot_step` (a resposta do pai é andamento e se recolhe no ⓘ).
- `session_manager.py`: `is_bot_step_session` (a filha não expira pelo relógio).
- `modules/model_config/store.py`: slot "Briefing da tarefa à parte" (Canais, Haiku 5.5).
- `alembic/versions/bs1f2l3h4a5d_create_bot_run_and_step.py`.

**Diferenças do desenho:**

- A seção é `[delegation]`, não `[bots.self]` (§7).
- O briefing busca o "antes" só na mesma conversa (janela + `content_tsv`); `conversation_recall`
  entre conversas fica para depois. Sem achar, vira pergunta (`unresolved`).
- Aprendizado: o runner roda a extração de preferência **uma vez**, com o literal dele e a resposta
  repassada. O planejador de memória do PKS (`_bg_pks`) não roda para o pedido delegado.
- `ask_parent` (a filha pergunta no meio) ficou para a S3, junto da alteração.

**Fica para a S2:** a espera curta (hoje o pai responde "Vou fazer à parte: … Te entrego aqui" na
hora e o repasse chega pelo dispatcher); a trilha, o cartão e o ⓘ no `ChannelView`; o ícone **à
parte** / **faz aqui mesmo**; o nome e o ícone do kind `bot_step` na linha de pensamento; o `awaited`
explícito para tarefa de mais de 15 min.

**Rollback:** `[delegation] mode = "off"` (sem deploy). As tabelas podem ficar.

### 13.1 O 1º teste real e as correções (28/11)

**O teste** (bloco `19b0f3d5`, filha `1949fccc`, "à parte, monta um pdf sobre a primeira revolução
industrial em no máximo 4 páginas"): a entrega funcionou como desenhado (prompt de trabalho, kit,
`step_deliver` de primeira, PDF de 4 páginas, bloco com 3 mensagens), mas levou 5 min 45 s e **58
chamadas** ao modelo (`minimax-m3.1-flash`, o modelo do compositor), 5,1 milhões de caracteres de
conteúdo. Mesmo assim, ~5,9 milhões a menos do que o bloco gastaria (parte fixa de ~34 mil por rodada
contra ~135 mil). Onde foi o desperdício:

| o quê | rodadas | custo |
|---|---|---|
| listou o /workspace e leu a pasta de um trabalho antigo sobre o mesmo assunto | 6 | 0,23 M |
| baixou um livro e garimpou números que o pedido não pedia (o briefing estava enxuto) | ~10 | 0,9 M |
| HTML em 5 pedaços com `cat >>`: estrutura quebrada, PDF de 12 páginas, conserto | ~25 | ~1,7 M |
| bateu o teto de 32 rodadas; a nota da continuação tinha **35 mil caracteres** e foi repetida em 25 rodadas | 25 | 0,88 M |
| `file_olhar` das 4 páginas, 4 vezes | 4 | imagens |

O botão de baixar não apareceu porque o `list_blocks` não mandava `files` e o `ChannelView` não
desenhava arquivo (`fai_20261128_svdz`). Um `web_fetch` foi barrado ("disparo da agenda"): era uma URL
que não veio de busca (`pt.wikipedia.org/wiki/Manchester`). Com o turno já contaminado por leitura de
web, o portão pediria procedência mesmo com o principal `admin`; o bloqueio está certo e fica.

**Correções (em prod 28/11, sem commit):**

1. **Pasta da tarefa** escolhida pelo código (`delegate.workdir_of`):
   `/workspace/a-parte/<aaaammdd>-<assunto>-<id>`, no briefing ("Pasta desta tarefa") e no `input` da
   etapa. O prompt de trabalho manda não listar nem reaproveitar o resto do /workspace.
2. **Prompt de trabalho** (1,9 mil caracteres): não ampliar o pedido; documento num script Python só,
   sem `cat >>`/`sed`; páginas com `pdfinfo`, texto com `pdftotext`, `file_olhar` no máximo uma vez.
3. **Nota da continuação com teto** (`[cerebro] nota_de_trabalho_valor_max = 200`,
   `nota_de_trabalho_max = 6000`): cada valor numa linha e cortado; falha e arquivo entregue ficam
   sempre; das ações que deram certo, saem as mais antigas, com o aviso. No passo real da 1949fccc:
   33.791 → 6.102 caracteres. Vale para todo turno do Neo que se continua, não só a filha.
4. **Botão no canal:** `list_blocks` manda `files` (`{id, name, sizeBytes}`, a forma do histórico do
   chat) e o `ChannelView` desenha `FileDownloads` (mesmo download e mesma aparência do chat). Vale para
   qualquer arquivo num bloco, inclusive os já entregues.
5. A resposta do pai não termina mais em "no…." (`started_reply`).

Testes em `tests/bots/delegation/test_correcoes_1949fccc.py`; suíte do repo 6.176, typecheck do
desktop limpo. Falta medir no próximo teste: rodadas (alvo: menos de 25), pasta usada, sem `cat >>`,
`file_olhar` ≤ 1.
