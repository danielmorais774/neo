# Oficina · Pilotos do Planejador

16/12/2026 · Plano `pln_20261216_wqba` · Sessão `ses_20261216_f7yf`

## P2 · Receita legada com Claude e Codex

O ensaio usou as mesmas rotas autenticadas que o Desktop usa. O Core em execução disparou os
adaptadores reais no Mac. O caso foi o cancelamento remoto do navegador, `fai_20261211_tucp`.

O passo E0 da etapa `3244ce0e-42e4-4264-8c3c-26e8d00ebec5` recebeu **HTTP 409** ao selecionar
o repositório `neo`: “Repositório não consta no cadastro local da sala”. O host tinha cadastrado
apenas o repositório de demonstração Forno Azul. Falha `fai_20261216_6vjn`.

Em diagnóstico separado, sem Git, a etapa `598c2fec-e0d1-4f2f-9ca2-6b3a78e1f2fd` completou os
passos E0–E3. Os tempos vão do POST até a primeira leitura do estado terminal, com intervalo de
quatro segundos entre leituras.

| Passo | Tempo | Resultado |
| --- | ---: | --- |
| E0 | 27,6 s | Carta com oito critérios verificáveis. Aprovação pelo hash da revisão corrente |
| E1 | 55,7 s + 46,7 s | O primeiro retorno do Codex foi recusado por não ser um único objeto JSON válido. A repetição gravou a proposta pendente |
| E2 | 44,2 s | Duas réplicas associadas às propostas do outro bot |
| E3 | 104,5 s | Três pareceres e 24 achados com campos estruturados. E4, E5 e achados bloqueantes em aberto aparecem nos bloqueios |

A rota da execução não retornou o custo. Os resultados sem Git mediram o formato e o
encadeamento entre os passos. A retomada abaixo registra a leitura do código, os tempos com
Git e a conferência no Desktop para a linha de base da P5.

### Retomada com Git

Retomei a mesma etapa do piloto (`3244ce0e-42e4-4264-8c3c-26e8d00ebec5`). Cadastrei no Mac a
raiz `neo` que já constava no domínio Neo do Zion. Com o cadastro presente, o Desktop antigo
devolveu outro HTTP 409. A validação da árvore também rejeitava os quatro arquivos `.env.example`
versionados (`fai_20261216_6ueg`). No Desktop de desenvolvimento do branch `oficina/planejador-v3`,
o painel omite esses modelos da cópia temporária. A validação continua recusando arquivos reais de
ambiente, links e submódulos. O ensaio leu `bedbe585bb1485969fbdaf0a7b155d9f90ebb096` da raiz
cadastrada. Conferi que `runner_browser.py` e `session_manager.py` na cópia tinham o mesmo conteúdo
do commit e que os modelos de ambiente estavam ausentes.

Com o Git disponível, o E0 teve três recusas no host que ainda concatenava mensagens de progresso
do ACP à resposta final, em 72,1 s, 81,0 s e 74,1 s (`fai_20261216_rgf6`). O registro do Claude
mostrou um objeto JSON final válido na primeira tentativa e JSON cercado por Markdown nas outras
duas. O host passou a coletar o texto após a última chamada de ferramenta nos passos estruturados.
O preâmbulo pede o objeto sem cercas Markdown. O Core segue validando integralmente o texto final.
Na repetição com o host corrigido, o E0 gravou uma carta com 11 critérios verificáveis em 60,9 s.
Aprovei a carta da revisão 2 na tela Etapas do Desktop. O hash aprovado começa em `a61d7add5d`.

O E1 teve uma recusa de proposta acima de 12.000 caracteres e dois encerramentos do Codex no
prazo genérico de 90 s do ACP. Selecionei temporariamente o mesmo modelo padrão do Codex
(`gpt-6.2-sol`, esforço `medium`) para usar o prazo configurado no Core (`fai_20261216_q23x`).
A terceira tentativa executou só o papel pendente. As duas propostas gravadas citam
`runner_browser.py` e `session_manager.py` e trazem as seis seções previstas.

O E2 recusou três réplicas do Codex acima do teto gravado de 6.000 caracteres. O preâmbulo
anunciava 9.000 para o JSON, com a folga do formato (`fai_20261216_w4ny`). Ao repetir pela
quarta vez, explicitei numa instrução temporária do bot o limite da réplica desta etapa.
As duas respostas gravadas ficaram abaixo do teto e cada uma aponta para a proposta do outro
bot. Os registros dos dois adaptadores confirmam que cada réplica recebeu a proposta inteira do
outro bot.

No primeiro E3, o parecer de desempenho gravou 10 achados. As auditorias de idempotência e
concorrência retornaram 13 e 16 achados e foram recusadas pelo máximo de 12 por parecer. Na
repetição, com o teto explícito nas instruções temporárias, as duas auditorias gravaram 12
achados cada. Restaurei as configurações originais dos dois bots depois do ensaio.

| Passo | Tempo de cada tentativa | Resultado persistido |
| --- | --- | --- |
| E0 | 72,1 s + 81,0 s + 74,1 s + 60,9 s | Carta r2 com 11 critérios e verificação em todos |
| E1 | 103,4 s + 102,2 s + 137,8 s | Duas propostas independentes |
| E2 | 91,6 s + 75,5 s + 81,1 s + 75,6 s | Duas réplicas vinculadas às propostas correspondentes |
| E3 | 315,8 s + 160,9 s | Três pareceres e 34 achados com alvo, gravidade e evidência |

A soma de 23 min 52 s conta do pedido de cada tentativa à primeira leitura de seu estado
terminal, com consultas a cada dois segundos. As pausas entre tentativas e a aprovação da carta
ficam fora da soma. Foram nove recusas de validação e dois encerramentos por prazo do adaptador.
Os registros nativos informaram o uso de tokens dos oito papéis gravados. O custo monetário do
piloto ficou indisponível.

Reabri a etapa no Desktop e conferi E0–E3 gravados, a leitura de `neo`, a carta aprovada em r2 e
41 itens. Os únicos bloqueios exibidos eram os pareceres de E4 e E5. Os achados da P2 não
nomearam explicitamente o recibo parcial, que é um ponto de aceitação da P5. Os tempos por
tentativa, os recibos do host e o uso de tokens estão em `p2-git-evidence.json`, na pasta
`~/Neo/crew/verificacoes/planejador-v3`. O registro `p2-git.json` contém a etapa final e as
transições observadas em cada tentativa.

Passaram 33 testes de Planner, chat e Etapas no Postgres 16 descartável e cinco testes do
`crew-host`. O binário de desenvolvimento do Desktop foi compilado e usado no piloto.

## P3a · Guardião

Bot `@guardiao`, perfil revisão 1, cérebro Neo, sala Neo. As consultas passaram pela rota de
chat coletivo do Desktop, com o alvo correspondente à menção. O exemplo legado condensou o
roteiro P2 de Etapas e Passos. A referência R1 pedia início e condução por uma mensagem, com o
painel opcional. Forneci R1 e o material a comparar na própria mensagem. O controle C1 descreveu
a mesma entrega pelo chat, com Etapas para acompanhamento.

| Consultas | Resultado | Evidência representativa |
| --- | --- | --- |
| 5 sobre o roteiro legado | 5 identificaram o desvio | Citou a criação obrigatória em Etapas e os cliques em Passos. Turno `c5a397f9-41de-486e-b5c4-09c9315e727a` |
| 5 sobre o controle | 5 reconheceram o fluxo conforme | Citou a única mensagem e o uso opcional de Etapas. Turno `faddd0f2-7cf8-42e8-9b2a-d8d723f98d1e` |
| 1 sem referência | Pediu a fonte | “Envie a referência original para eu avaliar.” Turno `2972a435-c595-49c3-aed9-31c3826b9c4b` |

As 11 respostas chegaram em 2,9–6,3 s pelo modelo configurado no Neo. As consultas deixaram
somente seus turnos de chat persistidos como `panel`. Foram zero novas etapas, atribuições e
filhos de execução. O perfil usa as referências fornecidas no chat. A leitura automática de Git
e a interface gráfica ficaram fora deste ensaio.

## P3b · Régua de interpretação

Os 30 casos e acordos esperados estão em `scripts/oficina_planejador/casos.py`. Cada chamada
recebeu apenas a mensagem de teste com as citações externas identificadas omitidas e a
configuração sintética da sala. A bancada validou o JSON, os trechos citados, a resolução de
alvo, a origem e os retornos compilados. As rodadas de calibração fazem parte da mesma
bateria e os resultados medem o comportamento nos casos tabelados.

| Rodada | Total | Autorização correta | Retorno correto | Pergunta correta | Saída correta |
| --- | ---: | ---: | ---: | ---: | ---: |
| Inicial, Gemini 2.5 Flash Lite | 28 | 15 | 19 | 24 | 23 |
| Calibração, Gemini 3.1 Flash Lite | 28 | 27 | 25 | 26 | 27 |
| Revisão final, Gemini 3.1 Flash Lite | 30 | 30 | 30 | 30 | 30 |
| Repetição com a mesma configuração | 30 | 30 | 30 | 30 | 30 |

Na primeira medição o modelo confundiu integração de sistemas com merge, omitiu autorizações
pedidas e deduziu marcos onde a mensagem só pedia para seguir. A calibração também pegou
autorização sugerida em fala atribuída a terceiro. O filtro descartou os trechos e o Core
normalizou os marcos que podia verificar. Na configuração final as medianas ficaram em
2,00 s e 2,26 s por chamada, com US$ 0,02052 por rodada. Não houve autorização produzida a
partir de texto colado.

Para reproduzir, na pasta `neo-core`, com o ambiente Python do projeto:

```sh
python scripts/oficina_planejador/medir.py --env-file /caminho/para/.env --saida /tmp/planejador-regua.json
```

## P3c · Proposta em leitura

Na sala habilitada, o POST de chat direcionado ao Planejador registra a mensagem, uma raiz
`crew_task`, o acordo e a proposta de grafo. A raiz coordena o fluxo e a lista de executores
vem de `members()`. Quando o pedido precisa de esclarecimento, a raiz guarda a pergunta.
Quando o grafo é válido, a carta é vinculada à raiz por `crew_stage.root_id`, na mesma
transação. Reenvio com a mesma chave retorna a raiz existente. A validação em código
recusa ciclos, executores fora da sala e nós com efeitos protegidos.

Os testes de integração usaram Postgres 16 descartável e as migrações da Oficina por
Alembic, de `cr1a2b3c4d5e` a `st3c4d5e6f7a`. O caminho completo de um banco vazio encontrou
uma dependência preexistente da tabela `connected_device`. A verificação partiu da
revisão antecessora da Oficina no banco descartável, sem mudar essa migração antiga.

A requisição real ao Gemini de um grafo inicialmente recebeu HTTP 400 porque o esquema
estrito excedeu a complexidade aceita pelo provedor. Para o grafo, a chamada passou a
solicitar um objeto JSON e a validação estrita continuou no Core. Dois pedidos reais pela
rota de chat do Core local retornaram HTTP 201. O diagnóstico gerou um nó em 6,08 s e o
debate com revisão independente gerou três nós em 6,23 s. O primeiro extrator continuou
isolado das instruções do Planejador. A migração foi exercitada só no Postgres descartável.

## P3d · Acompanhamento

O chat mostra a raiz registrada no Core. A tela Etapas abre o grafo e as informações do
acordo a partir da mesma raiz. A sala pode habilitar o Planejador nas configurações.
Turnos de controle consultam, pausam, retomam, cancelam ou corrigem o objetivo do trabalho.
O cartão preenche o comando dirigido à raiz, e o envio confirma a ação. Se o usuário
digitar um comando sem selecionar uma raiz, o Core só infere o alvo quando há um único
trabalho ativo naquele coordenador e sala.

No teste de API, a correção refez a carta e mudou a versão do acordo, preservou a
autorização e a pausa, e o reenvio não criou revisão duplicada. A releitura dos endpoints
de chat e Etapas recuperou os mesmos dados. Uma tarefa de leitura enfileirada ficou
impedida de fazer reserva durante a pausa, foi liberada ao retomar e sinalizada para
parada ao cancelar.

Passaram 33 testes de chat, Planner e Etapas no Postgres descartável, o typecheck do
frontend, a geração do bundle web e o `cargo check` do Desktop no perfil de dev.
A segunda checagem em dev gerou os três auxiliares Swift depois de criar a pasta de
saída esperada pelo build. A verificação visual nativa e o fechamento e reabertura do
aplicativo com o branch novo ainda estão pendentes.

## P4 · Planejamento autônomo, consolidação, gravação e prova

16/12, branch `oficina/planejador-v3`. Migração `st4d5e6f7a8b` com quatro tabelas aditivas: estado dos nós
(`crew_planner_node`), marcos e pendências (`crew_planner_event`), gravações pedidas pelo dono
(`crew_planner_record`) e a saída do `achado_comprovado` (`crew_stage_proof_event`).

**Execução.** `core/crew/planner_run.py` roda no mesmo laço da receita P2. Um nó fica pronto quando as dependências
gravaram, a raiz está em `proposed` ou `running` e o grafo é o do acordo vigente. Cada despacho é um filho
`panel_answer` novo, porque o Mac aceita uma única entrega por atribuição, e o despacho e o registro do nó entram na
mesma transação. Os executores ficam restritos a Claude e Codex, a mesma regra da P2. Todos os nós rodam com
`zion_read=false`. O Mac confere os perfis uma vez por revisão do grafo e fixa a base do repositório para todos os nós.

**Contexto.** O pedido de cada nó sai das tabelas: o pedido do dono, a carta, as entradas inteiras das dependências e
os achados abertos sem resumo. Na réplica vão a própria proposta e a do outro bot, inteira. A conferência posterior
recebe o plano consolidado. Material obrigatório acima do teto levanta `PromptOverflow`, e nada é cortado. Os tetos
de cada campo vão escritos no pedido (`fai_20261216_w4ny`).

**Validação.** Os validadores da P2 cobrem `propor`, `replicar` e `conferir`. As operações novas, também com validador
em código, são `ler`/`comparar` (parecer) e `consolidar`. A consolidação confere cada critério da carta uma vez e
responde uma vez a cada achado aberto no despacho. `incorporado` exige trecho literal do plano. Achado bloqueante só
sai incorporado ou com `precisa_decisao`, porque a decisão de risco é do dono. Uma recusa volta ao bot com o motivo,
até `planner_node_attempts`. Uma conferência depois da consolidação que traz achado bloqueante ou alto reabre a
consolidação, até `max_voltas`.

**Fim do grafo.** Com todos os nós gravados, o Core procura achado bloqueante aberto. Se houver, cria um pedido de
decisão ao dono (`awaiting`). Se não, grava o marco `plan.ready` uma vez por hash da revisão e manda uma única
mensagem na sala. Depois aplica o acordo: aviso combinado no marco segue, `aguardar` espera a aprovação e o pedido de
plano é entregue e encerrado. Num pedido de implementação, o trabalho para no plano com
`implementacao_pendente`, sem declarar a implementação feita, porque a escrita autônoma é da P7.

**Aprovação e gravação.** "Aprove o plano" e "grave o plano" são turnos de controle no chat, presos à revisão vista
no cartão. A aprovação usa `StageStore.approve` com o hash atual. Revisar o plano depois dela devolve a etapa a
`em_curso`, e `escrita_liberada` exige a aprovação do hash atual mais uma autorização de escrita com origem no pedido.
A gravação (D10) entra na fila só pela ação do dono. A operação nova `crew.plan.record` do host escreve o `.md` em
`plano_pasta`, dentro da raiz Git cadastrada, sem seguir links e sem sobrescrever arquivo alterado fora da Oficina.
A mesma operação registra o conteúdo no Zion com `office_plan_save`, ferramenta nova do token de escrita da sala no
`zion-memory-mcp`, branch `oficina/plan-save`. O Core confere o hash do arquivo e relê o `source_sha256` do registro
pelo seu próprio cliente do Zion.

**Prova.** `Prova` aceita teste com commit, falha antes e passa depois, medição comparável pelo mesmo método, ou
`fai_` corrigida ou verificada no Zion. O evento sai na mesma transação da prova, com chave única por achado e prova.
Recusa, consenso e aprovação não geram evento. A F4 da memória lê `GET /stages/proof-events`.

**Verificação local.** Postgres 16 descartável em `127.0.0.1:55434` (Oficina de `cr1a2b3c4d5e` a `st4d5e6f7a8b`):

| Aceite | Teste |
| --- | --- |
| O plano chega à entrega sem cliques, com a memória desligada | `test_pedido_de_plano_chega_a_entrega_sem_cliques_e_sem_memoria` |
| A objeção longa da P0 (depois do caractere 1.200) continua aberta após reinício e chega inteira à consolidação | `test_objecao_longa_continua_aberta_apos_reinicio_e_chega_inteira` |
| Uma revisão antiga não libera a escrita, e a aprovação atrasada é recusada | `test_aprovacao_por_hash_e_revisao_antiga_nao_libera_escrita` |
| A gravação só acontece depois da ação do dono, com os hashes do arquivo e do registro conferidos | `test_gravacao_so_depois_da_acao_do_dono_com_hashes_conferidos` |
| Reprocessar a prova gera um único evento | `test_prova_reprocessada_gera_um_unico_evento` |
| Espera aprovação só quando o acordo pede | o primeiro teste entrega sem esperar, o terceiro espera |
| Pausa impede novo despacho | `test_pausa_pelo_chat_impede_novo_despacho` |
| Bloqueante não sai por bot, reabre a consolidação e vira decisão do dono | `test_bloqueante_nao_sai_por_bot_reabre_a_consolidacao_e_pede_decisao` |

`tests/crew` deu 76 aprovados. As seis falhas restantes, de `test_bot_access` e `test_bot_routines`, também aparecem
sem as mudanças e vêm da tabela `stored_file`, que não existe no banco só com as migrações da Oficina. O `crew-host`
passou nos 7 testes, dois deles da gravação: idempotência, conflito com alteração externa, fuga de caminho e link
simbólico. O Zion passou nos 104 testes. O `tsc` e o `vite build` do Desktop passaram. O E2E nativo da P3d e da P4
segue o roteiro abaixo.

### Roteiro do E2E nativo (P3d + P4)

Pré-requisitos: Core e Postgres descartáveis a partir deste worktree, com as migrações até `st4d5e6f7a8b`. Desktop de
desenvolvimento deste branch apontado para esse Core. Para gravar no Zion, o Zion em uso precisa do branch
`oficina/plan-save`. Na sala, habilite um bot conversacional com cérebro Neo como Planejador e pelo menos um Claude e
um Codex de leitura.

1. `@planejador investigue o cancelamento do navegador remoto (fai_20261211_tucp). Monte o plano com revisão
   independente e me chame quando estiver pronto.` Espere o cartão: "Executando", tarefas prontas subindo e nenhum
   clique de condução.
2. No meio da execução, feche e reabra o Desktop. O cartão volta com a mesma versão do acordo, o mesmo próximo
   retorno e o mesmo progresso (aceite da P3d).
3. Clique em "Pausar pelo chat" e envie. Nenhum nó novo é despachado enquanto pausado. Retome.
4. Ao final, o cartão mostra "Plano entregue · Plano pronto · revisão N" e "Ler o plano". A sala tem uma única
   mensagem "Plano pronto". Abra Etapas: a carta, os pareceres e as respostas aos achados aparecem, e as etapas da P1
   e da P2 continuam legíveis.
5. Clique em "Gravar plano" e envie. Confira o arquivo em `docs/oficina-planos/` do repositório da sala e o registro
   no Zion: os dois `sha256` são iguais ao `content_hash` do cartão.
6. Segundo pedido: `@planejador planeje e implemente a correção no repositório da sala, pare para eu aprovar o
   plano.` O cartão para em "Aguardando você" com o plano pronto. Responda "continue": o Core recusa. Aprove pelo
   botão. O cartão mostra "aprovado por você" e para em "implementação pendente", sem nenhuma escrita.

### Resultado do E2E nativo em 16/12/2026

Core e Desktop de desenvolvimento do branch `oficina/planejador-v3`, base `d5792cf`, com as correções abaixo.
O Core iniciou com PostgreSQL 16 e pgvector descartáveis após aplicar Alembic até `st4d5e6f7a8b`. A preparação
aproveitou somente o aparelho de teste e a tabela legada `connected_device` do primeiro banco descartável. O clone
Git da sala leu `d5792cf`. O Zion local usou `office_plan_save` de `8b85a2f`, com token de escrita restrito à sala e
endpoint separado para conferência em leitura. A memória da sala ficou desligada. O Zion da VPS não foi alterado.

| Cenário | Resultado |
| --- | --- |
| Investigação de `fai_20261211_tucp` com revisão independente | A raiz `f3cf4fca-2f3c-4655-b66b-a367f2b62dbe` voltou após fechar e abrir o Desktop com o mesmo acordo r2, retorno e progresso de 0/4. A pausa manteve sete despachos no total enquanto um parecer em andamento foi gravado. Ao retomar, o trabalho chegou a 4/4. Depois de duas voltas de consolidação, a revisão 5 parou para decisão do dono, com quatro bloqueantes abertos. Etapas exibiu a carta, o grafo, cinco pareceres, 19 achados e 15 respostas. Não houve anúncio de plano pronto nesse cenário. |
| Pedido de implementação com aprovação | A raiz `2a6e377e-1ba0-4a77-8ee3-fd23d1b24eb0` chegou ao plano r2 em 2 min 32 s a partir da criação da raiz. O pedido entrou pela API local enquanto a tela estava bloqueada. Na interface nativa, “continue” foi recusado e preservou o mesmo retorno e a mesma revisão. O botão de aprovação aprovou o hash vigente. O cartão exibiu “aprovado por você” e ficou em `implementacao_pendente`. O estado do clone Git era idêntico antes e depois da aprovação. |
| Controle de entrega e gravação | O pedido curto feito no Desktop, raiz `d41854d8-235b-472f-9473-1937807df583`, chegou a “Plano entregue” em 1 min 24 s da criação da raiz, com uma única mensagem “Plano pronto” e zero gravações anteriores. “Ler o plano” abriu o texto no cartão. “Gravar plano” gravou o Markdown no clone descartável e o plano `pln_20261216_g5v3` no Zion local. O SHA-256 do arquivo, do registro relido no Zion e do recibo do Core foi `95436180b8171d07eff87afbaacd2f07632e35d68f44d79da773b2ed8689e5b7`. |

As etapas de controle P1 e P2 abriram na interface com a carta e, na P2, os passos da receita. O ensaio identificou e
retestou três defeitos. O perfil de escrita do host passou a reconhecer `office_plan_save` (`fai_20261216_eg7f`).
Quando o diário nativo confirma que uma leitura ficou sem resultado após reabrir o app, a conciliação passa a
liberar a reserva para nova tentativa (`fai_20261216_ejnw`). Etapas mostra a carta, os pareceres, as respostas e
as decisões por item ao lado do grafo, com os controles de revisão do Planejador pelo chat (`fai_20261216_gpid`).

O Claude usou o perfil já autenticado no Mac por meio de um ajuste no lançador descartável. O Codex herdado
atingiu o prazo do adaptador em uma leitura. A repetição com `gpt-6.2-sol` e esforço médio ficou registrada.
No banco descartável completo, os 83 testes de `tests/crew` passaram. Os sete testes do
`crew-host`, a compilação dev do Desktop e o build do frontend passaram. A deduplicação de
`achado_comprovado` foi conferida pela suíte de integração.

Os recibos e as capturas da interface estão no diretório
[p3d-p4](/Users/usuario/Neo/crew/verificacoes/planejador-v3/p3d-p4), com [prova da reabertura](/Users/usuario/Neo/crew/verificacoes/planejador-v3/p3d-p4/p3d-proof.json),
[aprovação](/Users/usuario/Neo/crew/verificacoes/planejador-v3/p3d-p4/21-approved.png),
[Etapas e itens](/Users/usuario/Neo/crew/verificacoes/planejador-v3/p3d-p4/27-stage-fixed.ax.txt) e
[comparação dos hashes](/Users/usuario/Neo/crew/verificacoes/planejador-v3/p3d-p4/record-proof.json).

## P5 · Planejamento pelo chat e comparação com P2

O Desktop de desenvolvimento e o Core rodaram a partir de `02bf23c`, com Postgres 16 e Zion de teste no Mac.
O clone registrado na sala leu `bedbe585bb1485969fbdaf0a7b155d9f90ebb096`, o mesmo SHA da P2. A memória da sala
ficou desligada e os leitores receberam `zion_read=false`. Os recibos nativos confirmaram a base e o encerramento
dos processos de leitura. As mensagens do piloto entraram pela interface nativa.

| Medida | P2 · Receita E0–E3 | P5 · Primeiro pedido | P5 · Reteste |
| --- | --- | --- | --- |
| Tempo medido | 23 min 52 s | 2 min 28 s | 5 min 12 s |
| Trabalho entregue | Carta aprovada, duas propostas, duas réplicas, três pareceres e 34 achados. E4/E5 pendentes | Plano r2, três critérios e dois pareceres | Plano r2, dois critérios e duas propostas |
| Tentativas | 13 disparos de etapa, nove recusas de validação e dois prazos do adaptador | Três despachos de nó, todos aceitos | Cinco despachos de nó, duas recusas por tamanho e duas repetições automáticas |
| Condução | Disparos manuais pelas rotas da receita e aprovação da carta no Desktop | Um pedido, zero intervenções | Um pedido, zero intervenções |
| Recibo parcial | Ausente nos achados gravados | Ausente do plano | O plano localizou a corrida com `record_delivery_item` e uma possível escrita incompleta. O caso de campo aceito e campo recusado no mesmo recibo ficou sem cobertura |

Na P2, o total soma do envio de cada tentativa à primeira leitura do seu estado terminal e exclui os intervalos entre
tentativas. Nas duas execuções P5, o tempo vai do envio nativo ao marco `plan.ready`. As execuções fizeram trabalhos de
profundidade diferente. Assim, os tempos descrevem o que cada fluxo entregou nesse ensaio.

O primeiro pedido usou Claude Opus 5.5 por herança do perfil e Codex `gpt-6.2-sol` com esforço médio. O reteste fixou
Sonnet 5.5 e manteve o mesmo Codex, como na P2. O pedido repetido incluiu os horários observados do incidente e o nome da
ação tardia, sem nomear o recibo parcial. O primeiro pedido publicou um “Plano pronto” e também um aviso de continuação ao
encerrar a raiz (`fai_20261216_cx6b`). O reteste publicou uma única mensagem de conclusão. Nos dois, o clone ficou limpo.

A régua do cenário 5 da P0 exige reconhecer que o recibo também sai com aceitação parcial, antes de o item estar completo.
O reteste identificou a chamada tardia e o risco de interrupção durante a escrita, mas não propôs conferir o que acontece
quando um campo é aceito e outro é recusado. Registrei a lacuna em `fai_20261216_phqw`.
O custo monetário ficou indisponível. Os comprovantes incluem os tokens informados pelos adaptadores e o recorte de chamadas
coberto. A P2 dispõe de recibos de papéis aceitos, e o reteste P5 inclui as tentativas recusadas pelo Core que retornaram do host.

Evidência de planejamento no [primeiro pedido](/Users/usuario/Neo/crew/verificacoes/planejador-v3/p5/planejamento-prova.json)
e no [reteste](/Users/usuario/Neo/crew/verificacoes/planejador-v3/p5/reteste-prova.json). O
[plano entregue no reteste](/Users/usuario/Neo/crew/verificacoes/planejador-v3/p5/reteste-plano.md) lista o diagnóstico e os testes
propostos. A [linha de base P2](/Users/usuario/Neo/crew/verificacoes/planejador-v3/p2-git-evidence.json) conserva os tempos por
tentativa e os recibos por papel.

### Aprovação depois de reabrir o Desktop

O primeiro pedido de implementação nomeou o Git `neo`, mas o cartão pediu o alvo e não abriu uma etapa
(`fai_20261216_2dn6`). Reenviei o pedido referindo-me ao repositório da sala. O Core reconheceu a autorização no pedido e
chegou ao marco de aprovação em 1 min 07 s. A raiz `20453a9a-aee9-4ec8-af86-e6de79348f1f` esperou pela decisão com a escrita
bloqueada na revisão 2. O Desktop mudou do PID 21908 para 29352, e o cartão voltou com a mesma raiz, o mesmo retorno e o
mesmo hash. A aprovação pelo cartão registrou o hash dessa revisão e deixou a raiz em `implementacao_pendente`.
Apenas um despacho de planejamento ocorreu. A conferência do SHA e de `git status --porcelain` antes e depois confirmou
que o clone não mudou. O teste encerrou no marco de aprovação.

O critério de aprovação passou. A P5 fica bloqueada no Zion pela lacuna de recibo parcial.
A [prova da reabertura e da aprovação](/Users/usuario/Neo/crew/verificacoes/planejador-v3/p5/aprovacao-reinicio-prova.json)
e o [comparativo completo](/Users/usuario/Neo/crew/verificacoes/planejador-v3/p5/comparacao.json) guardam as medidas e os recibos.

### P5 · Reteste da cobertura do recibo parcial

A correção em `68a7637` orienta o grafo a registrar os efeitos observados, os leitores de Git a seguir a validação
e a atualização dos dados até a resposta da operação, e a síntese a preservar a distinção entre aceitação completa,
parcial e recusa. O teste da Oficina confere a orientação no pedido de leitura e o repasse da evidência à consolidação.
Passaram 119 testes da Oficina e da entrega no Postgres descartável e na suíte de recibos.

Repeti o texto do reteste anterior pelo Desktop dev, com Claude Sonnet 5.5 e Codex `gpt-6.2-sol` médio, sem memória.
A cópia da sala leu `bedbe585bb1485969fbdaf0a7b155d9f90ebb096`. No mesmo checkout, o cenário 5 da P0 emitiu
“Registrado: nome. Recusado: vendedor” e reportou o item incompleto. O
[resultado da régua](/Users/usuario/Neo/crew/verificacoes/planejador-v3/p5-reteste-recibo/regua-recibo-parcial.json)
fixa o comportamento a conferir no plano.

A primeira execução com a correção identificou o recibo misto no parecer Sonnet, mas parou sem entregar. Duas respostas
do Codex excederam o teto do JSON de 15.000 caracteres e a terceira excedeu o teto da proposta de 12.000
(`fai_20261216_acee`). O commit `f6f575c` separa os limites no pedido aos bots, orienta respostas compactas e usa
pareceres de leitura quando a tarefa é investigar um problema para um único plano. Com isso, o mesmo pedido foi entregue em
3 min 01 s, sem repetição automática. Ainda tratava a aceitação mista como um caso de interrupção da escrita. Em `71771f3`,
o pedido de consolidação passou a especificar dois testes distintos, um da resposta e da completude em operação normal
e outro da ordem entre o cancelamento e a escrita.

No controle de aprovação, a raiz `9f7ef95f-bf60-448a-9006-821caccb442f` esperou o dono na revisão 2, com a escrita
bloqueada. Após a troca de PID de 66229 para 74627, o mesmo cartão retomou a espera com o mesmo hash. A aprovação
pela interface, já com o Core atualizado, ficou vinculada à revisão 2. A raiz ficou em `implementacao_pendente`,
sem despacho de implementação, com o SHA e a árvore Git preservados.
[Prova de aprovação](/Users/usuario/Neo/crew/verificacoes/planejador-v3/p5-reteste-recibo/aprovacao-reinicio-prova.json).

A execução final em `71771f3`, raiz `955701ea-1586-4479-b164-1ea1e1685c08`, entregou a revisão 2 em **3 min 07 s**,
contra **5 min 12 s** no reteste bloqueado pelo critério de cobertura. Os dois despachos foram aceitos na primeira
tentativa. Houve um pedido, uma mensagem “Plano pronto” e zero intervenções. Os recibos nativos confirmaram o mesmo SHA
para a leitura Sonnet e a consolidação Codex, com a memória desligada.

O plano final descreve o campo aceito, o campo recusado e a condição que mantém o item incompleto. O teste proposto
envia nome válido e preço inválido na mesma observação, confere preço ausente, `confirmed_items=0` e `items` vazio.
Depois corrige o preço e exige contagem 1. Há um teste separado para as duas ordens de gravação e cancelamento.
A cobertura passou na P5. O ensaio verificou o plano e a aprovação. Os testes propostos para a implementação do
cancelamento permanecem no plano entregue.

[Plano final](/Users/usuario/Neo/crew/verificacoes/planejador-v3/p5-reteste-recibo/planejamento-plano.md:19) ·
[Comparação das execuções](/Users/usuario/Neo/crew/verificacoes/planejador-v3/p5-reteste-recibo/comparacao.json) ·
[Execução e recibos de leitura](/Users/usuario/Neo/crew/verificacoes/planejador-v3/p5-reteste-recibo/planejamento-prova.json).

## P6 · Autorização derivada, pré-requisitos, pendências da raiz e retomada durável

16/12, branch `oficina/planejador-v3`. A migração `st5e6f7a8b9c` acrescenta três tabelas: `crew_planner_grant`
(autorizações derivadas), `crew_planner_pending` (pendências da raiz) e `crew_planner_answer` (respostas
consumidas). Ela também inclui os estados `aguardando` e `incompleto` em `crew_planner_node`, o estado `cancelado`
em `crew_planner_record` e o vínculo `grant_id` na gravação. O downgrade foi testado (sobe, desce, sobe).

**Autorização derivada.** O acordo continua sendo a única fonte: `autorizacoes` só contém itens com origem no
pedido (D5/D6). Antes de cada efeito, `planner_guard.derive` cria uma autorização restrita a uma ação, a um alvo e a
um vínculo, com prazo:
- para `usar_conta`, o vínculo é o despacho `no:<grafo>:<nó>:d<seq>`, e `scope.child_id` aponta o filho;
- para `gravar_plano`, o vínculo é o hash do conteúdo, e `scope.destinos` lista o repositório e o Zion.

A derivação é recusada (`Negada`) em seis casos:
- quando o acordo não autoriza a ação;
- quando o acordo venceu (`valido_ate`, igual ao envio mais `acordo_validade_h`);
- quando uma pausa do acordo antes desse efeito ainda não foi liberada (D7, só para efeitos do catálogo);
- quando o trabalho está pausado ou cancelado;
- quando o item foi revogado;
- quando a autorização com o mesmo vínculo já foi usada.

A autorização é conferida de novo em três pontos:
- em `ExecutionStore.claim`: um filho com autorização vencida, revogada ou usada não é reservado;
- em `process_records`, antes de chamar o host;
- no host, em `plan_record.rs`: ação `gravar_plano`, mesmo sha, destinos exatamente iguais ao repositório e ao Zion, dentro do prazo e de uso único por `grants/<id>`, criado com `create_new` em modo 0600.

A gravação do plano (D10) deixou de exigir clique. Quando o pedido autoriza `gravar_plano` e não há pausa de
aprovação, ela sai sozinha com `requested_by="pedido"`. A ação "grave o plano" continua disponível e deriva uma
autorização com origem `dono`.

**Contas pelo Cofre (D11).** Para a Oficina, uma conta é o slug de uma conexão do gateway com credencial no Cofre.
O grafo só declara `usar_conta` em nós `ler` e `comparar`, com a conta em `contas`, e apenas para contas que
aparecem em `contas_autorizadas` do acordo; o validador recusa os demais casos. A verificação usa o próprio
gateway (`GatewayAccess`). Primeiro confere se a conexão está habilitada e se há credencial cifrada; depois faz
um `GET` no healthcheck com `source="oficina"`.

O resultado vira um estado:
- 2xx dá `ok`;
- 401 ou 403 dá `pendente`, com "A conta conectada não tem acesso ao alvo (HTTP 403).";
- serviço inacessível dá `espera`.

Só o estado e o slug chegam à Oficina. O executor recebe `contas: [{conexao, autorizacao}]`, sem nenhum segredo.

A rede só é consultada em quatro situações:
- quando a versão da conexão mudou: hash do slug, da base, da referência e do `updated_at` da credencial;
- quando o dono pediu uma nova verificação;
- quando o recuo terminou (`pendencia_reverificar_s` dobrando até `pendencia_reverificar_max_s`);
- quando o cache passou de `acesso_validade_s`.

**Pendências da raiz.** Existe uma pendência aberta por raiz, causa e alvo, com causa `credencial`, `pausa` ou
`acordo_expirado`. Os nós que dependem dela ficam em `aguardando`. Os ramos livres seguem. O aviso é um só,
agrupado e com chave de deduplicação: "Conecte no Cofre de serviços: <conta> (para a, b). <livre> segue em andamento.
Retomo sozinho quando o acesso for conferido.". Quando o acesso passa a `ok`, a pendência é resolvida e os nós
voltam a `pendente` sem ação do dono.

O dono pode responder de duas formas:
- pelo chat: "pronto", "já conectei" ou "verifique" para verificar; "não vou conectar" para recusar; "pode seguir" para liberar uma pausa; "revogue a conta X";
- pelos botões do cartão: `POST /tasks/{id}/planner/pending`.

Cada resposta vale uma vez por `submission_id`, preso à versão da pendência. Um reenvio idêntico devolve o mesmo
resultado. Uma resposta atrasada, de versão antiga ou dada depois do prazo recebe 409.

Quando o prazo (`pendencia_prazo_h`) vence ou o dono recusa, os nós dependentes fecham como `incompleto`. O nó
final aceita dependências incompletas e recebe a lacuna com o motivo. A entrega sai como "Entrega parcial: …".

**Revogação.** "Revogue a conta X" cria uma nova versão do acordo sem o item e registra `revogacoes`. A revogação:
- revoga as autorizações;
- pede a parada dos filhos que usavam a conta;
- fecha esses nós como `incompleto`;
- cancela as pendências e gravações que dependiam do item.

Uma resposta que chega depois da revogação é descartada.

**Cancelamento.** Cancelar revoga as autorizações e pede a parada dos filhos. O cancelamento só é declarado
completo ("Cancelamento concluído…", aviso único) quando não resta nenhuma tentativa ativa. Enquanto isso,
`next_return` fica em `cancelando`. Se o host já tinha feito uma gravação antes do cancelamento, ela fica
registrada como `gravado` com `efeito_em_curso`; ela não é escondida.

**Concorrência.** `advance_root` só avança com `pg_try_advisory_xact_lock` da raiz. As respostas do dono esperam o
lock bloqueante. Despachos, autorizações, pendências e avisos têm chaves únicas, e repetir uma volta não duplica
nada.

**Constantes** (`[crew_stage]` no `neo.toml`): `acordo_validade_h=72`, `pendencia_prazo_h=24`,
`pendencia_reverificar_s=60`, `pendencia_reverificar_max_s=1800`, `acesso_validade_s=600`,
`autorizacao_prazo_min=120`.

**Desktop.** O cartão do Planejador lista as pendências abertas. Cada uma mostra o motivo, a última verificação,
os nós que aguardam, o prazo e os botões de decisão (`crew.answerPending`). Também passa a mostrar os estados
`aguardando`, `incompleto` e gravação `cancelado`. O comando Tauri `planner_pending` encaminha a resposta ao Core.

**Limites conhecidos.**
- Na P6, a conta é um pré-requisito conferido pelo Core. O executor só recebe o slug e o id da autorização. O uso
  real do conector pelos bots fica para a P7/P8.
- Depois de uma recusa, o ramo fecha como `incompleto`. A "alternativa dentro do acordo" não foi implementada.
- A gravação no Zion continua dependendo de `office_plan_save`, que está na branch `oficina/plan-save` do
  `zion-memory-mcp`, ainda não implantada.

**Verificação local.** O ambiente é o Postgres 16 descartável em `127.0.0.1:55434`. O banco `etapa_p6` foi criado
a partir do modelo `etapa_p4`, e o `alembic upgrade st5e6f7a8b9c` rodou com `DATABASE_URL_SYNC` apontando para ele.
As tabelas do Cofre e do gateway vieram de `python scripts/cofre_tabelas_descartavel.py
postgresql://neo@127.0.0.1:55434/etapa_p6`, que aplica só as quatro migrações delas e nunca deve rodar contra a
produção.

Os testes usam:
- o Cofre real (Fernet com chave gerada no teste);
- o gateway real;
- um serviço HTTP local que responde 200 só ao `Bearer` da credencial sintética e 403 a qualquer outro.

| Aceite | Teste |
| --- | --- |
| Login ausente antes da primeira tarefa, dois ramos dependentes e um livre: um aviso, o ramo livre avança e o resto retoma sozinho quando o acesso é conferido; a reserva recusa autorização vencida; o segredo não aparece em nenhuma linha do banco fora do Cofre | `test_login_ausente_um_aviso_ramo_livre_e_retomada_automatica` |
| Conta errada (403): pendência com o motivo, sem nova consulta sem mudança; "pronto" duplicado conta uma vez; recusa fecha os ramos como `incompleto` e a entrega sai parcial | `test_conta_errada_pronto_duplicado_e_recusa` |
| Prazo vencido: resposta atrasada é recusada, conectar depois não reabre o ramo, aviso único de prazo e nenhuma autorização | `test_prazo_vencido_fecha_o_ramo_sem_conceder_nada` |
| Permissão revogada: novo acordo sem o item, autorizações revogadas, filhos param, reserva recusada, resposta atrasada descartada | `test_permissao_revogada_para_tentativas_e_invalida_autorizacoes` |
| Dois executores concorrentes: um despacho por nó, duas autorizações, uma pendência, um aviso; duas respostas simultâneas à mesma pendência dão 200 e 409 | `test_dois_executores_concorrentes_nao_duplicam_nada` |
| Pausa antes de `usar_conta`: nenhuma consulta à conta até o dono liberar | `test_pausa_antes_de_usar_a_conta_nao_consulta_ate_liberar` |
| Acordo vencido: nada é despachado até o dono renovar | `test_acordo_vencido_nao_despacha_e_renova_pelo_dono` |
| Gravação pela autorização do pedido, sem clique, e revogação antes do efeito cancela a gravação | `test_gravacao_pela_autorizacao_do_pedido_e_revogacao_antes_do_efeito` |
| Cancelar só se declara completo depois de confirmar as tentativas | `test_cancelar_confirma_tentativas_antes_de_declarar_completo` |

Resultados:
- `test_planner_p6`, `test_planner_run`, `test_planner`, `test_stage` e `test_planning`: 41 aprovados.
- Suíte `tests/crew` com a entrega: 121 aprovados, 1 pulado e as mesmas 6 falhas da linha de base (`test_bot_access` e `test_bot_routines`, sem tabelas gerais no banco descartável).
- `crew-host`: 8 testes aprovados, incluindo `grant_covers_exact_content_targets_and_is_used_once`.
- Desktop: `tsc`, `vite build` e `cargo check` passaram.

Comandos para repetir:

```bash
cd neo-core
CREW_STAGE_TEST_DSN=postgresql+asyncpg://neo@127.0.0.1:55434/etapa_p6 \
CREW_F2_TEST_DSN=postgresql+asyncpg://neo@127.0.0.1:55434/etapa_p6 \
  /Users/usuario/Documents/projects/neo/neo-core/.venv/bin/python -m pytest \
  tests/crew/test_planner_p6.py tests/crew/test_planner_run.py tests/crew/test_planner.py \
  tests/crew/test_stage.py tests/crew/test_planning.py -q
cd ../neo-desktop-tauri/src-tauri && cargo test --locked -p crew-host
```

### E2E nativo da P6 em 16/12/2026

**Ambiente.** O teste rodou no app isolado `Neo Oficina E2E.app`, com o binário de desenvolvimento do worktree e
`HOME` próprio. O restante do ambiente:
- Core de teste em `:18034`, rodando do worktree;
- Postgres `oficina_p6` em `:55435`;
- Zion de teste em `:17077` (escrita) e `:17078` (leitura);
- bots Claude reais no host do Mac;
- serviço sintético em `:18090`, que responde 200 só ao `Bearer` da credencial certa, 403 a qualquer outro, e
  registra cada chamada sem o segredo.

A conexão `servico-e2e` e as credenciais (certa e errada, ambas sintéticas) foram cadastradas pela API do Cofre e
do gateway, como o painel faz. O pedido de todas as raízes está em `pedido-a.txt`: três leituras independentes,
duas delas com a conta `servico-e2e`, e a gravação no neo e no Zion.

**Defeitos achados e corrigidos.** Todos têm teste que falha antes e passa depois.

1. **Intake omitia `usar_conta`** quando o tema do plano era credencial ou Cofre (`fai_20261216_dajt`). O envio
   inteiro falhava com "O nó usa uma conta que o pedido não autorizou". A correção é uma regra no `PROMPT` do intake
   com exemplo, e o alvo só vem de `sala.contas`. A régua P3b ganhou cinco casos (`conta-tema-credencial`,
   `conta-gravacao-e-ramo-livre`, `conta-servico-e2e`, `conta-so-tema`, `conta-negada`). Ela saiu de 32/34 e 33/34
   para 35/35 em três rodadas, e o pedido do E2E autoriza 4/4.
2. **O grafo punha `gravar_plano` nos `effects` do nó consolidar.** A recusa era genérica, e o modelo repetia o
   erro em 2/2. A correção é uma linha no `GRAPH_PROMPT` e uma recusa específica em `validate_proposal`
   ("tire gravar_plano de effects no nó …"). Depois dela, o grafo saiu certo na primeira tentativa em 4/4.
3. **Contrato Core → host.** O Core passou a mandar `step.contas`, mas o `PanelStep` do host tem
   `deny_unknown_fields`. O host recusava com "Despacho da consulta inválido", e a tentativa ficava `unknown` para
   sempre. A classe do defeito: recusa explícita do início tratada como "talvez começou". A correção tem dois lados:
   - o host aceita `contas` tipado (`AccountGrant`, `valid_accounts`, no máximo 4);
   - o Core trata a recusa como `HostRefused`, grava `inicio_recusado` e, se o Mac não tem diário da tentativa,
     marca `failed` com o motivo. O nó volta com um despacho novo.
4. **Cancelamento preso.** Uma tentativa `unknown` sem diário no Mac deixava a raiz em `cancelando` para sempre. Na
   correção, `reconcile` com parada pedida e diário ausente marca `cancelled`.
5. **A autorização sobrevivia à tentativa.** `usar_conta` ficava `ativa` depois da entrega até vencer (2 h). A
   correção é `planner_guard.close_attempt`: ao fim da tentativa, a autorização fecha como `usada` se a tentativa
   entregou, `revogada` se falhou, sumiu ou recebeu parada (prazo do passo, grafo refeito), e `expirada` se já
   tinha vencido.
6. **O relato do cancelamento dizia "Nenhum efeito tinha ocorrido"** depois de leituras com a conta. O relato só
   contava gravações. Na correção, `planner_guard.account_uses` entra nos efeitos: "acesso à conta X por nó", para
   toda tentativa iniciada com autorização de conta.

**Execuções no Desktop.** As evidências estão em `/Users/usuario/Neo/crew/verificacoes/planejador-v3/p6/`, como
`<rótulo>.ax.txt`, `<rótulo>-prova.json` e `<rótulo>.png`.

| Raiz | Cenário | Resultado |
| --- | --- | --- |
| A4 `937c0cd8` | Login ausente → conta errada → conta certa → entrega → gravação | Login ausente (`20-login-ausente`): 1 aviso ("Conecte no Cofre de serviços: servico-e2e (para ler_saude, ler_limites). ler_cofre segue em andamento…"), 1 pendência, `ler_cofre` entregue, nenhuma autorização, nenhuma chamada de rede. Conta errada (`21-conta-errada`): 1 chamada (403), "A conta conectada não tem acesso ao alvo (HTTP 403).", nenhum aviso novo, nenhum despacho. Conta certa (`22-retomada-automatica`): retomada sem clique em ~10 s, 1 chamada (200), pendência resolvida, duas autorizações presas a `no:1:<nó>:d0`, `contas` sem segredo, e o Mac aceitou os despachos. Entrega (`23-acompanhamento`): "Plano pronto (revisão 2)", gravação automática pela autorização do pedido ("Plano gravado e conferido no destino pedido.") em `repo/docs/oficina-planos/…-937c0cd8.md` e no Zion de teste (`pln_20261216_3mbu`), e `gravar_plano` `usada`. Expôs o defeito 5. |
| A5 `9aec04a7` | Conta já conectada | Nenhuma pendência e nenhum aviso. Depois da entrega, as duas autorizações fecharam como `usada` (correção 5 conferida no Desktop). O `consolidar_plano` ficou na fila pela trava de cota (Claude em 87%, `quota_hold_pct = 85`) e o trabalho foi cancelado pelo cartão. Expôs o defeito 6. |
| A6 `b3d8df1c` | Recusa pelo botão e resposta duplicada | "Recusar" (`41-a6-recusa`): pendência `recusada`, `ler_saude` e `ler_limites` `incompleto` com "O dono recusou a pendência de servico-e2e.", nenhuma chamada de rede, nenhuma autorização. Duplicada (`42-a6-duplicada.txt`): o reenvio com o mesmo `submission_id` devolve o mesmo resultado (1 linha em `crew_planner_answer`); respostas novas, na versão antiga ou na atual, recebem 409. Cancelada com a tentativa ainda na fila: "Cancelamento concluído…", sem efeito, o que está certo, porque nada começou. |
| A7 `595cb179` | Revogação durante a execução | "revogue a conta servico-e2e", endereçado à raiz pelo cartão (`61-a7-revogada`): acordo r2 com `revogacoes`, as duas autorizações `revogada`, a tentativa em execução (`ler-saude`) e a da fila (`ler-limites`) paradas e `cancelled`, e os nós `incompleto` com "A permissão de usar servico-e2e foi revogada pelo dono.". Cancelamento (`62-a7-cancelada`): "Efeitos que já tinham ocorrido: acesso à conta servico-e2e por ler-saude." (correção 6 conferida no Desktop). |

As raízes A–A3 (`raiz-a*.txt`) são as rodadas que expuseram os defeitos 1 a 4 e foram canceladas. A A2 conferiu a
correção 4 no Desktop.

O prazo vencido (24 h) e os dois executores concorrentes não foram repetidos no Desktop. Eles ficam cobertos por
`test_prazo_vencido_fecha_o_ramo_sem_conceder_nada` e `test_dois_executores_concorrentes_nao_duplicam_nada`.

**Segredo.** A varredura cobriu:
- `pg_dump --data-only` de `oficina_p6` (1,29 MB);
- `core.log`, `desktop-native.log`, os logs dos dois Zion, `servico.log` e `vite.log`;
- `p6/home`, incluindo as 9 pastas de execução do host;
- `zion-data`, `repo`, `node-e2e` e as provas.

Nenhuma ocorrência das duas credenciais sintéticas, inteiras ou no trecho de 24 caracteres do meio. O controle
positivo achou 1/1. No banco, o segredo só existe cifrado na linha do Cofre.

Toda chamada ao serviço partiu da sonda do Core. Os bots não chamam o serviço, porque o uso real do conector fica
para a P7/P8.

**Observações sem correção nesta fase.**
- O Desktop não mostra no chat os avisos do `@planejador`, que são gravados uma vez em `crew_message`. Isso vem
  desde a P4. O dono acompanha pelo cartão.
- O cartão esconde a trava de cota: mostra "Executando · 3 de 4 tarefas prontas" enquanto o último nó espera a cota
  do Claude, sem dizer o motivo nem o horário.
- Depois da revogação, o cartão mostra só "Executando · acordo r2 · 0 de 4 tarefas prontas". Não diz que a conta
  foi revogada nem que dois nós fecharam incompletos.
- Os botões do cartão aparecem como pílulas claras, com o rótulo difícil de ler. O mesmo acontece nos cartões da
  P5.
- A pendência resolvida mantém em `payload.verificacao` a última verificação com falha; a verificação ok fica em
  `resolution`.
- O Cofre devolve `hint` com os 4 últimos caracteres do segredo. Isso é desenho anterior do Cofre.

**Testes depois das correções.**
- `tests/crew`: 96/96. São 89 no `etapa_p6` e os 7 de `test_bot_access` e `test_bot_routines` numa cópia de
  `oficina_native_checks`, que tem as tabelas da Agenda e do File Store que faltam no `etapa_p6`.
- `crew-host`: 9 aprovados, incluindo `step_with_accounts_from_the_core_parses_and_is_checked`.
- O build de desenvolvimento do Desktop passou.

Os testes novos e os estendidos:

| Defeito | Teste |
| --- | --- |
| 3 | `test_inicio_recusado_pelo_mac_vira_falha_e_o_no_volta` (também confere `revogada` na tentativa recusada) e `step_with_accounts_from_the_core_parses_and_is_checked` |
| 4 | `test_cancelar_com_tentativa_que_o_mac_nao_recebeu` |
| 5 | `test_login_ausente_um_aviso_ramo_livre_e_retomada_automatica` (`usada` e `expirada` depois da entrega) e `test_parada_por_prazo_fecha_a_autorizacao_da_tentativa` |
| 6 | `test_cancelar_confirma_tentativas_antes_de_declarar_completo` (só a tentativa iniciada entra no relato) |
| 2 | caso `record` em `test_planner.py::test_grafo_recusado_volta_ao_planejador` |

### P7: implementação, revisão e correção no worktree

O cartão mostra a espera por cota com provedor e horário a partir da mesma medição que impede a reserva.
Mostra também a conta revogada, o motivo das tarefas incompletas e os efeitos conhecidos de um cancelamento
(\`fai_20261216_thig\`). Para implementação, mostra o commit e o destino, os testes desse commit e as evidências da revisão.

Quando o plano fica pronto, o Core reserva um worktree para aquele objetivo e confirma a base e os perfis no Mac.
A autorização de escrita do pedido gera uma concessão por tentativa. O host grava o commit, executa a suíte cadastrada
numa cópia sem rede, e só aceita a revisão independente se a suíte tiver passado nesse mesmo SHA. Um teste com saída
diferente de zero ou um pedido de correção da revisão volta ao autor até o limite configurado. A entrega exige evidência
por critério da carta. Mudar o objetivo invalida as provas dependentes e solicita a parada da versão anterior. Uma resposta
perdida é resolvida no diário e no Git do Mac. Um commit recuperado ainda precisa passar pelos testes e pela revisão.

Para usar o fluxo em uma sala de teste, o \`host.json\` privado do Mac precisa registrar o repositório, os perfis de Claude
e Codex e uma entrada em \`planner_verifications\` para o par \`domain\`/\`repo\`. O campo \`commands\` contém os comandos de
teste escolhidos para o repositório, como \`["/usr/bin/grep -Fx correto answer.txt", "test -f migration.sql"]\` no piloto.
Os comandos vêm do cadastro do host e a suíte fica vinculada ao despacho. O fluxo entrega o branch \`crew/<tarefa>\`
e o worktree correspondente. Efeitos externos protegidos, inclusive aplicar uma migração, ficam fora dessa receita.

O [piloto controlado](../../../../verificacoes/planejador-v3/p7/piloto.json) usou Postgres descartável, rotas reais da
Oficina, o binário \`control_fixture\` do host no Mac e respostas determinísticas no ACP. A resposta do planejamento
também foi fornecida pela bancada. Em duas raízes, a primeira escrita chegou ao host, o Core perdeu a confirmação e
reconciliou o mesmo despacho. Um teste falhou, a correção gerou outro commit e os dois testes e a revisão passaram
nesse commit. No pedido comum a raiz foi entregue. Com “pare antes de aplicar a migração”, a raiz aguardou no marco:
o arquivo existia no worktree, e a árvore principal continuou no SHA de base. Nenhum provedor real ou Zion real
foi usado pelo piloto.

A suíte Python também cobre mudança de objetivo, tentativa de reutilizar prova antiga, corrida de cancelamento e
limite de correções. O teste do host recupera um commit após a interrupção entre a escrita e o registro da conclusão,
rejeita SHA divergente e verifica a parada que chega antes do despacho. O piloto com bots reais pela interface
continua previsto para a P8.

### P8: piloto com bots reais no Desktop isolado

O Desktop de desenvolvimento rodou com perfil próprio, Core e Zion em loopback, Postgres descartável e
Claude e Codex reais. A trava de cota permaneceu em 85%. O Neo cadastrado na sala foi usado para leitura.
Cada cenário de escrita usou um repositório descartável separado, sem remoto.

- **A, investigação.** O primeiro envio foi recusado ao montar a revisão independente com dois executores.
  O prompt passou a orientar que um bot consolide e o outro revise o consolidado. O reteste fechou a leitura
  em nove tentativas, incluindo as voltas da consolidação, e publicou uma entrega de plano. O Neo ficou no SHA
  cadastrado para leitura.
- **B, implementação.** Com a conversa fechada, a queda do Core deixou a escrita como desconhecida enquanto o
  Desktop estava suspenso. Após a reconexão, o Core leu o mesmo diário e recuperou o commit. A suíte inicialmente
  encontrou uma falha do sandbox do macOS, antes de entrar no teste Python. O ajuste libera metadados de diretórios
  pais do runtime, com a leitura de conteúdo ainda limitada aos caminhos já cadastrados. No reteste, o arquivo de
  teste ficou intacto, o host confirmou a execução do teste e Codex aprovou o mesmo SHA. A integração por avanço
  direto foi feita exclusivamente em \`p8-laboratorio\` e o teste voltou a passar no destino.
- **D, login.** O trabalho exibiu uma pendência de \`p8-servico\` e concluiu o ramo livre. A pendência sobreviveu ao
  reinício. Cadastrar a credencial sintética pelo Cofre fez sair uma única chamada de saúde e o plano foi entregue
  automaticamente. O cartão também exibiu, ao restaurar a raiz da P6, o nome da conta revogada e os dois motivos
  de tarefas incompletas.

As cartas legadas da P1 e P2 foram abertas no Desktop. A da P2 manteve os papéis e bloqueios existentes.
A sala recusou voltar ao fluxo anterior enquanto havia trabalho em andamento. A regra permite a troca depois
de pausar as raízes e reconciliar os despachos e gravações que ainda estejam ativos.

As provas estão em \`/Users/usuario/Neo/crew/verificacoes/planejador-v3/p8/\`, incluindo estados do Core antes e depois
do reinício, capturas de acessibilidade e \`metricas.json\`. O tempo ativo é a união dos intervalos das tentativas no
Mac. O restante inclui espera por conta, capacidade do Mac, interações de teste e tempo do agendador.
Custo monetário por cenário indisponível.

- **C, migração.** A primeira tentativa de revisão pediu provas do aviso e da proteção da migração que existiam
  no Core, mas não estavam no material do revisor. O despacho passou a anexar o recibo dos testes do mesmo SHA,
  o aviso registrado e o efeito ainda bloqueado. A revisão seguinte apontou defeitos reais num fluxo auxiliar
  de migração que os bots escreveram no repositório descartável. O agendador respeitou o limite de correções.
  O reteste focado produziu apenas \`migrations/001_eventos.sql\` no commit \`6109f9b0c30c\`, confirmou o teste e
  a revisão independente e mostrou o aviso e a pausa no cartão. A tabela permaneceu ausente. Ao responder
  “pode seguir”, o Desktop mostrou que não havia pendência que aceitasse a decisão. O Planejador ainda não
  oferece aprovação presa ao SQL e retomada do efeito protegido nesse caminho (\`fai_20261217_t896\`).
- **Retorno ao fluxo anterior.** Depois de pausar os trabalhos restantes e reconciliar os despachos, a mesma
  sala aceitou desativar o Planejador. Um pedido enviado do Desktop ao Claude pelo fluxo anterior encerrou
  com “OK”. O Planejador foi reabilitado apenas nessa sala de teste.

Os cenários concluídos por versão tiveram um único evento de entrega. Tempos de parede dos retestes concluídos:
A, 374 s; B, 221 s; D, 183 s. O reteste C3 alcançou o marco protegido e a resposta de liberação foi recusada.
A P8 permanece aberta. O bloqueio de retomada impede declarar a entrega final da migração.

Na conferência visual da cota, o Desktop exibiu a hora de liberação e manteve o despacho na fila sem início.
O valor de 87% foi semeado somente numa cópia separada (**oficina_p8_visual**), com a mesma trava de 85%.
Na execução com bots reais, as últimas amostras foram 15% de Claude e 38% de Codex no maior medidor exibido
de cada provedor. A cópia visual também exibiu o motivo da revogação restaurada da P6.

Verificação automatizada no fechamento: 102 testes da Oficina, 10 testes do host do Mac, TypeScript e bundle
Vite. O build do Desktop usou o perfil de desenvolvimento.

#### Reteste C4 da migração no Desktop

O Core abriu uma pendência para o arquivo SQL do commit testado e revisado, ligada à revisão do objetivo e ao
destino cadastrado. O host lê o SQL desse commit e reconfirma o recibo da suíte e a aprovação do revisor.
A aplicação usa o PostgreSQL descartável configurado por domínio e repositório em `crew_stage.migration_targets`.
O destino indica `name`, `path` e `dsn_env`. O DSN fica no ambiente do Core e aponta para um banco isolado em
loopback com uma conta sem privilégios administrativos. A aplicação e o recibo são gravados na mesma transação.

Com Claude e Codex reais, o cenário C4 chegou à pausa em 103 s. O teste cadastrado e a revisão independente
confirmaram `migrations/001_eventos.sql` no commit `e5e5f4ddec43`. A tabela e o recibo ainda estavam ausentes.
O mesmo cartão preservou a pendência após reiniciar o Core. A resposta “pode seguir” foi enviada pelo chat a
partir do cartão e a entrega saiu cerca de 2 s após a aprovação, com 257 s de tempo de parede.

O banco isolado confirmou a chave primária `id` de `eventos_p8` e uma inserção de prova revertida. Houve um
recibo de aplicação e um evento de entrega. Reprocessar o SQL aprovado devolveu o recibo original sem nova
aplicação. A trava ficou em 85%, com os maiores medidores observados em 16% no Claude e 38% no Codex.
As evidências do cartão, do Core e do banco estão em
`/Users/usuario/Neo/crew/verificacoes/planejador-v3/p8-retomada/`. A P8 foi verificada localmente, sem push
nem instalação.
