# Busca local do Neo com prioridade ao disco

## Decisão e estado em 10/12/2026

O arquivo recém-criado deve ser recuperável antes do próximo ciclo de indexação. O caminho automático começa no disco. Uma pasta coberta por Recoll ou Kensaku continua podendo receber arquivos que o índice ainda desconhece. O contrato mantém tanto a busca estritamente sem índice quanto a busca híbrida explícita.

A primeira etapa está implementada no Core e no Desktop. A tabela de fases distingue as mudanças entregues dos experimentos que ainda precisam de medição. O alvo validado é o macOS. A capacidade de busca só é anunciada pelo cliente nessa plataforma.

## Diagnóstico da base

| Camada | Funcionamento observado na árvore de desenvolvimento | Decisão |
|---|---|---|
| Entrada | No chat, o modelo escolhe a ferramenta, converte o pedido em filtros e pode propor até duas reformulações. O Core verifica capacidades do cliente, prepara pistas, limita resultados, evita repetição e despacha via gRPC. O Desktop chama `busca_arquivos::run`. | Preservar a ferramenta e o transporte. O motor já recebe um pedido estruturado. Um pedido direto à ferramenta roda sem LLM. Eliminar o uso do modelo para interpretar o chat é um trabalho distinto. |
| Plano e escopo | `Pedido` e `Busca` representam nome, tipo, conteúdo, assunto, variantes, pasta, data e quantia. `Escopo` e `file_ops` conferem caminhos, acessos e alvos canônicos. Não há filtro estruturado de tamanho nem de intervalo de datas. | Evoluir esses tipos em Rust. Manter o escopo explícito em todas as etapas. |
| Busca direta | `ignore::WalkBuilder` percorre diretórios. `grep-regex` e `grep-searcher` procuram literais. No Mac, documentos passam por Poppler, `textutil` ou `mdimport -t`. O último extrai um arquivo pontualmente. O lote comporta quatro documentos. | Reutilizar o walker, os limites e os extratores. Avaliar novos motores por ganho de cobertura em formatos específicos. |
| Índices | Os adaptadores verificam caminhos configurados e raízes. O Recoll registra saúde do índice. Antes desta etapa, um índice com cobertura declarada e um candidato aceito podia suprimir a leitura do disco. Índices com cobertura parcial podiam executar junto com o disco. Spotlight já era o último recurso. | Priorizar a leitura direta no automático. Preservar a execução paralela entre os índices no complemento e no modo híbrido. |
| Evidência e ordem | O caminho canônico identifica o arquivo. `origem` identifica a fonte do trecho aceito. Pistas de valor, assunto e literal podem ter evidências separadas. A união conserva um trecho preferido. A ordem usava nome, profundidade, data e caminho. | Manter filtros obrigatórios e acrescentar sinais verificáveis. Para fusão futura, guardar posições por motor antes de deduplicar. |
| Custo | A consulta original e a primeira variante de assunto podem gerar dois percursos simultâneos. Uma terceira pode repetir a extração. A cache por pedido de candidatos de índice atende até quatro arquivos e não alcança todos os lotes da varredura. | Agrupar variantes na próxima etapa. Medir arquivos abertos, extrações e uso de disco por pedido. |
| Limites | Há prazo global de 6 s, até 20 mil entradas por percurso, até 2 MiB de texto direto, até 32 MiB por documento para extração e orçamento de saída. A varredura roda em `spawn_blocking`. Os subprocessos dos extratores têm timeout. | Distinguir limites por percurso dos limites por pedido. Validar cancelamento pelo usuário, inclusive processos descendentes, antes de habilitar extratores adicionais. |

Os pontos de entrada da implementação são [o despacho do Core](../modules/desktop/ai_service.py), [as capacidades do cliente](../../neo-desktop-tauri/src-tauri/src/services/file_ops.rs) e [o motor Rust](../../neo-desktop-tauri/src-tauri/src/services/busca_arquivos.rs). O projeto já mediu consultas por nome, conteúdo, OCR e reformulação. As medições anteriores continuam relevantes para comparar estratégias. [Bancadas anteriores](busca-local-bancadas.md) e [integração do Recoll](recoll-integracao-busca-local-plan.md).

## Fluxo entregue e compatibilidade

1. Um Desktop atualizado anuncia `buscar_arquivos_disco_primeiro`. Nesse cliente, o Core preserva a ausência de `sem_indice`. Clientes anteriores seguem a negociação de capacidades que já usavam. Um Core antigo e um Desktop novo continuam aceitando o modo híbrido enviado pelo Core antigo.
2. Com o campo ausente, o executor procura primeiro no disco. Quando há Recoll ou Kensaku elegível, a tentativa direta recebe metade do tempo restante da etapa principal. Um resultado direto com itens e sem cortes encerra essa etapa. Uma busca vazia, cortada ou indisponível abre o complemento dos índices. O executor reaproveita a tentativa direta na união. As variantes de assunto ainda têm tentativas próprias.
3. `sem_indice=true` reserva a busca inteira para o disco. `false` seleciona a estratégia híbrida anterior. O Spotlight continua disponível como último recurso nos modos que permitem índices. Uma consulta bem-sucedida ao Spotlight preserva os sinais de prazo ou teto atingidos no disco.
4. A busca por assunto em texto local e em texto extraído reconhece acentos, flexões regulares já suportadas e palavras em outra ordem. Exige todas as âncoras dentro de uma janela de até 200 caracteres, mesmo entre linhas. A busca literal continua disponível para símbolos, código e frases. O nome completo e o nome exato sem extensão precedem correspondências de prefixo. O pré-filtro de nome evita canonicalizar entradas irrelevantes e continua percorrendo seus subdiretórios.
5. Cada tentativa direta registra motor, duração, contagens e cortes no formato existente. `tentativas` mostra quem foi consultado. `origem` informa de onde veio o trecho. O resultado passa pelos mesmos limites antes de voltar ao chat.

## Bancada de referência

Rodar em `neo-desktop-tauri/src-tauri` com `cargo test --lib bancada_de_busca_sem_indice -- --ignored --nocapture`. O teste usa a entrada pública `run`, arquivos sintéticos recém-gravados e `sem_indice=true`. São cem distratores e três alvos, cinco consultas e dez repetições por consulta, na mesma máquina em perfil de desenvolvimento.

| Cenário | Base anterior | Primeira etapa |
|---|---|---|
| Nome exato com acento diferente | Alvo em primeiro | Alvo em primeiro |
| Identificador literal com símbolos | Alvo em primeiro | Alvo em primeiro |
| Assunto com acento diferente, outra ordem e quebra de linha | Vazio | Alvo em primeiro |
| Assunto com flexões de número | Vazio | Alvo em primeiro |
| Consulta ausente com uma âncora em comum | Vazio | Vazio |
| Mediana das 50 chamadas | 10,81 ms | 6,74 ms |
| P95 das 50 chamadas | 14,36 ms | 9,31 ms |

São cinco casos distintos. As repetições medem latência com cache do sistema e uma única sessão de bancada por versão. A amostra não estima a precisão no disco inteiro, nem o custo do chat, PDF, OCR ou busca federada. O teste de integração com CLI simulada cobre separadamente pasta indexada, arquivo recém-criado, complemento após vazio e quantidade de varreduras.

### Verificação pelo chat do Desktop

Em 10/12, duas conversas novas pesquisaram uma pasta temporária em Documentos. O pedido não especificou motor. Os diários do Core registraram os seguintes retornos do Desktop.

| Sessão | Pedido | Evidência observada |
|---|---|---|
| `ec98c46d-71db-481a-9a36-b3d74e29271c` | Frase literal em PDF recém-criado | `caderno-azul.pdf`, com a frase pedida. Um candidato verificado pela varredura em 40 ms, sem cortes. |
| `5e53a572-cf66-4f17-bc2d-04bb3aa69e59` | Assunto em DOCX, com um distrator que mencionava viagens | O retorno por significado trouxe `caderno-verde.docx` e o trecho sobre viagens, despesas e reembolso. A resposta do chat citou arquivo e trecho. A original e a primeira variante abriram os mesmos três candidatos em passadas de 92 e 91 ms. |

Essa duplicação observada dá à fase 2 uma medida direta de trabalho evitável. Os tempos da tabela são das tentativas do motor. A suíte Rust do Desktop passou com 260 testes e 26 ignorados, e os 49 testes Python das ferramentas locais passaram. A bancada ignorada foi executada à parte.

## Reconstrução incremental

| Fase | Mudança e contrato | Critério para avançar |
|---|---|---|
| 1. Disco e evidência | Entregues a negociação compatível, a prioridade do disco, o trecho por âncoras e a ordem por nome. | Recuperar os quatro alvos da bancada no topo, preservar o negativo e manter a busca estrita livre de chamadas aos índices. |
| 2. Um percurso por pedido | Compilar a consulta original e as variantes em um único plano. Ler cada arquivo elegível uma vez, verificar pistas agrupadas e manter proveniência por consulta. Aplicar orçamento conjunto de entradas e extrações. Se precisar de cache, chave por caminho canônico, tamanho e modificação, com teto de bytes e duração de um pedido. | Em PDF, DOCX e texto, a segunda variante encontra o alvo com uma única extração do arquivo inalterado. Arquivo alterado requer nova leitura. Comparar p95, pico de memória e documentos abertos no mesmo corpus. |
| 3. Adaptadores por capacidade | Introduzir descrição de motor com nome, versão verificada, formatos efetivos, filtros, saúde, escopo do índice, política de cache e cancelamento. Despachar candidatos autorizados, limitar paralelismo e saída e recolher tentativas no prazo global. Priorizar `rga` onde os extratores atuais falham. Comparar `fd` com o walker. | Ganhar pelo menos um formato ou reduzir custo medido. Ausência da CLI, falta de conversor, arquivo compactado grande, lentidão e erro parcial preservam os demais resultados. Zero leitura fora do escopo. |
| 4. Ranking e fusão | Preservar para cada caminho as evidências distintas, a posição e o score nativo por motor. Para listas sem ranking, ordenar por frase, nome, cobertura e proximidade. Testar BM25 sobre candidatos se houver benefício. Ensaiar RRF ponderado com `k=60`, uma contribuição por motor por caminho, e usar a ordem direta quando houver uma única lista. | Melhorar MRR ou NDCG@5 num conjunto rotulado reservado, manter recall@5 dos arquivos recentes, zero promoção de pista refutada e ordem estável ao inverter a chegada dos motores. |
| 5. Escalonamento e chat | Distinguir falta de evidência, escopo parcial, extração falha e limite de exibição. Refinar deterministicamente. Acrescentar reformulação semântica ou exploração seletiva apenas após essas etapas, com tetos de tempo, iterações e tokens. | Diário justifica a ampliação, identifica o motor de cada evidência e mostra nenhum chamado adicional de modelo pelo motor nos casos determinísticos. A ampliação respeita a pasta indicada no pedido. |

### Motores e dependências

Nesta máquina, `rg` 15.2.0 e `pdftotext` 26.12.0 responderam no PATH. `fd`, `fdfind` e `rga` não foram encontrados nesse PATH. O executável do Recoll está no bundle do aplicativo. A integração do Kensaku localiza a CLI por configuração. A disponibilidade no shell e a disponibilidade para o processo Desktop podem diferir.

O primeiro incremento usa as dependências já presentes. O trabalho para `fd` é comparar nome, tipo e metadados com o walker sob as mesmas regras de arquivos ocultos e ignorados. Para `rga`, conferir a versão, os adaptadores habilitados e seus conversores, e executar o piloto com cache de extração controlado. Arquivos internos de contêiner precisam de limites de expansão e identidade distinta do caminho físico. [Documentação do fd](https://github.com/sharkdp/fd) e [adaptadores e cache do ripgrep-all](https://github.com/phiresky/ripgrep-all).

O Core já possui RRF e MMR para sessões e mensagens. A deduplicação por lista e a fórmula podem fornecer casos de referência para Rust. Os identificadores de memória, o decaimento temporal e os embeddings desse subsistema têm outra semântica. MMR será um experimento para exploração temática. Um pedido por um arquivo exato usa relevância como critério primário. [RRF de mensagens](../core/memory/rota_indice.py) e [busca híbrida de memória](../core/memory/hybrid_search.py).

### Medições para o pré-alpha

Construir um corpus congelado com nomes parecidos, erros de digitação, termos em português e inglês, identificadores com pontuação, PDF com camada de texto, PDF digitalizado, DOCX, diretórios fora do índice, arquivos alterados e candidatos repetidos por diferentes motores. Rotular alvos e negativos antes de ajustar pesos. Separar medidas em disco frio e quente, modo estrito e automático, e busca em pasta delimitada e na pasta pessoal.

Registrar precisão e recall no top 5, MRR, NDCG@5, falso positivo em consultas ausentes, tempo até o primeiro candidato e tempo total p50/p95/p99. Medir CPU, memória, leituras, consultas por motor e chamadas adicionais de modelo. Repetir com índice desatualizado, timeout, links simbólicos e arquivo sem permissão. Verificar no diário do chat que um trecho recuperado continua tratado como dado, e que um resultado parcial chega como parcial. A habilitação de novas plataformas depende de testes dessas políticas no próprio sistema.
