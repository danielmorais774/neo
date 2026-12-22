"""O que de uma página lida vai para o GPT Researcher: o trecho RELEVANTE, não o começo.

docs/pesquisa-web-implementacao-plan.md, F4 (E2E d678d01f). A leitura cortava
os primeiros ``leitura_max_chars`` da página. Na documentação oficial, isso
pega o menu e a introdução:

- ``rabbitmq.com/docs/compare/kafka`` tem 53.710 caracteres; foram os primeiros
  12.000, e o relatório disse "trazem apenas a introdução, sem o detalhamento
  ponto a ponto";
- a página de design do Kafka (60.000 pelo Jina) abria com o menu inteiro do site;
- ``kafka.apache.org/43/`` é SÓ menu (3.232 caracteres) e entrava como fonte.

Aqui, em código:

- **linha de conteúdo** = texto corrido, com pelo menos 8 palavras. Menu,
  sumário e lista de links são linhas curtas e ficam de fora;
- **página só de navegação** (menos de ``leitura_min_palavras`` em linhas de
  conteúdo) não é fonte;
- **trecho relevante**: com a página maior que o limite, entram a primeira
  linha de conteúdo (o que a página é) e as linhas que mais casam com a
  subconsulta, na ordem original e com o título de cada uma, até o limite.

Puro, para ser testado sozinho.
"""

from __future__ import annotations

import math
import re
import unicodedata

_MIN_PALAVRAS_BLOCO = 8

#: Palavras que não dizem do que a subconsulta trata.
_VAZIAS = frozenset("""
    para pela pelo pelos pelas como quando qual quais onde entre sobre mais menos cada isso esse essa
    este esta com sem uma umas uns que porque tambem ainda muito pouco seus suas dele dela eles elas
    from with what when which where that this have your about into than then them they their there
    versus contra
""".split())


def _ascii(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()


def _termos(texto: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9][a-z0-9+#.-]*[a-z0-9+#]|[a-z0-9]", _ascii(texto))
            if len(t) >= 4 and t not in _VAZIAS]


def blocos(texto: str) -> list[str]:
    """As linhas não vazias: o extrator direto separa parágrafos com UMA quebra de
    linha (a comparação do RabbitMQ, 53 mil caracteres, seria um bloco só), e o
    Jina com linha em branco; por linha, os dois dão o mesmo."""
    return [ln.strip() for ln in (texto or "").splitlines() if ln.strip()]


def e_conteudo(linha: str) -> bool:
    """Texto corrido: 8+ palavras na linha. Menu, sumário e link solto têm 1 a 4."""
    return len(linha.split()) >= _MIN_PALAVRAS_BLOCO and not linha.lstrip().startswith("#")


def palavras_de_conteudo(texto: str) -> int:
    """Palavras em linhas de texto corrido (sem menu, sumário e listas de links)."""
    return sum(len(b.split()) for b in blocos(texto) if e_conteudo(b))


def trecho_relevante(texto: str, consulta: str, max_chars: int) -> str:
    """A página inteira se couber; senão, a 1ª linha de conteúdo e as mais relevantes,
    na ordem original, cada uma com o título Markdown que a precede."""
    texto = (texto or "").strip()
    if len(texto) <= max_chars:
        return texto
    todos = blocos(texto)
    conteudo = [(i, b) for i, b in enumerate(todos) if e_conteudo(b)]
    if not conteudo:
        return texto[:max_chars]
    termos = set(_termos(consulta))

    def nota(b: str) -> float:
        toks = _termos(b)
        acertos = sum(1 for t in toks if t in termos)
        # Densidade, não contagem: uma linha enorme não ganha só por ser grande.
        return acertos / math.sqrt(max(1, len(toks)))

    def titulo_de(i: int) -> int | None:
        j = i - 1
        while j >= 0 and not e_conteudo(todos[j]):
            if todos[j].lstrip().startswith("#"):
                return j
            j -= 1
        return None

    escolhidos: set[int] = set()
    usado = 0
    primeiro = conteudo[0][0]
    for i, b in [conteudo[0], *sorted(conteudo[1:], key=lambda ib: (-nota(ib[1]), ib[0]))]:
        t = titulo_de(i)
        extra = len(b) + 1 + (len(todos[t]) + 1 if t is not None and t not in escolhidos else 0)
        if usado + extra > max_chars:
            if i == primeiro:
                return b[:max_chars]
            continue
        escolhidos.add(i)
        if t is not None:
            escolhidos.add(t)
        usado += extra
    return "\n".join(todos[i] for i in sorted(escolhidos))
