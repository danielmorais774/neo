"""Coleta de manchetes (docs/noticias-plan.md §8). Feeds sintéticos, sem rede."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.noticias import coleta
from core.noticias.coleta import Manchete, deduplicar, parse_feed

AGORA = datetime(2026, 11, 22, 9, 0, tzinfo=timezone.utc)
ONTEM = AGORA - timedelta(hours=24)

FONTE = {"id": "f1", "nome": "Canaltech", "categoria": "tecnologia", "linha_editorial": "",
         "url": "https://canaltech.com.br", "feed_url": "https://canaltech.com.br/rss/"}

RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Nova placa &amp; chip</title><link>https://canaltech.com.br/hardware/nova-placa/</link>
<pubDate>Sat, 22 Nov 2026 08:00:00 GMT</pubDate><description><![CDATA[<p>Resumo <b>curto</b></p>]]></description></item>
<item><title>Velha</title><link>https://canaltech.com.br/x/velha/</link><pubDate>Mon, 10 Nov 2026 08:00:00 GMT</pubDate></item>
<item><title>Mais nova</title><link>https://canaltech.com.br/y/mais-nova/</link><pubDate>Sat, 22 Nov 2026 08:30:00 -0300</pubDate></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Post do Verge</title><link rel="alternate" href="https://www.theverge.com/a/1"/>
<published>2026-11-22T07:00:00Z</published><summary>Sum</summary></entry></feed>"""

GOOGLE = b"""<?xml version="1.0"?><rss><channel>
<item><title>Link do WhatsApp com mensagem pronta - Tecnoblog</title><link>https://news.google.com/rss/articles/abc</link>
<pubDate>Sat, 22 Nov 2026 06:00:00 GMT</pubDate></item></channel></rss>"""


def _servir_feed(monkeypatch, corpo: bytes):
    async def _baixar(url):
        return corpo

    monkeypatch.setattr(coleta, "_baixar_feed", _baixar)


def test_rss_titulo_link_data_e_resumo_limpo():
    ms = parse_feed(RSS, FONTE)
    assert [m.titulo for m in ms] == ["Nova placa & chip", "Velha", "Mais nova"]
    assert ms[0].resumo_feed == "Resumo curto"
    assert ms[0].publicado_em == datetime(2026, 11, 22, 8, 0, tzinfo=timezone.utc)
    assert ms[2].publicado_em == datetime(2026, 11, 22, 11, 30, tzinfo=timezone.utc)


def test_atom():
    ms = parse_feed(ATOM, {**FONTE, "nome": "The Verge"})
    assert len(ms) == 1 and ms[0].url == "https://www.theverge.com/a/1"
    assert ms[0].publicado_em.hour == 7


def test_google_news_tira_o_nome_do_site():
    ms = parse_feed(GOOGLE, {**FONTE, "feed_url": "https://news.google.com/rss/search?q=site:tecnoblog.net"})
    assert ms[0].titulo == "Link do WhatsApp com mensagem pronta"


@pytest.mark.asyncio
async def test_coleta_filtra_data_ordena_e_corta(monkeypatch):
    _servir_feed(monkeypatch, RSS)
    ms, erro = await coleta.coletar_fonte(FONTE, desde=ONTEM, limite=1)
    assert erro is None
    assert [m.titulo for m in ms] == ["Mais nova"]


@pytest.mark.asyncio
async def test_feed_geral_filtrado_pela_secao_da_fonte(monkeypatch):
    feed = b"""<rss><channel>
    <item><title>Politica 1</title><link>https://valor.globo.com/politica/noticia/2026/11/22/a.ghtml</link><pubDate>Sat, 22 Nov 2026 08:00:00 GMT</pubDate></item>
    <item><title>Financas 1</title><link>https://valor.globo.com/financas/noticia/2026/11/22/b.ghtml</link><pubDate>Sat, 22 Nov 2026 08:00:00 GMT</pubDate></item>
    </channel></rss>"""
    _servir_feed(monkeypatch, feed)
    fonte = {**FONTE, "nome": "Valor", "url": "https://valor.globo.com/politica",
             "feed_url": "https://valor.globo.com/rss/valor"}
    ms, _ = await coleta.coletar_fonte(fonte, desde=ONTEM, limite=8)
    assert [m.titulo for m in ms] == ["Politica 1"]


@pytest.mark.asyncio
async def test_hn_so_acima_dos_pontos(monkeypatch):
    class _R:
        def __init__(self, dado):
            self._d = dado

        def json(self):
            return self._d

    itens = {
        "https://hacker-news.firebaseio.com/v0/topstories.json": [1, 2],
        "https://hacker-news.firebaseio.com/v0/item/1.json": {
            "id": 1, "type": "story", "score": 50, "title": "Pouco", "url": "https://a", "time": int(AGORA.timestamp())},
        "https://hacker-news.firebaseio.com/v0/item/2.json": {
            "id": 2, "type": "story", "score": 150, "title": "Muito", "time": int(AGORA.timestamp())},
    }

    class _Cliente:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url):
            return _R(itens[url])

    monkeypatch.setattr(coleta.httpx, "AsyncClient", _Cliente)
    ms, erro = await coleta.coletar_fonte({**FONTE, "feed_url": "hn:api"}, desde=ONTEM, limite=8)
    assert erro is None
    assert [m.titulo for m in ms] == ["Muito"]
    assert ms[0].url == "https://news.ycombinator.com/item?id=2"


@pytest.mark.asyncio
async def test_sem_feed_cai_nos_links_da_pagina(monkeypatch):
    class _Pagina:
        links = [
            "https://www.cnnbrasil.com.br/economia/macroeconomia/governo-anuncia-plano-de-ia-para-2027/",
            "https://www.cnnbrasil.com.br/sobre/",
            "https://outro.site/2026/11/x",
            "https://www.cnnbrasil.com.br/tecnologia/2026/11/chip-novo",
        ]

    async def _fetch(url, max_chars=2000):
        return _Pagina()

    monkeypatch.setattr(coleta, "fetch_readable", _fetch)
    fonte = {**FONTE, "nome": "CNN", "url": "https://www.cnnbrasil.com.br/tudo-sobre/inteligencia-artificial", "feed_url": ""}
    ms, erro = await coleta.coletar_fonte(fonte, desde=ONTEM, limite=8)
    assert erro is None
    assert [m.url for m in ms] == [_Pagina.links[0], _Pagina.links[3]]
    assert ms[0].titulo == "Governo anuncia plano de ia para 2027"
    assert ms[0].publicado_em is None


@pytest.mark.asyncio
async def test_hf_papers_mais_votados_primeiro(monkeypatch):
    class _R:
        def json(self):
            return [
                {"publishedAt": "2026-11-22T05:00:00.000Z", "title": "Pouco votado",
                 "paper": {"id": "2611.1", "upvotes": 2, "summary": "abs 1"}},
                {"publishedAt": "2026-11-22T05:00:00.000Z", "title": "Muito votado",
                 "paper": {"id": "2611.2", "upvotes": 40, "summary": "abs 2"}},
                {"publishedAt": "2026-11-10T05:00:00.000Z", "title": "Velho",
                 "paper": {"id": "2611.3", "upvotes": 99}},
            ]

    class _Cliente:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url):
            return _R()

    monkeypatch.setattr(coleta.httpx, "AsyncClient", _Cliente)
    ms, erro = await coleta.coletar_fonte({**FONTE, "feed_url": "hf:api"}, desde=ONTEM, limite=8)
    assert erro is None
    # O "Velho" (10/11) fica fora: a janela é o último dia que a API trouxe (22/11).
    assert [m.titulo for m in ms] == ["Muito votado", "Pouco votado"]
    assert ms[0].url == "https://huggingface.co/papers/2611.2"
    assert ms[0].resumo_feed.startswith("40 votos.")


def test_edicao_numerada_conta_como_materia():
    assert coleta.re.search(r"-\d{2,}$", "issue-327")


@pytest.mark.asyncio
async def test_hf_fim_de_semana_usa_o_ultimo_dia_da_lista(monkeypatch):
    class _R:
        def json(self):
            return [{"publishedAt": "2026-11-18T19:00:00.000Z", "title": "De quarta",
                     "paper": {"id": "2611.9", "upvotes": 7}}]

    class _Cliente:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url):
            return _R()

    monkeypatch.setattr(coleta.httpx, "AsyncClient", _Cliente)
    ms, _ = await coleta.coletar_fonte({**FONTE, "feed_url": "hf:api"}, desde=ONTEM, limite=8)
    assert [m.titulo for m in ms] == ["De quarta"]


@pytest.mark.asyncio
async def test_erro_de_rede_vira_mensagem(monkeypatch):
    async def _quebra(url):
        raise ValueError("feed HTTP 403")

    monkeypatch.setattr(coleta, "_baixar_feed", _quebra)
    ms, erro = await coleta.coletar_fonte(FONTE, desde=ONTEM, limite=8)
    assert ms == [] and "403" in erro


def _m(fonte, titulo, url):
    return Manchete("id", fonte, "politica", "", titulo, url, AGORA)


def test_deduplicar_junta_o_mesmo_fato():
    ms = deduplicar([
        _m("Folha", "Moraes autoriza visita de ministro do TCU a Bolsonaro", "https://folha/a"),
        _m("Valor", "Moraes autoriza visita de ministro do TCU a Bolsonaro.", "https://valor/b"),
        _m("Gazeta", "Senado aprova ajuste fiscal", "https://gazeta/c"),
        _m("Folha", "Outro", "https://folha/a?utm=x"),
    ])
    assert [m.fonte_nome for m in ms] == ["Folha", "Gazeta"]
    assert ms[0].tambem_em == ["Valor"]


def test_link_do_redirecionador_da_folha_vira_o_da_materia():
    rss = b"""<rss><channel><item><title>Documentos da PF</title>
    <link>https://redir.folha.com.br/redir/online/poder/rss091/*https://www1.folha.uol.com.br/poder/2026/11/documentos.shtml</link>
    <pubDate>Sat, 22 Nov 2026 08:00:00 GMT</pubDate></item></channel></rss>"""
    ms = parse_feed(rss, FONTE)
    assert ms[0].url == "https://www1.folha.uol.com.br/poder/2026/11/documentos.shtml"
