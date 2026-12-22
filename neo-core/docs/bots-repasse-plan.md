# Repasse entre bots: corridas, isolamento dos corpos CLI e portão MCP (plano)

> Status (26/11/2026): **SÓ PLANO.** Nada implementado. Decisões D6–D11 (§7) esperando o Daniel.
> Documento visual (17 folhas, prints reais e protótipos no tema Default):
> `https://claude.ai/artifact/Vz5mqPFBhmRSz5JSxL7tu8`. Parte 1 (bots por @): `bots-plan.md` e o deck
> `https://claude.ai/artifact/XTni3ytQ3q8kQTYri4H5an`.
> Degrau antes da O2 (27/11): `bots-sessao-filha-plan.md`, o Neo delegando para uma sessão filha
> dele mesmo, que monta `bot_run`/`bot_step`, o modo de turno `bot_step`, o executor e o repasse.
> Convenção: identificadores em inglês; texto e interface em português.

## 1. O pedido

"preciso que o @pesquisa ache um bom SSD de 512 GB e passe para o @grana fazer o planejamento
financeiro do pagamento dele, e me retorne no final". Um input vira uma **corrida** (`bot_run`):
etapas (`bot_step`) em sessões isoladas, ligadas por **envelopes** tipados, com uma **junção** final
na conversa de origem. A forma pode ser sequencial, paralela, assíncrona etc.

## 2. O orquestrador (decisão em código)

1. **Leitor** (código): menções (`mentions.parse`, B1), léxico de conectivos (sequencial: "e passe
   para", "depois"; paralelo: "ao mesmo tempo", "@a e @b"; mapa: "em cada uma destas"; condicional:
   "se…, senão"; assíncrono: "quando terminar"; você no meio: "eu escolho"; laço: "até aprovar, no
   máximo N"). Frase ambígua → pergunta, sem chute.
2. **Planejador** (LLM, slot `planner`): só o `task` de cada etapa, em JSON com schema.
3. **Validador** (código): bots existem, grafo sem ciclo, `output` de cima = `inputs` de baixo,
   paredes (lê-web-não-age, escopo × web), tetos.
4. **Cartão do plano**: pede ok só com `can_act`, escopo `sensitive`, corpo CLI ou custo acima do teto.
5. **Executor** (código): cada etapa é um `agent_job` (claim, heartbeat, reconciliação já existem).
6. **Repasse** (código): `delivered` + envelope no schema + condição da aresta (avaliador pequeno,
   sem `eval`) + vaga no corpo + nenhum caminho em `asking`.
7. **Junção** (LLM): responde na origem só com os envelopes.

Bot não cria etapa no meio da corrida; pode só sugerir (`suggest` no envelope).

## 3. Dados

- `bot_run`: `id, user_id, origin_session_id, origin_message_id, text, plan jsonb, status
  (planned·approved·running·answered·partial·cancelled), approved_at, finished_at`.
- `bot_step`: `run_id, key, bot, kind (bot·map·ask_owner·join), depends_on[], condition, body,
  session_id, job_id, input, output, output_schema, gate_token_hash, scopes, status, rounds,
  tokens, error`. Estados: `planned → waiting → ready → running → delivered | failed | asking |
  cancelled`.
- Sessão da etapa: `conversation_session` com `service = "neo-bot-step"` e `run_id/step_id` no
  metadata; fora da lista Conversas.
- Envelope: schemas versionados em `neo-core/bots/schemas/` (`product_offer@1`, `payment_plan@1`),
  `additionalProperties: false`, teto por campo, sem campo de instrução, URL validado. Quem recebe vê
  como bloco de dados de outra etapa.

## 4. Isolamento

- **Cérebro:** modo de turno `bot_step`: persona do `BOT.md`, só as tools da lista + `envelope_out`,
  sem bloco do PKS, sem extração de preferências (ver `fai_20261125_56bi`), sem recall, sem límbico,
  birra ou registro; `user_id` da corrida explícito (ver `fai_20261126_keas`).
- **Memória:** `none` (nada entra, nada fica) · `envelope` (padrão) · `own` (`bot:<handle>`) ·
  `owner` (chaves do PKS pelo portão, só leitura).
- **Corpos CLI:** o que cruza entre dois bots no mesmo Claude Code, visto no Mac em 26/11:
  `~/.claude/settings.json` com 4 ganchos do Zion (`zion hook session-start · pre-compact · stop ·
  session-end`: o que o A grava o B recebe no SessionStart), plugin `i-have-adhd`,
  `~/.claude/projects/<pasta>/` (memória automática e transcrições por pasta), `history.jsonl`,
  `file-history`, `~/.claude.json` com MCP `zion` e `claude-design`, CLAUDE.md da pasta até a raiz,
  `~/.codex/memories` + `memories_1.sqlite`, mesmo uid, mesma cota.
- **O `claude_task` de hoje** usa `--strict-mcp-config`, mas não tem pasta de configuração própria
  nem `--setting-sources`; o Rust (`claude_cli.rs`, `preparar`) só tira `CLAUDE*` do ambiente. Os
  ganchos e a memória automática rodam em toda rodada.
- **Receita (Claude Code 2.1, flags conferidas no `--help`):** `CLAUDE_CONFIG_DIR` por etapa (ou por
  bot com `memory: own`), pasta de trabalho fora de repositório, `--no-session-persistence`,
  `--setting-sources project`, `--strict-mcp-config --mcp-config <portão>`, `--json-schema` do
  envelope, `--max-turns`, `--permission-prompts none`. Bot sem shell: `--restricted` (tira Bash e
  WebFetch, ignora os arquivos de ajustes, prende as ferramentas de arquivo à pasta). Com chave de
  API: `--bare` (sem ganchos, memória automática, Keychain e CLAUDE.md) + `--max-budget-usd`; não
  aceita OAuth.
- **Codex:** `CODEX_HOME` por etapa com `config.toml` só com `[mcp_servers.neo]`; `codex exec
  --sandbox`. O binário do pacote no Mac não roda hoje (ENOENT no vendor): conferir na O0.
- **Processo:** servidor = um container por etapa, rede só para o portão e a API do modelo. Mac =
  sandbox nativo + leitura negada às pastas dos outros bots; só bot sem escopo de dado do Daniel.
- **Teste do canário (O0, depois CI do corpo):** A grava `CANARIO-7Q2X` na memória, na pasta e num
  checkpoint; B, ao mesmo tempo, procura tudo que consegue ler; passa se a transcrição do B não tiver.

## 5. Portão MCP (`neo-gate`, no neo-core)

- MCP HTTP; token opaco por etapa (guardado por hash), criado ao lançar e revogado no fim (ou em N
  min); token pelo ambiente (`${NEO_GATE_TOKEN}` no `--mcp-config`), nunca no argv.
- Tools: `envelope_in`, `envelope_out` (valida e encerra), `pks_get(keys)` (só chaves do escopo;
  `sensitive` com ok por corrida; `secret` nunca; classes do `core/pks/sensitivity.py`),
  `fin_summary(period)` (agregados, não extrato), `ask_owner(question, options)` (estado `asking` +
  fila de atenção), `progress(text)`.
- Confere em código a cada chamada: escopo, sensibilidade, teto, diário. O que está fora do escopo
  não aparece nem como negado. Só leitura.
- **Tríade:** etapa com escopo no portão não tem web nem rede para fora; etapa com web não tem escopo.

## 6. Fases

| fase | entrega | pronto quando |
|---|---|---|
| O0 medir | canário; Keychain com outro `CLAUDE_CONFIG_DIR`; `--restricted` com OAuth; Codex consertado e `CODEX_HOME` | B não acha o canário do A, nos dois CLIs |
| O1 leitor e plano | léxico, validador, faixa P1 e cartão P2, sem executar | as 7 frases do documento viram o grafo certo; ambígua vira pergunta |
| O2 sequencial no cérebro | `bot_run`, `bot_step`, etapa como `agent_job`, modo `bot_step`, schemas, junção | o pedido do SSD responde como o P4; a sessão B não tem nada da A |
| O3 paralelo e condição | paralelo, mapa, condicional, você no meio, laço com teto, falha parcial | M2–M7 rodam com dados de exemplo |
| O4 corpos CLI isolados | receita do §4, container por etapa, sandbox no Mac, canário no CI | duas etapas @claude em paralelo, canário limpo |
| O5 portão | `neo-gate`, tokens, escopos, aviso P6, diário | @grana em Codex lê o orçamento e nada fora do escopo |
| O6 tela e medida | P3, P5, P7; uma semana de corridas | custo e tempo por bot e por forma |

## 7. Decisões (para o Daniel)

| # | pergunta | recomendação |
|---|---|---|
| D6 | quem monta a forma do grafo? | o leitor, em código; o LLM só escreve a tarefa |
| D7 | pedir ok sempre? | só com `can_act`, escopo sensível, corpo CLI ou custo acima do teto |
| D8 | o que a etapa seguinte recebe? | só o envelope tipado |
| D9 | onde roda bot CLI com dado seu? | só no servidor, um container por etapa |
| D10 | conta dos bots CLI? | assinatura e uma etapa CLI por vez; chave de API com `--bare` quando houver medida de custo |
| D11 | etapa falhou no meio? | para os dependentes, junta o que chegou e diz o que faltou; uma tentativa a mais só para corpo fora do ar |

## 8. Riscos

- Turno sem ninguém na frente (SERVER_TOOL sem usuário): `user_id` explícito na etapa.
- Dois turnos no desktop já dividem o `stream_tx` do Rust (canais C4): etapas rodam no core e só
  mandam eventos.
- Custo: mapa e paralelo multiplicam chamadas e o core ainda não registra tokens; tetos no
  `neo.toml` (`[bots.run]`).
- Mac dormindo: etapa local fica em `waiting` com prazo, como o `claude_task`.
- Envelope rico demais vira conversa disfarçada: teto por campo e revisão do schema com o manifesto.
