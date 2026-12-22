"""`web_fetch` lê a página DEPOIS do JavaScript quando a direta vem sem os dados.

docs/leitura-de-pagina-render-plan.md. Sessão 764c3932 (26/11): a página do PortWatch,
lida direto, eram 1.829 caracteres de títulos e nenhum número; o modelo foi ao JSON cru
do site, onde a porcentagem nem existe, e anunciou o líder errado. Renderizada, a página
mostra "Leader: CGBJ" e o ranking.
"""

from __future__ import annotations

import pytest

from modules.web_search import executor as executor_mod
from modules.web_search import fetch as fetch_mod
from modules.web_search import render as render_mod
from modules.web_search.executor import WebSearchExecutor
from modules.web_search.fetch import (
    FetchedPage,
    FetchError,
    _texto_visivel_sync,
    page_from_dom,
    sinal_de_casca,
)

# O formato do painel do PortWatch depois do JS, reduzido.
_DOM = """<!doctype html><html><head><title>PortWatch VI</title>
<script>var x = "não é texto";</script><style>.a{color:red}</style></head><body>
<nav><a href="/">PortWatchVI</a> <a href="#race">Race</a></nav>
<section id="overall">
  <div class="ov-score"><span id="ov-score">91.5</span><span class="pct">%</span></div>
  <p class="ov-leader">Leader: <a href="#effort-cgbj">CGBJ</a> by codec-d. Has reached “Playable”.</p>
  <div class="ov-stats">
    <div class="ov-stat"><b id="ov-stage">Playable</b><small>Furthest milestone</small></div>
    <div class="ov-stat"><b id="ov-top3">88%</b><small>Top-3 average</small></div>
    <div class="ov-stat"><b id="ov-count">40</b><small>Efforts tracked</small></div>
  </div>
  <p hidden>escondido</p><p style="display: none">também escondido</p><!-- comentário -->
</section>
<section id="changes"><h3>What changed</h3>
  <ul><li><time>Nov 26</time> NotNozy takes the lead at 87.8%.</li>
      <li><time>Nov 26</time> CGBJ is no longer reachable on GitHub (HTTP 404).</li></ul>
</section>
<table><tr><th>Project</th><th>Score</th></tr><tr><td>CGBJ</td><td>91.5%</td></tr></table>
</body></html>"""

# A mesma página como o servidor manda: títulos e containers vazios que o JS preenche.
_CASCA = """<!doctype html><html><head><title>PortWatch VI</title>
<script type="module" src="assets/js/app.js"></script></head><body>
<h1>Does GTA VI run on PC yet?</h1>
<section><h2>Overall progress</h2><div id="ov-score"></div><p id="ov-leader"></p>
<div id="ov-stage"></div><div id="ov-top3"></div><div id="ov-count"></div></section>
<section><h2>What changed</h2><ul id="changes"></ul></section>
<section><h2>The race</h2><p>""" + ("The efforts with public code, ranked by how close each is. " * 12) + """</p>
<div id="race-list"></div><div id="private-list"></div><div id="watch-list"></div>
<div id="news-list"></div><div id="toolkit"></div><span id="updated"></span><span id="leader-name"></span>
<div id="markers"></div><div id="history"></div></section></body></html>"""

# Uma notícia servida inteira, com muitos lugares vazios (anúncio, widget): não é casca.
_NOTICIA = """<!doctype html><html><head><script src="/app.js"></script></head><body>""" + "".join(
    f'<div id="ad-{i}"></div>' for i in range(40)
) + "<article><h1>Título</h1>" + ("<p>" + "Texto da matéria servida inteira pelo servidor. " * 10 + "</p>") * 12 + (
    "</article></body></html>"
)


# ── texto visível ───────────────────────────────────────────────────────────


def test_texto_visivel_traz_os_numeros_na_ordem():
    t = _texto_visivel_sync(_DOM)
    assert "91.5 %" in t
    assert "Leader: CGBJ by codec-d." in t
    assert "Playable Furthest milestone" in t  # rótulo não gruda no valor
    assert "88% Top-3 average" in t
    assert "40 Efforts tracked" in t
    assert t.index("What changed") < t.index("NotNozy takes the lead at 87.8%.")
    assert "Project | Score" in t and "CGBJ | 91.5%" in t


def test_texto_visivel_tira_script_estilo_escondido_e_comentario():
    t = _texto_visivel_sync(_DOM)
    for fora in ("não é texto", "color:red", "escondido", "comentário"):
        assert fora not in t


def test_palavra_partida_em_elementos_de_frase_continua_inteira():
    t = _texto_visivel_sync("<p>O <b>Leo</b>nida e <a href=x>CGBJ</a>'s build, <i>it</i>álico</p>"
                            "<div><b>3</b><small>dias</small></div>")
    assert t.splitlines() == ["O Leonida e CGBJ's build, itálico", "3 dias"]


def test_dom_ilegivel_ou_profundo_nao_quebra():
    assert _texto_visivel_sync("") == ""
    # Pilha, não recursão: 200 níveis passam inteiros. Com 3.000 o próprio libxml2 corta
    # a árvore (limite dele); o que importa é não estourar a recursão do Python.
    assert _texto_visivel_sync("<div>" * 200 + "fundo" + "</div>" * 200) == "fundo"
    assert isinstance(_texto_visivel_sync("<div>" * 3000 + "fundo" + "</div>" * 3000), str)


@pytest.mark.asyncio
async def test_page_from_dom_monta_a_pagina():
    p = await page_from_dom(_DOM, "https://portwatch-vi.xyz/", max_chars=8000)
    assert isinstance(p, FetchedPage)
    assert p.title == "PortWatch VI" and "Leader: CGBJ" in p.text and not p.truncated


@pytest.mark.asyncio
async def test_page_from_dom_sem_texto_e_js_required():
    p = await page_from_dom("<html><body><div id=app></div></body></html>", "https://x.com/", max_chars=8000)
    assert isinstance(p, FetchError) and p.error == "js_required"


# ── sinal de casca ──────────────────────────────────────────────────────────


class _Aj:
    ligado = True
    espera_ms = 8000
    timeout_s = 30.0
    max_simultaneos = 2
    max_html_bytes = 3_000_000
    idioma = "pt-BR,pt,en"
    sem_texto_sobe = True
    casca_sobe = True
    casca_max_texto = 3000
    casca_min_vazios = 12
    casca_exige_script = True


def test_casca_reconhecida():
    motivo = sinal_de_casca(_CASCA, _Aj())
    assert motivo and "15 lugares vazios" in motivo


def test_noticia_cheia_de_vazios_nao_e_casca():
    # A medição de 26/11: UOL tinha 136 vazios e a matéria inteira no HTML.
    assert sinal_de_casca(_NOTICIA, _Aj()) is None


def test_pagina_servida_inteira_nao_e_casca():
    assert sinal_de_casca(_DOM.replace("<script>", "<script src='a.js'>"), _Aj()) is None


def test_sem_script_proprio_nao_e_casca():
    assert sinal_de_casca(_CASCA.replace('<script type="module" src="assets/js/app.js"></script>', ""), _Aj()) is None


# ── a escada no web_fetch ───────────────────────────────────────────────────


def _executor() -> WebSearchExecutor:
    ex = WebSearchExecutor.__new__(WebSearchExecutor)
    ex.fetch_max_chars = 8000
    ex.cache_ttl = 60

    class _Cache(dict):
        def get(self, k):  # noqa: D401
            return dict.get(self, k)

        def set(self, k, v, ttl):
            self[k] = v

    ex._fetch_cache = _Cache()
    return ex


@pytest.fixture
def aj(monkeypatch):
    a = _Aj()
    from shared import ajustes as ajustes_mod

    real = ajustes_mod.ajustes()

    class _Web:
        render = a
        links_max = 0
        tabelas_max = 0

    class _Tudo:
        web = _Web()

        def __getattr__(self, nome):
            return getattr(real, nome)

    monkeypatch.setattr(ajustes_mod, "ajustes", lambda: _Tudo())
    return a


def _render_fake(monkeypatch, resultado):
    chamadas = []

    async def fake(url, *, max_chars, aj=None):
        chamadas.append(url)
        return resultado

    monkeypatch.setattr(render_mod, "fetch_rendered", fake)
    return chamadas


@pytest.mark.asyncio
async def test_casca_sobe_para_o_render(monkeypatch, aj):
    ex = _executor()
    direto = FetchedPage(title="t", text="Overall progress", truncated=False, url="u", casca="12 elementos vazios")

    async def fake_fetch(url, *, max_chars=None):
        return direto

    monkeypatch.setattr(ex, "fetch", fake_fetch)
    renderizada = FetchedPage(title="t", text="Leader: CGBJ 91.5%", truncated=False, url="u")
    chamadas = _render_fake(monkeypatch, renderizada)
    out = await ex._web_fetch({"url": "https://portwatch-vi.xyz/"})
    assert chamadas == ["https://portwatch-vi.xyz/"]
    assert out["via"] == "render" and "casca" in out["por_que_render"]
    assert "Leader: CGBJ 91.5%" in out["text"]


@pytest.mark.asyncio
async def test_sem_texto_sobe_para_o_render(monkeypatch, aj):
    ex = _executor()

    async def fake_fetch(url, *, max_chars=None):
        return FetchError("js_required", "Página sem texto extraível")

    monkeypatch.setattr(ex, "fetch", fake_fetch)
    chamadas = _render_fake(monkeypatch, FetchedPage(title="t", text="dados", truncated=False, url="u"))
    out = await ex._web_fetch({"url": "https://app.example.com/"})
    assert chamadas and out["via"] == "render"


@pytest.mark.asyncio
async def test_pdf_sem_texto_nao_sobe(monkeypatch, aj):
    ex = _executor()

    async def fake_fetch(url, *, max_chars=None):
        return FetchError("js_required", "PDF sem camada de texto (provável digitalização).")

    monkeypatch.setattr(ex, "fetch", fake_fetch)
    chamadas = _render_fake(monkeypatch, FetchedPage(title="t", text="x", truncated=False, url="u"))
    out = await ex._web_fetch({"url": "https://x.com/a.pdf"})
    assert chamadas == [] and out["error"] == "js_required"


@pytest.mark.asyncio
async def test_render_falhou_fica_o_direto_com_o_motivo(monkeypatch, aj):
    ex = _executor()
    direto = FetchedPage(title="t", text="Overall progress", truncated=False, url="u", casca="9 elementos vazios")

    async def fake_fetch(url, *, max_chars=None):
        return direto

    monkeypatch.setattr(ex, "fetch", fake_fetch)
    _render_fake(monkeypatch, FetchError("transient", "O render passou do prazo"))
    out = await ex._web_fetch({"url": "https://portwatch-vi.xyz/"})
    assert "Overall progress" in out["text"] and out["render_falhou"].startswith("transient")


@pytest.mark.asyncio
async def test_render_mais_pobre_que_o_direto_e_descartado(monkeypatch, aj):
    # Site que barra o headless devolve um aviso curto: fica a página direta.
    ex = _executor()
    direto = FetchedPage(title="t", text="matéria " * 300, truncated=False, url="u", casca="x")

    async def fake_fetch(url, *, max_chars=None):
        return direto

    monkeypatch.setattr(ex, "fetch", fake_fetch)
    _render_fake(monkeypatch, FetchedPage(title="t", text="Verifique que você é humano.", truncated=False, url="u"))
    out = await ex._web_fetch({"url": "https://noticias.example.com/"})
    assert "matéria" in out["text"] and "via" not in out and "menos texto" in out["render_descartado"]


@pytest.mark.asyncio
async def test_pagina_normal_nao_renderiza(monkeypatch, aj):
    ex = _executor()

    async def fake_fetch(url, *, max_chars=None):
        return FetchedPage(title="t", text="matéria inteira", truncated=False, url="u")

    monkeypatch.setattr(ex, "fetch", fake_fetch)
    chamadas = _render_fake(monkeypatch, FetchedPage(title="t", text="x", truncated=False, url="u"))
    out = await ex._web_fetch({"url": "https://g1.globo.com/a"})
    assert chamadas == [] and "via" not in out


@pytest.mark.asyncio
async def test_desligado_nao_sobe(monkeypatch, aj):
    aj.casca_sobe = False
    ex = _executor()

    async def fake_fetch(url, *, max_chars=None):
        return FetchedPage(title="t", text="casca", truncated=False, url="u", casca="12 vazios")

    monkeypatch.setattr(ex, "fetch", fake_fetch)
    chamadas = _render_fake(monkeypatch, FetchedPage(title="t", text="x", truncated=False, url="u"))
    await ex._web_fetch({"url": "https://portwatch-vi.xyz/"})
    assert chamadas == []


@pytest.mark.asyncio
async def test_via_render_explicita(monkeypatch, aj):
    ex = _executor()
    chamadas = _render_fake(monkeypatch, FetchedPage(title="t", text="Leader: CGBJ", truncated=False, url="u"))
    out = await ex._web_fetch({"url": "https://portwatch-vi.xyz/", "via": "render"})
    assert chamadas and out["via"] == "render" and "Leader: CGBJ" in out["text"]
    # Cache: a segunda leitura não pede outro render.
    await ex._web_fetch({"url": "https://portwatch-vi.xyz/", "via": "render"})
    assert len(chamadas) == 1


# ── cliente do serviço ──────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_host_privado_nem_chega_ao_servico(monkeypatch):
    async def privado(host):
        return True

    monkeypatch.setattr(render_mod, "_host_is_private", privado)

    class _Explode:
        def __init__(self, *a, **k):
            raise AssertionError("não devia chamar o serviço")

    monkeypatch.setattr(render_mod.httpx, "AsyncClient", _Explode)
    r = await render_mod.fetch_rendered("http://neo-core:8000/admin", max_chars=8000, aj=_Aj())
    assert isinstance(r, FetchError) and r.error == "blocked_private"


class _Resp:
    def __init__(self, status, dados):
        self.status_code = status
        self._dados = dados
        self.text = str(dados)

    def json(self):
        return self._dados


def _cliente(resp):
    class _C:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json):
            _C.pedido = (url, json)
            return resp

    return _C


@pytest.mark.asyncio
async def test_servico_devolve_o_dom_e_vira_pagina(monkeypatch):
    async def publico(host):
        return False

    monkeypatch.setattr(render_mod, "_host_is_private", publico)
    monkeypatch.setattr(render_mod, "_base_url", lambda: "http://neo-browser-agent:5100")
    cliente = _cliente(_Resp(200, {"html": _DOM, "bytes": len(_DOM), "elapsed_ms": 3500}))
    monkeypatch.setattr(render_mod.httpx, "AsyncClient", cliente)
    r = await render_mod.fetch_rendered("https://portwatch-vi.xyz/", max_chars=8000, aj=_Aj())
    assert isinstance(r, FetchedPage) and "Leader: CGBJ" in r.text
    url, corpo = cliente.pedido
    assert url == "http://neo-browser-agent:5100/render"
    assert corpo["wait_ms"] == 8000 and corpo["lang"] == "pt-BR,pt,en"


@pytest.mark.asyncio
@pytest.mark.parametrize("status,codigo,esperado", [
    (504, "timeout", "transient"), (403, "blocked_private", "blocked_private"), (502, "fetch_failed", "fetch_failed"),
])
async def test_erro_do_servico_classificado(monkeypatch, status, codigo, esperado):
    async def publico(host):
        return False

    monkeypatch.setattr(render_mod, "_host_is_private", publico)
    monkeypatch.setattr(render_mod, "_base_url", lambda: "http://x")
    resp = _Resp(status, {"detail": {"error": codigo, "message": "m"}})
    monkeypatch.setattr(render_mod.httpx, "AsyncClient", _cliente(resp))
    r = await render_mod.fetch_rendered("https://a.com/", max_chars=8000, aj=_Aj())
    assert isinstance(r, FetchError) and r.error == esperado


@pytest.mark.asyncio
async def test_desligado_responde_erro_sem_chamar(monkeypatch):
    a = _Aj()
    a.ligado = False
    r = await render_mod.fetch_rendered("https://a.com/", max_chars=8000, aj=a)
    assert isinstance(r, FetchError) and "desligada" in r.message
