# Oficina — Workspace da sala, pastas ao vivo e múltiplos repositórios

> **Execução consolidada em [Workspace e permissões (plano único)](oficina-workspace-e-permissoes-plan.md).** Este documento continua como referência de produto e de casos de borda. Onde divergir do plano único, vale o plano único.

**Estado:** proposta de produto e implementação para compor o plano unificado da Oficina. O protótipo clicável foi explorado com o usuário. As etapas de implementação estão pendentes.

## Resumo para o plano unificado

A sala reúne os recursos de um projeto. O workspace da sala guarda vínculos para repositórios Git e pastas do Mac. Em uma conversa, o usuário escolhe quais recursos entram no contexto. Em uma tarefa, a Oficina registra quais repositórios podem ser lidos ou editados e em que versões. O perfil de permissão do bot e a autorização do Mac continuam sendo as fontes da decisão de acesso.

A primeira entrega útil combina **pastas ao vivo em leitura**, **leitura de vários repositórios** e **edição de um repositório por tarefa**. A edição coordenada de vários repositórios entra depois, com worktree, commits, revisão e destino de integração próprios por repo. O protótipo mostra esse estado final para que o fluxo possa ser avaliado antes da implementação.

| Decisão proposta | Comportamento de produto |
| --- | --- |
| Workspace por sala | Conversas da mesma sala reutilizam o catálogo. Cada turno ou tarefa seleciona seu próprio contexto. |
| Pasta ao vivo | Quando o bot pede um arquivo, o host lê a origem autorizada. O histórico conserva a versão que cada bot recebeu. |
| Git versionado | Cada repo incluído tem uma base registrada por SHA. O conteúdo enviado ao bot vem dos commits selecionados. |
| Escrita isolada | A tarefa edita em worktrees descartáveis ou retidos para revisão. Um worktree por repo editável, com identidade e branch próprios. |
| Autorização comum | Workspace indica o recurso. Perfil indica a capacidade. O turno, a tarefa ou a aprovação determinam o alcance da ação. Core e executor conferem a autorização. |
| Ações externas | Merge, push, PR e deploy têm autorizações próprias, conforme o plano de permissões e Git gerenciado. |

## 1. Cenários de uso

### Pasta compartilhada entre bots

1. Em **Configurações da sala → Workspace**, Daniel vincula a pasta `~/Documents/Neo/Docs` do Mac ativo como `documentacao`. Concede leitura a Claude e Codex.
2. Claude lê `documentacao/contrato.md` na conversa de integração. A atividade mostra o arquivo e a revisão lida. Codex abre a mesma origem em outra conversa da sala, com acesso próprio.
3. Daniel salva uma alteração pelo editor do Neo ou por outro editor. A próxima leitura autorizada de qualquer bot recebe a versão nova. Os dois podem ter versões diferentes no histórico até que cada um releia.
4. Daniel abre **Acesso** na pasta e retira Codex. A interface mostra que ele perdeu a leitura. Se uma consulta anterior ainda estiver pendente, o executor confere a revogação antes de entregar o resultado.

### Leitura de vários repos e edição de um deles

1. A sala Neo tem `neo`, `neo-browser` e `neo-vision` cadastrados. Em **Workspace do envio**, Daniel inclui `neo` e `neo-browser` e envia uma pergunta sobre a integração. Os bots com acesso recebem os dois repos em leitura nas versões resolvidas pelo Mac.
2. A investigação vira uma tarefa. Em **Recursos da tarefa**, Daniel deixa `neo` em **Leitura**, marca `neo-browser` como **Editar** e mantém `neo-vision` em **Sem acesso**.
3. A Oficina exibe as bases Git antes da aprovação. Durante a execução, o bot consulta os dois repos e altera só seu worktree de `neo-browser`. A entrega mostra o diff, o commit, o resultado dos testes e a base de `neo` usada como referência.

### Edição coordenada, após a primeira entrega

Daniel marca `neo` e `neo-browser` para **Editar** numa mudança que atravessa a API e a extensão. O host prepara um worktree por repo, roda a verificação integrada sobre o par de commits e registra a composição exata revisada. O cartão da tarefa agrupa as entregas e mostra o estado de integração de cada uma.

## 2. Integração com a interface

O protótipo usa um catálogo à esquerda e operação à direita. No Desktop, o catálogo entra no painel de configurações da sala e os controles de operação aparecem no fluxo de chat e de tarefas já existente. Os comandos de simulação do protótipo são referências para testar o comportamento. A interface final usa as operações do host e o painel de atividade.

| Onde | O que a pessoa vê e faz |
| --- | --- |
| **Configurações da sala → Workspace** | Seção com **Repositórios** e **Pastas vinculadas**. O catálogo atual **Pastas do Zion** entra como origem para selecionar repositórios. Listagem mostra nome, estado no Mac selecionado e acesso. Um repo pode ficar disponível como referência ou ser selecionado como padrão de leitura da sala. |
| **Repositórios → Adicionar** | Escolher um Git do domínio ou localizar um checkout no seletor nativo. O Mac valida a raiz Git e vincula ao cadastro da sala. Quando for o mesmo repo já cadastrado no Git gerenciado, o sistema reutiliza seu identificador. A linha mostra o branch visto no checkout, o último SHA conferido e o Mac ao qual está vinculado. |
| **Pastas vinculadas → Vincular pasta** | Seletor nativo, nome na sala, Mac de origem e seleção dos bots da sala que podem ler. Mostrar **Ao vivo · somente leitura** e o alcance confirmado. **Acesso** abre as permissões desse vínculo. Renomear preserva a identidade. Trocar a origem requer nova validação e confirmação pelo dono no Mac. |
| **Opções de envio → Workspace do envio** | Substitui o seletor de um repositório por seleção de repos e pastas. O padrão da sala inicia o formulário. A pessoa pode limitar o contexto desse envio. Antes de enviar, ver o que cada destinatário recebe e o motivo de uma exclusão. Um bot sem uma fonte ainda pode participar com seu contexto permitido, desde que o usuário confirme o recorte quando a fonte estava selecionada para ele. |
| **Etapas / cartão da proposta → Recursos da tarefa** | Uma linha por repo, com **Sem acesso**, **Leitura** ou **Editar**, base prevista e estado do host. Mostrar pastas de consulta ao vivo separadamente das entradas fixadas para verificação. Consumir a mesma configuração se a tarefa nasceu no chat ou no Planejador. |
| **Cartão de aprovação** | Mostrar bot responsável, dispositivo, repos em leitura, repos em escrita, branch e SHA de base, referências fixadas e limites. Se uma base ou autorização mudou entre prévia e despacho, marcar a prévia como desatualizada e oferecer **Revisar escopo**. |
| **Atividade do turno** | Eventos de leitura com bot, origem, caminho relativo, revisão e horário. Um clique no arquivo usa o painel **Arquivos**. Se houver versão nova na origem, oferecer **Reler**. O detalhe de uma leitura antiga distingue conteúdo lido e conteúdo atual, quando ambos estiverem disponíveis ao usuário. |
| **Painel Arquivos** | Reusar abertura e revisão de documentos do Desktop. **Abrir origem** e edição humana seguem a confirmação local e a proteção contra sobrescrever uma revisão alterada. **Salvar na origem**, do protótipo, corresponde a essa ação humana. O acesso do bot à pasta continua em leitura. |
| **Configurações do bot → Permissões** | Perfil aplicado, vínculo do Mac e atalhos para as salas e pastas que o bot pode ler. Mostrar **Efetivo nesta sala** ao consultar um vínculo. A alteração de perfil continua pertencendo à tela de Perfis de permissão. |
| **Entrega e revisão** | Uma seção por repo editado, com diff, base, SHA entregue, revisão e testes. Exibir o teste integrado na tarefa, quando realizado. Em edição coordenada, mostrar o estado de cada integração, inclusive quando só parte da entrega foi integrada. |

### Estados que a interface precisa representar

- **Disponível**, **Mac offline**, **Pasta movida ou removida**, **Acesso revogado**, **Mac sem permissão** e **Host incompatível**. Manter o vínculo visível, explicar o motivo e oferecer a ação pertinente, como reconectar, localizar origem ou rever acesso.
- **Ainda não leu**, **Leu esta versão** e **Há versão nova na origem** por bot e arquivo. O aviso de versão nova só é afirmado se o host confirmou mudança. Após reconexão, conferir a revisão antes de mostrar o status.
- Recurso obrigatório indisponível bloqueia o envio ou a aprovação. Em consulta sem requisito de uso, oferecer continuar explicitamente com um conjunto menor. A tela mostra o escopo efetivamente enviado em cada caso.
- Estados vazios usam as ações **Adicionar repositório** e **Vincular pasta**. Permitir navegação por teclado, leitura de atualizações pelos leitores de tela e reorganização dos controles no painel estreito. Preservar rascunho, conversa e seleção ao abrir o painel lateral ou alternar entre a prévia e o chat.

## 3. Dados, identidades e autorização

### Responsabilidades e persistência

| Registro | Campos do contrato | Responsável |
| --- | --- | --- |
| Recurso cadastrado | ID estável, tipo `git_repo` ou `live_folder`, dono, nome, dispositivo, estado e revisão. Para Git, referência ao repositório e à política Git existentes. | Catálogo comum no Core, com confirmação do host. |
| Origem local | ID do recurso, ID do dispositivo, raiz canônica, identidade local da origem e revisão do cadastro. | Registro privado do Mac. O Core recebe referência opaca, nome de exibição e disponibilidade. |
| Vínculo de workspace | Sala, recurso, alias na sala, revisão, padrão de seleção e bots autorizados quando aplicável. Mesmo recurso pode existir em duas salas por vínculos explícitos e independentes. | Core no escopo da conta e da sala. |
| Escopo aprovado da execução | Sala, conversa, turno ou tarefa, bot e dispositivo. Lista de recursos selecionados com modo e revisão. Para Git, base SHA por repo e branch de destino quando aplicável. Para arquivos fixados, caminho relativo, comprovante da revisão e referência à cópia. | Core prepara e valida; host resolve e confirma. |
| Recibo da ação | Operação, recursos, decisão, motivo, referência ao turno, versões efetivamente usadas, horários e resultado. Para tarefa, pares base–entrega por repo, execução dos testes e integração por repo. | Executor produz; Core guarda o recibo e mostra o estado. |

- O domínio Zion organiza as salas e fornece candidatos de repositório. Um vínculo no workspace exige validação do host. Consultar Zion e consultar um arquivo do Mac têm autorizações próprias. Path no Zion serve para descoberta e reconciliação.
- Usar IDs estáveis no contrato novo. Alias é apresentação e pode mudar sem invalidar referências de histórico. Canonicalizar o vínculo no Mac, validar identidade da origem e reservar aliases únicos na sala; a comparação considera o comportamento de maiúsculas e minúsculas do volume.
- Usar revisão esperada ao editar catálogo, perfil ou vínculo. Novo cadastro entra em estado pendente até a confirmação do Mac. Se o registro local foi criado e o Core perdeu a confirmação, reconciliar pelo ID da operação antes de repetir. A troca de origem avança a revisão e encerra escopos que dependiam da anterior.
- Guardar posições de versões e recibos em chave de conta, sala, bot e recurso. O histórico continua compreensível após renomear ou desvincular. Expor a capacidade efetiva sem divulgar caminhos absolutos ou nomes de recursos invisíveis ao destinatário.

### Regra que vale para cada ação

A decisão combina **capacidade do perfil** ∩ **política do alvo** ∩ **vínculo da sala e do bot** ∩ **escopo do envio ou da tarefa** ∩ **confirmação do Mac**. A aprovação específica entra quando a ação exige. Um bloqueio em qualquer camada prevalece. O LLM usa IDs autorizados e propõe a operação; a validação é do Core e do executor.

| Operação | Condição mínima além de pertencer à conta |
| --- | --- |
| Listar e ler pasta ao vivo | Perfil autoriza a operação de leitura, sala vincula a pasta, bot está autorizado, envio inclui a pasta e o host valida o vínculo. |
| Ler repo em consulta | Perfil permite leitura do repo, repo vinculado nessa sala e selecionado para o bot, host valida raiz e base. |
| Alterar arquivos da tarefa | Perfil e política do alvo permitem edição, tarefa identifica o repo editável e executa na área isolada da tarefa. |
| Criar branch, commit, publicar e integrar | Executor Git aplica as ações do catálogo, suas permissões e suas aprovações. A autorização para editar arquivos só cobre a edição. |

Usar as capacidades e os identificadores que forem definidos no plano de perfis. Os nomes **Leitura** e **Editar** representam o efeito no workspace, enquanto o catálogo do perfil detalha as operações disponíveis. Se o perfil for restrito, exibir a capacidade efetiva que o adaptador conseguiu impor. Se o bot tiver acesso total ao Mac explicitamente concedido, identificar esse modo na interface. Em modo total, o escopo do workspace vale para as ferramentas gerenciadas; o shell total tem alcance próprio e fica fora do piloto de isolamento.

### Revogação, continuidade e audiência

- Ler a autorização atual em cada leitura e antes de entregar o resultado. Quando houver revogação, invalidar chamadas pendentes e revalidar as autorizações antes do próximo despacho ao provedor. Aplicar o mesmo princípio a execução, revisão e integração. Ações já concluídas mantêm recibo.
- O conteúdo entregue anteriormente pode existir no histórico ou na sessão do provedor. Ao revogar, excluir ou mover uma fonte, invalidar o contexto derivado e reabrir a sessão do bot com o contexto ainda autorizado quando o adaptador tiver retido a fonte. Documentar a diferença entre bloquear novas leituras e apagar dados já entregues.
- Fixar o escopo de cada turno por bot. Em respostas coletivas, repasses e sínteses, propagar a origem de trechos e resultados. A inclusão em outro contexto depende de acesso equivalente na audiência de destino ou de uma ação explícita de compartilhamento pelo dono. Uma fonte de um bot não concede acesso ao outro por inferência.
- Conversas diretas, bots publicados e rotinas começam sem as fontes da sala; só ganham acesso em um fluxo separado que escolha e autorize explicitamente o contexto. Em **Tirar dúvida**, resolver permissões atuais para aquele envio. Remover o bot da sala corta o acesso derivado do vínculo.
- Quando o Mac estiver offline, marcar a origem como indisponível. O usuário pode ver o recibo de leitura anterior e retentar ao reconectar. Retomar uma edição exige conferir o worktree, a base e o escopo antes de continuar.

## 4. Pastas ao vivo no host

1. **Cadastro.** A seleção é feita pelo usuário no Desktop nativo. A raiz é validada no dispositivo que realmente acessa o disco. O registro vincula a origem autorizada ao ID do recurso e à sua revisão. A tela exibe ao dono a pasta e o Mac selecionados antes de confirmar.
2. **Leitura mediada.** Implementar operações locais de listar e ler por `source_id` e caminho relativo. O host recebe uma autorização ligada a conta, sala, bot, turno e dispositivo. Claude e Codex usam ferramenta do host com escopo de sessão ou turno. O Neo usa uma ferramenta do Core que encaminha a leitura ao mesmo Mac pareado. Um runtime sem esse canal aparece como indisponível para a fonte. O adaptador recebe só o resultado permitido.
3. **Fronteira da pasta.** Resolver a partir da raiz aprovada e verificar identidade e contenção no instante da abertura. Usar operações do sistema que preservem a origem autorizada se o caminho mudar durante a abertura. Restringir links simbólicos, hard links e arquivos especiais na primeira entrega. Aplicar regras do catálogo para exclusão de arquivos sensíveis. Converter erros do sistema em estados de produto, sem divulgar dados de fora do recurso.
4. **Leitura real.** Listar sob demanda com paginação. Ler arquivos de texto e Markdown dentro dos limites de tamanho, linha, tempo e concorrência. Configurar limites em `neo.toml` e medir com pastas típicas antes de ampliar tipos ou indexação. Se o arquivo mudar durante a leitura, entregar apenas uma revisão consistente ou pedir nova leitura.
5. **Versão e atualização.** A revisão vem do conteúdo efetivamente lido e de metadados do host. A UI pode receber um aviso coalescido de mudanças do sistema de arquivos para revalidar revisões abertas. O resultado da leitura em disco é a fonte de verdade. Sem aviso, reler continua mostrando a versão atual. Atualizações dispensam adicionar mensagens ao chat ou acordar bots automaticamente.
6. **Histórico e privacidade.** Registrar origem, revisão e resultado com a retenção definida para o turno. Histórico e recibos devem distinguir referência de conteúdo. Registrar o mínimo em logs operacionais e enviar ao provedor só o trecho necessário. A confirmação indica que o texto lido pode ser processado pelo provedor do bot. O vínculo da pasta e a leitura pontual dispensam sincronização da árvore para a VPS.

Dentro da conversa, `documentacao/contrato.md` é um identificador que leva à ferramenta de leitura, não uma obrigação de expor a pasta ao terminal. Enquanto se escreve um PR ou roda uma verificação, um arquivo ao vivo só entra como evidência reproduzível quando o host fixa sua revisão e fornece uma cópia identificada ao executor. Caso a revisão mude e seja necessário usá-la de novo, a tarefa registra a substituição e reavalia os testes dependentes.

## 5. Múltiplos repositórios e ciclo da tarefa

### Preparação, execução e retomada

1. Na seleção, o usuário escolhe os repos e o modo de cada um. Na consulta, todo repo selecionado é leitura. Na tarefa, pré-aprovação resolve a raiz, o branch e a base SHA de cada repo no host. O Mac calcula essas versões, mesmo quando o Core esteja rodando em outra máquina.
2. O Core associa a lista normalizada de recursos e versões ao escopo da execução. A aprovação abrange o conjunto exato, ordenado por ID para a identidade ser estável. Alterar origem, modo, branch, base ou uma permissão relevante exige nova avaliação. Mudanças normais no conteúdo de uma pasta ao vivo seguem a regra do item 4.
3. O host monta cópias de leitura dos commits Git incluídos. Reusar a exportação do host para um repo e generalizar para um diretório com um alias por repo. Um repo incluído dentro da pasta física de outro mantém identidade e área próprias. A interface preserva o repo e o arquivo selecionados ao abrir um link.
4. Para escrita, criar um worktree por repo editável em diretório privado da tarefa. Organizar o pacote da tarefa de modo que caminhos relativos de teste e os aliases sejam previsíveis. Um repo em leitura entra como snapshot, com escrita barrada no runtime. Para adaptação gradual, preservar o cwd padrão existente no fluxo com um único repo quando não houver múltiplos recursos.
5. Reutilizar a preparação e o diário do host para persistir cada criação antes de iniciar o agente. Se o preparo falhar parcialmente, limpar cópias descartáveis e guardar worktrees com alterações ou estado incerto para inspeção. A retomada reabre a mesma composição verificada e usa recibos de operação para recuperar ACK perdido.
6. Tratar por conta, tarefa e repo os limites de concorrência e a admissão de alterações. Tarefas da mesma sala podem usar branches próprios em paralelo. No mesmo trabalho, usar um escritor por worktree de cada vez e revisão sobre o commit entregue. Se outro bot receber a edição, coordenar o repasse pelo estado da tarefa.
7. Se a conversa reutiliza sessão do provedor, revalidar recursos antes de cada turno. Mudança de escopo ou de base Git cria uma nova composição isolada para aquela sessão ou reinicia com contexto autorizado, conforme o adaptador. Reabrir com o mesmo escopo fixado preserva a rastreabilidade; arquivos ao vivo continuam consultados sob demanda.

### Entrega coordenada

- O host registra diff e commit por repositório com a base de que partiram. A tarefa tem uma evidência agregada com todas as versões. Se um repo estiver sem alteração, registrar esse estado. A criação de branch ou commit obedece à política Git e produz seu recibo.
- Executar a verificação sobre a composição anunciada e registrar quais versões foram testadas juntas. Uma alteração posterior em um commit relevante invalida a verificação combinada. Testes que dependem de referência de pasta usam a revisão fixada.
- Antes de integrar, conferir revisão, proteção, branch de destino, base e estado de cada checkout. Mostrar quais integrações serão feitas e em qual ordem. Se o plano comum autorizar push ou PR, vincular cada aprovação ao remoto, branch e SHA conforme a política existente.
- A integração dos repos tem recibos próprios. Se um repo for integrado e o seguinte falhar, mostrar **Integração parcial** com os SHAs concluídos e os pendentes. Retentar o pendente após revalidação. Uma reversão usa o fluxo normal de mudança revisada. Para o piloto, favorecer alterações compatíveis entre versões ou uma ordem de publicação combinada.

## 6. Pontos de código e compatibilidade

| Área | Ponto de partida e mudança |
| --- | --- |
| Catálogo de sala | [Configurações da sala](../../neo-desktop-tauri/src/components/CrewRoomSettings.tsx) e [salas no Core](../core/crew/rooms.py). Acrescentar recursos de workspace e estado por host. Preservar o uso do Zion para descoberta. |
| Chat, contexto e tarefas | [Conversa](../../neo-desktop-tauri/src/components/CrewConversation.tsx), [API da Oficina](../api/routes/crew.py), [painel](../core/crew/panel.py) e [Planejador](../core/crew/planner.py). Adicionar seleção tipada por IDs e preview do escopo. A decisão efetiva entra na aprovação e no despacho, em vez de depender do prompt. |
| Perfil e sessão | [Acesso do bot](../core/crew/bot_access.py), [Permissões no Desktop](../../neo-desktop-tauri/src/components/CrewBotAccess.tsx) e [sessão por conversa](../core/crew/chat_session.py). Reusar escopo, auditoria e negociação de capacidade. Ativar pastas só quando o executor local provar a leitura com autorização. |
| Arquivos e ponte | [Comandos de arquivos](../../neo-desktop-tauri/src-tauri/src/commands/crew_files.rs), [cliente de arquivos](../../neo-desktop-tauri/src/lib/crewFiles.ts) e [canal do host](../../neo-desktop-tauri/src-tauri/src/services/crew.rs). Reusar o editor humano. As ferramentas de bot passam por operações de leitura com identidade e escopo próprios. |
| Host Git e execução | [Resolução e exportação Git](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/paths.rs), [consulta](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/panel.rs), [execução do host](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/lib.rs) e [execução no Core](../core/crew/execution.py). Generalizar o alvo singular por trás de um contrato de versões negociado. |

Migrar de forma aditiva. O campo singular `repo` e `default_repo` continuam atendendo dispositivos legados. Na interface nova, interpretar o padrão existente como uma pré-seleção de um repo; a associação requer a confirmação que o host já exige. A estrutura nova vira a fonte do escopo quando presente. Validar pedidos com estruturas divergentes e emitir um formato compatível só quando houver um único repo e nenhuma capacidade nova. Registros de tarefas históricas e execuções em andamento mantêm seus contratos originais.

Descobrir suporte por versão do host e capacidade do adaptador, por exemplo leitura de pasta, leitura multi-repo e escrita multi-repo. Mostrar na interface o que cada Mac pode executar. Começar com flags por capacidade; desligar novas admissões preserva histórico, recibos e a possibilidade de recuperar tarefas já iniciadas.

## 7. Encaixe com o plano de permissões e Git gerenciado

Referência: **Oficina — Perfis de permissão, Git, Cofre e Gerenciador de Queries**, Zion `pln_20261219_7uch`. O documento desse plano está na branch `main` local a partir de `6374f62`.

| Parte do plano unificado | Conteúdo a consolidar |
| --- | --- |
| Catálogo de recursos e permissões | Um cadastro de repositório reutilizado pelos alvos Git. Acrescentar origem local do recurso e vínculo de workspace. Usar o mesmo motor de decisão, IDs, revisões e estados **Permitir**, **Pedir aprovação** e **Bloquear**. |
| UX de configuração | **Perfis de permissão** define o que o bot pode fazer. **Workspace da sala** define quais recursos a sala oferece. **Recursos da tarefa** seleciona o que é usado naquele trabalho. **Acesso** de uma pasta mostra a interseção e leva à configuração que precisa mudar. |
| Operações Git | Reusar o executor, as políticas de branch e os cartões de aprovação. O workspace fornece o conjunto de repos, os modos, a base por repo e a identidade da tarefa. A política Git decide as ações de branch, commit, sync, push, PR e integração. |
| Cofre e Gerenciador de Queries | Manter conexões, credenciais e políticas SQL nos seus cadastros próprios. Se uma tarefa usar uma conexão autorizada, referenciá-la como outro alvo do plano comum, com autorização e recibo do executor de SQL. |
| Auditoria e planejamento | Reutilizar diário, estados, aprovações, Escopo no Planejador e capacidade por dispositivo. Referenciar cada versão lida ou entregue do workspace dentro do mesmo histórico da ação. |

No cronograma combinado, incorporar **F0** ao contrato e às provas de fronteira do plano de perfis. A base comum de perfis pode ser entregue antes da UI completa de workspace. **F1/F2** dependem do contrato de autorização e do canal no Mac. **F3** pode avançar em paralelo à leitura ao vivo, após o catálogo comum. **F4/F5** usam o executor Git e as regras de worktree, revisão e integração desse plano. Integrar checkpoints de lançamento na mesma validação de operação do plano unificado.

## 8. Fases e critérios de aceite

| Fase | Entrega | Comprovação exigida |
| --- | --- | --- |
| F0 — Contrato e prova no Mac | Medir baseline do chat, validar como Claude, Codex e Neo chegam à ferramenta do host, testar autorização e isolamento com um diretório descartável. Definir catálogo comum e negociação de capacidades. | Cada executor suportado lê a pasta permitida. O host recusa origem errada, path fora do vínculo, link e escopo revogado. Registrar alcance e limitações de cada adaptador no diário. |
| F1 — Workspace na interface | Catálogo por sala, seletor nativo, status do dispositivo, grants e estados de erro. Reutilizar configurações do bot e painel Arquivos. | Do Desktop, vincular pasta e repo; editar permissões; conferir isolamento entre salas, Mac offline, pasta movida e conflito de revisão. O layout funciona na janela larga e no painel estreito. |
| F2 — Pastas ao vivo | Ferramentas de listar/ler e recibos por bot e revisão. Integrar a seleção ao envio e mostrar última leitura. | Salvar v2 enquanto dois bots têm v1. Um relê e recebe v2; a leitura do outro segue em v1 até reler. Revogar durante uma consulta; resultado posterior fica indisponível. Repetir nos adaptadores anunciados. |
| F3 — Leitura de vários repos | Seleção por envio, resolução por SHA, exportação múltipla, links e atividade contextual. | No Desktop, um bot relaciona dois repos em um turno com leitura correta do SHA de cada um. Um terceiro repo omitido permanece inacessível. Validar o fluxo legado de um repo antes de ativar. |
| F4 — Uma escrita e várias referências | Recursos da tarefa com um repo editável, refs Git fixadas e captura das referências que participam da verificação. Reusar aprovação e entrega do Planejador. | Alterar só o worktree de destino, rodar verificação com as bases registradas e provar que o revisor recebe a composição exata. Testar avanço de base, ACK perdido e retomada. Esta fase fecha a primeira entrega útil. |
| F5 — Edição coordenada | Permitir escrever em mais de um repo na tarefa, com worktree e prova individuais e teste integrado. | Alterar dois repos descartáveis, revisar o conjunto, simular falha parcial de preparação e de integração e confirmar retomada pelo recibo sem duplicação. Liberar depois de um piloto que precise da edição coordenada. |

### Aceite transversal

- **Isolamento** com contas, salas, bots, dispositivos e tarefas distintos. Verificar a autorização em listagem, leitura, exportação, relação de resultados e links do chat. Repetir com retomada de sessão e síntese de bots.
- **Consistência** ao editar configuração em dois dispositivos, trocar ou remover origem durante a leitura, revogar uma permissão durante a tarefa, retentar criação após falha de host e retomar uma aprovação sobre uma base que avançou.
- **Usabilidade** em teste real pelo Desktop com a sala Neo e fontes de teste, seguindo os três cenários deste plano. Conferir se o usuário identifica qual versão cada bot leu e distingue recurso disponível, escolhido e autorizado.
- **Limites e operação** com árvore grande, arquivo volumoso, timeouts e caminhos indisponíveis. Medir tempo do host, tamanho do envio, latência para primeira leitura e comportamento offline. Fixar valores iniciais a partir dessas medições e registrar a evidência por fase.

## 9. Decisões para fechar com o outro plano

1. Adotar um catálogo único por conta para recursos com vínculo por sala e confirmação por dispositivo. Confirmar os IDs de ação do plano de perfis e Git antes de modelar migrações.
2. Definir os limites do piloto de leitura a partir dos provedores aprovados, do tipo de material que pode sair do Mac, da retenção de conteúdo e dos requisitos de auditoria do plano comum.
3. Visar primeiro leitura ao vivo e multi-repo com uma escrita. Escolher o primeiro caso de dois repos editáveis durante o piloto e registrar a ordem de integração e o teste conjunto.
4. Usar atualizações na interface como indicação de que vale reler. Se o plano comum tiver gatilhos de automação, tratar uma futura leitura automática por mudança como uma autorização e um fluxo próprios.
