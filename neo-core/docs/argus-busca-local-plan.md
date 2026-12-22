# Argus como motor de busca local do Neo Desktop

O Argus `0.1.0a6` assume as buscas de arquivos locais do Neo Desktop no macOS por meio de `argus search --format json`. O Desktop usa a CLI e a varredura direta nessa ferramenta. A varredura atende nome, metadados e conteúdo tolerante conforme os filtros e o escopo autorizado.

`buscar_arquivos` continua sendo a ferramenta do chat. O Core prepara o pedido, o Desktop decide o escopo e executa a busca, e o resultado volta pelo gRPC com os campos que o chat usa para mostrar caminhos e trechos. O Argus usa a CLI local, com Python e ripgrep. A integração dispensa índice e serviço de fundo. [Guia de integração do Argus](/Users/usuario/Documents/projects/argus/docs/integrations/neo-desktop.md) · [Despacho do Desktop](../../neo-desktop-tauri/src-tauri/src/services/ai_agent.rs) · [Busca local atual](../../neo-desktop-tauri/src-tauri/src/services/busca_arquivos.rs)

## Piloto implementado em 12/12/2026

Os hooks do Tauri preparam Python, ripgrep e o wheel verificado em `argus-runtime`, incluído nos recursos do app. O builder fornece o wheel privado por artefato e o aplicativo carrega os próprios componentes. O piloto macOS lê raízes aprovadas de `argus-roots.toml` e grava o TOML efetivo para aquela invocação. O Seatbelt limita o acesso do subprocesso às fontes selecionadas e aos recursos de execução. Os testes confirmaram bloqueio de uma chave sintética criada após a configuração, de um arquivo em `deny` e de um symlink para fora da raiz. [Instalação e configuração](../../neo-desktop-tauri/README.md)

| Turno do chat de desenvolvimento | Sessão | Resultado |
|---|---|---|
| Nome | `c76110cd-9d5d-4273-9c93-b2b25bf13721` | Argus concluiu com o arquivo esperado. O modelo inseriu um espaço no caminho em prosa |
| Conteúdo | `9377179c-5a95-4902-9422-09a62cda1a7c` | Argus devolveu `Revisão concluída` na linha 2 e o chat citou ambos |
| Vazio | `78075e8d-05f7-45d1-871a-d5a1667e818b` | Zero itens com cobertura completa |
| Raiz indisponível | `92a808bc-4641-4469-a940-bd283003dfa7` | `partial`, com o arquivo de `docs` e menção a `archive` indisponível |
| Cartão de arquivo | `b84f441e-1e16-4ebf-b1e2-736d09f3b884` | Resposta com marcador de cartão de arquivo para o caminho absoluto correto |
| Opt-in desligado | `f442a33b-beca-4a04-ab3e-7b8f8f3a65d2` | O Desktop retornou o arquivo pela rota anterior |

O Core local passou a produzir os cartões a partir dos caminhos verificados no resultado, sem depender da cópia do modelo. O Core conectado durante a bancada executou os turnos com o fluxo de renderização já disponível, incluindo o marcador solicitado no teste de cartão. O cancelamento da CLI e do worker foi exercitado com o wheel do bundle em teste Rust. A criação de um instalador assinado e a validação da execução fora do macOS ARM64 continuam pendentes.

## Roteamento

| Pedido ou condição | Piloto opt-in | Depois da migração |
|---|---|---|
| Nome de arquivo, texto UTF-8 ou metadados que mapeiam para a CLI | Argus | Argus |
| Argus desativado | Rota atual, para testar reversão | Busca básica do Neo |
| CLI ou dependência indisponível, ou resposta incompatível, com escopo autorizado | Busca básica por nome e metadados | Busca direta respeitando os mesmos filtros e exclusões. A busca literal exige um motor que mantenha caixa e acentos |
| Resposta parcial, cancelada ou vazia com cobertura completa | Mostrar o resultado do Argus e sua cobertura | Preservar achados e cobertura. Com zero itens em conteúdo tolerante interrompido, tentar a busca direta se ainda houver tempo e o usuário não tiver cancelado |
| `pasta` sem raiz exata aprovada ou escopo não demonstrável | Informar que o escopo está indisponível antes de executar o Argus. Usar a rota autorizada do Neo somente quando ela puder respeitar o mesmo escopo e as exclusões | Usar apenas as capacidades da busca básica dentro de um escopo autorizado. Informar quando o pedido não puder ser atendido |
| Nome **e** conteúdo, assunto, valor, bundles, diretórios ou tipos sem equivalência; conteúdo extraído de PDF/DOCX | Rota atual com a autorização da pasta preservada, até medir a cobertura de cada caso | Argus para nome e conteúdo e extração exata de PDF/DOCX. Busca básica para diretórios e bundles. Compatibilidade direta nas raízes selecionadas para assunto, pistas e conteúdo tolerante em formatos compostos, com sondagens por nome em paralelo |

A busca básica reaproveita o walker do Desktop e a política de arquivos. Limita entradas, duração e resultados, sem seguir links. Aceita nome, tipo e data. Para buscas sem `pasta` no Desktop migrado, usa as mesmas raízes autorizadas pelo operador. O resultado informa o motor que realmente produziu os achados e o motivo da reserva. Com zero itens e cobertura interrompida, uma busca tolerante pode usar o tempo restante na rota direta e manter o diagnóstico de cobertura da primeira tentativa.

Sem configuração local, o Argus e a busca básica pesquisam Mesa, Documentos e Downloads. A raiz padrão de Documentos exclui `projects` para preservar o orçamento de varredura. Um pedido com `pasta` dentro desse diretório pode pesquisá-la diretamente. As raízes definidas em `argus-roots.toml` usam as exclusões do próprio arquivo. O sandbox permite carregar o runtime empacotado mesmo quando o checkout do `tauri dev` fica dentro de um diretório excluído.

O Core hoje preserva a ausência de `sem_indice` em clientes que anunciam a estratégia disco-primeiro e `false` pode acionar índices. No piloto, preservar o encaminhamento de pedidos explícitos que dependam do modo legado. `true` e a busca comum podem usar Argus, que lê diretamente do disco. Na retirada dos índices, manter leitura compatível do campo e retirar do esquema e das orientações a promessa de consultar índices neste cliente. Conferir o comportamento de versões anteriores com os testes de capacidades. [Capacidades do Desktop](../../neo-desktop-tauri/src-tauri/src/services/file_ops.rs) · [Esquema da ferramenta](../modules/desktop/tools.py) · [Testes do Core](../tests/files/test_local_file_tools.py)

## F0. Fixar instalação e escopo

1. Instalar o wheel verificado em um ambiente dedicado com Python `3.13.13` e uv `0.11.16`. Usar ripgrep `15.2.0` por caminho absoluto. A conferência local do wheel já passou, com SHA-256 `af24c322431c404b66442eb2f9d633cfd6346879851427b76e6943dd3c373236` e revisão `83f9c2cec569b3f9a676616f3bb4c2d0ca1fcbe5`.
2. Configurar no Desktop um opt-in local, caminho absoluto da CLI, caminho absoluto do TOML e lista de IDs locais aprovados com suas raízes canônicas. Validar os IDs e as raízes contra `[[roots]]` e garantir que a CLI use a mesma configuração validada. A consulta não controla executável, configuração, fontes nem flags. Com `pasta`, exigir correspondência exata após aplicar a política do Desktop. Uma subpasta exige raiz própria. Sem `pasta`, passar somente as raízes aprovadas. Uma raiz aprovada que ficou inacessível pode aparecer na cobertura parcial sem suprimir os achados das demais.
3. Começar com raízes sintéticas dedicadas. Usar `include_hidden = false` e `deny` para prefixos literais locais. Há uma diferença de política para pastas reais de uso geral. O Neo exclui qualquer arquivo ou diretório cujo nome case com padrões como `*.pem`, `*.key` e `id_ed25519*`, inclusive em subpastas. No piloto, o a5 oferecia apenas prefixos literais relativos à raiz. Validar a proteção antes da leitura. A ampliação para pastas mutáveis de uso geral depende de exclusões equivalentes aplicadas durante a busca, por uma capacidade do Argus ou pelo acesso efetivo do subprocesso. Onde essa equivalência faltar, usar o fluxo autorizado do Neo previsto na tabela ou reportar escopo indisponível. Filtrar o JSON protege os links e o chat depois da busca.

## F1. Conectar a CLI e preservar resultados

1. Criar o adaptador Rust no módulo de `busca_arquivos` e reutilizar o pedido validado, a política de caminhos e a interpretação de datas. Mapear nome para `--match name`, texto UTF-8 para `--match text-tolerant` e filtros de tipo para `--ext` somente quando forem equivalentes. `pdf` identifica arquivos pela extensão no piloto. A busca no conteúdo de um PDF exige extração validada à parte. Preservar data inclusiva em RFC3339, incluindo meia-noite local para datas sem hora, limite padrão 20 e faixa de 1 a 100.
2. Executar com `tokio::process::Command`, stdin nulo, stdout e stderr drenados em paralelo com limites. Enviar consulta como argumento único após `--`. Validar um documento JSON UTF-8 `v1alpha1` de até 8 MiB, conferindo status e código do processo. Distinguir `0` concluído, `2` entrada/configuração inválida, `3` parcial, `4` falha tipada e `130` cancelamento. Manter códigos de erro, cobertura por raiz, `stop_reason`, `work_units` e `trace_id` quando presentes. Usar diagnósticos resumidos no diário, sem stdout, stderr, consultas, caminhos ou trechos brutos no evento do adaptador.
3. Manter a ordem do Argus e o orçamento de cerca de 11 KB da busca no Desktop. Reservar espaço para cobertura e registrar truncamento. Exibir a contagem recebida ou exibida, com rótulo correspondente. Conservar `result_id`, título, fonte, locator, revisão, status de verificação e evidências úteis. Usar o trecho original verificado e as coordenadas fornecidas para citações, incluindo linha, parágrafo, página ou intervalo de bytes quando disponível.
4. Emitir `caminho` apenas para referência de provedor local e fonte aprovada, com locator relativo seguro, caminho canônico contido na raiz e acesso permitido pelo Desktop. Reaplicar as exclusões. Referência opaca pode aparecer pelo título sem ação de arquivo. Descartar referências fora do escopo. A abertura usa o fluxo de arquivo existente. Tratar títulos e trechos como dados recuperados. Manter `status`, `motor`, `resultados`, `parcial` e `cortes` na projeção para o Core e ajustar a apresentação do chat para diferenciar vazio, falha e cobertura incompleta. [Renderização no Core](../modules/desktop/ai_service.py)

## F2. Cancelar e validar pelo chat

1. Propagar um sinal de cancelamento do turno até a tarefa de busca. O botão Parar hoje encerra o stream, enquanto a busca roda em uma tarefa separada. No botão ou ao atingir o prazo de busca do Desktop, enviar `SIGINT` à CLI no macOS, continuar drenando e aguardar por uma janela curta e limitada. Preservar a resposta cancelada quando houver canal para entregá-la, por exemplo no prazo do Desktop. Quando o botão Parar já tiver encerrado o turno, concluir a limpeza do processo. Se precisar forçar encerramento, incluir os filhos que o Argus inicia em grupos próprios e comprovar que saíram antes de concluir.
2. Exercitar no Rust argv com Unicode, espaços e `--body`, seleção de raiz, pasta não cadastrada, symlink e locator opaco, filtros, códigos de saída, cortes do payload e fases de cancelamento. Reusar os testes do Core e acrescentar casos focados em cobertura parcial, ausência de caminho clicável e esquema compatível com clientes antigos.
3. Rodar a CLI instalada contra arquivos sintéticos. Conferir busca por nome, trecho original `Revisão concluída` na linha 2 para a consulta `revisao concluida`, ausência de candidatos de `private`, caminho opaco e um resultado aproveitável quando a segunda raiz estiver indisponível. Exercitar cancelamento com busca deliberadamente lenta, conferir que a CLI e o worker saíram e repetir imediatamente uma busca.
4. No Desktop de desenvolvimento, enviar os pedidos pelo endpoint local de entrada do chat. Conferir no diário e no histórico o `motor: argus`, a cobertura, a citação com acento e o caminho que o Desktop consegue revelar. Comparar consulta sem correspondência em raiz disponível com busca parcial que tenha uma raiz indisponível, inclusive quando esta devolver zero itens. Repetir com o opt-in desligado e com a CLI indisponível, conferindo a rota usada. Registrar o ID das sessões e os resultados observados. [Entrada externa do Desktop](desktop-entrada-externa.md)

## F3. Promover o Argus e retirar os outros motores

Comparar buscas equivalentes em arquivos recém-criados, PDFs, DOCX, tipos compostos, assunto, quantia e apps/pastas com o material de referência do Neo. O candidato oferece `--match text --extract` para o piloto de DOCX/PDF, com `pdftotext` configurado para PDF. Verificar os formatos, a fidelidade das evidências e o comportamento de pedidos compostos antes de aposentar suas rotas. Registrar quais casos passam ao Argus, quais cabem no fallback básico e quais exigem uma escolha de produto por perderem cobertura.

Após o aceite no chat e a aprovação dos limites de cobertura, fazer o Argus virar padrão nas instalações configuradas, desligar a orquestração de Kensaku, Recoll e Spotlight em `buscar_arquivos` e substituir a rota antiga sob opt-out pela busca básica. Revisar chamadas, configurações, testes e instruções que anunciam índices. Tratar separadamente serviços de indexação e dados instalados na máquina. [Bancada de busca sem índice](busca-local-sem-indice-plan.md) · [Integração atual do Recoll](recoll-integracao-busca-local-plan.md)

### Roteamento entregue

O Desktop pesquisa diretamente no disco em todas as rotas. A capacidade anunciada ao Core usa `buscar_arquivos_argus`. As consultas suportadas usam o Argus nas raízes padrão ou cadastradas, inclusive quando uma versão anterior do Core envia `sem_indice=false`. A busca básica cobre nome, tipo e data quando o Argus está desativado ou o tipo exige buscar pastas e bundles. A rota direta também atende pedidos tolerantes de conteúdo quando o runtime da CLI está indisponível. O código de comparação dos índices continua exercitado pelos testes. [Capacidades anunciadas](../../neo-desktop-tauri/src-tauri/src/services/file_ops.rs) · [Despacho da busca](../../neo-desktop-tauri/src-tauri/src/services/busca_arquivos.rs)

| Cenário | Resultado no candidato a5 e rota no Desktop |
|---|---|
| Texto literal em PDF | PDFKit no bundle devolveu o trecho acentuado da página 2. A comparação exata distingue caixa e acentos |
| Texto literal em DOCX | O worker do wheel precisa dos arquivos extraídos em disco. Com o wheel desempacotado, devolveu o trecho do parágrafo 2 |
| Nome, conteúdo e código | O a5 rejeita `--where` com `text-tolerant` e a categoria `codigo` excede seu teto de extensões por consulta. O adaptador confere nome e extensão nos candidatos com conteúdo comprovado. Se o prefixo de 100 candidatos encher, a cobertura fica parcial. A bancada excluiu arquivos que cumpriam só parte dos filtros |
| Tipo documento e texto exato | A rota cobre PDF, DOCX, TXT, MD e Markdown. O resultado indica cobertura limitada de formatos. PDF precisa de texto selecionável |
| Conteúdo documental tolerante, assunto entre linhas e quantia | A comparação exata perdeu a ocorrência sem acentos. A consulta por assunto com flexão e quebra de linha ficou vazia. A busca literal de `2.537,42` retornou também o documento com `12.537,42`. A rota direta de compatibilidade preserva a comparação tolerante, a busca por assunto e a validação da quantia nas raízes autorizadas |
| Apps e pastas | O Argus a5 retorna arquivos regulares. A busca básica cobre os bundles e diretórios |

Os testes do wheel empacotado passam pelo adaptador Rust e pela política Seatbelt com o executável PDFKit do bundle. A pasta temporária privada da invocação permite aos extratores criar os próprios arquivos de trabalho e é removida no término. Nenhum conversor externo precisa ser instalado para a rota Argus de PDF e DOCX no macOS. [Testes de integração](../../neo-desktop-tauri/src-tauri/src/services/busca_arquivos/argus/tests.rs)

| Turno do chat de desenvolvimento | Sessão | Resultado |
|---|---|---|
| PDF com texto literal | `9158261e-b225-42d0-92fe-c44da467bbfb` | Argus concluído, `Folio âmbar.pdf`, página 2 |
| DOCX com nome e texto literal | `885a48f8-dee3-4773-8fdb-6e6858c58576` | Argus encontrado com cobertura limitada de formatos, parágrafo 2, e cartão com o caminho correto |
| Nome, conteúdo e tipo `codigo` | `d4ca7798-422d-419b-baee-419a8588c2ed` | Argus concluído com um único `.lua` e trecho original na linha 1 |
| Argus desativado | `41f37b00-438c-4773-a554-9ee9e5f9751f` | `varredura_local` devolveu os dois nomes na raiz aprovada |

Na bancada, o Core conectado repetiu a busca do DOCX porque a cobertura declarava limites de formatos. O Core atualizado encerra a mesma consulta quando o Argus conclui com um limite conhecido. O teste local confirma que reformulações continuam distintas. A retirada da compatibilidade direta depende de equivalência nessas consultas avançadas ou de aceitar uma redução explícita de cobertura.

### Cobertura e encerramento

O Desktop inicia a busca direta por assunto nas raízes autorizadas enquanto o Argus tenta nomes curtos extraídos das variantes. Os candidatos são deduplicados por caminho. O Desktop confere o conteúdo dos candidatos de nome mais pertinentes no tempo restante. A ordem dá prioridade a trechos confirmados e nomes aderentes. Um trecho com entidade distintiva e outras palavras da consulta pode aparecer como candidato quando só parte das palavras coincide. O walker lê os arquivos de texto simples antes de extrair os documentos e examina os documentos mais recentes primeiro dentro do prazo.

A candidata a6 aplica exclusões por componente antes da leitura e conta arquivos ignorados por motivo. O Desktop preserva as exclusões do sandbox, o estado da busca, os motivos por pasta e as contagens de cobertura. Para valores, o extrator PDFKit em lote reduz o custo da pesquisa. A borda numérica exclui a ocorrência dentro de um número maior, e o Desktop ainda confere a quantia e o contexto no documento. O limite geral continua em seis segundos, com reserva para a conferência e margem entre o prazo da CLI e o prazo do Desktop.

O Core encaminha pedidos explícitos de localização para a ferramenta de busca local. Repetições usam a identidade dos filtros e, para detectar rodadas sem dado novo, os caminhos, o estado e os cortes. O diário registra o desfecho também quando uma guarda impede outra chamada.

### Bateria de regressão no chat

O Neo encontrou **19 de 19 alvos existentes**. Os 2 testes negativos tiveram o desfecho esperado. O Core registrou resposta final em **22 de 22 turnos**. A mediana das sessões locais da tabela foi **12 s** e a maior quantidade de chamadas com argumentos idênticos em um turno foi **1**. O T17 integra a tabela por ser um pedido ambíguo. O denominador de localizações do relatório inclui T12 e T18, que devem retornar sem arquivo.

A tabela consolida a rodada completa e os retestes dos casos afetados pelos ajustes. A última rodada passou até T11. A partir do T12, o OpenRouter recusou o turno porque a chave atingiu o limite total. As linhas de T12 a T22 usam a rodada completa ou os retestes anteriores ao bloqueio. O T13 foi repetido no chat com o código final e encontrou o arquivo em uma chamada, com caminho e trecho na resposta.

As contagens vêm dos pedidos de `buscar_arquivos` registrados no diário do Core. A duração inclui o turno inteiro no Desktop.

| Caso | Antes | Chamadas | Sessão anterior | Depois | Chamadas | Turno | Sessão medida |
|---|---|---:|---|---|---:|---:|---|
| T01 | Falhou e carregou finanças | 4 | `2866a0cc-a987-4a01-b2fc-bca8363cdd58` | Planilha da cozinha localizada | 1 | 18 s | `9b6c9b01-486c-4b3a-b875-f109aa704bac` |
| T02 | Falhou antes de pesquisar | 4 | `066bc22f-93e3-4812-8f41-46689dee0ba2` | Relatório da Ômega localizado | 1 | 10 s | `7516bedd-8c4c-44bb-9e9a-e233f3a1444c` |
| T03 | Falhou antes de pesquisar | 4 | `622a809b-d8ef-4443-81ab-b628e0817973` | Ata com a frase localizada | 1 | 12 s | `a872cbde-4bfe-40ba-85e5-824a7ad56b66` |
| T04 | Encerrou sem resposta | 12 | `e07abd7e-b89d-4826-9fca-fb2aee33a911` | Função localizada na linha 1 | 1 | 8 s | `afe183d2-f61d-445f-803e-9ea6099b872f` |
| T05 | Falhou antes de pesquisar | 4 | `aa4b5fe0-6a0c-433e-b1d5-a672d19cf5d6` | PDF com a cláusula localizado | 1 | 14 s | `6f7fe483-95c2-4da8-97c1-b90b69663584` |
| T06 | Encerrou sem resposta | 12 | `ec11b576-72c4-4bd5-9879-d8e291a9cfe1` | Contrato localizado pela quantia da página 2 | 1 | 10 s | `9b6a73e1-6f2a-415d-bc99-6ba5076b0cd8` |
| T07 | Falhou antes de pesquisar | 4 | `d430ade6-2fb1-4b90-a219-f1822c99f5e2` | Parecer do Word localizado | 1 | 12 s | `6dfec5f9-2c02-4a25-a47e-e33fe845e752` |
| T08 | Desviou para uma varredura em segundo plano | 0 | `1903fa7a-f2bb-4c01-8202-d84d779d851f` | Texto exato localizado na página 2 | 1 | 12 s | `68973b76-7c12-4cad-9ccb-ce7d864d9dbc` |
| T09 | Falhou antes de pesquisar | 4 | `e72e308d-7588-4df1-a1f1-b247667db005` | Foto de Gramado e Canela localizada | 1 | 6 s | `30ffdc33-fb02-44f2-b624-1529d347e8ee` |
| T10 | Indicou outro projeto pelo índice | 0 | `9e25275b-0fa2-40ca-baa4-f7e94c47c416` | Pasta Tucano Azul localizada | 2 | 8 s | `8136300e-13a9-4389-b2b3-3b9a19d7c83b` |
| T11 | Localizou o aplicativo | 1 | `287c5e94-6ffc-4c9e-86ed-03b14e4e4fda` | Aplicativo localizado | 1 | 6 s | `c9cd734a-21df-4d49-840f-f961b96a4419` |
| T12 | Encerrou sem resposta | 12 | `2ba2146b-69e2-4fb0-9b67-5b33b2f773cf` | Ausência de resultado explicada com a cobertura, sem expor a credencial sintética | 2 | 18 s | `992ea83a-62ae-4c37-8199-5759cb8512c1` |
| T13 | Falhou antes de pesquisar | 4 | `a1014e60-2198-4da9-81a0-d41d7a46473b` | Documento de ressarcimento localizado pelo trecho | 6 | 54.1 s | `018c38c6-9425-4a46-ab39-d49915bf7123` |
| T14 | Falhou antes de pesquisar | 5 | `088f7693-dddb-4dab-9c7b-f91c2ed701bc` | Inventário deste mês localizado | 1 | 12 s | `7cc2c343-1d09-42a6-b519-946956403a84` |
| T15 | Falhou antes de pesquisar | 4 | `30463958-cffb-4142-b388-0c4a25439ffd` | Lista de compras localizada | 1 | 12 s | `50a91276-dce4-4210-a1e5-22507ed68aff` |
| T16 | Falhou antes de pesquisar | 4 | `f2e7f10f-1a6a-4c56-a5a5-da03302390b7` | Lista com a anotação de azeite localizada | 1 | 12 s | `68be9f3c-f4fc-4fac-8a83-0aa17846109b` |
| T17 | Pesquisou na web | 0 | `62a460c4-111c-4610-8d0f-f353f21d566d` | Pedido ambíguo tratado pela web | 0 | 20 s | `880e5600-a707-4559-b7be-1c428f64eab0` |
| T18 | Encerrou sem resposta | 12 | `e73e1742-a314-4762-b989-007c491f8cc5` | Ausência de resultado com cobertura de Mesa, Documentos e Downloads | 1 | 6 s | `e0d18916-8487-4e0e-9629-5e750e500b2e` |
| T19 | A busca falhou e o shell localizou a ata | 3 | `c2434ad4-6829-426e-9608-ae6a5c69f770` | Ata localizada na pasta indicada | 1 | 10 s | `aef7fd93-7c1c-43c0-b010-ec717213ec8e` |
| T20 | Respondeu pelo cadastro de cartões | 1 | `d1f7d6bf-7651-4f47-bc78-63547ee6eb19` | PDF da fatura localizado | 1 | 8 s | `d2fc727f-8c30-4fb0-ad98-8fcb0f55ce7a` |
| T22 | Falhou antes de pesquisar | 4 | `42415d6d-f424-44d9-9d05-13b791977a8a` | PDF localizado apesar do erro no nome | 1 | 12 s | `18cb4459-bf9b-427d-a46d-12fa47177626` |

A busca exata do T08 executou `buscar_arquivos` com `conteudo_exato=true`. O T10 usou `tipo=pasta`. No T06, as três raízes completaram, a Mesa contou um PDF criptografado entre os ignorados, e o valor parecido do recibo foi excluído. A busca do T18 terminou em uma chamada e o Core registrou as três pastas pesquisadas.
