# Memória dos bots: teste de mesa numa sala de planejamento

15/12/2026 · Testa o [plano da memória dos bots](oficina-memoria-dos-bots-plan.md) (`pln_20261215_r8e2`) num uso real da Oficina: uma sala que planeja uma correção, com dois bots que debatem, um guardião do objetivo e das regras de negócio, auditores e outros papéis. A leitura é contra o código em `bedbe58` com as alterações locais. É uma simulação: nada foi implementado nem rodado.

## Resumo

**O que o plano já resolve neste cenário**
- O debate não contamina a memória. A resposta de um bot nunca vira memória direta de outro (§4.3).
- O guardião não confunde aprendizado com regra. `provisional` nunca vira `rule` e nunca entra no resumo do `context_get` (invariante 8).
- A memória segue o `bot_id`. Um debatedor pode trocar de Claude para Codex sem perder nada.
- Uma fixada que foi substituída no Zion mostra a versão nova, então o guardião sempre vê a decisão vigente.
- A competência (§1.3) é o conceito certo para os auditores: o que eles sabem fazer vai com eles para qualquer sala.

**O que quebra**
1. **O sinal de aprendizado não existe numa sala de planejamento.** A lição só nasce de "ferramenta falhou e depois funcionou" (§4.3), e o uso só conta como sucesso se "nada falhou no mesmo alvo" (§2.1.1). Revisores e debatedores trabalham em modo de leitura e não acionam ferramenta nenhuma. Por isso os auditores nunca aprendem (L1), e tudo o que estava no contexto passa como "usado com sucesso" (L2).
2. **9 dos 10 bots são Claude ou Codex**, porque a Oficina aceita só um bot com cérebro Neo por rodada, e ele sintetiza (§2). A lição pelo traço e o `memory_feedback` pelo código do Neo só alcançam esse bot.
3. **O que o Daniel diz à sala vira N memórias privadas.** A visibilidade padrão é `direta`, então o bot nem lembra disso na sala onde aprendeu (G3).
4. **A decisão é o produto da sala, mas o plano a trata como exceção rara** (§2.4). Uma sessão de planejamento inundaria a fila (G2).
5. **No orçamento de 80 KB, a memória é a primeira coisa cortada.** Com 7 ou 8 pareceres por rodada, o histórico ocupa quase tudo (P1).
6. **Falta idempotência nas escritas.** Retentativas, reprocessamento e turnos em paralelo contam a mesma evidência duas vezes e verificam uma lição numa rodada só (I1, I2, C6).

São 19 emendas (§5). Seis mudam o conceito e precisam da sua decisão (§7). As demais endurecem a implementação.

## 1. Cenário

### 1.1 O que a sala planeja

A correção de `fai_20261211_tucp`: cancelar uma tarefa no navegador do servidor encerra o job no Core, mas a automação remota continua. No caso registrado, o `record_delivery_item` rodou 11 s depois do cancelamento, e o navegador fechou 61 s depois. A falha cobre os três eixos dos auditores:
- **idempotência:** cancelar duas vezes, cancelar depois do fim, POST reenviado;
- **concorrência:** cancelamento contra um item sendo gravado;
- **desempenho:** vigiar a desconexão sem um polling caro.

Ela também traz uma regra de negócio: o que conta como entregue num job cancelado.

### 1.2 Os bots

| # | Bot | Papel | Cérebro | O que lembra (privada) | O que lê do coletivo | Sinal de acerto ou erro |
|---|---|---|---|---|---|---|
| 1 | Proponente A | propõe o desenho | Claude | o estilo de proposta que o Daniel aceita ("sempre com reversão") | decisões e gotchas da área | proposta aceita ou recusada |
| 2 | Proponente B | contraproposta e ataque à de A | Codex (outro modelo, para não concordarem só por serem iguais) | idem | idem | idem |
| 3 | Guardião | objetivo, conceitos, regras de negócio e aceite; aponta desvio de escopo | Claude | conceitos que o Daniel já corrigiu | `rule` e `decision` do domínio, completas | veto aceito ou recusado |
| 4 | Idempotência | retentativa, duplicidade, reprocessamento | Claude | competência: padrões que já acertou e falsos positivos | gotchas da área | veredito de cada achado |
| 5 | Concorrência | corrida, ordem, trava, transação | Codex | idem | idem | idem |
| 6 | Desempenho | latência, fan-out, custo, carga | Claude | idem | idem | veredito e medição no diário |
| **Sugeridos** | | | | | | |
| 7 | Arqueólogo | busca no Zion falhas, decisões e tentativas anteriores e aplica a "classe do defeito" | Claude (lê pelo MCP) | — | falhas, decisões e sessões | achado citado e aceito |
| 8 | Testes e régua | aceite mensurável, prompt de teste, o que o E2E não mede | Codex | o formato de aceite que o Daniel aprova | procedures de E2E | aceite aprovado |
| 9 | Operação | local = prod, migração, sombra, reversão, constantes no `neo.toml` | Claude | — | gotchas de deploy | — |
| 10 | Relator | sintetiza cada rodada, mantém a ata e as pendências, escreve o plano | **Neo** (é o único Neo da rodada e sintetiza) | o formato de ata que o Daniel prefere | planos | ata aprovada |
| 11 | Segurança (sob demanda) | injeção, dado pessoal, segredo | Claude | — | — | — |

O guardião não decide nada sozinho. Ele aconselha, e quem decide é o Daniel ("decisão em código, não no LLM").

### 1.3 Roteiro

O roteiro também serve de cenário de sala para a régua da F0 (E19).

| Rodada | Mensagem do Daniel (resumida) | Quem responde |
|---|---|---|
| R0 | Cria a sala no domínio `neo`, com o repo `neo`. Escreve as instruções, fixa `fai_20261211_tucp` e cria a nota "prazo: 21/12". | — |
| R1 | "@proponente-a @proponente-b, proponham o conserto do cancelamento." | A e B; o Relator sintetiza |
| R2 | "Guardião e auditores, revisem as duas propostas." | 3 a 9 (7 pareceres); o Relator sintetiza |
| R3 | "Fica a B, com a chave por tarefa que a Concorrência sugeriu. Desempenho: o polling de 2 s está ok, foi falso positivo. Guardião: entregue é o item com recibo, não o item tentado." | A e B ajustam; o Relator sintetiza |
| R4 | "Relator, consolide o plano." | Relator; o Daniel aprova |
| +1 dia | A implementação roda numa tarefa do Claude. | — |
| +7 dias | Outra sala de planejamento, outra correção, os mesmos auditores. | — |

## 2. Como a Oficina roda isso hoje (o que o plano herda)

1. **Uma rodada é uma mensagem do Daniel.** Cada bot vira um `panel_answer` em paralelo, com o mesmo histórico. Ninguém vê o parecer do outro na mesma rodada. A última mensagem é a síntese do bot Neo ([panel.py](../core/crew/panel.py), `submit` e `advance`). Um bot não fala com outro sozinho: só existe o repasse que o Daniel pede ([chat.py](../core/crew/chat.py)).
2. **Só um bot com cérebro Neo por rodada, e ele não dá parecer: ele sintetiza.** "Mencione um bot Neo de cada vez neste chat" ([crew.py:602](../api/routes/crew.py)). Os outros bots são Claude ou Codex.
3. **No máximo 8 pareceres por rodada** (`auto_assign_max_per_root = 8`).
4. **O histórico guarda os 6 últimos turnos**, com 1.200 caracteres por resposta, mais o resumo feito por modelo (`chat_history`, `summarize_chat`). O Claude e o Codex respondem com até 1.500 caracteres ([panel.rs](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/panel.rs)), então o outro lado lê 80% do argumento.
5. **O prompt tem teto de 80 KB.** O bloco de fontes e memórias é o primeiro a ser cortado (`append_context` em [bot_access.py](../core/crew/bot_access.py)).
6. **O Claude e o Codex rodam no Mac**, em modo de leitura, numa cópia do commit. O traço de ferramentas fica na sessão ACP, e o Core só recebe o texto da resposta. Cada parecer abre uma sessão no Zion e a fecha com o checkpoint fixo "Parecer recebido" (`panel.rs:402`).
7. **No Zion**, duplicata é semelhança de título (`duplicate_title_ratio = 85`), e toda gravação passa por um único `store.lock`.
8. **O `/v1/input` do Desktop não alcança a Oficina** (`entrada.rs`). A F0 do plano diz "injetar pelo `/v1/input`", mas essa porta só serve para o chat principal.

**Consequência.** Neste cenário, a máquina mais forte do plano (a lição pelo traço e o `memory_feedback` mandado pelo código do Neo) só alcança o Relator. Os outros nove bots aprendem só com o que o Daniel diz.

## 3. A sessão, rodada a rodada

### R0: montar a sala

- **Instruções da sala:** levam o objetivo. Não são memória, e isso está certo.
- **A carta do guardião** (objetivo, conceitos, regras de negócio e aceite) não tem lugar:
  - a nota é "texto curto" e divide o `room_pins_max` com as fixadas;
  - as instruções são texto livre, sem versão;
  - dentro dos 80 KB, a carta disputa espaço com a memória, que é cortada primeiro (G1, P1).
- **Fixar `fai_20261211_tucp`:** o §3 só fixa memórias do Zion. Fixar uma falha ou um plano não está previsto (G1).
- **Domínio:** esta correção cabe no `neo`. Já o próprio plano de memória mexe no neo-core e no zion-memory-mcp, e numa sala que o planejasse os gotchas do domínio `zion` ficariam de fora, por causa da D4 (D1).

### R1: propostas

- **Leitura.** Cada bot recebe os essenciais, o recall privado e as fixadas. O Claude e o Codex buscam o coletivo pelo MCP de leitura, como o plano prevê.
- **A memória do Proponente A** guarda "o Daniel recusa proposta sem reversão", aprendida em outra sala. Com a visibilidade padrão `direta`, essa memória não chega a esta sala (G3).
- **A síntese do Relator** é um turno dele, com a memória privada dele. O extrator desse turno vê as respostas de A e de B, que geram candidatas "para o Daniel confirmar" (L5).

### R2: revisão (7 pareceres)

- **Tamanho.** Cada turno ocupa o pedido, 7 respostas de 1.200 caracteres e a síntese: cerca de 11 KB. Seis turnos ocupam cerca de 66 KB. Sobram uns 14 KB para as instruções, o resumo, a carta e a memória, e a memória sai primeiro. Com 8 pareceres, cerca de 72 KB vão para o histórico (P1).
- **Fan-out.** Cada um dos 7 bots resolve as fixadas pelo `record_get`, gera o embedding da mesma pergunta e busca no Zion. São 7 vezes o mesmo trabalho por rodada (P2).
- **Uma `provisional` no contexto** (por exemplo, "o `runner_browser` não propaga o cancelamento") gera dois problemas:
  - o Core não sabe se os bots Claude ou Codex a usaram, porque eles buscaram pelo MCP, então ela não recebe feedback e tende a expirar;
  - o Relator a tinha no contexto, e o turno dele "terminou sem falha no mesmo alvo" porque ele não tocou alvo nenhum. Isso conta como sucesso (L2).
- **Os achados:**
  - a Concorrência aponta a corrida entre o `record_delivery_item` e o cancelamento;
  - a Idempotência aponta o cancelamento duplo e o POST reenviado;
  - o Desempenho aponta o polling;
  - o Guardião pergunta o que conta como entregue.

### R3: a decisão do Daniel (onde nasce quase toda a memória)

A mensagem traz três coisas diferentes, e o plano trata as três mal:

| Trecho | O que é | O que o plano faz (§4.3) | O que acontece |
|---|---|---|---|
| "Fica a B, com a chave da Concorrência" | decisão da sala | "mensagem do Daniel, fora disso" → preferência candidata em cada bot | Vira N candidatas, ou nada. O `learn` não aceita `decision`. A decisão fica só na conversa, e depois de 6 turnos só no resumo (G2). |
| "Desempenho: falso positivo" | correção de um bot | "o Daniel corrige o bot" → atualiza uma memória existente | Não há memória a atualizar, porque o falso positivo veio de um raciocínio. Nada é aprendido, e na semana seguinte o bot repete o erro (L1). |
| "Entregue é o item com recibo" | conceito de negócio do projeto | fato ou preferência privada, em cada bot que extrair | Fica em N cópias privadas com visibilidade `direta`, que não voltam a esta sala. O guardião não o recebe como regra (G3, G4). |

E isso custa N extrações (uma por bot) para a mesma mensagem (P6).

### R4: consolidação

- **Escrita do plano.** Escrever o plano `.md` exige escrita, e o chat é só leitura. Isso é uma receita, assunto da orquestração. O plano de memória também não liga o artefato à memória. A aprovação do plano pelo Daniel é o momento natural de gravar as decisões como `owner`, de uma vez (G2).
- **Pendência perdida.** O achado nº 3 da Concorrência ficou sem resposta na R3. Ele existe na resposta da R2 e, seis turnos depois, só no resumo feito por modelo (L4).

### Depois: implementação e semana seguinte

- **A tarefa do Claude** gera um checkpoint, e o jardineiro (F5) destila um gotcha `provisional`. Esse caminho funciona. Já o checkpoint dos pareceres é fixo e não tem o que destilar (L3).
- **Uma semana depois**, os auditores não trazem nenhuma competência, porque nunca tiveram uma lição (L1).
- **Verificação numa rodada só.** Se algo tivesse subido ao Zion, os 7 bots da R2 contariam como "2 sessões ou agentes" e o verificariam numa rodada (C6).
- **Reinício no meio do turno.** O Core reiniciando no meio de um turno é um problema conhecido. Quando acontece, o turno roda de novo, e o feedback e as candidatas contam duas vezes (I1, I2).

## 4. Achados, pela lente de cada bot

### Guardião (objetivo e regra de negócio)

| # | Achado | Onde no plano |
|---|---|---|
| G1 | A carta da entrega não tem lugar. As notas são curtas, as instruções não têm versão e a sala só fixa memórias, não planos, falhas ou arquivos do repo. | §3 |
| G2 | A decisão é o produto de uma sala de planejamento, mas o plano a trata como exceção rara. Não há caminho em lote, nem ligação com o plano `.md` que sai da sala. | §2.4 |
| G3 | O que o Daniel diz à sala inteira vira uma memória privada em cada bot que extrai. A visibilidade padrão `direta` tira a memória justamente da sala onde ela nasceu. | §1.3, §4.3 |
| G4 | Uma preferência de projeto ("solução simples até medir") é tratada como preferência de estilo: fica privada e nunca vai ao coletivo. Também não existe ação manual para levar uma memória privada à sala ou ao domínio. | §1.2, §2.1 |

### Idempotência

| # | Achado | Onde |
|---|---|---|
| I1 | O `memory_learn` e o `memory_feedback` não têm chave de idempotência. Um feedback reenviado conta duas vezes. Um `learn` reenviado depois de timeout vira "reforço" de si mesmo. | §2.1, Z2 |
| I2 | Os contadores são incrementos (`use_count`, contagem das candidatas, `promocao_min_usos`, `inferred_min_occurrences`). Reprocessar a mesma conversa, como o §4.4 prevê, chega a 2 com uma ocorrência só. | §4.1, §2.3 |
| I3 | A extração não tem chave única por (bot, turno). Um job que roda de novo devolve um texto diferente do modelo e escapa do `text_hash`. | §4.3 |
| I4 | A promoção e o "Enviar ao Zion" gravam em dois sistemas sem estado intermediário. Uma queda entre as duas gravações deixa um registro órfão ou duas cópias, que o §3 promete que não existem. Esquecer durante o envio não arquiva o registro coletivo. | §2.3, §3 |

### Concorrência

| # | Achado | Onde |
|---|---|---|
| C1 | "A mais recente vence" é decidido pela ordem em que as extrações terminam, não pela ordem das mensagens. O mesmo bot pode estar em duas salas ao mesmo tempo. | §1.2 |
| C2 | A duplicata é conferida e gravada em passos separados: duas extrações conferem, e as duas inserem. | §4.3 |
| C3 | Esquecer durante uma extração em voo: o extrator leu os tombstones antes do esquecimento e grava de novo. | §4.4 |
| C4 | A edição do Daniel e o `UPDATE` do extrator ao mesmo tempo fazem uma das duas atualizações se perder. | §4.3 |
| C5 | Uma nota ou fixada editada no meio da rodada faz os bots da mesma rodada lerem versões diferentes. | §3 |
| C6 | Na mesma rodada, 7 bots com a mesma `provisional` no contexto mandam sucesso ao mesmo tempo. "2 sessões **ou agentes**" a verifica numa rodada só. | §2.1.1 |

### Desempenho e custo

| # | Achado | Onde |
|---|---|---|
| P1 | O teto de 80 KB corta a memória primeiro. Com 7 ou 8 pareceres por turno, sobram de 8 a 14 KB, e a carta, as fixadas e o recall saem em silêncio. | §4.2 |
| P2 | O trabalho se repete por bot: o `record_get` de cada fixada, o embedding da mesma pergunta e a busca no domínio. Com 8 bots e 10 fixadas, são 80 `record_get` por rodada. | §3, §4.2 |
| P3 | A leitura escreve: `use_count` e `last_used_at` fazem um `UPDATE` por memória, por bot e por turno, e as mesmas linhas disputam a trava entre salas paralelas. | §4.2 |
| P4 | A F0 mede um bot por vez. A RAM e a latência do e5 com 8 recalls simultâneos ficam sem medida. | F0 |
| P5 | O `store.lock` do Zion serializa as gravações. Os `learn` e `feedback` de N bots disputam com os `session_start` e checkpoints de cada parecer. | Z2, Z3 |
| P6 | Extrair por bot multiplica o custo pelo número de bots. O jardineiro gastaria chamadas com checkpoints vazios. | §4.3, Z5 |

### Segurança

| # | Achado | Onde |
|---|---|---|
| S1 | "Arquivo de fora" não está definido. Numa sala de desenvolvimento, ler o repo é a regra. Se o repo conta como fora, o aprendizado automático morre justamente no uso principal. Se não conta, um README ou uma dependência pode injetar instruções. | §4.3, invariante 4 |
| S2 | A duplicata e a contradição dependem de um mecanismo que o servidor não tem. Título parecido com assunto diferente vira reforço falso, que infla a evidência do registro errado. Não há mecanismo que detecte contradição sem modelo, e o §2.1 conta com isso. | §2.1, Z2 |

### Aprendizado (o sinal)

| # | Achado | Onde |
|---|---|---|
| L1 | A lição só nasce de uma ferramenta que falha e depois funciona. Revisores e debatedores nunca aprendem. No Claude e no Codex, o traço fica no Mac, então eles nunca têm lição, nem fora da sala de planejamento. | §1.2, §4.3 |
| L2 | "Usada com sucesso" acaba significando "estava no contexto e nada falhou". Sem ação sobre o alvo, tudo passa como sucesso. | §2.1.1, §2.3 |
| L3 | O checkpoint do parecer é fixo ("Parecer recebido"), então o jardineiro não tem matéria. Ainda abre uma sessão do Zion por parecer: 3 bots em 10 rodadas dão 30 sessões vazias. | Z5, F5 |
| L4 | As pendências abertas só existem no histórico de 6 turnos e no resumo feito por modelo, e um achado sem resposta pode sumir. O caderno do Neo é por sessão, não por sala. | §1.2 (memória de trabalho) |
| L5 | Numa sala de debate, a resposta de outro bot vira candidata "para o Daniel confirmar" a cada turno de cada bot, e a fila inunda. O plano também não diz se essa candidata sobe por contagem. Se subir, um bot que repete o argumento em duas rodadas o planta na memória do outro. | §4.3 |

### Escopo

| # | Achado | Onde |
|---|---|---|
| D1 | Uma sala usa um domínio só (D4). Um planejamento que cruza projetos, como este plano (neo-core e zion-memory-mcp), perde os gotchas do outro domínio. | D4, invariante 7 |

## 5. Emendas propostas

**Conceito** = muda uma decisão do plano e precisa do Daniel (§7). **Endurecer** = detalhe de implementação que entra no plano sem mudar o desenho.

| # | Emenda | Tipo | Resolve | Muda | Fase |
|---|---|---|---|---|---|
| E1 | **O endereçamento decide o destino, em código.** A mensagem do Daniel à sala inteira é extraída uma vez só. Fato, conceito ou preferência de projeto vira uma **nota proposta da sala**, que o Daniel aceita com um clique. A mensagem dirigida a um bot (@menção, conversa direta, correção da resposta dele) vira memória privada desse bot. A visibilidade padrão é a sala de origem. | Conceito | G3, G4, P6 | §1.3, §4.3 | F3 |
| E2 | Ação "Compartilhar" em qualquer memória privada: com a sala (vira nota) ou com o domínio (`curate`, `owner`). | Endurecer | G4 | §3, §4 | F2, F4 |
| E3 | **Carta da sala.** A sala também fixa planos e falhas do Zion e arquivos do repo (com hash), e uma fixada pode ser marcada como carta. A carta tem orçamento reservado, nunca é cortada, e a tela mostra quando ela muda. | Conceito | G1 | §3 | F1 |
| E4 | **As decisões da deliberação vivem no artefato** (plano `.md` com `plan_save`). "Aprovar decisões da sala" (`curate`) grava todas de uma vez como `owner`, cada uma com o link da rodada. A fila de exceções do §2.4 fica só para decisões que nascem fora de uma deliberação. | Conceito | G2 | §2.4 | F4 |
| E5 | **Veredito do achado como segunda fonte de lição.** O parecer de revisão traz achados num bloco estruturado (`padrão`, `alvo`, severidade), definido no AGENT.md e validado em código. O Daniel marca ✔ ou ✘ na tela. Um ✘ repetido no mesmo `padrão`, em rodadas distintas, vira a lição "não apontar X quando Y". Um ✔ ligado a uma falha corrigida reforça. Não depende do traço, então vale para Claude, Codex e Neo. | Conceito | L1 | §1.2, §4.3 | F3 |
| E6 | **Sucesso só conta no mesmo alvo.** A memória ganha `alvo` (ferramenta e recurso normalizado). O feedback só conta se o turno agiu nesse alvo; sem ação, ele é neutro. Vai um feedback por registro e por turno raiz. A prova conta sessões ou dias distintos, nunca bots da mesma rodada. Memória sem alvo só verifica pelo 👍 do Daniel ou por uma falha corrigida ligada a ela. | Conceito | L2, C6 | §2.1.1, Z3 | F4 |
| E7 | Chaves de idempotência: `memory_learn(idempotency_key)` e `memory_feedback` único por (registro, turno), as duas no servidor. O reforço conta evidências distintas. Candidatas, usos e promoção contam evidência com `DISTINCT`. A extração é única por (bot, mensagem) e tem estado. | Endurecer | I1–I3 | §2.1, §4.1, Z2 | F2–F4 |
| E8 | Outbox para escrita em dois sistemas: `crew_memory_promotion` e "Enviar ao Zion" passam por `pendente → enviado → ligado` ou `recusado`, e a chave é o id da tentativa. Esquecer durante `pendente` ou `enviado` marca o cancelamento, e o reconciliador arquiva depois de ligar. | Endurecer | I4 | §2.3, §3, §4.1 | F4 |
| E9 | Trava por bot (`pg_advisory_xact_lock` do `bot_id`) no `apply`. O tombstone e a duplicata são conferidos na mesma transação. Índice único parcial em `(user_id, bot_id, text_hash) WHERE status = 'active'`. `observed_at` (a hora da mensagem de origem) decide "a mais recente vence". A coluna `version` garante que a edição do Daniel sempre vence a do extrator. Esquecer pega a mesma trava. | Endurecer | C1–C4 | §4.1, §4.3, §4.4 | F2 |
| E10 | Retrato da rodada: as notas, as fixadas e a carta são resolvidas uma vez por rodada e gravadas na `approval`, como já se faz com `identities` e `bot_models`. Todos os bots da rodada leem esse retrato, com um `record_get` por fixada e um embedding da pergunta. | Endurecer | C5, P2 | §3, §4.2 | F1, F2 |
| E11 | Orçamento por camada (`[crew_memory] orcamento_*`, em bytes). O histórico é cortado antes da memória, e a carta nunca. Cada corte vai ao diário (`memoria_cortada`). | Endurecer | P1 | §4.2 | F1 |
| E12 | A leitura não faz `UPDATE`: o uso entra como `INSERT` em `crew_bot_memory_event`, e a contagem é derivada. O feedback ao Zion vai em lote, uma vez por rodada. | Endurecer | P3, P5 | §4.2, Z2 | F2, F4 |
| E13 | Origem pelo caminho, decidida em código. Arquivo rastreado pelo git no repo da sala é interno. Arquivo ignorado ou vendorizado (lista no `neo.toml`), download, web e e-mail são externos. | Endurecer | S1 | §4.3, invariante 4 | F3 |
| E14 | Duplicata e contradição pelo alvo, sem modelo. O reforço exige o mesmo `alvo` e título semelhante. A contradição é o mesmo `alvo` com feedback de falha posterior. Título parecido com alvo diferente vira registro novo. | Endurecer | S2 | §2.1, Z2 | F4 |
| E15 | O parecer do painel não abre sessão no Zion (no máximo uma por sala e por dia), e o jardineiro ignora checkpoint sem conteúdo. | Endurecer | L3, P5, P6 | Z5, crew-host | F5 |
| E16 | **Pendências da sala:** os achados ganham estado (aberto, respondido, aceito, recusado) numa tabela da sala, fora do resumo. As abertas entram sempre no prompt do guardião e do relator. | Conceito (fronteira com a orquestração) | L4 | novo §3.x ou `pln_20261214_3ana` | F1 |
| E17 | Numa sala, a resposta de outro bot não gera candidata e nunca sobe por contagem. Ela só vira memória com o endosso do Daniel (✔ no achado, aprovação de decisão). | Endurecer | L5 | §4.3 | F3 |
| E18 | **Domínios de consulta.** A sala lê os domínios extras listados, só para leitura, e aprende só no próprio. O invariante 7 passa a dizer: "grava só no próprio domínio e lê só os domínios listados". | Conceito | D1 | D4, invariante 7 | F1 |
| E19 | A régua ganha uma sala. A F0 recebe 3 ou 4 cenários com o roteiro do §1.3, injetados pela API da Oficina (o `/v1/input` não chega lá). As métricas: memórias duplicadas entre bots, bytes de memória cortados, p95 da rodada, extrações por mensagem, feedbacks por registro por rodada, candidatas por rodada e vazamento entre bots. | Endurecer | P4 | F0 | F0 |

## 6. Fora do plano de memória, mas apareceu no teste

Esses pontos são da orquestração (`pln_20261214_3ana`) e do pipeline do Neo na Oficina (`pln_20261215_23ws`). O plano de memória não deve contar com eles.

- **Debate de verdade precisa de rodadas sem o Daniel digitar cada uma** (por exemplo, A → B → A até convergir ou até um teto). Hoje os pareceres são paralelos e cegos.
- **Só um bot Neo por rodada, e ele sintetiza.** Um guardião e um auditor com cérebro Neo não respondem na mesma rodada.
- **No máximo 8 pareceres por rodada.** Uma sala de 10 bots precisa de rodadas por subconjunto.
- **A resposta tem 1.500 caracteres e o histórico guarda 1.200.** O outro debatedor lê o argumento cortado.
- **O Relator não escreve no chat** (modo leitura). Escrever o plano é uma receita com aprovação.

## 7. Decisões para o Daniel

1. **E1: o endereçamento decide o destino.** Muda a regra "tudo nasce privado": o que você diz à sala vira nota proposta da sala, não memória de cada bot. **Recomendo**, porque é o que tira a duplicação e faz o guardião receber o conceito.
2. **E4: decisões no artefato, aprovadas em lote.** A fila de exceções volta a ser rara. **Recomendo.**
3. **E5: veredito do achado como fonte de lição.** É o único caminho para auditores e bots Claude ou Codex aprenderem. Custa um ✔/✘ por achado na tela. **Recomendo.** Sem ele, a competência fica teórica.
4. **E6: sucesso só no mesmo alvo.** Fica mais difícil verificar uma memória sozinho, mas a verificação passa a valer alguma coisa. **Recomendo.** A alternativa é aceitar que, numa sala de leitura, toda `provisional` vira `verified` em uma rodada.
5. **E18: domínios de consulta.** Revê a D4 para leitura. **Recomendo** só leitura, com a gravação continuando presa ao domínio da sala.
6. **E3 e E16: carta e pendências.** Decidir se entram neste plano ou no da orquestração. **Recomendo** a carta aqui (é memória fixada) e as pendências na orquestração (é estado da deliberação), com a memória só lendo as abertas.

As emendas de endurecer (E2, E7 a E15, E17 e E19) entram no plano nas fases indicadas, sem decisão nova.
