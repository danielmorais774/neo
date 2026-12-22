"""F9 — mídia no web_search: categorias, campos, ordem dos motores e formato conferido.

Sem rede: backends scriptados e o leitor de bytes trocado por um fake.
"""

import pytest

from modules.web_search import executor as executor_mod
from modules.web_search import formato as formato_mod
from modules.web_search.backends import (
    VALID_CATEGORY,
    DdgsBackend,
    SearchResult,
    SearxngBackend,
    _midia_do_item,
)
from modules.web_search.executor import WebSearchExecutor
from modules.web_search.formato import Formato, detectar, familia_pela_url, julgar
from modules.web_search.motores import ordem_da_categoria, par_conteudo_natureza

MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 100
HTML = b"<!doctype html><html><body>Entre para baixar</body></html>"


class _Fake:
    def __init__(self, name, results=None, fail=False, categorias=None):
        self.name = name
        self.results = results or []
        self.fail = fail
        self.calls = 0
        if categorias:
            self.categorias = categorias

    async def search(self, query, *, recency, category, n):
        self.calls += 1
        if self.fail:
            raise RuntimeError("fora")
        from modules.web_search.backends import Resultados

        return Resultados(list(self.results)[:n], getattr(self.results, "fora", None))


def _ex(**backends):
    ex = WebSearchExecutor()
    ex._disponiveis = backends
    ex.backends = list(backends.values())
    return ex


def test_categorias_de_midia_validas():
    for c in ("images", "videos", "music"):
        assert c in VALID_CATEGORY


def test_ordem_das_categorias():
    assert ordem_da_categoria("music") == ("searxng",)
    assert ordem_da_categoria("images") == ("searxng", "ddgs")
    assert ordem_da_categoria("general") == ()


def test_par_conteudo_natureza():
    assert par_conteudo_natureza("web_search", "music") == "música×descoberta"


def test_ddgs_nao_atende_musica():
    assert "music" not in DdgsBackend.categorias


def test_campos_de_midia_so_quando_existem():
    item = {"thumbnail": "https://t/x.jpg", "length": 205, "author": "Fulano", "img_src": "https://i/x.png"}
    assert _midia_do_item(item, "videos") == {
        "thumbnail": "https://t/x.jpg", "duration": "3:25", "author": "Fulano", "media_url": "https://i/x.png",
    }
    assert _midia_do_item(item, "general") == {}
    d = SearchResult(title="t", url="https://a/b", snippet="").to_dict()
    assert "thumbnail" not in d and "duration" not in d and "formato_conferido" not in d


@pytest.mark.asyncio
async def test_searxng_pede_a_categoria_de_midia(monkeypatch):
    import httpx

    captured = {}

    class _Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"results": [{"title": "Hino", "url": "https://x/hino", "content": "", "length": "2:10"}]}

    class _Client:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None):
            captured.update(params)
            return _Resp()

    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    r = await SearxngBackend("http://s").search("hino", category="music", recency="any", n=5)
    assert captured["categories"] == "music"
    assert r[0].duration == "2:10"


# ── formato ─────────────────────────────────────────────────────────────────
def test_magic_bytes():
    assert detectar(MP3) == "audio/mpeg"
    assert detectar(b"\xff\xfb\x90\x00") == "audio/mpeg"
    assert detectar(b"\x89PNG\r\n\x1a\n....") == "image/png"
    assert detectar(b"\x00\x00\x00\x18ftypM4A ....") == "audio/mp4"
    assert detectar(HTML) is None


def test_familia_pela_extensao():
    assert familia_pela_url("https://a/b/hino.MP3?x=1") == "audio"
    assert familia_pela_url("https://youtube.com/watch?v=1") is None


def test_mp3_que_serve_html_e_recusado():
    f = julgar("https://a/hino.mp3", "audio", "text/html; charset=utf-8", HTML)
    assert f.estado == "recusado"


def test_mp3_de_verdade_e_conferido_e_tipo_trocado_e_recusado():
    assert julgar("https://a/h.mp3", "audio", "audio/mpeg", MP3) == Formato("conferido", "audio/mpeg")
    assert julgar("https://a/h.mp3", "audio", "audio/mpeg", b"\x89PNG\r\n\x1a\n").estado == "recusado"


def test_svg_de_verdade_e_conferido_mas_html_com_tipo_svg_nao():
    svg = b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"></svg>'
    assert julgar("https://a/l.svg", "image", "image/svg+xml", svg).estado == "conferido"
    assert julgar("https://a/l.svg", "image", "text/html", svg).estado == "recusado"
    assert julgar("https://a/l.svg", "image", "image/svg+xml", HTML).estado == "recusado"


def test_sem_assinatura_nao_vira_conferido():
    f = julgar("https://a/h.mp3", "audio", "application/octet-stream", b"\x01\x02\x03\x04" * 8)
    assert f.estado == "nao_conferido"


@pytest.mark.asyncio
async def test_host_privado_nao_e_lido(monkeypatch):
    async def _privado(host):
        return True

    monkeypatch.setattr(formato_mod, "_host_is_private", _privado)
    f = await formato_mod.conferir("http://192.168.0.1/a.mp3")
    assert f.estado == "nao_conferido"


# ── executor ────────────────────────────────────────────────────────────────
def _fake_conferir(por_url):
    async def _c(url, *, esperada=None, prazo_s=6.0, n_bytes=512):
        return por_url[url]

    return _c


@pytest.mark.asyncio
async def test_musica_recusa_link_que_serve_html_e_marca_o_resto(monkeypatch):
    bom = SearchResult(title="Hino", url="https://a/hino.mp3", snippet="")
    ruim = SearchResult(title="Hino 2", url="https://b/hino2.mp3", snippet="")
    pagina = SearchResult(title="Hino no YouTube", url="https://youtube.com/watch?v=1", snippet="")
    monkeypatch.setattr(
        executor_mod, "conferir",
        _fake_conferir({
            "https://a/hino.mp3": Formato("conferido", "audio/mpeg"),
            "https://b/hino2.mp3": Formato("recusado", "text/html", "serve página"),
        }),
    )
    ex = _ex(searxng=_Fake("searxng", [bom, ruim, pagina]))
    out = await ex.search("hino espanha", category="music")
    urls = [r["url"] for r in out["results"]]
    assert urls == ["https://a/hino.mp3", "https://youtube.com/watch?v=1"]
    assert out["results"][0]["formato_conferido"] == "audio/mpeg"
    assert out["results"][1]["formato_conferido"] == "não conferido"
    assert out["formato_recusados"][0]["url"] == "https://b/hino2.mp3"
    assert out["categoria"] == "música×descoberta"


@pytest.mark.asyncio
async def test_imagem_confere_o_arquivo_direto_nao_a_pagina(monkeypatch):
    img = SearchResult(title="Gato", url="https://site/pagina", snippet="", media_url="https://cdn/gato.jpg")
    visto = []

    async def _c(url, *, esperada=None, prazo_s=6.0, n_bytes=512):
        visto.append((url, esperada))
        return Formato("conferido", "image/jpeg")

    monkeypatch.setattr(executor_mod, "conferir", _c)
    out = await _ex(searxng=_Fake("searxng", [img])).search("gato", category="images")
    assert visto == [("https://cdn/gato.jpg", "image")]
    assert out["results"][0]["formato_conferido"] == "image/jpeg"


@pytest.mark.asyncio
async def test_musica_nao_cai_no_ddgs():
    ddgs = _Fake("ddgs", [SearchResult(title="x", url="https://x/y", snippet="")], categorias=("general", "images", "videos"))
    ex = _ex(searxng=_Fake("searxng", fail=True), ddgs=ddgs)
    out = await ex.search("samba", category="music")
    assert out["error"] == "all_backends_failed"
    assert ddgs.calls == 0


@pytest.mark.asyncio
async def test_video_cai_no_ddgs_quando_searxng_cai():
    v = SearchResult(title="Aula", url="https://youtube.com/watch?v=2", snippet="", duration="10:00")
    ddgs = _Fake("ddgs", [v], categorias=("general", "images", "videos"))
    ex = _ex(searxng=_Fake("searxng", fail=True), ddgs=ddgs)
    out = await ex.search("aula python", category="videos")
    assert out["backend"] == "ddgs"
    assert out["results"][0]["duration"] == "10:00"
    assert out["results"][0]["formato_conferido"] == "não conferido"


@pytest.mark.asyncio
async def test_general_continua_sem_campos_de_midia():
    ex = _ex(searxng=_Fake("searxng", [SearchResult(title="t", url="https://a/b.mp3", snippet="")]))
    out = await ex.search("x", category="general")
    assert "formato_conferido" not in out["results"][0]
    assert "categoria" not in out


# ── E2E 365dd42c / 2fb3c833: arquivo no fim da lista, "até onde procurou" ────
@pytest.mark.asyncio
async def test_arquivo_no_fim_da_lista_sobe_antes_do_corte(monkeypatch):
    """O SearXNG põe o wikicommons.audio atrás de 8 players: o corte em n=5 não
    pode jogar fora o único resultado que é arquivo."""
    from modules.web_search.backends import Resultados

    paginas = [
        SearchResult(title=f"Hino {i}", url=f"https://youtube.com/watch?v={i}", snippet="", source="youtube")
        for i in range(8)
    ]
    commons = SearchResult(
        title="Marcha Real", url="https://commons.wikimedia.org/wiki/File:Marcha_Real.ogg", snippet="",
        source="wikicommons.audio", media_url="https://upload.wikimedia.org/x/Marcha_Real.ogg",
    )
    monkeypatch.setattr(
        executor_mod, "conferir",
        _fake_conferir({"https://upload.wikimedia.org/x/Marcha_Real.ogg": Formato("conferido", "audio/ogg")}),
    )
    fake = _Fake("searxng", Resultados(paginas + [commons], fora=["genius: Suspended"]))
    out = await _ex(searxng=fake).search("Marcha Real", category="music", n=5)
    assert len(out["results"]) == 5
    assert out["results"][0]["formato_conferido"] == "audio/ogg"
    assert out["arquivos_conferidos"] == 1
    assert out["procurado_em"] == {"responderam": ["youtube", "wikicommons.audio"], "fora": ["genius: Suspended"]}
    assert "media_url" in out["note"]


@pytest.mark.asyncio
async def test_sem_arquivo_conferido_o_resultado_diz_que_sao_paginas():
    v = SearchResult(title="Aula", url="https://youtube.com/watch?v=2", snippet="", source="bing videos")
    out = await _ex(searxng=_Fake("searxng", [v])).search("kafka", category="videos", recency="month")
    assert out["arquivos_conferidos"] == 0
    assert "Não diga que achou" in out["note"]
    assert out["periodo"].startswith("últimos 30 dias")
    assert "não o mês do calendário" in out["periodo"]


@pytest.mark.asyncio
async def test_no_maximo_dois_por_host_e_arquivo_sem_conferencia_nao_vira_pagina(monkeypatch):
    """Rajada no upload.wikimedia.org leva 429: 2 conferências por host; o resto e
    o que falhou saem como ARQUIVO não conferido, nunca como página de player."""
    arquivos = [
        SearchResult(title=f"Hino {i}", url=f"https://commons.wikimedia.org/wiki/File:H{i}.ogg", snippet="",
                     source="wikicommons.audio", media_url=f"https://upload.wikimedia.org/h{i}.ogg")
        for i in range(4)
    ]
    pagina = SearchResult(title="Player", url="https://soundcloud.com/x/hino", snippet="", source="soundcloud")
    vistos = []

    async def _c(url, *, esperada=None, prazo_s=6.0, n_bytes=512):
        vistos.append(url)
        return Formato("conferido", "audio/ogg") if url.endswith("h0.ogg") else Formato("nao_conferido", "", "HTTP 429")

    monkeypatch.setattr(executor_mod, "conferir", _c)
    out = await _ex(searxng=_Fake("searxng", [pagina] + arquivos)).search("hino", category="music", n=5)
    assert len(vistos) == 2
    rotulos = [r["formato_conferido"] for r in out["results"]]
    assert rotulos[0] == "audio/ogg"
    assert rotulos[1] == "não conferido (arquivo; HTTP 429)"
    assert rotulos[2] == rotulos[3] == "não conferido (arquivo; além do limite de conferência)"
    assert rotulos[4] == "não conferido"  # a página fica por último
    assert "não está provado" in out["note"]
    assert "páginas de player" not in out["note"]


def test_user_agent_da_wikimedia_leva_o_contato_em_todo_lugar(monkeypatch):
    from core.composition.resolver import user_agent
    from modules.web_search import fetch

    monkeypatch.setattr(fetch, "_contato_wikimedia", lambda: "dono@exemplo.org")
    assert fetch.headers_for("upload.wikimedia.org")["User-Agent"] == "NeoAssistant/1.0 (dono@exemplo.org) python-httpx"
    assert user_agent("") == "NeoAssistant/1.0 (dono@exemplo.org) python-httpx"
    assert user_agent("outro@x.org") == "NeoAssistant/1.0 (outro@x.org) python-httpx"
    monkeypatch.setattr(fetch, "_contato_wikimedia", lambda: "")
    assert "personal assistant" in fetch.headers_for("pt.wikipedia.org")["User-Agent"]
    assert "Mozilla" in fetch.headers_for("youtube.com")["User-Agent"]
