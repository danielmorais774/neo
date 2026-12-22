# Oficina — Perfis de permissão, Git, Cofre e Gerenciador de Queries

**Estado da revisão.** Proposta detalhada para consolidar com os outros planos da Oficina. O protótipo demonstra a interface e usa dados de exemplo. O acesso total por bot já está em uso no Mac, e as fases novas estão pendentes. Esta revisão compara o [plano do Planejador](oficina-etapa-de-planejamento-plan.md) e o plano **Workspace da sala, pastas ao vivo e múltiplos repositórios** (`pln_20261219_j6p2`, revisão de conteúdo `0fc23577`). As escolhas propostas para o plano unificado estão na seção final.

## Objetivo

Permitir que o dono crie perfis reutilizáveis, escolha cada permissão e aplique um perfil a um ou mais bots. O mesmo bot pode, por exemplo, criar commits no repositório Neo numa branch de trabalho e consultar uma visão financeira de produção com acesso de leitura. Cada ação tem um alvo explícito, uma decisão verificável e um recibo.

A primeira entrega dá acesso controlado a Git e consulta PostgreSQL. A escrita no banco entra depois da leitura, com limites e aprovação por consulta. Proteções de branch, privilégios do banco e regras do Mac continuam valendo como limites da infraestrutura.

### Limites da primeira entrega

- **Perfis** reutilizáveis na conta, um perfil ativo por bot, com configuração de dispositivo quando a capacidade depende de um Mac. A edição de um perfil compartilhado continua explícita e auditável.
- **Mac e Git** com diagnóstico mediado, operações por alvo e uma cópia editável por tarefa. A entrega de múltiplas referências em leitura é compatível com o plano de Workspace. Múltiplas escritas, commit coordenado e integração entre repos dependem das fases posteriores do Workspace.
- **Cofre e SQL** com conexão PostgreSQL registrada, role dedicada de leitura, consultas arbitrárias dentro de um subconjunto validado e consultas salvas com parâmetros tipados. Escrita começa depois com templates aprovados em homologação. SQL administrativo e DDL seguem o fluxo de migração do Planejador.
- **Extensões futuras** como outros bancos, automação de apps, publicação externa e envio de arquivos ganham ações próprias quando houver executor e critérios verificáveis. Os perfis iniciais usam o catálogo que a instalação executa.

## Ponto de partida no repositório

| O que existe | Onde encaixar | Verificação necessária antes de reaproveitar |
| --- | --- | --- |
| Acesso total do Desktop por bot, provider e Mac, com revisão local | Preservar o fluxo atual e expor seu alcance no quadro **Permissões efetivas**. O host já consulta o grant local antes de abrir a sessão ACP. | Uma mudança de perfil na conta não cria um grant de acesso total e não reutiliza uma sessão ACP de geração anterior. [Host do painel](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/panel.rs) |
| Configurações de acesso a Zion e repositório, bot publicado e rotina | Migrar como estado legado explícito e reaproveitar os limites de escopo. Mostrar a transição por bot. | A leitura de uma fonte e a visibilidade do resultado em uma síntese ou repasse continuam sendo verificadas separadamente. [Acesso do bot](../core/crew/bot_access.py) e [rotinas e compartilhamento](../core/crew/bot_routines.py) |
| Worktrees, revisão, verificação de SHA e commit com recibo no host | Estender o caminho de Git do host para propostas tipadas de branch, commit e ações remotas. | Conferir base, branch, diff e política da cópia. Evitar reaplicar uma operação cujo resultado o host já registrou. [Operações de caminho e Git](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/paths.rs) |
| Autorizações derivadas e pendências do Planejador, solicitações na Oficina | Unificar a decisão efetiva e reaproveitar o fluxo de aprovação da Oficina. Preservar a regra de origem, versão e estado do plano antes de emitir um grant para o executor. | O aceite do acordo autoriza apenas os efeitos que declarou. A aprovação e o despacho precisam sobreviver a reload e reinício. [Grants do Planejador](../core/crew/planner_guard.py) e [solicitações da Oficina](../core/crew/requests.py) |
| Cofre e gateway HTTP | Reusar armazenamento e resolução de credencial, interface de cadastro quando aplicável e auditoria. Projetar contrato SQL próprio com os mesmos IDs de conta e alvo. | Conferir a propriedade da conexão e do segredo em cada ingresso. O cadastro por slug do gateway e a confirmação HTTP em memória não estabelecem, por si, um contrato persistente e por bot para SQL. [Credenciais](../core/credentials/store.py), [gateway](../core/gateway/registry.py) e [confirmação HTTP](../core/gateway/confirm.py) |

### Cenários de aceite

| Pessoa e bot | Configuração | Resultado esperado |
| --- | --- | --- |
| Relator | Diagnóstico do Mac e PostgreSQL Financeiro com leitura de uma visão aprovada | Consulta processos e total de faturas. Uma operação de escrita ou leitura de uma tabela proibida recebe o motivo da recusa. |
| Codex | Commit em `oficina/*` no repositório `neo`, `fetch` de `origin` permitido e `push` sob aprovação | Grava commit na própria branch. O cartão de aprovação mostra o remoto, a branch e o commit exato. |
| Bot de estoque | Leitura de homologação e ajuste de estoque por consulta salva sob aprovação | Mostra uma prévia, pede aprovação e aplica até o máximo de linhas configurado. Se a operação exceder o máximo, reverte a transação. |
| Dono da Oficina | Perfil que atende vários bots | Vê quais bots serão afetados antes de salvar uma ampliação de acesso. Pode revogar o acesso e as próximas execuções refletem a decisão. |

## Modelo de autorização

| Camada | Responsabilidade |
| --- | --- |
| Catálogo de permissões | Lista as ações que os executores implementam. A interface permite combinar ações existentes em perfis próprios. |
| Perfil de permissão | Define a capacidade do bot e os alvos em que ela pode ser usada. O alvo pode ser um Mac, um repositório com remoto e branch ou uma conexão SQL. |
| Política do alvo | Define limites do repositório, da conexão, do ambiente e do escopo da conversa. Um compartilhamento ou uma rotina pode conceder um subconjunto do perfil. |
| Autorização da ação | Registra a aprovação específica quando necessária, vinculada ao bot, ao alvo, ao conteúdo, à versão da política e à validade. |
| Executor | Confere as camadas no momento de agir, usa a credencial aplicável e emite o recibo. |

Cada ação recebe um dos três estados.

- **Permitir** executa dentro do escopo cadastrado.
- **Pedir aprovação** cria um pedido para o dono avaliar a ação exata.
- **Bloquear** devolve o motivo da recusa. Uma aprovação de tarefa não substitui um bloqueio do perfil, do alvo ou da infraestrutura.
- Ausência de regra equivale a bloqueio. Quando há regras aplicáveis em várias camadas, usa-se a mais restritiva.

O catálogo usa identificadores estáveis para cada operação. A política é avaliada por código. O modelo propõe a operação e seus parâmetros, enquanto o Core e o executor decidem a partir do estado autorizado. A decisão registra a regra que a produziu para que cartões, logs e respostas do bot possam explicar o mesmo motivo.

### Como a decisão é calculada

1. **Identidade e contexto.** Resolver conta, bot, provider, dispositivo ou executor, origem do pedido e turno ou tarefa a partir de dados autenticados. Verificar associação do bot à sala e o estado da tarefa. Um nome exibido no chat é apenas apresentação.
2. **Capacidade.** Confirmar que o executor tem a operação e a versão do protocolo pedidas. Em ações locais, conferir o cadastro e a confirmação atual do Mac. Capacidade anunciada na inspeção não equivale a um grant para o bot.
3. **Escopo.** Resolver o alvo pelo identificador cadastrado. Para recurso de sala, exigir vínculo na sala e seleção no envio ou tarefa quando aplicável. Para acesso direto, validar o vínculo direto do perfil e o dispositivo. Tratar rotina e publicação como origens com autorizações próprias.
4. **Política.** Aplicar regras do perfil, do recurso e do ambiente. Cada camada obrigatória precisa conceder o alcance. A ausência de regra nessa camada bloqueia. Camadas que o catálogo declara inaplicáveis ficam fora da decisão. Uma negação explícita prevalece sobre permissões mais específicas. Limites numéricos usam o menor teto. Listas de alvos, operações e saídas usam a interseção.
5. **Aprovação.** Se a decisão efetiva exigir aprovação e as etapas anteriores passaram, apresentar um pedido com o efeito exato. Se a decisão for bloquear, indicar qual camada precisa mudar. Aprovação pontual, acordo do Planejador e credencial disponível cumprem requisitos diferentes.
6. **Execução.** Antes de qualquer efeito, revalidar o escopo atual, as revisões, a aprovação e as precondições do destino. Confirmações anteriores podem servir de evidência. O bloqueio atualizado sempre impede iniciar uma nova operação.

| Exemplo | Decisão |
| --- | --- |
| Perfil permite cometer em `oficina/*`, mas o turno só selecionou o repositório em leitura | Bloquear o commit. Solicitar uma tarefa com o repo em edição. |
| Perfil pede aprovação para push em `oficina/*` e o remoto bloqueia a ref `main` | O push para `main` é bloqueado. Para uma branch autorizada, o cartão de aprovação mostra a ação exata. |
| Perfil autoriza a conexão Estoque, que permite `UPDATE` com aprovação e limite de 50 linhas. O trabalho pede um teto de 8. | Pedir aprovação com teto efetivo de 8 linhas. |
| Política permite ler uma view mas o banco não concede SELECT à role da conexão | Falha de privilégio no destino. O bot recebe o resultado confinado à conexão autorizada e o dono pode verificar a role no Cofre. |
| Dois bots foram selecionados, mas só um tem acesso a uma fonte selecionada | Mostrar o recorte por bot e pedir confirmação quando a fonte era requisito. Se continuarem com recorte menor, os resultados seguem os limites de audiência de cada fonte. |

### Catálogo inicial e evolução

Identificadores abaixo são nomes propostos para o contrato, a confirmar na P0 antes de persistir. As telas podem agrupar ações sem alterar seu significado.

| Grupo | Identificadores propostos | Entrega inicial |
| --- | --- | --- |
| Diagnóstico | `mac.system.read`, `mac.processes.read`, `mac.disk.read` | Operações estruturadas no host com tamanho, duração, campos e dispositivo aprovados. Diagnóstico de processos devolve identificação e métricas. Linha de comando completa exige uma decisão própria por poder conter segredos. |
| Workspace | `workspace.folder.list`, `workspace.folder.read`, `workspace.repo.read`, `workspace.worktree.edit` | Integrar com o catálogo comum. A fase de perfis pode definir as ações antes de expor pastas ao vivo e leitura multi-repo. |
| Git | `git.branch.create`, `git.commit`, `git.fetch`, `git.pull`, `git.push`, `git.pr.create`, `git.merge` | Um alvo de escrita, com acesso local e remoto decidido por operação. Abrir PR e integrar seguem fases e políticas próprias. |
| Fontes da Oficina | `zion.read`, leitura de arquivos e tabelas já vinculados no Core | Mapear os controles existentes para a interface e preservar o alcance histórico. Decidir a migração de cada fonte pelo contrato que ela usa hoje. |
| SQL | `sql.describe`, `sql.select`, `sql.template.run`, `sql.insert`, `sql.update`, `sql.delete`, `sql.export` | Expor metadados de objetos autorizados, SELECT e templates de leitura. Um template de escrita ainda exige a ação de escrita correspondente, os limites e a aprovação. |
| Aplicações e rotinas | Ações futuras para sair da máquina, enviar, publicar, gravar e disparar rotinas | Declarar cada efeito com política própria conforme o executor for disponibilizado. As origens agendadas começam com as capacidades disponíveis hoje. |

### Identidade, revisão e revogação

- Perfil, vínculo com bot, repositório, remoto e conexão têm identificadores estáveis e pertencem à conta do dono. Renomear preserva vínculos. Excluir um perfil usado exige reatribuir os bots ou revogar seus vínculos de forma explícita.
- Um perfil compartilhado por vários bots tem uma revisão. A edição mostra a lista de bots afetados e usa controle de versão para evitar sobrescrever mudanças em outro dispositivo.
- A autorização de uma ação pendente fica presa à revisão relevante, ao bot e ao alvo. Antes de executar, o sistema relê o estado atual. Alteração do pedido, política, credencial ou alvo exige reavaliação e nova aprovação quando aplicável.
- Perfil reutilizável pode ser gerenciado na conta. Permissões sobre o Mac só produzem efeito após confirmação e aplicação pelo próprio host, por dispositivo.
- Permissões de chats privados, publicações, rotinas e planejamento passam por decisões explícitas de escopo. Vincular um perfil a um bot não amplia automaticamente rotinas e publicações existentes.
- O executor diferencia ação rejeitada, cancelada, concluída e de resultado desconhecido. Quando o resultado é desconhecido, consulta o alvo e o diário antes de oferecer nova tentativa.

### Pedido, aprovação e recibo

| Registro | Campos mínimos propostos | Proprietário |
| --- | --- | --- |
| Pedido de operação | ID idempotente da submissão, ação, referência ao bot, origem, turno/tarefa, alvo, parâmetros canônicos e precondições esperadas | O Core grava a partir do contexto autenticado. O adaptador recebe apenas os campos de entrada da ação. |
| Decisão | Resultado, motivo, regra de origem, versões de perfil, vínculo, escopo e política, limites efetivos e eventual pedido de aprovação | O Core produz e mantém para o cartão e a auditoria da Oficina. |
| Aprovação | Operação e revisão do pedido, alvo exato, efeito, parâmetros protegidos ou sua referência, duração, responsável e estado | Confirmada pelo dono da conta ou pela autoridade já cadastrada para aquele efeito. O fluxo do Planejador vincula seu próprio acordo e versão. |
| Tentativa de execução | Executor e capacidade confirmados, autorização em uso, registro de despacho, prazo e estado da tentativa | O Core reserva de forma atômica. O executor mantém o diário necessário para consultar e reconciliar. |
| Recibo | ID da operação, referência à tentativa, decisão, resultado, efeito observado, versão do alvo, duração, contagem, destino e evidência quando aplicável | O executor emite. O Core registra uma única conclusão por operação e conserva histórico das tentativas. |

1. A mesma submissão com o mesmo conteúdo retorna a operação existente. A mesma chave com conteúdo diferente é rejeitada. A decisão e as revisões ficam registradas mesmo quando a execução é recusada.
2. Requisições que precisam de aprovação ficam em **Aguardando aprovação**. A validação de política produz motivos distintos para bloqueio, escopo incompleto, destino indisponível e aprovação necessária.
3. Duas janelas podem ver o mesmo cartão. Aprovar ou recusar exige revisão esperada e só a primeira transição aceita ganha o direito de avançar a operação. O servidor responde com o estado atual à segunda janela.
4. Agendamento e retomada verificam validade de novo. O executor reserva a operação com a autorização correspondente, registra a precondição observada e confere as revisões aplicáveis antes da ação. Um retry reaproveita a identidade da operação e recebe um ID de tentativa distinto.
5. Revogar antes da reserva, antes do despacho e no executor bloqueia o novo início. Revogar após início pede cancelamento. Se o executor confirmar que o efeito já ocorreu, registra o efeito e a revogação. Se a confirmação se perder, apresenta **Resultado desconhecido** até reconciliar. Git remoto e PostgreSQL são sistemas separados do Core, então cancelamento e revogação têm de distinguir tentativa interrompida de efeito confirmado.
6. Uma nova aprovação é necessária quando mudam ação, parâmetros, commit, remoto, ref, base exigida, conta do banco, objeto resolvido ou qualquer decisão obrigatória. Renomear um perfil ou recurso sem mudar regra e identidade não invalida operações em massa. Mudanças no texto de uma pasta ao vivo seguem a revisão observada da fonte. Uma referência fixada para testes fica vinculada à revisão efetivamente usada.

Motivos estáveis de retorno devem distinguir, por exemplo, operação sem capacidade no host, falta de vínculo de sala, bloqueio do perfil, bloqueio do alvo, aprovação vencida, credencial alterada, fonte revogada, ref remota alterada e resultado desconhecido. A interface usa mensagens traduzíveis para esses motivos.

### Terminal e fronteiras de aplicação

- O acesso total atual continua como autorização local explícita. Operações feitas com ferramentas gerenciadas ainda seguem a política dessas ferramentas. Um shell com acesso aos arquivos, à rede e às credenciais da conta tem a mesma liberdade dessa conta.
- Os perfis com controles granulares usam terminal restrito ou ferramentas estruturadas. O runtime limita rede e pastas e protege chaves Git, agente SSH, tokens do Cofre e canal administrativo. A escrita em código e a escrita nos metadados Git são permissões distintas. O bot pode editar os arquivos da sua cópia com o terminal restrito. O executor mantém controle sobre refs, objetos, índice e configuração da cópia cadastrada para aplicar a decisão de branch e commit. Testar a fronteira inclusive com Git executado pelo shell e com tentativa de escrita direta na pasta de metadados.
- Se um adaptador ou sistema não consegue impor a fronteira anunciada, a interface mostra a opção indisponível naquele host. O modo pode continuar com diagnóstico estruturado e operações de Git intermediadas pelo executor.
- Diagnóstico do Mac usa operações específicas para sistema, processos, disco e métricas. Leitura/escrita em pastas e rede são escolhas próprias. Abrir aplicativos depende das permissões do macOS e é independente de fornecer controle de interface ao bot.

## Interface

- **Perfis de permissão** na Oficina lista os perfis, permite criar, renomear, duplicar e editar e mostra os bots vinculados. As categorias iniciais são Mac, Git e Conexões. Na aba **Atribuir a bots**, escolhe-se o perfil efetivo de cada bot.
- **Configurações do bot → Permissões** mostra o perfil aplicado, o Mac em que pode operar e um atalho para gerenciar perfis. Se o bot tiver acesso total local concedido na versão atual, a tela mostra essa condição de forma explícita.
- **Cofre** reutiliza o cadastro de credenciais existente e adiciona conexões tipadas. Para cada conexão, mostra ambiente, identidade técnica, estado da credencial, bots autorizados, teste de acesso e atalho para a política SQL.
- **Gerenciador de Queries** reúne regras por conexão, consultas salvas e histórico. O dono edita operações, relações, colunas, limites e aprovações e testa os efeitos da regra com exemplos. A prévia de uma consulta distingue compilar e validar, consultar dados e executar uma escrita.
- **Cartões de aprovação** mostram a ação, alvo, bot, ambiente, alteração solicitada, motivo e validade. A confirmação usa a ação já capturada pelo executor. Cancelar ou recusar atualiza o turno e impede a execução.

### Jornadas da interface

| Jornada | Estados e ações | Evidência que fica disponível |
| --- | --- | --- |
| Criar e atribuir perfil | Rascunho, salvo, em uso e revogado. Duplicar mantém as regras selecionadas, mas cria perfil sem bots vinculados. Vincular mostra alcance efetivo por alvo e host. | Revisão, responsável pela edição, bots afetados e diferença entre política anterior e nova. |
| Autorizar Git | Escolher repositório cadastrado, remoto e padrão de branches, depois configurar cada ação. Abrir o cartão no turno com SHA de origem, ref de destino e indicação de branch protegida ou destino com deploy. | Recibo de commit local, atualização remota ou estado que exige intervenção. |
| Conectar PostgreSQL | Selecionar ambiente e executor, cadastrar referência da credencial e testar conexão. Distinguir **Em rascunho**, **Conectada**, **Credencial indisponível**, **Role incompatível** e **Revogada**. | Identidade técnica, capacidades conferidas e revisão do destino. Alterar credencial ou host reabre o teste. |
| Validar SQL | Testar cenário ou consulta, ver objetos, regra, tempo e linhas permitidas. Separar validação sem executar do teste de leitura autorizado e da aplicação de escrita. | Aprovação, motivos por objeto ou ação, regras aplicadas e resultado limitado quando houve execução. |
| Revogar ou remover | Desativar vínculo de bot à conexão ou ao perfil, revogar o acesso local, arquivar recurso sem perder o histórico. Mostrar quais aprovações pendentes foram invalidadas. | Data efetiva, operações canceladas ou já concluídas e motivo. |

Em **Permissões do bot**, diferenciar capacidade do host, política salva e alcance efetivo da conversa. Por exemplo, o perfil pode permitir commit de forma geral enquanto a conversa oferece o repo em leitura. Ao editar o alvo, um conflito de revisão deve manter o rascunho e mostrar o valor que mudou, sem aplicar silenciosamente a edição antiga.

## Git gerenciado

### Catálogo, escopo e padrões de lançamento

| Ação | Escopo obrigatório | Padrão recomendado para o primeiro piloto |
| --- | --- | --- |
| Ler histórico, status e diff | Repositório e cópia de trabalho cadastrados | Permitir |
| Criar branch ou trocar a branch de trabalho | Repositório, branch de origem e padrão de destino | Permitir dentro da cópia do bot, com proteção para alterações locais |
| Criar commit | Repositório, branch de trabalho e conjunto de mudanças do bot | Permitir em `oficina/*` |
| Buscar alterações com `fetch` | Remoto cadastrado e refs permitidas | Permitir de `origin` cadastrado |
| Atualizar branch com `pull` | Remoto, origem e branch local vinculada | Avanço direto em cópia limpa. Divergência exige uma decisão própria. |
| Enviar commits com `push` | Remoto, ref de destino e commit ou conjunto de commits identificados | Aprovação em branch de trabalho. Bloquear atualização direta de branch protegida. |
| Abrir ou atualizar PR | Provedor, repositório e branches de origem e destino | Aprovação inicial. A autorização de push não autoriza abrir um PR. |
| Integrar PR, publicar tag, apagar branch ou fazer force push | Operação explícita e alvo exato | Bloquear no piloto. Merge segue a aprovação e as proteções já existentes. |

- O executor identifica repositórios por cadastro e raiz canônica no Mac. Remotos são identificados pelo cadastro e destino normalizado. Comandos estruturados usam argumentos gerados pelo host, sem interpretação por shell e com opções de transporte controladas.
- Use a cópia de trabalho isolada da Oficina. O executor preserva alterações de outros usuários, confere a base e inclui no commit apenas as mudanças autorizadas na cópia. O host existente já grava commits com recibo e amarra revisão e testes ao SHA entregue.
- Para o `push`, a aprovação inclui remoto, ref de destino, SHA a enviar e estado esperado da ref remota. Se a ponta mudar, reavaliar a ação antes de enviar. O executor registra SHA remoto confirmado. A política do provedor prevalece sobre a decisão do perfil.
- Repositórios com automações ligadas a certas branches registram esse efeito no alvo. Permissão de push em branches de trabalho, merge e deploy são ações independentes.
- Credenciais do provedor são usadas pelo executor para ler, publicar ou gerenciar PR de acordo com a ação. Hooks, configuração local, redirecionamentos e outros mecanismos de execução do Git precisam respeitar a fronteira do host. Desabilite mecanismos configuráveis que o executor não consegue avaliar. Use o mesmo cuidado com configuração remota e submódulos.

### Contratos das operações Git

| Operação | O que o pedido fixa | O que a execução confirma |
| --- | --- | --- |
| Ler | ID do repo e do checkout, base SHA ou cópia específica e versão do escopo | Base que realmente foi lida, origem e tipo da cópia. |
| Branch e commit | Repo editável, worktree, branch completa, SHA pai esperado e revisão do conjunto de mudanças | Worktree pertence à tarefa, índice e árvore correspondem ao diff preparado, novo SHA e pai são os esperados. Se houver alteração concorrente da cópia, rejeitar a versão antiga e pedir nova inspeção. |
| Fetch | Repo, remoto cadastrado e refs permitidas | Atualiza referências de rastreamento permitidas e retorna os SHAs recebidos. O checkout do usuário fica fora dessa operação. |
| Pull | Checkout isolado, branch e SHA locais, ref remota, método de avanço e base remota observada | Avanço direto e cópia limpa. Divergência, mudanças locais ou avanço da ref exigem reavaliação. Merge e rebase interativos são decisões próprias. |
| Push | Remoto e ref exatos, SHA de saída, estado esperado do destino, efeito de publicação quando houver e aprovação aplicável | Precondição do destino e confirmação da ref remota. O piloto só oferece a opção quando o transporte e as proteções conseguem rejeitar alteração concorrente incompatível com a aprovação. Consultar a ref antes do push, por si só, ainda deixa uma janela de corrida. |
| PR e merge | Identidade do repo no provedor, origem e destino, revisão da proposta, SHAs e condições exigidas pelo host e provedor | ID do PR e SHA de origem aceitos. Antes de integrar, conferir checks, revisão, branch protegida e SHA alvo atual. Recibo distingue publicação de integração. |

Separar identidade lógica do repositório de seu checkout. O mesmo repositório pode ter mais de um checkout por dispositivo e o mesmo checkout pode servir duas salas com vínculos distintos. O perfil se refere ao repo e à política Git, enquanto o escopo da tarefa identifica checkout, worktree e base exatos. Repositórios aninhados continuam alvos independentes. Evitar deduplicação por path, nome ou domínio Zion isolado.

### Exemplo de ponta a ponta

O perfil **Dev local** permite editar a cópia de trabalho de `neo` e criar commit em `oficina/*`. Uma tarefa seleciona `neo` em edição e `neo-browser` em leitura. O host prepara os dois recursos com suas bases e reserva um worktree somente para `neo`. A edição do bot produz um conjunto para o executor. Criar commit retorna SHA e pai. Enviar ao remoto é outro pedido, que pode ficar aguardando aprovação sem travar a leitura ou perder o commit local. Se a ref remota mudar antes de publicar, o usuário vê a mudança e o aceite anterior perde validade. O histórico da tarefa continua exibindo o commit local, a aprovação antiga e o estado da publicação.

Se um futuro trabalho editar dois repos, preservar a identidade e o recibo de cada alteração. O teste integrado cobre a composição exata de SHAs e o cartão exibe integração por repo. Uma atualização de dois remotos pode falhar parcialmente. Reconciliação e compensação exigem decisões visíveis por alvo.

## Cofre e conexão PostgreSQL

- Reusar [Cofre de credenciais](../core/credentials/store.py), [resolução de segredos](../core/gateway/broker.py) e a lógica de autorização derivada já documentada no [piloto do Planejador](oficina-planejador-pilotos-diario.md). O [gateway atual](../core/gateway/executor.py) executa HTTP. SQL entra com executor e contrato próprios, reaproveitando autenticação, ciclo de credencial, aprovação, auditoria e convenções de erro quando servirem.
- Tipar a conexão com nome, ambiente, engine, destino cadastrado, base, referência de credencial, identidade do banco, política e estado. Segredos são resolvidos em memória no executor e ficam fora de prompt, logs, recibos e payload enviado ao adaptador do bot.
- PostgreSQL é o primeiro dialeto. O [fluxo de migração do Planejador](../core/crew/planner_migration.py) usa `asyncpg` para entregas aprovadas. Manter o caminho de consultas separado da ferramenta de migração.
- Validar TLS, identidade e destino da conexão onde aplicável. Aplicar allowlist de rede, sem destino fornecido pelo bot. Para base acessível só da LAN, usar executor aprovado naquela rede em etapa posterior, sem expor a base publicamente.
- A conta do PostgreSQL tem privilégios mínimos. Inicialmente, conexão de leitura com role dedicada, transações somente leitura e acesso preferencial a views aprovadas. Escrita usa outra conexão ou identidade com os grants exatos. Permissões sobre linhas e colunas sensíveis são reforçadas por grants, views ou políticas de linhas no banco.
- Testar conexão verifica acesso ao destino, identidade, capacidade indicada e limites. O teste não executa a query do bot nem exibe o segredo. Rotação e revogação invalidam aprovação pendente que dependa da revisão antiga e drenam conexões da revisão anterior.

### Cadastro e ciclo de vida da conexão

1. Criar o cadastro com identidade da conta, tipo, ambiente, endereço aprovado, base, ID da credencial e executor que tem rota de rede para o destino. Usar o nome legível como rótulo. Senha, token e material para autenticação são registrados pelo Cofre.
2. Na ativação, conferir cadeia TLS quando aplicável, destino e base, role efetiva, acesso apenas aos objetos do piloto e ausência de privilégios administrativos no executor de leitura. A autorização usa a identidade esperada da conexão e a política validada.
3. Ligar a conexão a perfis por ID. A listagem para cada bot expõe nome, ambiente, ações e objetos autorizados. A disponibilidade da credencial indica seu estado e mantém o material secreto com o executor.
4. Coordenar rede, pool e drenagem pela revisão. Configuração nova entra em rascunho ou pendente até teste. A fila pode continuar em outra conexão que já estava autorizada. Trocar credencial ou endpoint reavalia a conexão e invalida pedidos vinculados à revisão anterior.
5. Revogar bloqueia novas reservas, cancela operações quando o driver e o destino permitem e drena o pool. Arquivar preserva recibos conforme retenção. Remover uma credencial usada por outras conexões requer conferir todos os vínculos afetados.

SQL de consulta e SQL de migração têm destinatários e modelos de aprovação próprios. O conector SQL pode compartilhar o resolvedor e a infraestrutura de auditoria do gateway. Rotas, contrato de conexão, identidade de execução e política distinguem engine e credencial. Uma referência antiga por slug HTTP continua apontando apenas para a conexão de origem.

## Gerenciador de Queries

### Regras da conexão

| Regra | Comportamento |
| --- | --- |
| Operações | Configurar `SELECT`, `INSERT`, `UPDATE`, `DELETE`, DDL e chamadas de funções. Na primeira versão, apenas o subconjunto seguro de `SELECT` é habilitável. |
| Relações | Permitir schemas, tabelas e views por referência canônica. Bloqueios explícitos prevalecem, inclusive em consultas indiretas reconhecidas. Identificadores ambíguos ou indisponíveis são recusados. |
| Colunas e linhas | Usar projeções aprovadas, views, máscaras ou políticas de linhas no banco. Expandir `*` apenas se a política consegue comprovar quais colunas saem. |
| Limites | Definir prazo, linhas e bytes retornados, concorrência por conexão e por bot, cardinalidade de escrita e, quando fizer sentido, limite de custo operacional. |
| Consultas salvas | Versionar SQL estruturalmente fixo e os parâmetros aceitos, com tipos, faixas, validação, responsáveis e escopo. O bot seleciona a consulta e fornece parâmetros tipados. |
| Exportação | Tratar resultados extensos, saída em arquivos e encaminhamento a terceiros como ações próprias. Aplicar limites de retenção e visibilidade. |

### Fluxo da consulta

1. O bot propõe consulta de leitura ou seleciona uma consulta salva em conexão autorizada. O Core vincula a proposta ao bot, ao turno, à conexão e à revisão da política.
2. Validar com parser do dialeto PostgreSQL. Avaliar uma instrução por vez. Percorrer a árvore para identificar operações reais, CTEs, consultas internas, aliases, relações, funções e recursos com efeitos colaterais. A implementação inicial adota um subconjunto explícito e recusa sintaxe que não consegue provar segura.
3. Resolver objetos e privilégios com metadados do destino sob identidade restrita. Fixar o contexto de resolução de nomes. Tratar alteração de schema, views redefinidas e funções não aprovadas como motivo de revalidação. Reforçar o allowlist com as permissões do banco.
4. Produzir decisão e motivo. Bloquear escrita escondida em CTE, bloqueios de linha, execução dinâmica, comandos de cópia, DDL e funções fora da lista aprovada na fase de leitura. Consultas com falha de parsing ou resolução são recusadas.
5. Caso exija aprovação, mostrar conexão, ambiente, ação, objetos, SQL e parâmetros conforme a visibilidade do aprovador. Vincular o aceite à consulta, aos parâmetros e à revisão exatos. Uma prévia que consulte dados passa pela política de leitura. Usar estimativas como estimativas, e não rodar a escrita para gerar uma prévia.
6. Executar com parâmetros vinculados pelo driver, prazo, limite de linhas e orçamento de saída. Impor o modo de transação e as permissões no banco. Cancelar no servidor e reciclar a conexão se o cancelamento ficar inconclusivo.
7. Nas fases de escrita, aplicar dentro de transação, conferir o número de linhas modificadas antes do commit e gravar recibo idempotente no mesmo destino quando possível. Excesso de linhas reverte a transação. Se a confirmação do commit se perder, reconciliar antes de repetir. Só oferecer DML em alvos cujos gatilhos, cascatas e demais efeitos o limite consegue cobrir.
8. Redigir a auditoria e devolver resumo, resultado limitado ou erro acionável. O histórico guarda bot, alvo, revisão da política, decisão, aprovação, duração, contagem e estado do commit. SQL bruto, parâmetros e amostras sensíveis ficam sujeitos à política de retenção e acesso.

### Escrita e produção

- Primeiro habilitar escritas por consultas salvas em homologação, com predicado e cardinalidade revisados. Testar repetição, corrida entre aprovação e execução, cancelamento após a escrita e confirmação perdida após commit.
- `UPDATE` por chave, inserção com esquema fixo e `DELETE` são capacidades independentes por conexão e relação. Um `WHERE` não comprova que poucas linhas serão afetadas.
- Em produção, credenciais de leitura são o padrão. Ampliar para escrita exige política explícita do alvo, teste de rollback, aprovações aplicáveis e auditoria que permita reconstituir a operação. DDL e migração continuam no fluxo específico de migração. Para dados apagados, recuperação depende da estratégia de backup e restauração do banco.

### Fronteiras da primeira versão SQL

- **Entrada.** Suportar o dialeto PostgreSQL na versão validada em P0. Selecionar parser que exponha a árvore da instrução e fixar sua versão. A autorização depende da árvore, da resolução no banco e da política.
- **Resolução.** O piloto começa com relações aprovadas e identificadas no catálogo da conexão. A interface pode exibir nomes qualificados e o validador trabalha com o objeto identificado. Definições aprovadas de views e funções fazem parte da revisão de segurança relevante. Construções que ocultem dependências ainda não monitoradas são recusadas. Identificadores vindos do bot são resolvidos por catálogo, e parâmetros de valores são vinculados pelo driver.
- **Privilégios e saída.** Reforçar o escopo no banco com role de leitura e objetos mínimos. Conexões que carregam várias contas usam isolamento de linhas apropriado e dados sensíveis passam por views ou políticas de coluna. O executor limita também bytes, concorrência e prazo. O cartão distingue linhas devolvidas, resultado truncado e contagem total indisponível.
- **Prévia de escrita.** Mostrar ação, alvo, colunas, filtros, parâmetros autorizados, limite e, quando possível e autorizado, estimativa ou candidatos visíveis. A prévia representa o que era observável naquele instante. A contagem efetiva e a validação do limite pertencem à transação de escrita.
- **Escrita em homologação.** Começar com templates por chave ou lista pequena, aprovados por alvo. Se gatilhos, cascatas ou funções podem produzir efeitos além do contrato, manter aquele alvo indisponível para escrita até haver prova de contenção. Prever idempotência no destino ou reconciliar a unidade de negócio antes de retry.
- **Retenção e audiência.** A mesma conexão pode estar autorizada para um bot e fora do alcance do restante da sala. A política identifica o destino do resultado. Em chat coletivo, só incluir dados na resposta ou na síntese se a audiência puder recebê-los. A revogação interrompe novas leituras e novas entregas. Resultados já recebidos passam pela política de histórico e retenção da Oficina.

### Cenários que o Gerenciador deve conseguir explicar

| Proposta | Regra aplicada | Estado apresentado |
| --- | --- | --- |
| Relator consulta `relatorios.faturas_resumo` | Conexão de leitura, view permitida, filtros e limites da conexão | **Permitida**, com teto de saída e recibo se efetivamente executada. |
| Consulta inclui `financeiro.dados_bancarios` misturada a uma relação liberada | Bloqueio da relação aplica-se ao conjunto da instrução | **Bloqueada**, com a relação quando o usuário tem visibilidade dela. |
| Ajuste de saldo em Estoque com template aprovado em homologação | `sql.update` por alvo, template versionado e limite de linhas | **Pedir aprovação**. O cartão mostra a consulta e os parâmetros autorizados. |
| Saldo foi alterado por outra operação entre prévia e escrita | Precondição ou limite efetivo mudou | **Revisar alterações** ou transação revertida, conforme a regra do template. |
| ACK perdido após uma escrita | Resultado ainda depende do recibo do destino | **Resultado desconhecido**. Reconciliar antes de repetir. |

## Dados, integração e observabilidade

- Versionar **perfis e vínculos** por conta, com referência aplicada a cada bot e autorização local por dispositivo quando necessária.
- Vincular **alvos Git** a repositório cadastrado, remoto estável e escopo de branches. Quando o repositório tiver outros fluxos de trabalho, o registro referencia sua política existente.
- Gravar **conexões e políticas SQL** com referência ao Cofre, revisão da política, relações e limites permitidos, consultas salvas com revisão e catálogo mínimo visível ao bot.
- Relacionar **pedidos, autorizações e recibos** ao turno, ação, decisão e aprovação. Reutilizar o padrão de grants do Planejador e o fluxo de aprovação comum da Oficina.
- Consultar a **auditoria** por bot, alvo, operação e decisão. Mostrar quais alterações de perfil ampliaram ou revogaram acesso. Contabilizar autorização negada, aprovação vencida, cancelamento, tempo excedido e resultado desconhecido. Redigir segredos e parâmetros sensíveis e aplicar a política de retenção ao conteúdo.
- Manter a **compatibilidade** do Desktop pelos modos vigentes. O Core só oferece capacidades confirmadas por host compatível. Mudanças aditivas começam desligadas. Migrar acesso total local e configurações atuais de Zion e repositório sem ampliar permissões por inferência.

### Modelo de dados para o plano unificado

Os nomes são campos do contrato, a confirmar antes das migrações. Reutilizar entidades da Oficina quando tiverem o mesmo significado e ciclo de vida.

| Registro | Identidade e relação | Revisão ou estado relevante |
| --- | --- | --- |
| Perfil de permissão | Conta, ID do perfil e nome de exibição. Vínculo de um perfil ativo para cada bot da conta. | Revisão administrativa e revisão efetiva da política. Perfil usado só é removido após resolver os vínculos. |
| Regra do perfil | Perfil, ação do catálogo, alvo ou seletor permitido, decisão e limites explícitos. | Atualizada com a revisão do perfil. Informar quais bots serão afetados. |
| Recurso Git ou pasta | ID de catálogo, conta, tipo e vínculo com sala. ID distinto para origem local no dispositivo, checkout ou pasta física. | A origem tem revisão de cadastro. O conteúdo atual segue sua própria versão. Caminho absoluto fica no host. |
| Escopo de execução | Conta, sala ou conversa direta, turno ou tarefa, bot, dispositivo, origem do pedido e seleção de recursos. | Revisão do perfil e vínculos, modo por recurso, base Git por repo, versão de referências fixadas. |
| Política Git | Repo, remotos cadastrados, regras por ref e operações, efeito conhecido de publicação ou integração. | Revisão de política, identidade do remoto e precondições de refs. |
| Conexão SQL e política | Conta, ID tipado, referência do Cofre, role, executor e ambiente. Relações canônicas, operações, limites e templates versionados. | Revisões independentes de credencial, destino, política e catálogo. A UI mostra o estado que precisa revalidar. |
| Pedido, aprovação e recibo | IDs já descritos no ciclo de operação. O grant do Planejador pode ser associado como autorização de origem. | Chave idempotente, revisão exigida, prazo, decisão, estado e evidência da tentativa. |

### Onde cada parte executa

| Superfície | Ações e dados |
| --- | --- |
| Desktop | Gerenciar perfis, selecionar pasta/checkout nativamente, confirmar o grant local, exibir aprovações, configurar conexões e política e mostrar recibos. Escritas administrativas passam por rotas autenticadas com revisão esperada ou pelo IPC local quando o dado pertence ao Mac. |
| Core | Manter catálogo, vínculos e políticas. Validar conta, bot, turno e seleção de recursos. Gerar a decisão, autorizações, pedidos e recibos comuns e despachar ao executor compatível. Filtrar os alvos e resultados expostos na conversa. |
| Host do Mac | Confirmar raiz, checkout, base, dispositivo, permissões locais e versão do adaptador. Executar as ferramentas nativas do Mac e de Git. Preservar o diário para parar, retomar ou reconciliar. |
| Executor SQL | Validar a consulta e o destino com o driver, resolver a credencial para a conexão autorizada, impor limites e devolver recibo estruturado. No piloto, executar no ambiente aprovado que alcança o PostgreSQL e consegue resolver o Cofre. O host local para bancos de LAN depende de uma fase com o mesmo contrato. |
| Planner e gateway | Origem e consumo de autorizações existentes nos seus domínios. O Planejador descreve efeitos e pré-requisitos. Gateway HTTP mantém seu protocolo. Ambos podem consumir decisões comuns quando a integração estiver verificada. |

### Migração, desligamento e incidentes operacionais

1. Adicionar schemas e rotas versionados. Primeiro ler modos antigos e novos. Desktop antigo mantém a UI e o escopo já aceitos. Desktop e Core novos trocam capacidades e só habilitam a seção nova quando suportada. Envios multi-repo exigem host compatível.
2. Preservar permissões legadas de Zion, repositório e grant local. Um perfil novo só entra em vigor quando atribuído e validado para os dispositivos afetados. Preservar no histórico a versão da política usada por ações existentes.
3. Lançar com capacidades separadas para perfis, Git remoto, conexões, SQL de leitura e SQL de escrita. Se for necessário suspender, bloquear novas admissões da capacidade, invalidar aprovações ainda não usadas e permitir reconciliação de efeitos já despachados. Não apagar recibos ou histórico da operação ao reverter UI ou configuração.
4. Em incidente de credencial ou escopo, revogar vínculo, conexão ou grant afetados, rotacionar material se necessário e identificar execuções por alvo e revisão. Conferir o estado remoto e as operações em andamento. Ações externas que já foram confirmadas usam procedimentos próprios de recuperação, como PR corretivo ou restauração aprovada.
5. Guardar logs técnicos redigidos com referência ao turno e ao recibo. Definir retenção de texto de consulta, parâmetros e dados de saída na P0. Usar o histórico de decisões para diagnosticar uma recusa sem ampliar a visibilidade sobre objetos ou segredos da conexão.

## Etapas, dependências e evidências

| Fase | Entrega | Critério de aceite |
| --- | --- | --- |
| P0 — Contrato e testes de fronteira | Definir catálogo inicial, resolução de políticas, decisões auditáveis e capacidades suportadas por adaptador e Mac. Medir o terminal restrito. | Matriz de testes em Claude/Codex prova que a política anunciada impede saída do escopo. Capacidade sem isolamento verificado aparece indisponível. |
| P1 — Perfis de permissão | CRUD com revisão, atribuição a bots, UX nas configurações e diagnóstico do Mac via ferramentas mínimas. | Criar e reutilizar perfis em dois bots, revogar um alcance, resolver edição concorrente e preservar a permissão local existente. |
| P2 — Git no host | Status/diff, branch, commit, fetch/pull restritos. Push com aprovação por remoto, ref e SHA. | Repositório e remoto descartáveis provam sucesso e recusa para alvo errado, branch protegida, ponta alterada, hook impróprio, cancelamento e retry. PR e merge entram depois da prova de push, reaproveitando o fluxo protegido. |
| P3 — Cofre e conexões | Conector PostgreSQL com role de leitura, cadastro no Cofre e atribuição por perfil. | Conectar em banco descartável com credencial sintética, testar credencial errada, rotação, revogação e isolamento entre bots e contas. Verificar que nenhum segredo chegou ao prompt, Desktop, histórico ou diário. |
| P4 — Gerenciador de Queries de leitura | Políticas por conexão, catálogo visível, parser de leitura, limites, consultas salvas e histórico. | Entregar dados de uma view aprovada e recusar tabela proibida, CTE com escrita, função não aprovada, relação ambígua, leitura fora do escopo e exportação sem permissão. Testar prazo e limite com banco descartável. |
| P5 — Escritas limitadas | Consultas salvas de escrita, prévia, aprovação exata, transação, limite de linhas e recibos idempotentes. | Em homologação, provar que cancelamento, parâmetros diferentes, revisão revogada e excesso de linhas impedem commit. Perda do ACK é reconciliada antes de qualquer repetição. |
| P6 — Piloto e operação | Ativar gradualmente e documentar revogação, restauração, auditoria, alertas e migração de perfis atuais. | Relator e bot de código passam pelo caminho real do Desktop. Mudanças do piloto podem ser revogadas sem afetar chats de leitura. Produção de escrita exige aceite específico do dono. |

P2 e P3 podem avançar em paralelo após o contrato compartilhado. P4 depende de P3. P5 depende de P4 e começa com homologação. P6 acompanha cada ativação em vez de tratar implantação e verificação como a mesma etapa.

### Entregáveis por fase

| Fase | Antes de começar | Resultado verificável para entregar à fase seguinte |
| --- | --- | --- |
| P0 | Selecionar os candidatos de Workspace, provedores, Mac e PostgreSQL representativos. | Tabela de ações por adaptador, contrato de IDs e revisões, regra de decisão com exemplos, mapear onde a autorização e o recibo persistem. Prova descartável de isolamento do Git e de autorização SQL de leitura. |
| P1 | Fechar catálogo inicial e contrato de vínculo com bot da P0. | Migrations aditivas e UI de perfis, configuração efetiva, diagnóstico no host, descoberta de capacidade e migração dos controles atuais. Comparar estado real de acesso do mesmo bot antes e depois. |
| P2 | Alvo Git, checkout e escopo da tarefa vindos do cadastro comum. | **P2a** status/diff, branch e commit isolado com recibo. **P2b** fetch/pull e depois push com proteção de destino e aprovação. Escopo que só precisa de commit local depende de P2a. PR e integração usam sua autorização própria após essas provas. |
| P3 | Resolver propriedade da credencial e local do executor SQL. | Cadastro tipado, prova com segredo sintético, leitura de estado, teste sem dados do cliente, vinculação por perfil e drenagem da revisão anterior. Selar política de rede e identidade do banco. |
| P4 | Política, conexão de leitura e catálogo mínimo de objetos na P3. | Validador de leitura, consultas salvas e execução pela role dedicada. Auditar objetos, classes de recusa, volume, tempo e visibilidade em chat coletivo. |
| P5 | Leitura comprovada, alvo descartável ou homologação, aprovação durável e estratégia de reconciliação. | Ajuste de dados por template com resultado consistente sob retry, ACK perdido, mudança de predicado e revogação. Iniciar por uma operação de escrita em uma relação e expandir por aceite. |
| P6 | Matriz das capacidades da respectiva fase e cenário de retorno verificados. | Relatório de piloto pelo Desktop, instruções de desligar por capacidade e recuperar, contagem de recusas explicadas e evidência de operação real no alcance escolhido. |

### Matriz mínima de verificação

| Família | Casos positivos e negativos a reproduzir |
| --- | --- |
| Isolamento | Duas contas, duas salas, dois bots com o mesmo provider e dois Macs. Verificar listagem, ações, decisões, cópias de trabalho e síntese. Testar alteração de configuração local em um Mac sem propagação implícita para o outro. |
| Concorrência | Dois dispositivos editando o mesmo perfil, aprovações simultâneas, duas tarefas na mesma ref, revogação com operação enfileirada, retomada com revisão antiga e recurso movido durante abertura. |
| Workspace e Git | Repo fora do escopo, repo aninhado correto, pasta ao vivo em leitura sem herdar escrita, edição isolada de um repo com outro em leitura, alteração de conteúdo antes de commit, mudança de ref após aprovação, callback perdido e efeito remoto parcial. |
| Cofre | Perfil sem vínculo, rotação durante uma aprovação, credencial compartilhada, host fora da rede autorizada, identidade PostgreSQL divergente e vazamento de material secreto no prompt, cartão, logs ou recibo. |
| SQL de leitura | Consulta permitida, objeto bloqueado em consulta interna, CTE com efeito de escrita, função não aprovada, relação recriada, alias ambíguo, excesso de bytes/linhas, prazo excedido e leitura em sala com audiência diferente. |
| SQL de escrita | Parâmetros modificados após aceite, contagem efetiva acima do teto, precondição de linha alterada, política revogada, cancelamento durante transação, confirmação perdida após commit e segundo despacho da mesma operação. |
| Evolução | Desktop antigo com Core novo, Core antigo com Desktop novo, host sem capacidade e recuperação de operações da versão anterior após desligar a capacidade nova. |

Medir antes de ampliar. Registrar tamanho de payload, tempo até decisão, tempo de execução, saturação por conexão e tempo de cancelamento. Tratar quantidade de linhas, bytes, prazo, taxa e concorrência como parâmetros configuráveis. A P0 define os valores iniciais a partir de dados de um ambiente representativo.

## Critérios para a primeira entrega

- Cada bot mostra qual perfil está aplicado e quais operações dependem de aprovação.
- Um bot pode trabalhar com Git na própria branch e outro pode consultar uma view PostgreSQL com sua role de leitura.
- O usuário vê exatamente o alvo e o motivo cada vez que a Oficina permite, pede aprovação ou bloqueia uma operação.
- A revogação impede novas execuções e invalida aprovações pendentes incompatíveis. Operações em andamento têm cancelamento e estados auditáveis.
- Credenciais são gerenciadas pelo Cofre e nunca são dadas ao bot. SQL de escrita em produção, force push, exclusão de branches e DDL ficam fora do primeiro piloto.

## Consolidação com o plano de Workspace e outros planos

O plano de Workspace consultado já propõe um catálogo por sala vinculado a repos e pastas reais, seleção por turno, revisão por fonte e worktree por repo editável. A convergência é separar cadastro, escopo do trabalho e decisão de autorização. A tabela abaixo indica onde ainda é preciso escolher um contrato comum. Ela serve também para cotejar versões posteriores ou outro plano enviado para consolidação.

| Decisão | Ponto que pode entrar em conflito | Proposta para o plano unificado | Fechar antes de |
| --- | --- | --- | --- |
| D1 — ID de repo e origem | Workspace pode criar um ID por vínculo ou caminho, enquanto Git gerenciado precisa de um repo lógico, remoto e checkout estáveis. | Usar cadastro lógico comum por conta. Sala referencia o recurso. Mac referencia origens e checkouts com identidade própria. Git cadastra remotos nesse repo. | Modelar o catálogo e migrar `default_repo`. |
| D2 — Modo de trabalho e poderes | **Editar** no Workspace pode ser interpretado como permissão de commit, push ou deploy. O Planejador já usa efeitos por ação e alvo. | **Editar** autoriza a área de trabalho do repo escolhido. Commit, push, PR, merge e deploy seguem decisões distintas. O acordo do Planejador limita o que foi pedido, e o perfil e o alvo aplicam os tetos. | Definir ações comuns e snapshots de tarefa. |
| D3 — Pasta ao vivo e terminal | A pasta ligada à sala é de leitura mediada. Um terminal que enxerga o path real como gravável poderia ampliar a capacidade prometida. | Leitura ao vivo por ID e caminho relativo via host. O runtime da tarefa restringe o acesso direto segundo o alcance efetivo. Escrita humana no painel Arquivos tem fluxo próprio. O modo total local é exibido como tal e fica fora da promessa de isolamento. | Provar no Mac a fronteira de fontes e terminal. |
| D4 — Escopo da sala e dos bots | Perfil pode conceder um recurso que não está vinculado à sala ou não foi escolhido para aquele bot. | Usar interseção entre perfil, política do alvo, vínculo da sala, seleção por bot, aprovação e disponibilidade do Mac. Se um recurso requerido faltar para alguém, exibir o recorte antes do envio. | Desenhar seletor, repasses e síntese. |
| D5 — Origem de preferência e migração | `default_repo`, `allow_repo`, `read_only` da sala e grant local antigo têm significados diferentes. | Tratar `default_repo` como pré-seleção, e `allow_repo` como permissão legada de leitura conforme seus escopos. Preservar o contrato legado das salas. Mudança de escopo ou de identidade de sessão gera nova validação. Acesso total continua sendo grant local explícito. | Compatibilidade Desktop/Core/host e migrações. |
| D6 — Base e versões | Git precisa de SHA fixo, enquanto pastas ao vivo mudam entre leituras. Invalidar tudo a cada salvamento interromperia o uso normal. | Separar revisão de cadastro e política da revisão de conteúdo lido. Registrar SHA e conteúdo fixado para testes e revisão. A pasta ao vivo registra a versão efetivamente lida em cada chamada. | Definir fingerprint do envio e evidências dos testes. |
| D7 — Uma ou várias escritas | A primeira entrega de Workspace escreve em um repo. Git/Planejador atuais têm aprovação, commit e revisão vinculados a um alvo. | Primeira integração com um repo editável e vários repos em leitura. Fase coordenada agrega worktrees, revisões e recibos por repo e um teste da composição. Integração parcial aparece por alvo. | Abrir o trabalho de múltiplas escritas. |
| D8 — Aprovações e recibos | Workspace, perfis, gateway e Planejador podem introduzir pedidos e estados concorrentes para a mesma ação. | Ter um ciclo durável de operação, decisão, aprovação, tentativa e recibo na Oficina. Reusar origem, versão e grant do Planejador quando aplicável. Usar mecanismo HTTP em memória somente no seu contrato de origem até uma migração própria. | Criar tabelas e contratos de aprovação de novas ações. |
| D9 — Cofre e catálogo de recursos | Cofre, gateway e Workspace podem duplicar conexão e referência ao segredo ou tratar SQL como uma conta HTTP. | Cofre mantém o ciclo da credencial. Conexão é um alvo tipado com política própria. Workspace pode referenciar conexão depois que existir seleção de SQL por sala, sem armazenar o segredo. O piloto vincula a conexão ao perfil e usa o executor SQL. | Definir entidades e APIs de conexão. |
| D10 — Audiência e revogação | Um bot pode reter conteúdo na sessão ACP e repassar uma leitura ou resultado SQL a outro bot. | Registrar origem, escopo e versão do conteúdo entregue. Revalidar audiência antes de reutilizar o resultado. Ao revogar, encerrar contexto derivado quando necessário e proteger novas entregas. Conteúdo já recebido segue política de histórico. | Liberar síntese, repasse e continuidade de sessão com recursos novos. |
| D11 — Produção, aprovação e infraestrutura | Branch que dispara deploy ou banco de produção com role de escrita amplia o efeito de um pedido aparentemente local. | Tratar ambiente e efeito do destino como restrições obrigatórias. Proteções de branch e grants do banco prevalecem. Implantação e escrita em produção exigem liberação específica no plano consolidado. | Lançar push remoto ou DML fora da homologação. |

### Dependências entre os cronogramas

| Fase de Workspace | Dependência proposta | O que pode andar em paralelo |
| --- | --- | --- |
| F0 — Contrato e prova no Mac | Combinar com P0 de perfis. Fechar D1–D6 e a representação de autorização/revisão de D8 antes de migrar. | Provas separadas de pastas, Git mediado e conexão PostgreSQL com credenciais sintéticas. |
| F1/F2 — Catálogo e pastas ao vivo | P1 para perfil e critérios do vínculo, mais o canal autenticado de leitura no Mac. | Cadastro de credenciais e conector de leitura P3 após o contrato de identidade e do Cofre. |
| F3 — Leitura de vários repos | D1, seleção por bot e captura de bases, com a fronteira de leitura comprovada. | P2a de commit isolado e P4 do Gerenciador de Queries após P3. |
| F4 — Uma edição com referências | P2a e F3, mais o contrato do Planejador para revisão, teste e entrega no SHA. | P2b de operações remotas, em piloto isolado. O caso de uso local já entrega commit. |
| F5 — Edição coordenada | F4 e correspondência de ações Git por repo. Se incluir integração remota, depende também da prova de P2b e da política de integração. | P5 SQL de escrita em homologação pode avançar com o mesmo ciclo de aprovação e recibo. |

### Como usar este documento na consolidação

1. Comparar o outro plano por **entidade, ação, superfície e fase**. Para cada item, marcar acordo, duplicidade, dependência, conflito ou fase posterior.
2. Adotar uma fonte de verdade por entidade. Fazer o mesmo para cada ato de aprovação e para o recibo final. Se duas propostas nomearem o mesmo alcance de formas diferentes, fixar o significado antes de escolher nome de tabela ou API.
3. Resolver primeiro D1–D6 e D8–D10, porque alteram identificadores e os pontos em que as autorizações são verificadas. D7 e D11 podem fechar para a primeira entrega com uma escrita por tarefa e os efeitos de produção fora do piloto.
4. No plano unificado, registrar a escolha, o comportamento legado que precisa continuar, a condição de recusa, as fases dependentes e o teste que demonstra a fronteira.

### Escolhas em aberto para fechar na P0

1. Escolher repositório piloto, remoto, prefixo de branches, fornecedor de Git e quais branches acionam publicação ou deploy. Confirmar quais operações podem usar credenciais do executor e como comprovar atualização condicionada da ref no push.
2. Escolher PostgreSQL piloto, versão do dialeto, ambiente, views de leitura e limites iniciais de tempo, saída e concorrência. Definir propriedade e compartilhamento das conexões atuais antes de escolher o schema SQL.
3. Confirmar se o primeiro perfil com terminal restrito precisa de rede intermediada ou se as ferramentas de Git, diagnóstico e SQL atendem ao piloto. Registrar as diferenças verificadas entre Claude, Codex e Neo.
4. Confirmar retenção, visibilidade de resultados, papéis de aprovação e o que a revogação consegue bloquear em sessões retomadas e dados entregues anteriormente.
5. Confirmar o vínculo entre mudança de perfil, revisão efetiva e aprovações, inclusive o que acontece se houver um grant de acesso total já concedido no Mac e o dono quiser aplicar um perfil estrito. A transição exige uma decisão local visível.
