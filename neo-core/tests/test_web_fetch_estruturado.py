"""`web_fetch` lê o corpo da matéria do JSON da página quando o extrator de texto falha.

Medido da VPS em 21/11 (docs/noticias-plan.md §1.1): o JOTA monta a matéria por
JavaScript, o trafilatura achava 38 palavras e o ``__NEXT_DATA__`` tinha as 1.129.
A Gazeta declara ``wordCount`` 535 e o trafilatura já extraía 535: essa não pode mudar.

Todo HTML aqui é sintético.
"""

from __future__ import annotations

import json

import pytest

from modules.web_search import fetch as fetch_mod
from modules.web_search.fetch import FetchedPage, FetchError, _corpo_estruturado, fetch_readable

_URL = "https://jornal.example/politica/materia-sobre-o-supremo"


def _palavras(n: int, base: str = "palavra") -> str:
    return " ".join(f"{base}{i}" for i in range(n))


def _ld(corpo: str, word_count: int | None = None, tipo="NewsArticle") -> str:
    dado = {"@context": "https://schema.org", "@type": tipo, "headline": "x", "articleBody": corpo}
    if word_count is not None:
        dado["wordCount"] = word_count
    return f'<script type="application/ld+json">{json.dumps(dado)}</script>'


def _next(conteudo: str) -> str:
    dado = {"props": {"pageProps": {"post": {"title": "t", "content": conteudo}}}}
    return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(dado)}</script>'


# ── a função pura ──────────────────────────────────────────────────────────


def test_articlebody_do_json_ld():
    corpo, declaradas = _corpo_estruturado(
        "<html><head>" + _ld(_palavras(400), 400) + "</head></html>", "Título qualquer"
    )
    assert len(corpo.split()) == 400
    assert declaradas == 400


def test_json_ld_em_graph_e_tipo_em_lista():
    dado = {"@graph": [{"@type": "WebPage"}, {"@type": ["NewsArticle"], "articleBody": _palavras(300)}]}
    html = f'<script type="application/ld+json">{json.dumps(dado)}</script>'
    corpo, declaradas = _corpo_estruturado(html, "")
    assert len(corpo.split()) == 300
    assert declaradas == 300


def test_next_data_precisa_casar_com_o_titulo():
    materia = "<p>Mendonça abre mão do sigilo.</p><p>" + _palavras(500) + "</p><p>Fachin concorda.</p>"
    html = "<html>" + _next(materia) + "</html>"

    corpo, _ = _corpo_estruturado(html, "Mendonça abre mão do sigilo e Fachin concorda")
    assert len(corpo.split()) > 500
    assert "<p>" not in corpo

    # Sem palavra do título: é outro texto grande do estado da página (rodapé, termos).
    vazio, _ = _corpo_estruturado(html, "Previsão do tempo para amanhã")
    assert vazio == ""


def test_html_sem_json_ou_json_quebrado_devolve_vazio():
    assert _corpo_estruturado("<html><p>oi</p></html>", "x") == ("", None)
    quebrado = '<script type="application/ld+json">{nao é json</script>'
    assert _corpo_estruturado(quebrado, "x") == ("", None)


# ── dentro do fetch_readable ───────────────────────────────────────────────


class _Resp:
    def __init__(self, body: bytes):
        self.status_code = 200
        self.content = body
        self.encoding = "utf-8"
        self.headers = {"content-type": "text/html; charset=utf-8"}


def _cliente(body: bytes):
    class _Cliente:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url):
            return _Resp(body)

    return _Cliente


async def _nao_privado(host):
    return False


def _servir(monkeypatch, html: str, *, ligado: bool = True):
    monkeypatch.setattr(fetch_mod.httpx, "AsyncClient", _cliente(html.encode()))
    monkeypatch.setattr(fetch_mod, "_host_is_private", _nao_privado)
    monkeypatch.setattr(fetch_mod, "_estruturado_ligado", lambda: ligado)
    monkeypatch.setattr(fetch_mod, "_estruturado_min", lambda: 150)


_PAGINA_JS = (
    "<html><head><title>Matéria</title>" + _ld(_palavras(400), 400)
    + "</head><body><p>Carregando a matéria.</p></body></html>"
)


@pytest.mark.asyncio
async def test_pagina_montada_por_js_passa_a_ter_o_corpo(monkeypatch):
    _servir(monkeypatch, _PAGINA_JS)

    page = await fetch_readable(_URL, max_chars=60_000)

    assert isinstance(page, FetchedPage)
    assert len(page.text.split()) == 400
    assert page.palavras_declaradas == 400


#: O caso do JOTA: o texto só existe no estado do Next.js. (Com o articleBody do
#: JSON-LD o próprio trafilatura já se vira: medido ao escrever estes testes.)
_PAGINA_NEXT = (
    "<html><head><title>Mendonça abre mão do sigilo e Fachin concorda</title></head><body>"
    "<p>Carregando.</p>"
    + _next("<p>Mendonça abre mão do sigilo; Fachin concorda.</p><p>" + _palavras(500) + "</p>")
    + "</body></html>"
)


@pytest.mark.asyncio
async def test_corpo_so_no_next_data(monkeypatch):
    _servir(monkeypatch, _PAGINA_NEXT)

    page = await fetch_readable(_URL, max_chars=60_000)

    assert isinstance(page, FetchedPage)
    assert len(page.text.split()) > 500


@pytest.mark.asyncio
async def test_resumo_curto_no_html_e_materia_no_next_data(monkeypatch):
    """O JOTA real: o trafilatura acha a linha fina (38 palavras, ~230 caracteres,
    acima do piso de 200) e a matéria está no __NEXT_DATA__."""
    linha_fina = (
        "Documento diz que não houve interação direta entre Mendonça e Vorcaro, mas traz "
        "trinta páginas de menções ao ministro, segundo a investigação da Polícia Federal "
        "enviada ao Supremo nesta semana pelo relator do caso no tribunal."
    )
    pagina = _PAGINA_NEXT.replace("<p>Carregando.</p>", f"<article><p>{linha_fina}</p></article>")
    _servir(monkeypatch, pagina, ligado=False)
    antes = await fetch_readable(_URL, max_chars=60_000)
    assert isinstance(antes, FetchedPage) and len(antes.text.split()) < 150

    _servir(monkeypatch, pagina)
    depois = await fetch_readable(_URL, max_chars=60_000)
    assert isinstance(depois, FetchedPage)
    assert len(depois.text.split()) > 500


@pytest.mark.asyncio
async def test_desligado_e_como_era_antes(monkeypatch):
    _servir(monkeypatch, _PAGINA_NEXT, ligado=False)

    page = await fetch_readable(_URL, max_chars=60_000)

    assert isinstance(page, FetchError)
    assert page.error == "js_required"


@pytest.mark.asyncio
async def test_pagina_que_ja_funcionava_sai_igual(monkeypatch):
    texto = "Texto da matéria que o extrator já acha inteiro. " * 60
    sem_json = f"<html><body><article><p>{texto}</p></article></body></html>"
    _servir(monkeypatch, sem_json, ligado=False)
    antes = await fetch_readable(_URL, max_chars=60_000)

    # Mesmo texto, agora com um articleBody do MESMO tamanho declarado (a Gazeta).
    n = len(texto.split())
    com_json = sem_json.replace("<html>", "<html><head>" + _ld(texto, n) + "</head>")
    _servir(monkeypatch, com_json, ligado=True)
    depois = await fetch_readable(_URL, max_chars=60_000)

    assert isinstance(antes, FetchedPage) and isinstance(depois, FetchedPage)
    assert depois.text == antes.text
    assert depois.palavras_declaradas == n


@pytest.mark.asyncio
async def test_corpo_abaixo_do_minimo_nao_substitui(monkeypatch):
    _servir(monkeypatch, _PAGINA_NEXT)
    monkeypatch.setattr(fetch_mod, "_estruturado_min", lambda: 1000)

    page = await fetch_readable(_URL, max_chars=60_000)

    assert isinstance(page, FetchError)
    assert page.error == "js_required"
