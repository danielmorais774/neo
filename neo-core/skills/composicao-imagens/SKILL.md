---
name: composicao-imagens
description: >
  Uma imagem com 2+ itens identificáveis (bandeiras, brasões, logos, fotos) lado a
  lado ou em grade, cada um conferido, ou as fotos da conversa numa colagem. Não é
  para imagem única.
# 1 keyword autocarrega a skill e ela gruda por 5 turnos: nada de "logo" (advérbio)
# nem "imagem" sozinha. "logos" (plural) é sempre a marca. "numa fila so" é layout: sem ela,
# o "fila" da skill playlists vencia o pedido de logos numa fila (session-7ec3a2d8). Ver docs/composicao-como-tool-do-cerebro-plan.md §4.3.
keywords: [lado a lado, emblemas, escudos, bandeiras, logotipos, logos, logomarcas, numa fila so, uma fila so, grade de imagens, montagem de imagens, colagem de imagens, mosaico de imagens, brasoes]
# Dois símbolos no SINGULAR na mesma mensagem ("o brasão de Portugal e abaixo a bandeira",
# caso 89ff536d): nenhuma keyword casava e o Neo desenhou um brasão inventado. Medido em
# 02/12 nas 88 mensagens reais com emblema: casa só essa; "logo" (advérbio) fica de fora.
padroes:
  - '(?<!\w)(?:bandeira|brasao|brasoes|escudo|emblema|logotipo|logomarca|flamula)s?(?!\w).*?(?<!\w)(?:bandeira|brasao|brasoes|escudo|emblema|logotipo|logomarca|flamula)s?(?!\w)'
# "Monta uma imagem com todas elas" (caso 3cd719f8): as fotos já estão na conversa. Exige imagem
# ou foto na mesma frase que a colagem, ou "numa imagem só"; "grid" sozinho é CSS.
  - '(?<!\w)(?:colagem|mosaico|montagem)(?!\w).{0,60}(?<!\w)(?:fotos?|imagens|imagem|elas|eles|todas|todos)(?!\w)'
  - '(?<!\w)(?:uma|numa|em uma|na mesma) (?:unica |so )?(?:imagem|foto)(?: so| unica)? (?:com|de) (?:todas|todos|elas|eles|essas|esses|estas|estes)(?: elas| eles| essas| esses| estas| estes| as| os)?(?: \d+)?(?: fotos| imagens)?(?=\s*(?:$|[,.;!?]))'
  - '(?<!\w)(?:junta|juntar|junte|une|unir|coloca|colocar|poe|bota)(?!\w).{0,60}(?<!\w)(?:numa|em uma|na mesma) (?:unica |so )?(?:imagem|foto)(?!\w)'
kind: tool_backed
register: oficina
tools: [composicao_fotos, composicao_propor, composicao_ajustar, composicao_montar, web_search, web_fetch]
requires: [composicao]
enabled: true
version: 1
---

# Composição de imagens

## Quando usar
Uma imagem só com dois ou mais itens identificáveis: bandeiras, brasões, escudos, emblemas,
logos, fotos de pessoas, animais ou coisas com página no Wikidata. Um acima do outro é
`colunas=1`. Não é para imagem única, arte livre, gráfico, editar foto ou reapresentar um
arquivo que já existe.

## Fotos que já estão na conversa
"Monta uma imagem com todas elas", "faz uma colagem com essas fotos": é `composicao_fotos`, e só
ela. Uma chamada monta, confere e publica.
- As fotos da busca por item: `ultima_busca=true`. Não copie ids. Só algumas: `so=[nomes]`.
- Outras (anexo dele, imagem que você gerou): `arquivos=[{file_id, nome}]`.
- O padrão é mosaico, com cada foto inteira em célula de tamanho variável e o nome embaixo. "Grade
  certinha", "tudo do mesmo tamanho" é `disposicao='grade'`; sem nomes, `sem_rotulos=true`.
- Não busque as fotos de novo, não leve ao sandbox e não desenhe com PIL.
- Mudar depois ("tira o pug", "fundo preto"): `composicao_ajustar` e `composicao_montar`.

Daqui para baixo é o outro caso: itens que ainda precisam ser achados.

Nome, legenda ou rótulo em cada imagem ("põe o nome de cada uma", "ao lado direito"):
`rotulos=[{item, texto}]` com o texto que ele quer ("Brasão", "Bandeira"), e
`rotulos_posicao='direita'` ou `'abaixo'` (padrão). Isso NÃO é o `titulo`: o título é uma
linha só, em cima da imagem inteira. Numa composição que já existe, é `composicao_ajustar`
com `rotulos` (e `sem_rotulos=true` para tirar).

## Como fazer
1. Converta o pedido em NOMES PRÓPRIOS, como o título do artigo da Wikipédia (português ou
   inglês): "seleções de Japão e Brasil" → "Seleção Japonesa de Futebol", "Seleção Brasileira
   de Futebol".
2. Escolha a `midia`: `bandeira`; `brasao` para brasão de armas de país, estado ou cidade;
   `logo` para marca de empresa e escudo de clube ou seleção; `foto` para o resto. Tipos
   diferentes na mesma imagem (o brasão E a bandeira de Portugal): `foto` com o título do
   artigo de cada símbolo ("Brasão de armas de Portugal", "Bandeira de Portugal").
3. `composicao_propor(itens, midia, lista, ...)`. `lista`:
   - `nomeada`: ele escreveu cada item (o servidor confere nas mensagens dele);
   - `conjunto`: ele pediu todos (ou os N) de um grupo e a lista é sua. Mande `filtro` com o
     nome próprio do grupo e do que o restringe ("América do Sul"; "Copa do Mundo de Clubes da
     FIFA de 2025", "Brasil"). O servidor confere pelo artigo do grupo; `lista_fonte` só se você
     já tem a URL. Quem vier em `possivelmente_faltando` e for do grupo entra com
     `composicao_ajustar(adicionar)` antes de montar;
   - `livre`: ele deixou a escolha com você.

   `aguardar_aprovacao=true` só se ele pediu para ver ou aprovar a lista antes;
   `aceitar_parcial=true` só se ele autorizou entregar com falta.
4. Leia o resultado e siga o campo `proximo`:
   - `pendentes`: mostre cada um com a descrição dos candidatos e pergunte; depois
     `composicao_ajustar(escolher=[{nome, qid}])` ou `remover`.
   - aguardando aprovação: mostre a lista (rótulo e descrição de cada item) e pare. No turno
     seguinte, aprovação ("pode", "sim, monta") → `composicao_montar`; mudança → `composicao_ajustar`.
   - senão: `composicao_montar` no mesmo turno.
5. O servidor confere a sua resposta pelo `texto_do_estado` e anexa a contagem, os faltantes, a
   conferência da lista e a imagem que você não disser. Se faltou item e nada foi publicado,
   diga quais e pergunte se ele aceita a versão parcial (`composicao_montar(aceitar_parcial=true)`)
   ou quer tentar de novo (`tentar_faltantes=true`).
6. Largura e altura só com o número que ele disse; sem isso, omita e o código calcula.

## Mudanças depois
"Faz igual com fundo preto", "tira o X", "põe o Y", "é o outro" → `composicao_ajustar` (o bloco
"Composição desta conversa" diz qual é a vigente) e depois `composicao_montar`.

## Não faça
- Não baixe imagens nem desenhe com neo_bash/PIL: identidade e cobertura só valem pelas tools.
- Não diga que a imagem está completa se o `texto_do_estado` não disser.
- Falha com `precisa_do_usuario=false` é da ferramenta: explique ou tente de novo, sem pedir ao
  usuário detalhes que ele já deu.
