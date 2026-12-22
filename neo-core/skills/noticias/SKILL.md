---
name: noticias
description: 'Resumo de notícias (tecnologia, IA, política) com áudio, guardado por categoria; resumos antigos; fontes de notícia. Use quando falarem de notícias, manchetes ou resumo do dia.'
instead: 'web_search não traz o resumo guardado nem o áudio.'
keywords: [noticias, notícias, noticia, notícia, manchetes, resumo das noticias, resumo das notícias, resumo do dia, o que saiu, jornal, fontes de noticia, fontes de notícia]
kind: tool_backed
group: cadastros
discovery: keyword
tools: [noticias_resumo, player_noticias]
datasets:
  - slug: fontes_noticias
    titulo: Fontes de notícias
    descricao: Sites que o Neo lê para montar o resumo de notícias
    campos:
      - {name: nome, type: texto, label: Nome, required: true, max: 120}
      - {name: categoria, type: opcao, label: Categoria, required: true, options: [tecnologia, ia, politica]}
      - {name: url, type: texto, label: URL, required: true, max: 500}
      - {name: feed_url, type: texto, label: Feed (RSS/Atom, hn:api ou Google News), max: 500}
      - {name: idioma, type: opcao, label: Idioma, options: [pt, en]}
      - {name: tipo_fonte, type: texto, label: Tipo de fonte, max: 120}
      - {name: acesso, type: opcao, label: Acesso, options: [gratuito, freemium, assinatura]}
      - {name: foco, type: texto_longo, label: Foco}
      - {name: dica_uso, type: texto_longo, label: Dica de uso}
      - {name: linha_editorial, type: opcao, label: Linha editorial, options: [esquerda, centro-esquerda, centro, centro-direita, direita, institucional]}
      - {name: intervalo_horas, type: inteiro, label: Ler de quantas em quantas horas}
      - {name: ativa, type: booleano, label: Ativa}
      - {name: acesso_via, type: opcao, label: Via de acesso (auto = o Neo decide), options: [auto, direto, jina, wayback, archive, so_manchete]}
      - {name: acesso_aprendido, type: texto, label: Via aprendida (escrito pelo Neo), max: 200}
      - {name: ultima_analise, type: data_hora, label: Última análise}
      - {name: ultima_falha, type: texto, label: Última falha, max: 300}
  - slug: resumos_noticias
    titulo: Resumos de notícias
    descricao: Cada resumo gerado, por categoria, com o áudio
    campos:
      - {name: gerado_em, type: data_hora, label: Gerado em, required: true}
      - {name: execucao, type: texto, label: Execução (id do job), max: 64}
      - {name: categoria, type: opcao, label: Categoria, required: true, options: [tecnologia, ia, politica, edicao]}
      - {name: origem, type: opcao, label: Origem, options: [agenda, pedido]}
      - {name: resumo, type: texto_longo, label: Resumo}
      - {name: roteiro_falado, type: texto_longo, label: O que o áudio fala}
      - {name: audio, type: arquivo, label: Áudio}
      - {name: audio_segundos, type: inteiro, label: Duração do áudio (s)}
      - {name: audio_fiel, type: booleano, label: Áudio conferido}
      - {name: fontes_lidas, type: inteiro, label: Fontes lidas}
      - {name: fontes_falharam, type: texto_longo, label: Fontes que falharam}
      - {name: itens, type: json, label: Itens (fonte, título, link, via)}
      - {name: faixas, type: json, label: Faixas do áudio (uma por notícia)}
enabled: true
version: 3
---

# Notícias

## Como fazer
- "Me fala o resumo das notícias", "e de tecnologia?", "quero as de política":
  `noticias_resumo(categorias=[...])` (omita `categorias` para todas). Ela devolve o resumo
  GUARDADO (a regra das 6h gera um todo dia) e o áudio aparece sozinho como cartão.
  Mostre o `resumo` como veio, sem reescrever nem encurtar.
- "Atualiza", "tem coisa nova?", "quero as notícias de agora": `noticias_resumo(atualizar=true)`.
  Isso abre a geração (1 a 2 minutos): avise em uma frase e encerre — o resumo chega sozinho.

## Player no notch (só quando `player_noticias` estiver nas suas tools)
- "Me conta/fala o resumo": `noticias_resumo` e, se ele devolveu o GUARDADO, também
  `player_noticias(acao="tocar")` no mesmo turno (com as mesmas `categorias`, se houver).
- "Fala pra mim", "lê pra mim", "quero ouvir", "toca o áudio": é OUVIR o resumo —
  `player_noticias(acao="tocar")`. Não é configurar voz: nada de `voice_*`/`config_*`.
- "Pausa", "continua", "pula", "volta": `pausar`, `continuar`, `proxima`, `anterior`.
- "Repete essa": `anterior` (volta ao início da faixa atual).
- "Repete a do STF": se você ainda não tem a lista, `player_noticias(acao="estado")`; escolha
  pelo título e chame `player_noticias(acao="faixa", faixa=N)`.
- "Só política": `player_noticias(acao="categoria", categorias=["politica"])`. O player já pula
  o que ele ouviu e, se a notícia atual for de política, segue nela — não precisa ajustar nada.
- "Do começo", "repete tudo": `player_noticias(acao="tocar", incluir_ouvidas=true)`, sem categorias.
- `categorias` só quando ELE citar a categoria na mensagem atual; "me conta o resumo de novo" depois
  de "só política" é o resumo INTEIRO.
- "Essa você já falou": `proxima` (ela fica marcada como ouvida). Não volte para faixa ✓.
- O player é uma FILA. "Repete a do STF" / "volta na de X": `faixa=N` — toca agora e, quando acabar,
  a fila continua de onde parou (não precisa reorganizar nada).
- "Depois dessa, toca a de X" / "deixa a de Y por último": `enfileirar` com `faixas=[N]` e
  `onde="proxima"` ou `"fim"`. "Não quero a de Z": `tirar` com `faixas=[N]`.
- Uma chamada de `tocar`/`categoria` por pedido: o resultado já diz se recomeçou.
- Resultado `sem_player`: diga que o player abre no app do Mac e que o áudio está no cartão.
- Nunca diga que tocou/pausou/pulou sem chamar a tool.
- NÃO leia os sites você mesmo com `web_fetch` para montar resumo: quem lê é o job do servidor.
- NUNCA escreva o resumo a partir de conversas antigas ou anotações (`conversation_recall`, `wm_read`):
  o texto vem SÓ do `noticias_resumo`, que cola o guardado como foi gerado.
- Resumo antigo ("o que saiu ontem sobre o STF?"): `data_list(dataset="resumos_noticias", busca="STF")`.
- Mexer numa fonte (desativar, mudar intervalo, forçar via): `data_update(dataset="fontes_noticias", ...)`.
  `acesso_via = auto` deixa o Neo escolher. Só troque se o Daniel pedir.
- Item marcado "só manchete" no resumo: diga isso. Não complete o que não foi lido.
