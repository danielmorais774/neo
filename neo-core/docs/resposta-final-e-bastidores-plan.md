# Resposta final limpa, bastidores à parte: andamento vira pensamento e se recolhe no ⓘ — plano

> Status (28/11/2026, 03h UTC): **F1–F7 EM PRODUÇÃO, sem commit**. O Daniel aprovou as
> recomendações em D1–D6 (§7). Falta a F8 (E2E pelo chat, §8). O que ficou de fora está no §11.
> Convenção: identificadores novos em inglês; texto e interface em português.
> Conversa com: `workbench-background-jobs-plan.md` (o dispatcher), `browser-local-plan.md`
> (prints e diário), `browser-visao-confirmacao-plan.md` (prints de confirmação),
> `desktop-chat-tres-colunas-plan.md` (painel "Agentes em ação"), `saida-grande-plan.md`.

## 1. O problema, medido

**O caso (27/11, 22:56, job `ef9ea89a`, "toca o Mix do YouTube").** O Daniel recebeu dois balões
do mesmo tamanho:

1. A resposta do turno que abriu a tarefa: "Fechado. Abri no seu navegador, com janela… o radio
   RDAD6wqKo51MU (Mix do YouTube 2)… Volume do MacBook tá em 56… Te aviso quando a tarefa fechar."
2. A entrega do job: uma frase de prosa, depois "Segue o bloco com o que foi coletado", um item que
   é **evidência** ("player em reprodução (0:07/5:20), áudio habilitado (botão mostra 'Sem áudio',
   ou seja, som ligado)"), o caminho do diário (`logs/browser_local/…`) e **dois prints em
   largura cheia**. O primeiro é a tela limpa do fim. O segundo é o print da visão **com as
   caixinhas rosa numeradas**, que são o andaime do modelo.

Ele vê os prints como "duplicados" porque são a mesma tela. Um deles nem devia ter saído.

**Números de prod, últimos 30 dias (Postgres, `conversation_message`, só contagem):**

| Medida | Valor |
|---|---|
| Entregas de job no chat (`source=agent_job`) | 204, das quais 143 de `browser_local` |
| `browser_local`: prosa do redator (antes do bloco), mediana | **265** caracteres |
| `browser_local`: mensagem sem os marcadores de imagem, mediana | **1.315** caracteres (o bloco é ~80% do texto) |
| `browser_local`: linhas de item, mediana / p90 | 4 / 34 |
| `browser_local` com o caminho do diário no texto | **128 / 143** |
| `browser_local` com print / com 2 ou mais | 130 / **48** |
| Respostas de turno que abriram `browser_local_task` | 140, e **130** prometem "te aviso…" (cada job vira 2+ balões) |
| Mensagens do meio do job (`agent_job_ao_vivo`) | 70, mediana 564 caracteres |
| Entregas cuja resposta de abertura está ligada pelo `job_id` do `tool_trace` | **146 / 204** (o agrupamento dá para fazer em código) |
| `noticias`: entregas / mediana | 26 / **8.728** caracteres (o roteiro inteiro no balão) |

**Mais três achados no código:**

- **O ⓘ do balão** (`MessageBubble.renderDetails`) despeja `eventType`, `notificationId` e `jobId`
  em JSON cru. Na conversa reaberta ele nem aparece, porque `_serialize_chat_message` não manda
  `details`.
- **O Modo Live fala o texto inteiro.** `neo:proactive-speak` recebe o `text` da notificação, e o
  `cleanForSpeech` (`useLiveMode.ts:69`) só tira marcadores `[[IMAGE]]`/`[[FILE]]` e markdown. O
  bloco de itens e o caminho do diário viram fala.
- **Instrução para o cérebro aparece para o Daniel.** Na tarefa parada, o bloco leva
  "⏸ PARADO ESPERANDO VOCÊ. Se o usuário autorizar, chame `browser_local_task` com
  `continue_job=…` e MAIS NADA…" (`runner_browser_local.py`, `retomada`). Ela está no `content`
  porque "o cérebro só aprende este uuid lendo a mensagem entregue", e por isso vai para a tela.

## 2. Defeito → onde está → onde mais morde

| # | Defeito (o mecanismo) | Onde está | Onde mais morde |
|---|---|---|---|
| M1 | **Uma string serve quatro leitores**: o balão, o cérebro, a voz e o notch/WhatsApp. O que o cérebro precisa (uuid, aba, diário) vai para a tela, e o que é tela (prints) vai para a voz. | `ProactiveDispatcher.dispatch`: `_append_images(_com_itens(_compose()))` → `content` | todo `kind` de job, `publicar_durante`, agenda, a voz do Live, o notch, o "Enquanto você estava fora" |
| M2 | **Rodapé escrito para o cérebro entra no bloco do usuário**: aba, abas, diário, "📸 N prints", retomada, pausa. A separação é por **glifo** (`marcas = ("-", "•", "⏸", "⬇", "⏳", "📸", "(")`). | `runner_browser_local.py` ~1150–1300, `_com_itens` | `_texto_da_pausa`, relato do cofre, vigia de download, todo runner futuro que declarar `entrega` |
| M3 | **Print da visão (com marcações) vira print de entrega.** `_look` chama `_shot()` com `marks: True` e guarda o resultado em `self.shots`. O `_fechar_prints` só descarta bytes **idênticos**, então a mesma tela com e sem marcação passa duas vezes. | `driver.py` `_look` (~6470), `_fechar_prints` (~6414) | ação `screenshot` (pedido `{}`, marcação a conferir), triagem de painel (recorte sem marca, ok), `browser_task` do servidor (2 entregas com print) |
| M4 | **Andamento e resposta têm o mesmo peso visual.** A resposta que só abriu a tarefa, os avisos do meio e a entrega final são balões iguais. | desktop: `useAgentEvents` (`complete`), `ChatPage` (`agent_job_result`); core: `publicar_durante` | `claude_code` (abertura + entrega), workbench, `comando_local`, agenda |
| M5 | **O redator anuncia o bloco** ("Segue o bloco com o que foi coletado") porque o prompt diz que um bloco vai anexado. | `_compose`, variável `bloco` | todo `kind` com `entrega` |
| M6 | **O ⓘ não serve para nada**: JSON cru ao vivo, e ausente no histórico. | `MessageBubble.renderDetails`, `_serialize_chat_message` | todo balão |

O princípio da casa continua: **o modelo escreve, o código entrega**. O que muda é para onde o
código entrega. Hoje é uma string só. Com o plano, a entrega passa a ter **camadas**, e cada
superfície desenha a sua.

## 3. As três camadas

| Camada | O que é | Quem vê | No caso de hoje |
|---|---|---|---|
| **Conclusão** | 1 a 2 frases do redator: o que foi feito, o resultado e o que ele precisa fazer, se precisar | balão, voz, notch, WhatsApp, "Enquanto você estava fora" | "Tá tocando o Mix do YouTube 2 no seu navegador, começando por AC/DC — Shoot to Thrill." |
| **Resultado** | o que a tarefa produziu, **íntegro**: itens do caderno, campos lidos, arquivos (cartão `[[FILE:]]`) e, no máximo, a imagem que for a resposta | balão (cartão abaixo da conclusão) e cérebro | o item de evidência, num cartão fechado de uma linha (D1) |
| **Bastidores** | trilha de andamento, rodapés, diário, prints do caminho, instruções ao cérebro, ids | ⓘ do balão e cérebro (nota de sistema) | a resposta de abertura, a aba, o diário e o print do fim (com janela, ele viu, ver D2) |

O cérebro continua vendo **tudo**. A conclusão e o resultado ficam no `content`, e os bastidores
entram como nota de sistema logo depois da mensagem (C1). O que muda é só o que o Daniel vê de
cara.

## 4. Proposta (em código)

### C1. A entrega vira um objeto, e `content` deixa de ser o depósito

`msg_metadata.delivery` (versão 1), gravado pelo dispatcher para toda entrega de job:

```json
{
  "v": 1,
  "conclusion": "Tá tocando o Mix do YouTube 2…",
  "result": [{"text": "…", "source": "note|field|review"}],
  "files": [{"file_id": "…", "name": "…", "path": "…"}],
  "images": [{"file_id": "…", "caption": "a tela quando terminei", "where": "bubble|backstage"}],
  "backstage": {
    "footers": ["a aba ficou em https://…", "diário: logs/browser_local/ef9ea89a…"],
    "for_brain": ["⏸ … continue_job=… MAIS NADA"],
    "trail": ["<id da mensagem de abertura>", "<ids dos avisos>"],
    "job": {"id": "…", "kind": "browser_local", "status": "completed", "duration_s": 41}
  }
}
```

- **`content`** = conclusão + resultado em texto simples. Esse é o texto que o cérebro lê como
  "o que eu disse", que a busca (`content_tsv`, `conversation_recall`) indexa e que um cliente
  antigo desenha. Rodapé, `for_brain` e marcador de print do caminho **saem do `content`**.
- **O cérebro recebe os bastidores** pela nota de sistema que já existe para o `tool_trace`
  (`_render_tool_trace_note` → `tool_note` → `expand_tool_notes`). Ela ganha a seção da entrega.
  Cuidado: hoje a nota só sai nas **2 últimas** respostas (`_TOOL_TRACE_ENRICH_LAST_N_ASSISTANT`).
  O uuid da retomada não pode sumir porque vieram duas respostas depois. Regra: a nota de uma
  entrega com `for_brain` sai enquanto ela for a última entrega daquele job dentro da janela de
  histórico. Constante nova em `config/neo.toml` (`[entrega] bastidores_nota_ultimas_n`).
- A **notificação** (`_create_notification`) leva `conclusion` e `delivery` ao lado do `text` de
  hoje. Cliente antigo continua lendo `text`.
- Job que **não declara** `delivery` cai no caminho de hoje: a prosa do redator vira a conclusão,
  e nada regride.

### C2. Cada item nasce com a camada certa (no runner, não por glifo)

No `runner_browser_local`, cada pedaço já sabe de onde veio. A camada é definida ali:

| Origem | Camada |
|---|---|
| nota do caderno, campo lido da página, revisão do formulário | resultado |
| download concluído | `files` (cartão com "Mostrar no Finder", que já existe) |
| download ainda vindo (`⏳`), relato do cofre (`🔐`) | conclusão, como fato íntegro (linha curta abaixo da prosa) |
| pausa/pergunta que espera o Daniel (`⏸`, liberação) | conclusão (a linha de prosa) + `for_brain` (o uuid e o "MAIS NADA") |
| aba onde parou, rodapé das abas, diário, "📸 N prints" | bastidores |

O `_com_itens` deixa de adivinhar pelo primeiro caractere. Quem chama já diz a camada.

### C3. O redator escreve só a conclusão, e o código confere

- Prompt de entrega: no máximo 2 frases (teto em `neo.toml`). Sem ids, URLs, caminhos e as
  palavras de bastidor ("bloco", "diário", "print", "passo a passo"). Quando houver cartão de
  resultado, o redator não o anuncia. Ele continua **sem receber os itens**, a regra do
  `_entrega` fica de pé, e o veredito chega como hoje pelo `_frase_da_conclusao`.
- **Guarda determinística** depois da chamada: se a conclusão tiver uuid, caminho, URL ou passar do
  teto, o código pede **uma** reescrita. Se falhar de novo, usa o fallback (`_fallback_text`, cabeça
  fixa + fecho). Mesmo desenho das guardas anti-promessa.

### C4. Prints: nunca andaime, nunca repetido, no máximo um no balão

1. **Print com marcação não é entregue.** O `_shot` passa a devolver se o print saiu marcado. O
   `_guardar_print` recusa print marcado. A visão continua usando a imagem marcada para ela, só
   que essa imagem não vira candidata a entrega. Se a tela do `look` valer como print, o código
   guarda a versão limpa da mesma tela: é um `browser.screenshot` extra, que só sai no `look`, e
   o F0 mede quanto custa.
2. **Repetido = mesma tela, não mesmos bytes.** A deduplicação passa a usar (URL, impressão
   digital do snapshot), que o driver já tem (`_last_fingerprint`).
3. **No balão, no máximo 1 imagem** (`[entrega] imagens_no_balao_max = 1`), em **miniatura** (até
   ~360 px, clique amplia). As outras vão para os bastidores.
4. **Com janela, o print do fim vai para os bastidores**, porque ele assistiu. Sem janela
   (headless), o print é o único olho dele e vai para o balão (D2). O modo já é decidido em código
   (`_modo_da_sessao`).

### C5. Trilha de pensamento: o andamento aparece diferente e se recolhe na resposta

**No core (decisão em código):**

- Cada mensagem ganha `display_role`:
  - `progress`: a resposta de turno cujo `tool_trace` abriu job assíncrono (`async_job` + `job_id`,
    já gravado), e o aviso do meio (`publicar_durante` sem `pergunta`);
  - `question`: a pergunta do meio (`pergunta=True`). **Continua balão normal**, porque espera o
    Daniel;
  - `final`: a entrega (`source=agent_job`, inclusive a calada da agenda).
- Cada uma ganha também `group` (o `job_id`, ou a lista deles quando a resposta abriu mais de um).
  O `tarefas_do_balao` deixa de ser só do Claude (`_TOOLS`) e passa a cobrir todo job assíncrono.
  É ele que alimenta `AgentResponse.jobs` ao vivo e o histórico reaberto, então os dois caminhos
  dão o mesmo resultado.
- `_serialize_chat_message` manda `display_role`, `group` e `delivery` no histórico.

**No desktop:**

- Função pura `groupTrail(messages)`, a mesma ao vivo e na conversa reaberta:
  - **enquanto não chegou a entrega do grupo**, o `progress` é desenhado como **linha de
    pensamento** (`ThoughtLine`): sem balão, fonte menor e diferente (D5), cor apagada (token
    `--text-muted`), filete à esquerda com o ícone do agente (`AGENT_NAME`: Navegador, Claude…) e
    um ponto pulsando enquanto o job roda (`useJobs`). O texto vem cortado na **primeira frase**,
    até ~140 caracteres (código, não modelo), e um clique mostra o resto. Vários `progress` do
    mesmo grupo empilham numa trilha só, não em vários balões;
  - **quando a entrega do grupo chega**, a trilha sai da linha do tempo e vai para
    `message.trail` da entrega, dentro do ⓘ. Uma resposta que abriu dois jobs só se recolhe quando
    os dois tiverem entregado;
  - **job que nunca entregou** (morreu, `silent` sem mensagem): a trilha fica, apagada, com o
    estado do job ("falhou sem avisar"). Andamento nunca some sem uma resposta no lugar.
- A linha de pensamento também vale para o `thinking` de hoje (o rótulo de progresso do turno),
  para as duas falarem a mesma língua visual.

### C6. O ⓘ vira "Bastidores"

O painel de detalhes troca o JSON cru por seções, e só aparece quando há o que mostrar:

1. **Como cheguei aqui**: a trilha (resposta de abertura, avisos), com hora, texto inteiro;
2. **O que ficou registrado**: onde a aba parou (link que abre fora), o caminho do diário
   (texto copiável, porque o diário mora no servidor), downloads;
3. **Prints do caminho**: miniaturas;
4. **Técnico** (fechado): job id, estado, duração, o `details` de hoje.

### C7. Cada superfície pega a sua camada

| Superfície | Hoje | Depois |
|---|---|---|
| Voz do Live (`neo:proactive-speak`) | o texto inteiro | só a `conclusion` |
| Notch (`job_update`, `body[:280]`) | começo do texto | a `conclusion` |
| WhatsApp / `/notify` | texto inteiro | conclusão + resultado em texto |
| "Enquanto você estava fora" | corpo da notificação | a `conclusion` |

### C8. Os outros `kind` (o mecanismo não é do navegador)

| `kind` (30 dias) | Como entra |
|---|---|
| `noticias` (26, mediana 8,7 mil) | conclusão ("Resumo de tecnologia pronto: 6 notícias, 4 min") + player (já existe) + roteiro como cartão **fechado** (D6) |
| `claude_code` (15, entrega LITERAL) | o relatório continua literal, dentro do cartão de resultado (D3) |
| `revisao`, `chamado`, `scheduled_prompt`, `comando_local`, `sandbox_task` | sem `delivery`: caem no caminho de hoje (prosa = conclusão). Cada um declara quando for mexido |

## 5. Como fica o caso de hoje

Enquanto a tarefa roda:

```
  ┊ 🌐 Abri o Mix do YouTube 2 no seu navegador, com janela. ●          22:56
```

Quando ela termina (a linha acima some e vai para o ⓘ):

```
┌──────────────────────────────────────────────────────────────┐  ⓘ
│ Tá tocando o Mix do YouTube 2 no seu navegador, começando     │
│ por AC/DC — Shoot to Thrill.                                  │
│ ▸ 1 item conferido: tocando AC/DC - Shoot to Thrill (5:20)…   │
└──────────────────────────────────────────────────────────────┘
```

ⓘ aberto:

```
Como cheguei aqui
  22:56  Fechado. Abri no seu navegador, com janela — dá pra acompanhar… (inteiro)
O que ficou registrado
  aba: youtube.com/watch?…list=RDAD6wqKo51MU
  diário: logs/browser_local/ef9ea89a-…  [copiar]
Prints do caminho
  [miniatura: a tela quando terminei]        ← com janela: ele já viu
Técnico ▸
```

O print com caixinhas rosa não existe mais em lugar nenhum da entrega.

## 6. Fases

| Fase | O quê | Onde | Pronto quando |
|---|---|---|---|
| **F0** | Medir antes de mexer: por entrega de `browser_local`, quantas notas, rodapés e prints, e quantos prints saíram marcados; as 58 entregas sem abertura ligada (de onde vêm); respostas que abriram 2+ jobs; custo do print limpo extra no `look`; quem mais lê `content` de entrega (recall, caderno, resumo de tópico) | SQL em prod (só contagem) + diários | números no §1 |
| **F1** | `delivery` no dispatcher; camada por item no runner do navegador; `content` = conclusão + resultado; bastidores na nota de sistema do histórico (com a regra do uuid); `conclusion` na notificação | `core/jobs/dispatcher.py`, `runner_browser_local.py`, `core/session/session_manager.py`, `neo.toml` | testes: `content` sem rodapé; nota de bastidores presente com 3 respostas depois; `kind` sem `delivery` igual a hoje |
| **F2** | Prints: sem marcação, deduplicação por tela, 1 no balão em miniatura, com janela → bastidores | `driver.py`, `runner_browser_local.py`, `tests/browser_local/test_prints_da_entrega.py` | job de visão com `look` entrega 0 prints marcados |
| **F3** | Redator da conclusão + guarda (uuid/caminho/URL/teto, 1 reescrita, fallback) | `dispatcher.py` | 0 conclusões com caminho/uuid no corpus de reteste |
| **F4** | Balão desenha `delivery` (conclusão, `ResultCard`, miniatura); ⓘ "Bastidores"; histórico manda `delivery`/`details` | `MessageBubble.tsx`, `InlineImages.tsx`, `api/routes/desktop.py` | conversa reaberta igual à ao vivo |
| **F5** | Trilha: `display_role`/`group` no core (ao vivo e histórico), `tarefas_do_balao` para todo job, `groupTrail` + `ThoughtLine`, recolher na entrega, casos de borda | `core/claude_code/balao.py`, `ai_service.py`, `useAgentEvents.ts`, `ChatPage.tsx`, `MessageList.tsx` | E2E 1 do §8 |
| **F6** | Voz, notch, WhatsApp e atenção usam a camada certa | `useLiveMode.ts`, `dispatcher._publish_notch`, `_fanout`, atenção | o Live fala só a conclusão |
| **F7** | `noticias` e `claude_code` declaram `delivery` (D3, D6) | `runner_noticias.py`, `runner_claude*.py` | — |
| **F8** | E2E pelo chat (§8) | — | ids das sessões conferidos nos diários |

F1–F3 não dependem do desktop: o `content` limpo já melhora o cliente atual, a voz e o
WhatsApp. F4–F5 é onde aparece o visual que o Daniel pediu.

## 7. Decisões para o Daniel

| # | Pergunta | Opções (recomendação primeiro) |
|---|---|---|
| D1 | Resultado de **um** item só, como a evidência "tocando…, áudio habilitado": | **cartão fechado com 1 linha** · só no ⓘ · sempre aberto |
| D2 | Print do fim: | **com janela → só no ⓘ; sem janela → miniatura no balão** · nunca no balão · sempre miniatura |
| D3 | Relatório do Claude Code (hoje literal no balão): | **literal dentro do cartão de resultado, aberto na 1ª seção** · como está |
| D4 | A resposta que abriu a tarefa vira pensamento: | **sempre que abriu job assíncrono** (o texto inteiro fica no ⓘ e o cérebro vê) · nunca, só os avisos do meio |
| D5 | Fonte da linha de pensamento: | **a monoespaçada do app** (já marca "coisa de máquina" no chat) · itálico da fonte do chat |
| D6 | Roteiro do resumo de notícias: | **cartão fechado** (o player já é a entrega) · aberto como hoje |

## 8. E2E (depois de F1–F5)

Pré-requisitos: `tauri dev` reiniciado; extensão recarregada à mão se o driver mudar.

**Prompt 1** (o caso, com janela, 48 caracteres):

```
toca um mix de AC/DC no youtube no meu navegador
```

O que deve acontecer:

1. Logo depois do envio aparece **uma linha de pensamento** (fonte diferente, apagada, sem balão,
   ícone do navegador, ponto pulsando). Não aparece um balão grande.
2. Quando a tarefa termina, a linha some. Fica **um balão** com 1 a 2 frases, sem caminho, sem
   "bloco", sem id de rádio, no máximo um cartão fechado de uma linha e **nenhum print com
   caixinha rosa**.
3. O ⓘ mostra a trilha, a aba, o diário e o print do fim.
4. Fechar e reabrir a conversa: **tem que ficar igual**.
5. Mandar `em que aba ficou?`. O Neo responde pelos bastidores, sem abrir o navegador de novo.
   Isso prova que o contexto continua com ele.

**Prompt 2** (coleta, sem janela, outra situação da mesma classe, 83 caracteres):

```
sem janela, vê no mercado livre os 3 SSD NVMe 1TB mais baratos e me passa os preços
```

O que deve acontecer: a conclusão diz o mais barato numa frase, e o cartão de resultado vem
**aberto** com os 3 itens íntegros. No balão há no máximo uma miniatura (sem janela). Diário e aba
ficam só no ⓘ.

**Com o Live ligado**, repetir o prompt 1: a voz fala só a conclusão.

O que este E2E **não** mede: a tarefa parada pedindo autorização (o uuid só nos bastidores), que
precisa de um site com clique irreversível; a trilha de 2 jobs abertos na mesma resposta.

Depois de testar, me passe **o id das duas sessões** para eu conferir nos diários.

## 9. Riscos

- **Recall e busca dependem do `content`.** Por isso o resultado continua no `content`, e só os
  bastidores saem. O F0 confere quem mais lê.
- **Uuid de retomada fora do `content`.** Coberto pela regra de janela da nota (C1) e por teste
  com 3 respostas no meio. A retomada também já tem caminho por código (`release_resume`, sessão
  de aba).
- **Resposta de abertura que trazia uma resposta de verdade** ("a capital é X, e enquanto isso
  baixo o vídeo"): recolhida, ela fica a um clique, e o cérebro continua vendo. Se medir mal no F0,
  a D4 muda.
- **Cliente antigo** (WhatsApp, notch velho): recebe `text` = conclusão + resultado, que já é
  melhor que hoje.

## 10. Fora deste plano

- O tom da resposta direta de turno, sem job (ids e números técnicos na prosa da persona). Aqui a
  resposta de abertura vira pensamento e o problema encolhe, mas o estilo é outro conserto (ver
  `neo-persona-tom-e-turno-social`).
- Mostrar o raciocínio interno do modelo (tokens de reasoning). A "linha de pensamento" deste plano
  é o andamento do trabalho, não o raciocínio do modelo.

## 11. Como ficou (28/11)

**Decisões:** as recomendações em D1–D6 (cartão de 1 item fechado; print do fim só no ⓘ com janela
e miniatura sem janela; relatório do Claude literal no cartão aberto; abertura de job vira
pensamento sempre; fonte monoespaçada; roteiro das notícias fechado).

**Core (neo-core):**

- `core/jobs/camadas.py` (novo, puro): camadas da entrega, `texto_do_balao`, `repartir_imagens`,
  `montar_delivery`, a guarda `problemas_da_conclusao` (uuid, URL, caminho, "diário/bloco/passo a
  passo", teto), `papel_da_mensagem` (progress/question/final), `jobs_abertos`/`jobs_da_mensagem`
  e `nota_de_bastidores`.
- `runner_browser_local.py`: cada pedaço nasce na camada (`itens`, `fatos`, `bastidores`,
  `cerebro`); a aba saiu do fecho do redator; o print do fim leva `where` (com janela → bastidores).
  `_texto_da_pausa` devolve `(fecho, fatos, para_o_cerebro, resumo)`.
- `driver.py`: o `look` tira um print LIMPO da mesma tela em paralelo à visão (direto no device,
  sem desligar a visão se falhar); `_guardar_print` deduplica por tela (impressão digital);
  `_fechar_prints` descarta o print do caminho da mesma tela do fim.
- `dispatcher.py`: `delivery` no metadata e na notificação (`conclusion`, `delivery`, `display`);
  redator com a regra da conclusão no modo em camadas + uma reescrita + fallback; balão com no
  máximo `bubble_images_max` prints; notch com a conclusão; aviso do meio grava `pergunta`.
- `runner_claude.py` e `runner_noticias.py` declaram `conclusao` + `relatorio`.
- `session_manager._render_history`: nota de bastidores nas `backstage_note_last_n` entregas mais
  recentes (o uuid da retomada saiu do balão e entra aqui).
- `api/routes/desktop.py` (histórico): `display`, `delivery`, `details` e `jobs` de todo job aberto.
  `ai_service.py`: `jobs` de todo job aberto na resposta ao vivo (trilho do cérebro e SERVER_TOOL).
- `core/notifications/delivery.py`: a fila de atenção guarda a conclusão como linha.
- `[delivery]` no `config/neo.toml` (7 números).

**Desktop:** `lib/trail.ts` (`displayOf`, `groupTrail`, `firstSentence`), `ThoughtLine`,
`DeliveryParts` (`ResultCard`, `BackstagePanel`), `MessageBubble`/`MessageList`/`ChatPage`
ligados; o Live fala só a conclusão e não fala andamento.

**Verificado:** 6070 testes do core passam (26 novos em `tests/test_camadas_da_entrega.py`, 3 novos
de prints). Typecheck do desktop limpo. Prints headless (WebKit, Tauri simulado) dos estados
rodando, entregue, ⓘ aberto, coleta com 4 itens e ao vivo (`complete` → notificação).

**Medido no F0:** um print extra custa ~0,3–0,6 s de ida e volta (diários de prod); vai em
paralelo à chamada de visão, então não soma ao passo.

**Fora (próximos):**

- `ChannelView` (blocos dos canais) desenha as mensagens por conta própria: ainda sem trilha nem
  cartão. A entrega chega lá com o `content` novo (sem rodapé), então já melhora, mas sem o ⓘ.
- Job com `then`: a continuação é um turno, não uma entrega `agent_job`, então a abertura fica
  como pensamento (sem ponto pulsando) e não se recolhe.
- Mensagens antigas (antes de 28/11) continuam com o bloco no texto; só as novas vêm em camadas.

## 12. Continuação depois da entrega: só fala se trabalhou (03/12)

> **DESLIGADA em 03/12** (`continuacao_calada_sem_trabalho = false`, no `neo.toml` e no padrão). A regra
> supunha que a entrega sempre responde ao pedido, e o job a91eb8a5 mostrou que não (§13). Antes de
> religar: ver a conclusão do §13 responder em uso real. Limite que também conta: uma continuação que só
> faz uma pergunta em texto seria calada.

**O defeito (fai_20261203_aj4n).** Para `browser_local`, `claude_code`, `claude_sessao` e `lote`
(`ENTREGA_FALA_COM_THEN` em `core/jobs/manager.py`), a entrega vai ao chat mesmo quando o job tem
`then`. A ideia era "a entrega leva os itens, a continuação traz a conclusão". Desde o §11 a entrega
já traz a conclusão (redator no modo livre, conclusão em código no `acao`). Com isso, um `then` que só
manda relatar virava um segundo balão com a mesma coisa uns 20 s depois.

**Medido no banco:**
- 9 de 9 jobs do navegador com `then` desde 29/11 deram dois balões.
- Em todos, o `then` era só de relato ("Informe quantas questões…", "Resuma o conteúdo visível…").
- No 8aae58ee a continuação contradisse o desfecho conferido.
- No be08983a a continuação falhou e mandou "o provedor recusou" depois de uma entrega boa.
- Nas 30 continuações desses tipos, ~20 só relataram (nenhuma tool, ou só `wm_read`/`wm_write`),
  7 fizeram trabalho (`file_save`, `neo_bash`, job novo) e 2 foram síntese só em texto (antes de 17/11).

**A regra (código, pelo que o turno FEZ, não pelo texto do `then`):**
- `_enqueue_continuation` marca `entrega_do_job_fala` no spec quando o tipo está em
  `ENTREGA_FALA_COM_THEN` e a política final do job publica no chat.
- `_run_prompt` (`core/scheduler/runners.py`) acha a resposta gravada pelo turno: mesmo texto, depois
  do início, e nunca a entrega `source=agent_job`.
- Sem arquivo e sem tool fora de `[jobs] continuacao_tools_sem_trabalho` (ler o que o job trouxe, o
  caderno), a continuação fica `silent`, com `silenced = "a entrega do job já tinha respondido"` no job
  e na mensagem.
- Calar não apaga: o próximo turno vê a resposta no histórico.
- Na dúvida (resposta não achada), fala como antes. `[jobs] continuacao_calada_sem_trabalho = false`
  desliga a regra.
- A descrição do `then` do `browser_local_task` diz que o relato chega sozinho e que o `then` é para
  trabalho.

**Custo conhecido:** uma síntese só em texto ("cruze o que cada fonte diz") deixa de virar balão.
Conta com `tabela.py` ou `neo_bash` conta como trabalho.

**Testes:** `tests/test_continuacao_calada.py` (19; 6 mutações pegas).

**E2E:**
- `abre localhost:3000 no meu navegador local e me diz o que aparece na tela`: um balão só.
- `abre localhost:3000 no meu navegador local e salva num .txt o que aparece na tela`: a entrega e,
  depois, o balão com o arquivo.

## 13. A conclusão que responde, e o texto que vira arquivo (03/12)

Os dois E2E do §12 falharam por motivos próprios.

### 13.1 A conclusão da consulta lê os itens (fai_20261203_svyk)

**O defeito.** No job a91eb8a5 ("me diz o que aparece na tela"), a conclusão foi "foi verificada e está no
ar, sem alterações". O redator em camadas só recebia o `done` do agente ("descrita no caderno"), nunca os
itens. A resposta ficou no cartão.

**A regra.**
- O RUNNER autoriza, com `entrega.conclusao_le_itens`: consulta concluída, com notas, sem campo de
  formulário nem revisão (`_so_consultou`). Num formulário, os itens são dados dele e seguem fora do redator.
- O redator recebe o pedido nas palavras dele e os itens (`conclusion_items_max_chars`) e tem de responder.
  O cartão continua íntegro, por fora dele.
- Guarda em código: número que não está no material pede reescrita (`numeros_fora_do_material`); na segunda
  vez, vale o texto fixo.
- O teto desse modo é `conclusion_answer_max_chars` (500). Com 320, 6 de 6 respostas boas do a91eb8a5
  (327 a 442 caracteres) eram recusadas e viravam o texto fixo.
- `conclusion_reads_items = false` volta ao redator às cegas.

**Medido** com entregas reais e o modelo de produção, sem gravar: 24 de 24 reescritas responderam ao pedido
(6 jobs; os 3 de "o que aparece na tela", 6 vezes cada). **Limite:** contagem por extenso ("cinco
projetos") passa pela guarda de números.

### 13.2 O texto lido vira arquivo, gravado pelo código (fai_20261203_4zqw)

**O defeito.** "Salva num .txt o que aparece na tela" (job 76e9ae23) abriu com o contrato `arquivo`, que é
o de BAIXAR o que a página oferece. O agente leu tudo, não tinha como gravar e desistiu.

**A regra** (`core/jobs/texto_em_arquivo.py`), nos dois navegadores:
- É texto num arquivo quando o formato aparece SOLTO nas palavras dele (".txt", "num txt", ".md") ou quando o
  contrato vem com o tipo novo `texto`. Nome de arquivo, caminho e URL não contam. Ação, ranking e coleta
  com campos ficam de fora.
- O contrato vira `livre`, e o agente recebe a `ORDEM`: copiar por extenso; quem grava é o código.
- No fim, `entregar` grava os itens no catálogo e pendura o botão na mensagem do job. Sem texto ou sem
  catálogo, a mensagem diz que falta o arquivo. Parou no meio: entrega o que leu e diz.
- Com `then`, quem entrega continua sendo a continuação. `then` pendurado depois é avisado de que o arquivo
  já foi.
- `[jobs] texto_em_arquivo = false` desliga.

**Limites:** pedido sem formato escrito ("monta um arquivo com as questões") depende de o modelo usar o tipo
`texto`. O arquivo sai no chat, com botão; não vai para uma pasta do Mac. `.csv` e planilha seguem pelo `then`.

**Testes:** `tests/test_texto_em_arquivo.py` e `tests/test_conclusao_le_itens.py`; 14 mutações pegas, na cópia.
