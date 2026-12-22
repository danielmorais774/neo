"""Busca por item: o modelo escreve a lista, o código garante uma busca para cada item.

docs/busca-por-item-plan.md. Um pedido que se desdobra em N buscas virava uma consulta só
com tudo dentro (session-c3659794: 21 raças numa busca, zero fotos). Aqui:

- ``livro``: a lista e como cada item terminou. Dado puro, gravado no ``agent_job``.
- ``gerente``: roda um item por vez por tarefa, em paralelo, com prazo e escada de fontes.
- ``imagem``: o adaptador de foto (Wikidata/Commons → Openverse → busca de imagens).
- ``servico``: abre o job, espera no turno ou deixa em segundo plano, reata no reinício.
- ``recibo``: o que o usuário lê, escrito do livro e não pelo modelo.
- ``tools``: ``neo_buscar_por_item`` e o recibo escrito pelo código.
"""
