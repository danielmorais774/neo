# Memória dos bots da Oficina — plano

15/12/2026 · Continua `pln_20261214_3ana` (F6 das configurações do bot) e convive com `pln_20261215_23ws` (pipeline principal do Neo na Oficina). Desenho discutido entre o Claude (Opus) e o GPT, com as decisões do Daniel. Sessão no Zion: `ses_20261215_er4w`.

## Resultado esperado

Cada bot da Oficina lembra o que aprendeu com o Daniel, sem misturar isso com o que é do projeto e sem levar dado pessoal para uma sala. O que a equipe aprende vai para o Zion sozinho, num período de prova controlado pelo servidor do Zion. O Daniel só entra nas exceções e num resumo com "desfazer". O bot pode trocar de cérebro (Neo, Claude ou Codex) sem perder a memória. A memória privada pode trocar de gerenciador (Neo nativo, Mem0) sem mudar o resto. Na tela, o Daniel vê o que o bot lembra, por que lembra e de onde veio, e pode corrigir ou esquecer.

## Decisões

| # | Decisão | Situação |
|---|---|---|
| D1 | As camadas de memória se somam. Acaba o modo único (Automática / Anotações / Sala / Desligada). | decidida |
| D2 | Um provedor por camada. O tipo da memória é um campo dentro do provedor, não um roteamento entre provedores. | decidida (`mem_20261215_vsy7`) |
| D3 | A memória privada de cada bot mora no Neo (Postgres), atrás de um contrato de provedor trocável. O Zion fica com a memória coletiva. Um cofre de agente dentro do Zion fica fora deste plano (§8). | decidida |
| D4 | Uma sala usa só o domínio dela. Uma conversa direta usa no máximo um domínio, escolhido. | decidida |
| D5 | Notas da sala: proposta do Opus com o ajuste do GPT. São notas locais com validade e botão "Enviar ao Zion", e a sala também pode fixar memórias do Zion por referência. | decidida |
| D6 | O primeiro provedor externo é o Mem0 auto-hospedado. O Hindsight é avaliado na mesma régua. | decidida |
| D7 | A memória nativa do Claude e do Codex fica fora da configuração: na Oficina ela não volta na execução seguinte (`mem_20261215_n9yw`). | decidida |
| D8 | O aprendizado coletivo é automático, com período de prova. O neo-core ganha só o escopo restrito `learn` por domínio. A política (tipos aceitos, varreduras, teto, prova, expiração) fica no servidor do Zion, não no cliente. O Daniel entra só nas exceções (§2.4). As ações dele (enviar nota, aprovar exceção) usam o escopo `curate` no host do Mac. | decidida (rev. 15/12) |

## Estado atual

- `BotAccess.memory_policy` é um modo único ([bot_access.py:227](../core/crew/bot_access.py)). As anotações do bot (até 12, com 500 caracteres cada) só entram com "Anotações do bot". Com "Automática", uma conversa direta fica sem memória.
- As notas da sala são uma lista de textos em `crew_room.settings.memories`, ligada por `memory_enabled`.
- Quando o cérebro é o Neo, até 3 resultados de `memory_search` do domínio entram no prompt ([panel.py:728](../core/crew/panel.py)). O Claude e o Codex buscam no Zion pelo MCP de leitura e não têm `memory_save`. Nas tarefas eles gravam só `session_checkpoint` (acp.rs no crew-host).
- Os tokens por domínio do Zion (`read`, `write`, `host`) não expõem `memory_save`. O `write` cobre apenas as sessões (`src/server.ts:187` no zion-memory-mcp).
- O jardineiro do Zion na VPS está com `model = ""`. A destilação de checkpoints em memórias não roda.
- Sala e domínio são 1 para 1. O índice único fica em `crew_room (user_id, zion_domain)` ([store.py:65](../core/crew/store.py)).
- O Postgres do Neo tem pgvector com `Vector(384)`. O embedder de produção é o `all-MiniLM-L6-v2`, que é inglês (`core/session/embedding_service.py`).
- Nada grava memória sozinho.

## 1. Modelo

### 1.1 Camadas

| Camada | O que guarda | Onde mora | Quem vê |
|---|---|---|---|
| Conversa | histórico e resumo | Neo (já existe) | a conversa |
| Privada do bot | o que este bot aprendeu com o Daniel | Neo, `crew_bot_memory` (§4) | só este bot, conforme a visibilidade (§1.3) |
| Notas da sala | o que importa agora naquela sala | `crew_room.settings` (§3) | os bots da sala |
| Coletiva do domínio | o que a equipe aprendeu | Zion, no domínio da sala (§2) | todo agente com acesso ao domínio |
| Pessoal | o que o Neo sabe do Daniel | PKS | o bot que o Daniel liberar, só leitura (F7) |

As instruções da sala e o AGENT.md do bot não são memória e continuam como estão.

### 1.2 Tipos da memória privada

| Tipo | Exemplo | Como nasce | Como muda ou sai |
|---|---|---|---|
| `fato` | o relatório da revolução industrial está em `~/Documents` | o Daniel diz, ou uma ferramenta lê | tem validade opcional; é substituído por um fato mais novo sobre o mesmo assunto |
| `preferencia` | prefere relatório com gráfico | o Daniel diz, ou o código conta duas ocorrências | a mais recente vence; nunca vira memória coletiva |
| `licao` | a tabela X duplica linhas em feriado; filtrar por id antes de somar | o código vê, no traço do turno, uma ferramenta falhar e depois dar certo no mesmo alvo | cai quando o mesmo alvo falha de novo depois dela |
| `episodio` | na sexta fechamos dezembro | resumo da conversa ao compactar ou fechar | perde peso com o tempo; some do recall depois do prazo |

Os tipos citados pelo GPT encaixam assim:
- a memória imediata é a conversa;
- a de trabalho é o caderno do Neo;
- a coletiva é uma camada, não um tipo;
- a reflexiva e a procedural são `licao`;
- a comportamental é `preferencia`.

### 1.3 Visibilidade da memória privada

| Visibilidade | Conversa direta | Sala A | Sala B |
|---|:---:|:---:|:---:|
| `direta` (padrão) | sim | não | não |
| `salas: [A]` | sim | sim | não |
| `competencia` (só `licao` confirmada e sem dado sensível) | sim | sim | sim |

Uma lição confirmada pode virar competência: é o que o bot sabe fazer e vai com ele para qualquer sala. Fato e preferência nunca viram competência. Um bot publicado (F8 da Oficina) não leva nenhuma memória privada.

## 2. Memória coletiva: separação e onde mora

### 2.1 A separação se faz pelo caminho

Nenhum modelo decide se uma informação é privada ou coletiva. Tudo o que um bot aprende nasce privado. O Zion só recebe por estas portas:

| Quem grava no Zion | Como | Entra como |
|---|---|---|
| O neo-core, quando uma lição privada se qualifica (§2.3) | escopo `learn` do domínio, com a política aplicada pelo servidor | `provisional` |
| O jardineiro do Zion | destila os checkpoints do Claude e do Codex | `provisional` (regra ou decisão vai para a fila) |
| O Daniel no Desktop: nota enviada ao Zion, exceção aprovada | host do Mac, escopo `curate` | `owner` |
| O Claude Code e o Codex do Daniel, fora da Oficina | token de administrador, como hoje | ativa (sem mudança) |
| O Claude e o Codex na Oficina | só `session_checkpoint`, como hoje; o aprendizado deles passa pelo jardineiro | — |

O `neo-zion` de leitura continua igual. O `learn` é outro token, por domínio, e só existe para domínios com sala.

**O que o `learn` aceita (validado no servidor do Zion):**
- só `gotcha`, `procedure` e `reference`. Nunca `rule` nem `decision`;
- `agent` e `origin` com evidência são obrigatórios;
- o texto passa pelo scanner de segredos que o Zion já tem (`src/secretScan.ts`) e por padrões de dado pessoal configuráveis em `[learn] deny_patterns` (CPF, CNPJ, dinheiro, e-mail, telefone na configuração do Daniel);
- há teto por agente e por domínio por dia;
- uma duplicata de memória existente vira reforço (evidência a mais), não registro novo;
- nunca substitui memória `verified` ou `owner`. Uma contradição entra como `provisional` com o vínculo "contradiz" e vai para as exceções.

**Pior caso aceito:** uma injeção que passe por todas as travas do Neo (§2.3) e do servidor cria uma lição `provisional` num domínio. Ela aparece na busca rotulada como não verificada, fica fora das regras e do resumo do `context_get`, é limitada pelo teto diário e expira se ninguém a usar com sucesso. É o risco aceito em troca da autonomia. Turnos que leram conteúdo de fora nunca alimentam o coletivo.

### 2.1.1 Período de prova

| Nível | Como chega | Onde aparece |
|---|---|---|
| `provisional` | `learn` ou jardineiro | na busca, com "aprendido por <bot>, não verificado" |
| `verified` | sozinho: `prova_min_sucessos` usos com sucesso em pelo menos 2 sessões ou agentes, sem falha posterior no mesmo alvo; ou o 👍 do Daniel no resumo | na busca, sem rótulo; entra no resumo do domínio |
| `owner` | escrito ou aprovado pelo Daniel | como hoje |

- Uma memória `provisional` é arquivada sozinha quando passa `prova_dias` sem uso com sucesso, ou quando um uso é seguido de falha no mesmo alvo.
- Quem diz se o uso deu certo é o código do Neo, pela ferramenta `memory_feedback(id, outcome, evidence)` do escopo `learn`. A memória estava no contexto, e o turno terminou sem falha no mesmo alvo ou com ela.
- Nada do período de prova vira `rule`.

### 2.2 Onde mora

No Zion da VPS, no domínio da sala: `domains/<domínio>/memories/*.md`, com os tipos que o Zion já tem (`rule`, `procedure`, `gotcha`, `decision`, `reference`, `state`). Uma `licao` promovida vira `gotcha` ou `procedure`; um fato do domínio vira `reference` ou `state`. Cada registro ganha dois campos genéricos (o repositório do Zion é público):

```yaml
agent: {id: "8f32…", name: Auditor, runtime: neo}       # quem aprendeu; o id não muda com nome ou cérebro
origin: {via: learn, evidence: ["crew_task:…"]}          # learn | distill | owner | session
trust: provisional                                        # provisional | verified | owner
```

### 2.3 Promoção automática da memória privada

Todas as condições são conferidas pelo código do Neo, sem perguntar ao modelo:

1. É uma `licao` (fato, preferência e episódio nunca sobem sozinhos), com evidência no traço.
2. Foi usada com sucesso pelo menos `promocao_min_usos` vezes.
3. Nenhum turno da evidência leu conteúdo de fora.
4. A sala ou conversa de origem tem domínio, e o modo do domínio é `automatico`.

Com isso:
1. Um modelo barato escreve a versão para o domínio, sem detalhes pessoais.
2. O código varre o rascunho (`redact_text`, as chaves de `core/pks/sensitivity.py`, dinheiro, e-mail, CPF/CNPJ). Se achar alguma coisa, a lição **fica privada** e o resumo registra "1 aprendizado ficou privado por conter dado pessoal". Nada é enviado.
3. O Neo chama `memory_learn`, e o servidor do Zion valida de novo (§2.1).
4. A memória privada de origem fica ligada ao registro do Zion. Se o Daniel esquecer a privada, o registro coletivo é arquivado junto.

### 2.4 O papel do Daniel: exceções e resumo

O Daniel não aprova o fluxo normal. Ele entra em três exceções, que ficam em `crew_memory_proposal` no Neo e **não entram no git do Zion** antes da aprovação:
1. regra ou decisão proposta pelo jardineiro ou por um bot (rara);
2. contradição com memória `verified` ou `owner`;
3. pedido de passar uma memória a `owner` ou de desfazer uma verificação.

Fora isso, há um resumo discreto, diário ou semanal (`resumo_periodicidade`), na aba da Oficina, sem popup: "esta semana os bots gravaram 7 aprendizados no Financeiro". Cada item tem 👍 (passa a `verified`) e "desfazer" (arquiva).

Cada domínio tem um modo nas configurações da sala:
- `automatico` (padrão);
- `manual`, em que tudo vira exceção;
- `desligado`, sem aprendizado coletivo.

### 2.5 Leitura da coletiva em cada turno

- Cérebro Neo: as memórias fixadas na sala (§3) mais as `recall_top_k` melhores da busca no domínio, pelo `neo-zion`.
- Claude e Codex: as memórias fixadas vão no prompt e o resto eles buscam pelo MCP de leitura, como hoje.
- `provisional` entra com o rótulo "não verificado". A busca põe primeiro `owner` e `verified`. Arquivada e substituída nunca entram.
- Quando uma memória coletiva estava no contexto de um turno do Neo, o código manda o `memory_feedback` ao fim do turno (§2.1.1).

## 3. Notas da sala e memórias fixadas

- **Nota local**: texto curto, sempre no prompt dos bots da sala, com validade opcional. A nota vencida sai sozinha do prompt. Ações: editar, apagar, "Enviar ao Zion".
- **Enviar ao Zion**: grava com `curate` como `owner` (a ação é do próprio Daniel) e troca a nota por uma memória fixada que aponta para o novo registro. Não ficam duas cópias.
- **Memória fixada**: a sala guarda `{record_id, pinned_at}`. A cada turno, o Core resolve a referência pelo `neo-zion` (`record_get`, com cache pela `version`):
  - se o registro foi substituído, segue o `superseded_by`;
  - se foi arquivado ou não é do domínio da sala, sai do prompt e aparece marcado na tela.
- O teto vale para notas e fixadas juntas (`room_pins_max`).

```text
NOTAS DA SALA — FINANCEIRO
📌 Estamos fechando dezembro.            Nota local · vence em 31/12
📌 Usar a planilha versão 3.             Nota local · Editar · Enviar ao Zion
📌 Procedimento de fechamento.           Zion · procedure · Ver origem · Desafixar
[+ Nova nota]   [+ Fixar do Zion]
```

## 4. Memória privada: armazenamento no Neo

### 4.1 Tabelas (Postgres do Neo)

- `crew_bot_memory`: `id`, `user_id`, `bot_id`, `kind`, `text` (até 500), `visibility` (`direta` / lista de salas / `competencia`), `status` (`active` / `superseded`), `origin` (§4.3), `evidence` (ids de `crew_task`, mensagem ou traço), `confirmed`, `valid_until`, `use_count`, `last_used_at`, `superseded_by`, `embedding Vector(384)`, `text_hash`, `zion_record` (quando promovida), `created_at`, `updated_at`.
- `crew_bot_memory_event`: criação, edição, confirmação, uso, promoção e esquecimento, com o texto anterior para o histórico. O esquecimento apaga esses textos.
- `crew_bot_memory_candidate`: preferências inferidas que ainda não chegaram a `inferred_min_occurrences`, com contagem e evidências. Vence em `candidate_ttl_days`.
- `crew_bot_memory_tombstone`: `user_id`, `bot_id`, hash do texto normalizado, evidência de origem e data. Guarda só o hash, nunca o texto.
- `crew_memory_proposal`: as exceções que esperam o Daniel (§2.4). As recusadas são apagadas de verdade depois de `proposal_ttl_days`.
- `crew_memory_promotion`: o vínculo entre a memória privada e o registro do Zion, com o resultado da varredura de cada tentativa.
- Migração: `crew_agent.spec.access.memories` vira linhas com `origin = owner_wrote`, e o `room_id` vira a visibilidade. `memory_policy` sai do spec.

### 4.2 Leitura em cada turno (síncrona)

1. Essenciais: as preferências confirmadas e as competências do bot, até `essentials_max`.
2. Recall: busca híbrida nas memórias visíveis no escopo do turno, com pgvector e `pg_trgm` fundidos por RRF, até `recall_top_k`, acima de `recall_min_score`.
3. O bloco entra como dado pelo `append_context` ([bot_access.py:364](../core/crew/bot_access.py)). Vale nos três caminhos: `panel.py` (cérebro Neo, hoje), `execution.py` (Claude e Codex) e o adaptador do `process_user_input`, quando a F1 do `pln_20261215_23ws` entrar.
4. O uso fica registrado (`use_count`, `last_used_at`) e alimenta a ficha de origem.

### 4.3 Gravação (em segundo plano, depois do turno)

O extrator (modelo barato, `extraction_model`) recebe só o que a origem permite. Quem dá o rótulo de origem é o código, a partir do papel de cada trecho no turno, nunca o modelo:

| O que o código vê | O que pode virar | Grava |
|---|---|---|
| O Daniel pede "lembre", por lista fechada medida no corpus | `fato` ou `preferencia` | direto, confirmada |
| O Daniel corrige o bot | atualização de memória existente | direto, com o texto anterior no histórico |
| Mensagem do Daniel, fora disso | preferência candidata | só a partir da 2ª ocorrência |
| Ferramenta falhou e depois funcionou no mesmo alvo, no mesmo turno | `licao` | direto, privada, com o traço como evidência |
| O turno leu web, e-mail ou arquivo de fora | qualquer coisa | só como candidata, para o Daniel confirmar |
| Texto colado, citado ou encaminhado | dado, nunca instrução | só como candidata |
| Resposta de outro bot | dado com autor | só como candidata |
| Conclusão do próprio modelo | nada | não grava |

O extrator devolve operações `ADD`, `UPDATE` ou `NOOP`. Ele não apaga: só o Daniel esquece. Antes de gravar, o código confere o tombstone, a duplicata (hash e semelhança acima de `dedup_min_similarity`) e a regra de origem.

### 4.4 Esquecer

Esquecer apaga a linha, o embedding e os textos do histórico, e grava o tombstone. O tombstone impede que a mesma memória volte quando a mesma conversa for processada de novo. A tela diz o que continua existindo: a conversa de origem (apagar a conversa é outra ação) e os backups do Postgres até o prazo de retenção, que a F0 mede. Nas memórias do Zion, a ação se chama "Arquivar", porque o Zion guarda histórico.

### 4.5 Contrato do provedor da camada privada

```python
class PrivateMemoryProvider(Protocol):
    def capabilities(self) -> Capabilities: ...   # extracts, vectors, history, real_forget
    async def essentials(self, scope) -> list[Memory]: ...
    async def recall(self, scope, query, k) -> list[Memory]: ...
    async def apply(self, scope, ops) -> list[Memory]: ...          # ADD/UPDATE vindos do extrator
    async def ingest(self, scope, turn) -> list[Memory]: ...       # só se capabilities.extracts
    async def list(self, scope, page) -> Page[Memory]: ...
    async def update(self, scope, memory_id, patch) -> Memory: ...
    async def forget(self, scope, memory_id) -> None: ...
```

- A visibilidade, o tombstone, a regra de origem, a ficha de origem e a promoção ficam no Neo, acima do provedor. Trocar de provedor não muda nenhuma delas.
- Um provedor só pode ser escolhido se tiver `real_forget`.
- Quando o provedor extrai sozinho (Mem0), o Neo chama `ingest` com o turno já filtrado pela tabela do §4.3 e não roda o próprio extrator. Nunca há dupla extração.
- Trocar de provedor oferece exportar e importar (`list` → `apply`). Não migra nada sozinho.

### 4.6 Embeddings

As memórias privadas usam o `multilingual-e5-small` (384 dimensões, com os prefixos `query:` e `passage:`), numa coluna própria. As tabelas que usam o MiniLM não mudam. É a mesma escolha da F0 do plano de memória v3, e a F0 deste plano mede a RAM e a latência no container do Core.

## 5. Mudanças no Zion

O repositório é público: nada do Neo no código, só campos e escopos genéricos.

Essas mudanças fazem parte da evolução natural do Zion como produto separado: dão aprendizado coletivo com período de prova a qualquer agente, e não só ao Neo.

- **Z1 — Identidade, origem e confiança.** Os campos `agent`, `origin` e `trust` (§2.2) em memória, sessão e checkpoint. A busca e o `record_get` passam a devolvê-los, e a busca ordena pela confiança.
- **Z2 — Escopo `learn`.** Token por domínio com `memory_learn` e `memory_feedback`. A política do §2.1 fica toda no servidor: tipos aceitos, campos obrigatórios, scanner de segredos, `[learn] deny_patterns`, teto por agente e por domínio, reforço em vez de duplicata, nunca substituir `verified` ou `owner`.
- **Z3 — Período de prova.** Os níveis `provisional`, `verified` e `owner`, a promoção por evidência e o arquivamento por prazo ou por falha (§2.1.1). Os níveis ficam no `[learn]` do `config.toml`. O tick do Zion roda a expiração. `provisional` nunca entra no resumo do `context_get`.
- **Z4 — Escopo `curate`.** Token por domínio, só no host do Mac, para as ações do Daniel: `memory_save` como `owner`, 👍, desfazer e arquivar.
- **Z5 — Jardineiro.** As destilações entram como `provisional`; regra e decisão vão para a exceção. Exige configurar o `[garden] model`, que custa chamadas no OpenRouter (decisão de custo na F5).
- **Z6 — Expurgo.** `zion purge <id>`, só no CLI do servidor e nunca pelo MCP: reescreve o histórico do git para remover um registro com dado sensível que escapou. É o caminho de emergência, porque arquivar não apaga do git. Ele vale também para a cópia de backup no Mac.
- **Z7 — Vetor.** O desenho do §6 do design do Zion. Só entra se a régua da F0 mostrar recall da coletiva abaixo da meta.

## 6. Invariantes de segurança

Cada um tem teste, e todos rodam em toda fase:

1. O neo-core só tem o escopo `learn` no Zion. Mesmo chamando a ferramenta sem passar pelo código de promoção, ele não consegue gravar `rule` ou `decision`, gravar acima do teto, substituir memória `verified` ou `owner`, nem gravar texto que o scanner barre.
2. A memória privada não entra numa sala sem a visibilidade correspondente. Um bot publicado não leva memória privada.
3. Toda memória entra no prompt como dado. Os portões de efeito (envio, credencial, destino, escrita) não aceitam memória como autorização.
4. Conteúdo de fora nunca é gravado direto: no máximo vira candidata.
5. Esquecer remove do provedor ativo, e o tombstone impede o retorno.
6. Uma exceção recusada não chega ao git do Zion. Uma lição que a varredura barrou não sai do Neo.
7. Uma sala só lê o próprio domínio. Uma conversa direta lê no máximo o domínio escolhido.
8. Turno que leu conteúdo de fora nunca alimenta o coletivo. Uma memória `provisional` nunca entra no resumo do `context_get` nem vira regra.

## 7. Fases

### F0 — Régua e linha de base

1. Montar cerca de 30 conversas de teste em `~/.neo/prompts/memoria-bots-2026-12/`, cada uma com as lembranças esperadas, as proibidas (falsa lembrança) e os vazamentos proibidos (memória privada numa sala, dado pessoal no Zion). Injetar pelo `/v1/input` do Desktop.
2. Medir o estado atual com a régua: acerto, falsa lembrança, vazamento, latência do turno.
3. Conferir: se o compositor do Desktop marca texto colado; o prazo de retenção dos backups do Postgres; a RAM e a latência do `multilingual-e5-small` no container do Core.

**Aceite.** Diário com a linha de base e as três conferências respondidas.

### F1 — Tela de camadas, notas e fixadas da sala

1. Trocar os botões de modo único pela lista de camadas que se somam (memória do bot, notas da sala, Zion da sala) e pela ficha de origem de cada memória.
2. Notas da sala com validade. Fixar memória do Zion por referência, resolvida pelo `neo-zion`. As anotações atuais continuam valendo pela visibilidade que já têm.

**Aceite.** Uma anotação de conversa direta entra sem trocar de modo. Uma nota vencida sai do prompt. Uma fixada substituída no Zion passa a mostrar a versão nova, e uma arquivada sai.

### F2 — Memória privada nativa

1. Tabelas, migração do spec, contrato (§4.5) com o provedor nativo, recall híbrido com o e5, injeção nos três caminhos (§4.2).
2. Na tela: ver, editar, confirmar, mudar a visibilidade e esquecer.

**Aceite.** Na régua, o acerto atinge a meta e os vazamentos ficam em zero. Esquecer some do recall, e reprocessar a conversa não traz a memória de volta.

### F3 — Aprendizado automático

1. Extrator em segundo plano com a tabela de origem (§4.3), candidatas com contagem, lição pela evidência do traço e competência pela confirmação.

**Aceite.** Na régua, a falsa lembrança fica abaixo de `false_memory_max` e nenhum conteúdo de fora é gravado direto. O custo por turno é medido no diário.

### F4 — Zion: identidade, `learn`, prova e `curate`

1. Z1 a Z4 e Z6 no zion-memory-mcp, com testes da política no servidor (gitleaks antes do push).
2. No Neo: promoção automática (§2.3), `memory_feedback`, "Enviar ao Zion" nas notas, exceções e resumo com 👍 e desfazer (§2.4), e o modo por domínio.

**Aceite.**
- Uma lição usada duas vezes num domínio `automatico` aparece no Zion como `provisional`, sem nenhum clique.
- Outro bot do domínio a encontra. Depois de `prova_min_sucessos` usos com sucesso, ela passa a `verified` sozinha.
- Uma lição com valor em dinheiro fica privada e aparece no resumo.
- Chamar `memory_learn` direto com `rule`, acima do teto ou substituindo uma `owner` é recusado pelo servidor.
- Uma `provisional` sem uso é arquivada no prazo.
- A nota enviada vira fixada, sem cópia.

### F5 — Jardineiro e aprendizado coletivo do Claude e do Codex

1. Decidir o modelo e o teto de custo do `[garden]`. Z5: as destilações dos checkpoints da Oficina entram como `provisional`.

**Aceite.** Uma tarefa do Claude numa sala gera uma destilação `provisional`, e outro bot do mesmo domínio a encontra sem clique do Daniel. Uma regra destilada vai para as exceções.

### F6 — Mem0 auto-hospedado

1. Adaptador do Mem0 com pgvector no Postgres do Neo, `agent_id` = id do bot e metadados para tipo e visibilidade, usando `ingest`.
2. Rodar a mesma régua com o Hindsight.

**Aceite.** A régua compara nativo, Mem0 e Hindsight (acerto, falsa lembrança, custo, latência). Trocar de provedor num bot com exportação e importação mantém as memórias e os invariantes.

### F7 — Memória pessoal (PKS) só leitura

1. Liberação por bot e por categoria, usando a sensibilidade do PKS. A Oficina continua sem gravar no PKS.

**Aceite.** Um bot sem liberação não recebe nada do PKS. Com a liberação, recebe só as categorias escolhidas, e nunca dentro de uma sala.

## 8. Fora deste plano

- **Cofre de agente no Zion.** Só entra se o Zion passar a ser a memória de agentes usados sem o Neo. Mesmo assim, como módulo separado: armazenamento fora do git e com esquecimento real, índice próprio, escopo `vault:<agente>`, e nunca em `context_get`, busca de domínio, duplicata ou jardineiro. Nesse caso ele vira mais um provedor da camada privada, pelo contrato do §4.5, sem refazer nada.
- Transformar uma lição em habilidade formal (`SKILL.md`).
- Grafo e validade temporal nas memórias privadas.

## 9. Constantes

`[crew_memory]` no `neo.toml`: `recall_top_k`, `recall_min_score`, `essentials_max`, `room_pins_max`, `extraction_model`, `inferred_min_occurrences = 2`, `candidate_ttl_days`, `dedup_min_similarity`, `proposal_ttl_days`, `false_memory_max`, `episode_ttl_days`, `promocao_min_usos = 2`, `resumo_periodicidade`. O `bot_memory_limit` atual passa a limitar só as memórias escritas à mão.

`[learn]` no `config.toml` do Zion: `kinds = ["gotcha", "procedure", "reference"]`, `deny_patterns`, `max_por_agente_dia`, `max_por_dominio_dia`, `prova_min_sucessos`, `prova_min_sessoes = 2`, `prova_dias`.
