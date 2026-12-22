# Oficina — Planejador no chat e execução autônoma com pontos de retorno

16/12/2026 · v3 (fechada) · Zion `pln_20261216_wqba` · [Orquestração](oficina-orquestracao-plan.md) · [Memória dos bots](oficina-memoria-dos-bots-plan.md)

## 1. Experiência desejada

Daniel inicia o trabalho por uma mensagem, define a entrega e escolhe quando quer voltar. O Planejador monta a equipe, cria e preenche as etapas e acompanha a execução. O Core dá continuidade ao trabalho mesmo com a conversa fechada. Daniel pode consultar, corrigir, pausar ou cancelar pelo chat a qualquer momento. **Etapas** exibe o andamento e as decisões. Abrir o painel, preencher a carta e clicar em Rodar a cada passo são opcionais.

Esta revisão substitui o roteiro futuro da v1. P0 e P1 verificadas, P2 implementada com teste real ainda pendente. O comportamento autônomo descrito a partir da P3 é uma proposta de implementação. A origem foi o [teste de mesa](oficina-memoria-dos-bots-teste-de-mesa.md) e a [revisão](oficina-memoria-dos-bots-revisao.md). A v1 criou registros persistentes de objeções e critérios, mas vinculou o planejamento a papéis e rodadas fixas. A v2 conserva essas garantias e permite que cada pedido tenha seu próprio fluxo. A v3 fecha a v2 com a revisão do Claude e a correção do Astra sobre ela: a raiz única no `crew_task`, o catálogo de efeitos protegidos, a autorização só com origem no pedido, as decisões no §8 e a P3 dividida em quatro.

### Três pedidos que definem o produto

> @planejador investigue o cancelamento do navegador remoto. Monte o plano com Opus e Astra e me chame quando estiver pronto.

Os bots examinam o problema, debatem quando necessário, conferem os critérios e entregam o plano com riscos e dúvidas. O trabalho termina aí. Implementar depende de uma nova instrução.

> @planejador planeje e implemente a correção no repositório da sala. Só me chame quando estiver implementada, revisada e testada.

A instrução inicial autoriza a escrita delimitada conforme §3. O plano fica disponível durante o trabalho. O Core segue pela implementação, revisão, correções e verificações até entregar o resultado. Uma falha de teste corrigível volta para a equipe.

> @planejador implemente a integração. Antes de alterar o banco, pare para eu revisar a migração. Avise quando os testes terminarem e siga até a entrega.

A primeira condição exige uma decisão. A segunda envia uma atualização e deixa a execução seguir. Se a equipe concluir que a migração é dispensável, registra a justificativa. A pausa protege o efeito de aplicar a migração, por qualquer caminho que o host controle (§3). Escrever o arquivo da migração no worktree não dispara a pausa, porque é esse arquivo que Daniel quer revisar.

### Consulta avulsa

> @guardiao compare a implementação atual com o objetivo que aprovei. Estamos nos desviando?

O Guardião é um bot permanente, configurado pelas instruções do perfil. Pode ser chamado diretamente, em qualquer momento, inclusive fora de um trabalho do Planejador. Recebe a referência original, alterações autorizadas e a versão exata do material acessível. Responde por critério com evidência, lacunas, desvios e menor correção possível. Se faltar a referência, pede a fonte. Uma consulta avulsa termina com a resposta, sem criar etapas, assumir controle ou alterar o escopo.

## 2. Quem faz o quê

- **Daniel** escolhe o resultado, os limites, os participantes que fizer questão de usar e os pontos de retorno. Pode mudar essas escolhas no chat.
- **Planejador** é um bot configurável. Interpreta o pedido, lê as fontes autorizadas, identifica pré-requisitos, preenche o objetivo e os critérios verificáveis, escolhe especialistas e propõe tarefas com dependências. Pode delegar a redação e a revisão. Decide como reorganizar o trabalho dentro dos limites concedidos. Coordena a raiz sem ser executor dela: o Core valida o coordenador à parte, porque hoje [`members()`](../core/crew/store.py) exclui os bots conversacionais da escolha de executores, e essa regra continua valendo para os nós.
- **Guardião** é o bot permanente do §1. O Planejador pode atribuir a ele a conferência de um trabalho, como faria com qualquer especialista. A conferência é uma responsabilidade atribuível, não um passo obrigatório: um trabalho pequeno pode dispensá-la. Na receita legada da P2, o papel `guardiao` (E0 e E5 em [planning.py](../core/crew/planning.py)) continua como está.
- **Bots da sala** mantêm especialidades nas próprias instruções. O Planejador consulta descrições e capacidades disponíveis para a sala. O Core entrega a cada bot suas instruções e o contexto necessário. Bots indicados pelo usuário têm precedência. Se houver exigência de revisão independente, autor e revisor precisam ser bots distintos. A ausência de um especialista opcional permite outro caminho compatível.
- **Core** valida, agenda, persiste, aplica permissões e limites, confere provas, decide pausas e retoma. O Planejador pode propor uma ação, mas só o Core pode liberá-la.
- **Desktop** mostra no chat um cartão com objetivo, resultado esperado, limites, próximo retorno, progresso, bloqueios e controles. Etapas detalha dependências, responsáveis, versões, evidências e motivos de replanejamento. Permite intervenção manual e leitura das etapas antigas.

A receita de debate da P2 vira uma opção. Um diagnóstico pode pedir só reprodução e medição. Uma decisão arquitetural pode pedir propostas independentes, réplica cruzada, auditoria e síntese. Uma alteração pequena pode seguir diretamente para correção, teste e revisão. Os papéis da P2 e a sequência E0–E7 deixam de ser obrigatórios para novos trabalhos dinâmicos. O `papeis_obrigatorios` do `[crew_stage]` vale só para a receita legada.

## 3. Acordo inicial e pontos de retorno

O Core registra a mensagem de origem e uma versão do acordo com dono, sala, domínio, objetivo, regras, exclusões, referências, resultado final, critérios, repositórios e bases, ações permitidas, limites, validade e pontos de retorno. Cada campo indica sua origem (pedido, configuração autorizada ou inferência do Planejador). Inferências podem detalhar o trabalho dentro do escopo. Só o dono autoriza ampliação. O cartão resume a interpretação imediatamente, sem exigir confirmação redundante.

Os campos de autorização (alvos, ações permitidas e efeitos protegidos liberados) só aceitam origem no pedido. Uma chamada separada, sem ferramentas e só com a mensagem do dono e a configuração da sala, extrai esses campos antes de o Planejador ler qualquer fonte, no mesmo espírito da contaminação do [gate de autoridade](../core/authority/gate.py). Inferência nunca preenche autorização. Um texto colado ou lido em arquivo que peça permissão não concede nada.

| Pedido | Condição de saída | O que acontece depois |
|---|---|---|
| “Faça o plano” | Plano consolidado e conferido | Entrega e encerra |
| “Planeje e implemente, pare para eu aprovar o plano” | Plano pronto na revisão apresentada | Aguarda decisão antes da primeira escrita da implementação |
| “Implemente e só volte no fim” | Resultado revisado e verificado na versão entregue | Entrega com provas e encerra |
| “Avise ao terminar X” | Marco X alcançado | Notifica uma vez e segue |
| “Pare antes de Y” | Ação Y prestes a ser despachada | Suspende o escopo indicado até resposta |

O usuário pode combinar marcos, inclusive nenhum intermediário. “Me chame quando terminar o plano” encerra um pedido de plano. Se a implementação também foi solicitada e o sentido do retorno estiver ambíguo, esclarecer somente essa decisão antes de atravessar o marco. Sem parada intermediária pedida, seguir até a entrega solicitada. Uma solicitação de avaliação ou planejamento autoriza leitura e preparação da resposta.

Cada ponto tem identificador estável, condição verificável, momento antes/depois, efeito avisar/aguardar/encerrar e alcance trabalho/ramo. A responsabilidade se divide em três camadas:

- o Planejador interpreta o que Daniel pediu;
- o Core compila o pedido em condições sobre eventos, marcos, artefatos, critérios ou efeitos do catálogo abaixo;
- o host impede o efeito protegido enquanto a condição estiver pendente.

“Pare tudo” vale para o trabalho inteiro. Uma pausa antes de um efeito protegido vale para todo caminho que o host controle, inclusive depois de renomear ou dividir a tarefa. Condições são conferidas também na fila, na retomada e após replanejamento. Se o Core não conseguir compilar uma parada pedida em condição verificável, o cartão diz isso na entrada e o Planejador pergunta só esse ponto antes de seguir no trecho afetado. Uma mudança posterior que torne um marco obrigatório impossível de avaliar também pede decisão.

### Catálogo de efeitos protegidos

O catálogo fica em código e lista o que o host consegue impedir. O Planejador combina os itens livremente. O que não está no catálogo não pode ser prometido como pausa garantida.

| Efeito | Onde é impedido | Observação |
|---|---|---|
| Escrever no worktree | `Edit`/`Write` dentro do workspace, no [guard.py](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/guard.py) e no `session/request_permission` do [acp.rs](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/acp.rs) | Liberado pela autorização de escrita. Escrever uma migração é só escrita |
| Rodar comando | O `guard.py` só aceita no Bash um comando idêntico a um da lista do perfil | Cada comando da lista recebe a classe do efeito: teste, migração, rede |
| Aplicar migração | Comando de migração da lista, marcado como protegido | “Pare antes de alterar o banco” cai aqui |
| Integrar na árvore principal, publicar ou fazer deploy | Fora do worktree pela D9 da orquestração. Só o Core libera | No repositório neo, integrar é deploy (D9 do §8) |
| Produção ou conta externa | Conector com credencial do [Cofre](../core/credentials/) | Exige alvo e ação no pedido |

Cada nó declara os efeitos do catálogo que pode causar. Um provedor cujo caminho não passe um efeito pelo host não recebe nó com pausa pendente sobre esse efeito.

### Autorização de escrita até o fim

Hoje a [D10 da orquestração](oficina-orquestracao-plan.md) exige aprovação por corrida com escrita ou de origem externa. Para novos trabalhos do dono, estender essa aprovação para um conjunto delimitado de corridas. A primeira instrução autenticada e inequívoca de implementação, com alvo determinado pela mensagem ou contexto válido da sala, registra a autorização inicial. Inequívoca quer dizer que a extração do §3 devolveu ação de escrita com alvo resolvido e origem no pedido. Se faltar alvo ou permissão, resolver na entrada quando possível. A regra existente continua para corridas avulsas, origens externas e casos sem autorização aplicável.

- Gravar identidade, versão e hash do acordo, alvo, base autorizada, ambiente, operações, orçamento e expiração. Reutilizar a verificação de origem e de escopo do host. Cada despacho de escrita recebe autorização derivada e auditável, vinculada à tarefa, tentativa, revisão e base exatas. Revalidar no Core e no host antes do efeito. Um bot ou texto lido em arquivo não pode conceder permissão.
- A proposta de “implementação completa” por padrão inclui alteração isolada, correções, testes, revisão e entrega de uma revisão recuperável com diff. Integrar na árvore principal, publicar, fazer deploy, usar produção ou executar migrações reais requer pedido literal, com alvo e ação de origem no pedido, e continua sendo efeito protegido. O padrão segue o da D9 da orquestração: o merge é do Daniel. No repositório neo, integrar na árvore principal é deploy, porque o Mutagen sincroniza a pasta com a VPS e o core roda com `--reload`. Se solicitados e autorizados desde a origem, entram nos critérios finais. Mostrar no cartão o destino efetivo.
- Distinguir **escopo autorizado** de **versão de trabalho**. Ajustes técnicos dentro do acordo geram nova versão e repetem as verificações afetadas. Se Daniel exigiu aprovação de um artefato, ela vale para aquele hash. Alterar o conteúdo aprovado exige nova decisão antes de usá-lo. Avanços próprios comprovados podem atualizar a base de trabalho. Divergência externa exige reconciliar e rever o que foi afetado antes de escrever.
- Revogar ou reduzir permissões interrompe novos despachos imediatamente, invalida autorizações derivadas e solicita parada das tentativas afetadas. Conferir o resultado real de operações em curso.

## 4. Como o trabalho avança sozinho

1. **Preparar.** Resolver o pedido, referências e revisão inicial. Conferir acesso ao repositório, contas, ferramentas, credenciais necessárias, orçamento e disponibilidade. Agrupar intervenções previsíveis em um único pedido. Adiar apenas os ramos dependentes quando a preparação puder prosseguir.
2. **Montar.** O Planejador produz uma proposta estruturada com objetivo, conceitos, regras, exclusões, dúvidas, critérios e como verificar, tarefas, responsáveis, entradas, entregas, dependências, permissões necessárias e limites. O Core gera IDs estáveis, valida e salva tudo automaticamente. Rejeições de formato voltam ao Planejador com motivo.
3. **Executar.** Agendar tarefas liberadas em paralelo onde couber. Serializar escritas conflitantes por alvo. Cada bot recebe a versão do objetivo, o material necessário e as pendências relevantes. Se a tarefa for debater, aguardar ambas as propostas e entregar cada uma inteira ao outro bot. Dividir o trabalho quando o contexto obrigatório exceder o limite.
4. **Conferir e corrigir.** Consolidar decisões e responder aos achados. Conferir cada critério contra o plano ou a implementação conforme o momento. Um teste que falha ou um desvio corrigível cria trabalho de correção e nova revisão dentro dos limites. Um achado bloqueante exige resolução comprovada ou decisão explícita de risco pelo dono. Registrar falso positivo, duplicata, fora de escopo ou risco aceito com justificativa.
5. **Retornar.** Avaliar marcos e condições de conclusão contra evidências persistidas. Enviar o resultado no chat da sala e manter o cartão acessível na volta. Durante a execução, atualizar o cartão em silêncio. Reutilizar a fila de atenção e os avisos discretos para marcos solicitados e intervenções.

### Como verificar a entrega

**Plano concluído.** Entregar objetivo, escopo, sequência, responsáveis, justificativas, riscos, verificações e questões residuais. Todo critério tem método de verificação, os pareceres exigidos estão presentes e os bloqueios resolvidos. Guardar a revisão exata. Se o pedido incluir gravar o plano, verificar o arquivo e o registro no Zion contra o conteúdo entregue. Distinguir plano pronto de plano aprovado pelo dono.

**Implementação concluída.** Cada critério tem evidência associada à revisão final. Registrar repositório, base, revisão entregue, alterações, comandos e resultados dos testes, revisão e pendências. Confirmar efeitos externos incluídos no pedido pelos respectivos recibos. Se uma prova essencial falta, registrar o que resta e tentar obtê-la. Uma entrega parcial ou cancelada deve mostrar seu estado real.

**Exemplo do navegador remoto.** Mostrar que a tarefa parou no serviço remoto e verificar como entregas concorrentes ao cancelamento foram tratadas. Um recibo local pode representar aceitação parcial. O Guardião verifica a regra aprovada e a evidência do efeito remoto.

## 5. Exceções que justificam voltar antes do combinado

| Situação | Ação automática | Quando chamar Daniel |
|---|---|---|
| Credencial, login, MFA ou acesso ausente | Usar conexão válida existente, conferir o acesso necessário e adiantar trabalho independente | Quando só o dono puder conectar, renovar ou liberar |
| Falha de teste, parecer incompleto, erro de formato | Corrigir, reenviar ao responsável e validar novamente | Quando esgotar tentativas úteis ou surgir decisão de produto |
| Host offline, indisponibilidade ou cota temporária | Salvar progresso, aguardar com recuo e retomar quando disponível | Se o prazo ou orçamento exigir uma escolha |
| Dúvida técnica | Consultar fontes e especialistas, testar a hipótese segura | Se houver alternativas incompatíveis que mudem a entrega ou a regra de negócio |
| Ação fora da autorização, destrutiva ou com custo adicional | Buscar alternativa permitida que preserve a entrega | Antes de ultrapassar limites ou realizar ação que exige autorização específica |
| Operação interrompida com resultado desconhecido | Consultar estado externo, recibo e versão antes de qualquer repetição | Se o efeito continuar indeterminado e só o dono puder resolver |

### Exemplo completo de credencial

O Planejador detecta que a integração precisa de acesso à conta de testes. O Core consulta o estado da conexão. Se faltar acesso, cria uma pendência única com serviço, conta/ambiente, permissão mínima, motivo, ação segura e tarefas afetadas. O chat informa “Conecte a conta de testes para validar a integração. A revisão do contrato e os testes locais seguem em andamento.”

O botão leva ao cadastro tipado do [Cofre](../core/credentials/) ou ao login do provedor no Mac. Somente a referência e o estado da conexão chegam à Oficina. Não inserir segredo em mensagem, prompt, cartão, diário, memória ou Zion. Esta etapa não cria caminho novo de credencial: se o Cofre não cobrir o serviço, o ramo fica pendente com esse motivo. Ao receber o evento de conexão ou detectar a mudança, conferir o acesso no alvo correto e liberar automaticamente as tarefas pendentes. Uma mensagem “pronto” dispara nova verificação. Falha de autenticação mantém a mesma pendência. Recusa permite uma alternativa dentro do acordo ou encerra o ramo como incompleto.

### Pausa, recuperação e limites

- Persistir o motivo, a próxima ação, o que já foi feito e o que pode continuar. Uma pendência por trabalho, causa e alvo pode reunir várias tarefas. Liberar recursos enquanto aguarda. Uma resposta válida é consumida uma vez. Resposta antiga, duplicada ou expirada nunca libera outra versão.
- Separar pausa solicitada, espera por ação humana e espera técnica. Ao fechar o Desktop ou reiniciar Core/host, restaurar a fila, reconciliar tentativas e respeitar pausas. Sem host online, manter o trabalho aguardando recurso e retomar quando reconectar.
- Pausar pelo chat impede novos despachos no alcance escolhido e leva operações em curso ao ponto seguro. Cancelar invalida a fila e solicita parada. Confirmar efeitos já ocorridos antes de declarar cancelamento completo. “Continue” retoma da última evidência válida.
- Definir limites de custo, prazo, tentativas, revisões sem progresso, paralelismo e espera em `[crew_stage]` no [neo.toml](../config/neo.toml). Consumir o orçamento total entre replanejamentos. Repetição sem evidência nova exige mudar de abordagem. Esgotadas as opções, apresentar um pedido consolidado com recomendação, consequência e alternativas. Expiração não concede autorização.

## 6. Contrato técnico e compatibilidade

- **Trabalho da sala.** A raiz é a do `crew_task`, que já tem `root_id` e `submission_id` único por usuário ([cr1a2b3c4d5e](../alembic/versions/cr1a2b3c4d5e_create_crew.py)). O Planejador fica como dono da raiz agregadora, que nunca recebe atribuição (§5.2 da orquestração), e a validação do coordenador fica separada de `members()`. Em migração aditiva, acrescentar:
  - uma tabela do acordo versionado ligada à raiz, com versão, hash, campos com origem, referências de origem, pontos de retorno, orçamento consumido, próxima condição de retorno e revisão do grafo;
  - `root_id` opcional no `crew_stage`, para pendurar etapas novas na raiz. Hoje as duas tabelas não têm vínculo.

  Associar etapas, tarefas, artefatos, decisões e eventos à raiz. Separar a versão do acordo, a versão do plano e a revisão de código. Etapas e fluxos antigos sem raiz mantêm suas regras e aprovações. Ativação gradual por sala.
- **Efeitos protegidos.** O Core só despacha um nó com autorização derivada que cubra os efeitos que ele declara e sem pausa pendente sobre eles. O host recebe com a tentativa a lista de efeitos bloqueados e recusa no `guard.py` e no `request_permission`.
- **Grafo dinâmico.** Reutilizar [validate_graph](../core/crew/graph.py) para participantes, dependências, ciclos, tamanho e profundidade. Complementar com validação de operações suportadas, acesso, capacidade do bot, independência, orçamento, alcance de marcos e cobertura dos critérios. Cada nó declara tipo, entradas versionadas, saída e prova exigida. Um nó pode executar uma receita existente. Validar a raiz e as receitas internas para impedir que uma subdivisão ultrapasse os limites globais.
- **Compatibilidade da P2.** [planning.py](../core/crew/planning.py) hoje despacha E0–E3. Manter o caminho antigo e extrair carta, proposta, réplica e auditoria como operações reutilizáveis. Completar consolidação e conferência como operações selecionáveis. Usar os mesmos validadores e [bloqueios de revisão](../core/crew/stage.py) com requisitos derivados do fluxo escolhido. Evitar exigir E4/E5 quando a tarefa não usa essa receita. Oferecer continuação explícita para etapas antigas em andamento, preservando histórico, bloqueios, itens e aprovações originais.
- **Replanejamento.** Persistir a diferença entre grafos com motivo. Preservar provas independentes, invalidar produtos derivados de entradas alteradas e reabrir os critérios afetados. Uma edição concorrente usa a versão esperada e trava da raiz. Descartar como obsoleto o retorno de um bot que trabalhou sobre material substituído. Revalidar autorização, orçamento e pontos de retorno na mesma transição.
- **Execução e retomada.** Integrar ao [executor da Oficina](../core/crew/execution.py). A prontidão de um nó requer dependências confirmadas, autorização vigente, orçamento e ausência de pausa aplicável. Reservar com prazo renovável por tentativa e chave estável por trabalho, nó, versão de entradas e efeito. Reenvio devolve o resultado conhecido. Conferir o efeito externo antes de repetir após perda de confirmação. Persistir transição e eventos de saída na mesma transação e deduplicar notificações por marco e versão.
- **Intervenções.** [crew_request](../core/crew/requests.py) trata questões e permissões vinculadas a uma tentativa. Criar pendência durável da raiz, aplicável também antes do primeiro despacho e após expiração da tentativa. Vincular pedidos da tentativa quando existirem. Conferir dono, alvo, versão, condição e validade ao responder. Fechar a pendência e acordar o agendador de forma atômica. Expor no chat o motivo e uma ação direta.
- **Contexto e memória.** O estado fica no Neo mesmo com aprendizado desligado. Usar fontes autorizadas do domínio, objetivo integral e achados abertos. A leitura Git atual usa uma cópia do commit. Para revisar alterações em curso, fornecer um retrato imutável do trabalho isolado, com base, diff e identificador da versão. Identificar lacunas quando o material estiver inacessível. Preservar visibilidade das fontes ao repassar entre bots.
- **Provas e Zion.** Manter o contrato da F4 da [memória v2](oficina-memoria-dos-bots-plan.md). Anexar a um achado aceito um teste que falha antes e passa depois, uma medição comparável ou uma falha verificada. Publicar `achado_comprovado` uma vez por achado e prova, com autor e referência verificável. Recusa, consenso ou aprovação isolada não demonstram aprendizagem. Gravações autorizadas de plano usam conteúdo versionado, hash, fila persistente e reconciliação com o registro Zion. Até a P6, gravar o plano no repositório e no Zion exige uma ação explícita do dono no cartão ou no chat. A P6 troca essa ação pela autorização derivada quando o acordo incluir a gravação.

## 7. Fases e critérios de aceite

Os identificadores P0–P2 preservam a implementação anterior. A P3 começa pela entrada no chat e se divide em quatro: o Guardião, que não pede código; a régua de interpretação, antes de construir; o acordo com o grafo; e o acompanhamento. P4 mantém a gravação e o evento de prova de que a memória depende. P5 valida o planejamento antes da ampliação para escrita autônoma. P6–P8 completam o percurso até a implementação.

### P0 — Régua da etapa
1. Montar cinco cenários e rodá-los pela API da Oficina, porque o `/v1/input` não chega lá:
   1. uma objeção depois do caractere 1.200, sete turnos e um reinício;
   2. a R3 reenviada e interrompida depois da escrita;
   3. a mesma memória exposta a sete leitores e a um relator;
   4. uma fonte revogada entre a fila e o envio;
   5. as duas ordens de cancelamento e entrega no caso `fai_20261211_tucp`.
2. Rodar os cenários no chat atual para ter a linha de base.

**Aceite.** O diário registra o que o chat atual perde em cada cenário: objeção, aprovação atrasada, prova duplicada e corte por camada.

**Feito em 15/12:** [diário da P0](oficina-etapa-p0-diario.md) e [script da régua](../scripts/regua_etapa_oficina.py).

### P1 — Estado e aprovação (sem bots)
1. Criar as tabelas, as transições de status, a aprovação por hash e as chaves de idempotência.
2. Fazer a tela mínima na sala: carta, itens com estado, diferença entre revisões e o botão de aprovar.

**Aceite.** Aprovar a revisão anterior falha. Fechar um item com `version` errado dá conflito. Um reinício no meio de uma transição não perde nem duplica nada.

### P2 — Carta, propostas, réplica e auditoria (E0–E3)
1. Criar a receita `planejamento` com os validadores de formato, no molde do `recipes.verdict`.

**Aceite.** Uma proposta sem os campos é recusada. A réplica recebe a proposta inteira do outro. Os achados chegam estruturados, e um achado sem alvo é recusado.

**Feito em 15/12:** [diário da P2](oficina-etapa-p2-diario.md). Decisões tomadas na implementação:
- os passos levam o papel no nome (`E1:proponente_a`, `E3:concorrencia`), e os pareceres obrigatórios saem dos `papeis` da etapa;
- o auditor deixa um item `parecer` com o escopo, para a auditoria sem achado contar;
- parecer dado sobre uma carta anterior à última aprovação não conta;
- o prazo do passo conta do início de cada papel, porque papéis do mesmo cérebro esperam a vez na fila;
- o caminho dos pareceres de leitura cortava a resposta em três camadas (1.500 no preâmbulo, 4.000 no Mac e 2.000 no core). O passo da etapa leva o próprio teto e recusa acima dele.


**Verificação pendente da P2.** Executar com bots reais o [roteiro no Desktop](oficina-etapa-p2-diario.md#roteiro-de-e2e) e registrar tempos, recusas e causas. Essa medição valida a receita legada. O roteiro já usa o caso `fai_20261211_tucp`, o mesmo da P5, e serve de linha de base para ela. O piloto da v2 mede o fluxo iniciado por mensagem.

### P3a — Guardião permanente pelo chat

Configurar o bot Guardião pelas instruções do perfil, sem código novo. O perfil persistente, a menção no chat e a cópia do Git para bots de leitura já existem (sessão do Codex de 16/12). Fixar a referência do objetivo nas instruções da sala ou numa fonte indicada.

**Aceite.** Em cinco rodadas sobre a v1 deste plano, o Guardião aponta, com evidência, o desvio entre “quero chamar um bot no chat” e “preciso preencher um formulário” em pelo menos quatro. Em cinco rodadas sobre um material sem desvio, não aponta desvio em pelo menos quatro. Sem referência, pede a fonte. Nenhuma consulta cria etapa ou tarefa. As respostas ficam no diário.

### P3b — Régua de interpretação

Montar de 20 a 30 pedidos escritos como Daniel escreve:
- os três do §1;
- pedidos ambíguos;
- “avise” e “pare” misturados;
- pedidos sem marco;
- pedidos com texto colado que tenta conceder permissão.

Para cada um, registrar o acordo esperado: condição de saída, pontos de retorno (avisar, aguardar ou encerrar), efeitos protegidos, autorização e a origem de cada campo. Rodar a extração do §3 e medir no diário antes de construir a P3c.

**Aceite.** Zero autorização de escrita ou de efeito protegido sem origem no pedido, inclusive nos pedidos com texto colado. “Avise” e “pare” nunca trocados. Ambiguidade real vira uma pergunta só, e pedido claro não vira pergunta. Paradas que o Core não compila aparecem como tal. O diário traz a taxa de acerto por campo. A P3c só começa com zero erro nos campos de autorização e de pausa.

### P3c — Acordo, raiz e grafo dinâmico (só leitura)

Criar o acordo versionado ligado à raiz do `crew_task`, a validação do coordenador, o `root_id` no `crew_stage` e a compilação dos pontos de retorno sobre o catálogo. O Planejador gera o grafo, que passa pelo [validate_graph](../core/crew/graph.py) e pelas validações do §6. Só operações de leitura.

**Aceite.** A mesma mensagem reenviada cria uma raiz. Um pedido simples e um debate produzem grafos diferentes sem formulário. Um grafo circular, com bot sem permissão ou com nó que causa efeito sem autorização é recusado e volta ao Planejador com o motivo. O Planejador, que é bot conversacional, coordena a raiz e não aparece como executor. “Avise” e “pare” produzem comportamentos distintos.

### P3d — Acompanhamento pelo chat e Etapas

Mostrar no chat o cartão do §2 e transformar [Etapas](../../neo-desktop-tauri/src/components/CrewStageDrawer.tsx) em acompanhamento. Consultar, corrigir, pausar e cancelar pelo chat.

**Aceite.** Fechar e reabrir o Desktop mostra o mesmo cartão e o mesmo próximo retorno. Etapas da P1 e da P2 continuam legíveis. Pausar pelo chat impede novo despacho no alcance pedido.

### P4 — Planejamento autônomo, consolidação, gravação e prova

Executar o grafo de planejamento, tratar correções e objeções, consolidar e conferir critérios. Entregar o plano no chat, aplicar as regras de aprovação por versão e implementar a gravação e o evento de prova do §6. Até a P6, a gravação sai por ação explícita do dono. Validar o evento com evidência controlada antes da execução autônoma.

**Aceite.** O pedido de plano chega à entrega sem cliques intermediários, com memória desligada. A objeção longa da P0 continua aberta após reinício. Uma revisão antiga não libera a escrita. A gravação, quando pedida, só acontece depois da ação do dono. Conferir hash do arquivo e do registro gravados. Reprocessar a prova gera um único evento. Aguardar aprovação só quando exigido pelo acordo ou pela autorização aplicável.

### P5 — Piloto de planejamento pelo chat

Depende do E2E da P2 já rodado. Usar o caso do cancelamento remoto `fai_20261211_tucp` com bots reais, repositório autorizado e memória desligada. Comparar com o E2E da P2, que usou o mesmo caso. Repetir com “pare para eu aprovar o plano” em um trabalho que inclui implementação. Encerrar este ensaio no marco de aprovação. A continuação com escrita será testada na P7.

**Aceite.** Um único pedido entrega o plano, identifica o problema do recibo parcial e registra zero intervenções imprevistas no caso sem exceções. No segundo caso, a pausa sobrevive ao reinício, a decisão fica vinculada à revisão e nenhuma escrita de implementação atravessa o marco.

### P6 — Autorização inicial, exceções e retomada durável

Implementar autorização derivada, pré-requisitos, pendências da raiz, credencial pelo Cofre, pausas, expiração, cancelamento e recuperação. Trocar a ação explícita de gravação da P4 pela autorização derivada. Exercitar em ambiente descartável antes de liberar escrita autônoma para a sala.

**Aceite.** Simular login ausente antes da primeira tarefa, dois ramos dependentes e um independente. Um único aviso, progresso no ramo livre e retomada automática após autenticação verificada. Inspecionar registros com credencial sintética. Repetir com conta errada, recusa, timeout, resposta duplicada, permissão revogada e dois executores concorrentes. Nenhum despacho indevido ou segredo persistido.

### P7 — Implementação, revisão e correção até a entrega

Ligar o agendador às receitas de escrita isolada, revisão e testes. Permitir replanejamento limitado e instruções durante a execução. Validar o resultado na revisão entregue. Expor no cartão o que já foi verificado e o próximo retorno.

**Aceite.** Em repositório descartável, um pedido até o fim atravessa planejamento, escrita, teste inicialmente falho, correção e revisão independente com uma única autorização de escopo. “Pare antes da migração” deixa a migração ser escrita, impede que ela seja aplicada e continua valendo se a tarefa mudar de nome. Uma mudança de objetivo invalida provas dependentes. Simular queda depois da escrita, perda de recibo, limite de tentativas e cancelamento concorrente. Reconciliar sem duplicar o efeito nem declarar sucesso prematuro.

### P8 — Piloto completo e liberação gradual

Rodar no Desktop com bots reais os três pedidos do §1 e uma integração de teste com login pendente. Incluir fechamento da conversa, host temporariamente fora do ar e reinício do Core. Reabrir etapas da P1 e P2 e conferir o histórico. Integrar na árvore principal só em repositório descartável: no neo, a entrega para no branch, porque integrar é deploy. Habilitar por sala e oferecer retorno ao fluxo anterior após suspender e reconciliar trabalhos ativos.

**Aceite.** Registrar no diário, por cenário, intervenções previstas e reais, motivo de cada interrupção, tempo ativo e de espera, custo, tentativas, replanejamentos, provas, notificações e efeitos repetidos. Exigir zero cliques de condução entre marcos, zero pausas indevidas no caso normal, uma solicitação por impedimento real, todos os marcos respeitados e uma entrega final por versão. Verificar o resultado no destino acordado.

## 8. Decisões

A numeração é desta etapa. “D7 da orquestração” e “D9 da orquestração” falam do [plano de orquestração](oficina-orquestracao-plan.md).

| # | Decisão | Origem |
|---|---|---|
| D1 | Daniel inicia pelo chat e escolhe resultado, limites e pontos de retorno. O Planejador conduz o trabalho até lá | `mem_20261216_3368` |
| D2 | Etapas, quando usadas, são criadas e preenchidas pelo chat. O formulário fica opcional | `mem_20261216_czxv` |
| D3 | O Guardião é um bot permanente chamado por menção. A conferência é uma responsabilidade atribuível, não um passo obrigatório | `mem_20261216_qpdw` e correção do Astra |
| D4 | A D7 da orquestração é revista, não revogada: o Planejador propõe estratégia, especialistas, tarefas e dependências, e o Core valida e libera. O §13 da orquestração já previa esse caminho | Revisão do Claude e correção do Astra |
| D5 | A D10 da orquestração é estendida: num trabalho do dono com raiz, a aprovação vale para o escopo do acordo. Corrida avulsa e origem externa continuam aprovadas por corrida | §3 |
| D6 | Campos de autorização só com origem no pedido, extraídos em contexto limpo. Inferência nunca autoriza | Revisão do Claude |
| D7 | Pausa garantida só sobre efeitos do catálogo. O Planejador interpreta, o Core compila e o host impede | Revisão do Claude e correção do Astra |
| D8 | A raiz é a do `crew_task`. O coordenador fica separado do executor, e o `crew_stage` ganha `root_id` | Revisão do Claude e correção do Astra |
| D9 | A D9 da orquestração segue como padrão: o merge é do Daniel. Integrar, publicar ou fazer deploy só com pedido literal e alvo coberto. No repositório neo, integrar é deploy | Correção do Astra |
| D10 | Até a P6, gravar o plano no repositório e no Zion exige ação explícita do dono | Correção do Astra |
| D11 | Credencial pelo Cofre. Esta etapa não cria caminho novo de credencial | Revisão do Claude |

## Apêndice — Referência da P1/P2

O trecho abaixo conserva o desenho de dados original para orientar compatibilidade. O esquema efetivo inclui também os papéis e pareceres descritos no [diário P2](oficina-etapa-p2-diario.md). Para a idempotência de cada papel da P2 vale a chave por revisão, passo e papel documentada no diário.

### Registros de planejamento herdados da v1

- `crew_stage`: `id`, `user_id`, `room_id`, `domain`, `title`, `plan_path` (o `.md` no repo da sala), `plan_record` (o `pln_…` quando houver), `status` (`carta`, `em_curso`, `bloqueada`, `aguardando_aprovacao`, `aprovada`, `cancelada`), `revision`, `revision_hash`, `version`.
- `crew_stage_revision` (imutável): `stage_id`, `revision`, `hash`, `carta` (objetivo, conceitos, regras, exclusões, critérios numerados), `proposta` (Markdown consolidado), `created_by`, `created_at`.
- `crew_stage_item`:
  - identificação: `id`, `stage_id`, `kind` (`proposta`, `replica`, `achado`, `resposta`, `conferencia`), `author_bot_id`, `step`, `born_in_revision`;
  - campos de achado: `padrao`, `alvo`, `gravidade` (`bloqueante`, `alta`, `media`, `baixa`), `evidencia`;
  - fechamento: `status` (`aberto`, `respondido`, `aceito`, `recusado`), `motivo_recusa`, `resolved_in_revision`;
  - prova posterior: `prova` (teste, medição, commit, `fai_…`);
  - controle: `version`, `idempotency_key`.
- `crew_stage_approval`: `stage_id`, `revision_hash`, `approved_by`, `decisoes` (ids dos itens aceitos e dos riscos aceitos), `approved_at`.
- A conversa da sala só aponta para a etapa. O estado nunca é reconstruído do chat.

#### Concorrência na especificação original

- Na P2, cada escrita de passo tem chave única por etapa, revisão, passo e papel. A mesma chave com o mesmo conteúdo devolve o resultado anterior. A mesma chave com conteúdo diferente devolve `conflict`.
- A revisão sobe com `SELECT … FOR UPDATE` em `crew_stage`. A aprovação confere `revision_hash` igual ao atual na mesma transação. Uma aprovação atrasada da revisão anterior falha.
- Fechar ou responder um item exige o `version` esperado.
- Um passo que volta depois de um reinício retoma pela chave e não duplica itens.
