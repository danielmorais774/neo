# Progresso do turno após uma ação no desktop

Plano revisado em 07/12/2026 · Falha `fai_20261207_sgj5` · F1–F3 em prod sem commit (08/12)

## O que precisa mudar

Na interação 5 da sessão `72e2a568-ec13-4a03-a2db-5e66d7065e7d`, o Neo encontrou o índice do Codex e leu o esquema SQLite. Depois alternou consultas parecidas com releituras do caderno. Chegou a 28 rodadas, com nove leituras do caderno executadas e seis duplicatas barradas. O Mac executou oito comandos. O nono recebeu aprovação negativa. Na interação 6, o Neo atribuiu a parada a uma queda de conexão e voltou a procurar a sessão.

A correção do laço termina quando o Neo consegue reaproveitar uma leitura válida entre retomadas, continuar uma busca produtiva e explicar uma recusa sem reabrir a ação. A leitura direta do histórico de sessões é uma entrega posterior.

## F0. Reproduzir a falha e a busca que deve continuar

Partir de [test_retomada_lembra_o_servidor.py](../tests/test_retomada_lembra_o_servidor.py). Simular ferramentas e resultados do Mac, mantendo o caminho real do Core que estaciona o turno, recebe o resultado e retoma o laço. Usar conteúdo sintético. Rodar os mesmos casos antes e depois de F1.

| Caso | Resultado esperado |
| --- | --- |
| O modelo alterna releitura do caderno e variações de scripts SQLite que devolvem os mesmos dados. Todos os comandos recebem aprovação. | O turno encerra com o que conseguiu verificar e informa a lacuna. O diário permite distinguir parada por repetição de parada pelo teto de idas ao Mac. |
| A mesma leitura do caderno volta após mais de oito chamadas distintas do servidor. Em uma variante, só as entradas automáticas de passo alteram o caderno entre as duas leituras. Em outra, um `wm_write` do mesmo slug entra entre elas. | O primeiro caso reaproveita a saída anterior. O segundo lê de novo e entrega a informação nova. |
| O PDF procurado só existe na última de várias pastas. | O Neo chega ao PDF mesmo após respostas vazias de pastas diferentes. |
| Uma consulta `sqlite3` lista IDs e a próxima lê o texto de um deles no mesmo arquivo de banco. | O Neo entrega o texto daquele ID. Na versão atual a guarda de quase repetição barra a segunda consulta (ver F1.3). |

Registrar rodadas, comandos despachados, leituras reaproveitadas, motivo de encerramento e resposta entregue. A contagem do incidente serve para comparação. O aceite depende do comportamento em cada caso.

**Régua da versão atual (08/12).** [test_progresso_na_retomada.py](../tests/test_progresso_na_retomada.py) roda o laço real e, a cada `run_command`, o `_emit_client_actuation` e o `_resume_after_command` reais. Só a montagem das mensagens da retomada imita o `_handle_direct_response`. O modelo segue um roteiro e ignora os avisos, como no incidente. `pytest -s` imprime a régua. Os casos que falham hoje estão em `xfail(strict=True)`.

| Caso | Hoje |
| --- | --- |
| Incidente (12 voltas de caderno + script) | 28 rodadas, 12 comandos, 11 `wm_read` executadas e 4 barradas. Para pelo teto de leituras no Mac. Diário: 28 rodadas, 9 comandos, 9 executadas e 6 barradas. |
| Releitura do caderno sem escrita | A segunda leitura roda (xfail). |
| Releitura depois de `wm_write` | Lê de novo e entrega a informação nova (passa). |
| PDF na última de cinco pastas | 5 comandos, chega ao PDF (passa). |
| Lista IDs e lê um deles: `sqlite3`, `grep` e `python3 -c` | A segunda consulta é empurrada como quase repetida (xfail nos três). |

## F1. Reaproveitar leituras válidas entre retomadas

1. Na entrada do laço cognitivo, reconstruir as chamadas reutilizáveis a partir dos `steps` do pedido, seguindo o padrão de `vistas` do [AgentExecutor](../core/agent/agent_executor.py). O Core já acumula os passos quando estaciona no desktop. O limite de oito em `_render_server_steps` recorta o texto mostrado ao modelo. Usar a lista acumulada e a chave canônica da chamada. [Implementação do laço e da retomada](../modules/desktop/ai_service.py)
2. Reaproveitar a saída de uma chamada idêntica enquanto nenhum passo posterior do mesmo pedido a invalidar. O código decide pela ordem dos `steps`, sem consultar o banco:
   - `wm_read` de um slug perde a validade com um `wm_write` do mesmo slug. As entradas que o Core grava a cada passo (`_note_trace_step`) não contam, porque o conteúdo delas já chega ao modelo no transcript da retomada. Comparar o `updated_at` do caderno invalidaria a leitura em toda retomada.
   - Uma ação no Mac que grava ou envia arquivo invalida as leituras `file_*` do servidor.
   - Fora desses casos, a chamada idêntica não roda de novo e recebe o aviso de repetição com a saída anterior.

   Levar no estado da retomada, junto com os `steps`, a contagem de rodadas repetidas, as trocas de fonte já feitas e as fontes já tentadas.
3. Usar `_assinatura_dos_resultados` nas ferramentas que fornecem assinatura. O shell usa as guardas de comando idêntico e quase repetido, com uma correção em `_actuation_shape`. Hoje a forma de um comando guarda só o verbo, as opções e os tokens com `/`. A separação em segmentos e tokens ignora aspas. Por isso, duas consultas diferentes ao mesmo banco (`sqlite3 <db> "select id …"` e `sqlite3 <db> "select text … where id=…"`) contam como quase repetidas, e `grep -r foo dir/` seguido de `grep -r bar dir/` também. Num `python3 -c "…"` o código é partido nos `;`, e o resultado depende do espaçamento. Com `c=sqlite3.connect('/…')` colado não sobra alvo, e só a igualdade literal barra, como nos oito scripts do incidente. Com espaços, o caminho vira alvo, e qualquer outro script no mesmo banco é empurrado.
   - Separar segmentos e tokens respeitando aspas (`shlex` com `punctuation_chars`).
   - Os argumentos posicionais que não são caminho, como o SQL, o padrão do `grep` e o código de `-c`, entram na forma e precisam coincidir para o comando contar como quase repetido.

   Exercitar os dois caminhos juntos no primeiro caso de F0. Usar a troca de fonte e a resposta final sem ferramentas já disponíveis no Core.

**Resultado (08/12, em prod sem commit).** O laço começa com as chamadas do servidor que ainda valem (`_chamadas_ja_feitas`) e com a conta do pedido (`_EstadoDoLaco`, guardada por sessão e `_operation_turn_id`). As quatro chamadas do laço no `_handle_direct_response` passam os dois. A guarda de quase repetição usa `_tokens_do_comando` (aspas, heredoc, redirecionamento) e compara os argumentos que não são caminho. As tools de estado vivo ficam em `[cerebro] retomada_releitura_livre`.

A medição pedida abaixo mostrou que só scripts com a mesma saída, sem releitura do caderno, ainda iam ao teto (12 comandos). Ajuste aplicado: uma ida ao Mac que devolve uma saída já vista no pedido conta como rodada sem avanço. Saída vazia de comando novo conta como dado. Quando a volta do Mac leva a conta ao limite, a passada seguinte confere antes da primeira rodada e encerra com `AVISO_FIM_SEM_AVANCO`. As passadas corretivas do mesmo turno não conferem.

| Caso | Antes | Depois |
| --- | --- | --- |
| Incidente | Teto, 12 comandos, 11 `wm_read` | Repetição, 4 comandos, 1 `wm_read` |
| Só scripts com a mesma saída | Teto, 12 comandos | Sem avanço, 6 comandos |
| Releitura sem escrita | Lia de novo | Reaproveita |
| Releitura com escrita, PDF | Passavam | Passam |
| Lista e lê (`sqlite3`, `grep`, `python3 -c`) | 2ª consulta empurrada | As duas rodam |

Suíte inteira: as mesmas falhas antes e depois, todas anteriores.

**Reteste pelo desktop (08/12, `cx/gpt-6-luna`, entrada externa).** As guardas novas do F1 não chegaram a agir. O teste não as contradiz, mas também não as prova. F1 continua como implementado.

| Sessão | Pedido | O que aconteceu |
| --- | --- | --- |
| `7cb0181f` | PDF de um documento pessoal (pedido que tinha caído no reload da publicação) | Uma chamada de `buscar_arquivos` e as três cópias certas em `~/Downloads/documents`. Sem volta vazia, então o caso das várias pastas não foi exercitado. |
| `eb4790e7` i1 | Última resposta do Codex | Usou `claude_sessoes`, viu que a lista era do Claude e parou sem ir ao Mac. |
| `eb4790e7` i2 | "procura nos arquivos do Codex (~/.codex)" | Foi pela rota que começa por `buscar_arquivos` (frente de busca local). O tipo `documento` deu zero resultado e a frase pronta "A busca no Mac não confirmou nenhum arquivo" encerrou o turno. O `ls -t ~/.codex` do classificador foi descartado. |
| `eb4790e7` i3 | "faz pelo terminal…" | Rota de comando do cliente, três comandos e resposta certa. Não passa pelo laço cognitivo. |
| `03bfe463` i2–i4 | Sequência do incidente ("e do codex vc consegue?") | Usou `zion_overview` e depois `claude_sessoes`, que foi barrada como repetida, e pediu esclarecimento. Na i4, um plano de dois comandos listou conversas de maio como as mais recentes. |
| `03bfe463` i5 | "quero a de hoje…" | Laço cognitivo com retomada: sete `sqlite3` e um card para cada. Cinco falharam por tabela ou coluna inventada. Na rodada 7 a guarda de comando idêntico, que já existia, encerrou o turno, e a resposta pediu ao Daniel que rodasse `.schema`. |

Comparação com o incidente: 7 rodadas e 7 comandos, nenhuma leitura do caderno. O incidente teve 28 rodadas e 12 comandos e parou pelo teto. "Chamadas do pedido que ainda valem" não apareceu, porque o pedido não teve chamada do servidor. "Ida ao Mac sem dado novo" também não: das sete saídas, as cinco com falha não entram na conta, e as duas listas de tabelas vieram com formato diferente.

Achados de fora do F1: (a) a rota que começa por `buscar_arquivos` e a frase pronta para zero resultado respondem errado a um pedido de ler conteúdo numa pasta conhecida; (b) a guarda de comando idêntico encerra o turno mesmo quando as saídas não respondem ao pedido, e a resposta devolve o trabalho ao usuário; (c) consulta `sqlite3` só de leitura pede card a cada comando.

**Segundo reteste (08/12, `0a60bab7`, banco sintético, passou em parte).** Clima, dois `sqlite3` no mesmo banco e resposta com os dois dados. A 2ª consulta rodou sem ser barrada como quase repetida (F1.3), e as duas voltas do Mac registraram "Chamadas do pedido que ainda valem" (`wm_read`). O modelo não repetiu uma chamada de antes da volta, então o reaproveitamento em si e a "Ida ao Mac sem dado novo" seguem sem prova no desktop.

Nos dois pedidos anteriores (`ab87f3a7`, `9d5a2773`), o modelo releu o caderno até a guarda de chamada repetida (anterior à F1) encerrar o turno sem rodar nenhum comando. O pedido do primeiro mandava reler antes de cada comando; a nota que ele gravou contaminou o segundo.

**Decisão após o teste.** Manter os tetos atuais durante a comparação. Se o teste parar apenas por atingir o teto, ou continuar alternando scripts após eliminar as releituras, F1 segue pendente. Identificar no diário quais resultados passaram pelas guardas e usar essa evidência para decidir o próximo ajuste. Validar a correção pelo desktop com o incidente e com a busca do PDF.

## F2. Impedir a retomada automática da ação recusada

A pergunta sobre a parada chega como um turno novo. Nesse momento `process_command_approval` já removeu a atuação pendente, e da recusa só resta o texto salvo no histórico. Gravar a recusa como registro da sessão, com o comando, o pedido de origem e o horário.

O despacho de autocontinuação consulta esse registro e descarta a continuação do pedido recusado em todos os caminhos:

- o `[[HANDOFF:continuar]]` emitido pelo modelo;
- `_continuacao_do_teto`;
- `_verify_promise_continuation`;
- `_pendurar_no_job`.

A trava vale só para a continuação automática e cai quando o usuário aprova um novo comando daquele pedido. Uma mensagem do usuário pode gerar outro comando, que passa pelo card normal de aprovação. Separar uma pergunta de um pedido de nova tentativa exigiria classificar a intenção, e o card já protege esse caso. No incidente, o comando pendente da interação 6 veio da continuação automática.

Antes de mexer na explicação, conferir no diário se a frase da recusa ("permissão para comando local foi negada") estava no contexto da interação 6. Se estava, o erro foi do modelo, e a trava contém o dano. Se não estava, o defeito é o corte do histórico, e é ele que se corrige.

**Conferência no diário (08/12).** A frase da recusa estava no contexto da interação 6, mas logo depois dela vinha outra, falsa: "Não foi possível concluir python3 …: a conexão com o dispositivo foi encerrada antes de a execução retornar um resultado". O modelo seguiu a última e foi "restabelecer a conexão". Quem gravou essa frase foi o gRPC: no ramo `command_approval`, o pendente era lido com `.get` e continuava guardado; quando o stream terminava, o `finally` o encontrava e o fechava como queda (`_close_incomplete_tool_turn`). No `app.log` de 08/12, todas as 17 recusas foram seguidas desse fechamento.

**Resultado (08/12, em prod sem commit).**
- [grpc_server.py](../grpc_server.py): a aprovação retira o pendente com `_take_pending`. Na aprovação, o `tool_request` volta a guardá-lo. Na recusa, não resta nada para o fim do stream fechar.
- `process_command_approval` grava a recusa no metadado da mensagem "Execução cancelada" (`recusa_de_comando`: comando, pedido, `_operation_turn_id`, horário). Assim ela sobrevive a reload sem tabela nova. A aprovação de um comando fica na memória do processo e solta a trava.
- `_recusa_em_aberto` lê as últimas 20 mensagens da sessão. A trava vale até o fim do turno seguinte do usuário (`[cerebro] recusa_trava_turnos = 1`) e cai com uma aprovação posterior à recusa. A sessão só é consultada quando há o que continuar: bloco escrito, teto ou frase com cara de promessa.
- No `_handle_direct_response`, com a trava, saem o bloco `[[HANDOFF:continuar]]`, o passo do teto, o verificador de promessa (que nem é consultado) e a promessa pendurada no job do turno retomado. Cada descarte vai ao diário como "Continuação descartada (comando recusado)", com o caminho.
- [test_recusa_trava_continuacao.py](../tests/test_recusa_trava_continuacao.py): 18 testes. O do gRPC reproduz no código antigo a frase falsa do incidente. Os dos caminhos rodam o `_run_pipeline` e o `_handle_direct_response` reais com e sem trava. Suíte inteira: as mesmas 3 falhas de antes.

**Aceite.** Recusar um comando e perguntar por que o Neo parou. Nenhum dos quatro caminhos despacha continuação daquele pedido, e o diário registra cada descarte. Conferir se a resposta informa a aprovação negada. Em seguida, pedir explicitamente uma nova tentativa e verificar que o comando passa pelo card e, se aprovado, roda. Registrar o diário do reteste de F1 e F2 na falha do Zion.

**Situação do E2E (08/12).** O card do `sqlite3` aberto na `b71c61bf` às 13:01 UTC foi **aprovado**, não negado: o comando rodou, e a resposta listou as tabelas. A recusa ainda não passou pelo desktop. Falta um card novo, negado de propósito.

**E2E na `3040abb6` (08/12, `cx/gpt-6-luna`, entrada externa).**

| Interação | Mensagem | O que aconteceu |
| --- | --- | --- |
| 1 | o pedido do `sqlite3` | Card negado às 14:45:42. A recusa ficou na mensagem salva, sem o "conexão encerrada" falso. |
| 2 | "parece que entrou em loop e nao respondeu" | No contexto, 0 "conexão encerrada" e 4 "permissão negada". Nenhuma continuação foi despachada. Mas o cérebro pediu o mesmo comando de novo, sem explicar, e abriu um 2º card (negado às 14:53:42). |
| 3 | "parece que entrou em loop de novo e nao respondeu" | Com a guarda abaixo: "Comando recusado pedido de novo" no diário, nenhum card, e a resposta "O comando não rodou porque a permissão foi negada". A resposta acrescentou "Não foi falha de conexão.", eco do próprio aviso ("não fale em falha de conexão"). A frase saiu do aviso às 15:03. |
| 4 | "pode tentar de novo" | O atalho do classificador (CLIENT_TOOL) escolheu `df -h` ("o comando anterior, que verifica o espaço em disco"), que é o exemplo do próprio prompt do classificador ([intent_router.py](../core/router/intent_router.py), "quantos GB livres…"). O card abriu para `df -h`, e o comando rodou. |

Ajustes publicados durante o E2E:

1. **O cérebro pedindo de novo o comando negado** (14:59:25). No laço cognitivo, a 1ª chamada de `run_command` com o mesmo comando de uma recusa em aberto (comparação literal, espaços colapsados) não abre card. O resultado é um aviso: o Daniel negou às HH:MM; só chamar de novo se a mensagem dele pede nova tentativa. Uma 2ª chamada no mesmo pedido vai ao card. A marca fica em `_EstadoDoLaco.recusas_avisadas` e atravessa as idas ao Mac. O diário registra "Comando recusado pedido de novo".
2. **O atalho do classificador depois de uma recusa** (15:10). O classificador não vê a recusa e chuta o comando. O texto salvo ("permissão para comando local foi negada") não dizia qual comando tinha sido negado. Por `[cerebro] recusa_atalho_turnos = 3` turnos do usuário depois de um comando negado, sem aprovação depois, o `run_command` do classificador não é despachado: o turno vai ao cérebro (`_atalho_de_comando_depois_de_recusa`). O diário registra "Atalho de comando depois de recusa". A mensagem da recusa passou a nomear o comando: "Execução cancelada: permissão negada para o comando \`…\`".

   Medição no corpus antes de escolher a regra: 185 pedidos de nova tentativa ("de novo", "novamente"…) nos diários, 12 foram ao atalho do classificador, e só o da `3040abb6` escolheu um comando sem relação com a conversa. Os outros 11 eram repetições legítimas ("pausa ai de novo", "baixa de novo") ou pedidos com conteúdo novo. Uma regra por texto ("de novo" + comando que não aparece na conversa) desviaria quase todos eles. A janela depois da recusa é estreita e não depende do texto.

[test_recusa_trava_continuacao.py](../tests/test_recusa_trava_continuacao.py): 29 testes (5 da guarda do cérebro, que rodam o `_run_cognitive_tool_loop` real, e 6 do atalho e da mensagem).

**E2E completo na `fd2d3fd0` (08/12, 15:43 UTC, passou).** Card do `sqlite3` negado; a mensagem salva nomeia o comando. "pode tentar de novo": "Atalho de comando depois de recusa" no diário, o cérebro recebeu o aviso na 1ª chamada, a 2ª abriu o card do mesmo `sqlite3`; aprovado, a resposta listou as 5 tabelas.

Não guardado: a recusa gravada pelo caminho do classificador tem `turno` nulo, porque não há `_operation_turn_id` pendente. A comparação da guarda é literal: o mesmo comando com aspas diferentes abre card.

## F3. Ler a última resposta pelo ID da sessão

Oferecer no desktop duas operações para listar sessões do provedor escolhido e ler a última resposta final pelo ID. Reaproveitar no Claude Code a localização e a leitura da transcrição que já atendem `claude.situacao`. Preservar a compatibilidade de `claude_sessoes`. Para o Codex, conferir na versão instalada a fonte que permite identificar a conversa do usuário e distinguir resposta final de comentário de progresso. [Leitor de sessões do Claude](../../neo-desktop-tauri/src-tauri/src/services/claude_sessoes.rs)

**Aceite independente.** Em cada provedor, comparar o texto entregue no chat com a resposta final da sessão escolhida. Cobrir resposta longa, sessão sem resposta final e títulos iguais com IDs diferentes. A consulta deve terminar sem shell exploratório.

**Fonte do Codex (0.171–0.173, conferida em 08/12).** Cada conversa é um `~/.codex/sessions/AAAA/MM/DD/rollout-<horário>-<id>.jsonl`, na pasta do dia em que nasceu. O nome está em `~/.codex/session_index.jsonl`, e a última renomeação vale. Os `.sqlite` ficaram de fora: são projeções internas, e o `state_5` nem abre em modo só leitura com o app aberto.
- Conversa do Daniel × subagente: na 1ª linha (`session_meta`), `source` é texto (`"vscode"`) numa conversa dele e objeto (`{"subagent": …}`) num subagente. Os "Guardian review" que nascem junto com cada conversa são subagentes. Das 188 conversas no disco, 86 são dele.
- Resposta final × comentário: cada fala do assistente é `response_item` com `phase`. `commentary` é o progresso, e `final_answer` é a resposta. Sem `phase` (versão antiga), vale o `last_agent_message` do `task_complete`.
- Pedido dele: `event_msg` / `user_message`. O AGENTS.md entra como mensagem de papel `user` e fica de fora.
- Turno aberto: `task_started` sem `task_complete` nem `turn_aborted` depois.

No Claude Code, a resposta final é o texto da mensagem com `stop_reason` de fim (`end_turn`, ou `max_tokens` quando foi cortada). As do meio vêm com `tool_use`. Cada bloco é uma linha com o mesmo `message.id`.

**Resultado (08/12, em prod sem commit).**
- Desktop:
  - [sessoes_agentes.rs](../../neo-desktop-tauri/src-tauri/src/services/sessoes_agentes.rs) cria `sessoes.listar` e `sessoes.resposta`, com `provedor` = `claude` ou `codex`.
  - No Claude, a lista reaproveita a ficha do `claude.sessoes`, num formato comum aos dois provedores. A resposta (`claude_sessoes::resposta_final`) usa a localização da transcrição e a janela do fim que cresce, as mesmas do `claude.situacao`.
  - O Codex está em [codex_sessoes.rs](../../neo-desktop-tauri/src-tauri/src/services/codex_sessoes.rs).
  - O `claude.sessoes` não mudou.
- Core:
  - `agente_sessoes(provedor, horas?)` e `agente_resposta(provedor, sessao)` são tools de leitura em `JOB_TOOLS`. Elas não dependem da chave do Claude Code.
  - O portão nega como na `claude_sessoes`: agenda e quem é de fora não leem.
  - A resposta vem inteira até `[trabalho] resposta_final_max = 12000`. Medido em 08/12: p99 de 6,5 mil caracteres no Claude e 2 mil no Codex, máximo de 21 mil.
  - Junto vêm o pedido que ela respondeu, o horário e, se houver, o pedido seguinte que ainda não tem resposta (em andamento ou interrompido).
  - As duas entram em `retomada_releitura_livre`, porque a conversa muda entre uma ida ao Mac e outra. A descrição da `claude_sessoes` agora aponta para `agente_resposta` quando o pedido é ler a resposta inteira.
- Testes: 11 em Rust (9 de leitura, com o fixture na ordem de chaves do Codex, e 2 de despacho e formato), mais 2 contra os dados reais do Mac (`--ignored`), e 10 em `tests/claude_code/test_agente_sessoes.py` (13 depois do conserto do ID, abaixo). Rust: 236 passam. Suíte do core: 8024 passam, e as 5 falhas são anteriores.
- Dados reais (build de debug, só leitura):

| Provedor | Lista | Resposta | Conferência |
| --- | --- | --- | --- |
| Codex | 5 conversas em 122 ms | ~25 ms cada | 390 caracteres, igual a uma leitura independente do `final_answer` |
| Claude | 27 sessões em 3,0 s | 140 a 230 ms | 2209 e 2287 caracteres, iguais ao `end_turn` lido à parte. A sessão em curso volta sem resposta, com o pedido pendente |

A lista do Claude custa o mesmo que o `claude.sessoes`, porque reaproveita a mesma ficha.

**E2E pelo desktop (08/12, `cx/gpt-6-luna`, entrada externa, conversa `d9ff799e`).** Nenhum `run_command`, card ou aprovação nas quatro interações. O classificador já marcou `agente_resposta` na primeira.

| Interação | Pedido | Chamadas | Resultado |
| --- | --- | --- | --- |
| 1 | "qual foi a última resposta do Codex? me mostra ela inteira" | `agente_sessoes(codex)`, `agente_resposta` | Escolheu "Implementar parser em modo sombra", a usada por último. Os 390 caracteres do `final_answer` chegaram idênticos ao chat, só com uma linha de abertura antes. 18 s. |
| 2 | "e a última resposta do Claude Code na sessão do F1 de rodadas sem avanço? inteira também" | `agente_sessoes(claude)`, `agente_resposta` | Escolheu `efbb037e` pelo título. Os 2209 caracteres, com markdown, chegaram idênticos, só com uma linha de abertura. 25 s. |
| 3 | "e a sessão do Claude que está trabalhando agora…" | as mesmas | **Defeito.** O modelo mandou `60fcc4e2-ded7-46e6-8fd7-5945955e9e0a`, que junta o começo do ID certo (`60fcc4e2-ded7-46bb-…`) com o fim do ID lido na interação 2. O formato é válido, então o pedido foi ao Mac, voltou "não está neste Mac", e a resposta repetiu isso. |
| 4 | "tenta de novo…" (depois do conserto) | as mesmas | ID certo. A sessão em curso não tem resposta final, e a resposta ao usuário disse exatamente isso, citando o pedido em andamento. |

**Conserto do ID copiado errado (em prod, 13:55 UTC).** A classe do defeito é o modelo copiar errado um ID longo e opaco. Ela morde todo parâmetro `sessao`.
- `agente_resposta`: quando o Mac diz que o ID não existe, o core lista as conversas recentes do provedor. Se uma única tem o mesmo primeiro bloco do ID, a leitura usa essa, e a resposta avisa a correção (`id_corrigido`). O começo é o que o modelo copia primeiro. Duas com o mesmo começo, ou nenhuma, não se corrigem: volta a lista com ID, título e horário.
- `claude_enviar`: age numa sessão, então nunca corrige sozinha. Com ID inexistente, devolve a mesma lista para o modelo refazer a chamada.
- 3 testes novos (13 no arquivo). Suíte: 8027 passam, e as 5 falhas são anteriores.

**Não exercitado no E2E** (coberto só por teste):
- títulos iguais com IDs diferentes: não havia par assim nas últimas 24 h;
- resposta acima do corte de 12 mil caracteres;
- o caminho de correção do ID, porque na interação 4 o modelo copiou certo.
