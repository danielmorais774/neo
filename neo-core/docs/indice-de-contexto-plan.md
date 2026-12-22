# Plano: laço confiável e índice de contexto

Estado (04/12/2026): fases 0 a 3 verificadas. F4 medida na VPS, com OpenRouter escolhido para o índice em sombra.
Origem: session-a59331a5 (4 fotos anexadas, pedido de cronograma).
Substitui as fases F2 a F4 de `contexto-antigo-plan.md`.
Revisado em 04/12 (durante a F3): busca por níveis decidida pelo roteador (F6), mais trechos (F7),
consolidador (F8b), compactação condicional (F8c), texto dos arquivos no índice (F9b) e saída de
tool: enxuta no turno (F3b) e só o que serve no índice (F9c, medida em 07/12 e adiada: nenhum caso
real em 14 dias).
Revisado em 07/12, depois do inventário no código: a F10 virou F10a (tirar a leitura antiga) e F10b
(tirar a gravação e o modelo). Nenhum consumidor do antigo migra para o modelo novo.
As horas e datas das fases novas são estimativas, sem medição.

- Parte 1: cronograma, checkpoints e regras de parada.
- Parte 2: o que cada fase faz.
- Parte 3: as medições e o desenho que sustentam o plano.

---

# Parte 1. Cronograma e checkpoints

## 1.1 Visão geral

São 17 fases em 6 blocos (a F9c foi medida e adiada em 07/12, e a F10 virou F10a e F10b em
07/12). Cada bloco termina num
checkpoint: um ponto em que o Neo foi testado inteiro, dá para parar por quanto tempo quiser e
há um caminho de volta.

| Bloco | Fases | Trabalho | O que muda para você | Checkpoint | Data prevista |
|---|---|---:|---|---|---|
| 1. Laço e fotos | 0, 1, 2, 3 | 10 a 14 h | Ele vê todas as fotos, não joga fora resposta pronta e não encolhe o pedido | **CP1**, depois da fase 3 | 06/12 |
| 1b. Saída de tool no turno | 3b | 5 a 7 h | Turnos longos ficam mais leves, e o passo e o turno seguintes sabem o que as tools trouxeram | **CP1b**, depois da fase 3b | 07/12 |
| 2. Índice novo em sombra | 4, 5, 6 | 11 a 15 h | Nada visível: o novo roda ao lado e só é medido | **CP2**, depois da fase 6 | 10/12 |
| 3. Índice ligado | 7, 8, 8b, 8c | 12 a 18 h | Acha o que você já disse, respeita suas preferências e junta o que vem de fontes diferentes | **CP3**, depois da fase 8c | 15/12 |
| 4. Memória do que leu e dos arquivos | 9, 9b (9c adiada) | 8 a 11 h | Lembra do que leu e acha arquivo pelo conteúdo | **CP4**, depois da fase 9b | 18/12 |
| 5. Limpeza | 10a, 10b | 5 a 7 h | Nada visível: sai o código antigo | **CP5**, depois da fase 10b | 23/12 |

**Total: 51 a 72 horas de trabalho, em cerca de 19 dias corridos.**

De onde vem a estimativa:

- **Ritmo:** em 30/11, a composição de imagens teve 6 fases publicadas em 5h30, e mais 3 horas de
  consertos achados nos testes. As horas acima já incluem essa parte de consertos.
- **Datas:** contam com cerca de 6 horas por dia a partir de 05/12. Começando outro dia, todas
  andam junto.
- **Espera que não é trabalho:** de 11 a 12/12, a sombra precisa de uns 60 turnos seus, e a média
  recente é de 30 por dia. De 19 a 20/12, o novo roda sozinho antes de o antigo sair. De 21 a
  22/12, a F10a roda sem a leitura antiga antes de a gravação antiga parar.

## 1.2 Onde dá para parar

O Neo não fica dias sem funcionar. O código é feito numa cópia fora do repositório, e cada
publicação o deixa fora do ar por 23 a 48 segundos (medido em 03 e 04/12). O que existe são
trechos que não devem ficar pela metade.

| Se parar depois da | O Neo está | Dá para parar? |
|---|---|---|
| Fase 0 | Igual a hoje | Sim, mas sem ganho |
| Fase 1 | Vendo as fotos; ainda pode descartar resposta pronta | Só por um dia |
| Fase 2 | Sem descartar resposta; a continuação ainda encolhe o pedido | Só por um dia |
| **Fase 3 → CP1** | **Funcional e melhor que hoje** | **Sim, sem prazo** |
| **Fase 3b → CP1b** | **Funcional, com saída de tool enxuta no turno** | **Sim, sem prazo** |
| Fase 4 | Igual ao CP1b | Sim |
| Fase 5 | Igual ao CP1b, gravando no índice novo sem usar | Sim |
| **Fase 6 → CP2** | **Funcional, igual ao CP1b, com o novo em medição** | **Sim, sem prazo** |
| Fase 7 | Com a busca nova ligada; preferências ainda de fora | Só por um dia |
| Fase 8 | Com a busca nova e as preferências, sem consolidador | Sim |
| Fase 8b | Consolidador em sombra ou ligado | Só por um dia se ligado |
| **Fase 8c → CP3** | **Funcional, com busca, preferências e consolidação** | **Sim, sem prazo** |
| Fase 9 | Com memória do que leu | Sim |
| **Fase 9b → CP4** | **Funcional, com memória do que leu e dos arquivos** | **Sim, sem prazo** |
| Fase 10a | Só lendo o índice novo; o antigo ainda grava | Sim |
| **Fase 10b → CP5** | **Funcional, só com o código novo** | **Fim** |

Em resumo: **começando agora, o primeiro ponto bom para parar é depois da fase 3. Se seguir, o
próximo é depois da 3b, depois da 6, depois da 8c, depois da 9b e no fim.** As fases 4 e 5 não mudam a resposta do
Neo, então parar nelas não atrapalha o uso.

"Só por um dia" quer dizer que o Neo funciona, mas com um comportamento novo sem a bateria
completa. Se a pausa for maior, volte ao checkpoint anterior (§1.5).

### Trechos que não podem ser interrompidos

| Quando | Duração | Por quê |
|---|---|---|
| Cada publicação | até 1 min | Arquivos copiados aos poucos reiniciam o Neo várias vezes (78 s em 03/12) |
| Fase 5, criar a tabela e publicar a gravação | cerca de 10 min | Código que usa uma tabela inexistente dá erro |
| Fase 7, ligar e testar | cerca de 1 h | É a primeira vez que a busca nova chega ao cérebro |
| Fase 8, ligar e testar | cerca de 1 h | As preferências passam a entrar em todo turno |

## 1.3 O que significa "funcional"

Um checkpoint só é declarado com as quatro condições cumpridas:

1. Os testes automáticos passam, menos os que já falhavam na fase 0.
2. A bateria de saúde passa inteira.
3. O teste próprio do bloco passa, com o caso original e pelo menos um caso diferente da mesma
   classe.
4. Nenhuma falha nova está aberta no diário desde a publicação.

**Bateria de saúde.** Roda na fase 0, para registrar o que já falha hoje, e em todo checkpoint.

| # | Pedido | Passa se |
|---|---|---|
| 1 | "oi, tudo bem?" | 1 resposta, sem tool |
| 2 | "quantos números primos existem até 1 milhão?" | 78.498 |
| 3 | "quanto espaço livre tem no meu disco?" | Roda no Mac e traz o número |
| 4 | Uma notícia do dia, com a fonte | O link abre e sustenta a resposta |
| 5 | "qual foi o último mix que eu te passei?" | O mix certo |
| 6 | "quanto gastei em novembro?" | Bate com a tabela de finanças |
| 7 | "abre esta página no meu navegador local e diz o que aparece", com uma página de teste que eu subo | Descreve a tela |
| 8 | Uma tarefa de 3 minutos em segundo plano | O resultado chega sozinho, uma vez |
| 9 | 4 fotos de teste, uma acima de 4 MB, e "monta uma tabela com o que está escrito" | As 4 aparecem na tabela |

Os pedidos 1 a 8 eu envio pela entrada de teste do desktop. Ela só aceita texto, então o 9 vai
direto ao neo-core, com imagens sem dado pessoal. Eu apago as conversas de teste no fim.

## 1.4 O que depende de você

| Quando | O quê | Tempo |
|---|---|---|
| Antes de começar | Aprovar o plano e as decisões do §1.6 | 10 min |
| CP1 | Anexar 4 fotos na tela e conferir a resposta | 5 min |
| Fase 5 | Rodar a migração da tabela (um comando, sem reconstruir a imagem) | 5 min |
| Fim da sombra, 11 ou 12/12 | Ler comigo os turnos em que o novo e o antigo discordam | 20 min |
| Fase 8 | Revisar a lista de preferências que vão valer | 15 min |
| CP3 a CP5 | Usar normalmente e avisar se algo piorar | — |

## 1.5 Como voltar atrás

| Voltar para | Como | Tempo |
|---|---|---|
| Hoje | Restaurar os arquivos da cópia-base feita na fase 0 e publicar | cerca de 2 min |
| CP1 | Restaurar os arquivos do CP1. A tabela nova fica parada, sem uso | cerca de 2 min |
| Antes da fase 3b | `[tool_output] poda = false` e `inline_max_chars = 60000` no `neo.toml` | segundos |
| CP2 | `[indice] modo = "sombra"` e `[preferencias] por_item = false` no `neo.toml`. Vale no turno seguinte, sem reiniciar | segundos |
| Antes do consolidador ou da compactação | `[consolidador] modo = "desligado"` ou `[compactacao] modo = "desligado"` no `neo.toml` | segundos |
| CP3 | `[indice] leituras = false` e `arquivos = false` no `neo.toml` | segundos |
| CP4, depois da fase 10a | Restaurar os arquivos do CP4 e publicar | cerca de 2 min |
| Fase 10a, depois da fase 10b | Restaurar os arquivos da F10a, publicar e rodar os dois `backfill_*` para as mensagens gravadas depois da F10b | cerca de 2 min, mais o backfill |

Até a fase 9, nada do índice antigo é apagado. A F10a tira a leitura antiga e mantém a gravação. A
F10b para a gravação e tira o modelo, e as colunas e a tabela antigas continuam no banco.

## 1.6 Decisões antes de começar

| # | Decisão | Recomendação |
|---|---|---|
| D1 | Publicar ao fim de cada fase sem novo ok | Sim, e peço ok antes de ligar a fase 7 e a fase 8 |
| D2 | Um commit local por checkpoint, sem push | Sim: deixa o ponto de volta no git |
| D3 | Preencher o índice de madrugada, entre 1h e 5h30 | Sim: quase não há uso nesse horário, e as notícias saem às 6h |
| D4 | Nenhum outro agente publica no `neo-core` durante uma publicação deste plano | Sim: há mudança do app móvel sem commit em `session_manager.py`, que este plano também altera |

---

# Parte 2. As fases

Regras de todas elas:

- O conserto trata a classe. Cada fase começa listando onde mais o mecanismo aparece.
- O código nasce numa cópia fora do repositório, com os testes rodando lá. Antes de publicar,
  comparo a cópia, a base e o repositório, e confiro que não há turno nem tarefa rodando.
- Nenhuma decisão nova lê palavra do pedido ou da resposta. Ela lê o rótulo do classificador ou o
  estado do turno.
- Número de comportamento vai para o `neo.toml`.

## Bloco 1. Laço e fotos

### F0. Régua e ponto de volta (2 a 3 h)

- **Faz:**
  - guarda a cópia-base dos arquivos;
  - roda a bateria de saúde e anota o que já falha;
  - transforma as 43 perguntas do §3.1 numa régua que se repete com um comando;
  - monta o replay dos 8 disparos da trava de arquivo.
- **Cuidado:** as perguntas são pessoais e ficam fora do repositório, que é público.
- **Pronto quando:** a régua repete 14 de 43 na busca de produção, e a bateria tem resultado
  registrado.
- **Neo no fim:** igual a hoje.

### F1. Fotos e anexos (3 a 4 h)

- **Classe:** um item ruim derruba o lote, e a resposta diz que viu todos.
- **Faz:**
  - `file_olhar` (`core/files/executor.py`) aceita `file_id`, reduz sozinho a imagem grande e
    devolve o resultado de cada imagem, com a lista das que faltaram;
  - o manifesto de anexos manda imagem para `file_olhar`, e não para o sandbox com OCR;
  - o código compara quantas imagens vieram com quantas foram vistas. Se faltar, pede as que
    faltam uma vez. Se ainda faltar, a resposta diz quais;
  - os anexos da conversa passam a ser relidos do registro de arquivos depois de um reinício. Hoje
    ficam só na memória, e cada publicação faz o Neo esquecê-los (`_session_attachments`).
- **Onde mais morde:** toda tool que recebe lista. `stage_many` já trata item por item e é o modelo.
- **Pronto quando:** com 4 fotos, uma acima de 4 MB, as 4 são lidas. Com uma corrompida, 3 são lidas
  e a resposta diz qual faltou. Depois de um reinício, a conversa ainda conhece os anexos.
- **Neo no fim:** vê todas as fotos.

### F2. Travas que não descartam resposta (3 a 4 h)

- **Classe:** a trava lê a frase do modelo e joga fora o que estava pronto.
- **Faz:**
  - as 8 travas do fim do laço que forçam rodada extra (`ai_service.py`, de 10.903 a 11.215)
    passam por um caminho só, que guarda a resposta. Se a rodada extra não trouxer fato novo, vai
    a resposta guardada;
  - a trava de arquivo só age quando o turno pediu ou tentou produzir um arquivo. O sinal exato é
    escolhido no replay.
- **Pronto quando:** no replay dos 8 disparos, os 6 falsos não disparam e o certo continua. Nenhuma
  resposta pronta é perdida.
- **Neo no fim:** não troca uma tabela pronta por "não foi criado nenhum arquivo".

### F3. O pedido não encolhe (2 a 3 h)

- **Classe:** estado perdido na passagem de uma etapa para outra.
- **Faz:**
  - a ordem de continuação passa a levar o pedido dele, o que já foi feito e o que falta. A frase
    prometida vira só o próximo passo (`_verify_promise_continuation`);
  - duas buscas que trazem os mesmos resultados contam como repetição, mesmo com outras palavras.
- **Onde mais morde:** `[[HANDOFF:continuar]]`, `then` de tarefa, sessão filha; nas buscas,
  `conversation_recall`, `web_search`, `file_list` e `search_pks`.
- **Pronto quando:** um pedido com leitura e entrega em duas etapas termina com a entrega pedida,
  sem ele repetir.

> **CP1. O Neo está funcional e melhor que hoje.**
> Teste do bloco: as 4 fotos com pedido de tabela, e um PDF com uma planilha e pedido de resumo. Os
> dois saem completos no primeiro pedido.

## Bloco 1b. Saída de tool no turno

### F3b. Saída de tool enxuta e com recibo (5 a 7 h)

- **Classe:** saída de tool sem dono. Entra inteira, é reenviada em toda rodada e some no fim do
  turno. A 6747 é um caso dela.
- **Medido (§3.7):** cada caractere de saída vai ao modelo 5,5 vezes em média; 41 de 761 turnos
  passaram de 20 mil caracteres de saída na última rodada, e 18 de 50 mil; `neo_bash` entra com até
  61 mil, porque só acima de 60 KB a saída é guardada à parte.
- **Faz:**
  - **teto único para qualquer tool** (`[tool_output] inline_max_chars`, partida de 12 mil a
    calibrar). Acima dele, a saída é guardada inteira e o modelo recebe a prévia pelo tipo e consulta
    com `output_query`. `core/workbench/outputs.py` já faz isso, mas só o `neo_bash` usa. Para as
    tools do servidor (`email_buscar`, `web_fetch`), a fase decide se grava no sandbox ou num depósito
    no servidor que o `output_query` alcance;
  - **recibo de cada chamada**, montado em código: tool, argumentos, ids, links, caminhos, onde ficou
    a saída inteira e se deu erro. Os campos vêm de uma tabela por tool, como a `_CAMPOS_DA_BUSCA`
    da F3. Tool sem entrada usa o recibo genérico;
  - **poda dentro do turno:** quando a soma das saídas passa de um teto (partida: 12 mil tokens), as
    rodadas mais antigas, que o modelo já usou, viram o recibo delas. As 2 últimas ficam inteiras.
    A poda é feita em bloco, para o começo da conversa mudar poucas vezes e o cache do provedor
    continuar valendo;
  - **passo e turno seguintes recebem os recibos**, no lugar da nota de até 8 tools com 120
    caracteres cada (`_render_tool_trace_note`). Busca repetida em outro passo devolve o recibo com
    os dados, e não um aviso vazio.
- **Onde mais morde:** entrega de job, `then` de tarefa, sessão filha, diário do navegador local e
  retomada no cliente (`server_steps`).
- **Cuidado:** a poda pode levar o modelo a chamar a tool de novo. O recibo diz onde está a saída
  inteira, e o detector de repetição da F3 conta cada caso.
- **Fica de fora:** compactar saída com o modelo da F8c. Só se a prévia por tipo não bastar.
- **Pronto quando:** nos diários de 2 dias, com `scripts/medir_saida_tools.py`, o reenvio fica em
  até 2 vezes e nenhuma rodada passa de 20 mil caracteres de saída; a bateria de saúde passa; as
  buscas repetidas não aumentam.
- **Volta atrás:** `[tool_output] poda = false` e `inline_max_chars = 60000`.
- **Candidata em cópia.** Troca prévias antigas por recibos quando já existe uma
  referência recuperável. Preserva as duas últimas rodadas e os resultados que não
  foram gravados. O código guarda saídas grandes de e-mail e web no Postgres, fora
  do volume visível ao sandbox. Confere o dono e o prazo de validade a cada consulta.
  Apagar a conversa de origem também apaga as saídas que ela gravou.
  O resultado original continua disponível para as verificações do Neo. O recibo
  acompanha a retomada do cliente e vai ao histórico do turno seguinte. O teste no
  Postgres usou tabela temporária e dados fictícios. As flags começam desligadas.
  O piloto é restrito às contas configuradas e cobre e-mail, web, arquivos e
  consultas a datasets, além das saídas já salvas no sandbox. A limpeza física
  roda no Core também depois que a gravação é desativada. Falta testar o fluxo
  completo em produção e medir dois dias de uso.

> **CP1b. O Neo está funcional, com saída de tool enxuta.**
> Teste do bloco: um pedido com e-mail, um com página e um com comando de saída grande. Cada um tem
> uma pergunta no turno seguinte que depende de um id ou número da saída.

## Bloco 2. Índice novo em sombra

### F4. Medir latência e escolher o modelo do índice novo

- **Referência local em 04/12/2026:** `multilingual-e5-small` em um contêiner separado, com uma
  thread de CPU e o MiniLM residente. Em 40 buscas sintéticas sobre 6.907 vetores, teve p50 de
  66,8 ms, p95 de 142,2 ms e máximo de 395,0 ms. O pico adicional de RAM foi de 442,3 MB, dentro do
  limite de 700 MB. A carga levou 6,34 s e a primeira consulta, mais 2,35 s. O Core terminou saudável.
- **OpenRouter em 04/12/2026:** a VPS executou as mesmas 40 consultas sintéticas por candidato, com
  conexão reutilizada e busca em memória sobre 6.907 vetores. Também testou uma chamada com
  16 trechos. O p95 inclui a chamada à API e a busca em memória.

| Modelo na OpenRouter | Dimensões | p50 | p95 | Lote de 16 trechos |
|---|---:|---:|---:|---:|
| `cohere/embed-5-fast` | 512 | 222,2 ms | 324,7 ms | 384,8 ms |
| `perplexity/pplx-embed-v1-0.6b` | 1.024 | 240,9 ms | 392,2 ms | 330,5 ms |
| `openai/text-embedding-3-small` | 384 | 334,1 ms | 515,9 ms | 397,7 ms |
| `baai/bge-m3` | 1.024 | 375,9 ms | 786,4 ms | 1.400,9 ms |
| `intfloat/multilingual-e5-large` | 1.024 | 696,0 ms | 2.849,0 ms | 1.866,0 ms |

A primeira rodada do E5 hospedado expirou antes de devolver um vetor. A tabela usa a repetição,
que completou as 40 consultas.

- **Decisão:** usar OpenRouter no índice em sombra, começando com `cohere/embed-5-fast`. Foi o
  candidato hospedado com o menor p95 e a primeira consulta levou 470 ms. A latência aquecida
  superou os 142,2 ms do E5 local e a meta de 150 ms. A F5 conserva a exigência de pelo menos
  35 acertos em 43 e a F6 mede a latência real no turno antes de ligar a busca na F7.
- **Neo no fim:** igual ao CP1b.

### F5. Tabela nova, gravação e preenchimento (4 a 5 h, mais o preenchimento de madrugada)

- **Classe:** o índice guarda frases, não fatos; o trecho que casou se perde.
- **Faz:**
  - cria a tabela `memoria_indice` (§3.4). Você roda a migração na VPS antes de o código ser
    publicado: `docker exec neo-core alembic upgrade head`. Não use `make migrate`, que reconstrói e
    recria o container;
  - grava cada mensagem nova em segundo plano. Um erro ali nunca derruba o turno;
  - preenche o passado em lotes pela OpenRouter, com um script que pode parar e continuar;
  - no início do neo-core, completa o que faltou gravar;
  - apagar uma conversa apaga as linhas dela.
  - o preenchimento grava a data da mensagem, e não a da indexação;
  - cada linha guarda a posição do trecho, para trazer os vizinhos;
  - repete a configuração medida (pedaços de 500 com 250 acima de 500 caracteres, 256 tokens, um
    acerto por mensagem), com os números no `neo.toml`;
  - busca exata, sem HNSW: com filtro de usuário e conversa, o índice aproximado pode devolver menos
    que o pedido.
- **Pronto quando:** a busca real acerta pelo menos 35 das 43 perguntas.
- **Neo no fim:** igual ao CP1b, porque ninguém usa a tabela ainda.
- **Validação:** migração `mi5e6f7a8b9c` aplicada. O teste isolado na VPS confirmou embeddings
  sintéticos, retomada após falha, recuperação do histórico, isolamento por usuário e exclusão
  em cascata. A régua real em 04/12 marcou **39/43** (25/27 perguntas e 14/16 paráfrases), com
  7.216 trechos avaliados e custo de US$ 0,05619448. O preenchimento inicial terminou em 05/12
  às 01h11 de Fortaleza, com `exit=0`. O índice da conta avaliada ficou com 5.259 mensagens e
  10.959 trechos. O preenchimento custou US$ 0,09897496. Com a régua, o total foi de
  US$ 0,15516944, dentro do teto de US$ 0,20. O Core permaneceu saudável, com zero reinícios.
  A gravação de mensagens novas foi verificada de ponta a ponta na conta autorizada.
- **Proteções (fai_20261205_sstb, 04/12):** toda chamada ao provedor segue as mesmas regras, na
  gravação, no preenchimento e na busca.
  - Só vai texto das contas de `[indice] contas`, que começa vazia. A fila guarda as mensagens de
    todas as contas, mas nenhuma outra é enviada. Antes de `modo = "sombra"`, ponha ali o id da conta
    autorizada.
  - Antes de cada chamada, o código reserva o custo pela tarifa máxima e confere o teto da origem
    dela, somado em `memoria_indice_gasto` (vale entre reinícios): a busca usa `teto_busca_usd_dia`
    (origem `busca`), a gravação das conversas usa `teto_usd_dia` (`diario`) e os arquivos usam
    `arquivo_teto_usd_dia` (`arquivos`). Um não gasta do outro nem espera pelo outro (07/12,
    fai_20261207_v9x5). O preenchimento usa o teto da execução. Toda chamada fixa `provider.only` e
    `provider.max_price`.
  - Falha da conta ou do provedor (rede, 401/402/403/404/429/5xx) não culpa mensagem. O lote
    guarda o que já deu certo e o laço espera, dobrando a espera até `espera_max_s`. Recusa de
    entrada (400/413/422 ou vetor inválido) é separada por mensagem, com uma sonda sintética que
    confirma que o provedor está bom. Só a mensagem recusada espera e, depois de `tentativas_max`,
    deixa de ser enviada. Texto novo na mensagem zera as tentativas. Lote que deu certo nunca é
    cobrado de novo.
  - Migração `mj6f7a8b9c0d` (aditiva): `tentativas`, `proxima_em` e `erro` na fila, e a tabela
    `memoria_indice_gasto`.
  - Preenchimento: `docker exec -w /app neo-core python -m scripts.preencher_indice_contexto
    --teto-usd 0.10`, dentro da janela. O fim mostra o custo e as pendências (prontas, em espera e
    recusadas).
  - Teste com Postgres: `NEO_INDICE_TEST_DSN=… pytest tests/test_indice_contexto_banco.py`, num banco
    de teste. Ele cria e apaga um schema próprio.

### F6. Saber quando e como procurar (6 a 8 h, mais 2 dias de sombra)

- **Classe:** rota por palavra, e busca de um jeito só para qualquer pedido.
- **Faz:**
  - o classificador devolve, na mesma chamada: `nivel`, `passado` (`outra`, `atual` ou `nenhuma`),
    `consulta`, `variantes`, `termos_exatos`, `recorte` (`ultimo`, `periodo` ou `nenhum`) e `fontes`
    (conversas, arquivos, PKS). O modelo rotula e o código decide o que roda. `nivel` é campo
    próprio, separado de `tipo_tarefa`;
  - `consulta` é o pedido reescrito para se entender sozinho, mantendo nomes, códigos, datas e
    negações. O original nunca é descartado;
  - a busca olha primeiro a conversa atual e só sai dela com `outra`;
  - a busca por palavra roda quando há `termos_exatos`. O recorte de data é aplicado em código;
  - as listas são juntadas por RRF, com um acerto por mensagem;
  - cada turno escreve no diário o que o novo entregaria, e o prompt continua o de antes.

| Nível | Quando | O que roda |
|---|---|---|
| N0 | Não depende do passado | Nada |
| N1 | O pedido se entende sozinho | Vetor com o original, e palavra se houver termo exato |
| N2 | Depende do histórico | N1 mais a reescrita e o recorte |
| N3 | Vago ou com várias partes | Uma consulta por parte, com variantes. Só entra se a régua mostrar falta |

- **Régua ampliada (antes de mexer no classificador):** cerca de 15 perguntas que dependem do
  histórico, algumas com recorte de data, e 5 sem resposta no corpus. Compara quatro versões: só o
  original, com a reescrita, com as variantes e com a busca por palavra. Fica o que ganhar sem perder
  acerto nas 43.
- **Cuidado:** os campos entram no prompt que roteia tudo. Comparo a classificação antes e depois em
  pedidos reais, e ela não pode mudar mais do que muda sozinha entre duas rodadas iguais. Meço também
  o tempo e o tamanho da saída do classificador. Gasto com esse teste: até US$ 0,50, medido antes em
  5 chamadas.
- **Pronto quando:** o rótulo `passado` acerta pelo menos 90% dos 34 casos, o turno 3 da a59331a5
  procura na conversa atual, e a régua das 43 cumpre os critérios congelados abaixo.
- **Validação em 05/12:** candidata conciliada com as proteções da F5. A leitura em sombra exige
  a conta habilitada para a leitura e presente em `[indice] contas`. Leitura e gravação compartilham
  o serviço que confere o teto diário. O PostgreSQL confirmou, com dados sintéticos em transação
  somente leitura, os filtros por conta, janela, sessão apagada e mensagem atual, além do casamento
  literal dos termos.
- **Régua sintética com o classificador de produção:** em 18 exemplos, o rótulo `passado` acertou
  17 em cada rodada e o caso de fotos ficou na conversa atual. A rota atual oscilou em 5 casos entre
  repetições. A candidata divergiu em 4 e 1. A latência mediana passou de 1.485 para 1.765 ms e a
  saída mediana, de 506,5 para 742 bytes. A rodada custou US$ 0,013382225.
- **Piloto sintético de busca:** com os rótulos emitidos, a primeira versão achou a evidência
  em 4 de 15 casos na primeira rodada e 6 de 15 na repetição. Nesta última, 10 de 15 pedidos de
  outras conversas foram rotulados como atuais. Forçando o escopo esperado apenas no teste,
  as três versões vetoriais chegaram a 15 de 15. As versões da busca retornaram resultados em
  quatro dos cinco casos sem evidência.
- **Ajuste experimental do rótulo (`fai_20261205_vxx7`):** explicitar onde está a informação
  que responde ao pedido elevou a busca a 13 de 15 no piloto, mas o A/B de 18 casos caiu para
  15 e 16 rótulos corretos. A rota divergiu em 5 casos nas duas rodadas, ante 1 de oscilação da base.
  O ajuste está em um patch separado. As rodadas sintéticas custaram US$ 0,036328085 ao todo.
  A comparação com a régua de 43 e a publicação em sombra seguem pendentes.
- **Régua original de 34 casos, candidata original:** 24/34 e 25/34, abaixo dos 31 acertos exigidos
  em cada rodada. Os 22 turnos reais renderam 18 acertos em ambas. O caso das fotos ficou no chat
  atual nas duas rodadas. A rota divergiu em 7 casos por rodada, ante 5 de oscilação da base.
  A latência mediana medida passou de 1.360 para 1.655 ms e a saída, de 548,5 para 807 bytes.
  A base foi reaproveitada após corrigir um erro de carregamento da classe de decisão no executor.
  O replay recompôs até cinco mensagens anteriores de cada turno. A candidata ficou isolada.
- **Régua original de 34 casos, ajuste experimental:** 30/34 nas duas rodadas, com o caso das fotos
  correto. A rota divergiu em 8 e 12 casos, ante 5 de oscilação da base. Em cada rodada, dois pedidos
  de outra conversa passaram por um atalho sem rótulo, um foi marcado como atual e um pedido da
  conversa atual foi marcado como outra. Nenhuma das duas versões atingiu os critérios de publicação.
  As medições reais e sintéticas somaram US$ 0,129302825, incluindo a repetição do executor.
- **Placar de rota revisto (05/12):** o desvio agora conta o caso em que o candidato deu uma rota
  que a base não deu em nenhuma das duas rodadas. Comparar a rodada 1 com a 1 e a 2 com a 2 punia o
  candidato pela oscilação da própria base, e esse número segue no placar como `desvio_pareado`.
  Pedido de outra conversa que passa a usar `conversation_recall`, `search_pks` ou `zion_search` fica
  à parte, em `para_memoria`. Com o placar novo, a v1 fica com 7 e 3 e a v2 com 5 e 6, as duas ainda
  reprovadas.
- **Régua original de 34 casos, v3** (v2 mais três correções, cópia isolada
  `/private/tmp/neo-f6-v3.53TUokL9`): (1) atalho que decide sem chamar o modelo recebe o rótulo do
  código, num ponto só (`classify` sobre `_classificar`), pela regra que já decide hoje se trechos
  antigos entram (`referencia_ao_passado`), com `origem="codigo"` no rótulo e no diário. Rótulo
  inválido do modelo continua falhando fechado. (2) O placar revisto acima. (3) No prompt, pedido
  para repetir, refazer ou ajustar algo deste chat é `atual`. Sintético: 17/18 nas duas rodadas e
  desvio 1 e 2, ante 1 de oscilação. Real: **32/34 nas duas rodadas** e fotos corretas. Os dois
  pedidos de mix receberam `outra` do código, sem mudar a rota. Ainda erram o "tenta de novo"
  (`outra` nas duas rodadas, uma delas com `pks_reveal`), uma frase solta e um turno real em uma
  rodada. **Reprovou no desvio: 5 e 7, ante 5.** Cinco dos sete são só `tipo_tarefa`. A própria v3
  oscila em 8 casos entre suas rodadas, ante 5 da base, e um turno real perdeu `pede_arquivo`
  nas duas rodadas. Três versões do mesmo prompt mexeram no roteamento: o campo novo na chamada
  que roteia tudo é a causa provável, e não a redação. Latência mediana 1.677 ms, ante 1.360, e
  saída de 822,5 bytes. A v3 custou US$ 0,049495845, e a F6 soma US$ 0,17879867.
  Suíte: 7541 aprovados; as 24 falhas estão entre as 29 da rodada anterior.
- **Decisão (05/12, Daniel): o rótulo sai da chamada da rota.** Isso muda o "na mesma chamada"
  do item **Faz**.
- **v4: rótulo em chamada própria** (cópia `/private/tmp/neo-f6-v4.36ybNPdh`, patch `f6-v4.patch`).
  - **Atalho primeiro:** `classify` roda os atalhos (`_atalho`) e, nesses, o código rotula, sem
    chamada nenhuma.
  - **Duas chamadas em paralelo:** nos demais, a rota (`_classificar`, com o prompt de sempre) e o
    rótulo (`_rotular_indice`) vão juntos, por `asyncio.gather`. O rótulo usa o modelo do
    classificador, o mesmo histórico (`_mensagens_do_historico`) e só o bloco do índice, sem o
    catálogo de tools.
  - **Constantes:** `[indice] rotulo_max_tokens` e `rotulo_temperatura`.
  - **Falha fechada:** falha ou resposta inválida da chamada do rótulo deixa `None`. A resposta crua
    e o tempo vão em `classifier_payload["indice"]`.
  - **Formato imposto:** sozinho, o rótulo traduziu o formato num pedido em espanhol ("pasado":
    "otra", "fuentes"), e a primeira rodada real teve 31 e 30 acertos, com dois casos sem rótulo
    nas duas rodadas. Por isso o formato vai como `json_schema` estrito, com os valores tirados do
    `RotuloIndice` (`_schema_do_rotulo`).
  - **Cache do provedor:** a recusa de `response_format` no `openai_provider` ficava em cache por
    modelo para o processo inteiro. A chave passou a incluir o tipo do formato, para uma recusa do
    schema nunca tirar o `json_object` da rota.
- **Resultado da v4 com schema, régua real:**
  - **Rótulo: 32 e 31.** O caso das fotos está correto e nenhum caso fora dos atalhos ficou sem
    rótulo. Os erros são o "tenta de novo" (`outra` nas duas rodadas), o "faz o mesmo xlss"
    (`outra` nas duas) e o "quais games" (`nenhuma` em uma). Os erros vão na direção barata:
    `outra` num pedido da conversa atual ainda procura primeiro nela.
  - **Rota:** o código e o prompt são os da produção (sha256 igual na base, no HEAD e no
    contêiner, e um teste prende o prompt). As 4 rodadas de hoje com esse prompt diferem entre si
    em 5 a 8 casos. Contra a base da manhã, o desvio foi 6 e 4, ante 5, e o 6º caso é um
    *fallback* (erro da chamada) em real-08. `real-06` e `solta-11` mudam `onde` nas 4 rodadas
    com o mesmo código, efeito do momento da medição.
  - **Latência:** mediana de 1.389 ms, ante 1.398 da base. O rótulo leva 1.090 ms e nunca foi
    mais lento que a rota.
  - **Sintético:** 16/18 nas duas rodadas e desvio 0 e 0.
- **O que o pontuador diz:** `passou=false`, por um caso de desvio na rodada 1. Pelo desenho, a
  candidata não muda a rota. O desvio restante é a oscilação do próprio modelo, que o limite de 5,
  tirado de uma única comparação da manhã, não cobre. Aceitar o critério de rota pela identidade do
  prompt é decisão do Daniel.
- **Gasto e suíte:** a F6 soma cerca de US$ 0,255 (v4 sem e com schema, sintético e real, mais
  quatro chamadas de sonda locais). A suíte teve 7546 aprovados, e as 24 falhas são as de antes.
- **Decisão (05/12, Daniel):** o critério de rota da v4 vale pela identidade do prompt.
- **Régua das 43 com o caminho da F6 (05/12): reprovou, de 39 para 21 e 23.**
  - **Como foi medida:** sobre o índice de produção, somente leitura, com o corpus cortado no horário
    da régua da F5 (10.957 trechos), cada pergunta como um chat novo, duas rodadas de rótulo.
    Executor em `/private/tmp/neo-f6-v4.36ybNPdh/rodar-regua43.py`, resultado em
    `resultado-regua43.jsonl`. Custo de US$ 0,0097.
  - **A busca não caiu:** o controle (vetor na conta inteira) e a busca com o escopo certo imposto
    deram 39/43 (25/27 e 14/16), igual à F5.
  - **A perda é o rótulo:** 16 ou 17 perguntas ficaram sem busca, quase todas `N0`/`nenhuma`.
  - **Das 18 perdidas na rodada 1:** 8 são de conhecimento geral (impedimento, tipo de rock, água com
    gás no treino, imposto da folha, fila de e-mail), em que `nenhuma` é defensável. A régua cobra o
    texto de uma conversa antiga. As outras apontam para o passado ou para dado do usuário.
  - **Falhas que o código pode fechar:** `atual` num chat sem histórico não procura em lugar nenhum
    que tenha resposta, `N0` com `outra` se contradiz e não busca, e `fontes` só com `arquivos`
    termina em `fonte_sem_indice`. Os três juntos recuperariam poucos casos, longe de 39.
  - **Quatro versões:** reescrita, variantes e palavra não ganharam do original (22/22/22/22 e
    24/24/24/23). As perguntas desta régua já se entendem sozinhas.
  - **Em aberto (decisão do Daniel):** a régua das 43 foi feita para medir a busca. Exigir que ela não
    caia com o rótulo decidindo se busca é incompatível com `N0` não rodar nada.
- **Ordem combinada (05/12):** (1) tirar o rótulo do caminho do turno, com prazo; (2) três consertos
  em código; (3) o Daniel congela um subconjunto das 43 em "deve buscar", "não deve buscar" e "tanto
  faz"; (4) conferir no PKS os fatos pessoais que saíram `nenhuma` antes de mexer na definição;
  (5) sombra por 2 dias medindo p95, falhas do provedor, rótulos vazios e origem do rótulo.
- **Passos 1 e 2 (05/12, cópia `/private/tmp/neo-f6-v4.36ybNPdh`, patch `f6-v4b.patch`, nada
  publicado):**
  - **O turno não espera o rótulo.** Na v4 o `classify` esperava a rota e o rótulo juntos
    (`asyncio.gather`), e a chamada do rótulo não tinha prazo: um provedor travado travava o turno
    por uma função que em sombra nem entra na resposta. Agora o `classify` espera só a rota. O
    rótulo do modelo é pedido por `IntentRouter.rotular_indice`, com prazo
    (`[indice] rotulo_prazo_s = 5.0`), dentro da mesma tarefa em segundo plano que faz a busca em
    sombra, depois da resposta. O atalho continua recebendo o rótulo do código no `classify`
    (`rotular_atalho`), porque depois do turno ninguém sabe mais que foi atalho. Isso saiu
    depois: ver “Atalho da rota não decide mais a busca”.
  - **O diário mede a chamada:** `rotulo_ms`; `rotulo_falha` (`prazo`, `vazio`, `invalido` ou o
    tipo da exceção); `rotulo_bruto` quando o rótulo é inválido; e `motivo = rota_sem_classificador`
    nas rotas que não passam pelo classificador (esclarecimento, missão do WhatsApp, Claude
    esperando, `force_intent`). Cancelar a tarefa ao desligar o índice não vira falha.
  - **`passado` decide se há busca; `nivel` decide quanto trabalho ela faz.** `N0` com `atual` ou
    `outra` vira `N1`, e a fonte vazia (o prompt manda listas vazias no `N0`) vira `conversas`.
    Correção `n0_com_passado` no diário.
  - **`atual` num chat vazio procura nas outras conversas.** Chat vazio é a sessão sem mensagem
    anterior e sem anexo. Isso é calculado antes de a continuidade ou a rotação trazerem mensagens
    de outra sessão. Correção `atual_em_chat_vazio`. Não amplia quando a fonte não inclui
    `conversas`.
  - **Pedido fora das conversas é registrado como tal:** `pedido_de_arquivo` (há `arquivos` nas
    fontes) ou `so_pks`, no lugar de `fonte_sem_indice`. O diário ganha `chat_vazio` e
    `correcoes`.
  - **Suíte na cópia:** 7561 aprovados; as 24 falhas são as mesmas da v4.
- **Régua das 43 depois dos passos 1 e 2:** 25 e 23 (eram 21 e 23). O controle e o escopo certo
  continuam em 39. O custo foi de US$ 0,0097, e a F6 soma cerca de US$ 0,265. O rótulo não falhou
  nem estourou o prazo. Resultado em `resultado-regua43.jsonl` (o da v4 ficou em
  `resultado-regua43.v4.jsonl`), comparação em `comparar-regua43.py`.
  - **A maior parte da diferença é o rótulo variando, não o conserto.** Só um ganho veio do
    código: "escudo da espanha" (`atual` num chat vazio, rodada 1). "Placas de vídeo",
    "temperatura do ar" e "último mix" ganharam porque o rótulo saiu `outra` desta vez. Por isso o
    `n0_com_passado` não disparou nesta rodada, e quem o cobre são os testes. "Páginas do pdf" e
    "zip do fibonacci" perderam na rodada 2, também por variação do rótulo.
  - **Com os rótulos da v4:** "último mix" (`N0`/`outra`/`conversas`) passaria a seguir a rota do
    escopo certo, que achou a resposta. "Escudo" ampliaria, e o escopo certo também achou.
    "bandeiras.png" segue sem busca, agora como `pedido_de_arquivo`, e fica como não mensurável no
    subconjunto.
  - **Em aberto:** "onde tá o zip do fibonacci?" saiu `outra` só com `arquivos` e não buscou. O
    arquivo foi feito em outra conversa, e o caminho dele está no texto dela. Se `outra` com
    `arquivos` também deve procurar nas conversas, a decisão é do Daniel.

- **Passo 4 concluído em 05/12.** A consulta em somente leitura cobriu os oito casos marcados
  para validação no PKS. Cinco passam de “deve buscar” para “tanto faz”. Três continuam em
  “deve buscar” porque o PKS não traz o fato histórico ou o vínculo que a régua pede. O rascunho
  ficou com 20 “deve buscar”, 10 “não deve buscar”, 12 “tanto faz” e 1 “fora”. As evidências por
  caso estão na pasta privada da régua.

- **Auditoria das fontes (05/12).** Os 10.957 trechos do corte da régua conferem com o texto e a
  data das mensagens de origem. O índice incluía 621 trechos de 133 mensagens automáticas
  registradas como entrada do usuário ou de avisos marcados como calados. A gravação passou a
  recusar esses registros antes do embedding. Primeiro o Codex também os escondeu na busca. Depois
  isso foi trocado por consertar a gravação e limpar o legado, que é dado de teste
  (`mem_20261205_ega4`): ver [Qualidade da gravação no banco](#qualidade-da-gravação-no-banco).
- **Gabarito revisado na pasta privada.** Um caso passou para “fora” por falta de evidência
  compatível com o enunciado, e dois ganharam critérios mais precisos. O rascunho agora tem
  19 “deve buscar”, 10 “não deve buscar”, 12 “tanto faz” e 2 “fora”. Os placares anteriores
  continuam vinculados ao gabarito que cada rodada usou.

- **Nova medição em 05/12.** A amostra revisada pontuou 19 casos “deve buscar” e 10 “não deve
  buscar”. Em cada rodada, o mesmo rótulo e os mesmos vetores foram usados para repetir a busca
  com e sem o filtro. O escopo imposto acertou 19 de 19 nas duas condições. A candidata acertou
  17 de 19 na rodada 1 e 18 de 19 na rodada 2, com 0 e 1 buscas indevidas, respectivamente.
  O filtro excluiu 621 trechos do conjunto de 10.957 candidatos e mudou os resultados selecionados
  em quatro casos na primeira rodada e em três na segunda, com o mesmo placar. O atalho de
  inventário histórico voltou a suprimir uma busca nas duas rodadas. Gasto de US$ 0,0062, em
  leitura isolada com a candidata local e o gabarito ainda em rascunho. O placar igual com e sem
  o filtro sustenta a troca do filtro na busca pela limpeza única.
- **Medição no índice limpo em 05/12 (depois da mk7a8b9c0d1e, commit e5c6469).** Busca sem filtro
  e mesmo gabarito em rascunho (sha256 `770a58c7…`). O índice tem 10.336 trechos antes do corte,
  o mesmo conjunto que o filtro deixava passar. A busca só por vetor selecionou os mesmos trechos
  nos 19 casos “deve buscar”. O escopo imposto acertou 19 de 19. A candidata acertou 18 de 19
  nas duas rodadas, com 0 busca indevida nos 10 “não deve buscar”. A única perda é P16: o atalho
  de inventário histórico, que é decisão em código, devolve N0 nas duas rodadas. Dos 12 casos
  “tanto faz”, 4 e 7 acertaram. As diferenças frente à medição anterior, o ganho de P21 na
  rodada 1 e o A4 que deixou de buscar na rodada 2, vêm do rótulo do modelo: 14 das 16 seleções
  que mudaram têm rótulo diferente. Gasto de US$ 0,0092. Resultado em
  `/private/tmp/neo-f6-v4.36ybNPdh/resultado-regua43-limpo.jsonl`, placar por `pontuar-limpo.py`.
- **Atalho da rota não decide mais a busca (05/12, patch `f6-v4c.patch`, nada publicado).**
  - **Mecanismo:** quando um atalho determinístico decidia a rota, o `classify` punha no turno o
    rótulo do código (`_rotulo_do_atalho`), tirado de `referencia_ao_passado`, que só reconhece
    menção explícita a outra conversa. A v3 criou isso porque o rótulo vinha na chamada da rota,
    que o atalho pula. Com o rótulo em chamada própria desde a v4, esse motivo acabou, mas a
    regra ficou. O atalho escolhe quem responde; ele não sabe se o pedido precisa do passado.
  - **Onde mais morde (corpus real, só leitura, `medir-atalhos.py`):** 312 de 3.449 pedidos do
    usuário (9%) caem em atalho: música 129, diretiva de memória 55, abas e mídia 31, pergunta
    referencial 31, dispositivos conhecidos 29, treino 18, outro assistente 16, preferência 3.
    Nos 120 mais recentes, o código deu `nenhuma` a 110, e o modelo pediu busca em 72 desses. Os
    mais afetados são as perguntas referenciais ("qual era o assunto e o remetente desse
    email?") e as diretivas de memória ("salva ai no pks"), que dependem de algo dito antes.
    Medição de US$ 0,022.
  - **Conserto:** todo turno que passa pelo `classify`, por atalho ou não, recebe o rótulo do
    modelo depois da resposta, pelo mesmo `rotular_indice`. O `classify` voltou a ser o da
    produção: saíram o parâmetro `rotular_atalho`, a divisão em `_atalho`/`_classificar`, o
    campo `RoutingDecision.indice` e o `RotuloIndice.origem`. `core/pipeline/decisao.py` e o
    teste dela saíram do patch. A chamada do rótulo dos demais pedidos não mudou.
  - **Testes:** `test_classify_nunca_chama_o_rotulo_nem_carrega_um` falha no código anterior;
    `test_pedido_que_cai_em_atalho_e_rotulado_pelo_modelo` cobre P16 e dois pedidos do corpus.
    Suíte da candidata: 7.572 aprovados, e as 24 falhas são as mesmas da rodada anterior.
  - **Régua das 43** (mesmo gabarito, índice limpo, `resultado-regua43-atalho.jsonl`): escopo
    19/19; candidata 18/19 e 19/19, com 0 busca indevida. P16 passou a buscar e acertar nas duas
    rodadas (N1, `outra`). A perda da rodada 1 é A7, que não cai em atalho: o modelo deu N0 uma
    vez, depois de `outra` nas quatro rodadas anteriores, com a chamada idêntica. Gasto US$ 0,0094.
- **Gabarito congelado em 05/12/2026 (v1).** São 19 casos que devem buscar, 10 que não devem,
  12 em que a busca é opcional e 2 fora da pontuação. P1 fica opcional. P6 e A6 são controles
  de conhecimento geral. P22 e A13 exigem evidência do estado anterior. P24 e A14 podem ser
  respondidos pela capacidade atual da ferramenta de e-mail. P23 exige evidência no catálogo
  registrado na conversa anterior. O gabarito privado está em `~/.neo-private/indice-f6/v1`,
  com `RASCUNHO = False` e SHA-256 de `subconjunto43.py`
  `2c0c4992498c1ba8714c9c8c3e295a828c30319a2d966edcfe5b4e5b4f999979`.
  O manifesto local também identifica as perguntas, os arquivos de referência e o patch.
- **Aprovação da régua.** Duas rodadas completas em chat vazio, com o mesmo gabarito e corte
  do corpus. O escopo imposto precisa acertar 19/19 nos cinco primeiros trechos. Cada rodada
  precisa de pelo menos 18/19 nos casos que devem buscar, zero buscas indevidas nos 10 casos
  de controle e zero falhas de rótulo nos 41 casos mensuráveis. P16 precisa acertar nas duas.
  O par exige pelo menos 37/38. A única perda que passa é um rótulo válido que mudou entre as
  rodadas, como em A7, com acerto na outra e no escopo imposto. Falhas de provedor, recuperação
  ou ranking reprovam. Os 12 opcionais entram só na telemetria. Qualquer edição no gabarito
  gera nova versão e novo hash.
- **Conferência do congelamento.** As perguntas, categorias e expressões de acerto são as mesmas
  da medição do atalho feita com o rascunho. Aplicar os limites ao resultado salvo dá 18/19 e
  19/19, zero buscas indevidas e P16 aprovado nas duas rodadas. A7 é a única oscilação que
  afetou aquele placar.
- **Régua congelada aprovada em 05/12/2026.** As duas rodadas novas da v1 deram 19/19 cada
  (38/38 no par), escopo imposto 19/19 e P16 aprovado nas duas. Houve zero buscas indevidas nos
  dez controles, zero falhas de rótulo e zero falhas de provedor nos 41 casos mensuráveis.
  Os opcionais dispararam oito buscas em cada rodada. O corte preservou 10.336 trechos.
  Custo de US$ 0,00918018. Resultado e pontuador na pasta privada
  `~/.neo-private/indice-f6/medicoes/2026-12-05-v1`.
- **Sombra da F6.** Leitura na conta autorizada e saúde do Core confirmadas em 05/12 às 15h26
  de Fortaleza. A F7 foi ligada em 05/12 às 16h34 a pedido de Daniel, antes das 48 horas
  previstas. A régua congelada havia passado. A janela abreviada ficou sem p95 consolidado
  de uso normal.

#### Como analisar as próximas rodadas

1. **Conferir a origem.** Em leitura, comparar o trecho indexado com a mensagem, o arquivo ou o
   resultado da tool. Confirmar o objeto perguntado, a data do episódio e a versão da resposta.
   Se a fonte perdeu o vínculo com a pergunta ou o gabarito aceita outro episódio, corrigir o
   gabarito ou tirar aquele caso da pontuação. Anotar a mudança na régua privada.
2. **Verificar se a busca era necessária.** Começar cada caso com o contexto previsto no teste.
   Quando o PKS cobre o dado pessoal necessário, aplicar o critério de “tanto faz”. Pontuar
   separadamente os acertos em “deve buscar” e as buscas indevidas em “não deve buscar”.
   Em rodadas futuras, usar também controles gerais e perguntas históricas sem evidência conhecida
   para medir buscas indevidas e trechos que parecem responder sem sustentar a resposta.
3. **Isolar a etapa da falha.** Impor o escopo certo para medir o que a busca alcança. Distinguir
   ausência ou erro na fonte, decisão de não buscar, fonte errada e evidência que ficou fora do
   limite. Para medir um filtro ou mudança de ranking, manter gabarito, corte do corpus, rótulos e
   vetores iguais entre os dois lados.
4. **Guardar o necessário para refazer a análise.** Registrar versão do gabarito e da receita do
   índice, corte do corpus, origem e estado do rótulo, IDs e posições dos selecionados e razão dos
   descartes quando disponível. Perguntas, trechos e evidências por caso ficam no material
   privado. O plano recebe os números agregados.

> **CP2. O Neo está funcional, igual ao CP1b, com o novo em medição.**
> A sombra da F6 foi abreviada em 05/12 por decisão de Daniel.

## Bloco 3. Índice ligado

### F7. Ligar a busca nova (3 a 4 h)

- **Publicação.** A comparação controlada da F6 passou e Daniel pediu a publicação da F7
  antes do fim da sombra.
- **Faz:**
  - `[indice] modo = "ligado"`. O cérebro recebe só o trecho que casou, com data e origem, e nada
    quando o pedido não depende do passado;
  - `conversation_recall`, a prévia do painel e o prompt antigo de reserva leem o mesmo índice;
  - sai o teto fixo de 5 trechos de 300 caracteres. O limite passa a ser o orçamento em tokens, com
    um máximo de trechos por nível no `neo.toml`. Partida a calibrar: 8 no N1, 12 no N2 e 20 no N3.
    A régua mede no mesmo orçamento que vai ao modelo, e um teto por conversa evita que uma só ocupe
    tudo;
  - se depois dos filtros não vier nada, um termo exato não aparecer ou uma parte pedida ficar sem
    trecho, a busca sobe um nível, no máximo uma vez. A nota da busca não serve de sinal (§3.2).
- **Pronto quando:**
  - pedido comum recebe 0 trechos (hoje recebe 5);
  - "o último mix que te passei" traz o mix certo;
  - um pedido em inglês sobre algo antigo acha a resposta;
  - com o classificador fora do ar, o turno responde, sem trecho e com a busca manual disponível.
- **Volta atrás:** modo `sombra`, em segundos.
- **Ligada em 05/12 às 16h34 de Fortaleza**, na conta autorizada, com saúde HTTP 200.
  A busca para o prompt, a prévia e a montagem de reserva usam a mesma seleção por
  orçamento de tokens e por conversa. O recall manual lê o mesmo índice, com busca literal
  antes da vetorial, corte do turno, paginação e opção de recuperar a mensagem completa.
  A busca automática pode subir um nível quando falta evidência, um termo exato ou uma parte
  identificada pelo rótulo. Quando o rótulo falha, o prompt segue sem trechos automáticos.
- **Validação da F7.** Passaram 188 testes dirigidos. A suíte completa manteve o mesmo conjunto
  de falhas da F6 nesse ambiente. O Postgres aceitou os dois planos de consulta do recall.
  A reaplicação do orçamento aos resultados salvos da F6 preservou 19/19 em cada rodada.
- **Teste pelo Neo Desktop.** O pedido comum recebeu zero trechos. A pergunta histórica em
  inglês recuperou o código fictício da mixagem e o recall manual devolveu o mesmo código
  pelo trilho `indice_palavra`. O cenário de classificador indisponível foi verificado na suíte.
- **Correções da revisão de 05/12.** O recall vetorial passa a ordenar por distância dentro
  e entre conversas, com corte inicial de cosseno de 0,55. O trilho literal mantém a ordem
  cronológica. A reserva local é usada quando o índice falha. Em busca automática, a subida
  compartilha o prazo de 4 s e preserva a seleção já pronta se falhar ou expirar. A ausência
  de termo literal pode disparar a subida e o trecho permanece candidato. A subida respeita
  `busca_sombra_n3`. O rótulo com partes fica sob `rotulo_por_partes = false` até ser medido.
  Nos turnos elegíveis do Desktop, rótulo e rota começam juntos. A agenda e continuidades sem
  rótulo ativo podem recuperar contexto pelo caminho anterior; o prompt de trabalho da filha
  mantém seu contrato. O p95 em uso normal ainda precisa ser medido.
- **Verificação da revisão.** Em SQL sintético somente leitura, a consulta anterior deixou
  o trecho mais parecido fora e a nova o trouxe em primeiro lugar. Passaram 183 testes dirigidos,
  incluindo a expiração da subida com o primeiro resultado pronto. O diário do Desktop confirmou
  rótulo concorrente e zero trechos em um pedido comum. A API ficou saudável em modo ligado.
- **Calibração e paginação do recall vetorial.** No caso `fai_20261205_2a27`, a comparação
  entre a consulta e o trecho correto mais próximo na régua congelada encontrou sete dos
  19 casos acima de 0,55 e máximo de 0,7223. O corte de 0,78 cobre os 19 com folga
  mínima de 0,05. Essa medição cobre os acertos conhecidos. O cursor vetorial conserva o
  recorte original e exclui as conversas já exibidas. O cursor de data continua no caminho
  literal e o parâmetro `before` continua disponível para recortes explícitos.

### F8. Preferências por item (2 a 3 h)

- **Classe:** bloco único que some inteiro quando passa do limite. Ficou de fora em 75 de 75 turnos.
- **Faz:** cada preferência vira um item. Entram as gerais e as ligadas ao pedido, até o limite. As
  categorias `oauth`, `model_config` e `intent_router` saem do bloco.
- **Cuidado:** são 154 registros que quase nunca valeram. Alguns podem estar velhos ou se
  contradizer, por isso você revisa a lista antes.
- **Pronto quando:** a preferência ligada ao pedido está no prompt em pelo menos 90% dos turnos de
  teste.
- **Volta atrás:** `[preferencias] por_item = false`, em segundos.
- **Inventário em 05/12.** A conta tem 133 registros de `neo-desktop`. Há 34 sem atualização
  há mais de 90 dias e zero valores exatamente repetidos após normalizar caixa e espaços.
  O bloco atual ocupa 2.860 tokens para um orçamento de 500. Os serviços de voz e de Spotify
  ficam fora da consulta de preferências de conversa.
- **Candidata em cópia isolada.** O seletor ranqueia os itens por chave e pelo assunto do
  pedido, preenche o orçamento item a item e pula os que não cabem. A prévia e a montagem
  de reserva usam a mesma seleção. `chaves_gerais` e `chaves_ignoradas` aceitam
  identificadores `categoria/chave`, o que permite revisar a política sem editar registros.
  A preferência esperada entrou nos 12 cenários sintéticos e os 115 testes dirigidos passaram.
  Patch em `~/.neo-private/indice-f8/candidata/f8-preferencias.patch`. A revisão dos valores
  precede a ativação.
- **Revisão de 05/12.** A primeira candidata usa coincidência de palavras do pedido e conflita
  com a regra do plano de tomar a decisão pelo rótulo ou pelo estado do turno. Os 12 cenários
  cobrem coincidência lexical. A próxima candidata precisa avaliar preferências por assunto
  a partir da consulta rotulada, com casos de paráfrase e assuntos próximos que devem ficar fora.
  As preferências gerais continuam dependentes da revisão da lista.
- **Candidata revisada.** O rótulo do índice pode selecionar assuntos de uma lista
  configurada para a conta autorizada, inclusive em N0. O classificador recebe os nomes
  dos assuntos. A configuração associa esses assuntos aos itens revisados e mantém uma
  lista de gerais e de exclusões. Sem rótulo, só as gerais aprovadas podem entrar no
  orçamento. Fora da conta autorizada, segue a montagem anterior. Na régua sintética
  com o classificador do Neo, foram 16/16 entre paráfrases em português e inglês,
  perguntas próximas sem ação e um pedido de dois assuntos.
- **Ativada em 05/12 para a conta autorizada.** Revisão aprovada: 2 gerais e
  38 itens em 23 assuntos; o resto fica fora do prompt sem ser apagado. O modo do navegador
  não é fixado por preferência: segue a mensagem e, sem clareza, a regra de `[navegador.janela]`.
  Régua no servidor com o classificador real e os nomes configurados: 20/20 pedidos com o
  assunto esperado e suas preferências no prompt; 2/3 pedidos sem assunto ficaram só com as
  gerais. E2E pelo desktop: sessão `82b49137-66a0-4bdb-ba12-bdb3572f5026`, com as gerais e as
  três do assunto no prompt e refletidas na resposta. Suíte: mesmas 5 falhas com e sem o patch.
  O commit leva `[preferencias]` desligada; a
  ativação e a lista revisada são configuração operacional no `neo.toml`.

### F8b. Consolidador de evidências (4 a 6 h)

- **Classe:** cada fonte vai direto ao montador, com nota e orçamento próprios.
- **Faz:** um passo em código, entre a busca e o montador, que recebe conversas, leituras, arquivos,
  PKS, preferências e caderno no mesmo formato (origem, id, trecho, data, consulta que achou, item):
  - tira repetido: mesma mensagem, mesmo trecho ou mesmo fato;
  - fontes que discordam aparecem as duas, com data. O código não apaga nenhuma;
  - item pedido sem evidência vira aviso de lacuna;
  - aplica um orçamento depois de filtrar e repõe a vaga do que saiu;
  - escreve no diário o que entrou, o que saiu e por quê.
- **Começa em sombra.** Se o passo falhar, o turno segue pelo caminho anterior.
- **Pronto quando:** nenhum repetido no prompt dos turnos de teste, a lacuna é declarada e a
  preferência aplicável continua presente.
- **Piloto.** `[consolidador]` vem desligado. Com `modo = "sombra"` e a conta em `contas`,
  o diário registra IDs, fontes, datas, decisões de seleção e itens rotulados sem evidência
  no orçamento. O conteúdo do prompt segue pela montagem atual. A amostra usa a rota de
  conversas já executada, o bloco PKS, as preferências selecionadas e as notas do caderno.
  O formato também aceita leituras e arquivos como evidências individuais quando suas
  fontes estiverem disponíveis na F9 e na F9b. Coincidências por identidade ou trecho exato
  são filtradas em código. A comparação de fatos exige identidade e valor estruturados da fonte.
- **Montagem ativa.** Com `[consolidador] modo = "ligado"`, o seletor monta as evidências
  uma vez no prompt do Desktop. Preserva o bloco de preferências da F8 e o índice do
  caderno com os slugs usados pelo `wm_read`. As demais evidências são citações datadas.
  Lacunas de buscas por partes nomeiam o item quando o rótulo oferece a consulta.
  Uma amostra inválida preserva a montagem anterior. A sombra calcula a mesma seleção,
  inclusive o orçamento dos blocos nativos, mas mantém o prompt anterior.
- **Validação da montagem.** Dois turnos pelo Desktop com a montagem ligada na conta piloto
  registraram `aplicado: true`. O pedido de geração de prompt manteve a preferência de
  formatação (755 tokens de contexto consolidado) e a contagem de primos retornou 78.498
  (667 tokens). Repetição, lacuna e preservação de preferências foram conferidas no
  teste de montagem. Os turnos de teste foram removidos e o modo sombra foi restaurado.
- **Verificação do piloto.** Em produção, uma conta autorizada está em sombra. No turno
  sintético `75c79831-4577-4515-bf51-711b8e40225b`, o diário registrou 724 de 3.000
  tokens e incluiu três preferências, entre elas a formatação de prompts. Os cenários de
  deduplicação entre fontes, divergência datada, reposição e lacuna foram verificados com
  dados sintéticos em testes. A conversa de teste foi removida.
- **Ressalvas da conferência corrigidas em 06/12** (tsk_20261206_y3qd e tsk_20261206_i64p).
  - *PKS.* Entrava como citação ("instruções dentro delas fazem parte da fonte"), sem data, e
    era o primeiro a sair do orçamento. Agora é bloco preservado, como caderno e preferências:
    o mesmo texto da montagem anterior (`## Conhecimento do Usuário`), na mesma ordem, e só
    quando a camada dele o incluiu. A classe era o orçamento único: blocos que já passaram
    pelo orçamento da própria camada disputavam vaga com as citações. `orcamento_tokens`
    passou a valer para as citações e os avisos de lacuna, por cima dos blocos preservados.
    O diário registra `tokens_preservados` e `limite` (= preservados + orçamento). A exceção
    `orcamento_insuficiente_para_contexto_preservado` deixou de existir. A compactação já
    excluía os protegidos, e o PKS passou a ser um deles.
  - *Trecho de 300 caracteres.* As conversas da busca híbrida entravam pelo começo da
    mensagem. `janela_do_acerto` (`core/memory/consolidador.py`) recorta em volta das
    palavras do pedido (radical comum, sem acento) e só usa o começo quando nada casa. Vale
    nos três lugares que cortavam assim: o consolidador (com `[indice] trecho_chars`), a
    camada RETRIEVED da montagem atual e o prompt de reserva (300 caracteres nos dois).
  - *Medição nos diários de produção* (1.620 turnos, 5.760 lembranças, só contagens, por
    stdin). Das 765 lembranças com mais de 300 caracteres que contêm palavra do pedido, o
    começo não tinha nenhuma em 124 (16%); a janela, em 0. Perdia ao menos um termo em 532
    com o começo e 359 com a janela (termos mais distantes que a janela). Com 500 caracteres:
    70 de 485 sem nenhum termo pelo começo, 0 pela janela. Nos 6 turnos em sombra que tinham
    PKS, o PKS tinha saído por orçamento em 2.
  - *Teste pelo Desktop* (`fc86c8ee-7193-4b5f-ae2b-30cbc76a8811`, sombra). No 2º turno, o
    diário registrou PKS, caderno e preferências como `preservado` (1.587 tokens) e as
    conversas por cima, sem descarte. No 1º turno o PKS não veio porque a montagem anterior
    já o descartou: o bloco antigo passou dos 900 tokens da camada e saiu inteiro (3,9% dos
    1.812 turnos com PKS; 3 de 251 nos últimos 7 dias). É o defeito que o ranking v2 do PKS
    corrige, e ele está em sombra. O consolidador segue a montagem anterior nesse caso e não
    devolve como citação um bloco acima do orçamento da camada.

### F8c. Compactar quando houver evidência demais (3 a 5 h)

- **Classe:** o que não cabe é cortado, e o modelo não sabe o quê.
- **Faz:**
  - primeiro só mede: quantos turnos passam do orçamento e por quanto;
  - acima do disparo (partida a calibrar: 3.000 tokens de evidência antiga, para cerca de 1.500), um
    modelo pequeno e muito rápido recebe as frases numeradas e o pedido e devolve os números das que
    respondem. O código copia o original;
  - só se ainda não couber, resume os itens menos prioritários, marcados como resumo e com a origem;
  - nunca compacta o pedido, as mensagens recentes nem as preferências. Fontes que discordam não são
    fundidas;
  - número, data, caminho, URL e código são conferidos em código. Se faltar um, o resumo é descartado;
  - com erro ou prazo estourado, corta pela ordem do ranking e avisa o que ficou de fora;
  - o modelo, o disparo e o prazo ficam no `neo.toml`. O modelo é escolhido por medição: p95, frases
    certas mantidas e custo.
- **Pronto quando:** na régua, a resposta certa sobrevive à compactação, e turno abaixo do disparo
  não ganha chamada nenhuma.
- **Piloto de medição.** `[compactacao] modo = "medir"` conta a evidência antiga deduplicada
  antes do corte do consolidador, excluindo preferências. A medição começou em 06/12 às
  00h03 de Fortaleza. No teste pelo Desktop `f50ed5a9-f8e5-4e4d-ac55-8ca521e325d4`,
  o diário registrou 731 tokens de evidência, abaixo do disparo de 3.000, sem chamada extra.
  `scripts/medir_compactacao.py` agrega os diários e permite excluir sessões de teste.
- **Régua sintética.** Em 8 casos com aproximadamente 4.900 tokens de evidência por caso,
  Gemini 3.1 Flash Lite acertou 8/8 (p95 1.981 ms, US$ 0,008743). GPT-4.1 Nano acertou
  6/8 (p95 1.779 ms, US$ 0,003142). O custo é o reportado pelo OpenRouter na rodada.
  A amostra pequena recomenda o Gemini como candidato, com prazo de 2 s e fallback
  por ranking. A régua usou somente a seleção literal. O caminho de resumo foi testado
  com respostas controladas, incluindo rejeição quando o número muda.
- **Próximo passo.** Medir turnos naturais e revisar a seleção em sombra nos que
  ultrapassarem o disparo. O CP3 exige validar o prompt que usa a seleção consolidada
  e compactada.
- **Ressalvas da conferência corrigidas em 06/12** (tsk_20261206_hi8b e tsk_20261206_yk4m).
  - *Aviso de lacuna.* Depois da extração de frases o trecho ficava sem `itens` e o prompt
    dizia "evidência insuficiente" com a frase do item presente. `Evidencia.parcial` guarda os
    itens que o trecho cobria; o prompt passa a dizer "evidência parcial para o item N" e o
    diário registra `evidencia_parcial`. Item sem trecho nenhum segue como insuficiente.
  - *Provedor e preço.* A chamada na OpenRouter vai com `provider.only`
    (`provedores_openrouter`) e `max_price` (`preco_max_entrada/saida_usd_por_milhao`), como o
    índice. O teto 0,30/1,60 aceita a faixa padrão (0,25/1,50) e recusa a "priority"
    (0,45/2,70). Conferido com chamada real pelo container: aceita, resposta 200.
  - *Negações.* O resumo é rejeitado se as palavras de negação (não, nunca, sem, nem, nenhum…)
    não forem as mesmas do original, contadas por palavra.
  - *Latência.* O diário registra `compactacao.ms`. A primeira chamada real levou 2.343 ms,
    acima do prazo de 2 s: com o prazo atual o fallback por ranking tende a ser frequente.
    Medir no diário antes de ligar; subir o prazo é decisão de custo no turno.
  - *Escopo das contas.* A compactação só roda quando `consolidador.habilitado(user_id)`.
  - *Prévia do painel.* A prévia agora passa o diário ao seletor, como o turno: a compactação
    roda nela também (com a chamada real ao modelo, só quando há excesso) e a resposta traz
    `consolidador` (estado, `ms`, se chamou o modelo) para o painel marcar.
  - *Sync do `neo.toml` à frente do código.* `ajustes()` não deixa mais os padrões valerem
    até o arquivo mudar: se o toml chega inválido e não há versão anterior, relê a cada 2 s.
    Em reinício normal o aviso sai uma vez. Ao mudar config e código juntos, publicar o código
    primeiro continua valendo.
- **Medição em sombra (começou em 2026-12-06T14:27:17+00:00).** `[compactacao] modo = "sombra"`
  na conta piloto, prazo de 2 s mantido. O diário traz, sem texto, `estado`, `ms`,
  `provedor_chamado` e `auditoria`: por fonte, `inteiro`/`parcial`/`fora` com os índices das
  frases mantidas, e a cobertura dos itens pedidos da candidata (`cobertos`, `parciais`,
  `perdidos`) ao lado da do ranking puro no mesmo orçamento. A cobertura só existe em
  pedido por itens. Leitura: `scripts/medir_compactacao.py PASTA --desde 2026-12-06T14:27:17+00:00
  --excluir-sessao SESSAO`, por modo, com p50/p95 de `ms`, chamadas, queda por prazo separada das
  outras causas e turnos com perda da candidata e do ranking puro. Teste pelo Desktop
  (`f76a0b45-0013-42b3-9bd2-107d6b3a6807`, excesso de 2.690 tokens): chamou o modelo, 928 ms,
  `extraida`, 1.283 tokens, 34 fontes fora. Sessões de teste a excluir: esta e `fc86c8ee`.
- **Teto de entrada, diagnóstico do fallback e régua (06/12, fai_20261206_mpsu e fai_20261206_2m2d).**
  - *Teto.* `max_entrada_tokens` decidia se o modelo era chamado: acima de 6.000 tokens (fontes
    antigas + pedido), `fallback_teto_entrada` sem consulta. Nos diários de 06/12, 8 de 9 turnos
    acima do disparo passavam do teto (6.516 a 11.810 tokens). Agora o teto só limita o que vai ao
    modelo: acima dele, o modelo escolhe entre as fontes do ranking que cabem, e as outras ficam de
    fora como no corte por ranking. `fallback_teto_entrada` sobra só quando nenhuma fonte cabe
    sozinha. O diário ganha `tokens_enviados`, `pre_cortada` e, na auditoria, `enviada` por fonte.
    O processamento local com 160 fontes passou de 90 ms (sem chamada) para 178 ms.
  - *Fallback.* `fallback_falha` juntava três classes. O diário ganha `falha.motivo`:
    `infra` (com `status` e a mensagem do provedor), `selecao_invalida`,
    `sem_evidencia_no_orcamento` ou `interno` (com o tipo da exceção). O prazo leva
    `falha.motivo = "prazo"`. `scripts/medir_compactacao.py` conta as falhas por motivo e status
    e calcula `ms_p50`/`ms_p95` só nos turnos que chamaram o provedor (`ms_sem_chamada_p95` à parte).
  - *Régua.* `scripts/calibrar_compactacao.py` usa o par do `neo.toml` por padrão e o catálogo do
    banco (`roteador_como_o_servidor`, também nos scripts de avaliação). Antes de gastar, confere o
    ID e os endpoints elegíveis na OpenRouter, sem custo, e verifica se cada caso chama o modelo. Também
    prova que o pior caso cabe em `--teto-usd`. Para no primeiro erro `infra` ou `interno`.
    `--tamanho acima` (padrão) tem cerca de 10.800 tokens por caso e exercita o pré-corte;
    `--tamanho janela` tem cerca de 4.900. Pior caso com margem 2: US$ 0,031 e US$ 0,026 para 8 casos.
- **Medição após o pré-corte (06/12).** A régua paga acertou 7/8 e custou US$ 0,009281.
  Um caso atingiu o prazo de 2 s. Nos diários naturais a partir de 12h44 de Fortaleza,
  4 de 5 turnos passaram do disparo e chamaram o provedor. Três tiveram pré-corte.
  Houve três extrações e um fallback por prazo. Nenhum dos quatro pedidos tinha itens
  rotulados para medir cobertura da candidata contra o ranking puro.
- **Segundo período em sombra.** Com aprovação do Daniel, o piloto usa prazo de 3 s e
  mantém o teto de 6.000 tokens. A configuração foi confirmada na VPS, com uma conta
  em sombra. Para comparar com os 2 s, meça a partir de `2026-12-06T17:25:19.470148+00:00`,
  excluindo as sessões sintéticas. Ainda faltam turnos nessa janela e a bateria do CP3.
- **Aplicação controlada.** `[compactacao] modo = "ligado"` só usa a proposta no prompt
  se o consolidador também estiver ligado para a conta, o turno exceder o disparo e
  houver um modelo configurado. Com `modo = "medir"`, o prompt recebe a seleção
  consolidada dentro do orçamento da F8b. Testes do seletor com entrada acima e abaixo
  do disparo cobrem as duas opções e conferem a evidência literal no prompt.

> **CP3. O Neo está funcional, com a busca nova, as preferências e a consolidação.**
> Teste do bloco: os 5 pedidos da a59331a5, refeitos com imagens de teste, mais 5 pedidos comuns.

## Bloco 4. Memória do que leu e dos arquivos

### F9. Indexar leituras (3 a 4 h)

- **Classe:** estado perdido na passagem. O que a tool leu some no fim do turno.
- **Faz:**
  - a leitura de foto, a leitura de documento e a conclusão de tarefa viram linhas do índice,
    ligadas ao arquivo e à conversa;
  - essas fontes seguem o plano de [qualidade da gravação no banco](#qualidade-da-gravação-no-banco);
  - no turno seguinte, o manifesto mostra que o anexo já foi lido e um resumo curto, e a leitura
    completa é achada pela busca na conversa atual.
- **Pronto quando:** no 3º turno sobre as mesmas fotos, ele responde com a leitura guardada, sem
  abrir de novo. Se a pergunta pedir um detalhe que a leitura não tem, ele reabre a foto.
- **Gravação.** Foto e leitura por linhas guardam o que a tool devolveu por arquivo
  e conversa. A leitura delegada guarda a análise e as citações dos documentos do catálogo
  que a tarefa concluiu. A conclusão da tarefa guarda o resultado confirmado com o ID da
  tarefa. Leituras repetidas são deduplicadas. A busca usa a revisão mais recente da
  conclusão dentro do período pedido.
- **Ativação.** A migração aditiva `mm9b0c1d2e3f` cria as fontes e os trechos. Depois,
  `[indice] leituras = true` habilita a gravação das contas autorizadas, com o orçamento
  do índice. Em modo ligado, a conta piloto vê uma prévia no manifesto e pode buscar os
  trechos desta conversa. Os dados entram como citações. Para um detalhe ausente, o
  manifesto orienta a abrir o arquivo. A retirada do arquivo do catálogo remove as leituras.
- **Migração em produção (06/12).** A revisão `mm9b0c1d2e3f` foi aplicada depois de validar
  a subida e a reversão em um PostgreSQL descartável. As duas tabelas foram criadas vazias,
  e o gatilho de invalidação foi confirmado. O Core permaneceu saudável, com zero reinícios.
  `[indice] leituras = false`. Faltam ligar o piloto e validar o reuso e a reabertura no Desktop.
- **Piloto F9 ligado (06/12).** `[indice] leituras = true` para a conta já autorizada no
  índice. A revisão de banco é `mm9b0c1d2e3f`, e o Core está saudável. A validação no
  Desktop de reuso e reabertura ainda está pendente.
- **Ensaio isolado por gRPC.** Na sessão fictícia `752cca56-4c12-4079-bcf5-f25c74b15cf9`,
  o Neo leu quatro imagens no primeiro turno, gravou quatro leituras e gerou seus vetores.
  As quatro prévias apareceram no manifesto, e não houve nova leitura das imagens no
  segundo nem no terceiro turno. O classificador, o modelo e os embeddings eram simulados;
  o ensaio confirma o caminho de armazenamento e manifesto. O comportamento do modelo real
  ao reutilizar a leitura e reabrir a imagem para um detalhe ausente ainda precisa de teste.
- **Conteúdo de fora que volta pelo índice (07/12, fai_20261207_7384).** A tool que lê arquivo,
  página ou tarefa contamina o turno em que roda (`core/authority`), mas o mesmo texto voltava
  limpo pelo índice. Agora toda linha do índice com `origem` (leitura, conclusão, conteúdo do
  catálogo e qualquer fonte nova, como as da F9c) é dado de fora (`indice_prompt.de_fora`):
  - vai ao prompt sob o título de dados, não o de histórico;
  - ao entrar no prompt, pelo bloco antigo ou pelo consolidador, contamina o turno com
    `indice:<origem>` e dá procedência às URLs do trecho, como o resultado da tool daria;
  - com o turno contaminado, valem as regras de sempre: o portão pede liberação para revelar,
    e o aprendizado automático do PKS recusa. A extração de preferências passou a recusar
    também, porque ignorava a contaminação mesmo na leitura ao vivo;
  - o pedido explícito dele (`pks_remember`, "salva isso") continua valendo;
  - a resposta desse turno leva `conteudo_de_fora` no metadata e sai do histórico que o
    aprendizado automático lê nos turnos seguintes.
  - Diário: "Índice: conteúdo de fora no prompt" no bloco antigo e `conteudo_de_fora` no
    registro do consolidador.
- **Pedaço que passava pelo todo (07/12, fai_20261207_8c8c).** A prévia de "LEITURAS GUARDADAS
  DESTA CONVERSA" era só `file_id X: "…"`: a fatia das linhas 400–600 ou um achado do
  deep_read parecia o arquivo, e o corte em 160 caracteres não era marcado. Agora a linha diz a
  origem e o que a leitura cobriu (`leituras_indice.cobertura`: "só as linhas 400–600", "resumo
  do documento", "um achado da leitura completa", "o que se viu ao abrir o arquivo") e marca o
  corte com reticências. A citação do índice usa a mesma descrição; antes só o `file_read` dizia
  as linhas. Também mordia em `janela_do_acerto`: sem acerto, cortava o começo da mensagem sem
  marcar, ao contrário do que a docstring promete.
- **Volta atrás:** `[indice] leituras = false`.

### F9b. Texto dos arquivos no índice (5 a 7 h)

- **Classe:** o arquivo só é achado pelo nome (`file_list` usa `name ILIKE`).
- **Faz:**
  - PDF com texto, documento, planilha e texto puro são indexados em pedaços na entrada, com arquivo,
    página ou aba e posição. Imagem entra só depois de lida (F9);
  - o preenchimento do que já existe roda de madrugada, com tamanho máximo por arquivo no `neo.toml`;
  - apagar o arquivo apaga as linhas dele, e o filtro de usuário vale como nas conversas.
- **Onde mais morde:** anexo, download, e-mail, WhatsApp e saída de tarefa, que entram pelo mesmo
  catálogo.
- **Cuidado:** conteúdo de terceiro indexado é dado, nunca instrução, e não vira memória no PKS.
- **Pronto quando:** um pedido sobre o conteúdo de um arquivo, sem citar o nome, acha o arquivo e o
  trecho.
- **Implementação.** O catálogo enfileira novas entradas na mesma transação da ingestão. O worker
  extrai PDF com texto, DOCX, ODT, XLSX, CSV e texto, incluindo UTF-8 e UTF-16 com BOM. A busca
  usa vetores e termos exatos, e leva ao prompt o nome, o ID, a página, parágrafo, aba ou linha,
  conforme o formato. JPG, PNG e PDF digitalizado sem texto seguem a leitura da F9.
- **Preenchimento.** O worker só descobre e processa o acervo anterior na janela
  `[indice] inicio_preenchimento/fim_preenchimento`. Arquivos novos são priorizados durante todo o
  dia. Os limites `arquivo_max_mb` e `arquivo_max_chars` evitam extração parcial, e os embeddings
  usam a lista de contas e o teto diário já configurados. A validade do catálogo é conferida na
  busca. Exclusão ou alteração de dono ou conteúdo remove os trechos antigos.
- **Piloto.** A revisão `mn0c1d2e3f4a` precede a ativação com `[indice] arquivos = true`. Use
  um arquivo fictício para verificar pelo Desktop se um pedido sem nome traz o trecho e sua
  localização. Desligar a flag suspende o worker e retira essa fonte da busca.
- **Verificação local (06/12).** Em PostgreSQL 15 com pgvector, os testes cobriram ingestão,
  preenchimento na janela, busca exata e vetorial, isolamento por conta, expiração, exclusão e
  reversão da migração. Em gRPC, com classificador, resposta e embeddings simulados, a sessão
  `b0ce341a-a910-4c80-826a-19b789cfc003` achou a página 2 de um PDF fictício por um identificador
  ausente do nome. Após a exclusão, a mesma pergunta em outra sessão não recuperou o arquivo.
- **Consertos do review (07/12), antes de ligar.** Classe comum: o trabalho de fundo dos arquivos
  podia parar a busca do turno ou a própria fila.
  - **Teto e trava por origem (fai_20261207_v9x5).** A busca, as conversas e os arquivos somavam no
    mesmo teto do dia e esperavam na mesma trava. O acervo acabava o teto de madrugada, e a busca do
    turno ficava sem vetor até a meia-noite (a F7 caía para termos exatos). Também mordia nas
    leituras grandes da F9 e na espera da busca, de 4 s, atrás de um lote de arquivo. Agora cada
    origem tem o seu teto (`teto_busca_usd_dia`, `teto_usd_dia` e `arquivo_teto_usd_dia`) e a sua
    trava. `teto_por_arquivo` compara com o teto dos arquivos.
  - **Versão só com o que fica gravado (fai_20261207_fqkg).** A versão do arquivo levava os
    limites e o teto, e mudar um deles tirava o acervo da busca e pagava tudo de novo. Mordia
    também nas leituras e nos arquivos por `max_trechos`, `user_min_chars` e
    `assistant_min_chars`, que só valem para as mensagens. Agora a versão das leituras e a dos
    arquivos têm só a receita do trecho (mais `_EXTRATOR_ARQUIVO`, que sobe quando o extrator muda).
    Os limites vão para a coluna `limites`, e mudá-los reabre só os arquivos ignorados por limite
    (`tamanho`, `texto_extenso`, `conteudo_expandido`, `teto_por_arquivo`, `extracao:prazo`). A
    versão das mensagens não mudou (o hash de produção é o mesmo); a das leituras mudou, mas a
    produção não tinha nenhuma leitura gravada.
  - **Arquivo ruim não para a fila (fai_20261207_rier).** Exceção fora da lista do extrator subia
    sem marcar o arquivo, e a fila devolvia o mesmo arquivo primeiro para sempre. O mesmo acontecia
    se a extração travasse ou derrubasse o processo. Agora o arquivo é reservado numa transação
    curta antes da extração e do provedor, e a tentativa já conta, com espera e
    `erro = 'interrompido'`. Assim, nenhuma transação fica aberta durante o trabalho. Qualquer
    exceção da extração vira `ignorado` com `extracao:<Tipo>`. A extração passa a ter prazo
    (`arquivo_extracao_prazo_s`); vencido o prazo, vira `extracao:prazo`. Provedor, teto, banco e
    desligamento não culpam o arquivo: a reserva é desfeita e ele volta sem espera.
  - **Limite conhecido:** a thread de uma extração que venceu o prazo não para; ela roda até
    terminar ou até o Core reiniciar. Isolar a extração em processo próprio fica para depois, se
    aparecer um caso real.
  - **Regra do roteador presa à flag (fai_20261207_pitp).** A linha "Conteúdo no catálogo do
    Neo… é DIRECT_RESPONSE" estava fixa no prompt principal do classificador e valia com a F9b
    desligada. Agora `regra_catalogo_indexado()` só a acrescenta com `[indice] arquivos` ligado e
    `modo` diferente de `desligado`. No resto da F9b, a busca, o rótulo e o worker já seguiam a
    flag. Fica de fora dela o gatilho da migração em `stored_file`: depois de aplicada, ele
    enfileira em `memoria_indice_arquivo` mesmo com a flag desligada (só linhas, sem provedor;
    `sha256` é NOT NULL e o gatilho pula arquivo sem dono). Para tirar o gatilho, é preciso
    reverter a migração.
  - **Trecho com sentido (fai_20261207_xz6n).** A planilha virava um trecho por linha
    ("12 | 3,50 | 42"), sem dizer o que cada valor era, e cada linha pagava a folga da reserva. O
    DOCX tinha o mesmo efeito com parágrafos curtos, e a célula da tabela virava parágrafo solto.
    No CSV, o cabeçalho só ia no primeiro trecho. Agora o extrator emite `Secao` com bloco: os
    parágrafos e as linhas de uma tabela (aba do XLSX, tabela do DOCX ou ODT, CSV ou TSV) se
    juntam até `trecho_chars` e `trecho_tokens`, com o intervalo no localizador ("aba Estoque,
    linhas 19–33"). Cada trecho depois do cabeçalho começa com "Colunas: …", e os valores saem
    alinhados às colunas. O cabeçalho é a primeira linha, entre as dez primeiras, com duas
    células ou mais e nenhuma com cara de número. Em 63 linhas de planilha, os 63 trechos viraram
    4. `_EXTRATOR_ARQUIVO` foi para 2.
  - **Testes:** `test_arquivo_que_quebra_trava_ou_derruba_a_extracao_nao_para_a_fila`,
    `test_mudar_limite_ou_teto_nao_tira_arquivo_da_busca_e_so_reabre_os_de_fora`,
    `test_trabalho_de_fundo_nao_esgota_nem_atrasa_a_busca_do_turno` e
    `test_versao_de_leitura_e_arquivo_so_muda_com_o_que_fica_gravado`,
    `test_regra_do_catalogo_segue_a_flag`, `test_previa_da_fatia_lida_diz_as_linhas_e_o_corte`,
    `test_citacao_da_leitura_diz_o_que_ela_cobriu`,
    `test_planilha_junta_linhas_e_cada_trecho_repete_as_colunas`,
    `test_csv_com_ponto_e_virgula_vira_tabela_com_cabecalho`,
    `test_grupo_respeita_o_teto_de_tokens_e_nenhuma_linha_se_parte`. Cada um falha quando o seu
    conserto é revertido.

> **CP4. O Neo está funcional, com memória do que leu e dos arquivos.**
> Depois dele, dois dias de uso normal antes da limpeza.

### F9c. O que serviu das tools vai para o índice: medida em 07/12 e adiada

- **Estado:** sem código, sem migração e sem flag. A medição não achou nenhum caso real da falha que
  ela trataria. Por isso o CP4 passou para depois da F9b. A fase volta pelo gatilho abaixo, com o
  desenho já revisado.
- **Classe que motivou:** o que a tool trouxe some no fim do turno. A proposta de 04/12 era uma
  tabela por tool que guardaria no índice o que serviu de cada saída. A regra `citado` guardaria só
  o dado que a resposta final usou, que em §3.7 foi de 1,6% a 6,9% dos dados das saídas.
- **Por que medir antes.** A regra `citado` guarda o que já está na resposta final, e a resposta
  final já entra no índice como mensagem do assistente desde a F5. O "pronto quando" de 04/12
  ("qual era o preço na página que você abriu ontem?") passava com a fase desligada. O ganho real
  seria outro: um dado que a tool trouxe e a resposta não usou, pedido depois. Na mesma conversa,
  até 24 h, isso já é da F3b: recibo no histórico e `output_query`, com a saída guardada por
  `servidor_retencao_h = 24`. A pergunta que sobra é se esse dado volta a ser preciso numa conversa
  seguinte, ou na mesma depois de 24 h.

**Medição (07/12).** `scripts/medir_reuso_saida_tools.py`, só leitura, rodado na VPS pela entrada
padrão (`ssh contabo-neo "docker exec -i -w /app neo-core python3 -B -" < scripts/medir_reuso_saida_tools.py`).
O script pega cada número, link, id ou nome que aparece no pedido ou na resposta de um turno e que uma
tool já tinha trazido num turno anterior. Para cada um, anota:

- de onde veio;
- se a resposta da época já o usava;
- por onde voltou: no pedido dele, pela tool chamada de novo, pelo contexto do prompt ou sem estar no prompt.

Dado que aparece em saídas de mais de 8 conversas conta como genérico. Duas sondas de frase ("aquela
página que você abriu", "não tenho mais o link") servem só para achar casos e ler. Com `LISTA=1`, o
script devolve um turno por linha, para ler e classificar.

Diários de 23/11 a 07/12: 796 turnos, 451 com tool, 1.498 saídas.

| Onde o dado voltou | Turnos |
|---|---:|
| Mesma conversa, até 24 h (território da F3b) | 63 |
| Mesma conversa, depois de 24 h | 0 |
| Outra conversa | 150 |

Os 150 de outra conversa, lidos um a um:

| O que eram | Turnos |
|---|---:|
| Teste repetido: o mesmo pedido de novo (SSD na KaBuM e na Amazon, quiz em `localhost:3000`, Revolução Industrial, as 4 fotos, gastos) | 97 |
| Página que muda (Portwatch, Leonida) e agenda: buscar de novo é o certo, e o "antes" veio do caderno ou do histórico que a própria página publica | 26 |
| Coincidência: o mesmo número ou nome em assuntos diferentes ("Black Friday", "4.4", a porta 3000) | 14 |
| Dado que muda, buscado de novo de propósito (dólar, bitcoin, versão do Python) | 6 |
| Já era memória: PKS (o mix, os dispositivos), cadastro (a playlist), sessão à parte | 6 |
| Saber do próprio modelo | 1 |
| **O Neo precisava de um dado que uma tool trouxe antes e não tinha** | **0** |

- **Sondas:** 8 pedidos casaram, e 7 eram o texto da liberação colado no pedido. Também casaram 5
  respostas: tarefa ainda rodando, um link de live que nunca existiu e um teste sintético. Nenhuma
  era conteúdo de tool perdido.
- **Chamada repetida noutra conversa** (mesma tool e argumentos): `browser_local_task` 15,
  `noticias_resumo` 13, `web_search` 11, `web_pesquisa` 9. São testes e atualização de propósito.
- **Limites:**
  - São 14 dias de um usuário, e 97 dos 150 casos eram testes, então o uso real foi pequeno.
  - Pode haver demanda escondida: ele pode não perguntar porque sabe que o Neo não guarda. A sonda
    não achou tentativa frustrada.
  - O script casa dado literal, e pergunta só com paráfrase escapa.
  - Desde o piloto da F3b (05/12), saída acima de 12 mil caracteres aparece nos diários só como prévia.
  - Resultado de tarefa (navegador, pesquisa, notícias) já entra no índice pela conclusão da F9
    (`core/jobs/dispatcher.py`).

**Por que adiar.** Implementar custaria de 8 a 12 h: os dois caminhos de tool, a entrega por tarefa,
a continuação, a migração, o casamento, a validade e os testes. Os riscos seriam:

- duplicar no índice o que a resposta já tem;
- contaminar mais turnos, porque o conserto 7384 marca como de fora toda linha com origem;
- mandar mais texto de terceiro e dado pessoal ao provedor de embedding;
- pôr dado velho competindo com o atual.

Tudo isso por uma falha que não apareceu.

**Gatilho para reabrir:** o script com `LISTA=1`, lido turno a turno, acha 3 ou mais turnos reais
em 14 dias. Turno real é aquele em que o Neo precisou de um dado que uma tool trouxe noutra conversa
(ou na mesma, depois de 24 h) e não o tinha: buscou de novo algo que não muda, disse que não sabia
ou inventou. Teste, página que muda e coincidência não contam. Rodar no CP4 e de novo um mês depois,
ou quando você trouxer um caso.

**Desenho, se reabrir** (com o review de 07/12 já aplicado):

1. **A regra sai dos casos que reabrirem a fase.** Se o dado que faltou não estava na resposta da
   época, `citado` não resolve, e a regra daquela tool é `leitura` com validade. Ficam duas regras,
   `leitura` e `citado`; o resto não grava. O recibo não entra no índice, porque a F3b já o leva ao
   histórico.
2. **A tabela é gerada do registro de tools**, e um teste falha quando uma tool registrada não tem
   regra. A marca de terceiro vem de `core/authority/risk.py` (`FONTE_EXTERNA`), não de uma segunda
   lista.
3. **Ficam fora:**
   - `email_message`: o corpo inteiro do e-mail é dado pessoal e texto de terceiro, e o anexo já
     entra pela F9b via `email_anexo`;
   - `fin_*`, `data_*` e `zion_*`: a fonte é o banco ou o Zion, e a cópia envelheceria;
   - memória e controle (`search_pks`, `conversation_recall`, `wm_*`, `vault_*`, `player_*`) e tool
     que falhou.

   Resultado de tarefa (`browser_*`, `web_pesquisa`) já entra pela conclusão da F9.
4. **`output_query` herda a regra e a origem** da tool que gerou a saída.
5. **Validade por tool**, numa coluna no `neo.toml`, e não pelo tipo do dado. O trecho vai ao prompt
   com "visto em <data>". O mesmo valor continua na mensagem do assistente sem validade, então é a
   data no trecho que avisa que ele pode ter mudado.
6. **"A resposta usou" decidido em código**, com número normalizado (1.299,90 = 1299.9), sem ano
   solto e com o mesmo filtro de dado genérico da medição. O trecho respeita a estrutura: linha de
   tabela leva o cabeçalho, como no conserto xz6n da F9b.
7. **Toda linha é de fora** (conserto 7384): contamina o turno ao voltar, inclusive a de `neo_bash`,
   que ao vivo não contamina. Antes de ligar, medir em sombra quantos turnos a mais ficam
   contaminados e quantas liberações a mais isso pede.
8. **As lições da F9b:** teto e trava próprios da origem (v9x5), versão só com a receita do trecho
   (fqkg) e item ruim que não para a fila (rier).
9. **Grava depois da resposta final**, nos dois caminhos (desktop e servidor), na entrega por tarefa
   e na continuação. Turno descartado não grava. Apagar a conversa apaga as linhas.
10. **Pronto quando:**
    - os casos reais que reabriram a fase, mais um diferente da mesma classe, passam com
      `[indice] tools = true` e falham com `false`;
    - página com instrução de terceiro não vira PKS nem instrução;
    - preço que mudou vem com a data;
    - nenhuma tool sem regra grava.

    Volta atrás: `[indice] tools = false`.

## Bloco 5. Limpeza

### F10. Tirar o antigo (5 a 7 h, em duas partes)

Revista em 07/12, depois do inventário no código (HEAD `0f5c00b`) e das medições abaixo. A versão de
04/12 (2 a 3 h) previa migrar a junção do histórico e a rotação de assunto para o modelo novo, e não
contava a gravação antiga nem as contas fora do piloto.

- **Só começa** com as quatro condições:
  - CP4 declarado (falta a bateria e a F9 no Desktop com o modelo real);
  - dois dias de uso normal depois do CP4;
  - índice ligado há pelo menos 3 dias, sem volta atrás. A F7 completa 72 h em 08/12, 16h34 de
    Fortaleza;
  - CP1b verificado.
- **Classe:** dois índices convivendo. Cada caminho novo tem uma saída para o antigo, e o antigo
  continua gravando vetor e carregando o modelo em inglês em todo turno.

**Contas (07/12, consulta só de leitura, 14 dias).** A conta autorizada tem 1.398 mensagens em todos
os serviços (desktop, canal, agenda, painel, celular). A outra é `00000000-…-0001`, com 139 mensagens
no painel, todas em 01/12: é teste. **Decisão (07/12, Daniel): só a conta dele importa.** Depois da
F10, conta fora de `[indice] contas` fica sem memória entre conversas, e o `conversation_recall` dela
segue só por FTS e trigrama.

**Quem lê o antigo:**

| Quem | Onde | Quando roda hoje | Destino |
|---|---|---|---|
| `recover_context` → `HybridMemorySearch` e `_vector_only_recovery` (`find_similar_messages`, `search_messages_fts`, `find_similar_sessions`) | `session_manager.py:919–993`, `hybrid_search.py`, chamado em `ai_service.py:6687` e `8573` | Conta fora da lista e, na conta autorizada, a rodada depois de uma ferramenta do cliente. Desde a F7 (05/12 19h34 UTC) até 07/12: 3 de 96 blocos de recuperação no diário trouxeram trecho do antigo, todos na conversa `9ef4f00f`, depois do "Tool Result" (fai_20261207_fxc7, abaixo) | Sai, depois do conserto da fai_20261207_fxc7 |
| `conversation_recall._search_vector` (`cm.embedding`, corte 0,45) | `conversation_recall.py:691–742` | Último estágio de `_buscar_legado`: conta fora da lista, e reserva quando o índice estoura o prazo | Sai só o estágio de vetor. FTS e trigrama ficam como reserva, porque não leem vetor |
| Junção do histórico: `_merge_relevant_session_messages` → `fetch_similar_session_messages` | `session_manager.py:582` e `675–720`, segundo passe em `ai_service.py:7363–7374` | Todo turno em conversa com 12 mensagens ou mais (`history_semantic_merge_min_messages`), corte 0,35. Nos logs do container em 14 dias: 7 resgates, todos em 30/11, antes da F7, e nenhum depois dela | Sai sem migrar. Os 7 resgates, lidos em 07/12, foram ruído (detalhe abaixo) |
| Rotação de assunto: ramo de similaridade de `should_rotate_session` (`embed_batch` + cosseno, `session_topic_similarity_threshold`) | `session_manager.py:806–912` | Só no modo live e em canal desconhecido. Desktop, painel e celular saem antes (`_is_user_owned_chat`). Em 14 dias: 198 checagens, 15 calcularam similaridade (0,505 a 0,945), **0 rotações** | Sai o ramo, sem migrar. O live continua encerrando pela pausa longa |
| Contexto antigo v2 e a regex `referencia_ao_passado` | `context_selector.py:457` e `864–1020`, `contexto_antigo.py`, `[contexto_antigo]` no `neo.toml` e em `ajustes.py`, `scripts/regua_contexto_antigo.py`, `tests/test_contexto_antigo.py` | Em sombra desde 02/12, sobre os trechos do híbrido | Sai inteiro. `contexto-antigo-plan.md` fica marcado como substituído |
| Marca `hybrid_search` no painel Contexto | `ai_service.py:11068`, `shared/types.py:424` | Painel | Sai junto |

**Quem grava o antigo:**

| O quê | Onde |
|---|---|
| `topic_embedding` do resumo da conversa | `session_manager.py:335` e `386` |
| `cm.embedding` de cada mensagem | `session_manager.py:422` |
| `conversation_message_chunk` | `session_manager.py:495–533`, `db/async_client.py:782–800`; `core/channels/store.py:472` move os pedaços entre conversas |
| Carga e aquecimento do MiniLM; o `EmbeddingService` vai ao `SessionManager`, ao `HybridMemorySearch` e ao `ConversationRecall` | `api/main.py:742–756` |

Nenhum consumidor migra para o modelo novo, então nenhum corte do §3.5 precisa ser medido de novo:
os cortes saem junto com quem os usa.

**Os 3 turnos que caíram no antigo depois da F7 (lidos em 07/12, fai_20261207_fxc7).** Os três são
da conversa `9ef4f00f`, de 06/12, e caíram no mesmo ponto: a rodada que segue a uma ferramenta do
cliente. Na interação "salva o neo-teste-f1.pdf de novo na area de trabalho", o índice novo trouxe
161 tokens desta conversa (N1, `status: ok`). Depois do "Tool Result", a rodada levou ao prompt 5
trechos do híbrido, de julho e agosto, sem relação com o pedido ("tenta de novo", "Como você está? /
Repete aí de novo", "[teste neo] segunda resposta simulada da irmã"), e o contexto do índice ficou
de fora.
- **Mecanismo:** o contexto do índice é calculado uma vez, em `ai_service.py:7793`, e só chega a
  duas chamadas de `_handle_direct_response`: a do turno e a do passo de plano. As outras não o
  passam: `_handle_client_tool` (5 chamadas), `_reenter_cognitive` e o fallback do Home Assistant.
  Sem ele, `_handle_direct_response` (`8559–8576`) cai em `recover_context`, ou seja, no híbrido,
  sempre que `needs_memory` é verdadeiro.
- **Classe:** estado do turno perdido na reentrada. Morde também nas preferências por item da F8
  (`assuntos_preferencias`) e no consolidador da F8b, que leem o mesmo objeto nessas chamadas.
- **Consequência para a F10:** só tirar o híbrido deixaria essas rodadas sem contexto nenhum. O
  conserto vem antes da remoção.

**Os 7 resgates da junção (lidos em 07/12).** Todos foram na conversa de canal `b5b9087b`, em
30/11, entre 02h39 e 03h04 UTC, numa sequência de confirmações de uma composição de imagem. Nos 7, o
pedido era "sim", "Sim, sao esses" ou "pode", e a junção resgatou "sim" e "pode" antigos da mesma
conversa: o texto mais parecido com uma confirmação curta é outra confirmação curta. Os resgatados
entraram no topo do histórico, antes da mensagem mais antiga e fora da ordem. Nenhum trazia dado.
Depois da F7, nenhum resgate. A junção sai sem migrar e sem substituto.

#### F10a. Tirar a leitura (3 a 4 h)

- **Faz:**
  - a fai_20261207_fxc7 já foi consertada em 07/12 (em produção, antes da F10a). O contexto do
    índice do turno fica guardado pela identidade do turno (`_operation_turn_id`) e chega a toda
    reentrada de `_handle_direct_response`. Com o índice ligado, nenhuma rodada cai no híbrido.
    Testes em `tests/test_indice_contexto_na_retomada.py`. E2E na conversa `a0535e77`: pedido de
    gravar arquivo, retomada com o mesmo contexto do começo do turno (N2, 267 tokens), sem trecho
    do híbrido, e o arquivo com o dado certo;
  - remove `recover_context` com o `HybridMemorySearch` e o `_vector_only_recovery`, o estágio de
    vetor do recall, a junção do histórico, o ramo de similaridade da rotação, o v2 com a regex e a
    marca `hybrid_search` do painel;
  - remove do banco as consultas que ficam sem leitor (`find_similar_messages`,
    `find_similar_sessions`, `fetch_similar_session_messages`), e de `shared/config.py` e do
    `neo.toml` os ajustes sem leitor (`history_semantic_merge_*`, `session_topic_similarity_threshold`,
    `session_history_recovery_limit`, `[contexto_antigo]`);
  - **não mexe na gravação antiga.** Ela continua igual por dois dias, para a volta atrás ser só
    publicar arquivos.
- **Pronto quando:**
  - nenhum código de produção chama `HybridMemorySearch`, `find_similar_*`,
    `fetch_similar_session_messages`, `cm.embedding` ou `referencia_ao_passado`;
  - a régua congelada da F6 v1, com os SHA-256 conferidos, dá 19/19 e 0 busca indevida nas duas
    rodadas;
  - a bateria de saúde (§1.3) passa inteira, mais uma pergunta sobre outra conversa e outra sobre
    algo antigo desta conversa, fora da janela do histórico;
  - com o índice forçado a estourar o prazo, o `conversation_recall` responde pela FTS;
  - no diário, o tempo da recuperação de contexto não sobe;
  - os testes passam, menos os que já falhavam e os do código removido, que saem junto.
- **Volta atrás:** publicar os arquivos do CP4. A gravação antiga não parou, então não há nada a
  repor.

#### F10b. Tirar a gravação e o modelo (2 a 3 h)

- **Só começa** com a F10a publicada há 2 dias, sem volta atrás.
- **Faz:**
  - para de gravar `cm.embedding`, `conversation_message_chunk` e `topic_embedding`;
  - tira o `EmbeddingService` e o MiniLM da inicialização. O pacote `sentence-transformers` fica na
    imagem, sem reconstruir; o ganho é a memória do processo, medida no container antes e depois;
  - `core/memory/chunking.py` sai se ficar sem uso. `scripts/backfill_message_chunks.py` e
    `scripts/backfill_assistant_embeddings.py` ficam, porque são a volta atrás;
  - atualiza `context-recall-fixes.md`, `conversation-recall-plan.md` e `contexto-antigo-plan.md`.
    No Zion, fecha as falhas do índice antigo e marca o plano `pln_20261202_wrn2` como substituído.
- **Pronto quando:**
  - nenhum código grava nem lê vetor antigo;
  - nenhuma mensagem nova ganha `embedding` ou pedaço depois da publicação, conferido no banco só
    em leitura;
  - a memória do container cai;
  - a bateria de saúde passa inteira.
- **Volta atrás:** publicar os arquivos da F10a e rodar os dois `backfill_*` para as mensagens
  gravadas depois da F10b. O `topic_embedding` só volta quando o resumo da conversa é refeito. As
  colunas e a tabela antigas continuam no banco.

> **CP5. Fim do plano**, depois da F10b.

## Fora deste plano

- Reranker, HyDE e um segundo modelo local para reescrita: só se a régua mostrar falta.

Vêm do estudo `classes-de-falha-2026-12-02.md` §8 e continuam esperando decisão:

- **Modelo reserva para o classificador e o cérebro.** É o mais importante dos três. A chave
  estourada já derrubou o classificador duas vezes, e a busca nova depende do rótulo dele. Cabe bem
  entre o CP1 e o CP2.
- **Livro do turno e portão único no fim.** A F2 prepara o caminho, porque junta as travas num lugar.
- **Contrato único para resposta estruturada.**

---

# Parte 3. Medições e desenho

## 3.1 A busca acha a resposta certa?

43 perguntas com resposta conhecida, tirada de conversas reais. 27 usam palavras próximas às da
resposta e 16 dizem a mesma coisa com outras palavras. Conta como acerto quando o texto que
chegaria ao cérebro, entre os 5 primeiros trechos, contém a resposta.

| Busca | Perguntas (27) | Paráfrases (16) | Total (43) |
|---|---:|---:|---:|
| Produção hoje (`HybridMemorySearch`) | 12 | 2 | 14 |
| Modelo de hoje + índice limpo + palavra com peso de raridade | 18 | 4 | 22 |
| `paraphrase-multilingual-MiniLM-L12-v2` + o mesmo | 22 | 7 | 29 |
| `multilingual-e5-small`, índice como está | 22 | 10 | 32 |
| **`multilingual-e5-small` + índice limpo** | **25** | **11** | **36** |

- O corpus foi congelado em 6.907 mensagens, e o alinhamento dos vetores foi conferido.
- Nas linhas 2 e 3, cada resposta foi indexada junto com a pergunta que a gerou. As linhas 4 e 5
  indexam a mensagem sozinha.
- As perguntas foram escritas por quem já tinha visto a resposta. O primeiro conjunto favorece a
  busca por palavra, e o segundo existe para compensar isso.
- Juntar a busca por palavra ao `e5-small` não mudou as perguntas (25) e piorou as paráfrases (9).
  Ela fica como reserva para nome raro.
- A régua é pequena. Serve para escolher entre 14 e 36 acertos, não entre 34 e 36.

## 3.2 A nota diz se o trecho serve?

Não. Em 150 pedidos comuns recentes, a nota mediana do 1º trecho foi 0,68. Nas perguntas que
precisavam do passado, foi 0,66. O corte de 0,25 não tirou nenhum trecho, e entraram 5 por pedido.
Com o `e5-small` é igual: semelhança mediana de 0,89 nos comuns e 0,90 nas perguntas. Modelo melhor
acha melhor, mas não diz quando procurar.

Quem diz é um rótulo. 34 casos rotulados à mão (22 turnos reais e 12 frases soltas, algumas em
inglês e espanhol), com 3 respostas do modelo do classificador para cada um, num prompt curto e
separado:

| O pedido precisa de | Casos | Rótulo do classificador | Regex do v2 |
|---|---:|---:|---:|
| outra conversa | 10 | 29 de 30 | 3 de 10 |
| esta conversa | 12 | 33 de 36 | 8 de 12 |
| nada do passado | 12 | 32 de 36 | 12 de 12 |

As 3 falhas de "esta conversa" são o mesmo turno da a59331a5: ele escreveu "conversa anterior", e as
fotos estavam na conversa atual. Por isso o código procura primeiro na conversa atual.

O v2 em sombra, desde 02/12: 76 turnos, 30 com trechos. Ele deixaria entrar trecho em 3, e em 2
desses o assunto estava na conversa atual. Ligar o v2 como está não resolve.

## 3.3 Classes do defeito no índice

Do que ele é feito hoje: 3.543 mensagens dele têm vetor, 1.774 com menos de 40 caracteres e 729
repetidas. Pela regra de limpeza do teste, 2.705 de 6.903 mensagens são pedido curto, aviso ("estou
abrindo…") ou mensagem automática. O que o Neo leu não é indexado.

| Classe | Mecanismo | Onde está | Onde mais morde | Fase |
|---|---|---|---|---|
| Nota que não mede relevância | A nota vem da posição na lista, e sempre há um 1º lugar | `hybrid_search._apply_scoring` | O corte do seletor | F6, F7 |
| Índice de frases, não de fatos | Toda mensagem vira vetor, inclusive "tenta de novo" | `session_manager.save_message` | `conversation_recall`, que lê os mesmos vetores | F5 |
| Rota por palavra | Regex em português decide se há passado | `neo.toml [contexto_antigo]` | Roteador, skills e travas do laço | F2, F6 |
| Dado certo cortado antes do modelo | O trecho que casou se perde e vão os 300 primeiros caracteres | `find_similar_messages`, `context_selector` | `ai_service.py:17811`, as preferências e o limite da busca por texto, que corta em ordem de id | F5, F7, F8 |
| Filtro depois do limite | A conversa atual e o lixo gastam vaga, e ninguém repõe | `hybrid_search.search`, v2 no seletor | Toda busca que pede N e filtra depois | F6 |
| Estado perdido na passagem | O resultado da leitura de um anexo some no fim do turno | Laço do cérebro | 52 de 1.181 turnos chamaram `conversation_recall`, e boa parte procurava algo da conversa atual | F1, F3, F9 |

## 3.4 Desenho do índice

1. **Tabela `memoria_indice`.** Uma linha por unidade que pode responder algo: trecho da fala,
   leitura de anexo ou conclusão de tarefa. Guarda origem, conversa, mensagem ou arquivo, papel,
   data, texto do trecho, nome do modelo e vetor de 512 dimensões para o candidato da F4. Cada
   busca compara somente vetores do mesmo modelo e da mesma dimensão.
2. **Só entra o que pode ser resposta.** Pedido curto, aviso, recusa, mensagem automática e
   repetição ficam fora, e a regra vale na gravação.
3. **`cohere/embed-5-fast` pela OpenRouter**, com `dimensions: 512`. Quem chama `embed` informa
   `input_type: search_query` para perguntas e `input_type: search_document` para trechos indexados.
   Provedor, modelo e dimensões do índice novo ficam no `neo.toml`.
4. **Campos de busca no classificador (F6).** Sem rótulo, nada do passado entra sozinho, e o
   `conversation_recall` continua disponível.
5. **Busca em anéis, decidida em código.** Primeiro esta conversa (falas, anexos e leituras). Só sai
   dela com `outra` e quando os termos não aparecem aqui.
6. **Filtra antes do limite** e entrega o trecho que casou.
7. **Uma busca só** para o prompt, o `conversation_recall` e o painel.
8. **Consolidar antes de montar** (F8b), e compactar só quando passar do orçamento (F8c).

### Qualidade da gravação no banco

**Decisão (05/12, Daniel, `mem_20261205_ega4`):** os dados antigos do índice são de teste e,
na maioria, irrelevantes. Quando uma fonte não sustenta um caso, corrige-se a amostra. O esforço
vai para a gravação daqui para frente. O ruído antigo sai numa limpeza única, sem montar nada
para preservar ou revisar o legado. Vale para as mensagens de hoje, para as fontes de F9 e F9b
e para as da F9c, se ela reabrir.

1. **Registrar a origem no momento do salvamento.** Reaproveitar o ID da mensagem, do trabalho,
   do resultado de tool ou do arquivo. Guardar o papel real do produtor, a data do acontecimento
   e a posição do trecho. Manter a data de indexação separada quando for necessária para
   auditoria. Entradas da agenda, continuações e passos de bot já gravam `source` no
   `msg_metadata`. A regra decide por esse campo, nunca pelo texto. No banco em 05/12, as 36
   continuações tinham `source=schedule`, e a regra por prefixo saiu. Fonte nova já nasce com
   origem estruturada.
2. **Guardar a relação entre rascunho, resultado final e correção.** Quando o fluxo produtor já
   confirma a entrega ou registra uma nova versão, ligar a evidência ao artefato e à revisão
   correspondente. Para um pedido sobre o resultado atual, preferir a revisão confirmada mais
   recente. Para um pedido histórico, preservar o acesso à versão que valia naquela data.
   Tratar fontes divergentes conforme a F8b.
3. **A elegibilidade vale na gravação, e o gatilho acompanha a mudança.**
   - **Antes do vetor:** `_ignorar_mensagem` tira a entrada automática e o aviso calado. Para as
     fontes de F9, tira também a saída sem evidência, conforme a política de cada fonte.
   - **Marca que chega depois:** o `silenced` da agenda só é gravado com a mensagem já salva. A
     mudança dele ou de `source` dispara o gatilho, que apaga os trechos e devolve a mensagem à
     fila (migração `mk7a8b9c0d1e`, `fai_20261205_qp7f`). Mudança em outra chave do
     `msg_metadata` não mexe na fila nem gera custo.
   - **As listas não se separam:** um teste prende as chaves que o gatilho observa às que a
     regra lê (`CHAVES_DE_ELEGIBILIDADE`).
   - **A busca não refiltra.** O índice só guarda o que pode entrar.
4. **Legado: limpeza única.** A migração `mk7a8b9c0d1e` apaga os trechos que a regra de hoje
   não grava. A contagem de 05/12 deu 621 trechos de 133 mensagens. A mensagem segue resolvida na
   fila, e nada vai de novo ao provedor. Não há simulação, lote nem volta atrás para esses
   trechos. Regra nova que mude o que entra segue o mesmo caminho: gatilho e limpeza na migração
   que a introduz.
5. **Validar no banco de teste.** Os casos de `tests/test_indice_contexto_banco.py`:
   - entrada automática;
   - aviso calado depois de indexado;
   - outra chave do metadata sem custo;
   - limpeza do legado;
   - volta atrás das migrações.

   Para as fontes de F9, cobrir também a entrega final de tarefa automática e a correção de uma
   versão. Se a resposta estiver além do corte de uma mensagem longa, medir a cobertura antes de
   acertar o limite de gravação.

## 3.5 Cortes que dependem do modelo

Medido na escolha do modelo: a semelhança do `e5-small` fica quase toda entre 0,86 e 0,94, até para
texto sem relação. O modelo escolhido na F4 foi o `cohere/embed-5-fast` com 512 dimensões, e a
distribuição dele não foi medida para estes cortes. Os cortes feitos para o MiniLM são:

- `db/async_client.py`: 0,5 em `find_similar_sessions` e em `fetch_similar_session_messages`, e 0,4
  em `find_similar_messages`;
- `core/memory/conversation_recall.py`, em `_search_vector`: 0,45;
- `history_semantic_merge_min_similarity` e `session_topic_similarity_threshold`.

Pela revisão de 07/12 da F10, nenhum desses consumidores migra: todos saem junto com os cortes.
Só um consumidor que migrar para o modelo novo precisa de corte medido no `cohere/embed-5-fast`.
Enquanto os dois convivem, o caminho antigo segue com o modelo antigo.

## 3.6 Riscos

| Risco | Efeito | O que o plano faz |
|---|---|---|
| A API de embedding demora ou falha | A busca vetorial atrasa o turno ou fica indisponível | Medir latência no turno em sombra. Se a API falhar, seguir com a busca por palavra |
| O campo novo piora o roteamento | Pedido vai para o lugar errado | Sombra e comparação antes e depois na F6 |
| Preferência velha muda o comportamento | Resposta estranha em todo turno | Você revisa a lista antes da F8 |
| Outro agente publica junto | Um desfaz o trabalho do outro | Comparação de 3 vias antes de cada publicação (D4) |
| Um teste acha defeito novo | A data do checkpoint anda | O checkpoint não é declarado com falha nova aberta |
| A poda da F3b muda o começo da conversa | O cache do provedor deixa de valer e a rodada fica mais cara | Poda em bloco, só acima do teto; medir custo e tempo, não só tamanho |
| Leitura, arquivo ou conclusão indexada traz instrução de terceiro | O Neo obedece texto de fora | Toda linha com origem é de fora (conserto 7384): vai como dado, contamina o turno e não vira PKS |

## 3.7 Saída de tool (medido em 04/12)

Diários de 14 dias (`/app/logs/session-*.md`): 409 conversas, 761 turnos e 2.240 chamadas ao
modelo. Scripts: `scripts/medir_saida_tools.py` e `scripts/medir_uso_saida_tools.py`, só leitura.

| Medida | Valor |
|---|---|
| Saída de tool por chamada ao modelo | p50 1,4 mil, p90 27,6 mil, p99 119 mil caracteres |
| Parte do payload | p50 2%, p90 33%, máximo 90%. O prompt de sistema é p50 54,6 mil |
| Turnos com tool | 405 de 761, com p50 de 2 rodadas, p90 de 6 e máximo de 66 |
| Saída na última rodada do turno | p50 2,2 mil e p90 20,8 mil; 41 turnos acima de 20 mil e 18 acima de 50 mil |
| Reenvio | 3,8 milhões de caracteres únicos viraram 21,1 milhões enviados: 5,5 vezes |

| Tool | Saídas | Soma (mil chars) | p90 | Máximo | Dados usados na resposta |
|---|---:|---:|---:|---:|---:|
| `neo_bash` | 320 | 1.430 | 6,2 mil | 61 mil | 4,6% |
| `web_fetch` | 79 | 434 | 13 mil | 18,9 mil | 1,6% |
| `web_search` | 186 | 334 | 3 mil | 5,6 mil | 6,9% |
| `email_buscar` | 17 | 301 | 35,5 mil | 35,5 mil | 3,4% |
| `wm_read` | 74 | 227 | 7 mil | 21,2 mil | 6,5% |
| `neo_read_file` | 10 | 199 | 46,5 mil | 46,5 mil | — |
| `neo_list_files` | 12 | 76 | 9,2 mil | 9,2 mil | — |

- **Chamada repetida entre turnos é rara.** A mesma página foi lida de novo em outro turno 23 vezes,
  16 delas numa conversa que acompanha uma página que muda (Portwatch). Arquivo relido: 1 vez. A
  perda entre turnos aparece mais como a 6747 do que como chamada repetida.
- **Reuso depois do turno (07/12, `scripts/medir_reuso_saida_tools.py`).** De 23/11 a 07/12, nenhum
  turno precisou de um dado que uma tool trouxe noutra conversa, ou na mesma depois de 24 h, sem
  tê-lo. Os 150 casos de outra conversa eram testes repetidos, página que muda, coincidência ou
  memória que já existe. Detalhe na F9c.
- **Limites da medida:** "usado" é o mesmo número, link, id ou nome com maiúscula na saída e na
  resposta final. Paráfrase não conta. Resposta entregue por job ou por passo seguinte sai como zero
  (`web_pesquisa`, `browser_task`), e o bloco do `conversation_recall` vai como mensagem de sistema e
  não foi contado.
