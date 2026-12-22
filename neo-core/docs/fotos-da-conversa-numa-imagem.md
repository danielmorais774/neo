# As fotos da conversa numa imagem só

Publicado em 02/12/2026. Origem: session-3cd719f8, 2º turno ("monta uma imagem com todas elas").

## O que aconteceu

O 1º turno entregou 20 fotos por `neo_buscar_por_item`. O 2º levou 212 s e 23 rodadas e entregou uma colagem com 6 das 20, mais as 20 fotos soltas de novo.

Pelo diário:

1. **O modelo tinha os 20 ids** (no histórico e no caderno), mas `file_stage` aceitava um arquivo por chamada e ele faz uma chamada por rodada. Parou no sexto e montou com o que havia.
2. No meio, tentou dois atalhos: `curl` para um endereço inventado do neo-core, e a busca inteira outra vez. A busca é pela entidade, então 19 das 20 fotos voltaram iguais byte a byte, com ids novos.
3. O recibo da busca exige os marcadores dela na resposta, e as fotos que eram só material saíram soltas embaixo da colagem.
4. A skill `composicao-imagens` não acordou, e as tools dela só recebiam nomes para achar no Wikidata, nunca um arquivo que já existe.
5. O bloco ARQUIVOS DESTA CONVERSA mostrava 8 das 20 e dizia que tinham sido "geradas no sandbox".

## O que mudou

| Peça | Onde | O quê |
|---|---|---|
| `composicao_fotos` | `core/composition/tools.py` | Monta, confere e publica numa chamada. `ultima_busca=true` pega a lista do livro da busca (o modelo não copia id), `so=[nomes]` filtra, `arquivos=[{file_id, nome}]` aceita anexos e imagens geradas |
| Mosaico | `core/composition/png.py` | Linhas de altura variável; cada célula tem a proporção da foto, nada é cortado e a última linha fecha a largura. `disposicao='grade'` volta às células iguais |
| `file_stage(file_ids=[…])` | `core/files/` | Todos os arquivos numa ida ao sandbox; o que falta é dito pelo id |
| Lista repetida | `core/lote/servico.py` (`ja_entregue`) | Se a conversa já recebeu todos os itens pedidos, devolve os mesmos arquivos, sem buscar e sem repor as fotos na resposta |
| Matéria-prima | `core/entrega/turno.py` | Foto usada numa composição, ou levada ao sandbox antes de um `file_save`, não volta solta. Zip não conta: é embalagem |
| Registro de arquivos | `core/files/ledger.py` | As fotos de uma busca viram uma entrada só, com todos os ids |
| Skill | `skills/composicao-imagens/SKILL.md` | `padroes:` para "colagem com essas fotos", "junta numa imagem só", "uma imagem com todas elas" |

Regras que valem a pena lembrar:

- **Nunca sai com menos calado.** Nome que não está na busca, id errado ou arquivo que não abre recusa a montagem inteira e diz qual.
- **"Todas elas" é a soma** dos lotes do mesmo turno (lista dividida pelo teto) e da retomada do que faltou. Lista nova que só repete um nome é outra lista.
- Os números ficam em `[composicao]` no `neo.toml`: `arquivos_max`, `arquivo_max_bytes`, `arquivo_max_pixels`, `arquivo_lado_max`, `mosaico_largura`, `max_png_bytes`.

## Limites

- A saída é PNG: 20 fotos a 1800 px dão cerca de 7 MB.
- "Quero as fotos E uma colagem" no mesmo turno depende de o modelo escrever os marcadores das fotos; o resultado da tool diz isso a ele.
- HEIC não abre.

Testes: `tests/files/test_composicao_fotos.py`, `tests/files/test_stage_varios.py` e o fim de `tests/lote/test_servico.py`.
