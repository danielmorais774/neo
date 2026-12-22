# Busca por item: o código garante que cada item da lista foi buscado

> **Estado (02/12/2026):** D1 a D4 aprovadas como recomendado. **F0, F1 e F2 em produção**, sem
> commit. A tool está na mesa em todo turno (`[lote] mesa = "sempre"`). Próxima: F3. O que cada
> fase mostrou está nos §6.1 e §6.2, e o §6.2 vale sobre o desenho do §4 onde os dois divergem.
>
> **08/12/2026: a F3 e a F4 saíram daqui** e foram para a
> [cobertura do conjunto](cobertura-do-conjunto-plan.md). O rótulo `por_item` vira os valores
> `busca_*` do rótulo `conjunto`, e as travas P1 e P3 passam a ser a trava de cobertura de lá. Os
> §4.1, §4.6 e §4.8 abaixo ficam como registro do desenho original. A F5 continua aqui.
>
> **Origem:** sessão `c3659794`, "quero imagens de cachorro, pelo menos uma de cada raça
> comum de achar no brasil". Três buscas, todas com as raças juntas numa consulta só, e
> zero imagens entregues. Zion: `fai_20261202_58ua`.

## 1. Objetivo

Quando um pedido se desdobra em N buscas independentes, o modelo escreve a lista e o código
faz o resto: executa uma busca por item, em paralelo, tenta outra fonte quando uma falha e
registra como cada item terminou. A resposta final sai desse registro.

Três garantias:

1. **Todo item da lista registrada termina** em `entregue`, `nao_encontrado` ou `falhou`, com o motivo.
2. **Nenhum item some.** O que faltou aparece na resposta, escrito pelo código.
3. **Um pedido por item não fecha** sem que a busca por item tenha sido tentada.

O que o código não consegue provar: que a lista está completa quando ela é aberta ("raças
comuns no Brasil"). Nesse caso a resposta mostra a lista usada.

## 2. O que foi medido

Diários de produção dos últimos 30 dias (490 sessões, 1.049 interações) e mensagens dos
últimos 45 dias (1.117), lidos em 02/12.

| Pergunta | Resultado | Consequência |
| --- | --- | --- |
| Buscas em leque acontecem? | 35 dos 141 turnos com busca chamaram a mesma tool 3 vezes ou mais | O gerenciador tem uso além deste caso |
| Elas rodam em paralelo? | Não. O laço executa as chamadas uma a uma (`ai_service.py:11122`) | Pedir paralelismo ao modelo não adianta |
| A continuação perde os rótulos do classificador? | Em 12 de 12 continuações de tarefa, a 1ª rodada foi a 0.9 em vez de 0.3. Em 10 de 11 com `needs_memory=false`, a recuperação rodou mesmo assim e trouxe 50 trechos | Defeito determinístico, independente deste pedido |
| Dá para achar a lista pela pontuação da consulta? | Em 531 chamadas, 6 pareciam lista. 5 eram `web_pesquisa` com aspectos de um tema só, o que é correto. A 2ª busca da `c3659794` tinha 9 raças sem vírgula e não apareceu | Pontuação serve de rede extra, não de detector |
| Dá para achar o pedido por regex ("de cada", "para cada")? | 40 mensagens casam e pelo menos 18 não são busca por item ("notícias com link e data de cada uma"). E "hino da Espanha, do Brasil e da Argentina" não casa | O rótulo precisa vir do classificador |
| O código já sabia achar as fotos? | Sim. O resolvedor da composição, testado ao vivo, achou fonte de foto para 15 de 15 raças em 20,2 s e 23 requisições, sem cache | O adaptador de imagem reaproveita esse código |

## 3. A classe do defeito

| Defeito | Onde está | Onde mais morde |
| --- | --- | --- |
| **P1.** Tool de consulta única recebe N itens. A busca volta vazia e a dica manda tentar "mais genérico" | `core/conectores/tools.py:261`, `web_search` | `neo_audio_obter`, `neo_dado_oficial`, `neo_video_candidatos`. Na `ab07e023` (hinos por seleção) foram 13 buscas em série e 807 s |
| **P2.** O passo de continuação nasce com uma decisão mínima e perde o que o classificador disse | `_step_runner`, `ai_service.py:7268` | Toda continuação: promessa, teto de rodadas, `retry` e `close`. Também perde `midia`, `navegador_do_usuario`, `gravity` e as palavras-chave |
| **P2b.** As travas que leem o pedido recebem a ordem sintetizada ("Buscar e entregar uma imagem…") | `pedido=user_message`, `ai_service.py:8413` | Categoria da busca, player, navegador do usuário. Pela leitura do código, `_inicio_do_pedido` usa a hora do passo 2, e um arquivo feito no passo 1 pareceria "de antes do pedido". Confirmado em teste na F1, com mais lugares (§6.1) |
| **P3.** O turno fecha sem comparar o que saiu com o que foi pedido | Fim do laço em `_handle_direct_response` | Áudios, links e dados por item. A composição já resolve isso só para ela, com `desfecho` |

## 4. Desenho

```
pedido ─► classificador rotula por_item (imagem | audio | pagina | nao)
            │
            ▼
       cérebro escreve a lista ─► neo_buscar_por_item(itens, tipo, contexto)
            │                              │
 P1: tool de consulta única               ▼
 devolve para cá na 1ª vez       gerente (core/lote): livro com 1 linha por item
                                           │  em paralelo, com prazo e limite por fonte
                                           ▼
                                 adaptador do tipo: fonte 1 → fonte 2 → fonte 3
                                           │
                                           ▼
                        todo item terminal ─► desfecho escrito pelo código
                                           │
 P3: fechou sem livro? uma continuação ◄───┘
```

### 4.1 Rótulo `por_item`

Campo novo no classificador e no `RoutingDecision`, do mesmo jeito que `midia`: o modelo
rotula e o código decide. Valores: `imagem`, `audio`, `pagina`, `nao`. Valor fora da lista
vira `None` e nada muda.

Vale quando cada item precisa da própria busca. Não vale quando ele pede atributos dos
resultados de uma busca só (link e data de cada notícia, remetente de cada e-mail), nem para
"uma imagem só com…", que continua na composição.

### 4.2 Tool `neo_buscar_por_item`

| Parâmetro | Uso |
| --- | --- |
| `itens` | Nomes próprios, um por posição |
| `tipo` | `imagem`, `audio` ou `pagina` |
| `contexto` | O que os itens são ("raça de cachorro"). Desempata nomes ambíguos |
| `uso` | Só para imagem: `qualquer` ou `comercial` |
| `lote_id`, `so_faltantes` | "Tenta de novo os que faltaram", sem refazer os entregues |

Ela só entra na mesa com `por_item` diferente de `nao`, ou quando a trava P1 a destrava. Os
esquemas das tools já são 47% do prompt, e esta não deve pesar nos outros turnos.

### 4.3 Gerente (`core/lote/gerente.py`)

Não conhece imagem, áudio nem site. Recebe a lista e um adaptador.

- **Paralelo com limite:** `concorrencia` para o lote e um limite menor por fonte. O Openverse
  anônimo tem cota baixa e fica em 1.
- **Escada por item:** se a fonte 1 não serve, só aquele item desce para a fonte 2.
- **Falha transitória não é ausência:** timeout e 429 ganham nova tentativa dentro do prazo.
  Fonte que respondeu 429 sai da escada do lote inteiro.
- **Exceção vira estado:** erro num item não derruba os outros. Ao fim do prazo, o que sobrou
  passa para segundo plano ou termina em `falhou: prazo`.
- **Lista só cresce:** uma segunda chamada com menos itens não apaga os já registrados. Na
  `c3659794` a lista caiu de 21 para 9 raças entre uma chamada e outra.
- **Repetidos:** o mesmo arquivo não serve a dois itens.

### 4.4 Livro e segundo plano

O livro é um `agent_job` de `kind="lote"`, sem tabela nova e sem migration. Cada item que
termina é gravado na hora.

1. A tool cria o job já em `running`, fora do semáforo de 3 vagas, como o `adopt_running` faz
   com o `neo_bash`. Assim um lote não espera atrás de um navegador.
2. O turno acompanha por até `prazo_turno_s`, mostrando "buscando 6 de 15".
3. Terminou no prazo: a resposta sai no próprio turno.
4. Não terminou: o turno entrega o que tem, e o job segue em Tarefas e avisa no fim com o resto.
5. O neo-core reiniciou no meio: o `kind` é reatável e só os pendentes voltam a rodar.

A entrega é reivindicada uma vez só (`notified_at`), para o turno e o job não mandarem o
mesmo resultado.

### 4.5 Adaptadores da 1ª versão

| Tipo | Escada | O que prova que é o item certo |
| --- | --- | --- |
| `imagem` | 1. Wikidata e Commons, pelo resolvedor da composição. 2. Openverse. 3. `web_search` de imagens | 1: a foto é da própria entidade. 2 e 3: o título cita o item e nenhum outro da lista |
| `audio` | O `neo_audio_obter` atual, um por item | A nota de escolha que ele já calcula |
| `pagina` | `web_search` por item, com leitura da página escolhida | O nome do item está no título ou no texto lido |

"Nenhum outro da lista" vem do diário: a 2ª busca trouxe "Cachorro mistura de shih-tzu com
Lulu da Pomerânia?", que passaria como foto das duas raças.

Cada imagem é baixada, conferida como imagem e salva no catálogo. No chat ela sai como
`[[IMAGE:file:<id>|Shih-tzu]]`. O desktop já lê essa legenda; sem ela, as fotos iriam para
baixo do texto sem o nome.

### 4.6 Trava P1: consulta única com lista

As tools de consulta única recebem uma marca no `ToolSchema` (`consulta_unica`, com o tipo
que atendem). A trava lê a marca, não o nome da tool. A `web_pesquisa` fica sem marca, porque
ela mesma divide o tema.

A chamada não roda na 1ª vez, e o resultado manda usar `neo_buscar_por_item`, quando:

- o turno tem `por_item` de um tipo que aquela tool atende e ainda não há livro; ou
- a consulta enumera 3 itens ou mais por pontuação. O resultado já devolve os itens separados.

A 2ª chamada igual passa, como nas outras travas, para um rótulo errado não travar a tarefa.
A busca comum de texto não é barrada pelo rótulo: pode ser ela que descobre a lista ("as 5
maiores capitais"). A dica "mais genérico" passa a dizer "outras palavras para o mesmo item".

### 4.7 P2: a continuação herda a decisão e o pedido

O `PipelineStep` carrega a decisão do passo que o gerou, e `_step_runner` monta a nova a
partir dela em vez de começar do zero.

- **Herda:** `needs_memory`, `knowledge_keywords`, `onde`, `midia`, `por_item`, `tipo_tarefa`,
  `gravity`, `register_hint`, `speech_act`, `navegador_do_usuario`.
- **Zera:** tool, argumentos, comando, plano, aprovação, `skill_name` e `skill_hint`.
- **Pedido:** as travas e a recuperação de contexto leem o pedido original e a hora em que ele
  chegou. O modelo continua recebendo a ordem do passo.

Vale só para a continuação do próprio cérebro. O passo entregue a uma skill continua isolado.

Um teste lista todos os campos do `RoutingDecision` e falha se algum não estiver em "herda"
nem em "zera". Sem ele, o próximo rótulo se perderia do mesmo jeito.

### 4.8 Trava P3: entrega contra a lista

- **Há livro:** a tool devolve `desfecho` (`core/entrega/turno.py`), que já garante que o texto
  do código chegue ao usuário mesmo se o modelo o omitir. Ele traz a contagem, as imagens com
  legenda, os faltantes com motivo e a oferta de tentar de novo.
- **Não há livro e `por_item` pede um:** o código abre uma continuação, com tool obrigatória na
  1ª rodada. Uma vez por turno. Não dispara se o turno fez uma pergunta ao usuário, usou a
  composição ou já entregou 2 arquivos ou mais.
- **O pedido traz um número** ("as 5 maiores"): lista menor que o número é recusada na 1ª vez.

## 5. Configuração

Seção `[lote]` no `neo.toml`, com os padrões em `shared/ajustes.py`:

| Campo | Início | Observação |
| --- | --- | --- |
| `mesa` | `sempre` | Quando a tool entra na mesa. A F3 acrescenta o modo por rótulo |
| `itens_max` | 40 | Acima disso a tool recusa e pede para dividir |
| `concorrencia` | 4 | O mesmo valor da composição |
| `concorrencia_fonte` | Openverse 1, áudio 2 | As demais seguem `concorrencia` |
| `tentativa_s` | 15 | Por tentativa de imagem e página. O áudio usa os prazos de `[audio]` |
| `prazo_turno_s` | 75 | Depois disso segue em segundo plano |
| `prazo_total_s` | 600 | Fim do lote |
| `pausa_s`, `pausa_max_s`, `pausas_max` | 20, 60, 3 | Espera quando a Wikimedia responde 429 |
| `notoriedade_min`, `notoriedade_razao` | 20, 3 | Desempate de nome ambíguo |

São pontos de partida. A F2 mede e ajusta.

## 6. Fases

| Fase | O que entra | Aceite |
| --- | --- | --- |
| **F0 · Régua** | `scripts/regua_por_item.py`: os 40 casos da regex, os pedidos com lista nomeada e 200 mensagens sorteadas, anotados à mão. Replay das continuações dos 30 dias. Confirmar o P2b | Corpus anotado e linha de base gravada |
| **F1 · Continuação herda (P2)** | §4.7 | Replay: 0 recuperação com `needs_memory=false` e 0 primeira rodada de tarefa a 0.9 |
| **F2 · Gerente e imagem** | `core/lote`, adaptador `imagem`, `kind="lote"`, `desfecho`. Tool atrás do `modo` | As 15 raças terminam com estado e motivo. Testes do §7 passam |
| **F3 · Rótulo e trava P1** | Movida para a [cobertura do conjunto](cobertura-do-conjunto-plan.md) (F1 e F3 de lá) | — |
| **F4 · Trava P3 e ligar** | Movida para a [cobertura do conjunto](cobertura-do-conjunto-plan.md) (F3 de lá) | — |
| **F5 · Áudio e página** | Os outros dois adaptadores | E2E 5 e 6. Tempo do caso dos hinos comparado com os 54 a 73 s de hoje |

A F1 não depende das outras e corrige um defeito que já ocorre em toda continuação, então vai
primeiro. A F3 e a F4 só ligam depois da F2, porque as travas mandam o modelo para a tool dela.

### 6.1 Resultado da F0 e da F1 (02/12)

**Réguas**

- `scripts/regua_continuacao.py` mede a herança nos diários. Antes: 10 de 11 passos com
  `needs_memory=false` recuperaram contexto e 12 de 12 de tarefa abriram a 0.9. Depois de
  publicar, o único passo novo (`a0f93118`, E2E) herdou os dois. Repetir com
  `--desde 2026-12-02T19:33` quando houver mais uso.
- `scripts/regua_por_item.py` e `scripts/corpus/por_item.json`: 8 pedidos reais por item, 293
  mensagens reais que não são, e 34 exemplos sintéticos. O corpus guarda só ids e rótulos.
- Linha de base por regex: acha 2 dos 8 reais e 11 dos 20 sintéticos. Erra 28 das 94
  candidatas, que já tinham sido escolhidas por frase parecida, e nenhuma das 199 sorteadas.
- **Limite:** 8 positivos reais (1 de imagem, 7 de áudio, nenhum de página) é pouco. O aceite
  da F3 se apoia nos sintéticos, e a sombra em produção é que confirma.

**O que a F1 corrigiu além do previsto**

A ordem escrita pelo Neo passava por fala do Daniel em mais lugares. Agora todos leem o
pedido original:

- o aprendizado de preferências e do PKS, que fica desligado na continuação;
- `spec["pedido"]` do navegador, que julga a liberação de campo pessoal;
- a escolha de janela do navegador e as "falas do Daniel" enviadas ao agente;
- "caminho que ele citou", que aceitava um caminho escrito pelo próprio Neo;
- link do YouTube "que ele mandou" e categoria do player de notícias.

Os quatro desvios de um comando para o cérebro e o do Home Assistant também refaziam a decisão
do zero, e usam a mesma herança (`core/pipeline/decisao.py`).

**Ficou de fora:** os passos de uma cascata declarada pelo classificador. Os rótulos descrevem
a mensagem inteira, e cada passo dela é outra ação.

**O caso se repete em outro modelo.** O mesmo pedido, no DeepSeek, fez uma consulta só
("cachorro raças comuns Brasil") e devolveu fotos do Senado. O defeito não é do `gpt-6-luna`.

### 6.2 Resultado da F2 (02/12)

**Onde está:** `core/lote/` (`livro`, `gerente`, `imagem`, `servico`, `recibo`, `tools`), o kind `lote` no
`JobManager` e a seção `[lote]` do `neo.toml`. Testes em `tests/lote/`.

**Medido ao vivo, com as fotos conferidas a olho**

| Lista | Resultado |
| --- | --- |
| 15 raças de cachorro | 15 certas, 18,6 s com cache frio |
| 5 capitais do Nordeste | 5 certas |
| 26 bandeiras de estado | 26 certas, 56 s, com uma pausa da Wikimedia |
| Cristo Redentor, Torre Eiffel, Coliseu e um nome inventado | 3 certas, e o inventado saiu como não encontrado |

**E2E pelo chat** (rota do painel, DeepSeek; conversas apagadas, diários em `/app/logs`)

| Sessão | Pedido | Resultado |
| --- | --- | --- |
| `c886ab1c` | O pedido original dos cachorros | 10 de 10 raças em 31 s |
| `53e34cef` | 5 maiores capitais do Nordeste, e depois "coloca num zip" | Buscou a lista, trouxe 5 de 5, e o zip achou os arquivos |
| `74b02fb8` | Notícias de hoje com link e data de cada uma | Não virou lote |
| `4ce4614e` | Bandeira de cada estado, com o prazo do turno em 5 s e o core reiniciado no meio | Retomou do item 12 e entregou 27 de 27, uma vez só |

**O que mudou em relação ao §4**

- **A escolha da entidade usa três sinais** (`decidir`): o tipo da lista, o contexto e a notoriedade
  (em quantos projetos da Wikimedia ela tem página). Sozinho, cada um errou ao vivo: o tipo escolheu
  o quadro "A Torre Eiffel" do Seurat, o contexto escolheu uma réplica do Cristo Redentor, e a
  notoriedade preferiu o feriado à cidade de Natal. Sem vencedor, o item sai como ambíguo, com as opções.
- **Fora do Wikidata, o título precisa citar o item e o contexto.** Só com o nome, passou um gorro da
  marca Rottweiler. Por isso `contexto` e `contexto_en` são obrigatórios na tool.
- **`midia`** (foto, bandeira, brasao, logo): para símbolo, os itens são os donos ("Ceará").
- **429 pausa a fonte** e o lote espera por ela, em vez de descer para uma prova mais fraca. Um grupo
  limitado é refeito como grupo: resolvido sozinho, "São Luís" virou St. Louis.
- **As guardas de promessa e de entrega conhecem o recibo** (`_entrega_contada_pelo_codigo`). Sem isso,
  "te aviso quando o lote estiver pronto para download" virou um pedido de desculpas.
- **Link `[Baixar](file:<id>)`** escrito pelo modelo vira só o texto, em qualquer tool.
- **A tool entrou na mesa antes do rótulo da F3**, para o caso já funcionar. Custa cerca de 570 tokens
  por rodada. `mesa = "nunca"` desliga na hora, e a F3 acrescenta o modo por rótulo.

**O que falta provar**

- O texto do turno que deixa o lote em segundo plano, depois do conserto das guardas. O teste automático
  cobre, mas a repetição ao vivo parou no limite da chave do OpenRouter.
- O desktop, com as fotos no chat e a `cx/gpt-6-luna`. O gRPC exige aparelho pareado.
- A garantia ainda depende de o modelo **chamar** a tool. Quem obriga são a F3 e a F4.

**Cuidados de execução**

- Salvar é publicar, e há mudanças sem commit de outras sessões em `ai_service.py`,
  `ajustes.py` e `neo.toml`. Trabalhar numa cópia e conferir em três vias antes de levar.
- Registrar a tool nos quatro lugares: schema, executor, `core/authority/risk.py` e o texto de
  progresso. Schema sem executor já virou tool fantasma antes.
- O F2 do plano de contexto antigo também mexe na recuperação. A F1 daqui entra antes, e o v2
  passa a ler o pedido original.
- O livro guarda a evidência de cada imagem nos termos do
  [verificador de imagens](verificador-entrega-imagens-plan.md), para aquele plano consumi-la.

## 7. Testes

**Automáticos, com adaptador falso**

- 15 itens rodam em paralelo, sem passar do limite do lote nem do limite da fonte.
- Um item que estoura, um que trava e um com 429 não afetam os outros, e todos terminam.
- Reinício no meio: só os pendentes rodam de novo.
- O turno e o job terminam juntos: sai uma entrega só.
- Segunda chamada com lista menor: nenhum item some.
- A resposta do modelo omite 3 faltantes: o texto final traz os 3.
- Todo campo do `RoutingDecision` está em "herda" ou em "zera".

**E2E, cada um em conversa nova**

| # | Prompt | O que prova |
| --- | --- | --- |
| 1 | `quero imagens de cachorro, pelo menos uma de cada raça comum de achar no brasil` | O caso que falhou |
| 2 | `me manda uma foto de cada uma das 5 maiores capitais do Nordeste` | Lista aberta com número, outro assunto |
| 3 | `quero a bandeira de cada estado do Brasil, uma imagem separada por estado` | Lote grande, que pode passar para Tarefas |
| 4 | `Notícias de hoje sobre energia solar no Brasil, com link e data de cada uma.` | Não pode virar lote |
| 5 | `quero o hino do Brasil, da Argentina e do Uruguai em MP3, um arquivo para cada` | Adaptador de áudio |
| 6 | `qual o site oficial de cada uma: USP, Unicamp, UFRJ, UFMG, UFC e UnB? quero o link` | Adaptador de página |

## 8. Decisões do Daniel

| # | Pergunta | Recomendação |
| --- | --- | --- |
| **D1** | O que a 1ª versão busca por item? | Imagem, áudio e página. Áudio entra porque é o caso mais repetido no diário depois da composição. Dado oficial e preço ficam para depois |
| **D2** | Foto da web sem licença conferida pode ser entregue quando o Wikidata e o Openverse não têm? | Sim, com o aviso "licença não conferida". Se ele falar em uso comercial, essa fonte sai |
| **D3** | Como as imagens chegam? | Uma por item, com o nome na legenda. Grade só quando ele pedir "numa imagem só" |
| **D4** | Passou do tempo do turno: esperar ou seguir em segundo plano? | Entregar o que já tem e avisar quando o resto terminar |

## 9. Fora deste plano

- Paralelizar qualquer conjunto de tools do laço. Escrita, comando e navegador dependem da ordem.
- "De cada anúncio" no navegador, que já tem o livro de candidatos próprio.
- Dado por item que exige ler e extrair ("população de cada capital"). Seria um adaptador novo
  sobre o mesmo gerente.
