"""Web search (camada 1) — cadeia de backends, cache e guard SSRF do fetch.

Tudo com fakes (sem rede): backends scriptados no executor e monkeypatch do
resolver/fetch no guard. Ver docs/web-search-deep-research-plan.md §12.
"""

import pytest

from modules.web_search import fetch as fetch_mod
from modules.web_search.backends import SearchResult
from modules.web_search.executor import WebSearchExecutor
from modules.web_search.fetch import FetchError, fetch_readable


# ── fakes ───────────────────────────────────────────────────────────────────
class _FakeBackend:
    def __init__(self, name, results=None, fail=False):
        self.name = name
        self.results = results or []
        self.fail = fail
        self.calls = 0
        self.categories: list[str] = []

    async def search(self, query, *, recency, category, n):
        self.calls += 1
        self.categories.append(category)
        if self.fail:
            raise RuntimeError("backend down")
        return self.results[:n]


def _executor_with(primary, fallback):
    ex = WebSearchExecutor()
    ex.backends = [primary, fallback]
    return ex


_HIT = SearchResult(title="Resultado", url="https://exemplo.com/a", snippet="trecho")


@pytest.fixture(autouse=True)
def _sem_filtro_de_pertinencia(monkeypatch):
    """Estes testes são da CADEIA de backends, com um resultado genérico que não
    cita a consulta. O filtro tem os testes dele (test_web_search_pertinencia.py)."""
    from modules.web_search import executor as _ex

    monkeypatch.setattr(_ex, "_tirar_fora_do_tema", lambda results, query, category: 0)


# ── cadeia de backends ──────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_primary_ok_fallback_untouched():
    primary = _FakeBackend("searxng", results=[_HIT])
    fallback = _FakeBackend("ddgs", results=[_HIT])
    ex = _executor_with(primary, fallback)
    out = await ex.search("teste")
    assert out["backend"] == "searxng"
    assert out["results"][0]["url"] == "https://exemplo.com/a"
    assert fallback.calls == 0


@pytest.mark.asyncio
async def test_primary_fails_chain_uses_fallback_and_degrades():
    primary = _FakeBackend("searxng", fail=True)
    fallback = _FakeBackend("ddgs", results=[_HIT])
    ex = _executor_with(primary, fallback)

    out = await ex.search("teste")
    assert out["backend"] == "ddgs"
    assert primary.calls == 1

    # Próximo request (query diferente = sem cache) pula o degradado direto.
    out2 = await ex.search("outra coisa")
    assert out2["backend"] == "ddgs"
    assert primary.calls == 1  # não pagou o timeout de novo


@pytest.mark.asyncio
async def test_all_backends_fail_returns_clean_error():
    ex = _executor_with(_FakeBackend("searxng", fail=True), _FakeBackend("ddgs", fail=True))
    out = await ex.search("teste")
    assert out["error"] == "all_backends_failed"
    assert "não conseguiu verificar" in out["message"]


# ── cache ───────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_cache_hit_does_not_search_again():
    primary = _FakeBackend("searxng", results=[_HIT])
    ex = _executor_with(primary, _FakeBackend("ddgs"))
    await ex.search("mesma query")
    await ex.search("mesma query")
    assert primary.calls == 1


@pytest.mark.asyncio
async def test_invalid_params_are_normalized():
    primary = _FakeBackend("searxng", results=[_HIT])
    ex = _executor_with(primary, _FakeBackend("ddgs"))
    out = await ex.search("q", recency="ontem", category="esporte", n=99)
    assert out["backend"] == "searxng"
    assert primary.categories == ["general"]  # categoria inválida → general
    empty = await ex.search("")
    assert empty["error"] == "empty_query"


@pytest.mark.asyncio
async def test_science_category_reaches_the_backend():
    """A categoria científica (arXiv/Scholar/PubMed no SearXNG) é a matéria-prima
    do deep research acadêmico — não pode ser normalizada para 'general'."""
    primary = _FakeBackend("searxng", results=[_HIT])
    ex = _executor_with(primary, _FakeBackend("ddgs"))
    out = await ex.search("industrial revolution", category="science")
    assert out["backend"] == "searxng"
    assert primary.categories == ["science"]


@pytest.mark.asyncio
async def test_searxng_sends_science_category_and_json_format(monkeypatch):
    """O GET no SearXNG precisa levar categories=science (e format=json, o gotcha
    nº1 do deploy: sem formats:[html,json] no settings.yml a API dá 403)."""
    import httpx

    from modules.web_search.backends import SearxngBackend

    captured: dict = {}

    class _Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"results": [{"title": "Paper", "url": "https://arxiv.org/abs/1", "content": "abstract"}]}

    class _Client:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None):
            captured["url"] = url
            captured["params"] = params
            return _Resp()

    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    results = await SearxngBackend("http://searxng:8080").search(
        "industrial revolution", category="science", recency="any", n=5
    )

    assert captured["params"]["categories"] == "science"
    assert captured["params"]["format"] == "json"
    assert "time_range" not in captured["params"]  # recency 'any' não filtra
    assert results[0].url == "https://arxiv.org/abs/1"
    # Session-34d7f528: com `pt-BR` o Google CSE só devolvia página em português e
    # "Windows XP error sound wav" voltava zero. O idioma vem de [web] no neo.toml.
    from shared.ajustes import ajustes

    assert captured["params"]["language"] == ajustes().web.idioma_busca == "all"


# ── vazio que é falha × vazio de verdade (fai_20261130_f89z) ────────────────
def _searxng_client(payload: dict):
    class _Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return payload

    class _Client:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None):
            return _Resp()

    return _Client


# O que o SearXNG da VPS devolveu em 30/11 para "Kafka vs RabbitMQ" (general).
_SEARXNG_TODOS_FORA = {
    "results": [],
    "unresponsive_engines": [
        ["brave", "too many requests"],
        ["duckduckgo", "CAPTCHA"],
        ["google cse", "too many requests"],
        ["startpage", "CAPTCHA"],
    ],
}


@pytest.mark.asyncio
async def test_searxng_vazio_com_motores_fora_e_falha(monkeypatch):
    import httpx

    from modules.web_search.backends import BackendSemResultado, SearxngBackend

    monkeypatch.setattr(httpx, "AsyncClient", _searxng_client(_SEARXNG_TODOS_FORA))
    with pytest.raises(BackendSemResultado) as exc:
        await SearxngBackend("http://searxng:8080").search("Kafka vs RabbitMQ")
    assert "google cse: too many requests" in exc.value.fontes_fora
    assert "4 motor(es) fora" in str(exc.value)


@pytest.mark.asyncio
async def test_searxng_vazio_sem_motor_fora_e_vazio_de_verdade(monkeypatch):
    import httpx

    from modules.web_search.backends import SearxngBackend

    monkeypatch.setattr(httpx, "AsyncClient", _searxng_client({"results": [], "unresponsive_engines": []}))
    assert await SearxngBackend("http://searxng:8080").search("xyzzy qwerty") == []


@pytest.mark.asyncio
async def test_searxng_com_resultado_e_motor_fora_entrega_o_que_achou(monkeypatch):
    import httpx

    from modules.web_search.backends import SearxngBackend

    payload = {
        "results": [{"title": "Kafka", "url": "https://kafka.apache.org", "content": "x"}],
        "unresponsive_engines": [["brave", "too many requests"]],
    }
    monkeypatch.setattr(httpx, "AsyncClient", _searxng_client(payload))
    out = await SearxngBackend("http://searxng:8080").search("kafka")
    assert [r.url for r in out] == ["https://kafka.apache.org"]


class _ScriptedBackend:
    """Backend cujo comportamento muda entre chamadas: lista de exceção ou resultados."""

    def __init__(self, name, roteiro):
        self.name = name
        self.roteiro = list(roteiro)
        self.calls = 0
        self.categories: list[str] = []

    async def search(self, query, *, recency, category, n):
        self.calls += 1
        self.categories.append(category)
        passo = self.roteiro.pop(0) if len(self.roteiro) > 1 else self.roteiro[0]
        if isinstance(passo, Exception):
            raise passo
        return passo[:n]


@pytest.mark.asyncio
async def test_searxng_sem_resultado_cai_para_o_ddgs_e_o_diario_mostra():
    from modules.web_search.backends import BackendSemResultado

    primary = _ScriptedBackend("searxng", [BackendSemResultado("searxng", ["duckduckgo: CAPTCHA"])])
    fallback = _ScriptedBackend("ddgs", [[_HIT]])
    ex = _executor_with(primary, fallback)

    out = await ex.search("Kafka vs RabbitMQ")

    assert out["backend"] == "ddgs"
    assert out["results"][0]["url"] == "https://exemplo.com/a"
    assert "searxng: sem resultado com 1 motor(es) fora (duckduckgo: CAPTCHA)" in out["fallback"]
    assert "note" not in out


@pytest.mark.asyncio
async def test_vazio_nao_entra_no_cache():
    primary = _ScriptedBackend("searxng", [[], [_HIT]])
    ex = _executor_with(primary, _FakeBackend("ddgs"))

    primeira = await ex.search("mesma query")
    segunda = await ex.search("mesma query")

    assert primeira["results"] == [] and primeira["note"]
    assert segunda["results"][0]["url"] == "https://exemplo.com/a"
    assert primary.calls == 2


@pytest.mark.asyncio
async def test_degradado_so_na_categoria_que_falhou():
    primary = _ScriptedBackend("searxng", [RuntimeError("general fora"), [_HIT]])
    fallback = _FakeBackend("ddgs", results=[_HIT])
    ex = _executor_with(primary, fallback)

    assert (await ex.search("kafka", category="general"))["backend"] == "ddgs"
    # `science` não caiu: o SearXNG continua na frente nela.
    assert (await ex.search("kafka paper", category="science"))["backend"] == "searxng"
    # `general` segue com o ddgs na frente enquanto durar a degradação.
    assert (await ex.search("kafka outra", category="general"))["backend"] == "ddgs"
    assert primary.categories == ["general", "science"]


@pytest.mark.asyncio
async def test_degradado_ainda_e_tentado_quando_os_outros_falham():
    primary = _ScriptedBackend("searxng", [RuntimeError("caiu"), [_HIT]])
    fallback = _ScriptedBackend("ddgs", [[_HIT], RuntimeError("ddgs caiu")])
    ex = _executor_with(primary, fallback)

    assert (await ex.search("primeira"))["backend"] == "ddgs"
    # Agora o ddgs falha; o SearXNG degradado é a última tentativa, não um "não sei".
    out = await ex.search("segunda")
    assert out["backend"] == "searxng"
    assert out["fallback"].startswith("ddgs: ddgs caiu")
    # Respondeu: sai da degradação e volta para a frente.
    assert (await ex.search("terceira"))["backend"] == "searxng"


@pytest.mark.asyncio
async def test_degradacao_zero_nunca_reordena(monkeypatch):
    from modules.web_search import executor as executor_mod

    monkeypatch.setattr(executor_mod, "_degradado_s", lambda: 0)
    primary = _ScriptedBackend("searxng", [RuntimeError("caiu"), [_HIT]])
    ex = _executor_with(primary, _FakeBackend("ddgs", results=[_HIT]))

    assert (await ex.search("primeira"))["backend"] == "ddgs"
    assert (await ex.search("segunda"))["backend"] == "searxng"


class DDGSException(Exception):
    """Mesmo nome da exceção da lib ddgs 9.x (o backend reconhece pelo nome)."""


@pytest.mark.asyncio
async def test_ddgs_nao_achou_e_lista_vazia_nao_falha(monkeypatch):
    from modules.web_search.backends import DdgsBackend

    backend = DdgsBackend()

    def _vazio(*a):
        raise DDGSException("No results found.")

    monkeypatch.setattr(backend, "_search_sync", _vazio)
    assert await backend.search("xyzzy qwerty") == []


@pytest.mark.asyncio
async def test_ddgs_com_erro_de_motor_continua_falha(monkeypatch):
    from modules.web_search.backends import DdgsBackend

    backend = DdgsBackend()

    def _erro(*a):
        raise DDGSException("https://html.duckduckgo.com/html 202 Ratelimit")

    monkeypatch.setattr(backend, "_search_sync", _erro)
    with pytest.raises(DDGSException):
        await backend.search("kafka")


# ── notícias pelo RSS do Bing ───────────────────────────────────────────────
_RSS_BING = b"""<?xml version="1.0" encoding="utf-8" ?>
<rss version="2.0" xmlns:News="https://www.bing.com:443/news/search?q=x&amp;format=rss">
<channel><title>economia brasileira - Bing</title>
<item>
  <title>PIB cresce no terceiro trimestre</title>
  <link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;aid=&amp;tid=abc&amp;url=https%3a%2f%2fvalor.globo.com%2feconomia%2fpib.ghtml&amp;c=1&amp;mkt=pt-br</link>
  <description>O PIB brasileiro cresceu 0,8%...</description>
  <pubDate>Mon, 30 Nov 2026 13:40:00 GMT</pubDate>
  <News:Source>Valor</News:Source>
</item>
<item>
  <title>Sem link</title>
  <link></link>
</item>
</channel></rss>"""


def _rss_client(body: bytes, captured: dict):
    class _Resp:
        content = body

        def raise_for_status(self):
            return None

    class _Client:
        def __init__(self, *a, **kw):
            captured["headers"] = kw.get("headers")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None):
            captured["url"] = url
            captured["params"] = params
            return _Resp()

    return _Client


@pytest.mark.asyncio
async def test_bing_noticias_le_o_rss_com_a_url_real_e_a_data(monkeypatch):
    import httpx

    from modules.web_search.backends import BingNoticiasBackend

    captured: dict = {}
    monkeypatch.setattr(httpx, "AsyncClient", _rss_client(_RSS_BING, captured))
    out = await BingNoticiasBackend().search("economia brasileira", recency="day", n=5)

    assert captured["params"]["format"] == "rss"
    assert captured["params"]["qft"] == 'interval="7"'
    assert captured["headers"]["Sec-Fetch-Site"] == "none"  # perfil coerente de navegador
    assert len(out) == 1
    assert out[0].url == "https://valor.globo.com/economia/pib.ghtml"
    assert out[0].published_at == "2026-11-30T13:40:00+00:00"
    assert out[0].source == "Valor"


@pytest.mark.asyncio
async def test_bing_noticias_pagina_que_nao_e_rss_e_falha(monkeypatch):
    import httpx

    from modules.web_search.backends import BingNoticiasBackend

    monkeypatch.setattr(httpx, "AsyncClient", _rss_client(b"<html><body>captcha", {}))
    with pytest.raises(Exception):
        await BingNoticiasBackend().search("economia", recency="day")


@pytest.mark.asyncio
async def test_noticias_seguem_a_ordem_propria_e_os_outros_nao_veem_o_bing():
    bing = _ScriptedBackend("bing_noticias", [RuntimeError("desafio"), [_HIT]])
    bing.categorias = ("news",)
    searxng = _ScriptedBackend("searxng", [[_HIT]])
    ddgs = _ScriptedBackend("ddgs", [[_HIT]])
    ex = _executor_with(searxng, ddgs)
    ex._disponiveis = {"bing_noticias": bing, "searxng": searxng, "ddgs": ddgs}

    # notícias: bing primeiro (ordem do neo.toml); falhou → searxng.
    out = await ex.search("economia", category="news", recency="day")
    assert out["backend"] == "searxng"
    assert out["fallback"].startswith("bing_noticias: desafio")
    # geral: o bing de notícias nem entra.
    assert (await ex.search("kafka", category="general"))["backend"] == "searxng"
    assert bing.categories == ["news"]


# ── guard SSRF do fetch ─────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_fetch_blocks_private_ip_literal():
    result = await fetch_readable("http://192.168.4.186/painel")
    assert isinstance(result, FetchError)
    assert result.error == "blocked_private"


@pytest.mark.asyncio
async def test_fetch_blocks_localhost():
    result = await fetch_readable("http://localhost:8000/api")
    assert isinstance(result, FetchError)
    assert result.error == "blocked_private"


@pytest.mark.asyncio
async def test_fetch_blocks_redirect_to_private(monkeypatch):
    """Página pública que redireciona para IP privado → blocked_private."""

    class _Resp:
        status_code = 302
        headers = {"location": "http://10.0.0.5/interno"}
        content = b""
        encoding = "utf-8"

    class _Client:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url):
            return _Resp()

    async def _fake_private(host):
        # público na 1ª volta; privado quando o redirect aponta pra 10.0.0.5
        return host == "10.0.0.5"

    monkeypatch.setattr(fetch_mod.httpx, "AsyncClient", _Client)
    monkeypatch.setattr(fetch_mod, "_host_is_private", _fake_private)
    result = await fetch_readable("http://publico.com/pagina")
    assert isinstance(result, FetchError)
    assert result.error == "blocked_private"


@pytest.mark.asyncio
async def test_fetch_rejects_non_http_scheme():
    result = await fetch_readable("ftp://exemplo.com/arquivo")
    assert isinstance(result, FetchError)
    assert result.error == "fetch_failed"


# ── PDF (docs/deep-research-v2-plan.md §12.3) ───────────────────────────────
def _make_pdf(text: str) -> bytes:
    """PDF de 1 página com camada de texto real (content stream + xref válidos).

    Anotação não serve: ``extract_text`` só lê o content stream, que é
    justamente o que um paper de repositório tem.
    """
    escaped = text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
    content = f"BT /F1 12 Tf 40 700 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]"
        b"/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
        b"<</Length " + str(len(content)).encode() + b">>stream\n" + content + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj".encode() + obj + b"endobj\n"
    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer<</Size {len(objects) + 1}/Root 1 0 R>>\nstartxref\n{xref_at}\n%%EOF\n".encode()
    return bytes(out)


def _pdf_client(body: bytes, content_type: str):
    class _Resp:
        status_code = 200
        headers = {"content-type": content_type}
        content = body
        encoding = "utf-8"

    class _Client:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url):
            return _Resp()

    return _Client


@pytest.mark.asyncio
async def test_fetch_extracts_text_from_pdf(monkeypatch):
    """Repositório acadêmico serve bitstream/*.pdf — sem isso metade das fontes
    tier 1 de uma pesquisa morria em fetch_failed (era o gargalo em prod)."""
    body = _make_pdf("Energia solar no Nordeste cresceu 40 por cento em 2025 " * 6)
    monkeypatch.setattr(
        fetch_mod.httpx, "AsyncClient", _pdf_client(body, "application/pdf")
    )
    monkeypatch.setattr(fetch_mod, "_host_is_private", lambda h: _false())
    result = await fetch_readable("https://repositorio.ufpi.br/bitstream/1/x.pdf")
    assert not isinstance(result, FetchError), getattr(result, "message", "")
    assert "Energia solar" in result.text


@pytest.mark.asyncio
async def test_fetch_detects_pdf_even_when_content_type_lies(monkeypatch):
    """Repositórios frequentemente servem PDF como text/html."""
    body = _make_pdf("Relatorio tecnico com dados de geracao distribuida " * 8)
    monkeypatch.setattr(
        fetch_mod.httpx, "AsyncClient", _pdf_client(body, "text/html")
    )
    monkeypatch.setattr(fetch_mod, "_host_is_private", lambda h: _false())
    result = await fetch_readable("https://exemplo.org/download?id=9")
    assert not isinstance(result, FetchError), getattr(result, "message", "")
    assert "Relatorio tecnico" in result.text


@pytest.mark.asyncio
async def test_scanned_pdf_without_text_layer_is_js_required(monkeypatch):
    body = _make_pdf("x")  # sem camada de texto útil
    monkeypatch.setattr(
        fetch_mod.httpx, "AsyncClient", _pdf_client(body, "application/pdf")
    )
    monkeypatch.setattr(fetch_mod, "_host_is_private", lambda h: _false())
    result = await fetch_readable("https://exemplo.org/scan.pdf")
    assert isinstance(result, FetchError)
    assert result.error == "js_required"


async def _false():
    return False


@pytest.mark.asyncio
async def test_concurrent_html_extraction_is_serialized(monkeypatch):
    """trafilatura roda sobre lxml (extensão C) e corrompeu o heap ("double free
    or corruption") quando o pool de fetch extraía em paralelo — o processo do
    neo-core MORREU em produção (container de pé, uvicorn morto). A extração é
    serializada por lock; este teste exercita o caminho concorrente."""
    html = (
        "<html><head><title>Estudo</title></head><body>"
        + "<p>Dado relevante sobre energia solar no Nordeste brasileiro.</p>" * 40
        + "</body></html>"
    ).encode()

    monkeypatch.setattr(
        fetch_mod.httpx, "AsyncClient", _pdf_client(html, "text/html; charset=utf-8")
    )
    monkeypatch.setattr(fetch_mod, "_host_is_private", lambda h: _false())

    import asyncio

    results = await asyncio.gather(
        *(fetch_readable(f"https://exemplo.org/p{i}") for i in range(12))
    )
    assert all(not isinstance(r, FetchError) for r in results)
    assert all("energia solar" in r.text for r in results)
