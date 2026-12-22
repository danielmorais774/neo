# Bots por @: especialistas isolados chamados pelo nome (plano)

> Status (26/11/2026): **SÓ CONCEITO.** Nada implementado. Decisões D1–D5 (§9) esperando o Daniel.
> Apresentação visual: `https://claude.ai/artifact/XTni3ytQ3q8kQTYri4H5an` (14 slides).
> Referência pedida por ele: o @grok no X, em que você marca o bot numa thread e ele responde nela.
> Convenção: identificadores (código, banco, manifesto, `neo.toml`) em inglês; texto e interface em
> português.

## 1. A ideia

Um bot é um Neo pequeno, com um trabalho só: nome, persona, modelo, ferramentas e memória próprios.
Ele é chamado com `@handle` numa conversa, num bloco de canal ou por voz. Ele lê o contexto dali,
responde ali com o nome dele e volta para a prateleira. **Sem @ nada muda: quem responde é o Neo,
como hoje.**

Por que agora: os canais (`canais-plan.md`) já dão a "thread" (o bloco), o roteador já decide em
código, as skills já têm tool gating e o catálogo de LLM já tem slots. O que falta é juntar essas
peças atrás de um nome.

## 2. O manifesto (`neo-core/bots/<handle>/BOT.md`)

No molde do `SKILL.md`: frontmatter e, no corpo, a persona.

```yaml
---
handle: pesquisa          # o nome do @; único por usuário; [a-z0-9_-]
name: Pesquisador         # o que a bolha mostra
aliases: [pesquisador]    # nomes para a voz (§5)
color: blue
model: pesquisa           # slot do catálogo de LLM (core/llm/catalog.py)
tools: [web_search, web_fetch, deep_read]   # lista fechada
memory: own               # own | owner | none
context: 12               # mensagens do bloco/conversa que ele lê
max_rounds: 8
timeout_s: 180
can_act: false            # e-mail, HA, run_command, envio: só com true
channel: pesquisa         # opcional: canal residente (§5)
---
Você acha preço e fato, sempre com fonte. Sem fonte, diz que não achou.
```

- Carregador `core/bots/library.py`, no molde do `SkillLibrary`: hot-reload por mtime, manifesto
  quebrado não derruba nada (o bot some da lista com o erro registrado).
- **Validação em código, no carregamento** (regra "decisão em código, não no LLM"):
  - tool de `tools` que não existe no registro → manifesto recusado;
  - `can_act: false` com tool que age (client-actuating, e-mail, HA, envio) → recusado;
  - **ler web + agir** (`web_fetch`/`web_search`/navegador com `can_act: true`) → recusado. A
    auditoria de segurança mostrou que nota no prompt não segura injeção; tirar a tool segura;
  - `model` que não é slot do catálogo → recusado.
- Constantes (teto de rodadas padrão, teto de contexto, profundidade de bot chama bot) em `[bots]`
  no `neo.toml`.

## 3. O caminho de um @

| passo | onde | o quê |
|---|---|---|
| 1 compositor | desktop (`ChannelView`, `Chat`) | `@` abre a lista (`GET /api/v1/bots`); Tab completa |
| 2 parser | `core/bots/mentions.py` (puro) | acha `@handle` conhecido no começo ou no meio. Desconhecido → resposta "não conheço @x", sem LLM |
| 3 regra R0 | `core/channels/router.py` | antes da R1: menção ganha. **O bloco** continua escolhido pelas regras R1–R6 de hoje; a R0 só escolhe **quem responde** |
| 4 turno do bot | `ai_service` / `AgentExecutor` | persona do manifesto no lugar da persona do Neo; toolset filtrado pela lista (mesma mecânica do tool gating, ao contrário); modelo pelo override de `_resolve_brain(provider, model)` |
| 5 autor | `msg_metadata.bot = "<handle>"` | igual a `msg_metadata.channel_route`; o diário do turno registra o bot |
| 6 bolha | desktop | avatar, nome e "com o quê" (modelo, ferramentas usadas, tempo) |

Fora do canal (conversa normal) a R0 roda sozinha: a conversa é a mesma, só o autor do turno muda.

## 4. Isolamento (as quatro paredes)

| parede | regra |
|---|---|
| ferramentas | só as de `tools` entram no schema do turno |
| memória | `own`: namespace `bot:<handle>` (working memory/caderno e o que o bot gravar). `owner`: lê o PKS do Daniel. `none`: nada. O PKS do Daniel nunca é **escrito** por bot; extração de preferência não roda sobre turno de bot |
| contexto | as últimas `context` mensagens da sessão onde foi chamado. Nunca outras sessões, nunca o `conversation_recall` (exceto se a tool estiver na lista) |
| custo e tempo | `max_rounds` e `timeout_s` por chamada. Teto em dinheiro depende de registrar tokens (F0 do `multimodelo-plan.md`; hoje o core não registra `usage`) |

O Neo, depois, lê as falas dos bots no histórico como `[@pesquisa] …` (o autor entra no texto que
vai ao modelo, para ele não tomar a fala do bot como dele).

## 5. Três jeitos de chamar

1. **Convidado:** `@cético isso fecha?` em qualquer conversa ou bloco. Responde uma vez.
2. **Residente:** canal com `channel.bot = <handle>` (coluna nova na tabela `channel`). Toda mensagem
   ali vai para o bot sem @; o roteador de blocos segue igual (cada bloco é um assunto).
3. **Agendado:** tarefa da agenda com `bot = <handle>`; roda na conversa da tarefa (agenda F1) com as
   paredes do bot.

**Voz:** o @ não se fala. O nome (ou um `aliases`) no começo da frase decide, em código, como o
prefixo "sobre o treino, …" da R1: "pesquisador, quanto tá…" → `@pesquisa`.

## 6. O que já existe e vira peça

| peça | papel |
|---|---|
| canais e blocos (`core/channels`) | onde os bots moram e respondem |
| roteador R1–R6 (`core/channels/router.py`) | ganha a R0 |
| skills + tool gating (`core/skills/library.py`, `_run_cognitive_tool_loop`) | lista fechada de ferramentas; molde do carregador |
| catálogo de LLM (`core/llm/catalog.py`) + `_resolve_brain` | modelo por bot |
| `claude_task` (`core/claude_code`) e `browser_local` | `@claude` e `@navegador` já são corpos prontos |
| multimodelo (`multimodelo-plan.md`) | `@todos`: N bots, o Neo junta |
| agenda + jobs | bot agendado; bot demorado vira job |
| aba Skills do neo-panel | aba Bots com o mesmo CRUD |
| fila de atenção + porteiro | bot residente que fala sozinho passa por eles |

## 7. Elenco inicial (sugestão)

| bot | modelo | tools | memory | can_act |
|---|---|---|---|---|
| `@pesquisa` | forte | `web_search`, `web_fetch`, `deep_read` | own | false |
| `@claude` | Claude Code (local ou VPS) | `claude_task` | Zion | true, com aprovação |
| `@casa` | rápido | pipeline do Home Assistant | none | true (só a casa) |
| `@cético` | forte | nenhuma | none | false |
| `@grana` | barato | `fin_*` só leitura | none | false |
| `@deepseek` | o próprio, sem persona | nenhuma | none | false |

Os de opinião (`@cético`, `@deepseek`) não têm ferramentas: baratos e sem risco.

## 8. Fases

| fase | entrega | pronto quando |
|---|---|---|
| **B0 registro** | `core/bots/library.py`, validação do §2, `GET /api/v1/bots`, autocompletar do @ no desktop | digitar @ lista os bots; manifesto quebrado não derruba nada; nenhum turno muda |
| **B1 turno do bot** | `mentions.py`, R0, turno com persona/lista/slot, `msg_metadata.bot`, bolha | "@cético …" num bloco responde como ele, com o modelo dele |
| **B2 paredes** | namespace de memória, `max_rounds`/`timeout_s`, diário com o bot, `[@x]` no histórico | `@pesquisa` não vê o PKS nem tem `run_command` no schema |
| **B3 residente e painel** | `channel.bot` (migration), aba Bots no painel, voz por `aliases` | #pesquisa responde sem @; "pesquisador, …" cai nele |
| **B4 juntos** | `@todos` (fan-out do multimodelo), bot chama bot com profundidade 1, tarefa como bot | "@todos" mostra cada resposta e a junção do Neo |
| **B5 medir** | uma semana: chamadas, tempo, tokens por bot, respostas refeitas | dá para dizer qual bot vale o que custa |

Testes em `tests/bots/`. B4 depende da F0 do multimodelo (tokens).

## 9. Decisões (para o Daniel)

| # | pergunta | recomendação |
|---|---|---|
| D1 | Onde o bot responde? | no mesmo bloco ou conversa, como mais uma voz; sem fio próprio |
| D2 | O bot lê o PKS dele? | não por padrão; só `memory: owner` |
| D3 | O Neo pode chamar um bot sozinho? | não. No máximo sugere um chip "@pesquisa?" por palavra-chave; quem chama é ele |
| D4 | Onde o bot é definido? | `BOT.md` em `neo-core/bots/` + aba Bots no painel, como as skills |
| D5 | Bot chama bot? | sim, um nível; o chamado não chama ninguém |

## 10. Riscos

- **Injeção pela página:** ler web + agir é recusado no carregador (§2).
- **Custo invisível:** sem registro de tokens não há teto em dinheiro; até lá, rodadas e tempo.
- **@ errado:** autocompletar; handle desconhecido responde "não conheço" sem chamar LLM.
- **Bagunça de vozes:** uma bolha por bot com autor; profundidade 1.
- **Turno de bot no caminho do SERVER_TOOL:** tools user-scoped novas precisam do prefixo na lista
  do registry (já quebrou três vezes, a última com a skill contato); conferir na B1.
- **Dois turnos ao mesmo tempo no desktop** (conversa e canal) já dividem o `stream_tx` do Rust
  (`canais-plan.md` C4): um bot chamado enquanto outro turno corre herda o mesmo limite.
