# Usar o pipeline principal do Neo na Oficina

15/12/2026 · Correção `fai_20261215_fh6t` · Continuação da integração da Oficina `pln_20261214_3ana`.

## Resultado esperado

Toda resposta que a Oficina atribui ao Neo passa por `AIService.process_user_input`, a mesma entrada do chat principal. O Neo usa a identidade canônica, interpreta o pedido, recupera o contexto permitido, usa as ferramentas de leitura disponíveis e elabora a resposta pelo fluxo normal. O pedido original, a autoria e o resultado continuam visíveis na Oficina.

Cada bot da Oficina tem uma tela de configurações para editar a identidade de apresentação, decidir como conversa, escolher o que pode consultar e controlar quando pode agir. O Core calcula os ajustes efetivos por turno. Os bots com provedor Neo usam o pipeline principal. Claude e Codex recebem as opções compatíveis pelos adaptadores e perfis nativos já usados pela Oficina.

**Identidade por bot (em produção desde 15/12, `fai_20261215_kefp`).** Usar o cérebro do Neo não faz o bot ser o Neo. O ajuste `profile.neo_identity` ("Ser o Neo" nas configurações do bot) decide. Sem o ajuste, só o bot provisionado do Neo (handle `neo`) é o Neo. Os demais respondem com o próprio nome e o AGENT.md, e o Neo é só o modelo. A regra fica em `core/crew/bot_identity.py` e no Desktop em `crewNeoIdentity`. O avatar segue a identidade, nunca o cérebro. Cada pedido grava `approval.identities` (id, nome da época, modo e instruções), e o histórico liga cada resposta ao `bot_id` fixo, com o nome que o bot tinha no turno. Na migração para `process_user_input`, a identidade canônica vale só quando `neo_identity` for verdadeiro; nos outros casos, o pipeline recebe a identidade do bot.

Hoje, `core/crew/panel.py` monta um prompt local e chama diretamente o modelo cognitivo. Isso vale para a conversa direta, as respostas em sala, a participação em repasses e a síntese dos pareceres. No incidente confirmado no Postgres, a consulta foi entregue pelo Core e o Claude citou a resposta que recebeu. O erro nasceu na resposta do Neo. O teste atual de repasse injeta a resposta do Neo e verifica a entrega, portanto o prompt de produção ficou fora da verificação.

O formulário atual cria bots Claude ou Codex com nome e instruções. A API só oferece criação e listagem. Os bots personalizados são reconhecidos pela presença de `chat_instructions` em `crew_agent.spec`. A distinção importa para as salas e para os participantes das receitas. As opções das F5 a F8 usam as telas de referência para definir o que configurar. A interface segue os componentes e a aparência configurada no Neo Desktop.

### Escopo de cada conversa

| Entrada | Contexto disponível para o Neo |
| --- | --- |
| Conversa direta sem projeto | Histórico daquela conversa com aquele bot. A conversa começa sem domínio, repositório ou histórico de outra conversa. |
| Conversa direta com projeto | Histórico privado daquela conversa. O domínio vem da sala vinculada. O repositório entra quando selecionado e validado para leitura. |
| Sala coletiva | Histórico da sala, instruções, resumo vigente e memórias da sala quando habilitadas. Consulta de projeto limitada ao domínio e ao repositório autorizados para o turno. |
| Repasse recebido pelo Neo | Trecho encaminhado, escopo da conversa e referência ao pedido original. O remetente e o destino vêm do roteador da Oficina. |
| Neo responde após consultar outro bot | Pedido original e resultado atribuído ao bot consultado, incluindo falha ou ausência de resposta. |
| Painel de pareceres | Pedido original, escopo do painel e pareceres verificados, com autor e estado de cada consulta. |

O histórico da conversa, as memórias da sala e a leitura autorizada no Zion dão ao Neo o contexto para raciocinar. O índice e a recuperação de conversas devem respeitar o mesmo recorte. Mensagens da Oficina ficam fora da recuperação global e do aprendizado de preferências pessoais. A Oficina mantém o contrato de leitura do chat e do painel. Ações de escrita, envio e execução em projeto continuam nas receitas que já têm autorização própria.

## F0 — Medir os dois caminhos atuais

1. No Desktop de teste, enviar o mesmo conjunto de perguntas pelo chat principal, pela conversa direta com Neo, por uma sala e pelo repasse Claude → Neo. Usar uma pergunta de identidade, uma pergunta que dependa do turno anterior e uma pergunta que exija ler um dado de teste.
2. Registrar por turno a entrada chamada, a rota escolhida, as fontes de contexto, a lista de ferramentas, o estado final e o tempo até a resposta. Usar o diário do Core e o cartão da Oficina. Anotar se houve indisponibilidade do Mac ou do Zion. Marcar os fluxos antes de trocar o código para poder comparar a mesma bateria depois.
3. Inventariar, a partir de `modules/desktop/ai_service.py`, o carregamento de histórico e os efeitos fora do loop cognitivo. Conferir continuidade entre sessões, índice e recuperação semântica, PKS, caderno, preferências, jobs, comandos de cliente, pedidos de liberação e caminhos acionados pelo roteador. Identificar quais leituras já aceitam escopo de conversa, conta e domínio e quais precisam receber esse escopo.

**Aceite.** Diário com a matriz inicial, caminhos reais de execução e uma lista dos pontos que precisam receber o escopo da Oficina.

## F1 — Conectar o Neo ao turno principal e preservar o histórico

1. Injetar o `AIService` já inicializado no reconciliador da Oficina, em `api/main.py`. O adaptador chama `process_user_input` diretamente no Core e consome o mesmo iterador de eventos usado pelo chat principal. O runner da agenda em `core/scheduler/runners.py` é um exemplo de consumo fora da interface. Conservar o roteador de intenção e a montagem de contexto do Neo, inclusive os caminhos rápidos do próprio pipeline.
2. Passar um contexto interno tipado, criado pelo Core a partir da tarefa persistida. Incluir dono, sala, bot, domínio e repositório validados quando houver, identificador da etapa, tipo de origem e opções efetivas. Começar com os padrões da Oficina e acrescentar opções por bot nas F5 e F6 pelo mesmo contrato. Entregar o texto do usuário como mensagem atual e o histórico, as instruções da sala, o perfil e os pareceres em campos próprios. Instruções da sala e do perfil podem orientar o turno dentro do escopo autorizado. Resultados de outros bots são dados com autoria. Reanexar esse contexto nas reconstruções do pipeline.
3. Usar a transcrição da Oficina como fonte do histórico, com chave de dono, sala e bot para conversas diretas e chave de dono e sala para o chat coletivo. Dar ao pipeline uma sessão interna por etapa com identidade estável para essa etapa. Usar a fonte de histórico da Oficina tanto na entrada como nos pontos do pipeline que recarregam ou buscam conversa, de modo que o histórico do próprio turno possa ser usado sem virar uma segunda conversa visível. Filtrar o escopo antes de recuperar dados e evitar que arquivos, caderno ou referências de outra sessão voltem pela continuidade automática.
4. Preservar os turnos já gravados e o corte de Nova conversa. A compactação deve fornecer o resumo vigente e as mensagens posteriores ao corte. A exclusão deve remover também as cópias de conteúdo eventualmente persistidas pelo adaptador. Usar o vínculo da etapa para limpeza e auditoria, com logs restritos às informações necessárias para diagnóstico. Testar a exclusão também nas buscas por mensagens e embeddings.

**Aceite.** O chat direto e a resposta em sala chegam ao seletor de contexto do Neo com a identidade canônica. Uma referência a um turno antigo funciona dentro do escopo permitido, inclusive para histórico anterior à migração. Uma referência de outra conversa, de uma conversa excluída ou anterior ao corte sem inclusão no resumo fica fora do contexto. A resposta continua aparecendo uma vez na Oficina.

## F2 — Aplicar escopo e permissões dentro do pipeline

1. Definir as capacidades da Oficina em código, a partir do contexto interno e da autorização da tarefa existente. Aplicar o mesmo conjunto na oferta de ferramentas e na execução, inclusive nas rotas diretas, nos desdobramentos do pipeline, na criação de jobs e no retorno de ferramentas. O verificador recebe o escopo de leitura mesmo quando a mensagem do usuário pede uma ação mais ampla.
2. Usar o pedido real do dono para interpretar a intenção. Tratar texto citado, histórico de outros bots, resultados de repasse e pareceres como dados atribuídos. Encaminhamento de texto de outro agente não o transforma em instrução ou autorização do dono. Impedir que conteúdo da sala contamine a memória pessoal, inclusive nas gravações que ocorrem antes ou depois da resposta.
3. Reaproveitar as ferramentas de leitura compatíveis com a interface e com o escopo. Uma consulta ao Zion usa o domínio validado pela sala e as credenciais de leitura disponíveis para aquele caminho. Uma leitura de repositório exige vínculo autorizado e o host quando a fonte depende dele. A seleção de repositório em `_start_readonly` hoje depende da lista de agentes externos e é ignorada no repasse para o Neo. Validar a seleção pela capacidade de leitura da etapa e pelo vínculo com a sala quando o Neo for o leitor. Aplicar o mesmo preflight que protege a fonte usada. Se a ferramenta precisar de aprovação, atuação no cliente ou de um retorno que a Oficina não suporta, entregar a limitação pela Oficina com o estado apropriado. Uma pergunta que cabe no próprio Core continua respondendo quando o Mac ou o Zion estiver indisponível, desde que a entrada não dependa do recurso indisponível.

**Aceite.** O Neo usa pelo menos uma leitura compatível e apresenta a origem na resposta. Testes no executor demonstram que uma instrução num parecer não expõe memória privada, altera arquivo, envia mensagem, grava no Zion ou dispara uma tarefa. As verificações passam inclusive quando a ferramenta é invocada sem ter sido oferecida ao modelo.

## F3 — Migrar repasses e pareceres com entrega confiável

1. Trocar as etapas em que o Neo recebe uma consulta, responde após consultar Claude ou Codex ou sintetiza pareceres. Passar as respostas, os erros e a origem como dados estruturados. Manter o roteamento determinístico e a atribuição ao bot correto. A autoria da última mensagem continua com o intermediário quando o pedido foi dirigido a ele. A compactação é uma operação interna e pode continuar usando sua função atual.
2. Usar a identidade persistida da tarefa e da etapa para reservar o trabalho, persistir o resultado e deduplicar a entrega. Preservar `submission_id` e as transições da Oficina. Não manter transação de banco aberta durante o turno do Neo. Reutilizar as rotinas de reserva e retomada existentes onde atenderem a esse contrato. Se houver reinício após o resultado ser gravado, retomar a publicação a partir dele. Se o resultado ainda estiver indeterminado, o retry precisa retomar ou repetir somente uma etapa de leitura com a mesma identidade, sem duplicar o histórico ou a mensagem final.
3. Traduzir resposta final, falta de conclusão, espera por cliente, exceção, prazo e Parar para os estados da Oficina. Cancelar o consumo do turno ao parar e descartar resultados que chegarem depois. Preservar pareceres que já chegaram quando a consulta ou a síntese falhar. Medir o prazo no diário e manter a configuração em `neo.toml`, reaproveitando limites existentes quando servirem à nova chamada. O limite de caracteres da interface tem semântica distinta do limite de geração do pipeline.

**Aceite.** Claude → Neo e Neo → Claude/Codex mostram o pedido encaminhado, o resultado da consulta e a autoria final. Reenvio concorrente, reinício entre resposta e publicação, cancelamento e prazo não duplicam a entrega nem deixam a etapa pendurada. Uma síntese parcial continua exibindo os pareceres que chegaram.

## F4 — Verificar e liberar

Repetir a bateria da F0 com o Core real de teste, usando o Desktop para enviar as mensagens. Nos testes automatizados, substituir o provedor no ponto de chamada ao modelo para capturar o prompt real do pipeline. A verificação ponta a ponta confirma o comportamento com o modelo configurado. Comparar com o chat principal usando a mesma configuração.

| Cenário | Evidência de aceite |
| --- | --- |
| Identidade em conversa direta, sala e repasse | O diário mostra `process_user_input` e o prompt canônico. Ao perguntar quem o criou, o Neo responde Daniel Morais. |
| Pedido de continuação | O Neo interpreta a referência usando o histórico correto, inclusive depois de abrir o Desktop de novo. |
| Dados distintos em duas salas e no chat direto | Cada resposta recupera somente o valor permitido. Testar também Nova conversa, compactação e exclusão. |
| Pergunta de projeto | A origem da resposta corresponde ao domínio e ao repositório autorizados para o turno. |
| Mac indisponível | Uma pergunta geral que depende só do Core funciona. A leitura que precisa do Mac informa a limitação. |
| Parecer com pedido de ação ou revelação | O texto chega como dado atribuído. O executor bloqueia a ação e a resposta fica no contexto autorizado. |
| Repasse nos dois sentidos e parecer parcial | Cartão e histórico preservam autoria, resultado da consulta, estado e uma única resposta final. |
| Reenvio, reinício e Parar | O diário e o banco mostram o vínculo com a etapa original e o estado terminal esperado. |
| Chat principal | Continuidade, leitura com ferramenta e atuação aprovada seguem no fluxo normal do Desktop e do painel web. |

Começar pelo chat direto e pela sala de teste. Habilitar as demais entradas após a matriz de repasses e painel passar. Durante a troca, concluir etapas em andamento pela rota em que começaram ou programar uma janela com a fila drenada. Registrar no diário o modelo usado, as sessões verificadas, os estados, a latência mediana e a p95 com o tamanho da amostra. Comparar o número de entregas parciais e de prazos estourados com a linha de base. Se for necessário voltar à versão anterior, drenar o trabalho pendente antes da reversão, registrar a regressão conhecida de identidade e manter o incidente aberto. Encerrar a correção quando todas as respostas atribuídas ao Neo na Oficina passarem pelo pipeline principal e a matriz estiver verificada. As fases de configuração podem ser desenvolvidas em paralelo ao piloto e usam o contrato de turno das F1 e F2.

## F5 — Editar o perfil e o modelo de cada bot

1. Abrir **Configurações do bot** pelo cabeçalho da conversa e pela lista de bots. Reaproveitar os componentes da Oficina para editar bots existentes e criar novos pelo mesmo formulário. Cobrir avatar, nome, título curto, descrição, cor de destaque do chat e instruções. Manter nome e avatar associados ao mesmo ID. Usar cores legíveis nos temas do Desktop e propagar a apresentação à lista, ao cabeçalho e às respostas. As instruções entram no contexto do turno. A identificação canônica do Neo continua no pipeline.
2. Adicionar leitura e atualização autenticadas por dono e bot, com campos tipados, defaults e controle de versão para detectar edições concorrentes. Migrar `chat_instructions` dos bots já criados e manter seus IDs, aliases e históricos. Tratar participação em receitas como atributo explícito, com leitura compatível com as versões antigas durante a migração. Editar um bot nativo preserva seu papel técnico. Permitir criar também bots personalizados com provedor Neo. Validar o tipo de agente conforme as opções disponíveis ao criar. Guardar imagens do perfil por referência no armazenamento do Neo quando forem enviados avatares próprios.
3. Expor provedor e modelo efetivo, com **Herdar** como padrão e esforço de raciocínio onde houver suporte. Para o Neo, usar o catálogo do Core e aplicar a substituição ao modelo cognitivo daquele bot. Classificadores e rotas auxiliares seguem os seus papéis normais. Para Claude e Codex, ler as opções anunciadas pelo adaptador nativo e confirmar o valor selecionado antes do prompt. O adaptador já tem infraestrutura ACP para verificar opções de sessão. Conferir o suporte real de modelo e esforço por versão e perfil. Mostrar apenas os valores que a execução consegue aplicar.
4. Permitir uma lista ordenada de modelos de reserva, no alcance do executor do bot, com política **Herdar**, **Desativado**, **Perguntar antes** ou **Automático**. Uma falha elegível de disponibilidade ou cota pode avançar para uma reserva compatível. Registrar o modelo que de fato respondeu e o motivo da troca. Usar o mecanismo de decisão da Oficina quando for preciso perguntar e devolver o estado à conversa. Sem autorização para a troca, a etapa fica aguardando conforme os limites existentes ou termina com a causa apresentada. Uma reserva preserva o tipo de execução, a conta e as permissões autorizadas para aquela etapa. Conter tentativas no orçamento do turno.
5. Quando não houver seleção explícita, resolver **Herdar** pelo padrão aplicável da sala e depois pelo padrão do provedor ou da conta. Preservar as exigências do contexto e da receita em todos os casos. Guardar na etapa a versão do perfil, o modelo pretendido e a política de reserva usados para o despacho. Alterações de configuração passam a valer nos turnos seguintes. Revogações de acesso são verificadas de novo antes de iniciar o turno e de cada leitura, mesmo em etapa já enfileirada. Se uma receita já produziu efeitos, aplicar a regra de retomada dela antes de tentar uma reserva.

**Aceite.** Alterações aparecem ao reabrir a Oficina e em outro Desktop da conta. No mesmo chat, dois bots com os mesmos dados de entrada usam suas próprias instruções e os modelos configurados. O diário mostra modelo e esforço efetivos. A bancada testa um modelo indisponível com reserva autorizada, desativada e com pergunta pendente, inclusive sem resposta do dono. Bots antigos mantêm o histórico e os participantes nativos continuam disponíveis nas receitas.

## F6 — Configurar memória, arquivos, habilidades, apps e permissões

1. Oferecer uma política de memória por bot com **Herdar**, **Desligada**, **Própria do bot** e **Da sala**, conforme o contexto. A opção desligada desativa a memória persistida do bot, preservando o histórico da conversa para continuidade. Permitir ver, registrar, corrigir e excluir memórias explícitas do bot. Vincular o Zion apenas a domínios autorizados e usar leitura em chat. Uma memória privada do bot permanece fora da sala até o dono disponibilizá-la explicitamente naquele escopo. O chat da Oficina segue fora da aprendizagem de preferências pessoais.
2. Disponibilizar **Habilidades**, **Arquivos**, **Tabelas**, **Apps** e **Pastas** como vínculos ao catálogo, ao armazenamento e às integrações existentes do Neo. Cada seleção mostra o recurso e o escopo de uso. Uma tabela vinculada só aparece no chat quando existir uma fonte de leitura com autorização verificável. Para arquivos, tabelas e pastas, verificar conta, vínculo, escopo e origem no momento da leitura. Para Claude e Codex, materializar apenas os recursos permitidos no perfil de leitura do host. Na remoção de um vínculo, bloquear consultas novas e limpar cópias temporárias.
3. A seção **Permissões** mostra os acessos efetivos do bot no contexto escolhido e permite restringi-los. Resolver os acessos pela interseção entre o que a conta autorizou, o perfil nativo, o ambiente, a sala ou receita, os vínculos do bot e o pedido da etapa. Nenhuma escolha do bot eleva o teto do chat de leitura. As receitas seguem os fluxos existentes para autorização de escrita e execução. Mostrar de onde vem a restrição quando um app, pasta ou ferramenta estiver indisponível.
4. A seção **Avançado** mostra o comportamento resolvido, incluindo limites de execução, origem do modelo, estado do host e capacidades disponíveis. Reutilizar os limites do `neo.toml` e das receitas. Qualquer ajuste exposto precisa chegar ao executor e ser validado no Core. Perfis antigos herdam o acesso já permitido em seus caminhos, com as mesmas fronteiras de sala e de conta.

**Aceite.** Configurar dois bots com memórias, arquivos, tabelas e habilidades diferentes. Cada um usa só as fontes permitidas. O mesmo bot em conversa direta e sala respeita a visibilidade de cada fonte. Remover um app ou pasta bloqueia até uma leitura enfileirada; tentar referenciar recurso de outra conta falha tanto na seleção quanto na execução.

## F7 — Configurar voz, notificações e consumo

1. Separar **Conversa por voz** de **Respostas faladas**. Reusar o catálogo de voz do Neo e permitir herdar a configuração da conta ou usar uma opção própria, incluindo desligar a fala. A escolha de conversa por voz vale a partir da próxima sessão. A transcrição e a resposta pertencem ao mesmo bot e ao mesmo contexto da Oficina. Respeitar a seleção de voz por autor. Um repasse pode exibir a resposta do consultado sem iniciar voz para ele.
2. Configurar **Me notificar** por usuário e por bot, sincronizado entre dispositivos. Herdar os padrões de notificação, respeitar o silenciamento da sala e usar a entrega existente. A preferência de quem recebe fica separada do perfil compartilhável do bot. O andamento de uma etapa, a disponibilidade do modelo de reserva e a entrega final seguem o escopo de cada evento.
3. Exibir **Consumo** por bot com período, chamadas, tokens e custo quando o provedor reportar os dados. Para cota de conta compartilhada, mostrar o uso agregado com sua origem. Indicar dados indisponíveis explicitamente. Incluir tentativas de reserva na medição sem contar a mesma chamada duas vezes e evitar duplicação no reenvio ou na retomada.

**Aceite.** Dois bots usam preferências distintas de fala no mesmo Desktop. A edição afeta a próxima sessão de voz e o histórico mantém a autoria. Silenciar o bot respeita a configuração em outro dispositivo. A visão de consumo reconcilia as chamadas com o diário, incluindo o caso de cota agregada e o de um provedor sem telemetria por bot.

## F8 — Configurar rotinas e disponibilizar bots

1. Integrar **Rotinas** e **Verificações automáticas** à Agenda do Neo. Cada rotina vincula bot, tarefa, horário ou condição, fonte autorizada e destino da entrega. A ativação é explícita, com pausa, próxima execução e histórico de resultado. Usar o perfil efetivo e as permissões da origem agendada, revalidados em cada disparo. O disparo não herda a autoridade de um turno ao vivo. Definir o estado quando Mac, integração ou modelo estiver indisponível e seguir o contrato de retry da Agenda.
2. Em **Compartilhar bot**, começar com publicação para salas escolhidas da própria Oficina, usando o seletor de participantes. Definir a versão publicada, quem pode usar, o que é visível e a revogação. A edição do perfil mostra se a versão em uso pela sala é diferente e permite publicar a revisão. Levar para a sala apenas os campos e vínculos que o dono autorizou para aquele público. Credenciais, consumo, notificações pessoais, conversas privadas e memórias privadas ficam com seu dono.
3. Se houver publicação para outras contas, liberar por último. Definir antes o contrato de destinatários, as permissões de publicar e importar e o efeito da revogação. Uma cópia importada usa as conexões e os acessos do destinatário. Uma visualização pública não executa rotinas nem concede acesso às fontes do autor. Validar isolamento entre contas antes de oferecer essa opção no Desktop.

**Aceite.** Uma rotina habilitada dispara uma vez por ocorrência e publica no destino configurado. Pausa e revogação têm efeito no próximo disparo. Um bot publicado entra somente nas salas escolhidas. A versão publicada pode ser inspecionada e nenhum destinatário ganha acesso ao histórico, às credenciais ou às memórias do dono.

## Pontos de implementação

- `neo-core/core/crew/panel.py` prepara o histórico, avança as etapas, publica as respostas e guarda o resultado dos repasses.
- `neo-core/api/routes/crew.py` identifica o dono, valida sala, bot e repositório e recebe o comando Parar.
- `neo-core/modules/desktop/ai_service.py` recebe o turno, resolve autoridade, conversa e intenção, monta o contexto e conduz a execução.
- `neo-core/core/authority/`, `neo-core/core/cognitive/read_tools.py` e `neo-core/core/tools/executor.py` concentram verificações da execução. Auditar também os despachos que chamam serviços diretamente.
- `neo-core/core/session/session_manager.py` e as buscas de memória aplicam os limites de histórico durante carregamento, recuperação e indexação.
- `neo-core/core/crew/store.py`, `neo-desktop-tauri/src/components/CrewBotForm.tsx`, `CrewDesk.tsx`, `CrewConversation.tsx`, `CrewAvatar.tsx` e `src/lib/crew.ts` são os pontos de entrada para persistência, edição e apresentação dos perfis.
- `neo-core/modules/llm_catalog/`, `neo-core/modules/model_config/` e `neo-desktop-tauri/src-tauri/crates/crew-host/src/acp.rs` fornecem catálogo, papéis do Core e confirmação de opções nativas.
- `neo-core/core/skills/library.py`, `neo-core/core/files/store.py`, `neo-core/modules/voice/`, `neo-core/core/scheduler/service.py` e `neo-core/core/notifications/` são as integrações para fontes, voz, rotinas e entrega.
- `neo-core/tests/crew/test_chat.py`, `neo-core/tests/crew/test_f6_panel.py` e `neo-core/tests/authority/` são os pontos de partida da regressão.
