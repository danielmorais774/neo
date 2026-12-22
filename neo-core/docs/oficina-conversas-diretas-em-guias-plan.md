# Oficina · Conversas diretas em guias

Na área **Bots** da Oficina, abrir várias conversas diretas em guias horizontais. Cada guia mostra uma conversa com um bot. É possível ter duas guias do mesmo bot, até com o mesmo contexto de projeto, e retomar cada uma com seu próprio histórico.

## Como fica no Desktop

- O topo ganha uma faixa compacta com avatar do bot, título da conversa e botão **Fechar** em cada guia. A guia ativa fica em destaque. O **＋** abre **Nova conversa**, com o bot atual pré-selecionado e **Sem contexto** como padrão. A pessoa pode escolher outro bot ou vincular uma sala antes de criar.
- A faixa reúne guias de bots diferentes e permite rolagem horizontal. A seta ao lado do **＋** lista as guias abertas e dá acesso a **Todas as conversas**, ordenadas por atividade e identificadas por bot, título e contexto. Assim, até uma conversa antiga fechada pode ser recuperada. Selecionar uma conversa já aberta ativa a guia existente. Clicar em um bot na lateral retoma sua última conversa ou abre o formulário se for o primeiro contato.
- Usar uma única faixa acima das mensagens. À esquerda fica o controle para recolher a lista de bots, no centro ficam as guias e à direita ficam o contexto e as configurações do bot ativo. Em janelas estreitas, reservar espaço para o **＋** e o menu. A guia ativa se integra ao fundo do chat, com as cores e os ícones do Neo.
- O seletor de contexto mostra o projeto da guia ativa ou **Sem contexto**. Ao escolher outro contexto, oferecer as conversas existentes daquele bot nesse contexto e a opção **Nova conversa**. A guia de origem mantém o histórico e o rascunho. Antes do primeiro envio em uma conversa nova, o contexto pode ser escolhido no formulário.
- Uma conversa nasce como **Nova conversa**. O primeiro envio pode gerar um título curto a partir da primeira linha, sem chamada ao modelo. O usuário pode renomear a conversa a qualquer momento.
- Cada guia mostra quando o bot está respondendo e sinaliza uma resposta nova até ela aparecer na conversa ativa. Fechar a guia preserva histórico e rascunho, e a resposta em andamento continua. Ao fechar a guia ativa, abrir a vizinha. A última guia fechada leva ao estado vazio com acesso às conversas.
- Guardar no dispositivo, por conta, a ordem das guias, a guia ativa e os rascunhos. Restaurar a seleção ao reabrir o Desktop. Dar suporte a teclado, indicar foco e evitar que guias longas escondam os controles.

## O que existe hoje

O Desktop identifica a Conversa Direta pelo par bot e contexto. Sem projeto, o Core guarda os turnos em uma sala interna por conta. Com projeto, os turnos ficam associados à sala escolhida e separados do chat coletivo por `approval.direct_bot`. A listagem e o histórico do prompt usam essa mesma divisão. Trocar o contexto hoje troca o histórico. Uma faixa de guias sobre esse contrato continuaria mostrando o mesmo histórico em duas guias do mesmo bot e contexto. [Seleção no Desktop](../../neo-desktop-tauri/src/components/CrewDesk.tsx) · [Listagem dos turnos](../core/crew/store.py) · [Histórico usado no prompt](../core/crew/panel.py)

As conversas de sala já têm um `thread_id` próprio, com regras para Etapas, Planejador e sessões de agente. A proposta é dar identidade própria à Conversa Direta, mantendo o vínculo com a sala como fonte opcional de contexto. O levantamento usou a revisão `9949941` de `main` no checkout `neo-main-local`. Conferir a base ativa do Core e Desktop antes de implementar, pois `local/contabo-sync` contém alterações paralelas nos mesmos componentes. [Plano de conversas por sala](oficina-conversas-por-sala-plan.md)

## Implementação

### F1 · Modelo e migração

- Criar `crew_direct_conversation` com ID, dono, bot, sala de armazenamento, título e datas. A sala interna representa ausência de contexto. Uma sala real representa o vínculo de projeto. O vínculo é fixo por conversa. Para trocar de contexto, abrir outra conversa pelo **＋**. Manter as permissões e a escolha de repositório que o fluxo direto já aplica.
- Adicionar `direct_conversation_id` à raiz de cada turno direto em `crew_task`. Validar o vínculo com dono, sala de armazenamento e bot. As respostas e atribuições continuam chegando pela raiz. Indexar listagem de conversas por conta e atividade e as consultas de turnos por conversa.
- Criar uma conversa padrão para cada histórico direto existente, agrupado por dono, sala de armazenamento e bot. Usar um índice único parcial sobre esse grupo onde `is_default` for verdadeiro. As demais conversas do grupo podem coexistir. Migrar somente raízes com `id = root_id` e `approval->>'direct_bot' IS NOT NULL`, inclusive turnos pendentes. Manter `thread_id` nulo nessas raízes. Preservar IDs, atribuições e resultados. Conferir a contagem de turnos por grupo e verificar que toda raiz direta tem exatamente uma conversa.
- Manter os endpoints legados apontados para a conversa padrão do grupo, criada sob demanda quando preciso. Reenvios com a mesma chave e intenção devolvem o turno original. Reutilizar a chave em outra conversa retorna `409`. Coordenar a migração com a troca dos processos que gravam turnos.

### F2 · API, contexto e atividade

- Adicionar listagem e criação em `/direct/conversations`, renomeação por ID e leitura de turnos e envio sob `/direct/conversations/{id}`. Resolver dono, bot e sala a partir do registro. Validar bot, contexto e repositório autorizado no envio. Exibir aviso e preservar acesso ao histórico quando o bot ou a sala fica indisponível.
- Nas rotas antigas, resolver a conversa padrão tanto em `/direct/tasks` e `/direct/chat` quanto em `/rooms/{room_id}/tasks` e `/rooms/{room_id}/chat` quando houver `bot`. Usar o mesmo filtro por ID em `CrewStore.tasks` e `panel.chat_history`. Ausência de ID no cliente antigo sempre seleciona a padrão.
- Preservar o cálculo atual do fingerprint e comparar o ID da conversa separadamente em todas as chamadas a `panel.existing`, inclusive após conflito na inserção. Registrar o vínculo antes do despacho. Ao concluir, resolver o destino pela raiz persistida, inclusive com a guia fechada ou o aplicativo reiniciado. Manter as consultas às fontes autorizadas do projeto e o modo de sessão que a Conversa Direta já usa.
- Incluir na listagem o estado de resposta em andamento e um marcador da última resposta visível. Consultar esses resumos em lote. Carregar a linha do tempo completa apenas para a conversa ativa. A marca de nova resposta só some quando a resposta aparecer na guia correta. [Rotas da Oficina](../api/routes/crew.py) · [Envio e histórico](../core/crew/panel.py)

### F3 · Guias no Desktop

- Adaptar o cliente TypeScript e a ponte Tauri. Em `CrewDesk`, gerenciar lista, ordem e seleção das guias por `direct_conversation_id`. Reaproveitar `CrewConversation` para a linha do tempo e o envio. Capturar o ID no início de cada envio, consulta e retry, inclusive se o usuário alternar de guia antes da resposta.
- Guardar por conta e conversa o rascunho, o repositório selecionado, a posição de leitura, a prévia e o último marcador exibido. Manter o envio pendente e seu `submission_id` fora do componente que desmonta ao trocar de guia. Uma confirmação tardia limpa apenas a versão enviada do rascunho de origem. Em caso de falha, oferecer nova tentativa com a mesma chave e o mesmo conteúdo. Descartar resultados de consultas superadas, inclusive ao voltar rapidamente à guia original.
- Recuperar a última seleção válida. Fazer a abertura, o fechamento e o menu de guias funcionarem com mouse e teclado. Usar os componentes existentes de lista, avatar e diálogo. [Cliente TypeScript](../../neo-desktop-tauri/src/lib/crew.ts) · [Ponte Tauri](../../neo-desktop-tauri/src-tauri/src/commands/crew.rs) · [Componente de chat](../../neo-desktop-tauri/src/components/CrewConversation.tsx)

### F4 · Validação de ponta a ponta

- Conferir a migração com históricos sem contexto e vinculados a salas, um turno pendente e um cliente antigo. Cobrir idempotência, troca rápida de guia, acesso de outra conta, bot desabilitado, contexto indisponível e regressão no chat coletivo.
- Testar pelo Desktop com Neo, Claude e Codex. Registrar no diário os IDs de conversa, tarefa e sessão de verificação e confirmar os históricos realmente entregues ao modelo. Publicar o Core compatível antes do Desktop com guias.

## Critérios de aceite

1. Criar duas conversas com o mesmo bot e o mesmo contexto. As duas começam vazias. Enviar um marcador em cada uma e verificar que o histórico e o prompt de cada resposta recebem apenas os turnos da conversa correspondente. Repetir sem contexto e com uma sala vinculada.
2. Enviar em A e trocar para B enquanto A responde. Enviar em B e voltar para A. Cada resposta aparece na guia de origem, inclusive se chegar com a guia fechada. Os indicadores refletem o estado de cada conversa.
3. Escrever rascunhos diferentes, fechar uma guia e reabri-la pelo menu. Reiniciar o Desktop. Verificar que as guias, o foco inicial e os rascunhos restaurados correspondem à conta.
4. Abrir uma conversa migrada e conferir histórico e resposta pendente. Reenviar uma mensagem pelo cliente legado e recuperar o turno original. Usar a mesma chave de envio em outra conversa retorna `409`.
5. Rejeitar, em leitura e envio, IDs de outra conta. Com o projeto indisponível, mostrar o histórico salvo e explicar por que o envio está bloqueado. Conferir separadamente que o chat coletivo da sala continua usando suas conversas e Etapas.
6. Alternar, criar, fechar e recuperar guias usando teclado. Com vários títulos longos e a janela estreita, manter a guia ativa acessível e o **＋** disponível.
7. Abrir guias de dois bots, trocar de projeto pelo seletor e recuperar uma conversa antiga fechada. Conferir que o bot, o contexto e o repositório exibidos acompanham a seleção. Abrir a mesma conversa pela lateral e pelo menu mantém uma única guia.
8. Simular perda da confirmação de envio em A, alternar para B e voltar a A. Repetir o envio e conferir que existe uma única tarefa. Fazer uma confirmação atrasada chegar após editar o rascunho e verificar que o texto novo permanece. Repetir o teste de cliente antigo com e sem contexto, conferindo que só a conversa padrão daquele grupo é lida e atualizada.

**Estimativa inicial** de 5 a 7 dias úteis com Core e Desktop alinhados e um Mac pareado para validar. Reavaliar após medir o backfill no banco de teste. Fixar ou arrastar guias, dividir a tela, ramificar conversas e vincular múltiplas salas ficam para depois.
