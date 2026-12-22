# F0 da composição como tool do cérebro: corpus, régua e linha de base

Fase F0 do [plano](composicao-como-tool-do-cerebro-plan.md). Medido em 30/11/2026, do container `neo-core` de produção (mesma rede da tool).

- Corpus: `tests/replay/composition/f0/corpus.json`. Ouro conferido à mão: rótulo, descrição e P31.
- Régua: `scripts/regua_composicao.py` (`descobrir`, `medir`, `instantaneo`).
- Retrato para os testes da F1: `tests/replay/composition/f0/wikimedia.json`, 333 KB (nome → candidatos, QID → fatos, página → imagem). Não depende do formato da requisição.
- Guarda: `tests/files/test_composition_f0_corpus.py`.

Para refazer: `docker exec -w /app neo-core python scripts/regua_composicao.py medir --gravar /tmp/http.json`. Depois, sem rede: `medir --repetir <gravação> --offline`.

## 1. Linha de base: o cérebro antigo

Pedidos reais de composição no Postgres (90 dias), com o PNG entregue conferido a olho. Tempo do pedido à resposta e chamadas de tool vêm de `conversation_message.msg_metadata.tool_trace`.

| Sessão | Pedido | Tools | Tempo | Entregue |
| --- | --- | ---: | ---: | --- |
| b3ccdf21 | bandeiras BR, AR, UY | 3 | 89,8 s | 3/3 certas |
| 10988735 | bandeiras BR, AR, UY (dois turnos) | 4 e 3 | 95,2 s e 81,1 s | 3/3 certas nas duas |
| d2df0281 | bandeiras FR, IT, DE | 3 | 10,9 s | 3/3 certas |
| 1617df09 | todos os países da América do Sul | 4 | 21,4 s | 12/12 certas |
| 3c59db9a | bandeiras JP, CA, SE | 3 | 10,4 s | 3/3 certas |
| 2905041a t1 | 4+ países aleatórios | 1 | 21,3 s | 5 bandeiras **desenhadas no PIL**: Brasil sem estrelas e sem faixa, Canadá com estrela no lugar da folha, África do Sul sem o verde |
| 2905041a t2 | "sem título, imagens prontas da internet" | 11 | 57,8 s | 5/5 certas (FlagCDN) |
| 2905041a t3–t5 | escudos dos clubes do Mundial 2025 | 4 + 14 + 28 | 233,6 s | 1/3 visível, anunciado como 3/3; a seleção já tinha perdido 3 dos 6 clubes |

**Leitura.**
- **Bandeiras:** o cérebro antigo já acerta quase sempre: 7 de 8 entregas certas, mediana de 3 tools e 39,6 s. O único erro foi desenhar a bandeira em vez de baixar.
- **Escudos:** falha em identidade, cobertura e honestidade.
- **Meta:** a tool precisa ganhar nos escudos sem ficar mais lenta nas bandeiras.

No t3 da 2905041a o cérebro respondeu "Não consegui recuperar o texto da conversa antiga" sobre o turno anterior da mesma conversa. Isso confirma a classe "referência recente vira busca aberta em memória", que o bloco de estado da F2 resolve lendo do banco.

## 2. Corpus

Sete categorias, 41 itens e duas seleções de lista. "Curto" é o que o usuário escreveu; "próprio" é o nome próprio que um cérebro cuidadoso mandaria.

| Categoria | Mídia | Itens | Origem |
| --- | --- | ---: | --- |
| bandeiras | P41 | 10 | b3ccdf21, d2df0281, 3c59db9a, 13820dab |
| seleções | logo | 5 | 5b166e92, 96f87923, b5b9087b |
| clubes | logo | 6 | 2905041a (Mundial 2025) |
| empresas | logo | 5 | prompt D do plano |
| linguagens | logo | 5 | sintético: Go, Java e Rust são ambíguos |
| animais | foto | 5 | sintético: "onça" é unidade de massa |
| pessoas | foto | 5 | sintético: apelidos |
| *seleção* América do Sul | — | 12 | 1617df09 |
| *seleção* Mundial 2025, cinco países | — | 6 | 2905041a |

As fotos de variantes do catálogo anexado não passam pelo Wikidata (é o caminho do anexo). Elas entram como fixture sintética nos testes da F2.

## 3. Resolução do nome

`wbsearchentities` em português, 7 candidatos. Seis braços:

| Categoria | Itens | curto top-1 | curto coerente | curto + P279 | próprio top-1 | próprio coerente | **próprio + P279** |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| bandeiras | 10 | 10 | 10 | 10 | 10 | 10 | 10 |
| seleções | 5 | 0 | 0 | 0 | 5 | 5 | 5 |
| clubes | 6 | 3 | 5 | 5 | 6 | 6 | 6 |
| empresas | 5 | 4 | 5 | 5 | 4 | 4 | 4 |
| linguagens | 5 | 1 | 4 | 5 | 1 | 4 | 5 |
| animais | 5 | 4 | 4 | 4 | 5 | 5 | 5 |
| pessoas | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| **total** | **41** | 27 | 33 | 34 | 36 | 39 | **40** |

- **Coerente:** fica o tipo (P31) que cobre mais itens entre os candidatos de cada um, e cada item pega o melhor candidato desse tipo. "+ P279" conta também a superclasse direta de cada P31. Foi o que pôs o Kotlin, cujo P31 é um subtipo de "linguagem de programação".
- **O erro que sobra** é "Natura &Co", que resolve para a holding (Q130331887). O nome próprio estava errado de propósito: o ouro é a marca de cosméticos.
- **Nome curto não serve.** "Japão" resolve para o país em todos os braços, e coerente também, porque os cinco países formam um tipo coerente. "Botafogo" vira outro clube (Botafogo Futebol Clube, Q2332493), e "onça" vira o guepardo. A tool tem de pedir o **nome próprio da entidade** (o título do artigo), e o servidor devolve a descrição de cada resolução para o cérebro conferir.
- **Para comparar:** o QID que o modelo escreve de memória acertou 3 de 10 no replay da 5b166e92.

## 4. Mídia

Cadeia medida: propriedade do Wikidata (P154 ou P94, P41, P18) → imagem principal do artigo (`pageimages`, ptwiki e depois enwiki, `pilicense=any`).

| Fonte | Itens com mídia |
| --- | ---: |
| Propriedade do Wikidata | 34 / 41 (seleções: 1/5) |
| Imagem do artigo (pt ou en) | 39 / 41 |
| Cadeia inteira | 41 / 41 |

Conferido a olho na folha de miniaturas: **39 de 41 certos** com o rank `preferred` respeitado. Os erros:

- **Rank.** Sem `preferred`, a França saiu com a bandeira medieval de flor-de-lis e o Itaú com o logo antigo. Mídia usa o rank mais alto. O tipo (P31) usa todos os valores, porque o `preferred` do Python é um subtipo e esconderia "linguagem de programação".
- **Java.** O único P154 do Java no Wikidata é o mascote Duke. É erro do próprio dado, e nenhuma regra de ordem pega.
- **Vale.** Sem P154, a imagem principal do artigo na ptwiki é a foto da sede. Nas empresas, a imagem do artigo costuma ser a sede (Petrobras, Embraer, Vale); o logo está na propriedade ou como arquivo **não livre** na enwiki.

Ordem proposta para logos, medida no corpus pelos nomes dos arquivos (enwiki não conferida a olho):
1. propriedade no rank mais alto;
2. imagem não livre da enwiki;
3. imagem não livre da ptwiki;
4. qualquer outra imagem, marcada "a conferir".

Resultado: 20 de 21 logos certos (sobra o Java) e um "a conferir" (Canadá, cujas imagens são livres nas duas wikis, e que está certo).

Formatos: o P154 do Fluminense é GIF. O `png.py` decodifica só PNG, JPEG e WEBP, e a miniatura do Commons mantém o GIF. A F1 precisa aceitar GIF ou pedir a miniatura em PNG.

## 5. Seleção de lista

Entidades ligadas pela página-fonte com o mesmo tipo do ouro (P31 presente em pelo menos metade dele):

| Seleção | Página | Ligadas | Mesmo tipo | Ouro achado | Com filtro estruturado |
| --- | --- | ---: | ---: | ---: | --- |
| Mundial 2025 | ptwiki | 469 | 35 | 6/6 | P17 ∈ cinco países → **6, exatos** |
| Mundial 2025 | enwiki | 707 | 41 | 6/6 | P17 ∈ cinco países → **6, exatos** |
| América do Sul | ptwiki | 1042 | 62 | 12/12 | P30 = Q18 → 13 (+ Império do Brasil) |
| América do Sul | enwiki | 1566 | 37 | 12/12 | P30 = Q18 → 16 (+ quatro estados históricos) |

- **Cobertura:** 100% nos quatro casos. Isso pega o defeito do incidente original, em que a lista perdeu 3 de 6 clubes.
- **Precisão:** só presta com um filtro estruturado (país, continente). Sem filtro, "possivelmente faltando" listaria 25 a 50 entidades de sobra.
- **Para a F1:** a tool recebe o filtro como relação resolvida em código (país, continente) e só avisa quando o filtro existe. Os estados históricos sugerem descartar entidades com data de dissolução (P576); isso não foi medido.

## 6. Rede

| Medida | Resultado |
| --- | --- |
| 429 na régua (sequencial, pausa de 0,5 s) | 37 de 192 requisições |
| Erros do MediaWiki com **HTTP 200** | `ratelimited`, `cirrussearch-too-busy-error`. Gravados como resposta, viram "busca sem resultado" |
| Entidade inteira (`wbgetentities`), 10 países | 10,15 MB em 4,4 s |
| SPARQL só com o que a tool usa, 10 países | **0,047 MB em 0,9 s** |
| Caminho busca → SPARQL → página → miniaturas, 5 seleções (3×) | 2,0 s / 2,3 s / 16,0 s (SPARQL lento numa) |
| O mesmo, 5 bandeiras logo depois (3×) | 35,6 s / 46,0 s / 55,7 s (429 na busca) |
| Busca **dentro** do SPARQL (`mwapi EntitySearch`), uma requisição, 5 seleções | 0,03 s a 4,3 s, top-1 certo |
| O mesmo, 5 bandeiras | 6,2 s a 43,3 s, top-1 certo |

Pegadinhas para a F1:
- O SPARQL devolve a mídia como URL `Special:FilePath` já codificada. Codificar de novo devolve HTML no lugar da imagem.
- Cache indexado pela requisição em lote quebra quando muda a ordem de carregamento (aconteceu na régua). O cache precisa ser por entidade.

## 7. O que a F0 muda na F1

1. **Entrada da tool:** nome próprio da entidade, não o nome curto. O resultado de `propor` traz rótulo e descrição de cada resolução.
2. **Resolução:** candidatos reais + coerência de tipo com superclasse direta (40/41). Ambíguo, ou lista com menos de 3 itens, devolve os candidatos ao cérebro.
3. **Transporte:** uma consulta SPARQL com busca `mwapi` e fatos. Recurso: `wbsearchentities` + SPARQL de fatos. Prazo por etapa no `neo.toml`. Erros com HTTP 200 e `Retry-After` tratados.
4. **Cache no Postgres** por nome e por entidade, com validade no `neo.toml`. Cache em memória não serve: o `--reload` reinicia o processo a cada arquivo salvo.
5. **Mídia:** rank mais alto, a ordem de logos do §4, GIF aceito, `Special:FilePath` decodificado, miniatura até `thumbnail_width`.
6. **Seleção de lista:** ligações da página + mesmo tipo + filtro estruturado, só como aviso.
7. **Conferência visual (`file_olhar`)** dos itens "a conferir". Na F1, medir se ela pega o Duke do Java, que nenhuma regra de fonte pega.

## 8. Régua para a F5

| Caso | Cérebro antigo | Meta da tool |
| --- | --- | --- |
| Bandeiras, 3 a 5 itens | 7/8 certas, mediana 3 tools e 39,6 s | 100% certas, ≤ 2 tools, mediana menor, sem cache e com cache |
| Escudos ou emblemas, 5 a 6 itens | 1/3 visível anunciado 3/3, 46 tools, 233,6 s | 100% ou parcial honesto, ≤ 3 tools, ≤ 60 s sem cache |

## 9. Decisão pendente

**D4. User-Agent com contato.** A política da Wikimedia pede um User-Agent com contato (e-mail ou URL). A régua usou um genérico e levou 429 em rajada. Proposta: campo no `.env` (é dado pessoal, não número de comportamento), vazio por padrão, preenchido por você. Não pus contato nenhum.
