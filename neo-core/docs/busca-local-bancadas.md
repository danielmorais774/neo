# Busca local: bancadas e sessões de teste

Registro das medições que sustentam a F2 do [plano de terminal e busca local](terminal-e-busca-local-plan.md). O plano guarda as decisões e os critérios; aqui ficam os pilotos, as tabelas e os IDs de sessão. As pastas e os índices de teste foram removidos ao fim de cada bancada.

## F2a. Varredura e busca híbrida no Neo Desktop (07/12)

No Mac, a bancada fora do Spotlight passou em quatro cenários no Neo Desktop: por nome (`32fc8e16-8d32-4234-8114-fede62b868c1`), por texto de PDF (`46ddcb0b-d847-446d-9268-06861ace8295`), por texto de DOCX (`42af8b61-0d8e-496c-97ac-ab99970922c2`) e varredura automática após busca no índice sem resultado (`2e489626-5a8f-47bd-96f8-abcf78568305`). Cada sessão usou um despacho de `buscar_arquivos`, retornou um arquivo e teve zero shell ou upload. A pasta de teste permaneceu fora do índice.

Com a varredura como padrão, os pedidos comuns por nome (`377b9c38-2b30-40d7-9002-19c58059c83b`), texto de PDF (`1a4fa5d6-066c-4da3-9b6f-ca52cc2f0507`) e texto de DOCX (`d783637d-9f55-4558-add6-3dea129e9330`) executaram uma chamada cada, sem indicar o motor na mensagem. A busca por nome desde a pasta pessoal (`f560dfb7-d821-4753-9296-bfe888c991ea`) encontrou três caminhos em Downloads e atingiu o teto de entradas da varredura.

Na busca híbrida, o Neo Desktop retornou pelo disco na sessão `a3e7081f-93f3-40f2-9d1c-14abd051a812`. Na sessão `baa5a9a9-5d2c-4087-b5f4-0c0b5f572ac3`, a varredura ficou vazia por causa do `.gitignore` da bancada e o Spotlight retornou o arquivo esperado. Ambas usaram um despacho, sem shell ou upload.

## F2b. Piloto isolado do Kensaku (07/12)

Foram 17 consultas com respostas esperadas definidas antes da execução. A pasta tinha um PDF real e 11 arquivos sintéticos, incluindo duas imagens com texto. A comparação chamou cada CLI diretamente. No Kensaku 1.0.20, o modelo local Potion Base 8M e o OCR estavam ativos.

| Acertos entre os 5 primeiros | Spotlight | Kensaku |
|---|---:|---:|
| Nome | 5/5 | 1/5 |
| Conteúdo | 5/5 | 5/5 |
| Significado em português | 0/5 | 1/5 |
| OCR | 0/2 | 2/2 |

Com filtro `name:` por termo e acentos removidos na consulta, o Kensaku subiu para 5/5 em nome. A mediana nas consultas da tabela foi de 672 ms no Spotlight e 30 ms no Kensaku, incluindo o início do processo. O Kensaku ocupou cerca de 438 KiB de índice e 36 MiB de modelos, com cerca de 489 MiB de RSS após 81 segundos e pico observado de 571 MiB. O isolamento impediu o monitoramento da pasta, então o piloto mediu só o índice inicial.

O ganho observado foi de um acerto por significado e dois por OCR. A adoção segue pendente da régua completa e de uma medição de recursos em uso contínuo. A execução temporária foi encerrada e a pasta de teste e os índices foram removidos.

## F2b. Reformulação de consultas em português (07/12)

O Potion Base 8M usado pelo Kensaku 1.0.20 deriva de um modelo em inglês. Um teste isolado comparou a consulta original com duas reformulações em português, preparadas antes da execução. O índice tinha 18 textos sintéticos. Oito consultas descreviam um documento por significado e outras três pediam documentos ausentes.

| Variante | Primeiro resultado | Entre os 5 primeiros |
|---|---:|---:|
| Consulta original | 2/8 | 2/8 |
| Primeira reformulação | 8/8 | 8/8 |
| Original e duas reformulações, combinadas por posição | 7/8 | 8/8 |

As três abordagens devolveram sugestões irrelevantes nas três consultas sem documento correspondente. Todas essas sugestões vieram da busca semântica. A mediana da CLI foi de 29 ms para uma consulta e 35 ms para três em paralelo nesse índice, sem incluir geração de termos. A bancada usou reformulações preparadas para testar o efeito, e o Neo Core ainda precisa ser medido gerando suas próprias variantes.

## F2b. Integração de teste no Neo Desktop (07/12)

No teste pelo Neo Desktop, a sessão `002d007d-faea-49f8-a269-2c8ebb8fd8bf` recuperou o único documento compatível em duas consultas num só despacho. A sessão `2d9cfcf5-e00c-4a33-ac80-b11f70bfb755` terminou sem confirmação após três consultas num só despacho. Ambas usaram o Spotlight, com variantes do próprio cérebro, zero shell e zero upload. O teste direto do desktop com a CLI do Kensaku 1.0.20 confirmou os filtros de pasta, tipo e data, o resultado por trecho e a ausência de evidência no caso negativo. O índice e a pasta de teste foram removidos.

O teste híbrido do desktop com a CLI 1.0.20 usou duas raízes sintéticas. Dentro de uma raiz, o Kensaku retornou o arquivo pelo índice. No escopo com raízes indexadas e uma pasta avulsa, a união das buscas devolveu três caminhos únicos. Com `sem_indice=true`, a mesma pasta foi buscada somente pela varredura. O índice temporário foi removido.

## Espaço em disco do Kensaku

O índice fica gravado localmente. Inclui metadados e unidades semânticas no SQLite, além de texto extraído e estruturas de consulta no índice Tantivy. Modelos de embeddings, pacotes de OCR e miniaturas ocupam espaço à parte. No macOS, o diretório padrão é `~/Library/Application Support/kensaku/`. [Estrutura em disco do Kensaku 1.0.20](https://github.com/yjid/kensaku/blob/v1.0.20/docs/ARCHITECTURE.md#2-on-disk-layout)

Na bancada da F2b, com 12 arquivos, o contador do índice ficou em cerca de **438 KiB**, além de **36 MiB** dos modelos de semântica e OCR. O tamanho real depende do volume de texto extraído e das opções ativadas. No piloto, registrar espaço livre antes, pico durante a indexação e tamanho em disco ao final. Medir separadamente o índice, modelos, OCR e miniaturas antes de expandir o escopo.
