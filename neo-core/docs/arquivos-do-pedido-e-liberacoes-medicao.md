# F0: medição do plano arquivos do pedido e liberações

Medido em 06/12/2026, em modo só leitura, sobre a sessão `6d398b86-5f26-475c-90f0-f4c2de909e4f` (interação 2 para a entrega; interações 5 a 9 para as liberações). Só ids e contagens: nenhum conteúdo de e-mail, nome de arquivo pessoal ou valor de dado. Plano: [arquivos-do-pedido-e-liberacoes-plan.md](arquivos-do-pedido-e-liberacoes-plan.md).

## Resultado em uma linha

A F0 **corrigiu o diagnóstico**. O laço da interação 2 tinha duas causas empilhadas, e a primeira não estava no plano nem na revisão: na rota `cx/` do 9router, só a primeira mensagem de sistema chegava ao modelo, então a nota `ENTREGUE AGORA`, o bloco "JÁ LEU" e o bloco do file_link nunca foram vistos. O conserto (`6cb5379`) foi para produção depois da sessão. Com ele, o laço muda de forma, mas continua, porque o resultado da gravação não entra em `pend.steps`. Com o passo no histórico, o modelo conclui.

## 1. Linha de base da interação 2

| Medida | Valor |
|---|---|
| Chamadas de ferramenta do cérebro | 63 |
| `email_buscar` | 21 (20 depois da 1ª gravação) |
| `conversation_recall` | 10 |
| `email_message` / `email_anexo` | 4 / 4 |
| `file_stage`, `vault_list`, `file_info` | 3 cada |
| `file_save`, `neo_bash` | 2 cada |
| Pedidos de gravação (`save_generated_file`) | 8: 2 `saved`, 6 `conflict` |
| Chamadas depois da 1ª gravação | 56 de 63 |
| Retomadas depois de gravação (transcript recomeça com 14 mensagens) | 8, nas rodadas 9, 16, 26, 37, 42, 54, 59 e 64 |
| Ocorrências de "O que você JÁ FEZ" no diário | 0 (só aparece "JÁ LEU") |

**Identidade do conteúdo.** Os cinco `file_id`s envolvidos (o anexo do e-mail, duas cópias publicadas pelo sandbox e duas reextrações) têm o **mesmo sha256** (`e5dfdd6c384c…`) e os mesmos 121.622 bytes. Dois são `workbench`/`perm` e três são `email`/`temp` (o original e as duas reextrações). A guarda por sha da F1 teria tratado as oito gravações como uma só.

## 2. A/B do request da rodada 9

Request real da rodada 9 (a primeira depois do `saved`), modelo `cx/gpt-6-luna` pelo 9router, 6 amostras por braço, temperatura 0,3 do original, 94 ferramentas só com nome e esquema aberto (a pergunta é qual ferramenta o modelo escolhe primeiro). Rodado dentro do container, com o provedor do catálogo; nenhuma chave impressa.

| Braço | O que o modelo recebe | Primeira escolha (6 amostras) |
|---|---|---|
| **O**, como rodou | tudo enviado; o gateway descarta as mensagens de sistema depois da 1ª | `email_buscar` 5, `email_inbox` 1: **busca de novo** (reproduz o laço) |
| **A**, código de hoje, sem o passo | `_um_so_sistema` junta a abertura e põe as do meio como nota de usuário | `save_generated_file` 6, todas com `overwrite=true` e o mesmo `file_id`: **regrava** |
| **B**, código de hoje + passo da gravação | A + `saved` em `pend.steps` (seção "JÁ FEZ" e "Já entregues neste turno") | texto 6: **conclui** |

Leitura:

- O braço O reproduz o comportamento observado. Aqui o modelo não via nenhuma nota depois da mensagem do usuário.
- O braço A mostra que o conserto do gateway não basta: com as notas visíveis, o modelo deixa de buscar, mas regrava o mesmo arquivo com `overwrite=true`.
- O braço B mostra que o passo no histórico fecha o caso. É a peça 1 da F1, e sozinha resolve este pedido.

Limites: 6 amostras por braço, uma só rodada, esquemas abertos. É evidência de direção, não de taxa. O E2E da F1 pelo desktop é quem mede a taxa.

## 3. Liberações

| Pedido | Criado (UTC) | Interação | Campo | Destino | Status |
|---|---|---|---|---|---|
| `b4d91ca0` | 15:06:20 | 5 | `pks:cpf` | `chat`, redação 1 | expirada |
| `09599baa` | 15:06:34 | 5 | `pks:cpf` | `dominio`, redação 2 | expirada |
| `e146d2d4` | 15:07:34 | 6 | `pks:cpf` | `chat`, redação 3 | expirada |
| `0b94e85f` | 15:08:28 | 8 | `pks:cpf` | `chat`, redação 4 | aprovada às 15:08:32 |

- Cada pedido gerou uma `user_notification` `release_request`, e o log diz "entregue a 1 aparelho(s)" para os quatro. `attention_item` não tem nenhuma linha na janela 15:05–15:10: **o portão não reteve nenhum**.
- Os dois primeiros saíram na **mesma interação** (5), com 14 s de diferença, no meio de 3 `pks_reveal`, 2 `solicitar_dado` e 4 `neo_bash`: o turno não parou no primeiro pedido.
- As interações 6, 7 e 8 são mensagens do usuário. O que ele escreveu, em resumo: "eu autorizo" (6), "olha de novo" (7) e "pede a solicitação de novo do cpf" (8). Ou seja, ele respondeu **no chat**, e cada resposta gerou outro pedido, até o quarto ser aprovado pelo card.
- A tabela diz `expirada` para três, com prazo de 15 min. Nenhum foi decidido.
- O pedido aprovado ficou em `aprovada` (`used_at` vazio), apesar de "turno disparado". A conferir na F2, junto com `fai_20261206_24sq`.
- **Não medido:** se o banner chegou a ser exibido. O log do desktop do dia 05/12 já rotacionou (só restam o corrente e o de 27/11), e o desktop não confirma a exibição ao servidor. Isso sustenta o item de estado "exibido pela interface", que continua fora do plano até haver caso.

Consequência para a F2: a falha observada foi **quatro cards para o mesmo dado e um usuário que respondeu no chat**. Isso sustenta a chave de deduplicação gerada pelo código, o reenvio do card e a parada do turno. A hipótese de que o portão de atenção segurou os avisos não se confirma.

## 4. O que muda no plano

1. **F1 ganha uma peça 0:** o conserto do 9router já está em produção (`6cb5379`); a F1 precisa de teste de regressão que garanta que mensagens de sistema do meio do turno chegam ao modelo na rota `cx/` (o E2E da F1 só vale com ele ligado).
2. A peça 1 (passo no histórico) passa a ser a **de maior efeito comprovado**. As demais (guarda por sha, `identical`, freio, última rodada) ficam como defesa em profundidade, porque o braço A mostra que sem o passo o modelo regrava mesmo vendo a nota.
3. O freio e a guarda por sha deixam de ser a correção principal e viram o que impede o laço quando o modelo ignora o histórico.
4. A afirmação da revisão de que "o bloco do file_link já estava no prompt e o modelo buscou mesmo assim" estava errada: na rota `cx/` daquele dia esse bloco, em mensagem de sistema posterior à primeira, não chegava. Corrigida na revisão.

## Registros

- `fai_20261206_gqpc`: causa completa (gateway + histórico) atualizada.
- Procedimento do A/B: `scripts/payload_do_log.py` + chamada ao 9router pelo provedor do catálogo, dentro do container. O script do A/B não foi para o repo.

## 5. E2E da F1 pelo desktop (06/12, sessão `9ef4f00f-d2c9-4b0c-9de2-d0cc8a2ed35a`)

Prompts injetados pelo `/v1/input`, com arquivos fictícios; os dois arquivos da Área de Trabalho foram apagados depois.

| Turno | Pedido | O que aconteceu |
|---|---|---|
| 1 | cria um `.txt` e salva na Área de Trabalho | 2 chamadas (`write_file`, `wm_read`), 1 `saved`, seção "JÁ FEZ" presente, concluiu |
| 2 | gera um PDF, publica no catálogo e entrega | `neo_bash`, `file_save`, `save_generated_file`: 1 `saved`, concluiu sem buscar nem regravar |
| 3 | salva o mesmo PDF de novo | despacho com `sha256` e `size_bytes`; o desktop devolveu `identical`, `bytes_written: 0`, data do arquivo inalterada; resposta: "já está na sua Área de Trabalho, com o mesmo conteúdo" |

**Não medido neste E2E:** o freio e a última rodada (precisam de 3 tentativas sem arquivo novo no mesmo turno), a guarda por sha dentro do turno com `file_id`s diferentes, e o `file_save` reaproveitando um anexo de e-mail. Esses ficam cobertos só pelos testes automáticos. O pedido original (anexo do e-mail da sessão 6d398b86) também não foi reexecutado.

## 6. Ajustes finais da F1 e limpeza

Das 390 linhas de `file_link` na sessão sintética, 386 eram eventos `adopted`. Cada um tinha um `doc_key` distinto e nenhum tinha `file_id`, `host_path` ou `sandbox_path`. Os quatro movimentos restantes eram um `written_host`, um `saved` e dois `delivered`. A adoção tentava resolver a identidade novamente por localizador, mesmo já tendo o `doc_key` do documento. Isso criava referências órfãs que voltavam a aparecer entre os candidatos de outras conversas.

A adoção agora usa a chave existente e a consulta filtra referências órfãs antes de aplicar o limite. O bloco só mostra um `file_id` quando existe e identifica os anexos extraídos de e-mail pela nota do vínculo ou pela origem histórica no catálogo. A ferramenta `email_anexo` indica a entrega direta pelo mesmo ID para anexos intactos.

A suíte de arquivos, e-mail e regressão do gateway passou com **512 testes**. Na suíte completa, três falhas também ocorreram no `HEAD` anterior aos ajustes (cobertura de autenticação, juiz de canais e resposta vazia do laço cognitivo). Os cinco casos que exigiam abrir portas locais passaram na repetição com acesso à rede local.

O core de produção estava saudável e com os três arquivos sincronizados. Na leitura do registro da sessão original, quatro entradas foram identificadas como provenientes de e-mail e nenhuma apresentou `file_id=None`. Continua pendente a repetição do pedido de e-mail de ponta a ponta.

A limpeza autorizada removeu a sessão sintética, suas seis mensagens, os 390 vínculos e a entrada do PDF fictício com seu blob órfão. Uma segunda consulta confirmou zero linhas da sessão nas tabelas de conversa, mensagens, trechos, vínculos e catálogo.

## 7. E2E com e-mail real e `fai_20261206_s4ui` (06/12)

E2E pelo desktop, com anexos reais, gravando numa pasta de teste da Área de Trabalho (apagada depois). Dois defeitos fora da F1 e dois achados no reteste, todos corrigidos.

**Destino que perde a pasta citada (corrigido).** "salva ... na pasta neo-teste-f1 da minha area de trabalho" saiu do classificador como `destination=/Users/<eu>/neo-teste-f1`. O esquema só aceitava um atalho (`desktop`) ou um caminho literal; o modelo montou o literal e largou a base. Correção em `modules/desktop/ai_service.py`:

- `destination` (e o `path` do `write_file`) aceita `atalho/subpasta` (`desktop/neo-teste-f1`); o core resolve pelo metadata do desktop antes de despachar (`_destino_com_atalho`). Descrições das tools e prompt do classificador ensinam essa forma.
- Guarda `_destino_fora_da_pasta_citada` (chave `[cerebro].destino_na_pasta_citada`): o pedido cita uma pasta pelo nome (área de trabalho, Downloads, pasta Documentos) e o destino ficou fora dela → não grava. Pelo classificador, o pedido vai ao cérebro; no cérebro, volta a nota com o destino sugerido. Se o cérebro insistir no mesmo destino, grava. Nome de pasta dentro de um caminho (origem dos arquivos) não conta.
- Medido nos diários de prod: 61 gravações, 11 com pasta citada, **0 disparos**; nas 42 entregas do `file_link`, 0. O primeiro desenho disparava 1 vez (caminho de origem `/Users/<eu>/Documents/...`), corrigido antes de publicar.
- Reteste (sessão `783dfcc4`): o classificador mandou `desktop/neo-teste-f1`, gravou em `~/Desktop/neo-teste-f1`, nada na pasta pessoal.

**Resposta final que omite arquivo gravado (corrigido, sem E2E natural).** Dois anexos gravados, a resposta citou só o último. `_resposta_com_as_entregas` (chave `[cerebro].resposta_cita_as_entregas`) acrescenta, na resposta final do cérebro, uma linha com cada arquivo de recibo `saved`/`identical` que o texto não cita (nome sem extensão, ou o número de arquivos para um lote). O validador da última rodada passa a exigir todos os arquivos, não só um. Com um arquivo só, nomear a pasta onde ele ficou basta (`_pasta_da_entrega_citada`): no reteste `388b548f` a resposta dizia "salva na pasta `neo-teste-f1` da sua Área de Trabalho" e a linha saía como eco; com dois ou mais, a pasta não identifica cada um. Nos diários de prod: 24 interações com recibo, a linha entra em 3, todas com fato verdadeiro (inclusive a `8c449cb8`: 3 PDFs gravados, resposta citava 1, e a `5efdf38d`: a resposta não diz onde o PDF ficou). No reteste o modelo pegou só um anexo, então o caso de dois não se repetiu: coberto pelos testes.

**Guarda anti-mentira forçava regravação na retomada (corrigido, `fai_20261206_5q53`).** Depois do recibo, o modelo respondia "Salvei ..." e a guarda (`_claims_action_without_tool`, só com skill carregada; "fatura" carrega `financas`) reabria a resposta com `tool_choice=required`, porque nenhuma tool da skill rodou NESTA rodada. Ela não via a gravação já feita no turno (`_actuation_steps`). O modelo regravava; a guarda por sha barrava; o freio encerrava. Nos dois primeiros retestes: 3 disparos cada, 3 regravações barradas. Nos diários: 42 disparos, 12 depois de gravação no mesmo turno, em 6 sessões, inclusive a `6d398b86`. Parte do "o modelo regrava" atribuído ao modelo na F0 era desta guarda.

Correção: `_run_cognitive_tool_loop` recebe `mac_mudou_no_turno` (`_mac_mudou_no_turno(_actuation_steps)`: arquivo entregue no Mac com recibo `saved`/`identical`, ou edição de arquivo dele que deu certo) nas quatro chamadas do laço, e a guarda não dispara quando ele é verdadeiro. A alegação "salvei" nesse caso é o fato do recibo; a resposta final já ganha a linha das entregas que faltarem. Nos diários, os 6 disparos depois de uma entrega no Mac que a correção cala eram todos alegações verdadeiras. As guardas anti-promessa e de alegação de download continuam iguais: os disparos delas depois de entrega não tinham a ver com a gravação no Mac.

Reteste `871125cd` (mesmo pedido, com a fatura do BV): classificador mandou `desktop/neo-teste-f1`, gravou uma vez em `~/Desktop/neo-teste-f1`, 1 rodada do cérebro, 0 anti-mentira, 0 regravação, sem freio, sem linha de complemento; resposta "A fatura do Banco BV foi salva na pasta `neo-teste-f1` da sua Área de Trabalho."

**Pipeline SERVER_TOOL → CLIENT_TOOL cancelado (corrigido, `fai_20261206_erjf`).** Sessão `cf8eec41`: o classificador declarou a cascata `email_inbox → email_anexo → save_generated_file`. O router então devolveu o turno ao cognitivo ("SERVER_TOOL(email_inbox) para assunto da skill 'financas'"), mas o plano ficou na decisão e `_seed_steps` o expandiu mesmo assim: o passo 1 rodou como SERVER_TOOL, o agente do servidor (que só vê tools do servidor) disse que não conseguia gravar, e o handler do SERVER_TOOL fecha SEMPRE com `is_final=True`. O desktop dá `break` no primeiro final; o passo 2 abriu e o servidor registrou `ExecuteTask cancelled by client` 0 ms depois. Duas causas, as duas corrigidas:

- **O plano sobrevivia à reescrita da intenção.** Todas as guardas do router que devolvem o turno ao cérebro (assunto de skill, sandbox, tool fora do trilho, bias-to-brain, agenda sem cliente...) mexem em `decision.intent` e deixam `pipeline_plan` intacto; só a guarda de mídia remapeava o passo. `_seed_steps` agora ignora o plano quando a intenção da decisão não consta em nenhum passo dele (log `[PIPELINE] cascata declarada (...) ignorada`). Um ponto só cobre as guardas de hoje e as futuras; quem quiser preservar a cascata remapeia o passo, como a de mídia.
- **A cascata não adiava o final dos passos com sucessor.** `core/pipeline/policy.adiar_final` (usado em `PipelineOrchestrator.run` quando ainda há passo na fila) tira o `is_final` e marca `persist_reply`, a mesma regra que `handoff_defers_final` já aplicava aos handoffs. O último passo continua sendo o terminador; se a cadeia parar antes, o fechamento forçado existente fecha.

Medido nos diários de prod: 165 sessões com passo 2, só 18 ocorrências de cascata (passo 2 com origem `classifier`), quase todas começando em CLIENT_TOOL (que estaciona e para a fila); esta foi a única que começou em SERVER_TOOL, por isso só apareceu agora. Reteste `5a8fe3d2` (mesmo pedido): o log traz `cascata declarada (server_tool → server_tool → server_tool → client_tool) ignorada`, 1 passo cognitivo, `email_buscar` → `email_anexo` → `save_generated_file` uma vez, resposta "Salvei o anexo ... em `~/Desktop/neo-teste-f1/Invoice-UZQ4VTWW-0003.pdf`", 0 cancelamento, 0 freio, 0 fechamento forçado. Testes: `tests/pipeline/test_cascata_final_e_plano_reescrito.py` (final adiado só nos passos com sucessor, `persist_reply`, plano reescrito ignorado, plano da guarda de mídia preservado); suíte inteira com as mesmas 3 falhas de antes.

Testes: `tests/files/test_destino_e_resposta_da_entrega.py` + casos em `test_actuation.py`, `test_file_links_integration.py` e `test_cognitive_tool_loop.py` (guarda com e sem entrega no turno). `tests/files` + `test_cognitive_tool_loop.py` + `test_cognitive_fim_das_rodadas.py`: 564 passam; a única falha é a pré-existente `test_resposta_so_com_espaco_volta_vazia`. Sessões de teste (`783dfcc4`, `cf8eec41`, `87f3c1f9`, `388b548f`, `871125cd`), diários, blob de teste e a pasta `~/Desktop/neo-teste-f1` apagados; o arquivo da fatura (`dcdeb970`, da `6d398b86`) fica.


## 8. F2 — liberações (06/12)

**Medido antes de mexer.** `release_request` em prod: 12 pedidos desde o início, 1 só sessão com mais de um (`6d398b86`, 4 pedidos em 2 min 08 s). Os 4 diferiam em destino e finalidade (3 de tipo `chat` com redações diferentes e 1 `dominio` com destino "BV", que não é domínio), por isso a comparação por texto exato nunca casou. Os 12 tinham `session_id` na linha; o que faltava era o `session_id` no payload do card e no `ReleaseView`.

**O que entrou (servidor, em prod, sem commit):**

1. `session_id` no payload do card (`notify.py`) e na vista do pedido (`ReleaseView.session_id`).
2. Classe `liberacao` no portão (`core/attention/gate.py`): sai sempre, como o `realtime`. `awaits_owner` (jobs, WhatsApp) continua retida. Chave `[liberacao] card_fura_silencio`; desligada, o card volta a `awaits_owner`.
3. Chave de deduplicação gerada pelo código (`chave_do_pedido`): campos + conversa + tipo e alvo técnico (`alvo_tecnico`: host sem esquema/`www.`/porta; e-mail em minúsculas; WhatsApp só dígitos; `chat` é um alvo só). A finalidade e a redação do destino não entram. Chave `[liberacao] dedup_por_alvo`. Junto: `destino_tipo=dominio` com destino que não é host (como "BV") volta `destino_invalido` com a instrução do que usar.
4. Pedido igual ao pendente reenvia o card, no máximo uma vez por `[liberacao] reenvio_min_s` (30 s); a resposta da tool diz "já estava registrado" em vez de "registrado".
5. Aberto o pedido, o turno para (`_abriu_pedido_de_liberacao` no laço cognitivo): chamadas seguintes do mesmo lote não rodam e a rodada seguinte vai SEM tools, com o aviso de dizer o que ficou pendente. Chave `[liberacao] para_o_turno`. Pedido recusado por necessidade (`campo_desnecessario`) não para o turno.

**Desktop (item 6):** comandos Rust `list_pending_releases` e `decide_release` (a decisão é a mesma função do botão do card flutuante, `decidir_liberacao`, com o token do aparelho); `useReleases` (lê ao abrir, ao voltar à janela, no fim de cada turno, ao reconectar e a cada 10 s com pedido pendente); bloco "Pendências" no topo da coluna Segundo plano (`ReleasePending.tsx`), com dado, destino, finalidade, aviso de origem, tempo restante, ir para a conversa e Liberar só isto / Não liberar. Fechar o aviso flutuante não decide o pedido.

**E2E parcial (`ac0144d1`):** o pedido foi aberto pelo cérebro e o log mostrou `[attention] liberacao: envia (liberacao)` com a presença em `away` (a classe antiga seria retida), card entregue a 1 aparelho, o turno parou (`Pedido de liberação aberto` e `Última rodada sem tools`) e a resposta disse o que ficou pendente. NÃO verificado ainda: ver o card na lateral, liberar/recusar pela lateral, app fechado e reaberto, aparelho offline e reconexão, expiração e decisão em outro aparelho. A decisão é do Daniel; o agente não usa o token do aparelho para decidir.

Testes: `tests/authority/test_liberacao_f2.py` (27), 3 casos novos em `tests/test_cognitive_tool_loop.py`. Suíte inteira com as mesmas 5 falhas de antes.
