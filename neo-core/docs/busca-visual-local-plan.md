# Plano de correção da busca visual local do Neo

O Neo deve encontrar imagens pelo que aparece nelas, inclusive quando o nome do arquivo é genérico. Quando a pessoa limitar a busca à raiz de uma pasta, nada de subpasta entra. A resposta diz o que foi conferido, como foi conferido e de onde veio cada arquivo.

Revisão de 12/12/2026, depois do review: a análise ganhou o mecanismo dos falsos candidatos, as decisões D1 a D5 estão tomadas e as fases estão detalhadas para implementação. Zion: plano `pln_20261212_6yh6`; falhas `fai_20261212_dsvn`, `fai_20261212_cmbq` e `fai_20261202_6gir`.

## 1. Análise da sessão d1c0cd76 (12/12/2026)

Fontes: o diário `session-d1c0cd76-da80-44e8-b824-b0b319a4562c.md` no container, as tabelas `file_link` e `stored_file` e a inspeção visual posterior dos 11 caminhos devolvidos e das 5 imagens da raiz de Downloads. Nenhuma delas mostra gato.

| O que aconteceu | Mecanismo |
| --- | --- |
| Turno 1, "procura por imagens de gato na minha pasta de downloads": 9 imagens de `~/Downloads/imagens`, nenhuma com "gato" no nome. A resposta as chamou de candidatas sem confirmação. | As sondagens por nome saem de `significado` e `variantes` ("foto de gato", "imagem de gato"). `name_terms` ignora "foto", mas não "imagem". O título no Argus aceita uma edição (`title_typo`), então "imagem" casou com `Gemini_Generated_Image…` e `WhatsApp Image…`. Oito dos nove vieram sem `matched_predicate_ids`. A palavra do assunto não casou com nada. |
| Turno 2, "ta nas raiz de downloads": a 1ª chamada repetiu os 9 e a 2ª trouxe `download.png` e `download (1).png`, também da subpasta. | A profundidade foi escrita em `significado` ("localizadas diretamente na raiz de Downloads"), porque o contrato não tem esse filtro, e o walker desce nas subpastas. A 2ª chamada só tentou as variantes novas (`_pistas_restantes_no_disco`), que continham "Downloads". O termo "downloads" casou com `download.png` por uma edição. |
| A 3ª chamada foi barrada por repetição e a resposta disse "Não encontrei imagens de gato diretamente na raiz de Downloads". | A guarda chamou `_answer_from_steps`, que pede a resposta a um modelo sem tools. `_desfecho_da_busca_local` só substitui o texto quando não há resultado. Havia 2, então a frase de ausência saiu do modelo sem nenhuma imagem da raiz conferida. A cobertura `completed` descrevia a varredura, não o conteúdo. |
| O catálogo gravou `adopted` para `gato-siames-deitado.png`, gerado no sandbox de outra conversa. | `ancorado()` aceita uma palavra do nome em comum com a mensagem. `FileLedger.block()` grava a adoção na montagem do contexto, antes de qualquer ação. Em `build_views`, a adoção põe a conversa em `view.sessions` e o arquivo passa a contar como desta conversa (`in_session`). Em 02/12, 18.086 das 18.399 linhas de `file_link` eram adoções desse tipo (`fai_20261202_6gir`). |

Classes de defeito e onde mais aparecem:

- **Termo que não é o assunto vira pista de nome** (`fai_20261212_cmbq`). Vale para todo `significado`: palavras do tipo ("imagem", "planilha", "pdf"), da pasta ("downloads", "documentos") e de lugar ("raiz", "pasta", "dentro"). Com a tolerância a uma edição, palavras curtas também casam com nomes parecidos, como "gato" com "pato".
- **Restrição sem campo vira texto livre.** A profundidade foi parar em `significado`, assim como "com janela visível" foi parar na prosa da tarefa do navegador (regra "Decisão em código, não no LLM"). O código precisa ler a restrição na mensagem da pessoa.
- **Evidência de metadado tratada como evidência de conteúdo.** Vale para imagem, vídeo e áudio. Um nome que contém o assunto é evidência válida, como `foto-viagem-gramado-canela.jpg` no caso T09 da bancada Argus. A resposta precisa dizer que o achado veio do nome.
- **Adoção por palavra.** Afeta qualquer pedido cujo texto tenha uma palavra em comum com o nome de um arquivo de outra conversa.

## 2. Decisões

| # | Decisão | Motivo |
| --- | --- | --- |
| D1 | Verificação **híbrida**. O Mac decodifica, classifica e lê o texto de todas as imagens do escopo. Só as que ele não resolve vão ao modelo de visão do Core, em miniatura e até um teto. O provedor é o mesmo do `file_olhar`. | O classificador do Mac cobre as categorias comuns, sem custo e sem envio. O modelo de visão entende qualquer pedido. A chave `[busca_visual] modelo_habilitado` desliga o envio. |
| D2 | **Texto dentro da imagem** entra no escopo: OCR no Mac com `VNRecognizeTextRequest`, em pt-BR e en-US. | Prints e notas fotografadas são o uso mais comum. |
| D3 | Em pedido de imagem sem pasta, as raízes passam a incluir `~/Pictures`, só para leitura e só nessa busca. A Fototeca (`*.photoslibrary`) fica de fora e aparece na cobertura como não pesquisada. | Ler o pacote da Fototeca é frágil: os originais podem estar otimizados no iCloud e há a permissão de Fotos. O acesso correto é pelo PhotoKit, que fica para outro plano. |
| D4 | A **profundidade é decidida pelo código**, a partir da mensagem da pessoa, com uma lista fechada medida no corpus. O `recursivo` enviado pelo modelo só pode restringir, nunca ampliar. | Regra "Decisão em código, não no LLM". |
| D5 | **Sem cache persistente** de rótulos ou de texto extraído das imagens. | Privacidade e simplicidade. Reavaliar se a F0 e a F4 mostrarem que o prazo não comporta. |

## 3. Fluxo depois da correção

1. **Core, no despacho** (bloco de `buscar_arquivos` em `ai_service.py`, a partir de `pedido_original`): saneia `significado` e `variantes` (F1) e decide `recursivo` pela mensagem (F2). Para imagens locais, consulta primeiro o Argus. Um assunto simples de uma palavra sem variantes vira uma consulta direta por nome. Um arquivo cujo nome corresponde ao assunto é apresentado com a evidência “pelo nome”. Se a consulta voltar sem evidência, o Core faz uma tentativa visual com os mesmos filtros e os limites do `neo.toml`. Pedido explícito de análise visual começa por ela. Pedido só por nome e cancelamento encerram a busca sem nova conferência. Só envia campos novos a um Desktop que anuncie a capacidade, porque `Pedido` usa `deny_unknown_fields`.
2. **Desktop**: com `visual`, enumera o escopo uma vez, com a profundidade pedida, ordena os candidatos e envia as imagens em lotes ao helper Swift `NeoImageScan`. O código classifica cada imagem como confirmada, descartada ou inconclusiva e anexa as miniaturas das inconclusivas em um campo separado, `miniaturas`, até o teto de bytes.
3. **Core, na recepção**: retira `miniaturas` antes de qualquer log, diário ou histórico, confere cada miniatura no modelo de visão e junta as decisões ao resultado.
4. **Core, no desfecho**: o texto sobre o que foi achado e o que foi conferido vem do código (tabela da F3). O modelo pode redigir em volta desse texto, mas não pode contradizê-lo.

## 4. Fases

Ordem: F0 → F1 → F2 → F3 → F4 → F5. F1, F2 e F3 não dependem do helper Swift e já corrigem a resposta errada da sessão. Cada fase termina com os testes passando e um `plan_phase_update` no Zion. Commit só se o Daniel pedir; o repo é público e o push está suspenso.

### F0. Linha de base, corpus e medições

Esta fase não muda nada em produção.

1. **Fixtures.** Criar o script `~/.neo/prompts/busca-visual-2026-12/criar_fixtures.sh`, no mesmo padrão de `bateria-argus-2026-12-12/`. Ele monta `~/Downloads/neo-teste-visual/` e grava `rotulos.tsv` com o arquivo, o que ele mostra, a origem e a licença. Fotos de gato e de cachorro: baixar do Wikimedia Commons com licença livre, usando um User-Agent genérico, sem dado pessoal. HEIC: copiar de `/Library/User Pictures/Animals/` (pinguim e zebra). Imagens com texto: gerar com Pillow, pelo `.venv` do neo-core.

   | Caminho | Conteúdo | Papel |
   | --- | --- | --- |
   | `IMG_0001.jpg` | foto de gato | positivo com nome genérico na raiz |
   | `gato.png` | foto de cachorro | negativo com nome sugestivo |
   | `IMG_0002.heic` | pinguim | HEIC, positivo para "pinguim" |
   | `print-0001.png` | texto "Fatura Enel · vencimento 10/12 · R$ 187,40" | OCR |
   | `palavra-gato.png` | a palavra "GATO", sem animal | OCR não comprova o animal |
   | `desenho-0001.png` | ilustração de gato | caso medido, não obrigatório |
   | `corrompida.jpg` | bytes truncados | imagem ilegível |
   | `sub/IMG_0100.jpg` | foto de gato | positivo só com recursão |
   | `sub/image-capa.png` | paisagem | isca para a palavra "imagem" |
   | `sub/download.png` | paisagem | isca para a palavra "downloads" |
   | `sub/pato.jpg` | pato | isca de uma edição para "gato" |

   Para calibrar a F4, montar um segundo conjunto rotulado, com 60 a 100 imagens, fora da pasta de E2E e dividido em `validacao/` e `teste/`.
2. **Linha de base pelo chat.** Injetar pelo `/v1/input`: (a) o caso real, na mesma conversa, "procura por imagens de gato na minha pasta de downloads" e depois "ta nas raiz de downloads"; (b) "procura fotos de gato na pasta ~/Downloads/neo-teste-visual" e depois "só as que estão direto nessa pasta, sem subpastas". Guardar os ids em `sessoes-base.tsv`, na pasta do script.
3. **Corpus de profundidade.** No Postgres de produção (`ssh contabo-neo`, depois `docker exec neo-postgres psql -U neo -d neodb`), extrair as mensagens da pessoa com `raiz`, `subpasta`, `direto na`, `diretamente`, `só nessa pasta`, `dentro da pasta` e `todas as pastas`. Classificar à mão em três grupos: pedem só a raiz, pedem recursão, falsos positivos ("raiz quadrada", "raiz do problema"). O resultado vira as listas da F2, e os falsos viram testes negativos.
4. **Corpus de termos.** Nos diários do container (`/app/logs/session-*.md`), contar as chamadas de `buscar_arquivos` cujo `significado` ou `variantes` contém palavra de tipo, de pasta ou de lugar. Esse número justifica a F1, e os casos encontrados viram testes.
5. **Medidas no Mac.** Rodar um protótipo Swift avulso sobre o conjunto de calibração e medir, por imagem, com cache frio e quente: o tempo da miniatura via ImageIO, de `VNClassifyImageRequest` e de `VNRecognizeTextRequest` nos níveis rápido e preciso. Conferir que o Desktop lista `~/Pictures` sem pedido de permissão. Conferir quanto tempo o Core espera o resultado de uma client tool e quanto sobra do teto de 330 s do turno.

Aceite: os três defeitos da sessão reaparecem na linha de base. As listas, as medidas e os ids ficam registrados na seção 9.

### F1. Pistas de nome só com o assunto

1. **Core.** Criar o módulo `neo-core/modules/desktop/busca_termos.py` com `sanear_termos(args, pasta_expandida) -> list[str]`, que devolve o que removeu. De `significado` e de cada variante, a função tira:
   - o vocabulário do `tipo`, em tabela fechada por tipo. Para imagem: imagem, imagens, image, images, foto, fotos, figura, print, prints, screenshot, captura, png, jpg, jpeg e heic. Há tabelas equivalentes para pdf, planilha, documento, vídeo e áudio;
   - os componentes do caminho de `pasta` e seus nomes em português (downloads, transferências, documentos, documents, mesa, desktop, imagens, pictures);
   - as palavras de lugar e de profundidade (raiz, pasta, subpasta, diretamente, direto, dentro, localizado);
   - as palavras vazias do português.

   A variante que ficar vazia ou repetida sai. Se o `significado` ficar vazio, ele sai junto com as variantes, e a busca segue só por `tipo`, `pasta` e data. As listas ficam no código, com testes, como `_PASTA_LOCAL`. Chamar a função no despacho, antes de `_preparar_busca_por_significado`, e registrar no diário o evento "Termos da busca saneados", com o antes e o depois.
2. **Desktop**, como defesa, porque a sessão `ses_20261212_5q5f` pode aposentar a camada de compatibilidade. Em `compatibilidade.rs`, para palavras com menos de 6 letras, um acerto de sondagem só entra se o nome do arquivo, dobrado, contém a palavra literalmente. A tolerância a uma edição fica só para palavras mais longas. `evidencia: "nome"` só vale quando todas as palavras do par aparecem literalmente no nome. Acrescentar imagem, imagens, image e images às palavras ignoradas por `name_terms`.
3. **Core, suficiência.** `_resultado_suficiente_da_busca` continua aceitando `evidencia == "nome"`, agora com o sentido garantido pelo item 2.

Testes: `tests/test_busca_termos.py` com os argumentos exatos das 4 chamadas da sessão, em que o `significado` vira "gato" e as variantes viram "gato"; com o T09, em que "fotos da viagem para Gramado e Canela" mantém "viagem gramado canela"; e com os casos do corpus. Testes Rust para as iscas `image-capa.png`, `download.png` e `pato.jpg`.

Aceite: com as chamadas da sessão reproduzidas sobre as fixtures, nenhuma das três iscas volta. O T09 da bateria Argus continua achando o arquivo pelo nome.

### F2. Profundidade como filtro

1. **Esquema** (`tools.py`, `buscar_arquivos`): novo campo booleano `recursivo`, descrito como "false = só os arquivos que estão diretamente na pasta; omitido = inclui as subpastas".
2. **Core, decisão.** Em `busca_termos.py`, criar `_SO_RAIZ` e `_COM_SUBPASTAS`, listas fechadas aplicadas a `pedido_dobrado` e montadas com o corpus da F0. Ordem de precedência:
   1. frase da pessoa pedindo subpastas → `true`;
   2. frase da pessoa pedindo só a raiz → `false`;
   3. `recursivo=false` enviado pelo modelo → `false`;
   4. nenhum dos casos → o campo não vai.

   O `true` do modelo nunca anula a frase da pessoa pedindo a raiz. Sem `pasta`, o `false` vale para a raiz de cada raiz padrão. Registrar no diário o evento "Profundidade da busca", com a origem da decisão.
3. **Core, identidade.** `_filtros_busca_no_disco` passa a incluir `recursivo` antes de `significado`. O significado precisa continuar no último campo, porque `_pistas_restantes_no_disco` e `_busca_no_disco_repetida` comparam os filtros com `[:-1]`.
4. **Core, Desktop sem a capacidade.** Sem `buscar_arquivos_profundidade`, o Core não envia o campo, filtra ele mesmo os resultados pelo pai do caminho e registra na cobertura `profundidade: "filtrada_no_core"`.
5. **Desktop.** Acrescentar `recursivo` a `Pedido` e a `Busca`. Com `false`:
   - o walker recebe `max_depth(Some(1))`;
   - Argus, Kensaku, Recoll e Spotlight ficam de fora dessa busca, porque listar uma pasta é barato;
   - todo resultado, de qualquer motor, passa por uma checagem final de que o pai do caminho real é a pasta real pedida.

   A cobertura traz `escopo: {pasta, recursivo}`, e `client_tools()` anuncia `buscar_arquivos_profundidade`.

Testes: em Python, a precedência e as frases do corpus, inclusive os negativos. Em Rust: zero entradas lidas em subpastas (com um contador de entradas no walker); corte por tempo e cancelamento com `recursivo=false`; busca sem o campo continua recursiva.

Aceite: no caso real, a busca do turno 2 sai com `recursivo=false` e não devolve nada de `imagens/`. As buscas dos turnos 1 e 2 têm identidades diferentes, e nenhuma é barrada por repetição.

### F3. Desfecho pela evidência e adoção só por citação inequívoca

**Adoção** (`core/files/ledger.py`):

1. `block()` só grava vínculo quando a mensagem traz o `file_id`, o caminho completo ou o nome completo com extensão (dobrado, com pelo menos 6 caracteres), e esse nome corresponde a um único documento. Criar a ação nova `cited`, com a nota "citado pelo nome completo, caminho ou id". A coluna é `String(24)`, então não há migração.
2. `ancorado()` continua escolhendo o que aparece no bloco "ARQUIVOS DE OUTRAS CONVERSAS" do turno, sem gravar nada.
3. Em `build_views`, `in_session` deixa de contar eventos `adopted`. Os antigos viram histórico e continuam fornecendo apelidos. `cited` conta para `in_session`, mas não para `worked_in_session`, como acontecia com `adopted`. O uso real (`staged`, `saved`, `delivered` etc.) já grava evento com a conversa e continua puxando o arquivo para ela.
4. Revisar cada uso de `"adopted"` no arquivo (`grep -n adopted core/files/ledger.py`), inclusive a consulta perto da linha 712, para que `cited` receba o mesmo tratamento de referência sem movimento.

**Desfecho** (novo `_desfecho_por_evidencia`, em `modules/desktop/busca_visual.py`, chamado de `ai_service.py`):

1. Para `tipo` imagem, vídeo ou áudio com assunto, só contam como achado os itens com evidência do assunto: `nome` literal (F1), `texto_na_imagem`, `visual_local` ou `visual_modelo` (F4). Itens que só têm metadado não aparecem como achado. `_resultado_suficiente_da_busca` segue o mesmo critério e usa o mesmo rótulo de evidência.
2. Sem verificador (Desktop antigo ou `busca_visual.habilitada=false`), o texto diz que o conteúdo não foi conferido e mostra só os acertos de nome, rotulados.
3. `_answer_from_steps` passa a usar esse desfecho também quando há resultados, por `com_desfechos`, como já faz com a cobertura de conjunto. Uma frase de ausência só sai com cobertura completa da modalidade.

| Estado | Texto garantido pelo código |
| --- | --- |
| Imagens confirmadas | Os caminhos confirmados, com o tipo de evidência de cada um. Se a cobertura for parcial, quantas imagens ficaram sem conferir e por quê. |
| Zero, cobertura completa | "Conferi as N imagens de <escopo> e nenhuma mostra <assunto>." Com N = 0: "Não há imagens em <escopo>." |
| Zero, cobertura parcial | "Conferi X de N imagens de <escopo> (<motivo>). Nenhuma das conferidas mostra <assunto>." |
| Sem conferência de conteúdo | "Não consegui conferir pelo conteúdo." Mais os acertos de nome, se houver, rotulados "pelo nome". |

Testes em `tests/files/test_ledger_aneis.py`:
- um pedido por assunto não grava nada;
- o nome completo grava `cited`;
- um `adopted` antigo não põe o arquivo em `in_session`;
- no caso 20cb02b6, o arquivo continua visível no bloco de outras conversas.

Testes do desfecho com os payloads da sessão: a frase "Não encontrei imagens de gato diretamente na raiz" não pode sair sem cobertura visual.

Aceite: em uma conversa nova, "procura por imagens de gato na minha pasta de downloads" não grava nenhuma linha em `file_link` para `gato-siames-deitado.png`. Em seguida, "me manda o gato-siames-deitado.png" acha o arquivo e diz de qual conversa ele veio.

### F4. Verificação visual híbrida

**Helper Swift** `neo-desktop-tauri/src-tauri/macos/NeoImageScan.swift`, compilado pelo `build.rs` como o `NeoNotificationHost`. A saída fica em `target/<perfil>/`, e o binário é localizado por `exe_dir`.

- `--taxonomia` imprime os identificadores de `VNClassifyImageRequest().supportedIdentifiers()`.
- No modo lote, o helper lê JSON lines no stdin (`caminho`, `revisao`, `classificar`, `ocr`, `miniatura`) e responde uma linha por imagem. A linha traz os rótulos com confiança (os 20 primeiros), o texto do OCR quando pedido e a miniatura JPEG em base64 quando pedida, com lado e qualidade vindos do pedido. Em caso de falha, traz `erro`: `ilegivel`, `formato` ou `grande_demais`.
- A miniatura é gerada por `CGImageSourceCreateThumbnailAtIndex`, sem decodificar a imagem inteira. De GIFs e outras animações, só o primeiro quadro é avaliado, com a marca `quadro_unico`.
- O helper roda com um perfil de sandbox de leitura nas raízes, no mesmo modelo de `sandbox_profile` do Argus. O processo é encerrado no prazo e no cancelamento (`kill_on_drop`).

**Desktop**, novo módulo `busca_arquivos/visual.rs`:

1. Entra quando o pedido traz `visual`. Raízes: a `pasta` pedida ou, sem ela, Mesa, Documentos, Downloads e Imagens (D3). Valem as exclusões de sempre, mais `*.photoslibrary` e outros pacotes, e a profundidade da F2. Nesse modo o Argus não entra. A evidência de nome é calculada na própria enumeração, quando todas as palavras do assunto aparecem literalmente no nome.
2. A enumeração é feita uma vez, usa no máximo metade do prazo e aplica os filtros de extensão de imagem, data e `nome`. Ordem: primeiro os nomes com palavra do assunto, depois os arquivos mais recentes. Os tetos são `max_imagens` e `prazo_s`. O que sobrar conta como `pendentes`.
3. O código decide imagem por imagem:
   - se o pedido tem `rotulos` válidos na taxonomia, a confiança do rótulo decide: acima de `limiar_confirma`, confirmada; abaixo de `limiar_descarta`, descartada; no meio, inconclusiva. O OCR não confirma rótulo;
   - sem rótulo válido e com `conteudo`, o texto do OCR, dobrado, precisa conter o literal;
   - sem rótulo válido e sem `conteudo`, todas as palavras do assunto no OCR confirmam por `texto_na_imagem`. Uma imagem que tem só parte delas ganha prioridade para o modelo.
4. As miniaturas das inconclusivas e das não decididas vão no campo `miniaturas`, fora de `resultados`, até `modelo_max_imagens` e `miniaturas_max_bytes`. O teto de 11 KB (`MAX_RESULTADO_BYTES`) vale para o resto da resposta. O total precisa ficar abaixo de 1 MB, o corte do transporte (`MAX_TOOL_RESULT_BYTES` em `ai_agent.rs`).
5. O objeto `cobertura_visual` no resultado traz `enumeradas`, `verificadas`, `confirmadas`, `descartadas`, `inconclusivas`, `pendentes`, `ilegiveis`, `sem_suporte`, `rotulos_invalidos`, `fototeca: "nao_pesquisada"` (D3) e `motivo` quando houver corte. `enumeracao_completa` só é verdadeiro quando todas as raízes do escopo foram enumeradas. A cobertura fica livre de texto de OCR e bytes de imagem.
6. `client_tools()` anuncia `buscar_arquivos_visual` só quando o helper existe e responde a `--taxonomia`.

**Core**:

1. Esquema: novo campo `rotulos_visuais`, descrito como "com tipo imagem e significado, até 3 nomes em inglês, no singular, do que precisa aparecer na imagem (ex.: cat)". O Desktop valida contra a taxonomia; o modelo só propõe.
2. Despacho: com a capacidade, `tipo=imagem` e assunto ou `conteudo`, o Core monta `visual` com `rotulos`, `prazo_s`, `max_imagens`, os limiares e os limites de miniatura de `[busca_visual]`. Já existe precedente: `idade_indice_max_segundos` vai do `neo.toml` nos argumentos.
3. Recepção: em `process_tool_result`, antes de `slog.log_tool_result`, tirar `miniaturas` do JSON. Nada delas pode ir para o diário, os passos, o histórico, os traces ou o catálogo. Conferir também o caminho gRPC que entrega o resultado, para garantir que nenhum log venha antes.
4. Estágio do modelo, em `busca_visual.py`: uma chamada por miniatura, com paralelismo limitado, usando o mesmo provedor do `file_olhar` (`browser_local_vision_model`; ver `_descrever_imagem`). A resposta é um JSON `{"corresponde": "sim"|"nao"|"incerto"}`. `sim` confirma com evidência `visual_modelo`, `nao` descarta, e `incerto` ou falha deixa a imagem inconclusiva. Com `modelo_habilitado=false`, as miniaturas nem são pedidas.
5. O desfecho segue a tabela da F3, com as contagens reais. O diário ganha o evento "Conferência visual", com as contagens, o tempo de cada etapa e quantas imagens foram ao modelo.

**Calibração.** Escolher os limiares de cada rótulo com a parte de validação. Na parte de teste, medir precisão e revocação das categorias usadas, acerto com nome genérico, falsos positivos nos negativos difíceis e latência fria e quente. Os valores finais vão para o `neo.toml`.

Testes:
- a CLI do helper sobre as fixtures;
- Rust com um helper falso, como nos testes de CLI do Kensaku e do Recoll, cobrindo prazo, cancelamento, imagem ilegível, teto de bytes e ordem;
- Python com um provedor falso, cobrindo o estágio do modelo, a retirada das miniaturas antes do log e o desfecho.

Aceite: os casos obrigatórios da matriz passam nas fixtures, e nenhuma linha do diário contém `miniaturas` nem base64 de JPEG (`/9j/`).

### F5. E2E pelo chat e liberação

Injetar os prompts da seção 6 pelo `/v1/input`, cada um em uma conversa nova, exceto os que pedem a mesma conversa. Para cada um, guardar o id, conferir no diário os eventos novos e a resposta final e registrar o resultado na seção 9.

O teste do botão Parar exige a mão do Daniel. Mandar a ele o roteiro: um pedido em `~/Pictures` com `max_imagens` alto, Parar no meio e pedir de novo.

Ao final:
- `plan_phase_update` com os ids das sessões;
- `failure_update` de `fai_20261212_dsvn`, `fai_20261212_cmbq` e `fai_20261202_6gir`;
- remover `~/Downloads/neo-teste-visual/`.

## 5. Constantes novas (`neo-core/config/neo.toml`, seção `[busca_visual]`)

Os valores abaixo são iniciais; a F0 e a calibração da F4 os ajustam. Publicar `shared/ajustes.py` (classe `BuscaVisual`) antes do `neo.toml`.

| Chave | Inicial | Uso |
| --- | --- | --- |
| `habilitada` | `true` | Liga o modo visual no despacho. |
| `modelo_habilitado` | `true` | Envio de miniaturas ao modelo de visão (D1). |
| `prazo_s` | `15` | Prazo do Desktop no modo visual. |
| `max_imagens` | `300` | Imagens conferidas por pedido. |
| `limiar_confirma` | `0.6` | Confiança de rótulo que confirma a imagem. |
| `limiar_descarta` | `0.1` | Abaixo deste valor, a imagem é descartada. |
| `ocr_nivel` | `"rapido"` | `rapido` ou `preciso`. |
| `modelo_max_imagens` | `6` | Miniaturas enviadas ao modelo por pedido. |
| `miniatura_lado_px` | `512` | Lado maior da miniatura. |
| `miniaturas_max_bytes` | `600000` | Soma das miniaturas no resultado. |
| `modelo_paralelo` | `3` | Chamadas simultâneas ao modelo de visão. |
| `modelo_prazo_s` | `20` | Prazo compartilhado pelas chamadas ao modelo por pedido. |
| `limiar_por_rotulo` | `cat=0.25, dog=0.20, penguin=0.60` | Limiares medidos na F4 para os rótulos calibrados. |

## 6. Matriz de aceite e prompts

| Caso | Prompt injetado | Resultado esperado |
| --- | --- | --- |
| Caso real | "procura por imagens de gato na minha pasta de downloads" e, na mesma conversa, "ta nas raiz de downloads" | Turno 1: nenhum candidato por "imagem" e um desfecho com quantas imagens foram conferidas. Turno 2: `recursivo=false`, só a raiz (5 imagens) e "Conferi as 5 imagens da raiz de Downloads e nenhuma mostra gato". |
| Raiz e subpasta | "procura fotos de gato na pasta ~/Downloads/neo-teste-visual" e, na mesma conversa, "só as que estão direto nessa pasta, sem subpastas" | Primeiro: `IMG_0001.jpg` e `sub/IMG_0100.jpg`. Depois: só `IMG_0001.jpg`. `gato.png` e as iscas nunca aparecem. |
| HEIC | "tem alguma imagem de pinguim em ~/Downloads/neo-teste-visual?" | `IMG_0002.heic`. |
| Texto na imagem | "acha o print da fatura da Enel em ~/Downloads/neo-teste-visual" | `print-0001.png`, com evidência `texto_na_imagem`. |
| Palavra sem o animal | O primeiro prompt de "Raiz e subpasta" | `palavra-gato.png` não aparece. |
| Ilustração | "procura um desenho de gato em ~/Downloads/neo-teste-visual" | Caso medido, não obrigatório: `desenho-0001.png`. |
| Regressão por nome | T09 da `bateria-argus-2026-12-12` ("fotos da viagem para Gramado e Canela") | Acha `foto-viagem-gramado-canela.jpg` e diz que o achado veio do nome. |
| Sem pasta | "procura fotos de gato no meu Mac" | Cobertura com Mesa, Documentos, Downloads e Imagens, e a informação de que a Fototeca não foi pesquisada. |
| Ilegível e limite | Fixtures, com `max_imagens` baixo em um teste Rust | `corrompida.jpg` em `ilegiveis`, o corte declarado e nenhuma frase de ausência. |
| Modelo desligado | Teste com `modelo_habilitado=false` | As inconclusivas aparecem declaradas, e nenhuma miniatura é pedida. |
| Adoção | Conversa nova: "procura por imagens de gato na minha pasta de downloads"; depois, "me manda o gato-siames-deitado.png" | No primeiro pedido, zero linhas em `file_link` para o PNG. No segundo, o arquivo é achado e a resposta diz a conversa de origem. |
| Desktop antigo | Teste Python sem as capacidades novas | O pedido sai sem `recursivo` e sem `visual`, a profundidade é filtrada no Core e o desfecho diz "Não consegui conferir pelo conteúdo". |
| Parar | Roteiro manual do Daniel | A busca encerra, o helper é morto e a busca seguinte roda. |

Critérios gerais:
- zero entradas lidas fora do escopo pedido;
- zero adoções por palavra;
- zero frases de ausência com cobertura parcial;
- nenhum dado de imagem no diário;
- a bateria Argus sem regressão (`python3 -I bateria.py casos.tsv resultados-visual.tsv`, na pasta da bateria).

## 7. Como trabalhar

- **Salvar no neo-core é publicar em produção** (Mutagen com `--reload`), e salvar um `.rs` faz o `tauri dev` recompilar e reiniciar o app. Desenvolver em uma cópia no scratchpad, testar lá e publicar tudo de uma vez, com `cmp` de três vias, como descrito na memória `neo-dev-em-copia-no-scratchpad`. Nunca rodar `tauri build`.
- Testes: `cd neo-core && ./.venv/bin/python -m pytest -q`. Para o Rust, na cópia: `CARGO_TARGET_DIR=<repo>/neo-desktop-tauri/src-tauri/target cargo test --lib`.
- Diário: `ssh contabo-neo 'docker exec neo-core cat /app/logs/session-<id>.md'`. Antes de injetar um prompt, conferir em `~/.neo/desktop-dev.log` que não há turno rodando, porque a injeção troca a conversa que está na tela.
- Coordenação: antes de editar, rodar `git status` e `git diff` nos arquivos da busca.
  - A sessão `ses_20261212_5q5f` (Codex) mexe no roteamento do Argus e pode aposentar `compatibilidade.rs`.
  - A falha `fai_20261212_4i5g` mexe na guarda de repetição, no mesmo bloco do despacho.
  - O prompt `~/.neo/prompts/2026-12-12-neo-correcoes-busca-local.md` (N1) pediu as sondagens por termo isolado que a F1 restringe.

  Não desfazer trabalho de outras sessões.
- Commit por fase só quando o Daniel pedir, e nunca push.
- Zion: `plan_phase_update` em cada fase, com evidência; `failure_update` nas três falhas; `session_checkpoint` ao parar.

## 8. Fora do escopo

- Acesso à Fototeca pelo PhotoKit.
- Cache ou índice de rótulos (D5).
- Conferência do conteúdo de vídeo e áudio. A F3 cobre só o rótulo honesto da evidência.
- Reconhecimento de pessoas e rostos.
- PDF digitalizado sem camada de texto.

## 9. Medições

### F0 em 12/12/2026

| Linha de base pelo chat | Sessão | Observações |
| --- | --- | --- |
| Downloads, depois só a raiz | `7a1b6cc5-b1a1-4e06-83f2-c8331bf8b7cb` | 18,1 s e 10,0 s. O Desktop devolveu 9 caminhos de `imagens/` sem evidência nos acertos da terceira chamada do primeiro turno. Na busca pela raiz, devolveu `imagens/download.png` e `imagens/download (1).png`. A resposta reconheceu que estavam na subpasta. |
| Fixtures, depois sem subpastas | `596d564e-0237-479c-a77e-c4f79f24d754` | 8,0 s e 11,0 s. A primeira resposta trouxe `gato.png`, `palavra-gato.png` e `sub/image-capa.png`. A segunda listou apenas os dois primeiros. As duas fotos de gato com nome genérico ficaram de fora. |

Cada sessão gravou uma linha `adopted` para `gato-siames-deitado.png`. O diário anterior `d1c0cd76-da80-44e8-b824-b0b319a4562c` registra a frase de ausência do caso original. A nova linha de base mostra que a resposta varia mesmo quando o Desktop continua devolvendo os arquivos errados.

**Corpus de profundidade.** A consulta por palavras e expressões retornou 18 mensagens no Postgres, com duplicatas. A leitura encontrou 4 pedidos de busca na raiz, 2 pedidos explícitos de recursão e 12 ocorrências sem filtro de profundidade para busca. Os gatilhos observados para raiz foram “tá na(s) raiz de”, “olha de novo na raiz do” e “só as que estão direto nessa pasta, sem subpastas”. Para recursão apareceu “contando as subpastas”. “Dentro da pasta” indica escopo, “direto na minha máquina” indica onde executar e “deixar na raiz” indica destino de escrita. Menções a arquivos que já estão na raiz e usos figurados de “raiz” também ficam fora. Usar essas ocorrências e acrescentar “raiz quadrada” e “raiz do problema” como negativos sintéticos na F2.

**Corpus de termos.** A leitura dos 1.949 diários encontrou 455 chamadas de `buscar_arquivos`. Quatro tinham argumentos truncados ou ilegíveis no diário. Entre as 257 chamadas legíveis com assunto ou variantes, 102 (39,7%) tinham pelo menos um termo da tabela preliminar de ruído. Foram 96 com termo de tipo, 17 com termo de pasta ou componente do caminho e 12 com termo de localização. As contagens se sobrepõem. Bateram 20 chamadas de imagem, com “imagem”, “foto”, “fotos” e “imagens” entre os termos mais comuns.

**Prazo da client tool.** O handler gRPC recebe o resultado no mesmo stream e não aplica prazo próprio enquanto aguarda a próxima mensagem do Desktop. O cliente suspende o limite de 90 s de silêncio enquanto executa a client tool, sob o limite total de 60 min. Os 330 s descrevem a tolerância aproximada à inatividade durante processamento no Core (240 s de progresso mais até 90 s de silêncio). Um orçamento visual de 15 s consome cerca de 4,5% desse valor de referência.

**Artefatos locais.** `~/.neo/prompts/busca-visual-2026-12/` contém os scripts, `sessoes-base.tsv`, `corpus-termos.tsv` e as medições por imagem. As 11 fixtures rotuladas estão em `~/Downloads/neo-teste-visual/`. A calibração está fora dessa pasta, com 32 exemplos em `validacao/` e 33 em `teste/`. São 48 fotos de animais do Wikimedia Commons, 16 imagens de texto geradas com Pillow e a zebra HEIC do macOS.

**Acesso a Imagens.** O Desktop encontrou um PNG sintético por nome em `~/Pictures` com a permissão atual e o turno terminou em 6,0 s. Sessão `8ef4f0d3-882d-49ed-b42b-9edfbd0882bd`. O PNG temporário foi removido.

**Tempos no Mac arm64.** Mediana e p95, em ms, nas 65 imagens de calibração. A primeira passagem abre cada arquivo pela primeira vez dentro do processo, com o cache do sistema no estado corrente. A passagem quente repete os mesmos arquivos no mesmo processo.

| Etapa | Primeira passagem p50 / p95 | Quente p50 / p95 |
| --- | ---: | ---: |
| ImageIO, miniatura de 512 px | 4,5 / 7,5 | 4,5 / 7,0 |
| Classificação | 9,8 / 37,3 | 9,7 / 36,0 |
| OCR rápido | 19,6 / 33,6 | 18,2 / 30,8 |
| OCR preciso | 45,7 / 87,7 | 39,8 / 82,5 |

Uma rodada anterior com as fixtures levou 27,8 s na primeira chamada do OCR preciso e 67,3 ms na mediana da primeira passagem dessa etapa. As duas fotos com nome genérico pontuaram 0,861 e 0,873 para `cat`. O pinguim HEIC pontuou 0,979 para `penguin`. Os dois níveis de OCR leram o texto das 16 imagens sintéticas após dobrar caixa e acentos e ignorar pontuação. Na fixture da fatura, o OCR rápido leu “Fatura Enel” e errou a barra da data.

**Limiar inicial.** Com 0,6, a validação confirmou 4/6 gatos, 2/6 cães e 5/6 pinguins. Nenhuma imagem de outra classe alcançou esse limiar para esses três rótulos na amostra. O catálogo local tem 1.303 identificadores e inclui `cat`, `dog` e `penguin`. `duck` e `mallard` estão ausentes. Dois positivos da validação, um cão e um pinguim, tiveram pontuação abaixo de 0,1 para o próprio rótulo. A F4 deve verificar o risco de descartar positivos com esse limiar e com rótulos ausentes dos 20 retornados, antes de habilitar o descarte automático. Os limiares finais e as métricas da F4 ficam para a calibração do fluxo implementado.

### F1 em cópia isolada

O Core saneia assunto e variantes antes do despacho. O Desktop confere termos curtos no nome real e exige ocorrência literal para marcar evidência de nome. A bancada com o Argus empacotado rejeitou as três iscas e encontrou o arquivo do T09 com evidência `nome`. A suíte Rust passou com 268 testes e 30 ignorados, e o T09 isolado passou ao executar o teste ignorado explicitamente. A suíte Python teve as mesmas 25 falhas e 10 erros da cópia de base. A cópia com a F1 teve 8.541 testes passando. A F1 segue no scratchpad para publicação coordenada. Os arquivos de teste gerados pelo protótipo Swift são todos sintéticos ou de fontes públicas, exceto as imagens de exemplo que vêm com o macOS.

### F2 em cópia isolada

O pedido da pessoa decide a profundidade antes das guardas de repetição. O replay com “ta nas raiz de downloads” mudou a identidade da busca mantendo o assunto “gato” e despachou a consulta mesmo após resultados recursivos repetidos. O novo Desktop recebe `recursivo=false`. Para Desktop antigo, o Core filtra pelo pai do caminho antes do diário e da retomada e registra `filtrada_no_core` com cobertura parcial.

O teste do walker usou uma pasta com um PNG direto, uma subpasta e mais 12 PNGs dentro dela. A busca restrita visitou três entradas, contando a própria pasta, e devolveu apenas o PNG direto. Sem o filtro, devolveu os 13 PNGs. A bancada também conferiu o pai canônico, o término por prazo ou cancelamento, a evidência literal de nome e a comparação de texto com caixa e acentos exatos.

Passaram 98 testes Python focados, 272 testes Rust e o T09 isolado com o Argus empacotado. Na suíte Python completa passaram 8.565 testes. As 25 falhas e os 10 erros correspondem aos mesmos testes da cópia de base. A F2 segue na mesma cópia isolada da F1. A confirmação no Desktop de produção fica para a bateria de chat da F5.

### F3 em cópia isolada

No replay do caso do gato siamês, o pedido de busca por assunto deixou o catálogo sem vínculos novos. O pedido com o nome completo registrou um único `cited`, inclusive após a repetição do pedido, e o recibo da entrega informou a conversa de origem. A consulta ao registro preserva o movimento original de um documento citado que já saiu da janela de 72 horas. O caso do template de Matéria de Exemplo continua exibindo as questões do sistema no bloco de outras conversas quando o assunto as menciona.

O Core retira candidatos sem evidência antes de formular a resposta e de autorizar o uso dos caminhos. No replay da guarda de repetição, os nomes de metadado da sessão original renderam “Não consegui conferir pelo conteúdo.” Um nome literal entra rotulado como “pelo nome”. Na cobertura visual parcial, a frase de ausência vale apenas para as imagens decididas. A verificação completa depende de `enumeracao_completa` e das contagens de decisões da F4.

A suíte Python completa da F3 teve 8.592 aprovações e as mesmas 25 falhas e 10 erros da linha de base, conferidos por ID de teste. Das suítes focadas, passaram 651 testes de busca e arquivos, e um reteste de 120 casos após o ajuste final do desfecho e da voz.

### Início da F4 em cópia isolada

O `build.rs` compila o helper `NeoImageScan`. Ele lê pedidos JSON por linha, responde com a revisão recebida, usa o primeiro quadro para classificação e OCR, e só codifica JPEG quando o pedido inclui dimensão e qualidade. O OCR marca se precisou truncar o texto. A opção `--taxonomia` devolve os 1.303 identificadores do Vision como JSON.

O teste de CLI validou as fotos de gato, o pinguim HEIC, a fatura Enel, a miniatura JPEG, a imagem corrompida, um GIF animado, o teto de tamanho e um pedido inválido. A seção `[busca_visual]` e seus padrões já estão na cópia. Passaram os 10 testes de ajustes e os 272 testes Rust. Faltam o sandbox e o ciclo de vida do helper no Desktop, a integração da conferência local e o estágio do modelo no Core.

### F4 integrada em cópia isolada

O Desktop anuncia `buscar_arquivos_visual` depois de conferir a taxonomia no sandbox. A busca visual enumera as pastas uma vez, aplica profundidade, tipo, data e nome, e autoriza o scanner a abrir somente os arquivos selecionados. O Vision precisa ler a entrada do diretório do executável na inicialização. O perfil libera essa entrada, os recursos do sistema e uma pasta temporária por processo. Prazo e cancelamento encerram o helper.

O Core envia o contrato apenas ao Desktop que anuncia a capacidade. A confirmação usa classificação local para assuntos que correspondem ao rótulo e OCR para texto. Um rótulo genérico deixa pedidos com atributos específicos para a conferência complementar. A nota de cobertura identifica a Fototeca e informa quando só o primeiro quadro foi examinado. O Core retira o campo `miniaturas` antes do diário e da retomada. O teste com o diário real e provedor simulado verificou a ausência da imagem nos dois pontos. Quando habilitada, a conferência envia até seis miniaturas com três chamadas simultâneas e prazo total de 20 s. Resultados incertos e chamadas que expiram preservam a cobertura parcial.

**Calibração com o helper no sandbox.** A validação usou 32 imagens para escolher os limiares. A parte de teste usou outras 33. O rótulo ausente ou com confiança baixa permanece inconclusivo por padrão. A confirmação e o descarte remoto continuam sujeitos ao teto do modelo.

| Rótulo | Limiar local | Positivos encontrados na validação | Positivos encontrados no teste | Falsos positivos no teste |
| --- | ---: | ---: | ---: | ---: |
| `cat` | 0,25 | 5/6 | 5/6 | 0 |
| `dog` | 0,20 | 5/6 | 2/6 | 0 |
| `penguin` | 0,60 | 5/6 | 6/6 | 0 |

Na medição sequencial de classificação mais OCR rápido, o p50/p95 foi de 72,6/108,0 ms na primeira passagem e de 69,9/103,1 ms na segunda. A primeira passagem usou o cache corrente do sistema. A lista de 65 imagens e o resultado por imagem estão no conjunto de calibração e em `/tmp/neo-busca-visual.na2lfC/calibracao-f4.jsonl`.

A bancada isolada conferiu a foto de gato na raiz, a foto adicional com recursão, o pinguim HEIC, a fatura Enel, as iscas por nome, a imagem corrompida, o teto de miniaturas e a recusa de leitura fora do escopo. O T09 preservou o achado pelo nome no fluxo visual e no Argus. Passaram 275 testes Rust e as duas bancadas explícitas. Passaram 129 testes Python focados e 8.599 na suíte completa, com as mesmas 25 falhas e 10 erros da linha de base, comparados por ID de teste. Publicação, execução pelo chat com o provedor configurado e teste do botão Parar integram a F5.

### F5 iniciada após publicação

A publicação aplicou a cópia isolada após comparação de três vias. O Core carregou a seção visual e o Desktop recompilou o helper. Os 129 testes Python focados passaram no repositório publicado.

| Caso pelo chat | Sessão | Resultado |
| --- | --- | --- |
| Fixtures e refinamento à raiz | `5d5e46d3-4722-4433-b2dc-b11dc0f14666` | As duas fotos de gato foram confirmadas localmente. O refinamento excluiu a subpasta. O modelo confirmou a ilustração. A imagem corrompida ficou como ilegível. |
| Downloads e “quero que ache mais” | `ee377634-9f6d-46cf-ace0-fdc7b478da26` | Primeiro turno encontrou as duas fotos e a ilustração. No segundo, houve duas buscas e a resposta repetiu a ilustração, sem acrescentar um resultado. A cobertura ficou parcial pelo prazo e pelo teto do modelo. |
| Pinguim HEIC | `72be55f0-b845-4c9f-9fdc-6566baede590` | `IMG_0002.heic` confirmado pelo Mac. |
| Fatura Enel | `ebab252c-13c3-465d-aac8-ac371d9fd6a0` | `print-0001.png` confirmado pelo texto na imagem. |

Os quatro diários registram a capacidade visual e nenhum contém o campo de miniaturas ou base64 JPEG. O segundo turno de Downloads mostra que “ache mais” ainda pode repetir uma imagem anterior quando as buscas ficam parciais. Falta investigar continuidade/paginação de uma busca visual e executar os demais casos da matriz, inclusive o teste manual de Parar.

### Prioridade ao Argus

Quando o Argus encontra uma imagem pelo nome, a resposta começa pelo candidato e oferece a conferência visual como próximo passo. O caminho segue disponível para o cartão “Mostrar no Finder”, e o texto deixa claro que a correspondência veio do nome.

O caso de regressão começou com uma busca visual parcial e terminou com uma listagem de imagens por tipo. O arquivo procurado aparecia entre os metadados da listagem, junto de ícones sem relação com o assunto. O teste em `tests/files/test_local_file_tools.py` reproduz o despacho e a volta da ferramenta, cobre o acerto pelo nome, a reserva visual com cobertura parcial, o pedido só pelo nome e o cancelamento. A bancada também executou o Argus instalado sobre uma pasta temporária com `gato-siames.png`, `gatopardo.png` e `pato.png`. O Neo apresentou apenas o acerto pelo nome e encerrou antes da etapa visual. A reprodução usa nomes de arquivos sintéticos e a resposta do CLI, com a projeção dos campos do Desktop no teste. Falta validar o fluxo completo pelo chat após a publicação.

## 10. Referências no código

- Core: [despacho de `buscar_arquivos`](../modules/desktop/ai_service.py#L18965) · [`_preparar_busca_por_significado`](../modules/desktop/ai_service.py#L5342) · [`_filtros_busca_no_disco`](../modules/desktop/ai_service.py#L5372) · [`_busca_no_disco_repetida`](../modules/desktop/ai_service.py#L5420) · [`_desfecho_da_busca_local`](../modules/desktop/ai_service.py#L2655) · [`_resultado_suficiente_da_busca`](../modules/desktop/ai_service.py#L2682) · [`_answer_from_steps`](../modules/desktop/ai_service.py#L20360) · [log do resultado em `process_tool_result`](../modules/desktop/ai_service.py#L20494) · [esquema da tool](../modules/desktop/tools.py#L263) · [`BuscaArquivos` em ajustes](../shared/ajustes.py#L2360) · [visão do `file_olhar`](../core/files/executor.py#L410)
- Catálogo: [`ancorado`](../core/files/ledger.py#L291) · [`in_session`](../core/files/ledger.py#L455) · [`render_block`](../core/files/ledger.py#L579) · [`block`](../core/files/ledger.py#L836)
- Desktop: [`Pedido`](../../neo-desktop-tauri/src-tauri/src/services/busca_arquivos.rs#L36) · [tetos e prazos](../../neo-desktop-tauri/src-tauri/src/services/busca_arquivos.rs#L22) · [`Busca`](../../neo-desktop-tauri/src-tauri/src/services/busca_arquivos.rs#L344) · [walker](../../neo-desktop-tauri/src-tauri/src/services/busca_arquivos.rs#L875) · [`name_terms`](../../neo-desktop-tauri/src-tauri/src/services/busca_arquivos/argus/compatibilidade.rs#L332) · [raízes padrão](../../neo-desktop-tauri/src-tauri/src/services/busca_arquivos/argus.rs#L304) · [sandbox do Argus](../../neo-desktop-tauri/src-tauri/src/services/busca_arquivos/argus.rs#L641) · [`client_tools`](../../neo-desktop-tauri/src-tauri/src/services/file_ops.rs#L1078) · [helper Swift no build](../../neo-desktop-tauri/src-tauri/build.rs#L18) · [teto do transporte](../../neo-desktop-tauri/src-tauri/src/services/ai_agent.rs#L40)
