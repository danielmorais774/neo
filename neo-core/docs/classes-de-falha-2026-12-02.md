# Onde o Neo falha por classe, e o que uma lib pronta resolveria

**02/12/2026.** Análise pedida a partir do caso das fotos de cachorro. Nada foi alterado no código. Cruza o registro de falhas do Zion, os diários de produção e as avaliações já feitas do [Haystack](haystack-memoria-neo.md), do LangChain e do LangGraph.

## 1. Conclusão

- **O caso do cachorro está resolvido, mas a classe dele só para imagem.** Ele passou por seis classes de erro. Duas delas, "fim sem prova" e "falha externa sem reserva", seguem sem conserto de classe.
- **A classe com mais registros é "fim sem prova"**: o Neo encerra, afirma ou entrega sem comparar com o que foi pedido. São 26 das 147 falhas, e é também a maior na família do cachorro (8 de 25). No uso comum ela é rara: em 44 turnos sorteados não achei nenhum "pronto" falso evidente.
- **Lib pronta resolve pouco.** Haystack, LangChain e LangGraph evitariam 7 das 147 falhas com clareza e ajudariam em outras 7 (10% no total). Nenhuma é da classe maior.
- **O sinal de deterioração é o acúmulo de travas.** O laço do cérebro tinha 8 travas e avisos com nome próprio em setembro, 17 em 22/11 e tem 25 hoje. Algumas já atrapalham as outras.
- **O conferidor que deveria medir isso nunca funcionou.** Ele compara a resposta com um material sempre vazio (§4).
- **A busca de memória usa um modelo de embedding treinado em inglês.** Num teste com 20 perguntas em português, ele pôs a memória certa entre as 5 primeiras em 7. Um multilíngue do mesmo tamanho pôs em 16 (§5).
- **As regras de texto só entendem português escrito com cuidado.** De 19 decisões testadas, 19 funcionam em português, 14 no seu jeito de escrever, 2 em inglês e 3 em espanhol (§6).
- **Recomendação:** não instalar framework. Primeiro cinco consertos pequenos, depois as duas peças maiores, com a medida na mão (§8).

## 2. O caso do cachorro, etapa por etapa

Horários de Brasília.

### 2.1 Primeira tentativa: 12:16, sessão `c3659794`, 44 s, nenhuma foto

| Etapa | O que falhou | Classe | Como resolvemos | Estado |
| --- | --- | --- | --- | --- |
| Rota | O classificador acertou a intenção, mas não tem rótulo para "uma busca por item" | N itens sem gerente | `neo_buscar_por_item` fica sempre na mesa | Contornado. O rótulo é a F3 |
| Tool | 21 raças numa consulta só, zero resultado. A dica da tool mandou tentar "mais genérico", e vieram fotos de outras raças | N itens sem gerente | `core/lote`: uma busca por raça, em paralelo, com registro de cada uma | Em produção. **A dica "mais genérico" continua** em `core/conectores/tools.py` |
| Continuação | O segundo passo nasceu sem os rótulos do primeiro: temperatura 0.9 e memória ligada à toa | Estado perdido na passagem | A continuação herda a decisão (`core/pipeline/decisao.py`) | Em produção |
| Contexto | Entraram 5 trechos de outras conversas, e a palavra "imagens" adotou 390 arquivos do catálogo | Rota por palavra | O filtro de contexto antigo está em sombra | **Aberto** (`fai_20261202_6gir`) |
| Resposta final | Encerrou com a lista de nomes, sem foto e sem outra tentativa | Fim sem prova | É a F4 do plano | **Aberto** |

O mesmo pedido falhou igual no DeepSeek, então o defeito não é do modelo.

### 2.2 Segunda tentativa: 17:43, sessão `3cd719f8`, 34 s, 20 de 20 no servidor

| Etapa | O que falhou | Classe | Como resolvemos | Estado |
| --- | --- | --- | --- | --- |
| Tela do desktop | Só parte das 20 fotos apareceu. O túnel aceita 5 conexões na fila, e o app abria todas juntas e desistia na primeira falha | N itens sem gerente | 4 downloads por vez, três novas tentativas e cache no app. Fila do túnel em 128 | No app em dev. Falta você confirmar na tela |

### 2.3 "Monta uma imagem com todas elas": 17:52, 212 s, 23 rodadas, 6 de 20

| Etapa | O que falhou | Classe | Como resolvemos | Estado |
| --- | --- | --- | --- | --- |
| Rota | Chave do OpenRouter no limite: o classificador caiu e o turno seguiu sem rótulo nenhum | Falha externa sem reserva | Nada ainda | **Aberto, acontecendo agora** |
| Skill | `composicao-imagens` não acordou com essa frase | Rota por palavra | `padroes:` novos na skill | Em produção |
| Tool | `file_stage` levava um arquivo por chamada, e o modelo faz uma chamada por rodada. Parou no sexto | N itens sem gerente | `composicao_fotos` monta tudo numa chamada, e `file_stage` aceita lista | Em produção |
| Laço | Refez a busca das 20 fotos que já tinha | Estado perdido na passagem | Busca repetida devolve os mesmos arquivos | Em produção |
| Laço | Inventou um endereço do neo-core para baixar e levou 403 | Contrato frágil com o modelo | A tool nova dispensa o download | Em produção |
| Resposta final | Entregou 6 de 20 como colagem pronta, com as 20 fotos soltas embaixo | Fim sem prova | A montagem recusa sair incompleta, e foto usada na colagem não volta solta | Em produção **só para composição** |

### 2.4 Depois do conserto

| Pedido | Resultado |
| --- | --- |
| 18:27, a mesma colagem | 20 de 20, 28 s, 2 rodadas de modelo |
| 18:27, "tira o pug e põe fundo preto" | 19 de 19, 20 s |

Os dois funcionaram com o classificador ainda fora do ar. Estão no diário do servidor. Na tela, quem confirma é você.

**O contexto falhou em todas, inclusive nas que deram certo.** Nos quatro turnos da `3cd719f8` entraram 5 trechos de outras conversas (o filtro em sombra poria 0, 3, 0 e 0), e as suas preferências ficaram fora do prompt. No primeiro, planilhas de estados brasileiros entraram como "arquivos que ele citou".

### 2.5 A família inteira

Juntei os pedidos do mesmo estilo dos últimos três dias: logos e bandeiras (30/11), hinos em MP3 (01/12), letra com brasão e cachorro (02/12). São 25 falhas.

| Classe | Falhas |
| --- | --- |
| Fim sem prova | 8 |
| Estado perdido na passagem | 4 |
| Rota por palavra ou proximidade | 4 |
| N itens sem gerente | 3 |
| Contrato frágil com o modelo | 2 |
| Trava que não mede avanço | 2 |
| Falha externa sem reserva | 2 |

Trocou o assunto, trocou a tool, e as mesmas classes voltaram. Foi o que aconteceu ao consertar a composição em 30/11: o "não publicar incompleto" ficou lá dentro, e dois dias depois a colagem de fotos saiu com 6 de 20.

## 3. As classes no Neo inteiro

153 registros no Zion entre 19/11 e 02/12. Tirei 6 que são críticas a um plano, sem defeito em execução, e classifiquei os outros **147** pelo mecanismo, uma classe para cada. A lista está no apêndice.

"Dias" é em quantos dias diferentes nasceu um caso novo da classe, de 14 possíveis. O grau é julgamento meu, a partir das outras colunas.

| Classe | O que é | Falhas | Graves | Dias | Medida em produção (30 dias) | Grau |
| --- | --- | --- | --- | --- | --- | --- |
| **Fim sem prova** | Encerra, afirma ou entrega sem conferir com o pedido | 26 | 16 | 6 | Nenhum "pronto" falso evidente em 44 turnos sorteados, o que admite até uns 7%. 16 de 514 turnos com tool terminaram sem texto final no diário | **Alto**: raro, mas grave |
| **Falha externa sem reserva** | Chave, modelo ou motor cai, e o erro vira resposta | 11 | 5 | 6 | Chave estourou em 01/12 e 02/12. Antes, o classificador já tinha caído em 22 de 31 turnos (27/08) e 28 de 36 (29/08) | **Crítico hoje** |
| **Estado perdido na passagem** | Algo se perde entre passo, turno, job, aba ou reinício | 18 | 15 | 9 | As 12 continuações de tarefa medidas perderam os rótulos (corrigido hoje) | **Alto** |
| **Trava que não mede avanço** | Barra o que está certo, ou deixa girar | 15 | 9 | 4 | 51 turnos com 10 rodadas ou mais (7,5%) consomem 35% do tempo. Em 18, o Neo repetiu a mesma consulta 5 vezes ou mais | **Alto, piorando** |
| **Contrato frágil com o modelo** | Formato rígido ou id copiado à mão; um erro derruba o bloco todo | 16 | 11 | 6 | 43 de 93 chamadas do navegador recusadas em 29/11 | **Alto** |
| **Dado certo cortado antes do modelo** | Orçamento, recorte ou ordenação tira a informação útil | 15 | 12 | 4 | Suas preferências ficaram fora do prompt em 663 de 680 turnos (14 dias), e em 165 de 180 desde 30/11 | **Alto** |
| **Rota por palavra ou proximidade** | Palavra-chave, regex ou "bloco mais recente" decide errado | 20 | 6 | 7 | Adoção por palavra gerou 18.086 das 18.399 linhas de `file_link` | **Médio** |
| **N itens sem gerente** | Lista vira consulta única, fila de chamadas ou rajada | 6 | 3 | 3 | 9 de 514 turnos com tool (1,8%), que levam 12% do tempo | **Médio**: contido em imagem |
| **Efeito repetido** | A mesma ação roda duas vezes, ou uma autorização vale para outra | 4 | 2 | 4 | Não medido | **Raro, com dano alto** |
| Defeito local | Bug comum, sem classe | 16 | 7 | 9 | | Normal |

### Como ler esses números

- **O registro conta o que foi investigado.** 70 dos 153 nasceram em 28 e 29/11, na revisão do navegador. Por isso há a coluna de produção ao lado.
- **As medidas de produção** são das suas conversas no desktop desde 02/11: 873 turnos, 684 no cérebro e 514 com tool. Incluem os seus retestes.
- **"Aberto" no Zion está inflado.** Só 28 das 147 estão fechadas. Das outras 119, perto de metade já descreve um conserto no texto (contagem por palavra, aproximada). Falta o E2E ou só o status.
- **O Zion marca zero regressões**, porque cada caso novo entra como falha nova. A volta só aparece quando se agrupa por classe.

## 4. Grau de deterioração

| Sinal | Antes | Hoje |
| --- | --- | --- |
| `ai_service.py` | 5.387 linhas (jul), 13.109 (set), 16.044 (22/11) | 18.315 |
| Navegador (`driver.py`) | 3.035 (set), 9.296 (22/11) | 10.213 |
| Travas e avisos com nome próprio no laço | 1 (jul), 8 (set), 17 (22/11) | 25 |
| Constantes no `neo.toml` | 177 (22/11), 408 (29/11) | 588 |
| Turnos com 10 rodadas ou mais, por semana | 4%, 5%, 10%, 6% | 12% |
| Mediana do turno no cérebro, por semana | 13 s, 14 s, 9 s, 10 s | 19 s |

A semana atual tem só três dias e muitos retestes, então a alta dela ainda não é tendência provada.

**O que não piorou:** mensagem sem resposta nenhuma ficou em 22 de 1.060 (2,1%), e resposta final dizendo que não conseguiu ficou perto de 4%. O Neo continua respondendo, com mais esforço por trás. Resposta incompleta que se apresenta como pronta não aparece nessa conta, e hoje nada a mede.

**O navegador é o pior subsistema.** Tirando desktop fechado, parada sua e cancelamento, 57 de 144 jobs locais falharam (40%). No navegador do servidor, 24 de 32.

**As travas já brigam.** A segunda abaixo foi consertada, e as outras duas seguem abertas:

- Oito são "uma vez só" e moram em variáveis do laço. Quando uma tool roda no Mac e volta, o laço recomeça e todas zeram. Um falso positivo já virou 27 rodadas (`fai_20261128_yhqv`).
- A trava de promessa mandou refazer um trabalho que o job em segundo plano já estava fazendo, e saíram duas entregas (`fai_20261202_66mh`).
- A trava de repetição compara o texto do argumento. `conversation_recall` rodou 8 vezes com o mesmo resultado, porque a frase mudava (`fai_20261130_9pvd`).

**O conferidor do turno está cego.** Ele roda em sombra e deveria dizer se a resposta bate com os resultados. Três defeitos (`fai_20261202_ndzp`):

1. Monta o material com mensagens de papel `TOOL` (`ai_service.py:9129`), mas o laço devolve os resultados como `USER` (`ai_service.py:11644`). O material é sempre vazio. Por isso acusou **todos** os links nos 27 turnos em que havia algum, inclusive os que tinham acabado de vir da busca.
2. Só procura links e valores em reais. Em 144 de 171 turnos não havia nada disso, e na colagem com 6 de 20 ele não tinha o que ver.
3. Pula o turno que abriu job. **40% dos turnos com tool abrem um** (206 de 514), e o resultado sai depois, fora do alcance dele.

## 5. Etapa por etapa do turno

A primeira classificação foi por mecanismo. Esta é por onde a falha acontece no caminho de um turno. As falhas registradas ficam ao lado do que medi em produção nos últimos 30 dias, porque quase não havia registro das etapas do meio.

| Etapa | Registradas | O que medi em produção | Grau |
| --- | ---: | --- | --- |
| **Roteador de intenção** | 6 | O modelo decide 837 de 856 turnos (98%), com mediana de 2,3 s. Os atalhos por regex antes dele quase não disparam. Fora do ar hoje pela chave | **Bom**, menos a chave |
| **Desvios depois do roteador** | (nas 6 acima) | Skill carregada por palavra em 212 turnos. Em cerca de 3 de cada 10, o assunto não era o da skill (ver abaixo) | **Médio** |
| **Busca de memória** | 3 | 395 de 685 turnos no cérebro receberam 5 trechos de outras conversas. Nos 51 que o filtro em sombra avaliou, 39 não tinham relação com o pedido e 6 serviam | **Alto**: atinge mais da metade dos turnos |
| **Montagem do contexto** | 4 | Preferências fora do prompt em 680 de 680 turnos. 87 tools na mesa na primeira rodada. Trecho recuperado cortado nos 300 primeiros caracteres. 18.086 vínculos de arquivo por palavra em comum | **Alto** |
| **Laço do cérebro** | 11 | 54% dos turnos terminam sem intervenção. Em 12%, uma trava ou aviso força mais rodadas, e a mediana sobe de 10 s para 30 s. 37 turnos tiveram repetição barrada | **Alto, piorando** |
| **Tools do servidor** | 29 | Sem medida própria | Médio |
| **Entrega e resposta final** | 8 | Nenhum "pronto" falso evidente em 44 turnos sorteados | Alto: raro, mas grave |
| **Agente do navegador** | 47 | 40% dos jobs locais falham | **Crítico** |
| **Canais, atenção e agenda** | 23 | Sem medida própria | Médio |
| **Provedor, cliente e infra** | 16 | Chave estourada em 01/12 e 02/12 | **Crítico hoje** |

**Busca de memória: o modelo de embedding é inglês.** Produção usa o `all-MiniLM-L6-v2` (nada no `.env` muda o padrão de `shared/config.py`). Testei 20 memórias do tipo que o Neo guarda, cada uma com uma pergunta escrita de outro jeito, no meio de 20 frases de distração:

| Modelo | Pergunta em português: certa no 1º / entre as 5 primeiras | Em inglês: 1º / 5 primeiras |
| --- | --- | --- |
| `all-MiniLM-L6-v2` (produção) | 2 / 7 | 6 / 12 |
| `paraphrase-multilingual-MiniLM-L12-v2` | 12 / 16 | 10 / 18 |
| `multilingual-e5-small` | 8 / 18 | 13 / 18 |

Os três usam 384 dimensões, então a coluna `vector(384)` não muda. A troca pede recalcular cerca de 10,5 mil vetores (7.165 mensagens, 3.185 trechos e 120 sessões), e os scripts de reprocessamento já existem. É um teste pequeno, escrito por mim. Antes de trocar, repetir com pedidos reais no replay do contexto antigo.

**Atualização de 04/12:** repetido com 43 perguntas sobre conversas reais. O `multilingual-e5-small` ganhou do `paraphrase-multilingual`, e a produção entrega a resposta certa em 14 das 43. Números e plano em `indice-de-contexto-plan.md`.

A busca por texto funciona: acha alguma coisa em 124 de 200 pedidos recentes. O que a impede de entrar é o peso dela na fusão, como a revisão do Haystack mediu.

**Skill carregada por palavra.** Ela entra pela palavra da mensagem ou porque ficou ativa no turno anterior. Li as 152 mensagens distintas em que isso aconteceu, e cerca de 44 não eram do assunto da skill: "Compare Kafka e RabbitMQ" carregou `compras`, "fila de e-mail de um sistema pequeno" carregou `playlists`, uma conversa sobre e-mail do Bitbucket carregou `financas`, e "tenta de novo" carregou `imitacao-vozes`. Cada carga põe o corpo da skill e as tools dela no prompt, com a ordem de usá-las.

## 6. Idioma e jeito de escrever

O Neo decide muita coisa lendo palavras em português. Uma contagem automática, aproximada, acha 113 expressões regulares e 63 listas de palavras em português em 50 arquivos. As maiores estão em `ai_service.py`, `browser_local/driver.py`, `router/intent_router.py`, `pks/writer.py` e `browser_local/gate.py`.

Testei 19 dessas decisões com a mesma frase em quatro formas. A frase em português é a que a regra foi feita para pegar. A informal imita o seu jeito de escrever, sem acento e com abreviação. É uma frase por regra, então o resultado é indicativo.

| Decisão | Português | Informal | Inglês | Espanhol |
| --- | --- | --- | --- | --- |
| Roteador: "lembra que eu…" vira diretiva de memória | sim | **não** | sim | **não** |
| Roteador: pergunta sobre o que veio antes | sim | **não** | **não** | **não** |
| Roteador: pedido de música | sim | sim | sim | **não** |
| Roteador: "o que está tocando" | sim | **não** | **não** | **não** |
| Roteador sem o modelo: comando da casa | sim | sim | **não** | sim |
| Skill por palavra: notícias | sim | sim | **não** | sim |
| Skill por palavra: finanças | sim | sim | **não** | **não** |
| Skill por palavra: composição de imagens | sim | sim | **não** | **não** |
| Pediu o navegador dele | sim | sim | **não** | **não** |
| Pedido com hora futura (agenda) | sim | sim | **não** | **não** |
| Pergunta sobre conversa antiga | sim | sim | **não** | **não** |
| Filtro de contexto antigo: pedido aponta o passado | sim | sim | **não** | **não** |
| Pesquisa: pedido de item (letra, link) | sim | sim | **não** | sim |
| Laço: resposta promete em vez de fazer | sim | **não** | **não** | **não** |
| Laço: resposta diz que registrou | sim | sim | **não** | **não** |
| Laço: resposta diz que dá para baixar | sim | sim | **não** | **não** |
| Laço: resposta diz que criou arquivo | sim | **não** | **não** | **não** |
| Laço: promessa que abre continuação | sim | sim | **não** | **não** |
| Laço: promessa de abrir o navegador | sim | sim | **não** | **não** |
| **Total** | **19** | **14** | **2** | **3** |

- **As travas do laço leem a resposta do modelo, não o pedido.** Se você escreve em inglês, o modelo responde em inglês, e as seis ficam cegas.
- **O português informal já escapa hoje.** "lembra q eu sou alergico a camarao" não vira diretiva de memória, e "Já já baixo o arquivo e te mando" não dispara a anti-promessa.
- **Os dois lados erram em sentidos opostos.** As regras só entendem português, e o modelo de embedding entende inglês melhor que português.
- **O roteador LLM não tem esse problema**, e por isso as decisões que ele toma vão bem.

**Regra que proponho:** decisão nova não lê palavra do pedido nem da resposta. Ela lê um rótulo do classificador (`midia`, `onde`, `tipo_tarefa` já existem) ou o estado do turno (tools que rodaram, arquivos entregues, jobs abertos). É o que a peça 6 do §8 faz para as travas.

## 7. Cruzamento com Haystack, LangChain e LangGraph

"Evitaria" quer dizer que a peça pronta impede o caso. "Ajudaria" quer dizer que reduz, e ainda falta código nosso.

| Classe | O que as libs têm | Evitaria | Ajudaria | Veredito |
| --- | --- | --- | --- | --- |
| Fim sem prova (26) | Só o gancho para rodar uma conferência no fim. A conferência é nossa | 0 | 0 | Próprio |
| Rota por palavra (20) | `LLMToolSelectorMiddleware` (LangChain) escolhe tools com mais uma chamada de modelo | 0 | 0 | Próprio: rótulo e régua |
| Estado perdido (18) | **LangGraph:** um estado único do turno, salvo a cada passo | 1 | 4 | Copiar a ideia |
| Contrato frágil (16) | Saída com esquema e nova tentativa (LangChain). `JsonSchemaValidator` (Haystack) | 2 | 1 | Usar o recurso da própria API |
| Trava sem avanço (15) | Limite de chamadas por tool (LangChain). Estado único (LangGraph) | 1 | 1 | Próprio: limite por número não mede avanço |
| Dado cortado (15) | Reranker do Haystack | 0 | 0 | Consertar antes. Reranker por último |
| Falha externa (11) | `ModelFallbackMiddleware` (LangChain), `FallbackChatGenerator` (Haystack) | 2 | 0 | Copiar: é uma regra pequena |
| N itens (6) | `Send` com limite de paralelos e retentativa (LangGraph) | 1 | 1 | Já temos: `core/lote` |
| Efeito repetido (4) | Nada. No teste de queda, o LangGraph repetiu a ação em andamento | 0 | 0 | Próprio |
| **Total (147, com 16 defeitos locais)** | | **7** | **7** | **14 (10%)** |

Seis das 14 exigiriam passar o turno inteiro para dentro do LangGraph. As outras oito pedem uma peça pequena, sem framework. É estimativa minha, e os 14 estão no apêndice.

**Por que o `Send` não teria salvo o cachorro.** Ele distribui uma lista que o código já tem. No cachorro a lista nunca chegou ao código: o modelo pôs tudo numa consulta. E executar tools em paralelo também não ajudaria, porque o `gpt-6-luna` pediu uma tool por rodada em 583 de 583 rodadas. Para esse modelo, a tool tem de aceitar a lista inteira.

### O que muda nas avaliações anteriores

1. **"Quantos turnos caem por reinício?"** Era a pergunta em aberto do LangGraph. No máximo 2,6%: 22 mensagens sem resposta por qualquer motivo, mais 6 turnos fechados por queda ou reinício, em 1.060. Ficam de fora as tentativas que nem chegaram ao servidor. Retomar turno caído deixa de ser prioridade. O que vale copiar primeiro é o estado único.
2. **Modelo reserva** continua em primeiro, agora com urgência.
3. **Haystack:** mantido o veredito. Os defeitos da busca vêm antes, e o reranker não precisa do pacote (`sentence-transformers` já está instalado).
4. **Novo: saída com esquema, com uma ressalva medida.** Nenhum ponto do Neo usa `json_schema`, só `json_object`, que garante JSON mas não os campos. São 28 arquivos chamando o modelo direto, e vários têm reparo próprio. No catálogo do OpenRouter, os sete modelos que conferi declaram suporte, inclusive DeepSeek, MiniMax e `gpt-6-luna`. O 9router não foi conferido. [O suporte varia por provedor](https://openrouter.ai/docs/guides/features/structured-outputs), então a validação do nosso lado continua. A ressalva: no navegador do servidor, que já usa esquema, o `gpt-6-luna` com o raciocínio desligado devolveu JSON inválido em 5 de 8 chamadas, e com um teto de raciocínio, em 0 de 8 (`fai_20261128_xdiw`). Esquema sem cuidar do raciocínio não basta.

## 8. O que fazer, em ordem

**Agora: cinco consertos pequenos**

| # | Peça | Por quê | Pronto quando |
| --- | --- | --- | --- |
| **1** | **Modelo reserva em outra carteira**, para o classificador e o cérebro. Troca em 402, 403 de limite, 429 e 5xx. Aviso quando a chave passar de 90% | O classificador está fora do ar agora, e é a segunda vez em dois dias | Com a chave bloqueada, o turno sai classificado |
| **2** | **Modelo de embedding multilíngue**, com os 10,5 mil vetores recalculados | Atinge mais da metade dos turnos. Mesma dimensão, sem mudar o banco | No replay do contexto antigo, mais trechos úteis entre os 5 primeiros que hoje |
| **3** | **Preferências por item no prompt** | Ficam fora em 680 de 680 turnos. Já é a F4 do [plano de contexto antigo](contexto-antigo-plan.md) | Preferências no prompt na maioria dos turnos |
| **4** | **Consertar o conferidor em sombra**: ler os resultados de verdade, contar itens e arquivos, e rodar também quando o job termina | Sem ele, não dá para saber se a maior classe melhora | Uma semana de diário com acusações conferidas à mão |
| **5** | **Trocar a dica "mais genérico"** em `core/conectores/tools.py` por "outras palavras para o mesmo item" | Foi ela que empurrou o modelo para as fotos erradas, e continua lá | Teste do caso original |

**Depois, com a medida da peça 4**

| # | Peça | Fecha | Pronto quando |
| --- | --- | --- | --- |
| **6** | **Um livro do turno e um portão só no fim.** O livro guarda o que foi pedido (tipo, itens, quantidade), o que saiu, o que falhou e os jobs abertos. As travas passam a ler dele. O portão roda no fim do turno e no fim do job. As travas deixam de ler a frase do modelo | Fim sem prova, trava sem avanço, a F4 da busca por item e as travas que só entendem português | No replay das 25 falhas da família, nenhuma fecha incompleta sem dizer |
| **7** | **Um ajudante único para chamada estruturada**: esquema, teto de raciocínio, uma tentativa de reparo com o erro por campo, e aceite parcial | Contrato frágil | O contrato do navegador e o classificador migrados, com a recusa medida antes e depois |

**Quando passar por perto**

| # | Peça | Fecha |
| --- | --- | --- |
| **8** | **Tools que aceitam lista.** `file_save`, `file_offer`, `save_generated_file` e `neo_transcrever` ainda levam um por vez. Áudio e página entram no `core/lote` (F5) | N itens |
| **9** | **Conserto da busca de conversas**, num patch só, como na revisão do Haystack | Dado cortado |
| **10** | **Skill por palavra só com o rótulo do classificador**, e o grude do turno anterior com prazo curto | Rota por palavra |

**Por que o livro é a maior peça.** Ele atinge as duas classes ligadas ao fim do turno e às travas (41 falhas somadas), e as partes já existem separadas: `core/lote/livro.py`, `core/entrega/livro.py`, o `Desfecho` de `core/entrega/turno.py` e as travas do laço. Três planos abertos, a resposta final rica, o verificador de imagens e a F4 da busca por item, constroem cada um a sua versão. Vale juntar antes de seguir com eles. Se ele viver no turno e não no laço, também passa pela continuação, pela volta do Mac e pelo job.

**Regras enquanto a peça 6 não existe:** decisão nova não lê palavra em português, e defeito novo de fim de turno entra como caso do replay, não como trava nova.

## 9. O que a segunda passada mudou

A primeira versão saiu no mesmo dia. Revisei relendo 34 registros inteiros, sorteando 44 turnos reais e refazendo as contagens.

| Antes | Agora | Motivo |
| --- | --- | --- |
| Lib evitaria 16 falhas | 7 com clareza, 7 em parte | Duas saíram: uma já usava esquema, e a outra não era falta de estado salvo. Em outras sete a lib só ajuda |
| Travas: 9, 20 e 29 | 8, 17 e 25 | A contagem pegava comentários do código e um registro que não é trava |
| N itens: 58 turnos, 39% do tempo | 9 turnos, 12% do tempo | Os 58 misturavam programação no sandbox, busca em círculo e recusa do navegador |
| "Fim sem prova" crítico | Alto | A amostra mostra que é raro no uso comum |
| Conferidor "não separa" | Conferidor com defeito | O material de comparação é sempre vazio |
| Preferências em 5º | Em 3º | É pequeno e atinge quase todo turno |
| Busca e montagem: 7 registros, sem medida | Medidas em produção | O registro só tinha o que alguém investigou. Apareceram o embedding em inglês e as preferências fora em 680 de 680 turnos |
| Idioma não analisado | 19 decisões testadas em quatro formas | Pedido do Daniel |

## 10. O que não foi provado

- O esquema estrito não foi testado com os nossos modelos no cérebro e no classificador, porque a chave está no limite.
- Na amostra de 44 turnos li o pedido, as tools usadas e a resposta. Não abri os arquivos entregues, então uma planilha errada passaria.
- A classificação é de uma pessoa só, com uma classe por falha. Muitas têm causa secundária. O próprio cachorro passou por seis.
- O efeito repetido não foi medido em produção.
- O teste de embedding usa 20 memórias escritas por mim, e o de idioma usa uma frase por regra. Os dois mostram o mecanismo, não a taxa real.
- "Cerca de 3 em 10" skills carregadas no assunto errado é julgamento meu, lendo as mensagens.

## Apêndice: classe de cada registro

Os ids são do Zion, sem o prefixo `fai_2026`.

- **Fim sem prova (26):** `1125_gize`, `1128_9akr`, `1128_qq5w`, `1128_fsbu`, `1128_9n8u`, `1128_apmt`, `1129_j7bq`, `1129_8rsm`, `1129_7b9m`, `1129_c6pb`, `1129_4va8`, `1129_wzrk`, `1129_rux2`, `1129_jee9`, `1129_v8tx`, `1130_fmwv`, `1130_ze9d`, `1130_66fd`, `1130_hx6e`, `1130_m9me`, `1130_nr23`, `1130_huzh`, `1201_5259`, `1202_gasb`, `1202_ptxj`, `1202_7c75`
- **Rota por palavra ou proximidade (20):** `1126_keas`, `1126_9zw9`, `1127_k35j`, `1127_efqe`, `1127_7x44`, `1127_4ued`, `1127_7w2v`, `1128_anwq`, `1128_8ijh`, `1128_ddgz`, `1128_x77k`, `1128_zdwd`, `1128_fsqp`, `1129_rn5d`, `1130_k4dc`, `1130_rw8e`, `1201_rjbn`, `1202_979h`, `1202_jh88`, `1202_6gir`
- **Estado perdido na passagem (18):** `1120_rars`, `1121_3thk`, `1124_3pft`, `1125_56bi`, `1128_wxxb`, `1129_7m5f`, `1129_iwsz`, `1129_g7u4`, `1129_3sxb`, `1130_r23z`, `1130_emrm`, `1130_h78a`, `1201_hchi`, `1201_8be7`, `1201_va28`, `1201_mkdf`, `1201_pfar`, `1202_44rp`
- **Contrato frágil com o modelo (16):** `1121_65f2`, `1125_aixi`, `1127_jv6q`, `1128_8qqy`, `1128_tk9u`, `1128_ihg2`, `1128_xdiw`, `1129_dbns`, `1129_x4vm`, `1129_96sk`, `1129_aduu`, `1129_xkq5`, `1129_rcbx`, `1129_cd78`, `1130_uxg9`, `1130_qhgt`
- **Trava que não mede avanço (15):** `1128_yhqv`, `1128_ms7k`, `1129_kvne`, `1129_ms3s`, `1129_whfa`, `1129_99x6`, `1129_bmrk`, `1129_y6av`, `1129_ici8`, `1129_sijw`, `1129_uf8u`, `1129_8y59`, `1129_paf7`, `1130_9pvd`, `1202_66mh`
- **Dado certo cortado antes do modelo (15):** `1126_ajje`, `1129_zcca`, `1129_cgir`, `1129_xj6v`, `1129_p97x`, `1129_q95j`, `1129_xagu`, `1201_3wpe`, `1201_8bvz`, `1201_qk5g`, `1202_mqx6`, `1202_rq22`, `1202_ipem`, `1202_w3iq`, `1202_5rwa`
- **Falha externa sem reserva (11):** `1120_8wwx`, `1121_uf8w`, `1121_w4g9`, `1127_rzg4`, `1130_f89z`, `1201_pjg7`, `1201_ub4d`, `1201_dnux`, `1201_xnpz`, `1201_6e2w`, `1202_2ccm`
- **N itens sem gerente (6):** `1130_snhf`, `1201_rggb`, `1201_pxg2`, `1202_58ua`, `1202_9ipu`, `1202_ynct`
- **Efeito repetido ou autorização solta (4):** `1121_rmr5`, `1127_b25m`, `1128_acu2`, `1202_76da`
- **Defeito local (16):** `1119_c6nw`, `1119_kwz8`, `1121_iytg`, `1124_qjs4`, `1125_irkb`, `1127_brn6`, `1127_qcfy`, `1128_svdz`, `1128_y3sm`, `1128_pyt3`, `1128_p6rd`, `1129_6m5r`, `1129_2jvp`, `1129_cdua`, `1130_z779`, `1201_dqkt`
- **Achado de revisão de plano (6):** `1129_vx49`, `1129_sint`, `1129_sqt8`, `1129_eh85`, `1129_8bju`, `1129_xehp`

**As 7 que uma lib evitaria:**

- **Estado único do LangGraph:** `1120_rars`, `1128_yhqv`
- **Modelo reserva:** `1120_8wwx`, `1201_pjg7`
- **Saída com esquema:** `1129_dbns`, `1129_x4vm`
- **Retentativa com espera:** `1130_snhf`

**As 7 em que ajudaria:**

- **Estado único do LangGraph:** `1124_3pft`, `1130_emrm`, `1130_h78a`, `1201_8be7`
- **Nova tentativa quando a resposta vem vazia:** `1130_uxg9`
- **Limite de paralelos:** `1201_rggb`
- **Limite por tool:** `1130_9pvd`

**Como foi medido:** registros do Zion lidos da cópia local, diários `session-*.md` e tabelas `agent_job` e `conversation_message` de produção, só leitura e só contagens. Versões conferidas no contêiner `neo-research`: LangChain 1.5.2 e LangGraph 1.2.24. Haystack pela documentação: [FallbackChatGenerator](https://docs.haystack.deepset.ai/docs/fallbackchatgenerator), [JsonSchemaValidator](https://docs.haystack.deepset.ai/docs/jsonschemavalidator).
