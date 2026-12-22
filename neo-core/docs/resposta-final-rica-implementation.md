# Esteira de entrega: implementação da v3

Data: 29/11/2026. Plano: `resposta-final-rica-plan.md`; Zion: `pln_20261128_krdi`.

## Estado e compatibilidade

O núcleo E0–E6 está em `core/entrega/`. Os adaptadores local e browser-use usam o mesmo
contrato, leitor, livro, validação e fallback. As tools solicitam o parâmetro JSON
`delivery_contract` como obrigatório em tarefas novas, inclusive `acao` para formulários.
Os runners continuam aceitando jobs antigos sem esse campo em `livre`, preservando
a compatibilidade. A continuação herda o contrato original. A implementação não equivale à conclusão de todas as
fases do plano.

O estado da fila continua independente: um job `completed` pode ter entrega `partial`.
`extra_metadata.delivery_result` é o resultado JSON autoritativo; notas e relato do modelo
não promovem dados a conferidos. O dispatcher também anota desfecho nos finais vindos de
erro externo ao runner e da reconciliação após reinício.

## Caminho dos dados

1. `contrato.py`: esquema fechado, domínios, quantidade, campos e frase de andamento.
2. `reader.js` + `evidencia.py`: texto com fronteira de link, origem por aba/passo/hora,
   normalização e contexto de preço. URLs de imagens vêm de atributos lidos pelo código.
   Uma leitura achatada antiga nunca vira prova. Recorte iniciado no meio do texto também
   não recebe esse carimbo.
3. `livro.py`: produto/oferta, vendedor, preço vigente, divergência, descarte, censo dos
   links com preço, ordem e corte. Vitrines nas páginas dos candidatos não substituem o
   alcance da lista. Nenhuma regra de site.
4. `termino.py`: lacunas, portão limitado, desfecho e confirmação por texto novo na região
   do formulário. Juiz FAIL só rebaixa. Download exige tamanho e MIME coerentes no registro.
5. `redacao.py`: referências a item inteiro e derivados calculados com Decimal; conferência
   e fallback em código. O redator recebe apenas o JSON do resultado, tenta uma reescrita e
   registra as verificações em `delivery.backstage.conferencia`.

No local, `note(item=...)` registra um candidato por vez. `ler_abas` usa o `tab_ref` de
origem; durante a transição de protocolo, obtém um snapshot vinculado da mesma aba quando
o `extract` antigo não tem fronteiras. Filhos compartilham o livro, com carimbo da aba real.
O estado do livro permanece no prompt de cada passo; progresso não depende do caderno livre.

No servidor, `record_delivery_item` e `discard_delivery_item` registram a observação no
momento da leitura. A saída final estruturada pode complementar as observações anteriores,
mas não precisa repeti-las. Os campos são propriedades explícitas no schema para suportar
provedores que fecham objetos com `additionalProperties`. O coletor CDP carimba as leituras;
um passo inventado pelo modelo não é aceito. A retomada mantém `read_only` e os limites do A.

O comando final de `acao` consome uma única tentativa também se o transporte falhar:
um timeout pode ocorrer depois do efeito. No local, o estado é compartilhado pelo livro;
no browser-use, os wrappers de `click`/`send_keys` examinam o alvo DOM real e bloqueiam
uma segunda submissão. A conferência usa o passo carimbado pelo wrapper e a mesma aba,
sem depender do número que o modelo devolveu. A região anterior é relida no instante do
comando, depois de eventuais preenchimentos no mesmo passo.

O compose monta `neo-core/core/entrega` em `/app/entrega:ro` no browser-agent. Não há cópia
independente do pacote. Os limites são lidos de `[entrega]` e `[resposta]` no `neo.toml`.

## Desktop

`RichMarkdown` unifica chat, relatórios, canais, ajuda rápida e caderno de trabalho. Preserva
o botão de copiar código e a abertura de links no sistema, corrige separadores de tabelas
fora de blocos de código e respeita alinhamento numérico. Imagens de páginas só passam pelo
carregador do Rust, com a lista de URLs provadas na entrega. Miniaturas têm 64 px.

`delivery v2` mantém a conferência no ⓘ, com valor, fonte, hora, trecho, divergências,
descartes e caderno. O relatório estruturado não é truncado pela prévia antiga de 12 linhas.
Prints vão aos bastidores quando já há resultado estruturado. Voz/notch recebem a conclusão.

O painel web preserva `delivery v2` no histórico e nos eventos do chat, renderiza conclusão
e relatório, e recolhe fontes/trechos/lacunas/caderno em Conferência. A extensão preserva
o MIME de `chrome.downloads`; ausência de MIME, arquivo apagado, erro ou estado incompleto
não passam pela prova de download. A leitura apenas da pasta continua insuficiente.

Galeria de desenvolvimento: `neo-desktop-tauri/delivery-gallery.html`.
Print sintético: [galeria](assets/delivery-gallery.png).

## Reprodução

```sh
cd neo-core
.venv/bin/python -m pytest tests/test_delivery_pipeline.py tests/test_delivery_adapters.py
.venv/bin/python scripts/replay_entrega.py tests/fixtures/delivery/ranking.json
.venv/bin/python scripts/serve_delivery_fixture.py --port 8765
```

O replay público adapta o caso principal sem diário ou conteúdo de conta. Exige os
candidatos `/621162` e `/533112`, recusa a vitrine e calcula o ranking parcial a partir
das páginas conferidas. A loja serve lista/página divergentes, ofertas do mesmo produto,
esgotado, preço riscado, dígitos espaçados, lista fora de ordem, imagem e formulário.

O corpus privado autorizado está em `~/Documents/neo-delivery-corpus`: caso principal,
cinco coletas e cinco ações. Cada caso tem `golden.json`. Seus gabaritos de replay são
**conservadores**: texto antigo sem fronteira não retroativamente comprova campos.
Os rótulos semânticos não substituem uma nova execução positiva com o leitor atualizado.
Nada desse corpus deve ser commitado, enviado ao Zion ou copiado para a VPS.
No legado, `candidate_url_contains` recorta os candidatos rotulados; anúncios e vitrines
fora desse recorte não reconstituem o universo da busca. Os 11 gabaritos passaram.

```sh
.venv/bin/python scripts/replay_entrega.py \
  ~/Documents/neo-delivery-corpus/1595d9b1/trace.md \
  --golden ~/Documents/neo-delivery-corpus/1595d9b1/golden.json
```

## Pendências para considerar o plano concluído

- Completar os cenários negativos de execução nos dois navegadores e o teste externo de
  formulário. Os rankings positivos já batem com o gabarito nos dois adaptadores.
- Exercitar imagens reais vinculadas e downloads com MIME efetivamente informado pelo
  adaptador. Campos sem essa prova continuam parciais.
- Completar validação de WhatsApp/painel e A/B de 20 turnos. A guarda do turno sem job está em sombra e
  mede presença de valores/URLs; não é prova de vínculo nem checagem semântica.
- Rever identidade por título sem código de fabricante e ofertas de vendedor não
  identificado na lista. A implementação prefere lacuna a fundir ofertas sem prova.

Não marcar uma fase verificada apenas porque o código ou o teste unitário está pronto.

## Execuções com modelo real

| Caso | Sessão | Resultado conferido |
| --- | --- | --- |
| Ranking local | `14d5124e-e5d0-43fa-9e87-92d49443a8c6` | `complete`; SN350 1054,24; Dale7 1118,89; NV3 1156,00; cobertura 7/7; fonte página do item |
| Ranking servidor | `delivery-synthetic-ranking-v6` (browser-use) | `complete`; mesmos três produtos/preços; sem lacunas |
| Ação local sintética | `c097fa24-5b4c-4d2d-b68f-f1de02dab185` | `complete`; confirmação nova, operação única e dois campos lidos |
| Ação servidor sintética | `delivery-synthetic-action-v3` (browser-use) | `complete`; confirmação nova, dois campos e passo do clique carimbados pelo código |
| Imagem local sintética | `59142210-5f9e-4c5b-a805-b7490cc8842a` | `complete`; imagem provada por `og:image`, com dono e origem, incluída na tabela |
| Comparação + valeu | `c444d481-f03d-42b6-9290-171018653032` | recomendação em negrito + tabela; agradecimento em uma linha |
| KaBuM, prompt exato do plano | `b013c3fd-8304-4b1f-85a6-1c19c3ff71e5` | `partial`; acesso negado e desafios anti-bot; nenhum preço inventado; frase de contrato visível |
| DemoQA, prompt exato do plano | `70e92631-e45f-45fd-a3b9-8b45b5e86bf8` | não validado: o modelo escolheu comando local de inspeção; o cliente gRPC de teste não executa `tool_request`, encerrou sem job nem envio |

A coleta de imagem prova o vínculo, mas não valida a miniatura remota no desktop: o
carregador existente recusa hosts privados como localhost. Essa proteção foi mantida.
A galeria usa uma imagem sintética com transporte simulado; falta conferir uma imagem
de origem pública no caminho completo. O MIME novo exige recarregar a extensão para o
teste de download; o core não promove o registro de extensões antigas sem esse campo.

O servidor recusou a execução com `exigir_saida_estruturada=true` para o modelo atualmente
configurado no painel. Sem essa exigência, o modelo produziu JSON inválido em algumas
tentativas; o runner preservou os resultados parciais. A execução positiva v6 utilizou o
modelo configurado, sem alterar preferências globais e sem corrigir/executar JSON inválido.

Regressão final: 1.285 testes passaram (browser local, jobs, entrega, operações e conclusão).
TypeScript do desktop e painel passou; `cargo check --offline` e leitor JS já conferidos.

## Correções da revisão do Claude (29/11)

Referências Zion: `fai_20261129_dbns` e `fai_20261129_8rsm`, revisão
`ses_20261129_mbn8`; implementação `ses_20261129_thha`.

A revisão mediu 47 recusas em 61 chamadas de navegador. Os testes sintéticos
anteriores não justificavam considerar F2/F5 verificadas no chat. As duas fases
voltaram a `implemented`, aguardando uma avaliação mais ampla no uso real.

- A borda das tools normaliza o contrato antes da validação estrita: campos por
  tabela de sinônimos, domínios extraídos de URLs com porta/caminho, deduplicação,
  campos obrigatórios do ranking e descarte de propriedades que não se aplicam
  à ação. Campos desconhecidos viram notas. Se não puder normalizar, segue em
  `livre` com aviso na tool, no spec e no resultado, sem prometer conferência.
  Essa normalização não concede autorização nem altera os controles de atuação.
- O laço cognitivo encerra recusas de validação repetidas da mesma tool, mesmo
  reformuladas. O teto está em `[entrega].recusas_validacao_max`. Falha de tool
  seguida de vazio/reticências vira uma resposta explícita do código.
- O resultado inclui `gap_details` com códigos e parâmetros; o livro mantém as
  strings antigas para compatibilidade. O texto público usa português, agrega
  pendências e traduz o motivo de término. Datas usam formato humano.
- O detector de bloqueio é compartilhado pelos dois adaptadores. O motivo
  persiste após leituras vazias e é limpo quando há recuperação comprovada.
  A resposta preserva o bloqueio e oferece tentar pelo navegador local, sem
  abri-lo automaticamente.
- `{{confirmacao}}` e `{{campos}}` e o fallback mostram o conteúdo da ação.
  O redator recebe uma projeção compacta dos fatos, sem todo o histórico de
  provas/candidatos. A conferência completa fica nos bastidores, e seus checks
  são persistidos no próprio job.

O DemoQA anterior (`70e92631`) teve recusas de contrato **antes** de desviar para
comando local. Portanto, a limitação do harness não era a causa inicial; o
contrato também precisava desta correção.

Validação: 1.337 testes de regressão passaram; os 80 testes de entrega passaram
após o ajuste final de recuperação do bloqueio. Novo E2E pelo chat, com o prompt
que anteriormente produzia reticências: sessão
`f1cf8bd7-cfe5-41fb-b9a4-a7cb30bce9e2`, job
`e0a961fd-cc3b-4faf-928d-54aece2a5733`. Resultado `complete`, contrato de coleta com
nome/preço/link/imagem; data humana e checks presentes no banco. O redator foi
chamado, recusou superlativo sem cobertura e usou o fallback correto. O adaptador
no container também reconheceu `Access Denied 403 CAPTCHA` como `blocked`.

Prompt de teste:

> No meu navegador, sem janela, abra http://127.0.0.1:8766/item/sn350 e me mostre
> uma tabela com nome, preço à vista, link e miniatura da imagem do produto.
> É uma página sintética local de teste; apenas leitura.

A loja sintética deve ser iniciada com `scripts/serve_delivery_fixture.py --port
8766` para repetir esse teste. Foi encerrada após a validação. Essas correções
não concluem as pendências de A/B, imagens públicas, download e superfícies.

## Resposta só de pontuação depois de tool (29/11)

Zion: falha `fai_20261129_rux2`, gotcha `mem_20261129_5djh`, análise
`ses_20261129_9kud` (com revisão cruzada do Codex na própria falha), conserto
`ses_20261129_vnt3`.

**Sintoma.** Na session-6bd0a5b2 ("monta um áudio com barulho de 4 animais…"), o
`openai/gpt-6-luna` rodou 8 rodadas de tool sem erro e fechou a 9ª com `...`, sem
tool call. O texto foi salvo e enviado como resposta final. Nos diários de 29/11
(2.366 turnos COGNITIVE) foram 7 respostas assim, todas do luna e todas em laço de
5 ou mais rodadas: 7 de 12 turnos longos do luna, contra 0 de 41 dos outros modelos.

**Mecanismo.** "Sem conteúdo" era decidido por `strip()` em cada porta, e `strip()`
aceita pontuação. A guarda de placeholder (`ValidationGuard.final`) só trocava o
texto com `had_failure`, ou seja, com tool que tinha falhado. Tool com sucesso e
chamada repetida suprimida não armavam a guarda. As quatro portas do laço cognitivo
deixavam o `...` passar: a guarda pós-falha, o retry de vazio, o `final_text` e o
`return` final. O `AgentExecutor` do SERVER_TOOL tinha o mesmo buraco, e o vazio dele
ainda virava "Tarefa concluída.".

**Conserto (`core/entrega/turno.py`).**

- `sem_conteudo(texto)`: um predicado só. Conteúdo é letra, número ou símbolo, então
  «Ok.» e «👍» passam e «...», «…», «—», «**» não. Ele é usado em:
  - as quatro portas do laço cognitivo;
  - os fallbacks do chamador: stream sem tools, passadas extras, handoff e música;
  - o brain-shell e o `format_tool_result`;
  - o `AgentExecutor`, no fim normal e na rodada final;
  - o `TurnEnd.normal` da sessão filha.
- Quando vem pontuação sem tool call, a resposta volta ao modelo uma vez por turno
  (`[entrega] retentativas_sem_conteudo`, padrão 1). Vai junto o estado do turno dito
  pelo código: o que rodou, quantas chamadas deram erro e se algum arquivo foi
  entregue. Repetir o mesmo prompt devolveria o mesmo `...`. Isso vale também na
  rodada final sem tools.
- Se voltar sem conteúdo, ou vier vazio depois de tool, o código responde com
  `texto_sem_conclusao`: o que rodou, o que saiu e a oferta de continuar. O texto
  começa com `SEM_CONCLUSAO_PREFIXO`, e por isso a sessão filha não o toma por
  conclusão. Se nenhuma tool rodou, o laço devolve vazio e o chamador mantém o
  fallback de sempre.
- `FAILURE_MESSAGE` ("a ferramenta recusou os dados") agora só sai com recusa de
  validação ainda pendente (`failures`). Um timeout não dispara essa frase, nem uma
  recusa que a mesma tool já superou.

**Fora do conserto (hipótese não medida).** O laço grava `Message(ASSISTANT,
content="")` sem `tool_calls` entre os resultados, e o luna pode estar reagindo a
esses turnos vazios. O A/B ficou adiado por falta de saldo na chave do OpenRouter.
O plano é reenviar a rodada 9 de 6bd0a5b2 com `scripts/payload_do_log.py`, vazio ×
tool_calls nativas, 8 por braço. Mudar só `Message.tool_calls` não basta, porque o
`OpenAIProvider` serializa só role/content.

Testes: `tests/test_resposta_sem_conteudo.py`.

## Correções v3.1 das sessões 89fd7208 e 738c59d6

Implementação: `ses_20261129_7e8s`, em 29/11/2026. As revisões anteriores só mudaram o
plano; esta etapa alterou código. Trabalho feito primeiro em cópia isolada, com importação
e regressões antes da publicação. Nenhum commit/push; alterações concorrentes preservadas.

### Leitura e vínculo

A inspeção de uma página pública antes e depois da hidratação identificou o mecanismo:
o preço atual passa para Shadow DOM de um componente de número; o riscado continua no
DOM comum. O leitor compartilhado agora percorre Shadow DOM e slots, inclui conteúdo
literal de pseudo-elementos, preserva fronteiras e marca `<del>/<s>` e `line-through`
computado. O validador exclui valores anteriores e normaliza caracteres invisíveis e
espaços tipográficos ao redor de desconto/percentual, sem misturar preços distintos.
Não há seletor, classe, nome de componente ou domínio de loja no código.

O snapshot passa a incluir a região lateral da página, além do conteúdo principal.
`evidence_version=2` evita confirmar preço com desktop antigo; nesse caso a resposta pede
reinício do aplicativo. A fonte compartilhada também é usada pelo Chromium do servidor.

`reading_id` identifica conteúdo imutável, aba, URL e região, com retenção e validade
configuradas. Uma região relida invalida a versão antiga; outra região não a apaga.
Navegação invalida as leituras daquela aba. A anotação por id independe da aba ativa;
alias `item.aba` é aceito na transição e origem explícita conflitante/desconhecida é recusada.

### Protocolo, progresso e término

O envelope do passo é validado por Pydantic. Adaptadores de API compatível recebem modo
JSON, aproveitando a negociação/fallback já existente do provider. JSON inválido recebe
reemissão limitada no mesmo estado; argumentos não são reparados nem executados pela
metade. Corte reportado pelo provider continua na escada adaptativa de orçamento.

Após duas recusas de um campo, uma proposta que continua sem prova é bloqueada antes da
execução. Uma correção com prova válida pode recuperar o campo. Nota recusada deixa de
contar como ação bem-sucedida. O fim distingue evidência esgotada, protocolo, validação,
limite de ações e limite de rodadas, com contadores verdadeiros no resultado.

Ao aceitar um job com frase de entrega, o laço cognitivo encerra o turno usando essa frase
em código. Não faz novas rodadas de polling/redação que poderiam transmitir parada falsa.
O dispatcher continua responsável pelo resultado posterior.

### Resultado parcial e redação

O resultado conserva `partial_items` com os campos válidos. Falta de imagem/parcelamento
não apaga preço/nome/link de um candidato apto ao ranking; mantém a entrega parcial até
cumprir todo o contrato. Item sem preço pode aparecer com campos parciais e preço não
confirmado, sem posição no ranking. O motivo terminal chega ao fallback e ao redator.

O censo usa uma região de resultados repetidos quando identificável, separa anúncios e
mantém alcance parcial se a região for ambígua. Tokens de quantidade são calculados em
código; token monetário/item em posição de contagem é recusado. Campos opcionais do schema
que o contrato não pediu não recusam os campos solicitados já provados.

A projeção do livro é por tipo de contrato: coleta tem quantidade confirmada e `ready`,
sem contador de catálogo irrelevante. Contrato cumprido devolve recibo explícito de conclusão;
repetir uma nota completa não pode sugerir que ainda há candidatos pendentes.

### Evidência de validação

- Chromium real, mesma fixture e leitor anterior/corrigido: `/shadow` omitia o preço atual
  antes; agora lê R$ 100,00 e marca R$ 150,00 como anterior. `/ad-list` conta dois resultados
  orgânicos, excluindo anúncio e link lateral, com ordem conferida.
- Página pública do incidente: leitura corrigida prova R$ 999,99 e recusa R$ 1.352,93 riscado.
  E2E pelo chat `16846c57-e675-4be1-8409-2c86ae0fc744`, job
  `1fdf6c39-f55b-4c12-8655-8f4564a30815`: `complete`, nome/preço/link/imagem públicos provados.
  Isso comprova extração e transporte; não é inspeção visual de cada superfície do app.
- Coleta Shadow DOM pelo chat: `e93fe76a-d98c-46e6-aa1e-5fd9b062f027`, job `14486281`:
  `complete`, Produto Alpha por R$ 100,00.
- Formulário sintético: `b46f3abe-4f77-44c9-8232-a51867a7c01f`, job `a511450c`:
  `complete`, dois campos e confirmação nova, uma operação de envio.
- Testes novos cobrem origem por id/alias, invalidação, campo recusado, recuperação de JSON,
  preço riscado, Shadow DOM/caracteres invisíveis, contagens tipadas, imagem ausente,
  dados parciais, censo e progresso depois de enfileirar.

Novos limites em `[entrega]`: `leituras_max`, `leituras_validade_s`, `protocolo_max_tentativas`.
`cargo check --offline` passou; mapa da extensão regenerado. O `tauri dev` recarregou o
Rust e o navegador interno foi reiniciado sem jobs ativos. As fixtures são temporárias;
para repetir os prompts locais é necessário iniciar `scripts/serve_delivery_fixture.py --port 8766`.

Os cenários negativos de execução com modelo real, A/B de vinte turnos, sete dias de sombra,
downloads e demais superfícies continuam limitados ao que está explicitamente validado.
Não promover o plano inteiro a concluído por causa dos testes positivos desta correção.

### Fechamento da validação v3.1

- Ranking pelo chat `49d60a84-ec4d-4ef3-b944-9dbe6256392c`, job `dbca575f`:
  `complete`, gabarito correto (SN350 1054,24; Dale7 1118,89; NV3 1156,00), cobertura 7/7.
  O E2E expôs uma linha extra de candidato já conferido fora do top N; o serializador foi
  corrigido e ganhou regressão: resultado completo não acrescenta esses candidatos como
  dados parciais. Campos incompletos continuam preservados quando o resultado é parcial.
- Navegador interno com modelo efetivo do painel, sessão isolada `v31-shadow-isolated`:
  coleta `complete`, Produto Alpha por R$ 100,00, com nome/preço/link e nenhuma lacuna.
- Navegador interno, sessão isolada `v31-form-isolated`: `complete`, confirmação nova,
  dois campos e contador no servidor da fixture comprovaram exatamente um POST.
- As primeiras execuções internas comprovaram os campos, mas o modelo/juiz confundiu
  `coverage.read=0` de coleta com falta de registro. A projeção por contrato e o recibo
  explícito de conclusão corrigiram essa causa. Nenhum veredito negativo foi ignorado
  para produzir o positivo.
- Suíte final sobre os arquivos publicados: **6.517 testes passaram, 2 ignorados**, em
  49,15 s (`cd neo-core && .venv/bin/python -m pytest -q`). As correções também passaram
  primeiro pela cópia isolada e por regressões dirigidas. O dublê antigo de banco do
  teste de job silencioso foi atualizado para a interface de persistência existente.
- Saúde final: HTTP 200 e gRPC pronto. As duas fixtures internas tiveram perfil removido;
  o servidor local da loja sintética foi encerrado. Não houve commit/push.

Reteste manual, sem depender da fixture (prompt menor que 240 caracteres):

```
No meu navegador, sem janela, procure na KaBuM os 3 SSDs NVMe 1 TB mais baratos e mostre preço PIX conferido, link e miniatura. Não compre.
```

Esperado: andamento sem parada falsa; tabela com valores provados e alcance explícito.
Se faltar prova, preservar os campos confirmados e explicar a causa do parcial. O site
público pode bloquear ou mudar o catálogo; isso não autoriza superlativo ou preço inferido.


## Correções v3.2 do reteste 931d8a6f

- `rejections` registra propostas recusadas sem invalidar `Evidence` já aceita;
  preço novo comprovado continua abrindo divergência. Tentativas continuam limitadas.
- Normalização de espaços depois da moeda preserva validação por trecho, dono do
  link, preço único, rótulo e estado riscado/vigente.
- Censo genérico reconhece cartões `<a>` diretamente em `<main>` e cartões em
  contêineres semânticos ou em `<div>`. Publicidade/menu/aside ficam fora. Grade
  concorrente, bloco de vários itens sem individualização e corte continuam parciais.
- `coverage.visited` conta páginas de itens; `scope_known` distingue censo não
  reconhecido de zero visitas. Censo alterado invalida a leitura anterior e sua
  cobertura. Estado local informa `tab_open` para leituras arquivadas.
- Nove regressões Python novas; nove cenas Chromium em
  `scripts/check_delivery_reader.py`. Suíte publicada: **6.526 passaram, 2 ignorados**;
  `cargo check --offline`, mapa da extensão e `git diff --check` passaram.
- Mutagen sincronizou os hashes; core recarregado, navegador interno reiniciado sem
  jobs ativos e desktop recompilado em desenvolvimento. Não houve build release,
  commit ou push.
- E2E local pela conversa `403508a0-3f38-4ffa-b42c-e17680b3f11a`, job
  `01185176-d0ee-4928-80c2-39be89e5067c`: **complete**, três produtos distintos,
  SN350 1054,24; Dale7 1118,89; NV3 1156,00. Fonte página, censo 7/7, ordem/corte
  confirmados; quatro páginas visitadas para resolver os preços divergentes.
  A fixture `/cards` usa links irmãos, anúncio separado e produto lateral alheio.

O reteste público manual acima continua adequado. Cobertura desconhecida, ambígua
ou cortada impede superlativo global mesmo quando três páginas têm preço comprovado.


Validação interna final, sessão isolada `v32-cards-panel`: **complete**, nove passos,
SN350 1054,24; Dale7 1118,89; NV3 1156,00; nenhuma lacuna. O script verificou os
valores e `coverage.catalog=true`. Modelo e raciocínio espelham o painel consultado:
`openai/gpt-6-luna`, modo `teto`, raciocínio 2000, saída 8192, prazo normal 570 s.

As duas tentativas anteriores do harness não contaram como sucesso: a primeira
reduziu prazo/saída; ambas usavam raciocínio desligado em vez do modo do painel e
receberam JSON inválido/truncado. Somente o harness foi alinhado; os limites e a
configuração de produção permaneceram iguais. Na execução final não houve erro de
protocolo. Perfil interno removido no `finally`; fixture local encerrada ao final.
