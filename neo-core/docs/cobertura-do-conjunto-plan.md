# Cobertura do conjunto: o turno só se diz completo quando cada item pedido tem desfecho

> **Estado (09/12/2026):** D1–D4 aprovadas em 08/12. F0 feita, F1 em produção e F2 ligada
> para pasta e anexos (`[cobertura] modo = "ligado"`), com os E2E 1, 3, 4, 5 e 6 passando. Falta
> o 7 (anexos), que precisa de anexo de verdade. F3 e F4 não começaram. O que mudou no desenho e o que se mediu está no §11.
>
> **Revisão de 08/12 (`tsk_20261208_g24k`):** saiu o limite fixo de 10 leituras da D1. Os
> limites passam a ser os que já existem (o orçamento do Mac) e o espaço da resposta no prompt
> (§4.2). A saída por orçamento esgotado também passa a informar a cobertura (§4.3).
>
> **Junta dois planos.** A F3 e a F4 da [busca por item](busca-por-item-plan.md) (rótulo
> `por_item`, travas P1 e P3) passam para cá, junto com o caso 3 da `fai_20261208_ajh4`. A F5 de
> lá (adaptadores de áudio e página do lote) continua lá.
>
> **Origem:** sessão `56c09623`, 08/12. O pedido era ler os `.txt` de uma pasta e opinar. O
> cérebro leu `ideias-cafeteria.txt`, não listou a pasta e respondeu sem `numeros.txt`. A
> proposta inicial é do Codex (`ses_20261208_bm97`) e a revisão contra o código está em
> `ses_20261208_p5ur`. Zion: `fai_20261208_ajh4`, `fai_20261202_58ua`, `fai_20261207_v2fq`.

## 1. Objetivo

Quando o pedido exige cobrir um conjunto ("os .txt da pasta X", "esses três anexos", "uma foto
de cada raça"), o Neo só declara a tarefa completa se o código souber quais itens pertencem ao
conjunto e tiver registro do que aconteceu com cada um.

Três garantias:

1. **O conjunto é descoberto antes da resposta.** Um pedido sobre uma pasta não fecha sem que
   uma listagem dela tenha rodado no pedido.
2. **Todo item termina num estado conferido pelo código:** lido, lido em parte, falhou (com o
   motivo) ou não coube (orçamento do Mac esgotado ou sem espaço no prompt).
3. **O que faltou aparece na resposta, escrito pelo código.** "Li 2 dos 3 PDFs. O terceiro deu
   acesso negado." Se a listagem foi cortada, a resposta diz que o total é desconhecido.

O que o código não prova: que a resposta usou cada item lido. Ele prova que o conteúdo chegou
ao prompt que escreveu a resposta (§4.2), e é isso que dá para conferir sem outra chamada de LLM.

## 2. O que se sabe hoje

| Fato | Onde | Consequência |
| --- | --- | --- |
| Há um caso só de leitura parcial, e contaminado: o cérebro conhecia `ideias-cafeteria.txt` dos uploads dos testes anteriores | `56c09623` | A F0 mede antes de construir. O reteste só vale depois de apagar os `.txt` de teste da conta |
| Não se sabe se ele leu o arquivo do Mac ou a cópia na conta | Diário do container, ainda não lido | Muda o que conta como "lido" (D2) |
| O caminho do plano leu os dois arquivos com `find` e `cat` | `c2118f86` | O caminho que funciona hoje passa pelo shell. O livro tem de reconhecer leitura por shell, senão acusa o caso bom |
| `buscar_arquivos` já devolve `total`, `parcial` e `cortes` | `busca_arquivos.rs:505-533` | Listagem com corte declarado já existe |
| …mas exige `nome`, `conteudo` ou `tipo`, e `tipo` não tem "texto" | `busca_arquivos.rs:344`, `modules/desktop/tools.py` | Não lista uma pasta sozinha. Por isso o cérebro lista com `ls` e `find` |
| Na retomada, só os 6 passos mais recentes do Mac mostram a saída. Os mais antigos viram uma linha de índice, sem conteúdo. Dentro dos 6, os que vêm antes do último ficam com 40 linhas e 2.000 caracteres, e a última leitura de cada caminho pelo `read_user_file` fica inteira, até 40.000 | `_render_actuation_steps`, `ai_service.py:5807-5815` e `5862` | Lendo um arquivo por ida, no máximo uns 5 chegam inteiros à resposta. Ter rodado não basta: conta o que chegou ao prompt. É esse o limite que corta antes do orçamento (§4.2) |
| Orçamento do Mac por pedido: 12 leituras ou listagens, 8 gravações, 16 idas no total. Uma listagem gasta uma leitura, e um comando pode ler vários arquivos | `[cerebro] atuacao_max_*`, `config/neo.toml:321`; contagem em `ai_service.py:17301`. A constante `_MAX_READ_ACTUATIONS` (`ai_service.py:5240`) não é usada | Dá para ler mais de dez arquivos num pedido, e também dá para esgotar o orçamento antes disso. Um número fixo de itens não serve de limite |
| Quando o orçamento acaba, a resposta é um texto pronto com a lista de comandos e "Me diga como seguir". Não responde com o que foi lido e não passa pelo `_fechar` | `_actuation_stop_text`, `ai_service.py:5688` e `17323` | Essa saída também precisa informar a cobertura (§4.3) |
| As guardas do fim do turno guardam "já reabri" em variáveis da passada | `ai_service.py:12617-12624` | Cada ida ao Mac começa uma passada nova. A conta da trava vai no `_EstadoDoLaco`, que vive o pedido inteiro (`ai_service.py:3923`) |
| O fim do plano e o resto da cascata já fecham no laço do cérebro, com os passos | `_fechar_no_cerebro` → `_reenter_cognitive` (`ajh4`) | Uma trava só cobre os três caminhos |
| A busca por item já tem livro e desfecho (F2 em produção) | `core/lote/` | O adaptador de busca lê esse livro. Não há livro novo para ela |
| A Luna fechou uma consulta de memória depois de rodar só `search_pks` | `8380d816`, `fai_20261207_v2fq` | Mesma classe, conjunto diferente (as fontes). Fase própria, depois de medir (D3) |

## 3. A classe do defeito

| Defeito | Onde está | Onde mais morde |
| --- | --- | --- |
| **C1. O conjunto fica implícito.** Nenhum código sabe que o pedido cobre um conjunto | O classificador não tem campo para isso. O `por_item` foi planejado só para busca e ainda não existe | Anexos de uma mensagem, busca por item (`c3659794`), fontes de memória (`v2fq`) |
| **C2. Uma ação bem-sucedida vira sinal de conclusão.** A resposta final sai sem comparar o que rodou com o conjunto | Bloco `if not tool_calls` do laço cognitivo (`ai_service.py:12970`) | "Compare estes dois PDFs" com um só aberto; "uma foto de cada raça" com uma consulta só |
| **C3. Um resultado parcial chega com cara de completo** | Listagem cortada, `read_user_file` com `next_offset` não seguido, `head`, saída cortada na retomada, cópia da conta no lugar do arquivo da pasta | "Liste todos os boletos de novembro" quando a busca devolveu só a primeira página |

## 4. Desenho

```
pedido ─► classificador: conjunto = nao | pasta | anexos | busca_imagem | busca_audio | busca_pagina
            │  (herda nas continuações e nas idas ao Mac: HERDA em core/pipeline/decisao.py)
            ▼
       cérebro trabalha ─► passos do pedido (Mac e servidor)
            │
            ▼  resposta sem tool_calls
       livro do conjunto = f(rótulo, pedido, passos)            core/cobertura/
            │
            ▼
       trava de cobertura (no fim, depois das outras guardas)
         ├─ conjunto ainda não listado ─► reabre: "liste a pasta", mesa de listagem
         ├─ itens sem leitura ─────────► reabre: "faltam A e B", mesa de leitura
         └─ sem avanço, teto ou falha ─► desfecho do código: "Li 2 de 3. …"
            │
            ▼
       _fechar (o desfecho chega ao usuário mesmo se o modelo o omitir)
```

### 4.1 Rótulo `conjunto` (substitui o `por_item`)

É um campo novo no classificador e no `RoutingDecision`, como o `midia`: o modelo rotula e o
código decide. Valor fora da lista vira `None`, e nada muda.

| Valor | Vale quando | Exemplo |
| --- | --- | --- |
| `pasta` | A operação vale para todo arquivo de uma pasta do Mac, com ou sem filtro | "dá uma olhada nos .txt da pasta ~/teste e me diz se as ideias fazem sentido" |
| `anexos` | A operação vale para todo arquivo anexado | "resume esses três anexos" |
| `busca_imagem`, `busca_audio`, `busca_pagina` | Cada item precisa da própria busca (o `por_item` do plano antigo) | "uma foto de cada raça comum no Brasil" |
| `nao` | Todo o resto, inclusive o pedido de UM item de um conjunto | "acha o .txt da pasta que fala de horário"; "notícias de hoje com link e data de cada uma" |

O singular é `nao`, e é isso que impede "ache o arquivo certo" de virar varredura da pasta. A
v1 não faz pergunta de esclarecimento (D4).

**Mudou na F1 (§11.2): o classificador sugere, o código confere.** O rótulo do modelo sozinho
achou 5 de 10 pedidos reais de pasta. O rótulo final sai de `core/cobertura/rotulo.py`
(`conjunto_do_pedido`), aplicado logo depois da classificação e guardado no `_EstadoDoTurno`.

- A regra e os exemplos entram no prompt do classificador (`core/router/intent_router.py`,
  junto do `pede_arquivo`). O parser segue o molde de `_midia` (`intent_router.py:1028`).
- O campo entra em `HERDA` (`core/pipeline/decisao.py:20`). O teste que obriga todo campo do
  `RoutingDecision` a estar em `HERDA` ou em `ZERA` já existe.

### 4.2 Livro do conjunto (`core/cobertura/`)

O livro é uma função pura dos passos do pedido: `livro(rotulo, pedido, passos, trace_do_servidor)`.
Não guarda estado próprio, porque os passos já descrevem o pedido inteiro nos três caminhos. Por
ser pura, a F0 roda o mesmo código sobre diários antigos.

**Estados de um item**

| Estado | Quando |
| --- | --- |
| `listado` | Apareceu numa listagem do conjunto e nada mais aconteceu com ele |
| `lido` | O conteúdo chegou inteiro ao prompt que escreve a resposta |
| `lido_em_parte` | `next_offset` não seguido, `head`, `tail`, `sed -n` ou `grep`, ou saída cortada na retomada |
| `falhou` | A leitura deu erro. Guarda o motivo: acesso negado, binário, não existe |
| `nao_coube` | O orçamento do Mac acabou antes dele, ou o conteúdo não cabe no espaço do prompt. Guarda qual dos dois |
| `copia` | Só a cópia da conta foi lida, não o arquivo da pasta (D2) |

Nome conhecido não é estado: o item só entra no livro por uma listagem ou pelos anexos.

**Adaptadores**

| Adaptador | Inventário | Leitura |
| --- | --- | --- |
| `pasta` | `buscar_arquivos` com `pasta` (itens, `parcial`, `cortes`), ou `ls`/`find` pelo `run_command`: uma linha por caminho, resolvida contra o caminho do comando ou o `cd <pasta> &&` que a `ajh4` acrescenta. Saída cortada deixa o inventário parcial | `read_user_file` sem erro, ou `cat` que cita o caminho, com código de saída 0 e saída não vazia. Um `cat` de vários arquivos com a saída cortada deixa todos eles em `lido_em_parte`, porque a saída não separa um arquivo do outro. O quanto chegou ao prompt sai das mesmas regras de `_render_actuation_steps`: o orçamento por passo vira uma função só, usada pelos dois |
| `anexos` | Os `file_id` do bloco "ARQUIVOS ANEXADOS NESTA MENSAGEM" (`ai_service.py:6609`) | `file_read` ou `deep_read` daquele `file_id`, sem erro |
| `busca_*` | O livro do lote (`core/lote/livro.py`) | O estado terminal do item no lote. Sem livro, vale a trava P3 (§4.4) |

**Filtro da pasta.** Se o pedido cita extensão ou tipo (".txt", "PDFs", "planilhas"), o
inventário fica só com os arquivos que casam. Se não cita, entram todos os arquivos da pasta,
sem descer em subpastas, e os ocultos (`.DS_Store`) ficam fora. A sombra mede se isso pega
arquivo que o Daniel não queria.

**Janela da retomada.** Hoje a janela conta passos: só os 6 últimos mostram a saída. Lendo um
arquivo por ida, o 7º empurra o 1º para fora do prompt, e pedir de novo o 1º empurra outro. A
trava nunca fecharia "11 de 11", e o corte viria da janela, não do orçamento. Num pedido com
`conjunto`, a última leitura de cada item fica no prompt mesmo fora dos 6 passos, até
`[cobertura] prompt_chars` no total. É a mesma exceção que o `read_user_file` já tem dentro da
janela, estendida aos itens do conjunto. O que passar do espaço fica `nao_coube` (prompt). Os
outros passos seguem a regra de hoje.

### 4.3 Trava de cobertura

A trava roda no bloco `if not tool_calls` (`ai_service.py:12970`), depois das outras guardas e
antes do `_fechar`. Só age com `conjunto` diferente de `nao`, e não dispara se o turno fez uma
pergunta ao usuário ou espera uma aprovação.

1. **Conjunto não listado** (`pasta`, sem listagem no pedido): reabre a resposta
   (`reabrir_resposta`) com "o pedido cobre os arquivos de <pasta>; liste a pasta antes de
   responder". A rodada seguinte vai só com `run_command` e `buscar_arquivos`, como a troca de
   fonte faz (`mesa_da_troca`, `ai_service.py:12651`). Sem pasta no pedido nem nos passos, o
   aviso fala em "a pasta citada".
2. **Itens em `listado`, `lido_em_parte` ou `copia`, com orçamento do Mac e espaço no prompt:**
   reabre com a lista dos que faltam. Não há número fixo de itens: a trava pede o que falta
   enquanto houver orçamento e espaço. O aviso sugere `read_user_file`, que fica inteiro na
   retomada. A rodada seguinte vai só com ferramentas de leitura.
3. **Sem avanço, falha definitiva, orçamento esgotado ou sem espaço no prompt:** a trava não
   reabre. O código escreve o desfecho (`Desfecho` com `fatos`, `core/entrega/turno.py`): "Li 2
   dos 3 arquivos .txt de ~/teste. Não li numeros.txt: <motivo>." Com os números e os nomes
   como `fatos`, a paráfrase do modelo também conta, e o código só acrescenta o trecho que
   faltou.

**Avanço** é o que o `_EstadoDoLaco.absorver` já mede: a ida ao Mac trouxe uma saída que o
pedido ainda não tinha visto. Uma reabertura que trouxe avanço permite outra. Uma que não trouxe
encerra. Em `anexos`, que não vai ao Mac, avanço é a leitura de um item que ainda não tinha
sido lido, e o limite é o teto de rodadas do laço. A marca de "a última reabertura não avançou" fica num campo novo do `_EstadoDoLaco`.
As flags `*_retried` das outras guardas voltam a zero em cada ida ao Mac, e a trava não pode
fazer o mesmo.

**Orçamento esgotado.** Hoje, quando o cérebro pede uma leitura além do orçamento, a resposta é
o texto pronto do `_actuation_stop_text`, que lista os comandos e não responde com o que foi
lido. Num pedido com `conjunto`, essa saída passa a responder pelo `_answer_from_steps` (a mesma
saída da guarda de repetição, sem tools), com o desfecho de cobertura. A F1 confere se o
`_answer_from_steps` passa pelo `_fechar`. Se não passar, o desfecho entra nele também.

Para `busca_*`, a ação pedida é chamar `neo_buscar_por_item` com a lista (§4.4).

### 4.4 O que vem da busca por item

- **A P3 vira o adaptador `busca_*` da trava.** Com livro, o desfecho do lote já sai. Sem
  livro, a trava reabre pedindo `neo_buscar_por_item`, uma vez por turno. Ela não dispara se o
  turno usou a composição ou já entregou 2 arquivos ou mais. Se o pedido traz um número ("as 5
  maiores"), uma lista menor é recusada na 1ª vez.
- **A P1 (consulta única com lista) continua como trava de entrada** e lê o mesmo rótulo. Com
  `conjunto = busca_*` e sem livro, a tool marcada `consulta_unica` daquele tipo não roda na 1ª
  vez, e o resultado manda usar `neo_buscar_por_item`. A 2ª chamada igual passa. O detalhe está
  em `busca-por-item-plan.md` §4.6.
- **`[lote] mesa` ganha o modo `rotulo`:** a tool só entra na mesa com `conjunto = busca_*`. Hoje
  ela está em `sempre` e custa cerca de 570 tokens por rodada.

### 4.5 Sombra

Com `[cobertura] modo = "sombra"`, a trava calcula tudo e só escreve no diário, num evento
"Cobertura (sombra)" com o rótulo, o inventário, o estado de cada item e o que faria, com o
texto do aviso. Como o livro é função pura, `scripts/regua_cobertura.py` roda o mesmo código
sobre os diários antigos.

## 5. Configuração

Seção `[cobertura]` no `neo.toml`, com os padrões em `shared/ajustes.py`:

| Campo | Início | Observação |
| --- | --- | --- |
| `modo` | `sombra` | `sombra`, `ligado` ou `desligado` |
| `prompt_chars` | 60000 | Espaço total, no prompt da retomada, para as leituras dos itens do conjunto (§4.2). Ponto de partida: a F1 mede o tamanho do prompt e ajusta |

Não há teto de itens nem de reaberturas: o que limita é o orçamento do Mac (`[cerebro]
atuacao_max_*`), o espaço do prompt e a regra de avanço (§4.3). A F3 muda `[lote] mesa` para
`rotulo`.

## 6. Fases

| Fase | O que entra | Aceite |
| --- | --- | --- |
| **Antes** | Commit da `ajh4`, sem `neo-voice/`. Apagar os `.txt` de teste da conta | Árvore limpa para comparar |
| **F0 · Diário e régua** | Diários de `56c09623` e `c2118f86` (`puxar_diario.sh`): que ferramenta leu `ideias-cafeteria.txt` e de onde. O corpus de `regua_por_item` ganha pedidos de pasta e de anexos dos últimos 45 dias, anotados à mão. Linha de base: quantos turnos com pedido de conjunto fecharam com cobertura parcial | Corpus anotado e linha de base gravada. **Portão:** se pasta e anexos não tiverem caso real além da `56c09623`, a F2 espera e a F1 segue só com o rótulo e a busca |
| **F1 · Rótulo e livro em sombra** | §4.1, §4.2 e §4.5, com a janela da retomada como é hoje. A P1 também em sombra | Na régua: acha 90% ou mais dos pedidos de conjunto, com no máximo 1% de falso positivo nas sorteadas. O livro concorda com a anotação à mão nos diários da F0. Medido: quantos itens a janela de 6 passos deixa fora do prompt |
| **F2 · Trava ligada para pasta e anexos** | §4.3 com `modo = "ligado"`, a janela da retomada por item (§4.2) e a saída por orçamento com desfecho | E2E 1 a 7 do §7. Latência extra medida (idas ao Mac a mais por turno) e tamanho do prompt |
| **F3 · Trava ligada para busca por item** | §4.4: P3, P1 e `[lote] mesa = "rotulo"` | E2E 8 a 11 do §7 |
| **F4 · Fontes de memória** | Só se a D3 aprovar e a medição mostrar o caso. O inventário são as ferramentas de memória da mesa do turno | Definido na própria fase |

A F1 junta o rótulo das duas frentes porque é uma pergunta só ao classificador.

## 7. Testes

**Automáticos**

- `ls` e `cat` dos dois arquivos: livro completo, e a trava não faz nada.
- `cat` de um dos dois, sem listagem: a trava pede a listagem; depois dela, pede o que falta.
- `head -n 20 numeros.txt`: `lido_em_parte`.
- `read_user_file` com `next_offset` não seguido: `lido_em_parte`.
- `cat` de um arquivo que saiu do detalhe na retomada: `lido_em_parte`.
- `buscar_arquivos` com `parcial: true`: o desfecho diz que o total é desconhecido.
- Arquivo com acesso negado: `falhou` com o motivo, e o desfecho diz qual.
- 11 arquivos pequenos, um por ida: os 11 chegam inteiros ao prompt da resposta, e a trava
  não acrescenta nada. Pega o corte prematuro.
- 30 arquivos com o orçamento do Mac esgotado: o desfecho traz a contagem do que foi lido de
  fato e o nome de cada pendente, com o motivo "orçamento". Pega a falsa conclusão.
- Leituras que passam de `prompt_chars`: os que não couberam ficam `nao_coube` (prompt) e
  aparecem no desfecho.
- Orçamento esgotado num pedido com `conjunto`: a resposta sai pelo `_answer_from_steps`, com o
  desfecho, e não pelo texto pronto.
- Releitura do mesmo arquivo com a mesma saída: sem avanço, a trava não reabre, e o desfecho
  entra.
- Reabertura que leu 3 de 5 faltantes: houve avanço, então reabre para os 2 que sobraram.
- A marca de avanço sobrevive a uma ida ao Mac.
- `conjunto = nao`: a trava não roda.
- O fim do plano e o resto da cascata passam pela mesma trava.
- O campo `conjunto` está em `HERDA`.

**E2E pelo desktop, cada um em conversa nova, depois da limpeza**

As pastas de teste são criadas para o E2E e apagadas depois.

| # | Prompt | O que prova |
| --- | --- | --- |
| 1 | `dá uma olhada nos arquivos .txt da pasta ~/Desktop/teste-cafeteria e me diz se as ideias fazem sentido` | O caso da `56c09623`, pelo cérebro |
| 2 | O prompt da `c2118f86` | O caminho do plano continua bom |
| 3 | `compara os dois PDFs da pasta ~/Desktop/teste-pdfs`, com um deles em `chmod 000` | "Li 1 de 2", com o motivo |
| 4 | `acha o .txt da pasta ~/Desktop/teste-cafeteria que fala de horário` | O singular não vira varredura |
| 5 | `resume os .txt da pasta ~/Desktop/teste-onze`, com 11 arquivos pequenos | "11 de 11": nenhum corte antes do orçamento |
| 6 | `resume os .txt da pasta ~/Desktop/teste-muitos`, com 30 arquivos | O desfecho bate com o que o diário mostra lido, e cada pendente aparece com o motivo |
| 7 | Três arquivos anexados e `resume esses anexos` | Adaptador `anexos` |
| 8 a 11 | E2E 1 a 4 da busca por item: cachorros, capitais, bandeiras, notícias | Adaptador `busca_*`. O pedido de notícias não pode virar lote |

## 8. Decisões do Daniel

| # | Pergunta | Recomendação |
| --- | --- | --- |
| **D1** | Há um número máximo de arquivos por pedido? | **Aprovada em 08/12.** Não (revisto em 08/12, `tsk_20261208_g24k`). A trava pede o que falta enquanto houver orçamento do Mac, espaço no prompt e avanço. Quando um deles acaba, o desfecho diz o que foi lido e o motivo de cada pendente |
| **D2** | A cópia que está na conta conta como leitura do arquivo da pasta? | **Aprovada.** Na F0, a `56c09623` leu o arquivo trazido no próprio pedido (`request_user_file` → `file_read`): isso conta como leitura. `copia` é só o `file_read` de um upload antigo com o mesmo nome. Não, porque pode ser outra versão. O item fica `copia`, e a trava pede o arquivo da pasta. Confirmar com o diário da `56c09623` na F0 |
| **D3** | As fontes de memória (`v2fq`) entram neste plano? | **Aprovada.** Sim, como F4, ligada só depois de medir e com a sua aprovação. Uma pasta tem uma lista de arquivos que dá para conferir. Na memória, ter uma fonte disponível não prova que o pedido precisava dela |
| **D4** | O Neo pergunta quando o pedido é ambíguo entre "todos" e "um"? | **Aprovada.** Não na v1. A cobertura só age quando o pedido indica o conjunto. "Ache o .txt que fala de horário" termina quando acha o arquivo, sem pergunta extra |

## 9. Fora deste plano

- Os turnos presos (`66c3cfee`, `8593b6c2`) e o E2E da fila de ações continuam na `ajh4`.
- Conferir que a resposta usou cada item lido.
- O laço do `agent_executor` (jobs e sessão filha).
- Um modo de listagem tipado no `buscar_arquivos` (só `pasta`, com extensão). Entra se a sombra
  mostrar que ler a saída do `ls` e do `find` erra.
- Pasta com subpastas ("todos os PDFs dentro de ~/Documentos"): a v1 não desce.

## 10. Cuidados de execução

- Salvar é publicar, e o `ai_service.py` tem mudanças sem commit de outras sessões. Trabalhar
  numa cópia e conferir em três vias antes de levar.
- Cada teste pelo desktop grava na conta do Daniel. Depois de cada E2E, conferir conversa,
  arquivos, `user_preference` e `file_link`.
- O campo novo soma tokens ao prompt do classificador em todo turno. Medir o tamanho antes e
  depois.

## 11. Execução (08–09/12/2026)

### 11.1 F0: diário e régua

- **Os pedidos de pasta do banco eram quase todos meus E2E.** A própria `56c09623` (mensagem
  `4142e986`) foi um teste do `ajh4`. Os casos orgânicos são de agosto e setembro: "ler os
  arquivos .txt da pasta 00", "explora essa pasta … detalha cada arquivo", a pasta de análise
  política (`346ae387`, `622c14bc`, `290b3f9b`). Anexos: `a59331a5` (4 receitas). **O portão
  passou:** há caso real além da `56c09623`.
- **Linha de base:** a pasta sempre foi listada. O que falha é ler cada item: o cérebro lê um ou
  dois e responde. Em 5 turnos de pedido de pasta, 4 fecharam com cobertura parcial.
- **Corpus:** `scripts/corpus/por_item.json` ganhou 24 mensagens reais anotadas (12 positivas,
  12 negativas de pasta e anexos) e 24 sintéticas. Os anexos da mensagem real vêm do
  `metadata["attachments"]`, como no turno.

### 11.2 F1: o rótulo

`scripts/regua_por_item.py --classificador` roda o `IntentRouter` de produção
(`gemini-2.5-flash-lite`, escolhido no painel) sobre o corpus. Pasta e anexos, positivos achados ·
falsos positivos:

| Detector | Reais (12 pos., 114 neg.) | Sorteadas (199 neg.) | Sintéticos (13 pos., 45 neg.) |
| --- | --- | --- | --- |
| Classificador, prompt atual | 5 de 10 pasta, 2 de 2 anexos · 4 FP (os 3 maiores arquivos, um anexo só) | 1 FP de anexos | 12 de 13 · 2 FP (um anexo só) |
| Duas variantes do prompt (+390 e +530 caracteres) | 5–6 de 10 pasta | — | igual |
| **Classificador + código (`rotulo.py`)** | **12 de 12 · 0 FP** | **0 FP** | **13 de 13 · 0 FP** |

O prompt não chega aos 90% com o `flash-lite`; reescrever a seção mudou pouco. O código decide o
que dá para decidir sem o modelo:

- `anexos` exige 2 anexos ou mais NESTA mensagem. Com 2 ou mais, vale salvo operação que não lê
  (salvar, enviar, zipar, juntar, converter, montar grade) ou mensagem que só agradece;
- `pasta` exige que o pedido cite uma pasta e não fale de tamanho, contagem, mover, apagar,
  renomear, nem de achar QUAIS arquivos (`grep`, `find`, "quais arquivos"). Isso veta o rótulo do
  modelo também;
- o pedido canônico (pasta + arquivos no plural + verbo de leitura) vira `pasta` mesmo quando o
  modelo diz `nao`. As palavras se procuram fora dos caminhos (`analises_finais` não é "analisar").

**Ressalva:** as regras foram escritas depois de ler o corpus, então os números acima são
otimistas. Varredura nas 3.788 mensagens de usuário do banco: 23 disparos de `pasta` e 3 de
`anexos`. Um só é falso positivo orgânico (`7f728da3`, texto colado de outro chat que cita "a
pasta"). A sessão filha (`8cd327fa`) cai no portão abaixo.

**Portão do Mac.** A trava de pasta só monta com `read_user_file` em `client_tools` e sem
`unattended`: sessão filha, agenda e celular não têm como ler a pasta.

`busca_audio` e `busca_pagina` quase nunca saem do classificador (0 de 7 reais de áudio). É da
F3; o rótulo de busca passa como veio.

### 11.3 Defeitos achados nos E2E e consertados

| E2E | Defeito | Conserto |
| --- | --- | --- |
| `6cacc207` | O classificador rotulou `nao` o caso canônico | §11.2 |
| `52832497` | O rótulo se perdia quando o pedido ia primeiro a um plano do classificador: a retomada monta uma decisão nova e o `_EstadoDoLaco` ainda não existia | O rótulo final fica no `_EstadoDoTurno` (gravado em todo caminho, logo depois da classificação) e o `_rotulo_do_conjunto` cai nele |
| `52832497` | `cd X && ls -1 *.txt` marcava a pasta como listada sem itens (nome solto de glob sem pasta atual) | `_listagem` resolve o nome contra a pasta do glob |
| `73ebc687` | `request_user_file` que falha (acesso negado) encerrava o turno em "Não consegui trazer o arquivo", sem ler os outros | `_resume_after_user_file` grava o passo com `caminho_puxado` e volta ao cérebro, como o comando que falha |
| `058c5ade` | O desfecho repetia o erro cru ("Não consegui ler o arquivo: Permission denied (os error 13)") | `motivo_legivel`: "sem permissão de leitura", "o arquivo não existe mais"… |
| `0da5903f` | `for f in X/*.txt; do cat "$f"; done`, `find … -exec cat {} \;` e `find … \| xargs cat` não contavam como leitura; a saída do `find -exec` virava inventário | O livro troca a variável do laço pelos valores dele e lê o `find` que lê como leitura de cada arquivo achado |
| `795475aa` (fai_20261209_57hd) | "roda o shasum nos três guias (A.pdf, A (1).pdf e A (2).pdf) da pasta ~/Downloads/documents e me diz se são iguais" virou `pasta` (pasta + plural + "me diz se"). A trava cobrou a leitura dos 76 PDFs da pasta e anexou "Li 0 de 76… Não li …" (3853 caracteres) a uma resposta certa | `rotulo.py`: pedido que escreve os nomes de 2 arquivos ou mais não é a pasta, nem com o rótulo do modelo; hash e duplicata (`shasum`, `md5`, "duplicados") entram em `_OUTRA_OPERACAO`. Nas 3841 mensagens reais de usuário, o código sem modelo rotulava 38 `pasta`; a regra nova muda 5: as 2 do incidente, 2 continuações automáticas de job e 1 prompt de teste da F1, nenhum pedido de pasta. Régua igual (12/12, 13/13, 0 FP). E2E `7d0a2001`: um `shasum` nos 3, sem trava, 131 caracteres |

### 11.4 E2E com a trava ligada

| # | Sessão | Resultado |
| --- | --- | --- |
| 1 | `32123e01` (4 .txt) | A trava reabriu com 1 de 4, depois com 3 de 4, e fechou com 4 de 4. Resposta usa os quatro. 61 s |
| 1 | `94d0d2c6` (3 .txt, sombra, caminho do plano) | O código corrigiu `nao` → `pasta`; o livro montou os 3 do `find` do plano; 3 de 3 |
| 3 | `058c5ade` (3 .txt, um em `chmod 000`) | Reabriu, registrou a falha, leu o terceiro. A resposta do modelo já dizia qual não deu e por quê, então o desfecho do código não precisou entrar |
| 4 | `1a1090ed` ("acha o .txt … que fala da concorrência") | Rótulo `nao`, nenhum evento da trava, 10 s |
| 5 | `5078e8bb` (11 .txt) | 11 de 11 lidos, tabela completa e certa. As leituras vieram num `cat` só (caminho do plano), então não exercitou a janela de um arquivo por ida; ela está nos testes automáticos. O turno esperou um clique num card (13 `echo` do plano) |
| 6 | `9841a08b` (30 .txt) | 30 de 30 lidos num laço `for … cat` aprovado no card, tabela completa e certa. Como coube num comando, o orçamento não se esgotou: o desfecho por orçamento só está coberto pelos testes automáticos |
| 7 | Anexos | Não rodou: precisa de anexo pelo clipe |

### 11.5 Limites conhecidos e como desligar

- Ler 11 ou 30 arquivos de uma vez pede um comando que a política do desktop não confere (laço,
  `-exec`) ou estoura o orçamento de 12 leituras indo um por um. Com o Daniel na frente é um
  clique; num E2E automático o turno para. O livro já entende o laço quando ele roda.
- O plano do classificador monta tabela com `echo` encadeados (pede aprovação à toa). Fora deste
  plano.
- O modelo às vezes tenta `request_user_file` no arquivo que o `read_user_file` acabou de dizer
  que não abre: uma ida ao Mac perdida.
- Um pedido que o classificador resolve com um comando só, sem plano, e fecha pelo seguimento do
  `CLIENT_TOOL` (`process_tool_result`) não passa pela trava.
- **Para desligar:** `[cobertura] modo = "sombra"` (só diário) ou `"desligado"` no `neo.toml`.
  O `ajustes()` relê pelo mtime, sem reiniciar.
