# Pesquisa na web do Neo com GPT Researcher

**Proposta para revisão · 30/11/2026**

O Neo cruza o tipo de conteúdo com a natureza da busca para escolher o motor. O GPT Researcher é o primeiro motor delegado para sínteses, comparações e pesquisa na web. Ele pesquisa e escreve em português, e o Neo mantém a conversa, acompanha o job e entrega o resultado com fontes. A mesma classificação orienta a escolha de motores especializados para mídia, software e dados.

## 1. Comportamento no chat

| Pedido de exemplo | Conteúdo × natureza | Critério de aceite |
| --- | --- | --- |
| `Qual a vantagem de usar Kafka no lugar do RabbitMQ?` | Software e código × Comparação | Explica quando Kafka traz vantagem e quando RabbitMQ se encaixa melhor. Compara retenção e replay, ordenação e consumo, roteamento e operação. Cita documentação dos dois projetos. |
| `Quero um resumo da Primeira Revolução Industrial.` | Web e documentos × Descoberta com síntese | Entrega texto conciso em português. Situa período e origem na Grã-Bretanha, explica transformações tecnológicas, econômicas e sociais e cita fontes institucionais ou acadêmicas. |
| `Notícias do dia sobre AI.` | Web e documentos × Descoberta com recorte “hoje” | Traz até cinco acontecimentos distintos sobre IA, com título, data e link por item. Usa o dia civil do usuário e informa quando só encontrou material insuficiente ou sem data verificável. |
| `Quero notícias de IA só dos nossos sites.` | Web e documentos × Descoberta em fontes cadastradas | Usa as URLs das matérias encontradas pelo coletor do Neo. O resultado permanece dentro das fontes selecionadas e explicita lacunas. |

O cérebro escolhe a ferramenta pela intenção, com os exemplos acima nas instruções da ferramenta e nos testes de roteamento. Pedidos de comparação ou resumo informativo completos podem abrir o job mesmo sem a palavra “pesquisa”. Perguntas que pedem só um fato ou link mantêm a busca direta. Pedidos para ouvir a edição ou usar seu player entram na rotina de notícias existente.

## 2. Tiers de roteamento

### Tier de conteúdo

O conteúdo principal é o que deve chegar na resposta. Por exemplo, uma página que hospeda um discurso é uma fonte, e a gravação pedida pertence a Áudio e música.

| Conteúdo | O que o Neo busca | Motores e fontes previstos |
| --- | --- | --- |
| **Web e documentos** (`web_documents`) | Páginas, matérias, PDFs, documentação, livros e pesquisas acadêmicas | SearXNG para descobrir links, leitura direta para URLs conhecidas e GPT Researcher para síntese, comparação e investigação. |
| **Imagens e gráficos** (`images_graphics`) | Fotos, ilustrações, wallpapers, ícones, diagramas e referências visuais | SearXNG Images para descoberta ampla e Openverse quando autoria, licença e reuso fazem parte do pedido. [SearXNG](https://docs.searxng.org/dev/search_api.html) · [Openverse](https://api.openverse.org/v1/) |
| **Áudio e música** (`audio_music`) | Músicas, efeitos, gravações, podcasts, falas e trilhas | SearXNG para descobrir links. Usar `music` para faixas e artistas quando a instância oferecer essa categoria e `general` para gravações, discursos e podcasts. Abrir a fonte para conferir o áudio, o formato e as condições de uso. Freesound atende buscas por efeitos e similaridade entre sons do catálogo. Internet Archive atende consultas a gravações e acervos. [Motores do SearXNG](https://docs.searxng.org/user/configured_engines.html) · [Freesound](https://freesound.org/help/developers/) |
| **Vídeo e animação** (`video_animation`) | Vídeos, filmes, trailers, clipes, tutoriais e animações | SearXNG Videos para descoberta ampla e YouTube para busca no próprio catálogo. [SearXNG](https://docs.searxng.org/dev/search_api.html) · [YouTube Data API](https://developers.google.com/youtube/data/reference/rest/v3/search/list) |
| **Software e código** (`software_code`) | Repositórios, bibliotecas, APIs, exemplos de código e pacotes | SearXNG para descobrir candidatos, GitHub e GitLab para consultar repositórios e código, registros de pacotes para versões publicadas e documentação oficial para APIs. GPT Researcher para sínteses e comparações com várias fontes. [Fluxo para software e repositórios](#software-código-e-repositórios) |
| **Dados estruturados** (`structured_data`) | Estatísticas, preços, especificações, datasets e dados públicos | API, tabela ou arquivo da fonte oficial. Consultar diretamente identificador, período, unidade e versão quando disponíveis. Usar busca aberta para localizar a fonte. |

### Tier da natureza da busca

| Natureza | Objetivo | Rota e entrega |
| --- | --- | --- |
| **Descoberta** (`discovery`) | Encontrar opções ou publicações sobre um assunto. | Motor do conteúdo para listar opções. GPT Researcher quando o pedido já inclui síntese de várias fontes. Entregar itens com links ou um resumo citado. |
| **Recuperação** (`retrieval`) | Encontrar um item específico, inclusive um arquivo em formato determinado. | Consultar catálogo, acervo ou fonte oficial. Conferir identidade e formato. Entregar link verificado e, quando disponível para download e solicitado, o arquivo. |
| **Identificação** (`identification`) | Descobrir a identidade de algo a partir de descrição ou amostra. | Usar busca por descrição ou um reconhecedor compatível com a amostra. Devolver identidade sustentada por evidência ou candidatos com a incerteza explícita. |
| **Extração** (`extraction`) | Obter um trecho, dado ou mídia de uma fonte. | Resolver a fonte e aplicar a leitura, o parser ou a transcrição adequada. Entregar o valor, trecho ou arquivo com URL e localização quando disponíveis. |
| **Pesquisa** (`research`) | Investigar uma pergunta em várias fontes. | GPT Researcher para busca, leitura e relatório. Registrar recorte, fontes consultadas e lacunas. Escalar a profundidade conforme o pedido e os limites da integração. |
| **Comparação** (`comparison`) | Cruzar alternativas por critérios comuns. | Buscar fontes primárias de cada alternativa. Comparar diretamente quando os campos são estruturados e usar GPT Researcher quando for preciso interpretar evidência textual de fontes diferentes. |
| **Monitoramento** (`monitoring`) | Acompanhar mudanças e publicações ao longo do tempo. | Usar agenda do Neo com RSS ou API e guardar o último estado por fonte. Avisar sobre itens novos sem repetir os anteriores. Acionar síntese quando houver material novo e o pedido exigir resumo. |

### Como combinar os tiers

1. O cérebro interpreta o pedido e indica o conteúdo principal, a natureza principal e as etapas adicionais, se necessárias. Escopo de fontes, recência, formato, lista ou relatório e recorrência são atributos do pedido.
2. O servidor cruza o par principal com as capacidades dos motores habilitados e resolve prazo, limite e fallback em código. O job ou diário registra o par, o motor escolhido e o motivo do fallback, quando houver.
3. A saída acompanha o objetivo. Recuperação valida o item, comparação entrega critérios comuns e monitoramento calcula o que mudou. Quando um motor entrega somente candidatos, o Neo apresenta esse estado na resposta. O caminho inicial do GPT Researcher usa os pedidos textuais da seção 1. As rotas especializadas entram conforme houver uma ferramenta existente ou um conector validado. O executor web atual do Neo aceita `general`, `news` e `science`. As categorias `images`, `videos` e `music` precisam de suporte explícito no conector que for escolhido. [Categorias atuais do Neo](../modules/web_search/backends.py#L22)

| Pedido | Classificação e saída esperada |
| --- | --- |
| `Quero o hino da Espanha em MP3.` | **Áudio e música × Recuperação.** Conferir qual gravação corresponde ao hino, se está em MP3 e quais condições de uso acompanham o arquivo. |
| `Quero músicas parecidas com essa.` | **Áudio e música × Descoberta**, com **Identificação** se a faixa vier como amostra sem título. Usar similaridade por catálogo quando houver referência compatível. |
| `Encontre a gravação do discurso de um presidente.` | **Áudio e música × Recuperação.** Cruzar orador, evento e data com o acervo antes de oferecer a gravação. |
| `Encontre todos os vídeos sobre Kafka publicados neste mês.` | **Vídeo e animação × Descoberta.** Informar catálogos, período e paginação percorrida. A palavra “todos” exige declarar o alcance da busca. |
| `Encontre ícones abertos de Kafka para uma apresentação.` | **Imagens e gráficos × Descoberta.** Entregar opções com origem e licença. |
| `Pesquise profundamente a arquitetura publicada do Claude.` | **Web e documentos × Pesquisa.** Usar fontes públicas e indicar onde a documentação deixa lacunas. |
| `Extraia o valor e a unidade do IPCA de outubro de 2025 da série oficial.` | **Dados estruturados × Extração.** Entregar série, período, valor, unidade e fonte. |
| `Me avise quando sair uma nova versão estável do RabbitMQ.` | **Software e código × Monitoramento.** Consultar versões na fonte oficial e avisar uma vez por nova versão segundo a recorrência configurada. |

### Software, código e repositórios

O Neo identifica se a pessoa quer descobrir um projeto, localizar um trecho, entender uma versão ou comparar alternativas. Para um repositório conhecido, resolve primeiro a URL canônica e a revisão. Se o pedido indicar versão, tag, branch ou commit, usa essa referência. Quando a referência estiver em aberto, usa a branch padrão para ler código e a release estável publicada para responder sobre a versão mais recente. Mostra qual revisão consultou. [Conteúdo do GitHub](https://docs.github.com/en/rest/repos/contents) · [Arquivos do GitLab](https://docs.gitlab.com/api/repository_files/)

| Pedido | Como busca | O que entrega |
| --- | --- | --- |
| `Ache bibliotecas Python para consumir Kafka com asyncio.` | Buscar no SearXNG e em catálogos de projetos. Cruzar pacote, repositório e documentação oficial. Verificar licença, versão compatível e exemplos de uso quando esses critérios forem relevantes. | Lista curta com links oficiais, evidência de suporte a asyncio e diferenças práticas. |
| `Qual é o repositório oficial do servidor RabbitMQ?` | Conferir o link da documentação ou do site oficial com o proprietário e o projeto na hospedagem. Quando houver nomes iguais, verificar se o candidato é fork, espelho ou projeto distinto. | URL canônica e organização responsável. Se houver ambiguidade relevante, apresentar os candidatos com a origem de cada um. |
| `Onde o FastAPI implementa Depends? Mostre o trecho da versão 0.115.0.` | Resolver a tag para commit. Se houver um caminho conhecido, buscar o arquivo diretamente na revisão. Para um símbolo sem caminho conhecido, usar a busca de código da hospedagem se autorizada e disponível, depois abrir os arquivos candidatos no commit correto. | Arquivo, símbolo, linhas, trecho e permalink para o commit. Informar o alcance quando a busca examinar apenas parte do repositório. |
| `O que mudou do RabbitMQ 3.13 para o 4.0?` | Resolver as versões, ler notas de release e consultar o diff no repositório quando a pergunta exigir confirmação no código. Identificar a versão de origem e a versão de destino. | Mudanças relevantes, referências para os dois lados e links para as notas ou commits. |
| `Qual a vantagem de usar Kafka no lugar do RabbitMQ?` | Coletar documentação oficial dos dois projetos por critério, como retenção, ordenação, roteamento e operação. Delegar ao GPT Researcher a síntese comparativa com as fontes coletadas. | Comparação por cenário, com referências para as afirmações centrais e versões quando afetarem a conclusão. |
| `Me avise quando sair uma nova versão estável do RabbitMQ.` | Consultar releases na origem oficial e distinguir versões estáveis de prévias. A agenda guarda o identificador da última versão notificada. | Um aviso por nova versão estável, com tag, data e link da release. |

- **Busca por código.** Buscar diretamente em uma cópia de trabalho quando o pedido se referir ao repositório local ou quando já houver checkout autorizado. Para projetos públicos remotos, usar a API de conteúdo se o caminho for conhecido. A busca de código pela API REST do GitHub consulta a branch padrão e tem limite próprio de requisições. Use-a para encontrar candidatos e confirme o trecho na revisão pedida. No GitLab, os escopos disponíveis dependem da instância e do modo de busca. Quando precisar buscar em uma revisão fora do índice, ou quando a API de busca estiver indisponível, consultar a árvore e um conjunto limitado de arquivos na revisão escolhida e informar o alcance. [Busca do GitHub](https://docs.github.com/en/rest/search/search) · [Busca do GitLab](https://docs.gitlab.com/api/search/)
- **Versões e evidências.** Distinguir a versão do pacote publicado, a release do projeto e o estado da branch padrão. Citar trechos reais com links ancorados no commit. Identificar exemplos escritos pelo Neo como exemplos. A consulta a arquivos e documentação opera em leitura. A execução de código ou instalação de dependências segue o fluxo próprio do Neo. [Releases do GitHub](https://docs.github.com/en/rest/releases/releases) · [Releases do GitLab](https://docs.gitlab.com/api/releases/)
- **Limite da delegação.** A consulta a metadados, arquivos, código e versões usa a origem direta. O GPT Researcher entra quando o pedido precisa de síntese textual entre fontes públicas. Repositórios privados usam a conexão autorizada do Neo e a leitura permanece no ambiente autorizado.

## 3. Integração com o GPT Researcher

```mermaid
flowchart LR
    Chat[Chat do Neo] --> Tool[pesquisa_web]
    Tool --> Job[Job de pesquisa do Neo]
    Job --> Adapter[API interna com SDK do GPT Researcher]
    Adapter --> Search[SearXNG e páginas públicas]
    Adapter --> Model[Modelo de pesquisa e redação]
    Adapter --> Job
    Job --> Result[Relatório e fontes no chat e no painel]
```

- **Entrada do Neo.** Propor `pesquisa_web` na paleta atual de ferramentas do cérebro para o fluxo textual da seção 1. Recebe tema, instruções, conteúdo, natureza, escopo (`web`, `fontes_cadastradas` ou `fontes_e_web`) e recorte (`geral` ou `noticias`). O serviço recebe somente a pergunta necessária e as restrições confirmadas. O backend resolve em código a data, o fuso, as URLs cadastradas e os limites. Reutilizar a criação de `agent_job(kind="research")` e `research_task`. Fixar o motor no job ao enfileirar e preservar a leitura dos registros históricos. [Ferramenta atual](../core/jobs/tools.py#L62) · [Executor atual](../core/jobs/executor.py#L2198) · [Modelo persistido](../db/models/research_task.py)
- **Contrato do serviço.** Uma API interna, em contêiner com versão do SDK fixada, recebe ID da operação, pergunta, escopo, recorte, intervalo de datas e URLs de artigos quando aplicável. Retorna estado, Markdown, fontes aceitas com URL e data quando conhecida, duração e uso disponível. Usar `research_report`, `conduct_research()` e `write_report()`. O serviço chama o SDK diretamente para entregar Markdown sem exportação intermediária. No upstream consultado, o `POST /report/` passa `source_urls=[]` e também gera Word e PDF. Confirmar o comportamento da versão escolhida no primeiro teste de contrato. [SDK e URLs fornecidas](https://docs.gptr.dev/docs/gpt-researcher/context/tailored-research) · [Implementação REST upstream](https://github.com/assafelovic/gpt-researcher/blob/main/backend/server/app.py)
- **Descoberta.** Em busca aberta, o GPT Researcher formula as consultas e usa o SearXNG existente. Em fontes cadastradas, o Neo coleta, limita e congela as URLs dos artigos para o job e envia `source_urls` com complemento desligado. Quando o pedido permite complementar, ativa `complement_source_urls`. Para garantir escopo restrito, valide a URL final após redirecionamentos e publique somente fontes pertencentes à seleção autorizada. [Coletor atual](../core/noticias/coleta.py#L229) · [Pesquisa com fontes selecionadas](https://docs.gptr.dev/docs/gpt-researcher/context/tailored-research)
- **Recência.** “Hoje” usa o intervalo entre o início do dia no fuso do usuário e a hora do pedido, registrado no job. O retriever SearX atual do GPT Researcher envia consulta e formato. Para o recorte de notícias, um plugin fino passa a categoria `news` e o filtro de recência do SearXNG em cada subconsulta. Pedir ao redator um item por notícia com referência à fonte, validar os itens em código e montar o Markdown com os itens aceitos. Usar a data de publicação conhecida da página ou do feed e distingui-la de atualização e data do acontecimento. Resultado sem data confiável fica fora da lista de hoje. Quando sobram poucos fatos confirmados, o resultado volta parcial com essa informação. [Retriever SearX upstream](https://github.com/assafelovic/gpt-researcher/blob/main/gpt_researcher/retrievers/searx/searx.py) · [Plugins de busca](https://docs.gptr.dev/docs/gpt-researcher/search-engines/retriever-plugins)
- **Entrega e reutilização.** Persistir o resultado em `research_task` e publicar uma vez na conversa de origem pelo dispatcher. Usar a entrega literal do Neo, com o Markdown e os links intactos. O painel continua consultando o mesmo registro. Ao pedir detalhes sobre o relatório anterior, o Neo recupera o resultado pelo ID vinculado à sessão e ao usuário. Uma atualização ou ampliação do recorte abre nova pesquisa. Para validar a entrega, cruzar links citados com as fontes efetivamente recuperadas e apresentar eventual falta de cobertura. [Runner atual](../core/jobs/runner_research.py) · [Dispatcher](../core/jobs/dispatcher.py) · [API de pesquisas](../api/routes/research.py)

## 4. Desempenho e operação

- **Perfil inicial curto.** Um relatório de até aproximadamente 400 palavras, até 3 resultados por subconsulta, até 8 artigos fornecidos pelo Neo e um job ativo por vez na primeira ativação. Configure a revisão dos limites em `neo.toml` e verifique no contêiner se o SDK respeita cada limite. Use prazo de 120 s para a execução e confirmação de enfileiramento no chat em até 2 s como metas iniciais. O modo `deep` fica para uma fase posterior, se houver demanda. O benchmark oficial do relatório comum ficou em torno de 1 minuto e US$ 0,08 com a configuração do projeto. Esses números orientam a comparação com o piloto. [Configuração](https://docs.gptr.dev/docs/gpt-researcher/gptr/config) · [Custos publicados](https://docs.gptr.dev/docs/gpt-researcher/gptr/costs)
- **Falhas e cobrança.** Acompanhar fila, início e estado terminal no job. Ao cancelar ou atingir o prazo, impedir publicação tardia e verificar como a versão escolhida encerra a chamada remota. Usar o ID do job para deduplicar submissão e entrega. Se o serviço já aceitou o pedido, a perda da conexão vira estado recuperável ou erro explícito, sem disparar uma segunda pesquisa paga. Um fallback para o Neo só cabe antes da aceitação remota e durante a convivência dos motores. Medir tempo de fila e execução, URLs aceitas, chamadas e tokens quando disponíveis e custo real no provedor. Marcar estimativas do SDK como estimativas, sobretudo com OpenRouter.
- **Operação do contêiner.** Backend interno, versão fixada e credencial própria do provedor. A superfície interna expõe o contrato da integração. O serviço recebe somente URLs públicas e o caminho de fetch aplica o bloqueio a endereços privados, inclusive após redirecionamento. A rota de saída libera a instância interna do SearXNG explicitamente. Definir limite de concorrência, timeout e política de atualização junto da versão. O projeto upstream recomenda isolar seu backend, que vem sem autenticação embutida. [Docker oficial](https://docs.gptr.dev/docs/gpt-researcher/getting-started/getting-started-with-docker) · [Orientações de segurança upstream](https://github.com/assafelovic/gpt-researcher/security)

## 5. Fases e condições de aceite

| Fase | Entrega | Como verificar |
| --- | --- | --- |
| **F0 · Versão e comparação inicial** | Fixar uma versão, rodar o backend em ambiente de teste e preparar uma amostra com os quatro pedidos da seção 1, incluindo variações sem “pesquise”. Medir o fluxo atual do Neo com os mesmos pedidos. | Confirmar busca via SearXNG, relatório em português, lista de fontes do SDK, controle de recência e comportamento do timeout. Registrar tempo, referências verificadas e uso de LLM. |
| **F1 · Serviço e job do Neo** | Ligar o SDK ao runner de pesquisa, persistir e entregar literal na sessão original. Expor a ferramenta sob configuração e ligar primeiro para a conta de teste. | Uma mensagem gera um job e uma entrega. Repetição da submissão, erro, timeout, cancelamento e retorno vazio têm desfecho verificável. Reabrir a conversa preserva texto e links. |
| **F2 · Roteamento por conteúdo e natureza** | Exercitar comparação, síntese e notícias do dia. Acrescentar fontes cadastradas e complemento quando o usuário pedir. Cobrir os pares da seção 2 em testes de classificação e decisão de motor. | Os prompts da seção 1 usam o GPT Researcher nas rotas previstas. Os casos de mídia, busca direta e monitoramento seguem a ferramenta adequada ou informam indisponibilidade. Confirmar data em virada de dia, ausência de resultados, fontes fora da seleção e pedidos explícitos para ouvir ou atualizar a edição do player. |
| **F3 · Piloto e decisão de adoção** | Comparar o Neo atual e a integração com os mesmos pedidos e recortes. Usar o mesmo modelo quando viável e registrar as diferenças de configuração. | Examinar manualmente as referências das afirmações centrais, relevância, cobertura, latência e custo. Usar ao menos três rodadas por tipo, registrar a mediana e o pior tempo, e exigir entrega funcional nos quatro cenários. |
| **F4 · Redução de manutenção** | Promover o GPT Researcher no fluxo aprovado e retirar a lógica duplicada que só atendia esse fluxo depois do período de observação. | A configuração permite voltar ao motor anterior durante o piloto. Antes da remoção, inventariar os chamadores de `deep_research` e preservar o acesso ao histórico. O aceite inclui um runbook curto de atualização e falha do contêiner. |
| **F5 · Motores especializados por capacidade** | Reaproveitar ferramentas do Neo e incorporar conectores por categoria conforme a demanda. Validar cotas, licenças e capacidades dos candidatos antes de ativar cada rota. | Rodar os exemplos da seção 2 para cada rota ativada. Para áudio, verificar o link descoberto pelo SearXNG na fonte. Para software, testar o projeto oficial diante de um fork, um símbolo em tag diferente da branch padrão, busca de código indisponível e alertas de releases estáveis. Conferir formato em recuperação, licença quando houver reuso, alcance em descoberta e fonte e unidade para dados. |

Para a avaliação manual, cole os pedidos da seção 1, um por conversa. Confira o retorno no chat, abra as fontes e guarde o ID da sessão para comparar os jobs. Os testes de roteamento incluem “notícias do dia sobre AI” em uma conversa nova e depois de uma edição de áudio, para controlar a influência do histórico.
