# Canais: as sessões que nascem do Neo, agrupadas em blocos — plano

> Status (25/11/2026): **C0 implementada** (desktop, sem commit). D1–D5 confirmadas pelo Daniel.
> Agenda F1 em prod. **C1–C4 em prod** (sem commit; migration `ub3c4d5e6f7a` aplicada);
> `attention_blocks = true` desde 25/11. Falta a C5 (uma semana medindo o acerto do roteador).
> Protótipo: canvas da agenda, artboard **Canais**
> (`https://claude.ai/artifact/3UXHr6pUiZ6nfBCctgKwds#artboard-Canais`), ao lado do artboard da agenda.
> Este plano junta e substitui: `presence-attention-plan.md` §19 (canal "Neo" fixo) e a parte de
> desktop de `agenda-conversa-por-tarefa-plan.md` (revisão 2).
> Convenção: identificadores (código, banco, rotas, payloads, `neo.toml`) em inglês; o texto e a
> interface em português.

## 1. O pedido (Daniel, 24–25/11)

1. Canais como no Discord. O **#geral** também é o Modo Live. No futuro, mais canais, e o Live começa
   por canal.
2. Um canal **agrega sessões de um tipo** (avisos do Neo, tarefas agendadas…). Um canal tem várias
   sessões; uma sessão desse tipo tem **um canal só**, e só aparece dentro dele.
3. O canal não é uma linha do tempo de mensagens: é uma pilha de **blocos**, e **cada bloco é uma
   sessão**.
4. Mensagem escrita (ou falada) no canal: o sistema identifica a sessão do assunto e põe a mensagem
   dentro daquele bloco. Bloco lá atrás **sobe** para o fim da pilha (o mais recente fica perto do
   compositor).
5. A organização e a rotatividade seguem o que já existe no Live: bloco parado fecha; voltar ao
   assunto reabre.

Ele também pediu que o protótipo coubesse na proposta da agenda (o desktop em três colunas), e não
numa casca nova. O artboard Canais faz isso.

## 2. As conversas normais: o que continua igual e o que sai delas

As conversas da lista **Conversas** (as que ele abre e escreve) continuam como hoje:

| | hoje | com canais |
|--|------|-----------|
| sessão | permanente: sem rotação por assunto, sem relógio (`_is_user_owned_chat`) | igual |
| troca de conversa | só por "Novo chat" ou pelo seletor | igual |
| resultado de job pedido nela | volta para ela (`job.session_id`) | igual |
| microfone do compositor dentro dela | fala nela | igual (D4) |
| turno do Neo em andamento = ocupado (F3) | segura popup de resultado até o fim do turno | igual |

O que muda é só o que **deixa de cair nelas** (hoje cai na conversa aberta por engano):

| o quê | hoje | com canais |
|-------|------|-----------|
| bom dia, "enquanto você estava fora", "como foi o treino?" | gravado na conversa desktop mais recente (`sessao_do_desktop`) | bloco no **#geral** |
| resultado de tarefa agendada | bolha na conversa aberta, gravada na sessão `neo-scheduler` compartilhada (D1/D4 da agenda) | bloco da tarefa no **#agenda** |
| resultado de job de OUTRA conversa | bolha na conversa aberta, sem conferir a sessão | só na conversa dona (regra da bolha, §10) |
| Live pela wake word / notch | turno na conversa aberta, com o relógio de 30 min e a rotação do Live | turno no **#geral**, roteado para o bloco do assunto (D4) |

## 3. Modelo de dados

### 3.1 Tabela `channel` (migration nova, depois de `l5m6n7o8p9q1`)

| coluna | para quê |
|--------|----------|
| `id` uuid, `user_id` uuid | dono (5 usuários no banco: tudo por usuário) |
| `slug` text | `geral`, `agenda` (único por usuário) |
| `name` text | o que a lista mostra |
| `kind` text | `general` (abre bloco novo sozinho) ou `schedule` (blocos só nascem de tarefa) |
| `live` bool | o Live pode abrir neste canal (`geral` = true) |
| `position` int | ordem na lista |
| `created_at` | |

Semeada por usuário, no primeiro uso: `geral` (`general`, `live=true`) e `agenda` (`schedule`).
Canal novo no futuro (`email`, `casa`) é uma linha nesta tabela mais uma regra de destino no §4.

### 3.2 `conversation_session` ganha duas colunas

| coluna | para quê |
|--------|----------|
| `channel_id` uuid null (FK `channel`) | o canal da sessão. Uma coluna = **um canal só**, garantido pelo banco |
| `session_key` text null | a chave do assunto, para o código achar a sessão certa sem LLM. Índice único parcial `(channel_id, session_key) WHERE session_key IS NOT NULL` |

- **Bloco = sessão com `channel_id`.** A ordem dos blocos é `last_activity_at`. "Aberto/encerrado"
  é o `status` que já existe (`active`/`closed`).
- **Palavras do assunto** (para a regra R3): `extra_metadata.keywords` da sessão, escritas pelo
  código: o título, os nomes das entidades envolvidas (tarefa, rotina, remetente) e as palavras que o
  "mover" ensinou.
- `/desktop/sessions` passa a filtrar `channel_id IS NULL` (as sessões da agenda já ficavam fora pelo
  `service`).

### 3.3 Chaves de sessão (`session_key`)

| assunto | canal | `session_key` |
|---------|-------|---------------|
| bom dia | geral | `day:2026-11-25` |
| voltas do dia (o que chegou enquanto ele estava fora, com links) | geral | `arrival:2026-11-25` (D5) |
| rotina ("como foi o treino?") | geral | `routine:<entity_id>:2026-11-25` (a mesma `dedup_key` do item) |
| lembrete da volta (`attention_add`) | geral | `reminder:<attention_item_id>` |
| e-mail `direct` (F5 do presence) | geral (depois, canal próprio) | `email:<mailbox>:<uid>` |
| tarefa agendada | agenda | `task:<scheduled_task_id>` |
| assunto novo que ele abriu no canal | geral | nenhuma (`NULL`): achado pelo roteador |

A chave já existe quase toda: é a `dedup_key` do `attention_item` (F3) e o `scheduled_task_id` (agenda F1).

## 4. Destino: quem vai para onde (código, sem LLM)

O que o **Neo** diz por conta própria não passa pelo roteador: o produtor já sabe o assunto.
`core/channels/store.py: session_for(user_id, channel_slug, session_key, title, keywords)` acha ou
cria a sessão do bloco e devolve o id. Os chamadores:

| quem fala | para onde |
|-----------|-----------|
| `core/attention/release.py` (contato) | cada item vai para o bloco da sua chave; a fala do contato (o que o Live diz) é gravada no bloco do assunto principal, ou no `arrival:<dia>` quando os itens são de fora do canal |
| `core/scheduler` (agenda F1, `_task_session`) | `session_for(…, "agenda", "task:<id>")` em vez de criar sessão solta |
| job pedido numa conversa | a conversa (sem canal), como hoje |
| `awaits_owner` (liberação, aprovar mensagem) | popup com botões, como hoje; se foi segurado, também uma linha no bloco `arrival:<dia>` |

A mensagem do **Daniel** no canal passa pelo roteador (§5).

## 5. O roteador (`core/channels/router.py`, puro)

`route(text, channel, blocks, now, pick, focus, settings) → Route(rule, session_id | None, why, steps, bridge_to)`.
A primeira regra que serve decide; todas ficam registradas no `steps` (o "por quê?" do compositor e
o diário do turno).

| regra | quando | observação |
|-------|--------|------------|
| **R1** você escolheu | "responder aqui" no bloco, o seletor "Vai para" ou o ícone de bloco novo (`pick = "new"`, §5.2) | por voz: "sobre o treino, …" (prefixo com a palavra do assunto) |
| **R2** responde a uma pergunta do Neo | a última mensagem do Neo num bloco é pergunta, sem resposta, há até `open_question_min`; a mensagem é curta (até `short_max_tokens` palavras de conteúdo ou começa com sim/não/pode/foi…) e não cita outro bloco. **Certa** se começa com sim/não/pode/foi… ou se ele falou no bloco da pergunta há até `focus_min`; senão é **fraca** (`Route.weak`) e o juiz confere (canais-contexto-plan §4, 27/11) | só funciona bem com **uma pergunta em aberto por canal** (D1) |
| **R3** cita o assunto de um bloco | as palavras de assunto da mensagem que aparecem no bloco (título, `keywords` **ou qualquer mensagem dele ou do Neo**) somam `subject_min`, cada uma pesada pela raridade (§5.1); prefere o canal atual, depois a maior soma, depois o mais recente | citou bloco de outro canal: **bloco-ponte** no canal atual (D3) |
| **R4** parecida com um bloco | embedding da mensagem × `topic_embedding` da sessão ≥ `similarity_min` | **desligada** até medir (D2); o protótipo mostra o erro: "me lembra de pagar a internet" cai no bloco do João. 27/11: vira o juiz de contexto, um modelo leve que lê os blocos quando o código não tem certeza (`canais-contexto-plan.md`, só plano) |
| **R5** continua o bloco em foco | ele falou num bloco há até `focus_min` e a mensagem é curta. Com palavra de assunto que o bloco em foco não tem, é **fraca** (`Route.weak`) e o juiz confere (canais-contexto-plan §4, 27/11) | |
| **R6** assunto novo | nada serviu | `general`: bloco novo; `schedule`: a tarefa mais recente |

- **Bloco-ponte (D3):** "o portwatch mudou algo?" no #geral abre (ou continua) o bloco
  "Sobre: Portwatch GTA VI" no #geral, com `extra_metadata.bridge_session_id`. O turno recebe o estado
  salvo e os últimos resultados da tarefa como contexto, pelo mesmo bloco de memória da agenda F2. A
  resposta leva um link que abre o bloco da tarefa no #agenda. A sessão da tarefa nunca recebe a
  mensagem: uma sessão, um canal.
- **Mover:** `POST …/move` leva a mensagem e a resposta dela para outro bloco (ou um novo), ensina as
  palavras da mensagem ao bloco de destino (`keywords`) e conta uma correção.
- **Medida:** `channel_route` (tabela pequena: usuário, canal, regra, sessão, se foi movida depois).
  Acerto = 1 − movidas/roteadas. É o número que decide ligar a R4.
- Constantes em `[channels]` no `neo.toml`: `open_question_min = 10`, `focus_min = 3`,
  `short_max_tokens = 3`, `similarity_min = 0.34`, `similarity_enabled = false`, `block_idle_min = 30`,
  `reopen_max_days = 2`, `body_match = true`, `subject_min = 3.3`, `subject_term_min = 1.5`,
  `subject_anchor_min = 2.5` (§5.2).

### 5.1 R3 lê o corpo do bloco (25/11)

**O defeito.** A R3 só comparava a mensagem com `keywords` (título e as 8 primeiras palavras da 1ª
mensagem), palavra inteira. Medido com os 6 blocos de prod de 25/11: "e o ZETTROX?" e "e o belobug,
ainda tá na frente?" (estavam na resposta do Neo) e "o que tá ocupando o volume de dados?" abriam
bloco novo; e "quanto", "algo" e "bom" tinham virado palavra do assunto, então "quanto custa a
passagem…" ia para o bloco do disco, "algo novo no email?" para o do Portwatch e "esse filme é bom?"
para o do bom dia.

**Como é agora.**
- *Palavras de assunto da mensagem* (`router.subject_terms`): sem acento como chave, sem número
  solto, sem palavra de menos de 3 letras e sem `_NOT_SUBJECT` (o `_STOP` mais pergunta, enchimento e
  tempo: quanto, algo, bom, dia, hoje…). O `_STOP` original continua medindo "curta" (R2, R5).
- *Evidência* (`store.route_evidence`, uma query): para cada palavra, em quantas conversas dele ela
  aparece (`df`) e em que blocos candidatos ela está, no título/`keywords` (`head`, `to_tsvector` na
  hora) ou em alguma mensagem (`body`, pelo `content_tsv` indexado). Casa pelo stemmer português
  ("mudanças" acha "mudou", "ocupando" acha "ocupado"), com a variante acentuada junto, como o
  `conversation_recall.build_tsquery`.
- *Peso* = `ln((N+1)/(df+1))`, N = conversas com mensagem (862 em 25/11). "zettrox" (6) = 4,8;
  "portwatch" (9) = 4,5; "disco" (27) = 3,4; "status" (65) = 2,6; "novo" (307) = 1,0.
- *Decisão:* a soma das palavras do bloco ≥ `subject_min` (3,3: uma palavra que está em até ~30
  conversas manda sozinha). Palavra com peso < `subject_term_min` (1,5: está em mais de ~1 de cada 5
  conversas) não soma: corpo longo tem quase toda palavra comum, e "o resumo ficou pronto?" (1,8 +
  1,2 + 1,4) passava em qualquer bloco.
- *Ordem com as outras regras:* palavra forte de outro bloco tira a mensagem da R2 (pergunta em
  aberto); fraca não. Palavra forte ganha do foco (R5); fraca não.
- *Sem o banco* (query falhou ou `body_match = false`): `keyword_evidence`, só as `keywords`, cada
  acerto valendo `subject_min`. Palavra do assunto com duas palavras é quebrada como no
  `to_tsvector`; "bom dia" não é assunto de propósito (reabriria o bloco do bom dia de ontem).
- *Bloco novo (R6) e "mover"* não gravam mais a 1ª mensagem como `keywords`: ela já está no corpo.
  O "mover" ensina só palavras de assunto.
- *Custo:* 60 ms de execução no Postgres de prod com os 6 blocos (EXPLAIN ANALYZE).
- *Medido em 25/11* com os blocos e o histórico de prod (`/channels/geral/route`): 13 de 14 frases
  certas. A que mudou de lado de propósito é "o resumo ficou pronto?" → bloco novo ("resumo" está
  em 148 conversas). Palavra genérica e paráfrase sem palavra em comum ficam para a R4.

**Ainda não feito:** R4 com embedding. O modelo de prod (`all-MiniLM-L6-v2`, inglês) não separa
português (A/B de 25/11: positivos e negativos na mesma faixa, 0,46–0,68). O
`paraphrase-multilingual-MiniLM-L12-v2` separa paráfrase, mas nome raro curto fica fraco ("e o
ZETTROX?" 0,38 < "me lembra de pagar a internet" 0,42). Então a R4 só como desempate, com margem,
depois de trocar o modelo (re-embedar mensagens e pedaços, A/B no recall antes). E nenhum bloco
fecha hoje (`block_idle_min` não é usado), então não há `topic_embedding` de bloco.

### 5.2 Palavras fracas, link e bloco novo pedido (26/11)

**O defeito.** No #geral, "salva esse mix para mim https://youtube.com/playlist?list=RDAD…" teve
como prévia "Sobre: Portwatch GTA VI (novo)", uma ponte para o #agenda. Medido contra prod:
- o link virava palavras de assunto (`https`, `youtube`, `playlist`, `list`, `playnext` e os ids).
  O `content_tsv` guarda o link do corpo inteiro, como um token só, então um pedaço de link na
  mensagem nunca acha o mesmo link: só acha palavra comum por acaso. O `list` do `?list=` casou
  com "na **lista** de destaque" (o stemmer corta os dois em `list`);
- `list` (1,83) + `salva` (1,67, "o estado **salvo** desta tarefa", do prompt da agenda) = 3,50 ≥
  `subject_min`. Duas palavras fracas, cada uma pouco acima do piso, mandaram, e pelo corpo de um
  bloco de outro canal, o que abre ponte (D3) e põe o contexto do Portwatch no turno.

**Como é agora.**
- *Link fora* (`router._URL`): com esquema, `www.` ou `dominio.tld/caminho`, sai de
  `subject_terms` e do título do bloco novo ("salva esse mix para mim", sem o URL).
- *Âncora:* a soma só manda se pelo menos uma palavra dela pesar `subject_anchor_min` (2,5: está em
  até ~1 de cada 12 conversas). Só palavra fraca somada não diz o assunto. O piso
  `subject_term_min` continua 1,5: média fraca ainda soma com uma âncora ("olha o status": 2,6 +
  2,1). Uma palavra rara só do corpo de outro canal continua abrindo ponte ("e o belobug?"), de
  propósito: exigir título para a ponte quebraria esse caso.
- *Bloco novo pedido:* ícone discreto ao lado do chip "Vai para" (e "bloco novo" no seletor).
  Manda `pick = "new"` (o mesmo `"new"` do "mover"), que vira R1 "você pediu um bloco novo" na
  prévia (`POST …/route`) e no turno (`channel_pick`). Vale só para a mensagem enviada: o
  compositor volta para "o roteador escolhe" depois. O Rust passa o `channel_pick` como texto, sem
  mudança.
- *Medido em 26/11* com as 15 mensagens roteadas em prod, roteador antigo × novo sobre a mesma
  evidência: só a do mix muda (ponte do Portwatch → bloco novo). As outras 14 ficam iguais.

**Ainda é paliativo.** Âncora e piso são limiares sobre IDF; a paráfrase sem palavra em comum e a
palavra média que cai no bloco errado continuam para a R4 (§5.1) e para o "mover"/ícone.

## 6. Ciclo de vida do bloco ("como o Live")

- **Fecha** depois de `block_idle_min` (30, o mesmo relógio do Live) parado: `status=closed`, e o
  `close_session` que já existe gera o `topic_summary`/`topic_embedding`.
- **Reabre** quando o roteador (R1–R3) ou um produtor (§4) manda mensagem para ele. Bloco fechado há
  mais de `reopen_max_days` só reabre por R1 ou R3, nunca por parecença. Ressuscitar conversa velha
  por acaso foi o defeito da rotação no chat.
- Bloco de tarefa (`#agenda`) nunca fecha (decisão 8 da agenda).
- **Sobe** a cada mensagem nova: dele, do Neo ou de uma execução. Execução calada não sobe.
- **O turno de um bloco recebe só a sessão daquele bloco**, nunca o canal. A conversa infinita do
  canal (o problema do §19.5 do presence) não existe: o canal é só uma vista.
- **Novidades desde HH:MM**: a linha acima do primeiro bloco com mensagem não lida, pelo
  `seen_at` por canal no `localStorage` do desktop (um aparelho, um dono; igual à marca de novo da
  agenda).

## 7. Live por canal

- O Live da wake word, do microfone do notch e da saudação em modo `voice` abre no **#geral** (D4).
- O turno vai sem `session_id` e com `metadata.channel = "geral"`. O core roteia (§5), usa ou cria a
  sessão e devolve `session_id` + `route` (regra e motivo). O desktop põe a fala no bloco e **não**
  adota essa sessão como "conversa aberta".
- Saudação em `voice` (F3c): o payload ganha `channel` e o `session_id` do bloco; a resposta falada
  cai lá por R2.
- O relógio de 30 min e a rotação do Live deixam de valer para turno de canal: quem decide o bloco é
  o roteador.
- Futuro: `channel.live = true` em outro canal e o botão "Live no canal" no cabeçalho dele.

## 8. API

| rota | para quê |
|------|----------|
| `GET /api/v1/channels` | os canais do usuário, com o número de blocos não lidos |
| `GET /api/v1/channels/{slug}/blocks?before=&limit=` | os blocos (sessões) por `last_activity_at`, cada um com as últimas mensagens, status, chave e, no #agenda, os dados da tarefa (quando roda, memória, próxima, estado salvo) |
| `POST /api/v1/channels/{slug}/route` | prévia do "Vai para": `{text, pick}` → `{rule, session_id, title, why, steps}`. Puro, não grava |
| gRPC `ExecuteTask` com `metadata.channel` (+ `pick`) | mandar no canal: o core roteia e responde com `session_id` e `route` |
| `POST /api/v1/channels/messages/{id}/move` | `{target_session_id | "new"}`: move mensagem e resposta, conta correção |

`/desktop/sessions` ignora sessões com canal. Todas resolvem o usuário pela credencial
(`require_owner` / token do aparelho), nunca por "o único usuário".

### 8.1 Canal criado por ele (26/11)

- `POST /api/v1/channels` `{name}` → o canal. Sempre `general` (blocos por assunto), `live = false`,
  no fim da lista. `slug` = nome sem acento, minúsculas, com hífen; nome de até 32 caracteres. 400 =
  nome inválido ou reservado (`messages`, `stats`); 409 = slug já usado. Sem migration.
- Desktop: "+" no título da seção Canais → campo de nome → cria e abre o canal.
- O roteador é o mesmo: assunto de bloco de outro canal vira bloco-ponte (D3). Wake word e notch
  continuam no #geral.
- `PATCH /api/v1/channels/{slug}` `{name}` renomeia (nome e slug; os blocos seguem pelo `channel_id`).
- `DELETE /api/v1/channels/{slug}` **esconde** (pedido do Daniel: soft delete): `kind = 'deleted'`,
  slug com sufixo `~xxxxxx` para o nome ficar livre. Sai da lista, dos blocos, do roteador e do
  "mover". Blocos e mensagens ficam no banco, fora da lista de Conversas, e a busca entre conversas
  ainda os acha. 409 com tarefa em andamento num bloco. Voltar: restaurar `kind = 'general'` e o
  slug à mão (não há botão).
- `#geral` e `#agenda` não renomeiam nem apagam (400): o código os procura pelo slug.
- Desktop: "⋯" no item do canal, ou botão direito → Renomear / Apagar (com confirmação).

### 8.2 Remover um bloco (26/11)

- `DELETE /api/v1/channels/blocks/{session_id}` **esconde** o bloco: `session_metadata.deleted_at`,
  `status = closed`, `session_key` com sufixo `~xxxxxx`. Sessão e mensagens ficam no banco; a busca
  entre conversas ainda as acha.
- Sai da lista, do contador, do **roteador** (nenhuma regra o escolhe, nem a prévia, nem o "Vai
  para") e do destino do "mover".
- Quem escreve pela chave (bom dia, volta do dia, tarefa, ponte) abre um bloco novo. A tarefa
  agendada que for religada também (`_task_session`).
- 409 com job aberto ou tarefa ligada no bloco. 404 se não for dele ou já removido.
- Um link antigo para o bloco ("abrir o original", links da volta) ainda abre o histórico no chat.
- Voltar: tirar `deleted_at` à mão (não há botão).

## 9. Desktop (o artboard Canais)

- **Esquerda:** seção **Canais** acima de **Conversas** (`# geral` com o selo `live`, `# agenda`), com
  contador de blocos novos.
- **Centro:** a vista do canal com o cabeçalho da conversa da tarefa (← Voltar à conversa,
  Blocos / Linha do tempo, Live no canal). No #agenda, cada bloco é a conversa da tarefa da proposta
  da agenda: execuções `#12 · avisado`, caladas agrupadas, Estado salvo.
- **Compositor:** "Vai para" (prévia pela rota de §8), "por quê?" com as seis regras, seletor para
  trocar, ícone de bloco novo só para a próxima mensagem (§5.2); "mover" em cada mensagem dele;
  sugestões só no protótipo.
- **Direita:** "Segundo plano" igual à proposta da agenda; o **Histórico** de uma tarefa abre o bloco
  dela no #agenda e rola até ele.
- **Aviso:** "# agenda · agora" / "# geral · agora", botão "Abrir no canal".
- Rust/Swift só no §7 (turno de canal e saudação presa ao bloco).

### 9.1 Tentar de novo (26/11, só desktop, vale no canal e no chat)

- A falha de turno é uma resposta salva que começa com "Não consegui responder agora —"
  (`TURN_FAILED_REPLY` / `TURN_FAILED_NO_CREDIT`). Mudar o começo dessas frases quebra o botão
  (`FAILED_PREFIX` em `src/lib/retry.ts`).
- Botão na falha que é a última fala, com confirmação (o turno pode ter executado algo antes de
  cair). Reenvia a mesma mensagem pelo caminho normal, com o modelo escolhido agora. No canal vai
  para o mesmo bloco (`pick`), e conta como R1 na medida.
- A tela esconde o par "mensagem → falha" quando a mesma mensagem vem logo depois
  (`collapseRetries`). **No banco ficam as duas cópias**: aparecem na contagem, na busca, no
  histórico que o modelo lê e no painel web.
- No chat o botão só vale para um envio feito com o app aberto (anexos, voz e texto colado ficam
  em memória). No canal vale também para falha antiga.
- Fora: erro de conexão (`❌ Erro:`), que pode nem ter salvo a mensagem.

## 10. Regra da bolha (pré-requisito, vale para tudo)

`chat_message` só vira bolha se `payload.session_id` for a sessão aberta (conversa ou bloco do canal
aberto). Fora disso: popup/notch e a marca de novo no lugar dono. É a decisão 6 da agenda,
generalizada; sai antes de qualquer canal porque a F2/F3 já empurra notificação segurada para a
conversa aberta.

**Implementado (C0, 25/11):**

- `src/lib/unreadSessions.ts`: `belongsToOpenConversation(owner, open)` (sem dono ou sem conversa
  aberta conhecida = não é dela) e a marca "novo" por sessão, guardada no `localStorage`
  (`neo.unreadSessions`, teto de 50).
- `src/pages/ChatPage.tsx`: o listener do `chat_message` confere o dono pelo `openSessionRef` (na
  abertura, pergunta ao Rust). Fora da conversa aberta: marca a dona, atualiza a lista
  (`refreshSessions`) e não fala no Live. Abrir a conversa limpa a marca.
- `src/components/SessionsList.tsx`: selo "novo" e título em negrito, na coluna Conversas e na gaveta
  do modo compacto.
- `src-tauri/src/websocket.rs`: `should_show_notification` só esconde o popup com o chat na frente
  quando `shown_in_open_chat` diz que a bolha vai aparecer. Antes, resultado de outra conversa com o
  chat focado ficava sem bolha e sem popup. Os outros tipos de notificação seguem como antes.
- O que o portão segurou (`attention_quiet`) e é de outra conversa fica só com a marca: o resumo da
  volta já avisou.
- Produtores conferidos: dispatcher de jobs, liberação, suporte, atenção, simulação do painel e fila
  de música mandam `payload.session_id` (às vezes vazio = sem dono = popup).

## 11. O que muda nos planos em curso

- **presence-attention:** o §19 (canal "Neo" fixo) fica substituído por este plano. Na F3, o contato
  deixa de usar `sessao_do_desktop()` e passa a gravar no bloco da chave (§4); a skill armada
  (notícias) é armada na sessão do bloco; a saudação em `voice` leva o bloco (§7).
- **agenda (revisão 2):** a F1 cria a sessão da tarefa por `session_for(…, "agenda", "task:<id>")`.
  A F3 de desktop vira a vista do #agenda: o Histórico abre o bloco, em vez de uma tela de tarefa
  própria. Memória, estado e silêncio (F2) não mudam.

## 12. Fases

| fase | entrega | pronto quando |
|------|---------|---------------|
| **C0 — regra da bolha** (desktop) | `ChatPage.tsx` confere `payload.session_id` | resultado de outra conversa/tarefa não aparece na conversa aberta; `tsc` limpo |
| **C1 — modelo e destino** (core; depois da agenda F1) | migration `channel` + `channel_id` + `session_key`; `session_for`; contato da atenção nos blocos do #geral; tarefa no #agenda; `/desktop/sessions` filtrado; `GET channels` e `blocks` | bom dia vira bloco `day:<dia>`; duas voltas no mesmo dia caem no mesmo `arrival:<dia>`; nenhuma sessão de canal na lista de conversas |
| **C2 — roteador** (core) | `router.py` (R1, R2, R3, R5, R6; R4 desligada), prévia, move, turno de canal pelo gRPC, `channel_route`, uma pergunta em aberto por canal no porteiro (D1) | testes com as frases do protótipo; bloco-ponte com o estado da tarefa no contexto |
| **C3 — desktop** | seção Canais, vista do canal, compositor com "Vai para"/"por quê?"/mover, Histórico → bloco, aviso | prints headless iguais ao artboard; `tsc` limpo |
| **C4 — Live no #geral** (Rust/Swift + core) | wake word/notch → turno de canal; saudação presa ao bloco | "Ei Neo, foi bom o treino" cai no bloco do treino e não na conversa aberta |
| **C5 — medir** | 1 semana de `channel_route` | acerto ≥ 90%; só então decidir a R4 com embeddings |

Testes por fase em `tests/channels/` (core) e `cargo test --lib` (C4).

**C1 (25/11): em prod.** Conferido em prod com blocos descartáveis (`test:c1-*`, apagados):
`ensure`, `session_for` idempotente somando palavras, `block_of`, `list_channels`, `list_blocks` com
as mensagens, `attach`. `/desktop/sessions` e `GET /api/v1/channels` respondem 200. Falta ver o
Portwatch entrar no bloco `task:<id>` do #agenda no próximo disparo.

**C2 (25/11): em prod.**

- `core/channels/router.py` (puro): `route(text, channel, kind, blocks, now, pick=, settings=)` →
  `Route(rule, session_id | None, title, why, steps, bridge_to)`. R1 (`pick` ou "sobre o X, …" por
  voz), R2 (pergunta do Neo sem resposta há até `open_question_min`; mensagem curta ou que começa com
  sim/não/foi…; não cita outro bloco), R3 (palavra do assunto, sem acento e sem caixa; prefere o
  canal atual; outro canal → ponte `bridge:<id>`), R4 registrada como desligada, R5 (foco de
  `focus_min` + curta), R6 (`general`: bloco novo; `schedule`: tarefa mais recente).
  "Encerrado" é derivado do tempo parado, não uma coluna (o fechamento com resumo fica para quando a
  R4 ligar).
- Turno de canal (`AIService._route_channel_turn`): `metadata.channel` (+ `channel_pick`) → o
  roteador escolhe o bloco, cria o bloco novo (`new_block`, sem chave) ou a ponte (`session_for`
  com `bridge:<id>` e `bridge_session_id`). O turno roda no bloco com regra de chat (sem relógio do
  Live, sem rotação, sem continuidade). A rota vai no `metadata` da primeira resposta e fica gravada
  na mensagem dele (`msg_metadata.channel_route`). Na ponte, as últimas falas do Neo no bloco citado
  entram no contexto do turno (`channel_bridge_context`, pelo `_build_system_context`).
- **Desvio do plano:** sem tabela `channel_route`. A rota já fica em `msg_metadata.channel_route` da
  mensagem dele, e o "mover" marca `moved`/`moved_from`/`moved_to` ali. `route_stats` calcula o
  acerto (1 − movidas/roteadas, por regra) a partir disso. Uma migration a menos, a mesma medida.
- "Mover" (`ChannelStore.move_message`): leva a mensagem dele e as respostas do Neo até a próxima
  mensagem dele (e os chunks), reconta os dois blocos e ensina as palavras ao destino.
- D1 no porteiro (`release._open_question_hold`): com `attention_blocks` ligado, pergunta em aberto
  num bloco do #geral segura o próximo contato; urgente fura.
- API: `POST /api/v1/channels/{slug}/route` (prévia, `{text, pick}`), `POST
  /api/v1/channels/messages/{id}/move` (`{target_session_id | "new"}`), `GET
  /api/v1/channels/stats?days=`. O `/desktop/chat/stream` aceita `channel` e `channel_pick` (teste
  pelo painel/curl antes da C3). O gRPC já leva `metadata.channel`; devolver a rota ao desktop pelo
  `.proto` fica para a C3/C4.
- Conferido em prod com blocos descartáveis (apagados): candidatos com última mensagem dele e do Neo,
  R3 para o bloco certo, mover 2 mensagens com recontagem e palavras ensinadas, medida 1/1.
- Testes: `tests/channels/test_router.py` (16) e `test_channel_turn.py` (6); suíte 5634 ok.

**C3 (25/11): em prod (desktop + core), `attention_blocks` ligado.**

- Desktop: `src/lib/channels.ts` (tipos, canal aberto, "visto" por canal no `localStorage`
  `neo.channels.seen`, lista com contador e índice bloco → canal), `ChannelsPanel` (seção Canais
  acima de Conversas, selo `live`, contador de blocos novos), `ChannelView` (cabeçalho com Voltar /
  Blocos / Linha do tempo; pilha de blocos, o mais recente embaixo; "novidades desde"; "responder
  aqui"; "mover" em cada mensagem dele; "abrir o original" na ponte; links da volta; compositor com
  "Vai para" + "por quê?" + seletor). O `ChatPage` fica montado e escondido enquanto o canal está
  aberto (o turno da conversa não morre). "Histórico" na agenda da coluna direita abre o bloco da
  tarefa.
- Envio no canal: comando Rust `channel_send` → `POST /api/v1/desktop/chat/stream` com `channel`
  (stream NDJSON, evento `channel-event`), e não o gRPC: o gRPC adota a sessão que volta. Leitura,
  prévia e mover: `channels_request`, que só passa `/api/v1/channels…`. "Abrir no canal" do popup:
  ação `open_channel` (o Rust traz a janela; o `App` abre o canal no bloco).
- Core: o stream emite `channel_route`; `/desktop/agenda` leva o `session_id` da tarefa; as
  mensagens dos blocos trazem `rule`, `moved`, `trigger`, `links`, `input_source`; o aviso do
  contato e o da agenda levam `payload.channel` e o botão "Abrir no canal" (no contato, só quando
  sobra vaga entre os dois botões do popup).
- Verificação: prints headless com o Tauri simulado (#geral com novidades, "Vai para"/"por quê?",
  linha do tempo, Histórico → #agenda, volta ao chat), `tsc` limpo, eslint limpo nos arquivos
  novos, `cargo test --lib` 157 ok.
- Fora da C3: Live por canal e a saudação presa ao bloco (C4); a rota no `.proto`; o "Estado salvo"
  do bloco de tarefa (depende da agenda F2); canais na janela compacta (só pelo "Abrir no canal").

**C4 (25/11): em prod (desktop + um ajuste no core).**

- Turno de canal pelo gRPC: `GrpcClient::set_channel(canal, pick)` manda sem `session_id` e com
  `metadata.channel` (+ `channel_pick`); segue o bloco que volta (tool e aprovação vão para ele)
  sem emitir `session_changed`; todo `agent-event` sai com `data.channel`. `execute_with_loop`
  ganhou `channel`/`channel_pick`; `run_agent_message` ganhou `ChannelTurn`.
- D4: o Live do notch manda tudo no #geral; a wake word com a janela em foco abre o Live do app no
  #geral (`useLiveMode.startInChannel`); o botão de microfone do compositor continua na conversa
  aberta. "Live no # geral" no cabeçalho do canal. O overlay mostra "Modo Live · # geral" e, com o
  Live aberto, o chat (onde o overlay mora) volta à frente do canal.
- Saudação em `voice`: o `live_greet` guarda o `session_id` do bloco do contato e a PRIMEIRA fala
  em até 5 min vai para ele por R1 (`take_greeting_pick`), sem depender da R2.
- O chat da conversa aberta ignora eventos de canal, menos `command_request`/`file_change`; a vista
  do canal mostra o card de aprovação dos turnos dela. "Agentes em ação" também ignora.
- **Mudança na C3:** o compositor do canal deixou o stream HTTP (`channel_send`, removido) e manda
  pelo mesmo gRPC. Motivo, medido em prod: no bloco `cdb33d2e` (13:25) "o portwatch mudou algo?"
  pediu `run_command` (curl do tracker) e o turno ficou "pausado no cliente", porque o caminho HTTP
  não executa nada no Mac nem mostra card.
- Core: `grpc_server._track_pending` guarda o `session_id` do bloco quando o desktop não mandou
  sessão (turno de canal), para o fechamento de turno de tool interrompido gravar no lugar certo.
- O roteamento, o relógio e a rotação do turno de canal são os da C2 (`mode=None` no
  `get_or_create_session`).
- Verificação: `cargo test --lib` 157 ok (+ `greeting_pick_tests`), `tsc` limpo, lint sem erro novo,
  testes de gRPC do core ok; app reiniciou 13:59 UTC com o build.
- Não feito: a rota (regra/motivo) no `.proto` (o desktop relê o bloco e a regra está na
  mensagem); o tema Cyberpunk do overlay não mostra o canal; dois turnos ao mesmo tempo (conversa
  e canal) dividem o mesmo `stream_tx` do Rust.

- Migration `ub3c4d5e6f7a`: tabela `channel` (único por `user_id, slug`), `conversation_session`
  ganha `channel_id` (FK, `ON DELETE SET NULL`) e `session_key`, índice único parcial
  `(channel_id, session_key) WHERE session_key IS NOT NULL` e índice `(channel_id, last_activity_at)`.
  O model `ConversationSession` NÃO muda: canais e blocos são lidos e escritos por SQL direto,
  como a fila de atenção.
- `core/channels/keys.py` (puro): `contact_block(trigger, items, dia)` e `task_block(id, nome)`.
  Bom dia → `day:<dia>`; com rotina entre os itens → a `dedup_key` dela (o "como foi?" é o assunto
  principal); um lembrete só → `reminder:<id>`; o resto → `arrival:<dia>`. Título e palavras do
  assunto (`keywords`, para a R3 da C2) saem daqui.
- `core/channels/store.py`: `ChannelStore.ensure` (semeia `geral`/`agenda` por usuário),
  `session_for` (acha ou cria o bloco, reabre o encerrado, soma as palavras; `ON CONFLICT` cobre
  dois produtores ao mesmo tempo), `attach` (põe uma sessão existente num bloco), `block_of`,
  `list_channels`, `list_blocks` (últimas N mensagens por bloco e, no #agenda, a tarefa).
  Sessão de bloco do #geral nasce com `service="neo-channel"`.
- Agenda: `ScheduleService._task_session` cria a conversa da tarefa pelo `session_for(…, agenda,
  task:<id>)`, e a que a F1 já criou entra no bloco pelo `attach` no próximo disparo. Canal fora do
  ar não para a tarefa: a conversa nasce sem canal, como na F1.
- Atenção: `_contact_session` manda o contato para o bloco do #geral quando
  `[channels] attention_blocks = true`. **Fica `false` até a C3**: sem a vista dos canais no
  desktop, ele não veria nem responderia o bom dia. A mensagem do contato ganha
  `attention_links` (as conversas donas do que foi segurado, D5). `pending_items` passou a trazer a
  `dedup_key`.
- `/desktop/sessions` filtra `channel_id IS NULL`. **Por isso a migration vai antes do código.**
- API: `GET /api/v1/channels` e `GET /api/v1/channels/{slug}/blocks?before=&limit=&messages=`
  (`require_owner`, dono pela mesma regra da presença).
- Testes: `tests/channels/test_keys.py` (7) e `tests/channels/test_destinations.py` (6); suíte
  5611 ok (as 2 falhas de `tests/suporte` são anteriores).

## 13. Decisões (confirmadas pelo Daniel em 25/11, todas como recomendado)

| # | decisão | recomendação |
|---|---------|--------------|
| D1 | Uma pergunta em aberto por canal: o porteiro segura a segunda até a primeira ser respondida ou vencer | sim. É o que deixa o "sim" sem ambiguidade |
| D2 | R4 (parecença) desligada até medir o acerto | sim |
| D3 | Mensagem que cita assunto de outro canal vira bloco-ponte no canal atual | sim |
| D4 | Voz: wake word/notch → #geral; microfone do compositor dentro de uma conversa → a conversa | sim |
| D5 | "Enquanto você estava fora" com itens de fora do canal vira um bloco por dia (`arrival:<dia>`) com links | sim. A fala do Neo precisa morar numa sessão para o cérebro saber do que ele está falando |

## 14. Riscos

- **Roteamento errado em resposta curta.** D1 + R2 determinística + "mover" visível. O acerto é medido
  (C5).
- **Blocos pulando enquanto ele lê.** A ordem só muda com mensagem nova, e o desktop não reordena
  enquanto ele está rolado para cima (aplica ao voltar ao fim).
- **Perda da ordem do dia.** A vista "Linha do tempo" mostra tudo em ordem cronológica.
- **Sessões antigas.** As sessões `neo-scheduler` e os contatos já gravados em conversas ficam como
  estão; só o que nasce depois da C1 entra nos canais. Sem faxina.
- **Rollback.** As colunas novas são nulas; desligar a C1 volta ao destino de hoje.

## 15. E2E (prompts com menos de 240 caracteres; pedir o id da sessão)

1. Simular bom dia no painel → abre o #geral com o bloco "Bom dia · <dia>" → responder `sim` no #geral.
2. Na conversa aberta, pedir uma pesquisa longa e trocar de conversa → o resultado não aparece na outra
   conversa, só no popup e na conversa de origem.
3. No #geral: `o portwatch mudou algo?` → bloco "Sobre: Portwatch GTA VI" com o estado da tarefa e o
   link.
4. Live pela wake word: `Ei Neo, foi bom o treino, subi o leg press pra 160` (depois do "como foi o
   treino?") → cai no bloco do treino.
5. Uma frase que o roteador erre → "mover" → o painel de medida conta a correção.

## 16. Histórico

- 24/11: canal "Neo" fixo (`presence-attention-plan.md` §19) e primeiro protótipo avulso
  (`4qQBPH5TEMFgh4naNFoLUF`, obsoleto: casca própria).
- 25/11: o Daniel redefine: canais = agregadores de sessões em blocos, #geral = Live, mais canais no
  futuro. Protótipo refeito como artboard Canais no canvas da agenda. Este plano.
- 25/11: D1–D5 confirmadas. C0 (regra da bolha) implementada no desktop.
- 25/11: C1 em prod (canais, blocos, #agenda; contato da atenção atrás de `attention_blocks`).
- 25/11: C2 em prod (roteador, ponte, mover, medida em `msg_metadata`, D1 no porteiro).
- 25/11: C3 em prod (canais no desktop) e `attention_blocks` ligado.
- 25/11: C4 em prod (Live por canal; compositor do canal pelo gRPC).
- 25/11: R3 lê o corpo do bloco, pesado pela raridade (§5.1), em prod. Bloco novo sem `keywords` da
  1ª mensagem.
- 26/11: R3 sem link nas palavras de assunto e com palavra âncora (`subject_anchor_min`), e ícone
  de bloco novo no compositor (§5.2), em prod.
- 27/11: R4 redesenhada como juiz de contexto (modelo leve, só quando o código não tem certeza) e
  chips de sugestão no compositor: `canais-contexto-plan.md` (só plano).
