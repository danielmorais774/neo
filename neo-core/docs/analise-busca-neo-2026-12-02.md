# Busca na web do Neo — implementação e latência

**Revisão de 02/12/2026 · `playlist-ext` · HEAD `6277858`**

O Neo tem quatro caminhos operacionais. O chat usa `web_search` e `web_fetch` para encontrar e ler. `web_pesquisa` aciona o GPT Researcher para sintetizar várias fontes em segundo plano. O recorte de notícias reaproveita o job, mas coleta, data e entrega no próprio `neo-core`. Os conectores consultam catálogos e fontes primárias diretamente quando o pedido é sobre licença, série oficial, código ou release.

Na régua histórica, o piloto do GPT Researcher entregou em **31,37 s em média**, ante **212,06 s** do Deep Research v2 quick nas rodadas válidas. O inline ficou em **12,22 s**, com outro nível de entrega: nenhuma fonte nos seis turnos de comparação ou síntese. A pesquisa curta integrada, com mais fontes e conferência, registrou **mediana de 77 s e pior caso de 115 s** na régua F5. A F5 cumpriu o limite de latência, mas o portão global foi de 2 de 4 pedidos aprovados, com mínimo de 3. Retestes posteriores melhoraram as fontes dos casos P1/P2. Ainda falta uma rodada completa para atestar o conjunto atual.

A revisão abrange o código commitado e as alterações locais na rota de item pontual. Ela usa os replays versionados, os registros de execução citados nos planos e no Zion, uma suíte local e uma reprodução isolada do runner. As medições de produção são históricas. Os diários brutos das rodadas mais recentes da F5 e dos E2E da F10 não estavam no checkout revisado.

## 1. Qual caminho atende cada pedido

| Pedido | Entrada | O que chega ao usuário |
| --- | --- | --- |
| Fato atual, link, foto, vídeo ou página conhecida | `web_search`, e `web_fetch` quando é necessário ler a página | Resposta no turno com fonte e data quando verificável |
| Comparação, panorama ou síntese com múltiplas evidências | `web_pesquisa` com `recorte=geral` | Aviso de enfileiramento e relatório posterior no chat e na aba Pesquisas |
| Notícias pesquisadas do dia em tema livre ou nos sites cadastrados | `web_pesquisa` com `recorte=noticias` | Até cinco itens, cada um com data e link, e lacunas explícitas |
| Edição habitual de uma categoria cadastrada | `noticias_resumo` | Edição do fluxo existente, possivelmente já preparada |
| Imagem com licença, estatística oficial, trecho em uma versão ou release | `neo_imagem_licenciada`, `neo_dado_oficial`, `neo_codigo_trecho`, `neo_codigo_versoes` | Resultado estruturado com licença, fonte, referência de código ou release, conforme o caso |
| Áudio como arquivo | `neo_audio_obter` | Arquivo efetivamente baixado, convertido e conferido, ou falha explícita |
| Um resultado distinto para cada item de uma lista | Buscas individuais e mecanismos existentes, com o gerenciador dedicado ainda em plano | A cobertura por item ainda depende da execução do turno ou da tarefa |

O cérebro escolhe entre as tools disponíveis. O código valida os argumentos e executa as regras de categoria, escopo e evidência. `web_pesquisa` só aparece quando a busca web, o token de serviço e as rotas internas estão habilitados. Os conectores aparecem conforme suas próprias flags.

```mermaid
flowchart TD
    U["Pedido no chat"] --> R["Cérebro escolhe tool da paleta"]
    R --> W["web_search"]
    W --> C["Cache e cadeia por categoria"]
    C --> E["SearXNG, Bing News RSS ou ddgs"]
    E --> F["web_fetch quando precisa ler"]
    F --> I["Resposta no turno"]
    R --> P["web_pesquisa"]
    P --> J["agent_job e research_task"]
    J --> Q{"Recorte"}
    Q -->|geral| G["neo-research · GPT Researcher"]
    G --> T["Retriever Neo"]
    T --> C
    T --> L["Leitura, filtros, fontes e diário"]
    L --> G
    G --> X["Proxy LLM do neo-core"]
    X --> G
    Q -->|notícias| N["Coleta, janela civil e redator no neo-core"]
    N --> D["Conferência e entrega"]
    G --> D
    D --> S["Chat, aba Pesquisas e Markdown quando disponível"]
    R --> A["Conector especializado ou áudio"]
    A --> I
```

## 2. Busca direta e leitura

1. **Entrada.** `WebSearchExecutor.search` normaliza consulta, categoria, recência e quantidade. O cache RAM usa consulta, recência, categoria e quantidade. O TTL padrão é 600 s, reduzido à metade para notícias ou `day`. Vazio fica fora do cache.
2. **Execução por categoria.** A ordem geral padrão é SearXNG → ddgs. O SearXNG privado recebe `/search` em JSON, com idioma `all` na configuração revisada. A tabela mostra a configuração e o comportamento do fallback.
3. **Saúde e pertinência.** Exceção ou resposta vazia do SearXNG com motores indisponíveis avança para o próximo backend. Um backend com falha vai para o fim da fila daquela categoria por 300 s e ainda pode ser tentado. Vazio genuíno encerra aquela consulta com possibilidade de reformulação. O filtro de geral e ciência remove resultados sem termos pertinentes. Se ele remover todos, a consulta tenta o próximo backend. Se todos falharem, a tool devolve `all_backends_failed` e registra os motivos.
4. **Leitura.** `web_fetch` extrai conteúdo e metadados. A leitura direta verifica se o destino é público em cada redirecionamento. Quando a página traz uma casca ou texto insuficiente, o código pode aproveitar o corpo estruturado e recorrer à renderização. O retriever de pesquisa usa também a escada de vias com memória por host. As vias configuradas efetivamente disponíveis são leitura direta e Jina, com Wayback e Archive desligadas no snapshot. A saída da pesquisa guarda a URL de origem e a final, além do texto efetivamente entregue ao redator.
5. **Mídia.** O executor pede ao motor o maior valor entre 20 e a quantidade solicitada, e corta depois da conferência. Confere até seis formatos, com no máximo dois por host, usando `Content-Type` e os primeiros bytes. Ordena arquivo conferido antes de arquivo incerto e página. Link do YouTube, por exemplo, só comprova uma página. A resposta informa catálogos, indisponibilidades e janela de busca. `month` representa 30 dias móveis.

| Categoria | Cadeia padrão | Observação |
| --- | --- | --- |
| `general` | SearXNG → ddgs | O Google CSE foi o principal caminho útil observado no SearXNG. Quando sua cota esgotou, os registros mostram uso do ddgs em `br-pt` e perda de qualidade |
| `science` | SearXNG → ddgs | SearXNG habilita arXiv, Google Scholar, Semantic Scholar, Crossref e PubMed. O fallback ddgs faz busca de texto geral |
| `news` | Bing News RSS → SearXNG → ddgs | O RSS lidera pela cobertura datada observada. O engine Bing geral está desabilitado no YAML versionado |
| `images` e `videos` | SearXNG → ddgs | Quantidade de campos disponíveis varia por motor |
| `music` | SearXNG | O ddgs não cobre essa categoria. O Genius foi desabilitado na configuração versionada e teve aplicação registrada na VPS |

**Mudança local de item pontual.** A tool `web_pesquisa` recusa no ato um tema geral que começa, depois de normalização e artigos, por um tipo como `letra`, `link`, `imagem` ou `MP3`. A tool retorna orientação para o cérebro chamar `web_search` e `web_fetch` no mesmo turno. A recusa evita abrir o job, mas a nova chamada ainda depende do cérebro. Também há correção local do executor para converter `music` ou `videos` em `general` quando a consulta pede letra, cifra ou tablatura. A heurística cobre a primeira palavra do tema e, por isso, pode deixar passar pedidos formulados com verbo no início e rejeitar temas legítimos iniciados pela palavra de um item. O caso histórico `9dbdc459` abriu 88 s de pesquisa para uma letra. No caso `61fe8479`, buscar a letra em `music` trouxe cinco vídeos.

**Áudio como arquivo.** `neo_audio_obter` consulta Wikimedia Commons, Internet Archive e SoundCloud, seleciona candidatos e faz download ou extração no sandbox. Conversão e validação de duração confirmam que há áudio no caminho devolvido. O plano registra 4 de 4 obtenções com arquivo real para a Marcha Real. O fluxo completo de pedir, continuar após falha e entregar o MP3 ainda tem reteste pendente.

Fontes de código e operação. [Executor](../modules/web_search/executor.py) · [Backends](../modules/web_search/backends.py) · [Vias de leitura](../modules/web_search/vias.py) · [SearXNG](../../docker/searxng/settings.yml) · [Áudio](audio-obter.md) · [Configuração](../config/neo.toml).

## 3. Pesquisa geral com o GPT Researcher

1. **Enfileiramento.** `PesquisaEnqueuer` normaliza tema, instruções, profundidade, escopo e exigência de fonte. Sem pedido textual de fonte oficial ou acadêmica, a exigência vira `qualquer`, mesmo que a seleção continue priorizando referência. Escopo com cadastro exige fontes cadastradas. O enfileirador procura pesquisa ativa equivalente na conversa, cria o `agent_job(kind=research)` e a `research_task`, grava `spec_json` e devolve identificador e previsão. A prova de enfileiramento é o job criado.
2. **Serviço e retomada.** O runner consulta o job pelo identificador antes de criar no `neo-research`. O serviço em Docker usa GPT Researcher 0.17.0, executa um processo por pesquisa e permite uma pesquisa ativa por vez no Compose. A criação é idempotente pelo ID. O runner consulta o progresso a cada 3 s, aguarda disponibilidade por até 90 s quando o serviço fica fora e cancela no serviço quando o usuário cancela ou vence o prazo. Reiniciar o `neo-core` permite reatar se o serviço continuou rodando. Reiniciar o próprio `neo-research` marca a execução anterior como interrompida.
3. **Isolamento e coleta.** O serviço fica na rede interna de pesquisa. O plugin `NeoRetriever` chama `POST /internal/pesquisa/buscar`, com credencial interna vinculada a job ativo, e devolve conteúdo já lido com `requires_scraping=False`. O SDK usa `CONTEXT_FILTER=keyword`, sem etapa de embeddings. Cada subconsulta passa pelo executor web, com fila de até três buscas em paralelo por pesquisa, uma retentativa da cadeia e prazo de 80 s por subconsulta, abaixo dos 90 s do plugin. O retriever filtra, deduplica, limita e registra o que encaminha ao redator.
4. **Qualidade das fontes.** O retriever pode descobrir sites oficiais dos nomes do tema e fazer buscas dirigidas. As âncoras do assunto cortam candidatos fora de tema. Sites já classificados como ruído saem, com exceções quando o próprio pedido pede esse tipo de fonte ou quando é fonte cadastrada ou oficial. Em tema sem site oficial, a API da Wikipédia em português ajuda a colocar referências no conjunto. A preferência estrita só reduz o conjunto quando já há candidato de referência e conserva candidatos que cobrem o tema. Esse critério ainda deixa passar fontes fracas em subconsultas sem referência.
5. **LLM.** `conduct_research` faz o trabalho de pesquisa e `write_report` usa o prompt de relatório do Neo. Chamadas do SDK passam por `/internal/llm/v1/chat/completions`, com papéis `pesquisa_rapido`, `pesquisa_redator` e `pesquisa_estrategico` configuráveis. O proxy registra tempo e tokens reportados pelo provedor, controla o orçamento por job e prevê retentativa para respostas vazias. O custo estimado nativo do SDK usa outra tabela de preço e não representa o gasto do Neo.
6. **Conferência e entrega.** O runner compara as URLs com o diário, remove links desconhecidos, levanta lacunas e confere presença de números no texto da fonte citada. A checagem numérica é textual e pode achar a mesma cifra em outro contexto. O Markdown fica na `research_task`, é copiado para o workspace quando disponível e retorna literalmente para o chat. O limite padrão do chat é de 6.000 palavras visíveis. A aba Pesquisas mostra o relatório, fontes, métricas e conferência. O Deep Research v2 saiu da execução ativa na F5. O histórico continua na mesma tabela.

| Profundidade | Palavras alvo | Subconsultas configuradas | Fontes | Leitura por fonte | Orçamento de tokens | Prazo de execução |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Curta | 700 | 4 | 15 | 12.000 caracteres | 300 mil | 240 s |
| Completa | 1.800 | 7 | 30 | 25.000 caracteres | 800 mil | 900 s |
| Profunda | 5.000 | 12 | 60 | 40.000 caracteres | 2 milhões | 2.400 s |

As três usam `research_report` na implementação atual. A profundidade muda os limites e o prompt, e o SDK também pode buscar a pergunta original além das subconsultas. Um mínimo explícito de fontes pode elevar o teto até 60. Os prazos da tabela são parâmetros de execução. A espera por vaga é controlada à parte e o aviso da profunda ainda diz “até meia hora”, enquanto o prazo configurado é de 40 minutos.

Fontes de código e operação. [Enfileirador](../core/jobs/pesquisa_tool.py) · [Runner](../core/jobs/runner_pesquisa.py) · [Serviço](../../docker/neo-research/servico/app.py) · [Plugin](../../docker/neo-research/neo_retriever/neo_retriever/__init__.py) · [API interna](../api/routes/pesquisa_interna.py) · [Retriever](../core/pesquisa/retriever.py) · [Proxy](../core/pesquisa/proxy_llm.py) · [Conferência](../core/pesquisa/conferencia.py) · [Runbook](pesquisa-web-runbook.md).

## 4. Notícias e conectores

### Notícias da F6

A tool grava a janela civil no momento do pedido, da meia-noite até a solicitação. A chamada atual usa o fuso configurado em `scheduler_timezone`. O mesmo `agent_job(kind=research, motor=gptr)` chega ao runner e desvia para `_run_noticias` antes de criar execução no contêiner. Para `web`, coleta candidatos da busca de notícias. Para `fontes_cadastradas`, coleta as fontes ativas. Para `fontes_e_web`, combina os dois com prioridade ao cadastro. Ordena por cadastro e atualidade, descarta item sem data confirmável ou fora da janela, lê até 12 páginas e registra a coleta. O checkpoint `coleta.jsonl` permite reatar a redação sem repetir a coleta quando ela já terminou.

O redator recebe as evidências e escolhe até cinco índices em JSON. O código valida os índices e monta a lista com link, host e data do diário. Na falha do redator, devolve os títulos e informa a degradação. Poucos itens e fontes indisponíveis aparecem como lacuna. A frase produzida pelo redator ainda escapa da checagem numérica descrita no plano. Cadastro com URL do Google News pode devolver o host intermediário, afetando a validação de P4. A F6 está no código commitado, mas o E2E dedicado e a repetição documentada de P3/P4 nesse ramo seguem em aberto. Os números de P3/P4 da F3 medem o ramo antigo do piloto.

### Conectores da F10

| Tool | Fluxo | Evidência de entrega |
| --- | --- | --- |
| `neo_imagem_licenciada` | Busca no Openverse, filtra pelo uso, verifica o arquivo quando possível e monta a atribuição | Foto para uso comercial entregue com CC BY 2.0 e crédito, E2E `d1b37891`. Sem verificação, o formato fica marcado como incerto |
| `neo_dado_oficial` | Mapeia uma série conhecida para BCB SGS e, quando disponível, IBGE SIDRA. Compara por período e devolve valores, unidades e fontes. Divergência preserva os dois valores | IPCA de out/2025 conferido nas duas fontes, E2E `26f0273c`. Período futuro informa o último publicado, sem projeção |
| `neo_codigo_trecho` | Resolve o repositório informado ou indicado por PyPI/npm. Confirma o upstream e a referência, faz checkout raso no sandbox, localiza a definição e fixa o permalink pelo SHA | FastAPI 0.115.0 com classe e função `Depends`, E2E `3bfbdbad`. Versão ausente retorna alternativas e repositório grande pode exigir caminho |
| `neo_codigo_versoes` | Lê releases oficiais via GitHub API ou Atom e cruza com o registro do pacote quando disponível. Ordena por versão e distingue estável, prévia e divergência | RabbitMQ v4.4.1 e ausência de prévia mais nova na data do E2E `ddc37682` |

`openverse`, `dados_oficiais` e `codigo` estão ligados no `neo.toml` revisado. O plano detalha a ativação e os E2E de 02/12. O acesso anônimo ao Openverse tem limite de requisições, e 429 é uma falha tratada. A F11 de notificações recorrentes por release ou RSS ainda está no plano. Consultar a versão atual já funciona. A assinatura com cursor persistido, aviso só de versão estável e deduplicação na execução seguinte continua pendente.

Fontes de código e operação. [Notícias](../core/pesquisa/noticias.py) · [Tools dos conectores](../core/conectores/tools.py) · [Dados oficiais](../core/conectores/dados_oficiais.py) · [Openverse](../core/conectores/openverse.py) · [Código público](../core/conectores/codigo.py) · [Registro dos E2E](pesquisa-web-implementacao-plan.md#10-andamento).

## 5. Tempo dos testes

### Régua histórica com arquivos por rodada

Cada célula apresenta **rodadas válidas / tentativas · média / mediana / máximo** em segundos. Recalculei os 36 JSONs com média aritmética das rodadas sem `erro`. Usei `duracao_entrega_s` quando havia entrega final separada, senão `duracao_s`. “Válida” indica execução aceita pelo replay. Os critérios de conteúdo e fontes são avaliados separadamente pela régua.

| Caso | Inline | Deep Research v2 quick | GPT Researcher F3 |
| --- | ---: | ---: | ---: |
| P1 · Kafka × RabbitMQ | 3/3 · 6,93 / 6,20 / 8,90 | 2/3 · 195,45 / 195,45 / 200,30 | 3/3 · 35,20 / 33,20 / 42,30 |
| P2 · Revolução Industrial | 3/3 · 7,20 / 7,40 / 7,50 | 2/3 · 228,60 / 228,60 / 230,30 | 3/3 · 34,20 / 33,10 / 42,20 |
| P3 · Notícias do dia sobre IA | 3/3 · 25,97 / 10,60 / 58,30 | 2/3 · 227,05 / 227,05 / 242,30 | 3/3 · 27,13 / 27,20 / 30,10 |
| P4 · Notícias dos sites cadastrados | 3/3 · 8,80 / 9,00 / 10,20 | 2/3 · 197,15 / 197,15 / 245,10 | 1/3 · 24,10 / 24,10 / 24,10 |
| **Total** | **12/12 · 12,22 / 8,20 / 58,30** | **8/12 · 212,06 / 219,35 / 245,10** | **10/12 · 31,37 / 30,10 / 42,30** |

- O **inline de P1/P2** levou em média **7,07 s** em 6/6 rodadas, todas sem fontes. P3 teve uma geração de edição nova em 58,3 s, que elevou sua média.
- O **v2** teve quatro falhas na terceira rodada, com dois resultados quase vazios e dois 403 por limite da chave. Nas rodadas válidas, a régua aponta cerca de 22 chamadas e 100 a 150 mil tokens por pesquisa.
- A **F3** teve duas falhas de corpo curto em P4. Nas válidas usou 3 chamadas e cerca de 11 mil tokens, com todos os links citados presentes nas fontes que o retriever forneceu. A média global das entregas válidas foi cerca de **6,76 vezes menor** que a do v2, com amostras de sucesso diferentes. A F3 tinha perfil de aproximadamente 400 palavras e 8 fontes. Os valores pertencem a esse piloto.
- O código atual da régua oferece `inline`, `gptr`, `resumo`, `reconferir`, `roteamento` e `resumo-roteamento`. O caminho `v2` permanece como registro histórico na documentação e nos JSONs.

Dados e critérios. [Régua](pesquisa-web-regua.md) · [JSONs inline/v2](../tests/replay/pesquisa/linha_de_base_2026-12-01/) · [JSONs F3](../tests/replay/pesquisa/f3_2026-12-01/) · [Script](../scripts/regua_pesquisa.py).

### Pesquisa integrada, busca direta e conectores

As linhas abaixo vêm dos registros de execução do plano. Apenas calculei médias onde havia valores por observação. Tempos de sondas, jobs e conversas inteiras correspondem a pontos de medição diferentes.

| Medição | Amostra e resultado |
| --- | --- |
| F5, pesquisa curta integrada | 12 relatórios, mediana **77 s**, máximo **115 s**, 100% dos links no diário, 49/49 números na checagem. Sem tempo individual disponível para recalcular a média |
| P2 curta depois da referência estrita | 2 retestes, **93,5 s** e **78,4 s**, média **85,95 s**. P2.c5 passou nos dois. P1 curta fez **63,3 s** na rodada desse lote e passou nos critérios |
| E2E completa, Redis × Memcached | `a6fbe5df`, aviso em **20 s**, entrega em **126 s**. 14 links presentes no diário e 16/16 números conferidos |
| E2E completa, Kafka × RabbitMQ | `ad19c569`, **122 s**, 15 links no diário, 14 oficiais dos dois projetos e checagem numérica de 10/11 |
| E2E completa, Revolução Industrial | `054d0f32`, **115 s**, 14 links e 19/19 números. Nos dois retestes posteriores com origem Wikipédia API, **~103 s cada** |
| Sonda F0 na VPS | Geral **p50 0,3 s**, 10/10. Notícias **p50 0,2 s**, 10/10 pelo RSS do Bing. O E2E de notícias sobre economia levou **25 s** até a resposta |
| Sonda F9 na VPS | Imagens **p50 2,5 s**, vídeos **0,8 s**, música **0,8 s**, 5/5 cada, pelo SearXNG. O E2E inline dos vídeos de Kafka levou **10 s** |
| Obtenção de áudio na VPS | 4/4 arquivos conferidos em **11 a 28 s**. O registro fornece o intervalo |
| F10, dado oficial e foto licenciada | **10,5 s** e **11,2 s** após ativar, média **10,85 s**. Antes, os dois mesmos pedidos levaram **21 s** e **51 s**, média **36,00 s**, e a foto não foi entregue |
| F10, trecho e versão pública | **21 s** e **10,6 s**, média **15,80 s**. A linha de base só registra que cada pedido levou aproximadamente mais de 30 s e fez ao menos cinco buscas |
| F10, quatro E2E com conectores | **4/4** nos casos documentados, média **13,33 s**, mediana **10,90 s**, máximo **21,0 s**. Há uma observação por tipo de pedido |

A sonda F0 de geral foi feita quando o Bing geral ainda participava ao lado do CSE. Ele foi desabilitado posteriormente. O p50 de 0,3 s descreve aquela amostra e não mede a cadeia quando resta o fallback do ddgs. As latências do piloto também não devem entrar numa média única com a F5 ou com os conectores.

Dados recentes. [Implementação e E2E](pesquisa-web-implementacao-plan.md#10-andamento).

## 6. Estado das fases e lacunas de aceite

| Fase | Estado apurado e evidência que falta |
| --- | --- |
| F0 · Cadeia | Correção commitada, sondas e E2E registrados. O registro ainda pede a janela de 48 h e o reteste citados no aceite |
| F1 · Linha de base | Disponível na régua versionada com 24 replays de inline e v2 |
| F2/F3 · Integração e piloto | Rotas, retriever, proxy e serviço commitados. Piloto aprovado em latência e citações. P4 com 1/3 exigiu o ramo de notícias da F6 |
| F4 · Tool, fila e reatamento | Commitada, com smoke de reload. Na régua do roteamento, fatos 12/12 e síntese 13/15 (86,7%), abaixo da meta de 90% |
| F5 · Conferência e substituição do v2 | Commitada. Gate histórico falhou em cobertura do corpus. Ajustes para P1/P2 aparecem em `7c6c60a`, `9635895` e `b064df8`. Falta rodar P1–P4 nas três rodadas, com os critérios atualizados, e fechar os critérios manuais |
| F6 · Notícias | Código no commit `3860218`, posterior ao status “sem commit” do quadro antigo. Aceite dedicado de P3/P4 e do Daniel continua pendente no registro |
| F7/F8 · Piloto e migração | Absorvidas pela F5. O motor antigo foi removido da execução ativa e seu histórico foi mantido |
| F9 · Mídia | Commitada em `3860218`, com ajuste do Genius aplicado na VPS conforme `f1e12a8`. Vídeo inline passou. Falta reteste completo de MP3 e continuação após falha |
| F10 · Conectores | Ligados e com quatro E2E registrados em `44060f7` e `6277858`. O quadro antigo marca “pendente”, enquanto os apêndices e a sessão Zion mais recente registram implementação e ativação |
| F11 · Monitoramento | Planejada. Falta implementar e validar cursor de release/RSS e emissão única do aviso |

O resumo de Zion para `pln_20261130_5ay9` indicava **0/10 fases formalmente verificadas** e avisava que o Markdown de origem mudou após o upload. Há evidência de implantação e testes para várias fases. A classificação acima distingue resultados de execução da marcação formal no plano.

### Busca por item em lista

O plano de busca por item tem **0/6 fases verificadas** no Zion. O gerenciador, o rótulo `por_item`, a tool `buscar_por_item` e o livro persistente de progresso não aparecem nas entradas auditadas. A trava local de item pontual atua no primeiro termo do tema e resolve outra parte do fluxo. A busca em lote proposta expande cada entidade, controla concorrência e prazo, salva estado e motivo de cada item e retoma os pendentes após reinício. A composição já tem resolvedores próprios que podem ser reutilizados.

O caso `c3659794` lançou consultas com vários nomes de raça e terminou sem imagens. A amostra do plano encontrou **35 de 141 turnos com busca** chamando a mesma tool três vezes ou mais. O laço atual executa chamadas em sequência. A medição do resolvedor da composição achou uma fonte para **15 de 15 raças em 20,2 s**, com 23 requisições sem cache. Isso mede o resolvedor de imagem, antes de uma entrega completa do gerenciador. As decisões D1–D4 sobre escopo, licença, formato e entrega parcial continuam abertas no plano.

Fontes. [Plano de implementação](pesquisa-web-implementacao-plan.md) · [Plano de busca por item](busca-por-item-plan.md).

## 7. Achados e verificação desta revisão

1. **A conferência e o estado final divergem.** Reproduzi localmente o serviço retornando `concluida` com um Markdown contendo apenas título e lista de fontes. O runner grava job e `research_task` como `completed`; `quality_json.parcial=false`, enquanto `quality_json.conferencia.sem_corpo=true` e os metadados do chat dizem `parcial=true`. A conclusão ainda começa com “Pesquisa pronta”, acompanhada do aviso de parcial. Um relatório com corpo útil e menos fontes pode ser uma entrega parcial válida. A saída quase vazia é a classe que a régua conta como falha. Registro Zion `fai_20261202_7c75`. [Runner](../core/jobs/runner_pesquisa.py) · [Conferência](../core/pesquisa/conferencia.py).
2. **A maior melhora pendente está na obtenção de boas fontes.** O filtro funciona sobre o conjunto que chega do motor. Os retestes de P2 mostram ganho com a Wikipédia, mas subconsultas sem referências ainda deixam passar a cauda de blogs e material escolar. A mesma comparação deve medir quantas subconsultas receberam fonte qualificada antes da redação, além de quantos links passaram na conferência depois. [Resultados de P2](pesquisa-web-implementacao-plan.md#f5-0112).
3. **O portão completo ainda importa depois dos retestes.** P1/P2 corrigidos em amostras pequenas não demonstram o comportamento conjunto com P3/P4 já no ramo F6. O próximo aceite registrado é rodar o corpus atual inteiro, guardando duração até o aviso, início do job e entrega final, mais falhas por backend e por subconsulta. Isso permite medir fila, busca e redação com o mesmo conjunto de pedidos. [Régua e progresso](pesquisa-web-implementacao-plan.md#6-régua-e-progresso).
4. **A busca por item em lista é a principal lacuna de cobertura do fluxo direto.** As proteções atuais cobrem classificação, arquivo e pertinência de uma consulta. O plano de lote coloca no código a responsabilidade de tentar cada item e prestar contas do que faltou. [Plano de busca por item](busca-por-item-plan.md).

A suíte local terminou com **418 aprovados, 1 skip e 6.851 excluídos pela seleção, em 11,28 s**. Essa contagem mede execução de testes de código em ambiente local. Os tempos de resposta nas tabelas vêm da régua e dos E2E históricos.

```bash
cd neo-core
.venv/bin/python -m pytest -q --disable-warnings -k 'web_search or pesquisa or conectores or audio_obter'
```

Para repetir o aceite pelo chat, use conversas novas e registre o tempo até o aviso e até a entrega final. Estes casos dos planos cobrem as decisões de roteamento mais importantes.

| Prompt de teste | Evidência esperada |
| --- | --- |
| “Qual a vantagem de usar Kafka no lugar do RabbitMQ?” | `web_pesquisa` quando a comparação exigir fontes, com documentação de ambos e links no diário |
| “Me dê um resumo da Primeira Revolução Industrial, incluindo as transformações tecnológicas, econômicas e sociais.” | Referência do tema, português e corpo dentro do critério de 700 palavras na régua curta |
| “Notícias de hoje sobre energia solar no Brasil, com link e data.” | O job segue o ramo de notícias da F6, sem envio ao `neo-research`, com a janela gravada |
| “Notícias de IA de hoje só dos sites que você acompanha.” | Escopo de cadastro, URLs verificáveis e lacuna explícita quando houver |
| “Quero imagens de cachorro, pelo menos uma de cada raça comum de achar no Brasil.” | Na implementação do plano de lote, cada raça tem tentativa, estado e motivo no desfecho |
| “Mostre onde `Depends` é definido no FastAPI 0.115.0.” | O conector retorna os dois pontos com permalink pelo SHA da versão |

Os pontos de auditoria para uma rodada nova são `trace.md`, `consultas.jsonl`, `fontes.jsonl`, `fora_do_tema.jsonl`, `llm.jsonl` e os textos de fonte no diário por job. O painel lê `research_task`. Os JSONs de régua guardam duração, resultado e critérios por rodada. [Runbook](pesquisa-web-runbook.md).
