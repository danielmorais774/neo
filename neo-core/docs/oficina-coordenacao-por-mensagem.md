# Oficina por mensagem · Coordenador e painel Detalhes

Proposta de produto e arquitetura · 20/12/2026

O compositor da sala passa a ter uma entrada única. Uma mensagem pode ser uma conversa com um bot, uma consulta coordenada ou um trabalho com implementação e revisão. Quando o pedido vira trabalho, a Oficina registra o fluxo no início e o Core conduz as etapas até a entrega ou até um bloqueio explícito. A conversa mostra os marcos. O painel direito **Detalhes** mostra como chegaram até ali.

[Protótipo interativo](https://neo-oficina-por-mensagem.workspace-de-8946.chatgpt.site) · [Plano do Planejador](oficina-etapa-de-planejamento-plan.md) · [Workspace e permissões](oficina-workspace-e-permissoes-plan.md)

Na sala migrada, a pessoa descreve o que quer e pode indicar os bots. Saem do compositor os seletores de modo, inclusive **Execução com Claude**, **Claude com revisão do Codex** e **Painel**. As receitas antigas continuam disponíveis durante a transição para preservar trabalhos em andamento, histórico e compatibilidade da API.

## Cargo de Coordenador

**Coordenador** é um cargo da sala. A configuração oferece uma escolha única entre bots elegíveis. Uma sala ativada para a nova experiência tem exatamente um Coordenador. Na migração, a vaga pode ficar vazia até o dono escolher. O Neo pode ocupar a vaga usando seu próprio perfil. Um bot pode ocupar a vaga em mais de uma sala se o dono o atribuir a cada uma.

A Oficina já tem a vaga **Planejador**, guardada em `planner_id`, com escolha única nas configurações, validação de elegibilidade e trava de troca para trabalhos ativos. A proposta aproveita essa vaga e amplia sua função. O planejamento de pedidos complexos continua como uma capacidade do Coordenador. Perfis, aliases, histórico e IDs de tarefas existentes seguem válidos. Na primeira versão, manter a elegibilidade atual de bot conversacional local com cérebro Neo. Uma troca ou remoção da vaga passa pela trava da sala e pelo tratamento atual de trabalhos ativos. O novo bot assume pedidos novos. Uma transferência de trabalho em curso exige uma transição registrada.

No compositor, uma indicação curta pode mostrar **Para Neo** ou **Para @claude**. A atribuição vem do cargo da sala ou da menção explícita no início da mensagem.

| Mensagem | Quem recebe | Caminho |
| --- | --- | --- |
| `@claude, explica o CASO-01` | O bot identificado por `@claude` | Consulta direta e resposta na conversa. |
| `Qual é o estado do CASO-01?` | Coordenador | Pode responder após consultar o Zion ou pedir uma leitura especializada. |
| `Pede ao @claude para corrigir o CASO-01 e depois ao @codex para revisar` | Coordenador | Converte o pedido em correção com revisão, com os dois bots escolhidos. |
| `@claude, corrige o CASO-01` | O bot identificado por `@claude` | A Oficina prepara a correção simples com esse executor, respeitando o escopo e a política de revisão da sala. |
| `Pede ao @codex para corrigir e ao @claude para revisar o CASO-01` | Coordenador | Mantém os papéis pedidos se os dois bots forem elegíveis para essas etapas. |
| `@claude e @codex, o que acham do CASO-01?` | Os dois bots | Cada um responde na conversa. O Coordenador só sintetiza se a pessoa pedir. |
| `Corrige o problema e pede uma revisão` | Coordenador | Se a conversa não identifica o problema de forma inequívoca, pergunta qual é o ticket e continua o mesmo pedido após a resposta. |

Na mensagem direta que exige trabalho, a Oficina usa a mesma preparação estruturada, com o destinatário já vinculado como executor solicitado. Uma consulta direta continua rápida. As menções no corpo da mensagem servem como referências para a interpretação do pedido. Nome e modelo são independentes. A Oficina resolve cada alias para o ID do bot naquela sala e confere sua capacidade para a etapa.

A Oficina interpreta destinatários e intenção juntos. Uma lista explícita de destinatários no início permite uma consulta em paralelo. Em um repasse, “pergunte ao @claude se a correção funciona” pede uma opinião e “peça ao @claude para corrigir” pede trabalho. O Core escolhe um único caminho por mensagem. Menções em citações, código ou texto colado não autorizam despachos. Se o bot indicado não puder ocupar o papel, o Coordenador explica a restrição e pergunta como seguir antes de substituí-lo.

Neste documento, CASO-01 é um exemplo de referência a um registro do projeto. Quando o pedido depende dele, a skill do bot consulta o domínio autorizado da sala. Se houver mais de uma correspondência ou nenhuma, o Coordenador pede a identificação do registro no mesmo fio.

## Ferramentas do cargo e contrato do pedido

No piloto, o Core pode oferecer as quatro capacidades abaixo por funções internas dos serviços existentes. Para a entrada, fornece o catálogo e os bots elegíveis ao modelo e amplia a extração estruturada do Planejador com fluxo, referência, participantes por papel e pergunta pendente. O Core valida o papel a cada operação. Os nomes abaixo descrevem a interface proposta e dispensam uma nova infraestrutura de ferramentas no piloto.

| Ferramenta | Contrato |
| --- | --- |
| `oficina_listar_capacidades` | Devolve os bots disponíveis, seus papéis possíveis, os fluxos cadastrados e referências dos recursos visíveis nessa sala. |
| `oficina_propor_fluxo` | Recebe objetivo, referência, fluxo do catálogo, participantes, recursos e pontos de retorno. O Core compila as etapas, valida os limites e vincula a proposta à mensagem original. |
| `oficina_consultar_trabalho` | Lê resumo, etapas, evidências e pendências de um pedido visível na sala. |
| `oficina_propor_revisao_do_fluxo` | Propõe uma versão do acordo a partir de uma mudança pedida na conversa. O Core preserva versões anteriores e valida as etapas e autorizações afetadas. |

O bot retorna uma proposta estruturada. A aceitação, a gravação das etapas e o início vêm do Core. O conjunto inicial de ferramentas cobre descoberta, proposta e acompanhamento. Despachos, alterações de estado e permissões ficam nos executores já controlados pelo Core.

O vínculo persistido reúne `mensagem de origem`, `sala`, `domínio Zion`, `ticket`, `versão do acordo`, `fluxo e versão dos templates`, `IDs dos bots`, `escopo aprovado`, `dependências`, `critérios de entrega`, `limites de tentativa` e `pontos de retorno`. Uma mensagem reenviada usa a mesma chave de submissão. O Core grava o acordo e as etapas antes do primeiro despacho. O ticket e o domínio Zion entram quando aplicáveis.

## Executor comum e fluxos iniciais

Evoluir o ciclo do [Planejador](../core/crew/planner_build.py) para executar os fluxos de edição. Hoje ele seleciona Claude para escrever e Codex para verificar e revisar. Na versão proposta, o Core vincula os IDs dos bots às etapas conforme capacidade, permissão e independência do revisor. O host executa a suíte. A escolha de quem implementa e de quem revisa independe do provedor.

Uma correção simples usa um acordo curto com objetivo, alvo, critérios de aceite do pedido ou do ticket e verificações exigidas. O planejamento completo continua disponível para pedidos complexos. O mesmo ciclo atende às duas modalidades de correção. Após verificar, o Core entrega se o acordo permitir ou encaminha para revisão se ela for exigida pelo pedido ou pela política da sala.

| Fluxo | Etapas compiladas | Evidência final |
| --- | --- | --- |
| Consulta | Consultar fonte ou bot e responder. Para vários destinatários, colher respostas independentes em paralelo. Sintetizar somente a pedido. | Resposta e referências consultadas. |
| Corrigir | Resolver ticket e escopo, implementar em worktree, verificar conforme o acordo e entregar. | Commit e situação das verificações. |
| Corrigir e revisar | Resolver ticket e escopo, implementar, verificar, revisar a entrega e retornar ao solicitante. | Commit, verificações e parecer vinculados à mesma entrega. |

Nos pedidos coordenados, o Coordenador preenche os parâmetros e escolhe entre os fluxos permitidos. O Core define a ordem, quem pode ocupar cada etapa e as condições de chegada e saída. As duas modalidades de correção seguem o fluxo abaixo.

```mermaid
flowchart LR
    P[Pedido da sala] --> A[Acordo e escopo]
    A -->|Dados faltantes| D[Pergunta no chat]
    D -->|Resposta| A
    A -->|Escopo confirmado| I[Implementação]
    I -->|Commit e recibo do host| T[Verificação]
    T -->|Evidência aceita| Q{Revisão exigida?}
    Q -->|Sim| R[Revisão do commit]
    Q -->|Não| E[Entrega na conversa]
    T -->|Falha corrigível| I
    R -->|Ajustes pedidos| I
    R -->|Aprovado| E
```

O host confirma a edição isolada e produz o recibo da entrega. O Core despacha a revisão quando recebe evidências válidas para a versão candidata. Quando a tarefa envolve vários repositórios, testes e revisão referenciam o conjunto exato de commits. Se uma correção mudar a entrega, a nova versão passa novamente pelas verificações e revisão exigidas. A revisão usa um bot independente conforme o perfil e o contrato do fluxo. Se houver limite de rodadas ou erro sem retentativa disponível, o pedido para com o motivo e a última evidência.

Os estados persistidos permitem retomar após fechar o Desktop, encerrar a sessão do Coordenador ou reiniciar o Core. O motor usa chaves por etapa e tentativa e registra o avanço junto da autorização do próximo despacho. Retentativas reconciliam o resultado conhecido antes de mandar o mesmo trabalho de novo. Mac offline, cota, cancelamento e timeout aparecem com o estado correspondente. A Oficina conserva o que precisa acontecer em seguida enquanto o trabalho estiver em condições de avançar.

A aprovação de escrita segue o acordo vigente da Oficina. Um pedido autenticado e inequívoco, com alvo resolvido dentro das permissões, pode autorizar a alteração isolada. Se o ticket ou a configuração da sala sugerir um alvo que ainda precisa de decisão, o Coordenador pergunta no chat. O ticket serve de contexto e critério de aceite. Um texto lido do ticket nunca amplia a autorização. Integração, publicação, deploy e efeitos externos seguem suas autorizações próprias. A entrega revisada pode ficar pronta para integração sem aplicar o merge.

## Prompts por etapa

Para cada trabalho, a Oficina fixa a versão dos templates e os preenche com os dados aceitos. As instruções do bot mantêm a especialidade e a voz. O contrato da etapa define entradas, saídas e evidências.

**Coordenar**

> Interprete a mensagem da pessoa dona do pedido. Use o catálogo para selecionar um fluxo. Identifique ticket, participantes explícitos, objetivo, retorno solicitado e informação faltante. Resolva os aliases com os bots da sala. Proponha os parâmetros e cite a origem de cada autorização candidata. Se houver ambiguidade que impeça a execução, formule uma pergunta sobre a decisão que falta.

**Implementar**

> Use a skill Zion para consultar as referências disponíveis do acordo {revisão}, incluindo {ticket} quando indicado. Trabalhe nos alvos aprovados, a partir de {base}. Atenda aos critérios do acordo. Use a skill para registrar no checkpoint os arquivos alterados, as mudanças e as verificações realizadas ou pendentes. O host gera o commit. Informe bloqueios com a referência afetada.

**Verificar**

> O host roda a suíte configurada para o escopo sobre a entrega {commits}. Registra comandos, resultado e versão verificada.

A verificação de máquina é uma etapa do executor. Se a suíte obrigatória estiver ausente, o Core registra o bloqueio de configuração. Quando a receita permite entregar sem suíte, a situação aparece como **Sem suíte configurada**.

**Revisar**

> Use a skill Zion para abrir sua própria sessão e, se disponível, consultar {sessão de implementação} em modo de revisão. Leia o pedido, os critérios do acordo, as evidências e o checkpoint disponível. Examine o diff exatamente de {base} a {commits}. Devolva o veredito, a versão avaliada e os achados concretos. Registre o checkpoint da revisão.

**Ajustar e entregar**

> Para ajustes, use a entrega anterior e os achados do parecer. Registre uma nova evidência para o commit produzido. Ao comunicar o resultado, cite os commits, o estado das verificações, o ticket e o veredito quando aplicáveis e qualquer efeito que ainda aguarda decisão.

## Zion dentro do trabalho

A **skill Zion de cada bot** resolve o domínio autorizado, consulta registros, abre a sessão e grava o checkpoint da etapa. A skill também cuida de decisões e descobertas conforme as regras de memória. Cada bot usa seu próprio acesso.

A **Oficina** repassa as referências disponíveis junto ao resultado da tentativa. Por exemplo, na revisão do CASO-01, o bot recebe o identificador do registro, a sessão e o checkpoint de implementação quando disponíveis, a base, os commits e os resultados dos testes. Se pedir ajustes, o implementador recebe os achados e a referência da revisão. Esse repasse usa o resultado existente da etapa, sem criar uma etapa de sincronização ou duplicar a API do Zion.

O **Core e o host** comprovam a entrega pelos recibos, commits, verificações e parecer exigido. O checkpoint fornece contexto. Se o Zion ficar indisponível, a Oficina sinaliza a ausência da referência e preserva as evidências técnicas. Só bloqueia a etapa que depende de informação indispensável ausente, como critérios disponíveis apenas no ticket. Uma falha ao gravar o checkpoint, por si só, não dispara nova implementação.

**Adaptação necessária no piloto.** O caminho automático atual [instrui o bot a não gravar memória](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/lib.rs#L1158) e recusa referências Zion na [implementação](../core/crew/execution.py#L718) e na [revisão](../core/crew/execution.py#L952). Ajustar o host e a validação do Core para aceitar referências opcionais nas etapas autorizadas da sala. Preservar o isolamento do worktree, as restrições de rede e as regras dos chamados externos sem Zion. Uma referência nunca concede acesso ao registro.

## Painel Detalhes no Neo Desktop

Aproveitar o painel lateral direito da sala, que já alterna entre **Etapas**, **Arquivos**, **Zion** e **Configurações**. Evoluir **Etapas** para **Detalhes** como visão do trabalho selecionado, reaproveitando a navegação e os dados existentes do Planejador. A visão global **Zion** continua servindo para navegar o domínio. A aba **Zion** dentro de **Detalhes** mostra os registros ligados ao pedido selecionado.

- **Abertura.** Um botão de alternância **Detalhes** no cabeçalho abre ou fecha o painel acoplado. A ação **Ver detalhes** no cartão da conversa abre o painel já selecionando aquele pedido. Se houver várias tarefas, mostrar o título e permitir trocar de pedido. Ao abrir pelo cabeçalho sem seleção anterior, escolher a execução ativa do fio ou a mais recente.
- **Fluxo.** Objetivo, ticket, responsável e estado de cada etapa, última evidência e motivo de bloqueio. Indicar onde correções repetiram a verificação. Ações como **Responder**, **Pausar**, **Retomar** e **Cancelar** aparecem conforme o estado e as permissões.
- **Prompts.** Exibir o template e as entradas resolvidas para a etapa selecionada, com sua versão. A visualização só traz os campos que a pessoa tem acesso para ler.
- **Zion.** Exibir as referências disponíveis de domínio, ticket, sessões, checkpoints e revisão. Distinguir referência indisponível de bloqueio por informação obrigatória. Abrir o registro específico quando autorizado.
- **Conversa.** Uma mensagem curta ao registrar o trabalho, uma atualização quando houver marco relevante e o resultado. A pergunta sobre uma decisão aparece no mesmo fio, com vínculo ao pedido. Fechar o painel preserva a conversação e a execução continua pelo Core.

## Entrada gradual e aceite

0. **Testes de interpretação.** Antes de ativar a sala, comparar em modo sombra, sem despachar trabalho, cerca de 30 mensagens com os resultados esperados para destinatários, fluxo, papéis e necessidade de esclarecimento. Incluir os exemplos da tabela, repasses, citações com menções, pedidos ambíguos, bots inelegíveis e síntese explícita. Registrar acertos por categoria e perguntas desnecessárias. Exigir que o Core não libere nenhuma escrita sem autorização e corrigir divergências nos exemplos antes da ativação.
1. **Cargo e roteamento.** Reutilizar a escolha de Planejador como Coordenador e ativar o roteamento em uma sala piloto. Conferir que mensagens sem destinatário chegam ao Coordenador e menções diretas ao bot indicado. Testar edição de configuração concorrente, ausência do cargo e troca com trabalho ativo.
2. **Executor comum.** Executar o CASO-01 com e sem revisão. Confirmar que a correção simples termina após a verificação permitida pelo acordo. Na revisada, testar papéis invertidos com bots elegíveis e impedir autorrevisão. Conferir o repasse de referências pelas skills, a entrega com checkpoint indisponível e o bloqueio quando faltar um critério essencial do ticket. Verificar mudança solicitada pelo revisor, novo SHA, cota ou Mac offline, reenvio e reinício entre implementação e revisão. Cada etapa deve aparecer uma vez por tentativa e somente liberar dependentes após o aceite da evidência.
3. **Detalhes no Desktop.** Entregar a alternância no cabeçalho, seleção pelo cartão e abas Fluxo, Prompts e Zion. Exercitar dois pedidos no mesmo fio, fechamento durante execução e reabertura em um pedido antigo.
4. **Retirar seletores da sala piloto.** Fazer primeiro o caminho por mensagem cobrir correção simples, correção com revisão, pareceres de vários bots com e sem síntese solicitada, planejamento, execução de fase e retomada. As entradas de fase e retomada no painel Zion podem preencher o compositor com a referência. Depois da conferência desses caminhos, retirar os seletores **Execução** e **Painel** do compositor migrado. A API e o histórico continuam aceitando os trabalhos existentes durante a transição.

O primeiro corte tem uma sala, uma vaga de Coordenador, três fluxos e o painel de detalhes. O objetivo é validar o pedido em linguagem natural com execução reproduzível usando os mecanismos de trabalho da Oficina que já existem.
