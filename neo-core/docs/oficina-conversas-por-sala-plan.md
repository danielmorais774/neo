# Oficina · Conversas por sala

Proposta de design e implementação · Revisão 2 de 17 de dezembro de 2026 · sessão contínua por bot, **Responder** e **Tirar dúvida**

## O que muda no dia a dia

Uma sala reúne o projeto, seus bots e seus recursos. **Nova conversa** abre um assunto com chat e etapas próprios dentro dessa sala. A lista de conversas permite voltar a qualquer assunto com seu histórico, contexto e andamento.

Dentro de uma conversa, cada bot mantém **a mesma sessão do Claude Code ou do Codex do começo ao fim**, como o OpenBot faz por canal. Trocar de conversa troca as sessões. Uma conversa nova começa com sessões novas para cada bot, e voltar a uma conversa retoma as sessões dela. **Responder** destaca uma mensagem de bot no envio. **Tirar dúvida** abre uma sessão avulsa sobre uma mensagem, sem entrar no contexto da conversa.

Hoje, **Nova conversa** grava um horário de corte no contexto da sala. As mensagens antigas continuam na tela, e o chat usa o corte para selecionar o que envia aos bots. Uma conversa persistente permite alternar entre dois assuntos e retomar o contexto de cada um. [Configurações da sala](../../neo-desktop-tauri/src/components/CrewRoomSettings.tsx#L12) · [Contexto do chat](../core/crew/panel.py#L142)

## Mapa de alto nível

```mermaid
flowchart TB
    R["Sala Neo · projeto"]
    S["Recursos da sala<br/>Bots · instruções · arquivos · repositórios · Zion"]
    R --- S
    R -->|"abrir ou retomar"| A["Conversa · Refatorar a busca"]
    R -->|"abrir ou retomar"| B["Conversa · Investigar erro de login"]
    A --> H1["Histórico e contexto da refatoração"]
    A --> E1["Etapas e trabalho do Planejador"]
    B --> H2["Histórico e contexto do diagnóstico"]
    B --> E2["Etapas, quando necessárias"]
    E1 --> T1["Execução da tarefa · worktree Git"]
    E2 --> T2["Execução da tarefa, se solicitada"]
    T1 -.->|"resposta e progresso"| A
    T2 -.->|"resposta e progresso"| B
```

A conversa da sala é a unidade de contexto e retomada. A sala é a unidade de configuração do projeto. A tarefa raiz é a unidade de execução e já pode ter seu próprio worktree. [Worktrees da Oficina](oficina-orquestracao-plan.md#64-workspace)

## Como um programador usaria

| Situação | Ação | Resultado |
| --- | --- | --- |
| Surgiu um erro de login enquanto uma refatoração está rodando | Abrir **Nova conversa** na sala Neo | O diagnóstico começa com chat vazio e os recursos do projeto disponíveis. O andamento da refatoração segue na conversa de origem. |
| A revisão pediu mais um teste da refatoração | Retomar **Refatorar a busca** | A conversa recupera a discussão, e o painel **Etapas** mostra a implementação e o parecer. |
| Preciso entender uma função para concluir o diagnóstico | Perguntar no chat do diagnóstico | A resposta faz parte daquela investigação. Criar etapas é opcional. |
| A investigação virou uma correção | Pedir a correção na conversa do diagnóstico | A tarefa e suas etapas aparecem junto da investigação que as originou. Se houver escrita, a execução usa o worktree da tarefa. |
| Vou trabalhar no projeto Forno Azul | Abrir a sala **Forno Azul** | Posso abrir ou retomar uma conversa com os bots, repositórios, instruções e memória daquele projeto. |
| O revisor apontou um risco três mensagens atrás e quero que o autor trate dele | **Responder** na mensagem do revisor | O envio leva a citação destacada. O bot sabe exatamente de qual mensagem se trata, mesmo que ela tenha sido compactada. |
| Não entendi um termo numa resposta e não quero desviar a conversa | **Tirar dúvida** na mensagem | O bot responde numa sessão avulsa, abaixo da mensagem. Nenhum bot recebe essa troca nos próximos turnos, a menos que eu a traga para a conversa. |

## Primeira versão

| Nível | O que pertence a ele |
| --- | --- |
| **Sala** | Domínio e memória coletiva do Zion, bots, instruções, notas da sala, arquivos, repositórios e limites de execução. |
| **Conversa da sala** | Identidade e título, mensagens, resumo e corte de contexto, a sessão de cada bot, etapas, cartões e objetivos do Planejador que nasceram ali. |
| **Execução** | Estado da tarefa, agentes, resultados, repositório selecionado e worktree quando a tarefa envolve escrita. Resultados e pendências apontam para a conversa de origem. |

**Fluxo no Desktop.** No cabeçalho da sala, o usuário vê o nome da conversa atual, o seletor de conversas e **Nova conversa**. O botão cria e abre uma conversa com chat e Etapas vazios e um nome provisório que o usuário pode editar no seletor. A nova ação substitui o atalho homônimo nas configurações da sala. Ao voltar à sala, o Desktop abre a última conversa usada naquele dispositivo, com **Geral** como padrão. O seletor sinaliza **Em andamento** e **Resposta nova** por conversa. **Arquivos**, **Configurações da sala** e **Zion** são recursos da sala.

**Trabalho em andamento.** Alternar de conversa só troca a tela. A execução continua, e o Core registra respostas, cartões e estados na origem, inclusive com o Desktop fechado. Se um comando do Planejador vier sem referência a um cartão, o Core procura o trabalho dentro da conversa ativa. Se houver mais de um candidato, a pessoa escolhe pelo cartão. Um cartão informado explicitamente também precisa pertencer à conversa daquele comando. [Resolução de comandos do Planejador](../core/crew/planner.py#L452)

**Histórico.** Uma conversa nova tem o histórico vazio e recebe as instruções e fontes autorizadas da sala. Compactar ou excluir o histórico atua na conversa aberta e encerra as sessões dos bots dessa conversa. Excluir segue a confirmação existente. As etapas e seus controles continuam associados ao trabalho de origem.

**Memória dos bots.** A D9 da memória v2 se aplica a todas as conversas da sala. O conteúdo fica no escopo da sala e pode virar nota proposta para aceite ou estado da etapa. A extração de memória privada segue as regras da conversa direta com um bot. [D9 da memória dos bots](oficina-memoria-dos-bots-plan.md#decisões)

## Sessão do bot na conversa

Decisão de 17/12/2026, tomada depois da análise do OpenBot. O histórico de hoje manda só os últimos 6 turnos, cortados em 1200 caracteres, e cada turno abre uma sessão nova. Por isso o bot relê o repositório e perde o que já tinha lido. [Histórico atual](../core/crew/panel.py#L59) · [OpenBot: sessão por canal e agente](https://github.com/openbot-hub/openbot/blob/a92dade9041b1c0992a1c01ba7ab36c3d2eba02c/src/backend/migrations/0018-channels.ts#L34-L48)

- **Chave.** Existe uma sessão ativa por `(conversa, bot)`. A primeira mensagem do bot na conversa abre a sessão, e as seguintes retomam o mesmo ID, com `session/resume` no Claude e `session/load` no Codex. Uma conversa nova começa com sessões novas, e voltar a uma conversa retoma as sessões dela.
- **O que vai em cada turno.** Na abertura, o bot recebe instruções e fontes da sala, o resumo da conversa e o histórico recente. Nas retomadas, recebe só o que mudou desde a última entrega para aquela sessão: as mensagens do usuário e as respostas dos outros bots, pelo cursor `delivered_through`. O Core monta o pacote e avança o cursor só quando a entrega é confirmada. Os limites de turnos e caracteres saem do `neo.toml`.
- **Fim da sessão.** A sessão é encerrada, e o próximo turno abre outra com o pacote de abertura, quando: o histórico da conversa é compactado ou excluído; o perfil, o provedor ou o modelo do bot muda; ou a retomada falha (sessão ausente ou erro do adaptador). Na falha, o Core registra um aviso na conversa e não tenta retomar de novo. Uma sessão não esquece o que recebeu, então só uma sessão nova tira algo do contexto.
- **Pasta estável.** O chat continua em leitura. Cada sessão usa a mesma pasta da cópia do repositório do começo ao fim, porque o Claude Code encontra a sessão pelo `cwd`. Se a base do repositório mudar entre dois turnos, o host reexporta a cópia na mesma pasta e o pacote informa o commit anterior e o novo. Hoje cada turno cria `panel-{assignment_id}`. [Pasta da consulta](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/panel.rs#L345)
- **Zion.** A sessão do Zion nasce com a do provedor e é reaproveitada nas retomadas, como na retomada aprovada. Hoje a consulta exige uma sessão recém-criada. [Vínculo atual](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/panel.rs#L384) · [Retomada](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/resume.rs#L219)
- **Um turno por sessão.** Uma mensagem para um bot que ainda está respondendo na mesma conversa espera na fila daquela sessão. O mesmo bot pode responder em conversas diferentes ao mesmo tempo.
- **Bot com cérebro do Neo.** Não tem sessão de provedor e recebe sempre o pacote de abertura.
- **Execuções.** Trabalhos com escrita, como `solo`, `build_review` e passos de etapa, continuam com sessão e worktree próprios. A sessão contínua vale para o chat da conversa.
- **Medição.** O diário registra, por turno: ID da sessão, se abriu ou retomou, tokens de entrada, tokens lidos do cache, custo e tempo. A comparação separa as retomadas dentro do prazo do cache das retomadas depois dele, porque a segunda reescreve a sessão inteira no cache.

### Responder

- O usuário escolhe uma resposta de bot e escreve com ela citada. O envio leva `reply_to`, com o ID da tarefa `panel_answer` do bot ou da `crew_message` da síntese. O Core confere dono, sala e conversa, e lê o texto citado do banco. O texto enviado pelo cliente não entra no pacote.
- O pacote destaca a citação como "Em resposta a <bot>, <horário>". Se a mensagem já foi entregue àquela sessão, vão a referência e o começo do texto. Se é anterior à sessão ou a uma compactação, vai o texto inteiro, até o limite do `neo.toml`. O Core decide pela posição da mensagem e pelo cursor da sessão.
- Uma resposta citada sem menção vai para o bot autor. Com menção, segue a menção. A regra fica no código do roteamento.

### Tirar dúvida

- Fica no menu de qualquer mensagem. Abre uma sessão avulsa, só de leitura, com o bot autor por padrão. Ela recebe a mensagem citada inteira, os últimos turnos da conversa e as instruções da sala, e não toca a sessão contínua de nenhum bot.
- A resposta aparece numa sub-thread recolhível abaixo da mensagem. O turno grava `aside_of` com a referência da mensagem.
- A dúvida fica fora do pacote de todos os bots, do resumo da compactação e da extração de memória (D9) até o usuário escolher **Trazer para a conversa**. Nesse momento, ela entra uma vez no próximo pacote de cada sessão. Desfazer depois disso exige sessões novas.
- Uma dúvida pode rodar enquanto a conversa tem um turno pendente.

## Implementação

Antes da F1, conferir a base do Core e do Desktop. Há trabalho da Oficina em andamento nos mesmos arquivos desta entrega. Usar uma revisão separada que já contenha as dependências de Etapas e Planejador e manter os commits da entrega separados das mudanças em andamento.

### F1 · Persistência e compatibilidade

- Criar `crew_room_thread` com `id`, `user_id`, `room_id`, `title`, `is_default`, `chat_context` e `created_at`. Garantir uma única conversa padrão por sala por restrição de banco, independente do título. A criação e a sincronização de salas provisionam **Geral** na mesma transação, inclusive quando houver chamadas concorrentes. O Core valida dono e sala ao resolver `thread_id`. Usar chaves estrangeiras compostas para garantir esse vínculo no banco.
- Dar a cada turno raiz da conversa um `thread_seq` crescente, atribuído com a linha da conversa travada. É o cursor do pacote de mudanças.
- Criar `crew_thread_session` com `user_id`, `thread_id`, `agent_id`, provedor, perfil e modelo, `provider_session_id`, sessão do Zion, pasta, `base_sha`, `delivered_through`, `status` (`active`, `ended`, `lost`), motivo do encerramento e horários. Um índice único parcial garante uma sessão ativa por `(conversa, bot)`.
- Adicionar aos turnos raiz `reply_to` (referência validada da resposta citada) e `aside_of` com `aside_promoted_at` para **Tirar dúvida**.
- Adicionar `thread_id` às tarefas raiz de `crew_task` e a `crew_stage`, com índices para listar por dono, sala e conversa. As tarefas filhas chegam à conversa por `root_id`. Uma etapa manual precisa de seu próprio `thread_id` porque pode ter `root_id` nulo. Uma etapa criada pelo Planejador herda o vínculo da raiz na mesma transação.
- Migrar as salas existentes para **Geral**, copiando `room.settings.chat_context` com seu corte e resumo. Vincular as raízes dos trabalhos da sala, inclusive turnos excluídos com chave reservada, e as etapas antigas. Conversas diretas ficam fora da migração, mesmo quando usam uma sala como fonte de contexto. Preservar IDs, revisões, atribuições, estados e sessões das execuções em andamento. Coordenar a troca da escrita com a migração e conferir que todas as raízes e etapas da sala estão vinculadas ao fim da transição.
- Resolver a conversa antes de criar a raiz. Uma continuação com origem verificável na Oficina herda a conversa da origem. Para trabalhos novos, usar a conversa solicitada ou **Geral** quando o cliente ou a origem não enviar `thread_id`. Rotinas e `claude_task` novo entram em **Geral**. Se uma retomada indicar outra conversa explicitamente, rejeitar o envio. O ajuste legado de suporte usa um `AgentJob` ligado ao bloco do chamado e segue por esse fluxo. [Retomadas do Claude](../core/crew/legacy.py) · [Rotinas](../core/crew/bot_routines.py) · [Ajuste de suporte](../core/suporte/ajuste.py)
- Preservar a chave `(user_id, submission_id)` e os fingerprints existentes. Em um reenvio, comparar a intenção com as regras atuais e validar separadamente a conversa resolvida contra o vínculo já gravado, inclusive nos caminhos concorrentes. Um pedido anterior à migração pode ser repetido em **Geral**. A mesma chave em outra conversa retorna `409`, e a chave de um turno excluído continua reservada. [Idempotência do chat](../core/crew/panel.py) · [Propostas de tarefa](../core/crew/store.py)

| Ponto de gravação | Origem do `thread_id` |
| --- | --- |
| [`panel.submit`](../core/crew/panel.py) | Conversa resolvida no envio de chat, painel e repasse. Rotinas usam **Geral**. |
| [`planner.submit`](../core/crew/planner.py) | Conversa do comando que cria a raiz. Usar o mesmo vínculo ao criar ou recriar a etapa do trabalho. |
| [`planning.py`](../core/crew/planning.py) | Conversa da etapa que despachou o passo da receita `planejamento`. |
| [`CrewStore.propose`](../core/crew/store.py) | Conversa do envio em `solo`, `build_review` e `plan_phase`. Em `resume`, herdar da raiz de origem quando o Core puder vinculá-la à sessão já validada do Zion. Uma sessão sem tarefa de origem na Oficina usa a conversa selecionada ou **Geral**. |
| [`StageStore.insert`](../core/crew/stage.py) | Conversa selecionada para Etapas manuais. Conversa da raiz para Etapas do Planejador. |

### F2 · Chat, Etapas e Planejador

- Sob `/api/v1/crew`, usar `GET` e `POST /rooms/{room_id}/threads` para listar e criar conversas, e `PATCH /rooms/{room_id}/threads/{thread_id}` para renomear. Aceitar `thread_id` na consulta de `GET /rooms/{room_id}/tasks` e `GET /rooms/{room_id}/stages`, e no corpo dos envios de chat, painel, tarefa, criação de etapa e ações de histórico da sala. Esses caminhos usam **Geral** quando o campo está ausente, exceto nas continuações com origem conhecida.
- Filtrar a lista em `CrewStore.tasks` e `StageStore.stages`, e o contexto em `chat_history`, `_chat_state` e `_delete_chat`. Montar o prompt com `chat_context` e os turnos da conversa da raiz. Entregas, repasses e pendências assíncronas continuam seguindo os IDs da tarefa e da raiz gravados no envio. [Chat da Oficina](../core/crew/panel.py) · [Rotas de etapas](../api/routes/crew_stage.py)
- Serializar mudanças de histórico por conversa. Ao gravar uma compactação, conferir se o contexto ainda corresponde ao que foi resumido e preservar os turnos posteriores ao corte. A exclusão afeta só as raízes de chat da conversa e seus registros dependentes. Manter o contrato de `POST /rooms/{room_id}/history` para clientes antigos. A ação `new` continua cortando o contexto em **Geral** nesses clientes. [Ações de histórico](../api/routes/crew.py)
- Em `planner._control_target`, filtrar a busca por trabalho aberto e a alternativa pelo último trabalho entregue. Conferir também dono, sala, conversa e bot quando o chat trouxer um cartão explícito. Nas ações feitas diretamente por um cartão, usar a conversa da própria raiz e conferir qualquer `thread_id` enviado pelo Desktop. [Planejador](../core/crew/planner.py) · [Rotas da Oficina](../api/routes/crew.py)
- Ao despachar uma resposta de bot, resolver a sessão ativa de `(conversa, bot)`. Mandar ao host o modo (`abrir` ou `retomar`), o ID, a pasta, a sessão do Zion e o pacote. Montar o pacote de abertura com resumo e histórico recente, e o de retomada com os turnos de `thread_seq` acima de `delivered_through`. Avançar o cursor e gravar o ID devolvido pelo host na mesma transação da entrega. Segurar o despacho enquanto a sessão tiver um turno em andamento.
- Encerrar as sessões da conversa ao compactar ou excluir o histórico, e a sessão do bot quando perfil, provedor ou modelo mudarem. Uma retomada devolvida como `lost` encerra a sessão e grava o aviso na conversa.
- Validar `reply_to`, resolver o texto citado pelo banco e aplicar o roteamento pelo autor. Criar a dúvida como turno com `aside_of`, despachado em sessão avulsa. Excluir as dúvidas não trazidas de `chat_history`, do pacote, da compactação e da extração de memória. A ação **Trazer para a conversa** grava `aside_promoted_at` e põe a dúvida no próximo pacote.
- Levar para o `neo.toml` os limites do histórico, da citação e do pacote, hoje fixos em `chat_history`.

### F3 · Sessão contínua no host

- Criar a pasta da sessão a partir de `(conversa, bot)` e reaproveitá-la nas retomadas. Reexportar a cópia na mesma pasta quando a base mudar, e devolver o commit anterior para o pacote. Remover a pasta quando a sessão terminar.
- No modo `retomar`, carregar a sessão com `session/resume` no Claude ou `session/load` no Codex, com o mesmo perfil de leitura, e reaproveitar a sessão do Zion. Se a retomada falhar, devolver `lost` sem abrir outra sessão por conta própria.
- Devolver no resultado o ID da sessão, se abriu ou retomou, e o uso de tokens, incluindo os lidos do cache, para o diário.
- Rodar a dúvida pelo caminho de sessão avulsa, sem tocar a pasta ou o ID da sessão contínua.

### F4 · Desktop e validação de ponta a ponta

- Levar `thread_id` do Desktop ao Core pelo `crew_request` do Tauri. Vincular cada consulta, envio e resposta da interface à seleção usada quando a solicitação saiu. Ao alternar, carregar o chat e Etapas da nova seleção e descartar atualizações de tela da conversa anterior. Guardar a última seleção por sala no dispositivo. [Cliente da Oficina](../../neo-desktop-tauri/src/lib/crew.ts) · [Ponte Tauri](../../neo-desktop-tauri/src-tauri/src/commands/crew.rs)
- Atualizar o seletor com o resumo de atividade por conversa, incluindo se há execução em andamento e o `finished_at` da última resposta entregue que aparece no chat. Guardar por conversa, no dispositivo, até qual resposta o chat exibiu. Comparar esses valores para marcar **Resposta nova** e limpar a marca só depois de carregar a resposta na conversa correta.
- **Responder:** ação nas respostas de bot, citação acima do campo de envio e citação visível no turno enviado. **Tirar dúvida:** ação no menu da mensagem, sub-thread recolhível com a resposta e **Trazer para a conversa**. Mostrar na conversa o aviso de sessão reiniciada.
- Testar a migração e os limites entre conversas no Core. Para o teste de ponta a ponta, o agente envia os prompts pelo Desktop da Oficina e confere `thread_id` no `POST /api/v1/crew/rooms/{room_id}/chat`. Nos testes de API, enviar diretamente a essa rota. A entrada `/v1/input` é do chat principal do Neo.
- Registrar por fase em `oficina-conversas-por-sala-diario.md` os cenários, comandos, IDs de sala, conversa e tarefa, tempos e resultados. Para o teste no Desktop, guardar também o ID da sessão de verificação no Zion. Liberar a experiência depois de passar pelos critérios de aceite com uma sala migrada e duas conversas novas. [Exemplo de diário da Oficina](oficina-etapa-p1-diario.md)

**Estimativa.** F1 em 2 dias, F2 em 3 dias, F3 em 2 a 3 dias e F4 em 2 a 3 dias. São 9 a 11 dias de trabalho com a base de Etapas e Planejador disponível e acesso ao Desktop pareado. Reavaliar após testar o volume da migração e cronometrar o teste com duas execuções.

## Critérios de aceite

1. Uma sala existente abre em **Geral** com histórico, resumo, corte de contexto e etapas disponíveis. Uma operação iniciada antes da migração conclui na mesma raiz e aparece em **Geral**. Uma sala recém-criada também tem **Geral**, inclusive se a sincronização for repetida.
2. Criar uma conversa abre chat e Etapas vazios. Bots e recursos autorizados da sala continuam disponíveis.
3. Em **Refatorar a busca**, iniciar uma tarefa e trocar para **Investigar erro de login** antes do resultado. O diagnóstico abre com seu próprio histórico e contexto. O seletor mostra a execução ativa na refatoração e sinaliza a nova resposta quando ela chega. Ao voltar, a resposta e o progresso estão na refatoração e a marca de resposta nova some depois que a resposta aparece.
4. Com um trabalho do Planejador em cada conversa, pedir pausa sem apontar um cartão. Só o trabalho da conversa selecionada muda de estado. Depois de concluir um trabalho em cada conversa, um comando sem cartão seleciona o último entregue da conversa ativa. Um cartão da outra conversa enviado no comando é rejeitado pelo Core.
5. Compactar ou excluir o histórico afeta só o chat selecionado, mesmo com uma resposta pendente em outra conversa. Fechar e reabrir o Desktop recupera a última conversa selecionada. Um cliente antigo ainda pode cortar o contexto em **Geral** sem perder a linha do tempo.
6. Criar uma etapa manual na conversa de diagnóstico e despachar um passo. A etapa e a tarefa do passo mantêm o mesmo vínculo. Uma retomada via `claude_reply`, `claude_enviar` ou pelo Zion com origem verificável na refatoração aparece na refatoração como nova raiz. Uma rotina ou uma tarefa iniciada fora de qualquer conversa chega a **Geral**.
7. Reenviar uma submissão feita antes da migração devolve a tarefa original em **Geral**. Repetir uma submissão em outra conversa retorna `409`. Reenviar um turno excluído preserva a exclusão. Um `thread_id` de outra sala ou conta é rejeitado em leitura e escrita.
8. Abrir uma conversa direta com um bot, inclusive escolhendo uma sala como fonte de contexto, continua usando o histórico direto. Mensagens de uma conversa da sala seguem a D9 da memória v2.
9. Três mensagens ao mesmo bot na conversa A usam o mesmo ID de sessão, no Claude e no Codex. A segunda e a terceira levam só o que mudou, incluindo a resposta de outro bot dada entre elas.
10. **A → B → A** com um marcador em cada conversa. B abre sessões novas, e o marcador de A não aparece nos prompts de B. Na volta, A retoma os IDs de antes e o bot ainda conhece o marcador de A.
11. Compactar A faz o próximo turno abrir uma sessão nova com o resumo. Apagar o arquivo da sessão do provedor faz a retomada voltar `lost`, e o turno abre uma sessão nova com aviso na conversa. Mudar a base do repositório entre dois turnos mantém a pasta e informa os dois commits no pacote.
12. Uma segunda mensagem para um bot ocupado espera o fim do turno da mesma sessão. O mesmo bot responde em duas conversas ao mesmo tempo.
13. **Responder** a uma mensagem anterior à compactação manda o texto inteiro citado. Responder a uma mensagem já entregue manda a referência e o começo do texto. Uma referência de outra conversa ou sala é rejeitada, e o texto citado vem do banco mesmo quando o cliente envia outro.
14. **Tirar dúvida** usa um ID de sessão diferente do da sessão contínua e responde abaixo da mensagem. O próximo pacote de todos os bots não traz a dúvida, nem o resumo da compactação. Depois de **Trazer para a conversa**, ela entra uma única vez no pacote seguinte de cada sessão.

## Onde entra o clone

- **Duplicar sala** tem valor para manter duas equipes fixas no mesmo projeto, com bots ou instruções diferentes. Exige adaptar a regra atual de uma sala por domínio e a sincronização com o Zion. [Várias salas no mesmo domínio](oficina-orquestracao-plan.md#48-a-sala-é-um-domínio-do-zion-d13)
- **Ramificar conversa** serve para explorar duas soluções a partir do mesmo ponto da discussão. Pode vir depois, quando houver um caso recorrente que justifique escolher e transportar o contexto de origem.
