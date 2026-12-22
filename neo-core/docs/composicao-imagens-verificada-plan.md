# Composição de imagens com cobertura e identidade verificadas

Incidente `2905041a-a923-4cda-9a63-59e360576864` · Zion `fai_20261130_fmwv`, `tsk_20261130_dvz3` · diagnóstico `ses_20261130_nfg6`

## 1. Problema medido

O Neo combinou entregar uma imagem sem título com três escudos. A API de miniaturas retornou HTTP 200 para os três clubes, com uma imagem para o Fluminense e dois resultados sem miniatura. O script pulou os vazios, gravou o PNG de 1500 × 650 e saiu com código 0. O `file_save` catalogou o arquivo e a resposta afirmou que os três escudos estavam presentes. O hash do PNG recuperado do catálogo bateu com o registro. A contagem de pixels não brancos nas três regiões do compositor foi **0 / 72.899 / 0**.

Antes da renderização houve uma falha independente na seleção. O usuário aprovou o subconjunto de três apresentado pelo Neo. Para o critério “todos os participantes dos países anteriores”, a lista oficial de 2025 resulta em seis clubes: Urawa Red Diamonds, Botafogo, Flamengo, Fluminense, Palmeiras e Mamelodi Sundowns. Suécia e Canadá ficam com zero. O replay de renderização usa o contrato realmente aprovado (**três**). O teste de seleção usa a lista oficial para o critério “todos” (**seis**). [Participantes do Mundial de Clubes 2025](https://www.fifa.com/pt/articles/mundial-de-clubes-25-equipes-datas-sede-sorteio-ingressos)

| Medida do incidente | Registros |
| --- | ---: |
| Tempo somado do pedido à resposta nos três turnos do escudo, excluídos os intervalos do usuário | 233,6 s |
| Tempo do último turno, após a aprovação | 137,9 s |
| Chamadas de ferramenta nos três turnos | 46 |
| Consultas ao histórico / buscas web | 16 / 20 |
| Cobertura do PNG entregue sobre a lista aprovada | 1/3 |

Fonte das medidas: `conversation_message.msg_metadata.tool_trace`, timestamps do Postgres e blob catalogado `f5601fae-e5e8-4afc-a15c-b2deeeaa3204`. Trata-se de uma sessão observada. A referência estatística de latência será estabelecida em F0.

## 2. Classe do defeito

| Defeito | Onde ocorre hoje | Onde mais ocorre |
| --- | --- | --- |
| Referência recente vira busca aberta em memória | O laço cognitivo reabre o histórico; o vínculo do arquivo existe no FileLedger, mas a lista e as opções da composição não estão estruturadas | Revisão de grade de produtos, “mesma imagem sem legenda”, troca de itens em um painel |
| Lista selecionada perde itens antes de ser aprovada | Busca e decisão baseadas em resultados avulsos, sem materializar o conjunto de referência e a regra de seleção | Todos os participantes de um evento, todas as variantes de um catálogo, uma imagem por linha de uma planilha |
| Sucesso de transporte vira prova de identidade | HTTP 200 e miniatura de página servem de atalho para escolher o conteúdo | Foto da variante errada, imagem da matéria, ícone de placeholder, mesmo logo em várias células |
| Composição parcial vira arquivo completo | Script executa com lacunas; catálogo e guardas do chat comprovam existência e entrega de bytes | Arquivo válido com item faltando, imagem cortada ou camada trocada |
| Resultado alternativo contorna a decisão | `file_save`, publicação por marcador e publicação por nome chegam ao catálogo por caminhos diferentes | Reapresentação de arquivo, entrega no fim de um job e repasse de sessão filha |

**Escopo inicial** · Composições de imagens com elementos identificáveis e uma lista explícita ou resolvível. Inclui revisão de composição existente, ativos públicos com proveniência e ativos indicados no catálogo. A criação livre, o upload comum e a simples reapresentação de um arquivo existente continuam pelo fluxo atual. Reutilizar os estados da esteira de entrega conforme [o plano de entrega](resposta-final-rica-plan.md), preservando o contrato que já existe para navegação.

## 3. Fluxo

```text
Pedido e referência do turno
  → contrato persistido com lista e layout
  → aquisição em paralelo e evidência por item
  → composição e recibo produzidos pelo executor
  → validação dos bytes que serão publicados
  → complete / partial / blocked
  → texto, prévia e download derivados do mesmo resultado
```

### 3.1 Referência e contrato

- Resolver primeiro o anexo, resposta citada ou `file_id` explícito que o usuário tem permissão para acessar. Para “a imagem anterior”, usar o último artefato compatível e inequívoco entregue na mesma conversa, a partir das mensagens e do FileLedger. Persistir o ID exato e seu hash. `versao_de` preserva a linhagem onde se tratar de revisão. Quando o usuário pede um novo artefato baseado no anterior, registrar o arquivo como referência mesmo sem substituir a versão.
- Preservar por padrão ordem, layout, proporção, fundo e presença de título. Aplicar as mudanças solicitadas como alterações ao contrato anterior. Para arquivos legados sem manifesto, recuperar primeiro o turno de origem, o anexo ou a prova disponível da própria sessão. Se o conteúdo continuar desconhecido, usar visão uma vez como proposta ou pedir confirmação específica. Se houver dois artefatos igualmente plausíveis, perguntar qual.
- O modelo propõe a interpretação e candidatos. O servidor decide pelo estado do turno: identidade e escopo da referência, itens esperados, cardinalidade, ordem, layout e política de parcialidade. O contrato guarda versão, referência, intenção da seleção, itens com IDs canônicos, justificativa de exclusões, origem e a mensagem que confirmou a lista quando houve confirmação. Para um conjunto aberto como “quatro aleatórios”, o executor fixa quatro itens distintos antes da coleta.
- Para “todos os clubes da edição”, exigir uma lista verificável da edição, extrair país e identidade, aplicar o filtro e registrar países com zero. Para “um por país”, mostrar a escolha ou pedir decisão quando houver múltiplos candidatos e nenhum critério de escolha. Se a edição estiver ambígua e a diferença mudar o resultado, perguntar. Uma confirmação curta como “pode” retoma a versão pendente da conversa, sem reiniciar a pesquisa. Uma mudança de requisitos cria nova versão e invalida a aprovação anterior para os itens alterados.

### 3.2 Coleta e identidade

- Processar em lote os itens aprovados, com fila, concorrência limitada, prazo por tentativa e prazo global. Priorizar a imagem explicitamente associada ao ID na página oficial ou no registro da entidade. Aceitar fonte secundária quando ela fornecer associação específica e verificável. Para um arquivo indicado pelo usuário, registrar a associação indicada e verificar acesso e decodificação.
- O executor coleta a evidência: ID esperado, referência à página ou registro, associação do elemento de origem à entidade, URL final, MIME real, dimensões e hash. Decodificar os bytes. Ausência de miniatura em resposta válida, HTML no lugar do arquivo, imagem transparente/vazia, placeholder conhecido, recorte de origem sem vínculo ou conflito de identidade viram falhas por item. Uma miniatura genérica de página só serve se o vínculo com a entidade for confirmado.
- Reusar os controles de URL de `modules/web_search/fetch.py` para baixar ativos públicos, incluindo validação de redirecionamento, e impor limites de bytes e pixels antes de decodificar ou rasterizar. Reusar candidatos já verificados somente quando a entidade, a variante e a fonte puderem ser vinculadas novamente à mesma prova. Guardar a falha de cada tentativa pelo código, deduplicar URL e consulta normalizada e buscar outra fonte só para o item faltante. Após 429, respeitar a janela de espera e tentar uma origem distinta se couber no orçamento.
- `file_olhar` é uma opção para casos de evidência ambígua ou revisão visual de qualidade. Resultado incerto mantém a pendência; uma descrição de visão por si só não substitui o vínculo de origem. Fontes que declaram variantes conflitantes devolvem a escolha ao usuário quando isso muda o artefato.

### 3.3 Composição, publicação e resposta

- O compositor recebe os ativos verificados por ID e gera o arquivo e o recibo no mesmo passo. O recibo registra versão do contrato, ID de operação, hash dos bytes finais, dimensões do canvas, IDs e hashes dos ativos, status, posição, tamanho e máscara de cobertura após transformação. A validação confere IDs requeridos, itens extras, posições, desenho dentro do canvas sem cortes, células vazias e imagens idênticas quando se esperavam ativos distintos. Comparar pixels decodificados normalizados para pegar uma duplicata exata reencodada. Igualdade autorizada no contrato é válida. Similaridade perceptual pode acionar revisão, pois variações legítimas podem ser quase iguais.
- Vincular o recibo aos bytes finais imutáveis. O serviço publica o mesmo conteúdo que foi validado e grava `file_id`, hash e desfecho. Usar chave idempotente por operação e versão, registro privado intermediário e unicidade no vínculo de publicação. Se houver cancelamento, expiração, troca de bytes ou corrida entre versões, somente a versão vigente e validada pode ficar visível. Após falha entre persistir e responder, a retomada reutiliza o resultado publicado; rascunhos órfãos ficam para a limpeza temporária.
- Introduzir uma fronteira comum de publicação para o turno de composição. Integrar o `FileExecutor` em `core/files/executor.py`, `_publicar_imagens_soltas` e `_publish_sandbox_file_by_name` em `modules/desktop/ai_service.py`. A associação de operação vem do contexto do servidor, inclusive nas retomadas. Cobrir `file_offer`, marcador `file:<id>`, repasse de job/bot e escrita local enquanto saídas do resultado: verificar se o arquivo ofertado é o que foi validado para a operação. Uma troca de caminho, nome, tool ou marcador preserva a mesma decisão. Anexos independentes do pedido seguem identificados como anexos.
- `complete` exige cobertura integral, recibo válido e publicação do hash conferido. `partial` informa itens presentes e ausentes e oferece o arquivo somente quando a política do contrato permite parcial. Se a política exige todos os itens, reportar a lacuna e manter o rascunho privado até nova tentativa ou autorização de parcial. `blocked` cobre referência ou identidade irresolúvel, nenhum item útil, recibo inválido e falha de publicação. O relato distingue composição concluída de entrega concluída.
- Usar a mesma decisão para resposta, prévia e download. O servidor escreve o estado e as contagens diretamente do recibo, com os itens faltantes no parcial. O modelo pode complementar com contexto que esteja de acordo com o resultado. Reusar `StoredFile` para o binário, `FileLedger` para a linhagem e a infraestrutura de `core/entrega` para o desfecho. Manter contrato e recibo versionados em registro do servidor com vínculo pesquisável por operação, sessão e arquivo. O metadata da mensagem é uma projeção para exibição. Rascunhos e ativos temporários expiram pelos mecanismos de limpeza existentes; telemetria guarda IDs, contagens e motivos.

## 4. Fases e critérios de aceite

| Fase | Entrega | Evidência para concluir |
| --- | --- | --- |
| **F0 — Corpus e linha de base** | Montar fixtures sintéticas com as respostas relevantes do incidente e gabaritos de renderização e seleção. Instrumentar tempo e chamadas por etapa. Rodar a versão anterior no mesmo corpus, separando falha de roteamento, seleção, coleta e entrega. | Replay reproduz 1/3 anunciado como 3/3 e o erro de seleção fica demonstrável de forma independente. Linha de base pareada publicada. |
| **F1 — Contrato e retomada** | Usar o contexto do turno e o FileLedger para resolver referência. Persistir versão aprovada e recuperar após reload. Roteamento por capacidades e pela saída requerida, com cobertura de paráfrases e anexos. | “A imagem anterior” e “pode” usam a referência e a versão corretas. Revisão sem título preserva layout. Edições concorrentes e referência de outra sessão ou usuário têm o resultado esperado. |
| **F2 — Coleta e composição** | Executar coleta concorrente, validar vínculo e bytes, usar fallback local por item e emitir recibo com máscara e hash. Começar com PNG e adicionar formatos aceitos apenas com decodificação e teste. | Missing thumb, 429, fonte trocada, asset reencodado e posição fora do canvas produzem motivos precisos. Casos válidos funcionam no replay e na fixture de outra categoria. |
| **F3 — Publicação e conclusão** | Implementar fronteira comum e projeção de `complete`, `partial`, `blocked` no chat. Cobrir auto-publicação e retomada, de forma idempotente. | Zero publicação como completa sem recibo válido; hash publicado igual ao validado. Nenhum arquivo parcial estrito aparece por marcador, nome, oferta, retomada ou repasse. Upload e download comuns passam pela regressão. |
| **F4 — Medição e ativação** | Comparar a versão antiga e a nova em fixtures e no Neo Channel e desktop. Rodar modo sombra sem duplicar downloads nem publicação. Ativar por grupo após validar cobertura e observar erros e latência. | Matriz aprovada, IDs E2E registrados, contagem de desfechos e p50/p95 comparáveis. Rollback desativa a entrada de operações novas e preserva o desfecho e a validação das já aceitas. |

Alterações em `shared/ajustes.py` e `config/neo.toml` para prazos, concorrência, tentativas, limites de mídia e orçamento de busca. Flag de rollout pelo mecanismo existente de configuração. Valores iniciais para ensaio: concorrência 4, até 2 fontes por item e 30 s de orçamento total para coleta. Ajustar em F0/F4 conforme latência, cobertura e respeito a rate limits.

## 5. Regressões e metas

| Cenário | Resultado esperado |
| --- | --- |
| Replay do contrato de três escudos com dois HTTP 200 sem miniatura | Tentar fonte alternativa para os dois IDs. Se persistir, registrar 1/3. Com todos obrigatórios, nenhum arquivo público. Com parcial autorizado, arquivo e mensagem marcados como 1/3. |
| Seleção de todos os clubes da edição e países do incidente | Selecionar seis, registrar Suécia e Canadá com zero e preservar as opções visuais da referência. |
| Catálogo com miniatura válida da variante errada e duas fotos iguais reencodadas | Recusar pelo vínculo ou duplicidade, mantendo os ativos válidos dos outros itens. A mesma imagem pode ser usada duas vezes se o pedido exigir. |
| Marca antiga com arquivo de mesmo nome, duas versões visíveis e “pode” após reload | Resolver por ID e confirmação vigente. Perguntar quando houver ambiguidade real. Uma versão concorrente não pode substituir silenciosamente a aprovada. |
| PNG vazio, item cortado, hash trocado depois da validação, timeout, cancelamento e retomada | Concluir como parcial ou bloqueado conforme contrato. Bytes trocados nunca aparecem como entrega validada. Repetição da publicação completa devolve o mesmo ID. |
| Chat, marcador, nome, `file_offer`, job e bot filho | Todos observam o mesmo resultado para a operação de composição. Resultado sem contrato continua elegível pelo fluxo comum quando for uma entrega comum. |
| Imagem livre, imagem única, anexo do usuário, leitura e download de arquivo antigo | Preservar os fluxos existentes. Nenhum pedido desses exige um manifesto de composição pelo simples fato de entregar uma imagem. |

**Metas de liberação.** Zero falsos `complete` nos testes de classe, 100% de cobertura em cada `complete` e zero religações entre usuários ou operações. Zero consultas amplas ao histórico quando a referência é inequívoca. Zero chamadas repetidas para a mesma fonte e consulta no mesmo estado. Na comparação pareada de composições de três a seis itens, buscar pelo menos **50% menos chamadas de ferramenta** e **40% menos tempo mediano do pedido à entrega**, sem perda de cobertura ou piora do p95. Reportar p50/p95 de casos normais e com falhas separadamente. Os percentuais são metas propostas, com amostra, ambiente e tolerância registrados em F0.

Medir por operação: tempo de resolução, coleta, composição e publicação, fonte alternativa por item, cobertura, ausência por causa, número de buscas e recalls, caminho de publicação, desfecho e hash validado. Separar erro de seleção de erro de renderização. Sem persistir respostas HTTP completas, imagens intermediárias privadas ou texto da conversa no diário.

### Roteiro manual depois de F3

1. Abrir uma conversa no Neo Channel e enviar os dois prompts abaixo em turnos separados. Aguardar o PNG de bandeiras antes de enviar o segundo.
2. Conferir os seis escudos corretos no PNG e ausência de título. Para os dois países sem participantes, conferir a explicação no texto. Baixar e abrir o arquivo para verificar que corresponde à imagem no chat.
3. Repetir o cenário de falha com as fixtures de F0. Abrir o diário da execução e confrontar contrato, recibo, cobertura e arquivo. Conferir a variante equivalente no desktop e executar o cenário de catálogo.

```text
Monte uma imagem sem título com bandeiras do Japão, Brasil, Suécia, Canadá e África do Sul, lado a lado.
```

```text
Agora faça no mesmo estilo, sem título, com os escudos de todos os clubes desses países no Mundial de Clubes da FIFA de 2025.
```

```text
Monte uma grade sem título com uma foto de cada variante dos três produtos do catálogo anexado. Use a foto correspondente a cada variante.
```

**Fora deste plano** · Refazer a imagem antiga como correção isolada, migrar retroativamente os PNGs do catálogo e generalizar o compositor para áudio ou vídeo. A primeira implementação começa pelo replay e pelo contrato de referência; a ativação depende do teste de publicação e da medição comparativa.
