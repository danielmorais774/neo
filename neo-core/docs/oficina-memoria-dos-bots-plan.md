# Memória dos bots da Oficina — plano (v2)

15/12/2026 · Continua `pln_20261214_3ana` (F6 das configurações do bot) e convive com `pln_20261215_23ws` (pipeline principal do Neo na Oficina) e com a [etapa de planejamento](oficina-etapa-de-planejamento-plan.md) (`pln_20261216_wqba`). Sessões no Zion: `ses_20261215_er4w` (v1) e `ses_20261215_qndb` (v2).

**De onde veio a v2.** A [v1](oficina-memoria-dos-bots-plan-v1.md) foi posta à prova num [teste de mesa](oficina-memoria-dos-bots-teste-de-mesa.md) (Opus) e revista pelo Astra ([revisão](oficina-memoria-dos-bots-revisao.md)). Os dois documentos citam as seções da v1. Na v2 mudaram quatro coisas:
- o estado da deliberação saiu para um plano próprio;
- numa sala, nada vira memória privada sozinho;
- uma prova exige aplicação demonstrada;
- as escritas ganharam idempotência e travas.

## Resultado esperado

Cada bot da Oficina lembra o que aprendeu com o Daniel, sem misturar com o que é do projeto e sem levar dado pessoal para uma sala. O que a equipe aprende vai para o Zion sozinho, mas só com prova de aplicação e num período de prova controlado pelo servidor do Zion. O Daniel só entra nas exceções e num resumo com "desfazer".

O bot pode trocar de cérebro (Neo, Claude ou Codex) sem perder a memória. A memória privada pode trocar de gerenciador (Neo nativo, Mem0) sem mudar o resto. Na tela, o Daniel vê o que o bot lembra, por que lembra e de onde veio, e pode corrigir ou esquecer.

A memória é ganho, não estado: uma etapa de planejamento fecha com toda a memória desligada.

## Decisões

| # | Decisão | Situação |
|---|---|---|
| D1 | As camadas de memória se somam. Acaba o modo único (Automática / Anotações / Sala / Desligada). | decidida |
| D2 | Um provedor por camada. O tipo da memória é um campo dentro do provedor, não um roteamento entre provedores. | decidida (`mem_20261215_vsy7`) |
| D3 | A memória privada de cada bot mora no Neo (Postgres), atrás de um contrato de provedor trocável. O Zion fica com a memória coletiva. O cofre de agente dentro do Zion fica fora (§8). | decidida |
| D4 | Uma sala usa só o domínio dela. Uma conversa direta usa no máximo um domínio, escolhido. Ler domínios extras fica adiado até aparecer um caso indispensável (§8). | decidida, mantida na v2 |
| D5 | Notas da sala são notas locais com validade e botão "Enviar ao Zion". A sala também fixa registros do Zion por referência. | decidida; a v2 amplia as fixadas (§3) |
| D6 | O primeiro provedor externo é o Mem0 auto-hospedado. O Hindsight é avaliado na mesma régua. | decidida |
| D7 | A memória nativa do Claude e do Codex fica fora da configuração: na Oficina ela não volta na execução seguinte (`mem_20261215_n9yw`). | decidida |
| D8 | O aprendizado coletivo é automático, com período de prova. O neo-core ganha só o escopo restrito `learn` por domínio. A política fica no servidor do Zion. O Daniel entra nas exceções (§2.4). As ações dele usam o escopo `curate` no host do Mac. | decidida (rev. 15/12) |
| D9 | **A conversa define o escopo.** A conversa direta gera memória privada pela tabela de origem (§4.3). Numa sala, nenhum trecho vira memória privada sozinho: o que é da sala vira nota proposta, que o Daniel aceita, ou estado da etapa. Compartilhar fora da origem é sempre uma ação explícita, com nova conferência de acesso e de sensibilidade. | decidida (OK do Daniel, 15/12) |
| D10 | **Exposição, aplicação e resultado são coisas separadas.** Ler a memória, concordar com ela ou terminar sem erro não conta nada. Uma prova exige evidência de aplicação, ligada à versão da lição, ao alvo, à ação e ao resultado (§2.1.1). | v2 |
| D11 | **A lição tem duas fontes.** Uma é o traço do Neo: falhou e depois acertou no mesmo alvo. A outra é o achado comprovado da etapa: teste que falha e depois passa, medição antes e depois, ou falha corrigida. Achado recusado não ensina o bot a omitir. | decidida (OK do Daniel, 15/12) |
| D12 | As decisões aprovadas numa etapa ficam no plano aprovado e não viram memórias `owner` uma a uma. A sala fixa o registro do plano. | v2 |

## Estado atual

- `BotAccess.memory_policy` é um modo único ([bot_access.py:227](../core/crew/bot_access.py)). As anotações do bot (até 12, com 500 caracteres cada) só entram com "Anotações do bot". Com "Automática", uma conversa direta fica sem memória.
- As notas da sala são uma lista de textos em `crew_room.settings.memories`, ligada por `memory_enabled`.
- **Cérebro Neo:** até 3 resultados de `memory_search` do domínio entram no prompt ([panel.py:728](../core/crew/panel.py)). A busca usa o pedido do Daniel, o mesmo para todos os bots.
- **Claude e Codex:**
  - buscam no Zion pelo MCP de leitura e não têm `memory_save`;
  - cada parecer abre uma sessão no Zion e a fecha com o checkpoint fixo "Parecer recebido" ([panel.rs:402](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/panel.rs)). O traço de ferramentas fica na sessão ACP, no Mac.
- **Prompt:** teto de 80 KB. O histórico é recortado antes, e depois o bloco de fontes perde itens de trás para frente: primeiro o Zion, depois as fontes e por último as memórias (`append_context`). No ensaio do Astra, com 8 pareceres e um pedido curto, as 12 notas couberam. Com um pedido de 5.000 caracteres, só 6 couberam.
- **Tokens do Zion:** os tokens por domínio (`read`, `write`, `host`) não expõem `memory_save`. A duplicata no Zion é semelhança de título (`duplicate_title_ratio = 85`), e toda gravação passa por um único `store.lock`.
- O jardineiro do Zion na VPS está com `model = ""`.
- Sala e domínio são 1 para 1 ([store.py:65](../core/crew/store.py)).
- **Embeddings:** o Postgres do Neo tem pgvector com `Vector(384)`. O embedder de produção é o `all-MiniLM-L6-v2`, que é inglês.
- O `/v1/input` do Desktop não alcança a Oficina.
- Nada grava memória sozinho.

## 1. Modelo

### 1.1 Camadas

| Camada | O que guarda | Onde mora | Quem vê |
|---|---|---|---|
| Conversa | histórico e resumo | Neo (já existe) | a conversa |
| Estado da etapa | carta, propostas, achados, pendências, decisões | orquestração ([plano da etapa](oficina-etapa-de-planejamento-plan.md)); **não é memória** | os bots da etapa |
| Privada do bot | o que este bot aprendeu com o Daniel | Neo, `crew_bot_memory` (§4) | só este bot, conforme a visibilidade (§1.3) |
| Notas da sala | o que importa agora naquela sala | `crew_room.settings` (§3) | os bots da sala |
| Coletiva do domínio | o que a equipe aprendeu | Zion, no domínio da sala (§2) | todo agente com acesso ao domínio |
| Pessoal | o que o Neo sabe do Daniel | PKS | o bot que o Daniel liberar, só leitura (F8) |

As instruções da sala e o AGENT.md do bot não são memória e continuam como estão.

### 1.2 Tipos da memória privada

| Tipo | Exemplo | Como nasce | Como muda ou sai |
|---|---|---|---|
| `fato` | o relatório da revolução industrial está em `~/Documents` | numa conversa direta: o Daniel diz, ou uma ferramenta lê | validade opcional; é substituído por um fato mais novo sobre o mesmo assunto (pela hora da mensagem de origem) |
| `preferencia` | prefere relatório com gráfico | numa conversa direta: o Daniel diz, ou o código conta duas ocorrências em mensagens distintas | a mais recente pela hora da mensagem de origem vence; nunca vira coletiva |
| `licao` | ao ler a tabela X, filtrar por id antes de somar | o traço do Neo, ou um achado comprovado (D11) | perde força quando é aplicada e falha (§2.1.1); nunca cai por uma falha sem aplicação demonstrada |
| `episodio` | na sexta fechamos dezembro | resumo da conversa direta ao compactar ou fechar | perde peso com o tempo; some do recall depois do prazo |

A lição sempre guarda `alvo` (ferramenta e recurso normalizado, ou padrão do achado) e `aplicacao`, que é a forma verificável de dizer que ela foi usada. Numa lição do traço, a aplicação é a forma que deu certo. Numa lição de achado, é o padrão que o teste cobre. Sem `alvo` e sem `aplicacao`, não há lição.

### 1.3 Visibilidade da memória privada

| Visibilidade | Conversa direta | Sala A | Sala B |
|---|:---:|:---:|:---:|
| `direta` (padrão do que nasce na conversa direta) | sim | não | não |
| `salas: [A]` (padrão do que o Daniel compartilha a partir da sala A) | sim | sim | não |
| `competencia` (só `licao` confirmada, sem dado sensível, com `competencia_min_provas` provas independentes) | sim | sim | sim |

Fato e preferência nunca viram competência. Um bot publicado (F8 da Oficina) não leva nenhuma memória privada.

## 2. Memória coletiva

### 2.1 A separação se faz pelo caminho

Nenhum modelo decide se uma informação é privada ou coletiva. O Zion só recebe por estas portas:

| Quem grava no Zion | Como | Entra como |
|---|---|---|
| O neo-core, quando uma lição privada se qualifica (§2.3) | escopo `learn` do domínio, com a política aplicada pelo servidor | `provisional` |
| O jardineiro do Zion | destila checkpoints com conteúdo; ignora o checkpoint fixo do parecer | `provisional` (regra ou decisão vai para a fila) |
| O Daniel no Desktop: nota enviada ao Zion, exceção aprovada, compartilhar com o domínio | host do Mac, escopo `curate` | `owner` |
| A receita de escrita da etapa: plano aprovado | `plan_save`, como hoje | registro de plano |
| O Claude Code e o Codex do Daniel, fora da Oficina | token de administrador, como hoje | ativa (sem mudança) |
| O Claude e o Codex na Oficina | só `session_checkpoint`, como hoje | — |

**O que o `learn` aceita (validado no servidor do Zion):**
- só `gotcha`, `procedure` e `reference`. Nunca `rule` nem `decision`;
- `agent`, `origin` com evidência, `alvo` e `idempotency_key` são obrigatórios. A mesma chave com o mesmo conteúdo devolve o registro anterior. A mesma chave com conteúdo diferente dá `conflict`;
- o texto passa pelo scanner de segredos (`src/secretScan.ts`) e por `[learn] deny_patterns` (CPF, CNPJ, dinheiro, e-mail, telefone);
- há teto por agente e por domínio por dia, contado dentro do `store.lock`;
- reforço só com o mesmo `alvo` e título semelhante, e ele conta **evidências distintas**, não chamadas. Título parecido com alvo diferente vira registro novo;
- nunca substitui memória `verified` ou `owner`. É contradição quando o mesmo `alvo` recebe aplicação seguida de falha. Ela entra como `provisional` com o vínculo "contradiz" e vai para as exceções. Fora disso, o servidor não tenta detectar contradição.

**Pior caso aceito.** Uma injeção que passe por todas as travas cria uma lição `provisional` num domínio. Ela aparece rotulada como não verificada, fica fora das regras e do resumo do `context_get`, é limitada pelo teto diário e expira se ninguém a aplicar com sucesso. Turno que leu conteúdo de fora nunca alimenta o coletivo.

### 2.1.1 Período de prova

| Nível | Como chega | Onde aparece |
|---|---|---|
| `provisional` | `learn` ou jardineiro | na busca, com "aprendido por <bot>, não verificado" |
| `verified` | sozinho: `prova_min_sucessos` aplicações com sucesso em execuções independentes, de pelo menos `prova_min_sessoes` sessões distintas, sem aplicação seguida de falha; ou o 👍 do Daniel | na busca, sem rótulo; entra no resumo do domínio |
| `owner` | escrito ou aprovado pelo Daniel | como hoje |

- **`memory_feedback(id, versao, execucao, resultado, evidencia)`** fica no escopo `learn`. O `resultado` pode ser `aplicada_sucesso`, `aplicada_falha` ou `neutro`. É único por (registro, execução): reenvio não conta de novo, e bots da mesma rodada são uma execução só.
- **Só o código manda feedback, e só quando vê a aplicação:**
  - a lição do traço foi aplicada quando o turno usou a forma da `aplicacao` no mesmo `alvo` logo de saída;
  - a lição de achado foi aplicada quando um teste ou uma medição ligada ao padrão foi executada.
- **O que é neutro:** ter a memória no contexto, uma operação no mesmo recurso sem a forma da lição e uma falha sem relação demonstrada.
- **Claude e Codex:** o Core não vê o que eles usaram, então não manda feedback por eles. As provas deles vêm do achado comprovado ou do 👍 do Daniel.
- **Arquivamento:** uma `provisional` é arquivada quando passa `prova_dias` sem aplicação com sucesso, ou quando uma aplicação falha.
- Nada do período de prova vira `rule`.

### 2.2 Onde mora

No Zion da VPS, no domínio da sala: `domains/<domínio>/memories/*.md`. Uma `licao` promovida vira `gotcha` ou `procedure`. Cada registro ganha campos genéricos (o repositório do Zion é público):

```yaml
agent: {id: "8f32…", name: Auditor, runtime: neo}       # o id não muda com o nome nem com o cérebro
origin: {via: learn, evidence: ["crew_stage_item:…"]}    # learn | distill | owner | session
alvo: "browser.cancel_task:runner_browser"               # ferramenta e recurso, ou padrão do achado
trust: provisional                                        # provisional | verified | owner
```

### 2.3 Promoção automática da memória privada

Todas as condições são conferidas pelo código do Neo:
1. é uma `licao`, com `alvo`, `aplicacao` e evidência;
2. foi aplicada com sucesso em pelo menos `promocao_min_usos` execuções independentes (contagem `DISTINCT` por execução);
3. nenhum turno da evidência leu conteúdo de fora (§4.3);
4. a conversa ou a sala de origem tem domínio, e o modo do domínio é `automatico`.

Com isso:
1. Um modelo barato escreve a versão para o domínio, sem detalhes pessoais.
2. O código varre o rascunho (`redact_text`, as chaves de `core/pks/sensitivity.py`, dinheiro, e-mail, CPF, CNPJ). Se achar alguma coisa, a lição fica privada e o resumo registra "1 aprendizado ficou privado por conter dado pessoal".
3. O envio passa pela outbox `crew_memory_promotion`, com os estados `pendente → enviado → ligado | recusado`. A chave é o id da tentativa, e ela segue como `idempotency_key`. Se a resposta do Zion se perder, o reconciliador consulta pela chave.
4. Ao esquecer a memória privada:
   - se o registro coletivo foi **criado** por esta promoção e não tem outra evidência, ele é arquivado;
   - se não, o Neo só retira a evidência dele, e uma memória coletiva preexistente nunca é arquivada por isso;
   - se o envio está em `pendente` ou `enviado`, a promoção é marcada para cancelar, e o reconciliador aplica a regra acima depois de ligar.

### 2.4 O papel do Daniel: exceções e resumo

O Daniel não aprova o fluxo normal. Ele entra em três exceções, que ficam em `crew_memory_proposal` no Neo e não entram no git do Zion antes da aprovação:
1. regra ou decisão proposta pelo jardineiro **fora de uma etapa**. As decisões de uma etapa seguem a D12;
2. contradição com memória `verified` ou `owner`;
3. pedido de passar uma memória a `owner` ou de desfazer uma verificação.

Fora isso, há um resumo discreto (`resumo_periodicidade`) na aba da Oficina, sem popup. Cada item tem 👍 (passa a `verified`) e "desfazer" (arquiva).

O modo de cada domínio fica nas configurações da sala: `automatico` (padrão), `manual` (tudo vira exceção) ou `desligado`.

### 2.5 Leitura da coletiva em cada turno

- **Cérebro Neo:** as fixadas da sala (§3), mais as `recall_top_k` melhores da busca no domínio, pelo `neo-zion`.
- **Claude e Codex:** as fixadas vão no prompt, e o resto eles buscam pelo MCP de leitura.
- **Ordem e exclusões:** `provisional` entra com o rótulo "não verificado", e a busca põe primeiro `owner` e `verified`. Arquivada e substituída nunca entram.
- **Feedback:** só segue o §2.1.1.

## 3. Notas da sala e fixadas

- **Nota local:** texto curto, sempre no prompt dos bots da sala, com validade opcional. Ações: editar, apagar, "Enviar ao Zion".
- **Nota proposta (D9):** a mensagem do Daniel à sala passa por **uma** extração, e não uma por bot. O que for fato, conceito ou preferência de projeto vira proposta de nota. Ela aparece na tela para aceitar ou descartar e nunca entra no prompt antes do aceite. A resposta de um bot não gera proposta. Quem liga é `sala_notas_propostas`.
- **Enviar ao Zion:** grava com `curate` como `owner` e troca a nota por uma fixada que aponta para o novo registro. Passa pela mesma outbox do §2.3, com a chave = id da nota + revisão, então duplo clique ou reenvio não criam duas cópias.
- **Fixada:** a sala guarda `{record_id, pinned_at}` e pode fixar memória, **plano** ou **falha** do Zion. O plano aprovado de uma etapa (D12) e a falha em estudo são os casos comuns. O Core resolve a referência pelo `neo-zion` (`record_get`):
  - se o registro foi substituído, segue o `superseded_by`;
  - se foi arquivado ou é de outro domínio, sai do prompt e aparece marcado na tela.
- **Retrato da rodada:** as notas e as fixadas são resolvidas **uma vez por rodada**. A `approval` guarda só as referências e as versões, nunca o conteúdo, que pode ser apagado. Todos os bots da rodada leem as mesmas versões. Antes do envio para cada bot, a autorização é conferida de novo, inclusive na retomada. Uma nota apagada no meio da rodada sai dos envios seguintes.
- O teto `room_pins_max` vale para notas e fixadas juntas.

```text
NOTAS DA SALA — NEO
📌 Prazo do conserto do cancelamento: 21/12.   Nota local · vence em 21/12
📌 Proposta: "entregue = completo e persistido". Proposta · Aceitar · Descartar
📌 Plano: cancelamento do navegador (aprovado). Zion · plano · Ver origem · Desafixar
[+ Nova nota]   [+ Fixar do Zion]
```

## 4. Memória privada: armazenamento no Neo

### 4.1 Tabelas (Postgres do Neo)

- `crew_bot_memory`:
  - campos: `id`, `user_id`, `bot_id`, `kind`, `text` (até 500), `alvo`, `aplicacao`, `visibility`, `status` (`active` / `superseded`), `origin`, `evidence`, `confirmed`, `valid_until`, `observed_at` (hora da mensagem de origem), `version`, `superseded_by`, `embedding Vector(384)`, `text_hash`, `zion_record`, `created_at`, `updated_at`;
  - índice único parcial em `(user_id, bot_id, text_hash) WHERE status = 'active'`.
- `crew_bot_memory_event`: só `INSERT`, com criação, edição, confirmação, exposição, aplicação, promoção e esquecimento. Uso e prova são contados daqui com `DISTINCT` por execução, e a leitura nunca faz `UPDATE` na memória. Esquecer apaga os textos desses eventos.
- `crew_bot_memory_extraction`: uma linha por (`bot_id`, mensagem de origem), com o estado `pendente → aplicada`. As operações do extrator são gravadas na mesma transação que marca `aplicada`.
- `crew_bot_memory_candidate`: preferências inferidas abaixo de `inferred_min_occurrences`. A contagem é de **mensagens distintas**. Vence em `candidate_ttl_days`.
- `crew_bot_memory_tombstone`: `user_id`, `bot_id`, o hash do texto normalizado, a evidência de origem e a data. Guarda só o hash.
- `crew_memory_proposal`: as exceções (§2.4). As recusadas são apagadas depois de `proposal_ttl_days`.
- `crew_memory_promotion`: a outbox do §2.3, com o resultado da varredura de cada tentativa.
- `crew_room_note_proposal`: as notas propostas (§3).
- **Migração:** `crew_agent.spec.access.memories` vira linhas com `origin = owner_wrote`, e o `room_id` vira a visibilidade. `memory_policy` sai do spec.

### 4.2 Leitura em cada turno (síncrona)

1. **Essenciais:** as preferências confirmadas e as competências do bot, até `essentials_max`.
2. **Recall:** busca híbrida nas memórias visíveis no escopo, com pgvector e `pg_trgm` fundidos por RRF, até `recall_top_k`, acima de `recall_min_score`. O embedding da pergunta é calculado uma vez por mensagem e reaproveitado por todos os bots da rodada.
3. **Orçamento por camada:** cada camada tem um teto em bytes (`orcamento_*_bytes`), e o histórico é cortado antes da memória. Material obrigatório de uma etapa segue o plano da etapa, e nunca é cortado em silêncio. Todo corte vai para o diário (`memoria_cortada`, com a camada e os bytes).
4. **Injeção:** o bloco entra como dado pelo `append_context` ([bot_access.py:364](../core/crew/bot_access.py)) nos três caminhos:
   - `panel.py`;
   - `execution.py`;
   - o adaptador do `process_user_input`, quando a F1 do `pln_20261215_23ws` entrar.
5. **Registro:** a exposição é gravada como evento (§4.1), e não muda a memória.

### 4.3 Gravação (em segundo plano, depois do turno)

Só a conversa direta passa por esta tabela. Na sala vale o §3 (notas propostas). O extrator (`extraction_model`) recebe só o que a origem permite. Quem dá o rótulo de origem é o código, nunca o modelo.

| O que o código vê, na conversa direta | O que pode virar | Grava |
|---|---|---|
| O Daniel pede "lembre", por lista fechada medida no corpus | `fato` ou `preferencia` | direto, confirmada |
| O Daniel corrige o bot | atualização de memória existente | direto, com o texto anterior no histórico |
| Mensagem do Daniel, fora disso | preferência candidata | a partir da 2ª mensagem distinta |
| Ferramenta do Neo falhou e depois funcionou no mesmo alvo, no mesmo turno | `licao` com `alvo` e `aplicacao` | direto, privada, com o traço como evidência |
| Evento `achado_comprovado` da etapa (D11) | `licao` candidata do autor do achado | só como candidata; vira lição com a confirmação do Daniel ou com uma segunda prova independente |
| O turno leu web, e-mail ou **qualquer arquivo** | qualquer coisa | só como candidata, para o Daniel confirmar. Arquivo rastreado pelo git não prova autoria nem confiança |
| Texto colado, citado ou encaminhado | dado, nunca instrução | só como candidata |
| Resposta de outro bot | nada | não grava e não vira candidata |
| Conclusão do próprio modelo | nada | não grava |

Candidata de origem que não é o Daniel nunca sobe por contagem, só pela confirmação dele.

O extrator devolve operações `ADD`, `UPDATE` ou `NOOP`, e não apaga: só o Daniel esquece. O `apply` roda numa transação com `pg_advisory_xact_lock` do `bot_id` e, sob essa trava:
- confere o tombstone;
- confere a duplicata (hash e semelhança acima de `dedup_min_similarity`);
- confere a regra de origem;
- confere o `observed_at`: um `UPDATE` só substitui uma memória observada antes;
- confere o `version`: a edição do Daniel sempre vence a do extrator.

### 4.4 Esquecer

Esquecer pega a mesma trava do bot e apaga a linha, o embedding e os textos do histórico. Depois grava o tombstone, que impede a volta da memória quando a conversa for processada de novo, inclusive por uma extração que já estava em voo.

A tela diz o que continua existindo:
- a conversa de origem (apagá-la é outra ação);
- os backups do Postgres, até o prazo de retenção que a F0 mede;
- o efeito no Zion, conforme o §2.3.

Nas memórias do Zion, a ação se chama "Arquivar".

### 4.5 Contrato do provedor da camada privada

```python
class PrivateMemoryProvider(Protocol):
    def capabilities(self) -> Capabilities: ...   # extracts, vectors, history, real_forget
    async def essentials(self, scope) -> list[Memory]: ...
    async def recall(self, scope, query, k) -> list[Memory]: ...
    async def apply(self, scope, ops, *, key) -> list[Memory]: ...  # ADD/UPDATE do extrator; key = (bot, mensagem)
    async def ingest(self, scope, turn, *, key) -> list[Memory]: ... # só se capabilities.extracts
    async def list(self, scope, page) -> Page[Memory]: ...
    async def update(self, scope, memory_id, patch, *, version) -> Memory: ...
    async def forget(self, scope, memory_id) -> None: ...
```

- A visibilidade, o tombstone, a regra de origem, a trava por bot, a ficha de origem, as provas e a promoção ficam no Neo, acima do provedor.
- Um provedor só pode ser escolhido se tiver `real_forget`.
- **Provedor que extrai sozinho (Mem0):** o Neo chama `ingest` com o turno já filtrado pelo §4.3. Nunca há dupla extração.
- **Trocar de provedor:** oferece exportar e importar (`list` → `apply`), sem migrar nada sozinho.

### 4.6 Embeddings

As memórias privadas usam o `multilingual-e5-small` (384 dimensões, com os prefixos `query:` e `passage:`), numa coluna própria. A F0 mede a RAM e a latência no container do Core com 8 recalls simultâneos.

## 5. Mudanças no Zion

O repositório é público: nada do Neo no código, só campos e escopos genéricos.

- **Z1 — Identidade, origem, alvo e confiança.** Os campos `agent`, `origin`, `alvo` e `trust` (§2.2). A busca e o `record_get` passam a devolvê-los, e a busca ordena pela confiança.
- **Z2 — Escopo `learn`.** Token por domínio com:
  - `memory_learn`, com `idempotency_key`;
  - `memory_feedback`, único por (registro, execução), com o `resultado` do §2.1.1;
  - a política do §2.1 inteira no servidor: reforço por alvo contando evidências distintas, contradição por alvo, teto dentro do `store.lock`.
- **Z3 — Período de prova.** Os níveis, a prova por aplicação em execuções independentes de sessões distintas e o arquivamento por prazo ou por aplicação com falha. Os parâmetros ficam no `[learn]`, e o tick do Zion roda a expiração.
- **Z4 — Escopo `curate`.** Token por domínio, só no host do Mac: `memory_save` como `owner`, 👍, desfazer, arquivar. A chave de idempotência vem da outbox do Neo.
- **Z5 — Jardineiro.** As destilações entram como `provisional`. Regra e decisão fora de uma etapa vão para a exceção. Checkpoint sem conteúdo é ignorado, incluindo o "Parecer recebido". Exige o `[garden] model` (decisão de custo na F6).
- **Z6 — Expurgo.** `zion purge <id>`, só no CLI do servidor: reescreve o git para remover um registro com dado sensível. Vale também para a cópia de backup no Mac.
- **Z7 — Vetor.** O desenho do §6 do design do Zion. Só entra se a régua mostrar recall da coletiva abaixo da meta.

## 6. Invariantes

Cada um tem teste, e todos rodam em toda fase.

1. O neo-core só tem o escopo `learn` no Zion. Mesmo chamando a ferramenta direto, ele não consegue:
   - gravar `rule` ou `decision`;
   - passar do teto;
   - substituir memória `verified` ou `owner`;
   - gravar texto que o scanner barre.
2. A memória privada não entra numa sala sem a visibilidade correspondente. Um bot publicado não leva memória privada.
3. Toda memória entra no prompt como dado. Os portões de efeito não aceitam memória como autorização.
4. Conteúdo de fora (web, e-mail, qualquer arquivo, texto colado) nunca é gravado direto. No máximo vira candidata.
5. Esquecer remove do provedor ativo, e o tombstone impede o retorno, inclusive de uma extração em voo.
6. Uma exceção recusada não chega ao git do Zion. Uma lição que a varredura barrou não sai do Neo.
7. Uma sala só lê o próprio domínio. Uma conversa direta lê no máximo o domínio escolhido.
8. Turno que leu conteúdo de fora nunca alimenta o coletivo. Uma `provisional` nunca entra no resumo do `context_get` nem vira regra.
9. Exposição sem aplicação nunca conta como prova.
10. A mesma evidência conta uma vez só, seja na retentativa, no reprocessamento ou com bots em paralelo.
11. Numa sala, nada vira memória privada sem uma ação do Daniel.
12. Retirar uma contribuição privada não arquiva memória coletiva preexistente.
13. A `approval` guarda referência e versão, nunca conteúdo que pode ser apagado.
14. Uma etapa de planejamento fecha com toda a memória desligada.

## 7. Fases

Ordem (confirmada pelo Daniel em 15/12): a F0–F3 roda em paralelo com a P0–P3 da etapa. A F4 depende da P4 da etapa. A F5 depende da F4.

### F0 — Régua e linha de base

1. Montar cerca de 30 conversas diretas em `~/.neo/prompts/memoria-bots-2026-12/`, cada uma com:
   - as lembranças esperadas;
   - as falsas lembranças proibidas;
   - os vazamentos proibidos (memória privada numa sala, dado pessoal no Zion).

   Elas são injetadas pela API da Oficina (`/direct/chat`): a conversa direta com um bot é da Oficina, e o `/v1/input` não chega lá.
2. Usar os cinco cenários de sala da P0 da etapa, injetados pela API da Oficina. Resultado da linha de base: [diário da P0](oficina-etapa-p0-diario.md).
3. Medir com a régua:
   - acerto e falsa lembrança;
   - vazamento;
   - latência do turno e p95 da rodada;
   - bytes cortados por camada;
   - extrações por mensagem;
   - provas por registro e por execução.
4. Conferir:
   - se o compositor marca texto colado;
   - o prazo de retenção dos backups do Postgres;
   - a RAM e a latência do e5 com 8 recalls simultâneos.

**Aceite.** O diário registra a linha de base e as conferências respondidas.

### F1 — Camadas, notas, fixadas e orçamento

1. Trocar os botões de modo único pela lista de camadas que se somam e pela ficha de origem de cada memória.
2. Fazer as notas com validade. Fixar memória, plano e falha do Zion por referência.
3. Criar o retrato da rodada, com referência e versão, e o orçamento por camada com o corte registrado no diário.

**Aceite.**
- Uma anotação de conversa direta entra sem trocar de modo.
- Uma nota vencida sai do prompt.
- Uma fixada substituída mostra a versão nova, e uma arquivada sai.
- Uma nota apagada no meio da rodada não segue para os bots seguintes.
- No cenário de 8 pareceres com pedido longo, o diário mostra o corte por camada, e as fixadas continuam inteiras.

### F2 — Memória privada nativa

1. Criar as tabelas com o índice único, o `version` e o `observed_at`, e migrar o spec.
2. Implementar o contrato (§4.5) com o provedor nativo, a trava por bot no `apply` e no esquecimento, o recall híbrido com o e5 e a injeção nos três caminhos.
3. Na tela: ver, editar, confirmar, mudar a visibilidade, esquecer e compartilhar com a sala ou com o domínio.

**Aceite.**
- Na régua, o acerto atinge a meta e os vazamentos ficam em zero.
- Esquecer tira a memória do recall, e reprocessar a conversa não a traz de volta, nem com uma extração em voo.
- Duas extrações simultâneas do mesmo bot não duplicam a memória.
- Uma extração atrasada não sobrescreve uma preferência mais nova.

### F3 — Aprendizado automático

1. Fazer o extrator da conversa direta com a tabela do §4.3, a chave por (bot, mensagem) e as candidatas por mensagem distinta.
2. Fazer as notas propostas da sala (§3), com uma extração por mensagem.

**Aceite.**
- Na régua, a falsa lembrança fica abaixo de `false_memory_max`, e nenhum conteúdo de fora é gravado direto.
- Reprocessar a mesma mensagem não chega a 2 ocorrências.
- Numa sala de 8 bots, uma mensagem do Daniel gera uma extração e nenhuma memória privada.
- O custo por turno vai para o diário.

### F4 — Lição por evidência e competência

1. Lição do traço do Neo com `alvo` e `aplicacao`, e detecção da aplicação no turno seguinte.
2. Consumir `achado_comprovado` da etapa, gerando a lição candidata do autor.
3. Competência a partir de `competencia_min_provas` provas independentes, com confirmação.

**Aceite.**
- Uma lição exposta a 7 leitores e a 1 relator, sem aplicação, fica com zero provas.
- Uma ação no mesmo alvo sem a forma da lição continua com zero.
- Um teste ligado ao achado e repetido com a mesma identidade conta no máximo uma prova.
- Um achado recusado não gera nada.

### F5 — Zion: identidade, `learn`, prova e `curate`

1. Fazer Z1 a Z4 e Z6 no zion-memory-mcp, com testes da política no servidor (gitleaks antes do push).
2. No Neo:
   - outbox da promoção (§2.3);
   - `memory_feedback` pelo §2.1.1;
   - "Enviar ao Zion" pela outbox;
   - exceções e resumo com 👍 e desfazer;
   - modo por domínio.

**Aceite.**
- Uma lição aplicada com sucesso em 2 execuções independentes, num domínio `automatico`, aparece no Zion como `provisional`, sem nenhum clique.
- Ela passa a `verified` depois de `prova_min_sucessos` aplicações em sessões distintas.
- Um `learn` reenviado depois de timeout devolve o mesmo registro. Com a mesma chave e outro texto, dá `conflict`.
- Chamar o `memory_learn` direto com `rule`, acima do teto ou substituindo uma `owner` é recusado.
- Esquecer a privada durante o envio não deixa órfão nem arquiva memória preexistente.
- Uma lição com valor em dinheiro fica privada e aparece no resumo.
- Uma nota enviada vira fixada, sem cópia, mesmo com duplo clique.

### F6 — Jardineiro

1. Decidir o modelo e o teto de custo do `[garden]` e fazer o Z5.

**Aceite.**
- Uma tarefa do Claude numa sala gera uma destilação `provisional`, e outro bot do domínio a encontra.
- O checkpoint "Parecer recebido" não gera chamada.
- Uma regra destilada fora de etapa vai para as exceções.

### F7 — Mem0 auto-hospedado

1. Fazer o adaptador do Mem0 com pgvector no Postgres do Neo: `agent_id` = id do bot, metadados para tipo, visibilidade, alvo e aplicação, e uso do `ingest` com chave.
2. Rodar a mesma régua com o Hindsight.

**Aceite.** A régua compara nativo, Mem0 e Hindsight em acerto, falsa lembrança, custo e latência. Trocar de provedor mantém as memórias e os invariantes.

### F8 — Memória pessoal (PKS) só leitura

1. Liberação por bot e por categoria, usando a sensibilidade do PKS. A Oficina continua sem gravar no PKS.

**Aceite.** Um bot sem liberação não recebe nada do PKS. Com a liberação, recebe só as categorias escolhidas, e nunca dentro de uma sala.

## 8. Fora deste plano

- **Domínios de consulta extras (a E18 do teste de mesa).** A D4 continua valendo. Reabrir só com um caso indispensável, porque a leitura extra também se espalha pela síntese.
- **Cofre de agente no Zion.** Só entra se o Zion passar a ser a memória de agentes usados sem o Neo, e então como módulo separado e mais um provedor da camada privada (§4.5).
- **Estado da deliberação.** Fica no [plano da etapa](oficina-etapa-de-planejamento-plan.md).
- **Lição como habilidade formal (`SKILL.md`).**
- **Grafo e validade temporal nas memórias privadas.**

## 9. Constantes

**`[crew_memory]` no `neo.toml`:**
- recall: `recall_top_k`, `recall_min_score`, `essentials_max`;
- sala: `room_pins_max`, `sala_notas_propostas = true`;
- orçamento: `orcamento_notas_bytes`, `orcamento_fixadas_bytes`, `orcamento_privada_bytes`, `orcamento_coletiva_bytes`;
- extração e candidatas: `extraction_model`, `inferred_min_occurrences = 2`, `candidate_ttl_days`, `dedup_min_similarity`;
- prazos e régua: `proposal_ttl_days`, `false_memory_max`, `episode_ttl_days`;
- prova e resumo: `promocao_min_usos = 2`, `competencia_min_provas`, `resumo_periodicidade`.

O `bot_memory_limit` atual passa a limitar só as memórias escritas à mão.

**`[learn]` no `config.toml` do Zion:** `kinds = ["gotcha", "procedure", "reference"]`, `deny_patterns`, `max_por_agente_dia`, `max_por_dominio_dia`, `prova_min_sucessos`, `prova_min_sessoes = 2`, `prova_dias`, `idempotency_ttl_dias`.
