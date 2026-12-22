# Descoberta e acionamento de skills com orçamento de prompt

Proposta de 07/12/2026. Incidente Neo `2d66817b-a65e-4cae-82fb-16f9856ddbcb`, falha Zion `fai_20261207_mfnz`. Complementa o [plano de descoberta de ferramentas de novembro](descoberta-de-ferramentas-plan.md#82-fases-revistas).

## Estado em 07/12: aplicado direto, sem sombra

O Daniel aprovou aplicar em produção sem fase de sombra. Na revisão, a ordem mudou: no incidente o Zion **estava** na mesa (88 tools nas cinco rodadas), então o índice e a seleção (itens 1, 2 e 5 do desenho) não mexem na `mfnz`. O que fechou a classe foi o item 4 (troca de fonte) e o que o diário mostrou no Zion. Foram aplicados:

| Peça | Onde | O que mudou |
|---|---|---|
| Família de evidência | `ToolSchema.fonte` (`shared/types.py`) | `"memoria"` em `conversation_recall`, `search_pks`, `zion_overview`, `zion_search` e `zion_get`. Tool nova de leitura entra declarando a família. |
| Assinatura declarada | `ToolSchema.assinatura` | Substitui o dicionário fixo `_CAMPOS_DA_BUSCA` do `ai_service`. O executor também pode devolver `assinatura_acertos` pronta (recall, Zion); o modelo não a vê. |
| Troca de fonte (item 4) | `core/agent/repeticao.py` (`fontes_alternativas`, `aviso_de_troca`), nos DOIS laços: cognitivo e `AgentExecutor` | No ponto em que o turno encerraria por repetição, se há fonte da mesma família na mesa e ainda não tentada, a próxima rodada vai só com elas, com tool obrigatória e o aviso no fim. Só entra o que já está na mesa, então conta, canal e liga/desliga do Zion já foram filtrados. Constante `[cerebro] trocas_de_fonte_max = 2`; com 0, volta ao comportamento anterior. |
| Fronteira do Zion | `core/zion/tools.py` (`_FRONTEIRA`) | Pela origem, não pelo assunto: tarefa pessoal tocada com os agentes fica no Zion. A frase antiga ("a vida pessoal fica no PKS") afastava o modelo do Zion num pedido pessoal. |
| Seção inexistente no Zion | `_corpo_por_partes` | Na interação 2, a memória não tinha títulos e o erro dizia `Seções: ` com a lista vazia (e o erro era cortado em 600 caracteres); o modelo chutou outros nomes. Agora vem o documento (ou o sumário) com `aviso_secao`, nunca erro. Corpo grande sem títulos vem pelo começo. |
| Busca do Zion com assinatura | `ZionToolExecutor` | `zion_search` devolve `assinatura_acertos` (hash dos ids), calculada antes do corte: busca repetida do Zion passa a contar como sem ganho. |
| Catálogo por capacidade (F1 de novembro) | `core/skills/library.py` | `discovery: keyword` não esconde mais a skill do catálogo (só `oculta` esconde). Grupo com até `[skills] grupo_expandido_ate = 6` membros sai uma linha por skill. Campo novo `instead:` no SKILL.md, renderizado como "Não confundir: …". Testes: nenhuma linha das skills do repo é cortada. |
| `uso-de-apps` (F3 de novembro) | `skills/uso-de-apps/` | `activity_summary` sai do `contato`, com as palavras-chave que já existiam (nenhuma nova). |
| Um jeito só de acionar (F1b de novembro) | `ai_service` e `skills_library/executor.py` | `[[HANDOFF:<skill da biblioteca>]]` vira `skill_read` feito pelo código; `skill_read(<pipeline>)` responde com o bloco de handoff certo. |

Catálogo medido (mensagem "oi"): 2.552 → 4.335 caracteres, cerca de +450 tokens por rodada. Entraram 5 skills que estavam escondidas, a `uso-de-apps` e as frases `instead:`. As skills `clientes` e `produtos` não ganharam `instead:`: na VPS os arquivos são do root e o Mutagen não os atualiza.

Testes: `tests/test_troca_de_fonte.py`, `tests/test_catalogo_por_capacidade.py`, `tests/zion/test_zion_ponteiros.py`. Suíte na cópia: as mesmas 5 falhas da base, nenhuma nova (os dois testes de "repetição encerra" fixam agora `trocas_de_fonte_max = 0`).

**E2E de 07/12 pelo desktop** (modelo do compositor `ag/gemini-4-hydrogen-medium`; o incidente foi com `cx/gpt-6-luna`, então não é o mesmo modelo):

| Sessão | Pedido | Caminho | Resultado |
|---|---|---|---|
| `168c06b2` | O pedido implícito do incidente, repetido | `search_pks` → `conversation_recall` → `zion_search` → `zion_get` ×2 | 3 rodadas, 18,8 s, resposta com o registro do Zion. No incidente: 5 `conversation_recall` e "não consegui". |
| `76667bb4` | "como anda o meu fluxo de trabalho, quais software venho usando muito?" (bloco 2042934b) | `skill_read("uso-de-apps")` → `activity_summary(7d)` | 15,9 s, tempos por app. Em 26/11: `ls /Applications`. |
| `ddab71e8` | Pergunta sobre uma regra combinada (outra situação da classe) | recall + PKS + `zion_search` → recall → `zion_search` → `zion_get` | 29,5 s, resposta certa. |

Nenhum dos três turnos acionou a troca automática. Os dois pedidos sobre memória chegaram ao Zion por escolha do modelo. O pedido sobre apps usou a medição de atividade. A troca está coberta pelos testes e conferida no container. Falta observar o evento no diário e a leitura alternativa na rodada seguinte.

**Fica para depois:** o índice de capacidades e a seleção antes do prompt (itens 1, 2 e 5) viram um plano próprio, para cortar o custo dos schemas (47% do prompt em 28/11), com a lista do que fica sempre na mesa. A troca de fonte cobre o fim por repetição; turno que termina por teto de rodadas ou que responde depois de busca vazia, sem repetir, não troca.

## Encerramento de consultas de memória entre modelos

Análise de 07/12 após o reteste com Luna, em `82a45e6`. Proposta para a falha `fai_20261207_v2fq`, com linha de base retrospectiva e prova de mesa do guardião.

### Evidência e limite da comparação

| Turno | Evidência observada | O que explica |
|---|---|---|
| Incidente, Luna, `2d66817b` | Cinco chamadas a `conversation_recall`, três repetições de resultado e encerramento. | A primeira correção cobre essa saída por repetição. |
| Mesmo pedido após o deploy, Gemini, `168c06b2` | PKS, histórico, busca e leitura de registros do Zion. O resumo incluiu processos seletivos. | O conteúdo estava acessível e o Gemini chegou a ele nesse turno. |
| Mesmo pedido após o deploy, Luna, `8380d816` | Uma consulta ao PKS trouxe três resultados. O modelo respondeu sobre a atualização de perfil e declarou faltar informação sobre candidaturas. | O turno aceitou uma conclusão de ausência antes de consultar outra origem elegível. Nenhuma busca se repetiu. |
| Controles, Luna | Em `0b478f9f`, a medição de sete dias respondeu diretamente à pergunta sobre apps. Em `ee5d21ba`, o histórico recuperou, entre outros trechos, a resposta do E2E `ddab71e8` com a regra do LinkedIn. | Uma leitura pode bastar. O controle do LinkedIn mede reuso do histórico e precisa de uma versão sem respostas de E2E para avaliar descoberta independente. |

Nos dois retestes do pedido original, o classificador marcou `needs_memory=true` e o contexto anterior à primeira ferramenta já mencionava o GeekHunter. A origem do fato usado na redação é indeterminada. Contar os três acertos do PKS como três evidências pertinentes atribuiria ao buscador uma cobertura que o diário não demonstra. Os modelos consultaram o acervo em momentos diferentes e com consultas diferentes. Esses turnos identificam duas trajetórias possíveis, sem estimar a frequência do erro por modelo.

### Classe e ponto de decisão

A classe é **encerramento com cobertura parcial**. Uma pergunta aberta sobre uma atividade recebeu um fato verdadeiro sobre uma parte dela. O texto final estendeu a falta de informação de uma consulta ao conjunto dos registros. Antecipar o gatilho de três repetições para uma ainda deixaria passar a saída na primeira busca. Exigir Zion em todo pedido penalizaria tanto uma regra recuperada de uma conversa quanto uma pergunta de medição com fonte própria.

No laço cognitivo, a resposta sem chamada de ferramenta passa pelas guardas existentes e pode chegar a `final_text` e `break`. A escolha de alternativas hoje fica no ramo que processou chamadas repetidas. O `AgentExecutor` também tem um encerramento próprio quando recebe texto sem chamadas. A auditoria de entrega em sombra confere presença de URLs e valores monetários. Cobertura de memória exige comparar o **alcance do pedido** com a **origem e o conteúdo efetivamente disponíveis**. [Laço cognitivo](../modules/desktop/ai_service.py) · [AgentExecutor](../core/agent/agent_executor.py) · [Alternativas atuais](../core/agent/repeticao.py) · [Auditoria de entrega](../core/entrega/forma.py)

### Como definir o alcance

O classificador interpreta o pedido uma vez. A saída estruturada identifica **o assunto**, **o que precisa ser descoberto**, **o recorte** e **a restrição de fonte**. O código valida a saída, monta as obrigações de leitura e conserva o alcance nos dois laços e nas retomadas. Reusar os campos de consulta, partes e datas de `RotuloIndice` onde o significado já coincidir. `needs_memory` apenas sinaliza que recuperar contexto pode ajudar. O valor padrão é verdadeiro para pedidos substantivos, inclusive fora dessa classe. [Tipos do roteador](../shared/types.py)

| Dimensão | Regra proposta |
|---|---|
| Assunto e partes | Resolver a entidade ou atividade e o que o usuário quer saber sobre ela. Para “o que sabe sobre minha busca de emprego?”, procurar um panorama das ações e do andamento já registrados. Atualizar o perfil cobre uma ação. O pedido genérico não autoriza presumir uma lista de vagas, candidaturas ou etapas que necessariamente existam. Itens especificados pelo usuário têm cobertura individual. |
| Tipo e período | Distinguir fato pontual, panorama, comparação ou inventário exaustivo. Preservar datas explícitas. Quando o pedido for pelo mais recente, respeitar a data do fato, não a ordem em que o texto apareceu no contexto. Medição de uso de apps depende da telemetria para a janela pedida. |
| Fontes | Consultar todas as origens explicitamente pedidas em uma comparação, observando permissões. Em panorama aberto de memória, a política candidata exige histórico, PKS e Zion quando estão habilitados e podem registrar a atividade. Para um fato pontual, encerra quando a origem de referência sustenta a resposta. Uma restrição exclusiva limita o conjunto. “Cada fonte” significa cada uma das fontes que o contrato exige para aquele pedido. |
| Ambiguidade | Se o assunto estiver identificado mas o tipo estiver incerto, manter a incerteza no estado e experimentar a leitura pertinente de menor custo em replay. Se a dúvida mudar a entidade ou uma restrição explícita, reaproveitar contexto inequívoco ou esclarecer. O redator pode sugerir onde procurar sem reclassificar o pedido para se liberar de uma fonte pendente. |

`ToolSchema.fonte="memoria"` identifica a família usada pela troca atual. O contrato também precisa da identidade da origem lógica. `zion_search` e `zion_get` contam como operações sobre o mesmo Zion. O conjunto obrigatório deve ser calculado a partir da capacidade de leitura declarada, da conta e do escopo. Uma origem pedida e bloqueada permanece registrada como indisponível.

### Validação e guardião antes da entrega

**Validação de leitura.** O executor gera um recibo com ID do pedido e do recorte, origem, operação e consulta usadas, estado da execução e IDs ou referências dos trechos realmente recebidos. Reaproveitar `ToolResult`, a procedência de `Evidencia` e o orçamento do laço. Recibos de uma recuperação anterior contam quando comprovam uma consulta equivalente do mesmo escopo e a evidência permanece disponível. Um trecho já no prompt pode sustentar um fato. Para contar como conferência de uma origem, precisa demonstrar a consulta correspondente. [Resultados de ferramentas](../shared/types.py:195) · [Evidência no contexto](../core/memory/consolidador.py:21)

| Estado da fonte | Critério verificável |
|---|---|
| Conferida com evidência | Leitura concluída no recorte do pedido, com referência a trecho pertinente. Quando a busca devolve apenas IDs de candidatos pertinentes, abrir o registro necessário antes de concluir. |
| Conferida sem evidência | Consulta válida concluída sem resultado pertinente. Registrar consulta e limite. Uma página incompleta mantém a pendência quando pode esconder o resultado necessário, especialmente em inventário exaustivo. |
| Pendente ou indisponível | Chamada ausente, execução com erro, registro relevante ainda por abrir, recorte incompatível, restrição de acesso ou limite esgotado. Cada caso conserva o motivo. |

**Validação de conteúdo.** Associar os fatos materiais e as lacunas da resposta a referências reais da leitura. Existência do ID, procedência, período e permissão são verificáveis em código. Para texto livre, o vínculo semântico exige uma avaliação explícita, calibrada com rótulos humanos e com opção de marcar incerteza. Um registro que diz que o perfil foi editado sustenta esse fato. “Nenhuma candidatura está registrada” só cabe se uma fonte autoritativa oferecer inventário completo para aquele recorte. Uma busca vazia sustenta “não encontrei candidaturas na consulta ao PKS”.

**Guardião.** Rodar depois das guardas de ação e antes de promover o texto a resposta final, inclusive nas saídas por repetição e por teto. Reusar a mesma decisão nos dois laços. Se houver fonte obrigatória pendente, autorizada e com orçamento, despachar a leitura tipada quando os argumentos estiverem resolvidos. A mera presença de `tool_choice=required` ou uma chamada declarada pelo modelo deixa a fonte pendente até o executor devolver o recibo. Se a política permitir, buscas independentes podem ocorrer na mesma rodada. Persistir recibos e saldo após cada execução, deduplicando pela origem, consulta e recorte. Ao esgotar o saldo ou o acesso, entregar os fatos validados com a limitação correspondente. Guardar o rascunho até a decisão para que uma resposta ainda em verificação não seja apresentada como final.

### Validação inicial e linha de base

Em um ensaio isolado da tabela de decisão, **15 de 15 casos** retornaram a ação prevista com alcance e recibos fornecidos. A amostra cobriu fonte exclusiva, comparação, busca vazia, fonte indisponível, IDs pendentes, recibo falso, recorte antigo e retomada com orçamento consumido. O ensaio verifica a regra de encerramento com entradas conhecidas. A qualidade do classificador e da avaliação semântica depende do replay pareado.

Nos diários abaixo, “origens consultadas” conta uma consulta registrada, agrupando busca e leitura do Zion na mesma origem. A coluna “faltariam” compara essas consultas com o contrato proposto, rotulado manualmente. Uma origem consultada ainda precisaria de validação de pertinência e leitura no guardião.

| Sessão | Tipo | Origens consultadas | Faltariam pelo contrato | Rodadas | Tempo do core |
|---|---|---|---|---:|---:|
| `2d66817b` · Luna antes do deploy | Panorama | Histórico | PKS e Zion | 6 | 24,6 s |
| `168c06b2` · Gemini | Panorama | Histórico, PKS e Zion | Nenhuma | 3 | 18,8 s |
| `8380d816` · Luna | Panorama | PKS | Histórico e Zion | 2 | 8,0 s |
| `76667bb4` · Gemini | Medição | Atividade | Nenhuma | 3 | 15,9 s |
| `0b478f9f` · Luna | Medição | Atividade | Nenhuma | 3 | 13,2 s |
| `ddab71e8` · Gemini | Regra pontual | Histórico, PKS e Zion | Nenhuma | 4 | 29,5 s |
| `ee5d21ba` · Luna | Regra pontual | Histórico | Nenhuma | 2 | 11,0 s |

Dois dos três panoramas teriam pendências de consulta. Os quatro factuais ou de medição já tinham consultado a origem de referência. No reteste de 8,0 s, o contrato acrescentaria duas buscas iniciais, potencialmente em paralelo, mais abertura de registro se necessária. Essa é uma contagem contrafactual. O ganho de conteúdo, a latência adicional e o custo em tokens da política candidata ainda precisam de execução medida.

### Plano de medição e decisão

| Fase proposta | Trabalho | Critério para avançar |
|---|---|---|
| 1. Congelar a régua | Preparar casos desidentificados com contexto inicial, acervo consultável, permissões e relógio fixos. Reservar temas e paráfrases cegos. Dois revisores ou uma revisão humana dos casos ambíguos rotulam fatos mínimos, origens aceitáveis e conclusões de ausência indevidas antes de ver as saídas. Incluir panorama sem pista de emprego, uma origem suficiente, restrição a uma origem, dado realmente ausente, fonte indisponível, resultado irrelevante, duplicata e retomada. Excluir respostas de testes prévios dos casos de descoberta. | Para cada caso deve ser possível pontuar a resposta pelo conteúdo e pelas leituras observadas, aceitando caminhos diferentes. Preservar um controle separado para reuso legítimo do histórico. |
| 2. Validar a guarda nos dois laços | Com provedor roteirizado, entregar a mesma evidência parcial e alternar entre texto final precoce, repetição e teto. Incluir omissão da chamada obrigatória, esgotamento, falha e retomada. Em sombra, registrar a decisão candidata antes da entrega, as referências usadas, o motivo e o orçamento. | A mesma entrada estruturada produz a mesma decisão nos dois laços. Toda entrega completa tem recibo válido para cada fonte obrigatória. Zero leitura fora do escopo, zero orçamento duplicado após retomada e zero negativa global derivada de falha de acesso. |
| 3. Medir em replay pareado | Rodar Luna e Gemini na política atual e na candidata, sobre o mesmo acervo congelado, com as mesmas ferramentas e limites. Manter parâmetros iguais onde houver suporte e registrar versões e configurações efetivas. Começar com 5 repetições independentes por caso, modelo e política. Repetir com escopo rotulado fixo para isolar o efeito do classificador sobre a decisão. | Publicar por modelo e por classe acerto do alcance, fontes obrigatórias conferidas, respostas com fatos mínimos, negativas sem respaldo e leituras supérfluas, com numeradores e denominadores. Medir chamadas, tokens e latência p50 e p95. Mostrar a diferença pareada por caso. Ampliar a amostra se a incerteza impedir distinguir as políticas. |
| 4. Decidir sobre piloto | Antes de abrir o conjunto cego, fixar a tolerância de custo e latência com a linha de base. Como metas iniciais por modelo, usar ≥90% dos panoramas com fatos mínimos, ≥95% dos controles de fonte suficiente sem leitura adicional e zero violações de fonte exclusiva. Conferir negativas sem respaldo e regressões caso a caso. | Só propor piloto se **ambos** passarem e a precisão melhorar no modelo que falhou, dentro do orçamento. No piloto, repetir o caso original e controles inéditos pelo desktop, conferir a procedência no diário e manter reversão independente. Reaplicar a régua ao trocar modelo ou provedor. |

O primeiro marco é a comparação pareada da saída precoce com e sem a política candidata. O evento de troca por repetição continua tendo sua própria verificação. O índice de capacidades e a redução de schemas permanecem no plano de custo.

## O que o diário mostrou

| Observação | Interação 1, pedido implícito sobre uma atividade em andamento | Interação 2, pedido explícito de consulta ao Zion |
|---|---|---|
| Escolha inicial | O classificador identificou uma pergunta pessoal, marcou `needs_memory=true` e a encaminhou ao cognitivo. O índice registrou `sem_busca`. | O classificador identificou a fonte pelo nome. O índice registrou `sem_evidencia`. |
| O que o modelo recebeu | Nas cinco rodadas com ferramentas havia 88 opções, incluindo `zion_search`, `zion_get` e `zion_overview`. A nota de skills tinha 2.552 caracteres e nenhuma menção ao Zion. | As mesmas três ferramentas entre 88 opções e a mesma nota de skills. |
| O que fez | Chamou `conversation_recall` cinco vezes. As duas primeiras buscas produziram conjuntos diferentes. As três seguintes acionaram “Busca sem resultado novo”. A sexta rodada veio sem ferramentas, e a resposta informou que faltavam os detalhes. | Começou por `zion_search` e encontrou registros relevantes por `zion_get`. Foram 18 rodadas do cognitivo, incluindo três chamadas idênticas barradas e tentativas de abrir seções inexistentes. |

A primeira consulta ao histórico fazia sentido. O erro verificável foi esgotar essa estratégia e encerrar o turno enquanto outra fonte autorizada podia responder. O segundo turno demonstra que havia evidência no Zion. Uma sessão não mede a frequência dessa falha em produção. Tampouco demonstra que o tamanho do prompt causou a escolha.

## Onde a classe de falha aparece

- **Descoberta fragmentada.** O Zion entra diretamente no conjunto de ferramentas cognitivas. A biblioteca de `SKILL.md` publica outra lista e abre corpos e schemas com `skill_read`. Os pipelines usam manifesto e handoff. Melhorar somente a biblioteca deixaria o incidente descoberto. [Ferramentas cognitivas](../core/cognitive/read_tools.py) · [SkillLibrary](../core/skills/library.py) · [SkillManifest](../core/skills/manifest.py)
- **Fontes com cobertura sobreposta.** A descrição do Zion associa trabalho a projetos, decisões e planos e remete vida pessoal ao PKS. Uma atividade pessoal conduzida com agentes pode deixar seu melhor registro em uma sessão de trabalho. Essa fronteira é uma explicação plausível para o caso. O diário permite observar a escolha, sem isolar o peso de cada instrução. [Descrições do Zion](../core/zion/tools.py)
- **Visibilidade muda com o tamanho do catálogo.** O catálogo usa descrição curta, modo de descoberta e, acima do teto, palavras da mensagem com desempate alfabético. O autocarregamento privilegia skills com ferramentas e correspondência de palavra ou continuidade. O classificador tem outro corte por assuntos. A listagem completa sob demanda não tem orçamento. Assim, contar entradas deixa passar tanto exclusão de capacidades relevantes quanto crescimento por descrições, listas de nomes e schemas. [Catálogo e nota do roteador](../core/skills/library.py)
- **O laço reconhece repetição, mas encerra globalmente.** O cognitivo já compara a assinatura dos resultados e conta rodadas sem ganho. Isso oferece um ponto preciso para reconsiderar fontes. É preciso também reconhecer evidência suficiente para evitar o custo observado no segundo turno. [Laço cognitivo](../modules/desktop/ai_service.py)

No experimento de novembro, o catálogo por capacidade levou os acertos reais de **7/33 a 22/33**. A variante com prioridade explícita chegou a **32/33**, com **34/36 controles limpos**. O braço de referência desativou o autocarregamento e cada amostra avaliou uma rodada. Esses números orientam o desenho e não estimam o sucesso de turnos completos hoje. A F1 deste plano aproveita os resumos e o despacho propostos naquele trabalho. A apresentação integral do catálogo e a exposição antecipada de schemas ficam como braços de comparação. [Resultados dos 729 replays](descoberta-de-ferramentas-plan.md#81-resultado-2711-729-replays-us-026)

## Desenho proposto

1. **Um índice de capacidades fora do prompt.** Montar as entradas a partir de `SkillLibrary`, `SkillManifest` e dos registros de ferramentas nativas e geradas. Reusar `ToolAggregator` para nomes, donos e resumos. Cada entrada descreve a pergunta ou ação que resolve, a origem da evidência, a família funcional e o acionamento real. Skills só de procedimento usam seu próprio resumo. Um ID estável aponta para o executor já existente. O índice acompanha instalação, edição e remoção, com controle de versão. Filtrar por conta, canal, flags, autoridade e política de descoberta antes de ranquear ou expor nomes. Cobrir registros legados com os metadados existentes e apontar ambiguidades na validação. [Agregador](../core/tools/aggregator.py)
2. **Selecionar poucas opções antes de montar cada prompt.** Usar os sinais que já existem no turno, como o tipo de pedido, a fonte indicada pelo usuário, o alvo da continuação e os anexos. O classificador pode indicar famílias de capacidade, por exemplo histórico de conversas, estado de trabalho ou dados de um cadastro. Esse vocabulário é pequeno e versionado. Dentro das famílias, buscar no índice por nome, resumo e finalidade. Comparar busca textual com busca híbrida em português no replay. Manter uma busca global limitada quando a família vier errada ou a diferença entre candidatas for pequena. Um nome explícito elegível entra mesmo se tiver ficado fora do ranking. Deduplicar alternativas equivalentes, preservar fontes diferentes e permitir seleção vazia. Exemplo do incidente: histórico e registros dos agentes são duas opções plausíveis para uma atividade em andamento, ainda que o usuário nunca diga “Zion”.
3. **Despacho em código.** O modelo pode indicar uma capacidade. O Core resolve o ID para ferramenta tipada, abertura do procedimento ou handoff. Reaproveitar o desbloqueio de schemas, a continuidade e as permissões de cada executor. Quando o procedimento é necessário, abri-lo uma vez e manter a referência nas reentradas. Liberar apenas o conjunto necessário naquela etapa. A busca por capacidades fora da lista devolve uma página curta com cursor e obedece aos mesmos filtros. Incluir o caminho atual de `skill_list` nessa limitação. Uma seleção incerta jamais autoriza uma escrita.
4. **Trocar de fonte quando a tentativa se esgota.** Guardar no estado da operação fontes tentadas, assinaturas dos resultados, evidências obtidas e lacunas. Diante de repetição sem ganho ou de resultado vazio, conferir se ainda existe outra leitura elegível que cubra a mesma lacuna. Se existir, reservar uma tentativa no orçamento atual, suspender a busca repetida e despachar a alternativa quando seus argumentos estiverem resolvidos pelo contexto. Se faltarem argumentos, expor só as alternativas pertinentes para uma escolha tipada. A troca automática exige escopo autorizado e leitura compatível. Um pedido restrito a uma fonte prevalece. Evidência suficiente, ausência de alternativa ou orçamento esgotado encerra o fluxo. O diário informa o motivo. No Zion, abrir IDs e seções devolvidos pela fonte, aproveitar o registro pertinente já lido e aceitar resposta parcial quando o campo pedido não estiver disponível. Usar o mesmo critério para outra fonte paginada.
5. **Orçamento em tokens de ponta a ponta.** Definir no `neo.toml` tetos para descoberta no classificador e no cognitivo, paginação, schemas ativos, corpo carregado e troca de fonte. Começar o replay com até quatro candidatas e uma troca por lacuna, sob um teto global por turno. São parâmetros experimentais. Selecionar antes de serializar, medir o payload final com o contador de tokens e prever reserva de resposta e margem do modelo. Se um procedimento individual ultrapassar seu orçamento, devolver sumário e abrir a seção necessária, preservando instruções obrigatórias. Se um schema indivisível não couber, reduzir a seleção ou informar a limitação. Evitar listagem completa, histórico de catálogos e reenvio duplicado de corpos em reentradas. Medir separadamente custo do seletor, custo por chamada e soma por turno.

## Fases e critérios de passagem

| Fase | Entrega | Critério de passagem |
|---|---|---|
| F0 · Linha de base | Congelar os dois turnos do incidente e reaproveitar o corpus de novembro. Reservar casos cegos com pedidos implícitos e explícitos, paráfrases, fontes sobrepostas, troca de assunto, retomada e pedidos sem skill. Rotular fontes aceitáveis e evidência mínima para responder. | Registrar por caso o que estava disponível, foi sugerido, executado e aproveitado. Medir rodadas até a primeira evidência útil, repetição, falso positivo, tokens e latência p95. Separar leitura bem-sucedida de recuperação irrelevante. |
| F1 · Descoberta em sombra | Gerar o índice e calcular candidatas sem alterar a execução. Comparar catálogo atual, catálogo por capacidade de novembro e seleção limitada. Ensaiar catálogos de 20, 200 e 1.000 capacidades com concorrentes parecidas, nomes no fim do alfabeto e skills recém-instaladas. | Meta proposta de presença de ao menos uma capacidade correta entre as quatro primeiras em ≥95% dos positivos em cada escala. Relatar por mecanismo e medir perda nos casos raros. Toda resposta de descoberta cabe no teto configurado. |
| F2 · Ativação no turno | Ligar seleção e despacho por flag. Validar ferramenta direta, skill de procedimento, skill que libera ferramentas e pipeline. Exercitar reentrada após ferramenta do cliente, duas capacidades no mesmo pedido e material anexado. | ≥90% dos positivos chegam a evidência ou efeito correto. ≥95% dos controles terminam sem acionamento indevido. Zero execução fora do escopo, escrita duplicada ou sucesso afirmado sem recibo. |
| F3 · Recuperação e encerramento | Implementar tentativa alternativa no ponto de repetição, sob o mesmo limite de rodadas. Reproduzir também fonte vazia, fonte indisponível, paginação útil, pedido por fonte exclusiva e ausência real de dados. | No incidente implícito, chegar a evidência pertinente sem intervenção do usuário. No explícito, usar o registro pertinente sem insistir em seções inexistentes. Em ambos os casos, medir até a resposta final. Exigir o mesmo comportamento com uma segunda capacidade independente do Zion. |
| F4 · Piloto reversível | Rodar E2E pelo Desktop com modelo real e conferir o diário. Ativar por conta após comparar com o caminho atual. Manter descoberta e troca de fonte reversíveis separadamente. | Nas três escalas, respeitar o mesmo teto de descoberta por chamada. Nos controles, tokens totais p95 por turno e latência p95 dentro da tolerância fixada na F0. Nos positivos, publicar custo por tarefa resolvida e chamadas até a evidência. Reverter a flag que degradar os controles, o custo ou a qualidade. |

As porcentagens são metas propostas. Antes de calibrar, fixar denominadores, divisão entre calibração e validação, valores absolutos dos orçamentos e tolerâncias a partir da F0. Reportar contagens além de percentuais. Comparar com o mesmo modelo e as mesmas permissões. Nos replays, simular ferramentas com efeitos e usar resultados congelados para que mudanças no acervo não alterem o gabarito. No diário de medição, registrar IDs de capacidade, motivo de descarte, contagens e tokens. Os textos privados do caso ficam no diário original.

**Primeiro marco para aprovação.** F0 e F1 em sombra respondem a duas perguntas com custo mensurável: se a capacidade certa chega ao turno antes de o modelo improvisar e se ela continua chegando quando a biblioteca cresce. A ativação em produção começa depois desse resultado.
