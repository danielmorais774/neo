"""Busca que já lê (docs/busca-rapida-paralela-e-suficiencia-plan.md, F3).

Sem rede: backends e leitura de página trocados por dublês.
"""

import asyncio
import time

import pytest

from modules.web_search.backends import SearchResult
from modules.web_search.executor import WebSearchExecutor
from modules.web_search.fetch import FetchedPage, FetchError
from modules.web_search.leitura_na_busca import (
    consultas_do_pedido,
    escolher_para_ler,
    fundir_por_posicao,
    trecho_pela_consulta,
)


def _r(url, title="t"):
    return SearchResult(title=title, url=url, snippet=f"trecho de {url}")


class _PorConsulta:
    """Backend que responde conforme a consulta."""

    name = "searxng"

    def __init__(self, tabela, espera=0.0):
        self.tabela = tabela
        self.espera = espera
        self.consultas: list[str] = []
        self.em_voo = 0
        self.pico = 0

    async def search(self, query, *, recency, category, n):
        self.consultas.append(query)
        self.em_voo += 1
        self.pico = max(self.pico, self.em_voo)
        try:
            await asyncio.sleep(self.espera)
        finally:
            self.em_voo -= 1
        return list(self.tabela.get(query, []))[:n]


@pytest.fixture(autouse=True)
def _sem_filtro_de_pertinencia(monkeypatch):
    from modules.web_search import executor as _ex

    monkeypatch.setattr(_ex, "_tirar_fora_do_tema", lambda results, query, category: 0)


def _executor(backend, paginas=None, espera_pagina=0.0, esperas=None):
    ex = WebSearchExecutor()
    ex.backends = [backend]
    ex._disponiveis = {"searxng": backend}
    lidas: list[str] = []

    async def fetch(url, *, max_chars=None):
        lidas.append(url)
        await asyncio.sleep((esperas or {}).get(url, espera_pagina))
        texto = (paginas or {}).get(url)
        if texto is None:
            return FetchError("blocked_origin", "403")
        return FetchedPage(title=f"título {url}", text=texto, truncated=False, url=url)

    ex.fetch = fetch
    ex.lidas = lidas
    return ex


# ── peças ──────────────────────────────────────────────────────────────────
def test_consultas_juntam_query_sem_repetir_e_com_teto():
    args = {"query": "chuva Sobral", "consultas": ["Chuva  Sobral", "previsão Sobral hoje", "x", "y"]}
    assert consultas_do_pedido(args, 3) == ["chuva Sobral", "previsão Sobral hoje", "x"]
    assert consultas_do_pedido({"query": "a", "consultas": "b"}, 3) == ["a", "b"]


def test_fusao_sobe_a_url_que_aparece_em_varias_consultas():
    p1 = {"results": [{"url": "u1"}, {"url": "u2"}, {"url": "u3"}], "backend": "searxng"}
    p2 = {"results": [{"url": "u3"}, {"url": "u4"}], "backend": "ddgs"}
    fundido = fundir_por_posicao(["a", "b"], [p1, p2], 10)
    assert [r["url"] for r in fundido["results"]][:2] == ["u3", "u1"]
    assert fundido["backend"] == "searxng,ddgs"
    assert fundido["consultas"] == ["a", "b"]


def test_fusao_com_uma_consulta_falhando_mantem_a_outra():
    p1 = {"error": "all_backends_failed", "message": "fora"}
    p2 = {"results": [{"url": "u1"}], "backend": "ddgs"}
    fundido = fundir_por_posicao(["a", "b"], [p1, p2], 5)
    assert [r["url"] for r in fundido["results"]] == ["u1"]
    assert fundido["consultas_falharam"] == ["a: fora"]
    todas = fundir_por_posicao(["a", "b"], [p1, dict(p1)], 5)
    assert todas["error"] == "all_backends_failed"


def test_escolha_pula_arquivo_e_pdf():
    results = [
        {"url": "https://x.org/som.mp3"}, {"url": "https://x.org/doc.pdf"},
        {"url": "https://x.org/a"}, {"url": "https://y.org/b"}, {"url": "https://z.org/c"},
    ]
    assert escolher_para_ler(results, 2) == ["https://x.org/a", "https://y.org/b"]


# ── a tool ─────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_consultas_rodam_juntas_e_voltam_numa_lista():
    backend = _PorConsulta(
        {"q1": [_r("https://a.x/1"), _r("https://b.x/2")], "q2": [_r("https://b.x/2"), _r("https://c.x/3")]},
        espera=0.2,
    )
    ex = _executor(backend)
    t0 = time.monotonic()
    out = await ex.execute("web_search", {"query": "q1", "consultas": ["q2"], "ler": 0})
    assert time.monotonic() - t0 < 0.35
    assert backend.pico == 2
    assert [r["url"] for r in out["results"]][0] == "https://b.x/2"
    assert out["consultas"] == ["q1", "q2"]
    assert "paginas_lidas" not in out


@pytest.mark.asyncio
async def test_le_as_primeiras_paginas_e_corta_o_texto(monkeypatch):
    backend = _PorConsulta({"chuva": [_r("https://a.x/1"), _r("https://b.x/2"), _r("https://c.x/3")]})
    ex = _executor(backend, paginas={"https://a.x/1": "A" * 9000, "https://b.x/2": "chance de 70% às 18h"})
    out = await ex.execute("web_search", {"query": "chuva"})
    assert ex.lidas == ["https://a.x/1", "https://b.x/2"]
    lidas = {p["url"]: p for p in out["paginas_lidas"]}
    assert "chance de 70% às 18h" in lidas["https://b.x/2"]["text"]
    assert lidas["https://a.x/1"]["truncated"] is True
    assert lidas["https://a.x/1"]["text"].count("A") <= 2500
    assert "leitura" in out
    from shared.ajustes import ajustes

    assert len(str(out)) <= ajustes().tool_output.inline_max_chars


@pytest.mark.asyncio
async def test_pagina_lenta_volta_marcada_sem_segurar_a_busca(monkeypatch):
    import modules.web_search.executor as exmod
    from shared.ajustes import ajustes

    base = ajustes()
    cfg = base.model_copy(update={"web": base.web.model_copy(update={"busca_leitura_prazo_s": 1.0})})
    monkeypatch.setattr("shared.ajustes.ajustes", lambda: cfg)
    backend = _PorConsulta({"q": [_r("https://a.x/1")]})
    ex = _executor(backend, paginas={"https://a.x/1": "texto"}, espera_pagina=3.0)
    t0 = time.monotonic()
    out = await ex.execute("web_search", {"query": "q"})
    assert time.monotonic() - t0 < 2.0
    assert out["nao_lidas"][0]["motivo"].startswith("não lida a tempo")
    assert "paginas_lidas" not in out
    assert exmod  # o módulo segue importável com o ajuste trocado


@pytest.mark.asyncio
async def test_pagina_barrada_volta_com_motivo():
    backend = _PorConsulta({"q": [_r("https://a.x/1"), _r("https://b.x/2")]})
    ex = _executor(backend, paginas={"https://b.x/2": "ok"})
    out = await ex.execute("web_search", {"query": "q"})
    assert out["nao_lidas"] == [{"url": "https://a.x/1", "motivo": "blocked_origin: 403"}]
    assert [p["url"] for p in out["paginas_lidas"]] == ["https://b.x/2"]


@pytest.mark.asyncio
async def test_sem_leitura_em_ciencia_e_com_ler_zero():
    backend = _PorConsulta({"q": [_r("https://a.x/1")]})
    ex = _executor(backend, paginas={"https://a.x/1": "texto"})
    assert "paginas_lidas" not in await ex.execute("web_search", {"query": "q", "category": "science"})
    assert "paginas_lidas" not in await ex.execute("web_search", {"query": "q", "ler": 0})
    assert ex.lidas == []


@pytest.mark.asyncio
async def test_leitura_nao_suja_o_cache_da_busca():
    backend = _PorConsulta({"q": [_r("https://a.x/1")]})
    ex = _executor(backend, paginas={"https://a.x/1": "texto"})
    com_leitura = await ex.execute("web_search", {"query": "q"})
    assert "paginas_lidas" in com_leitura
    assert "paginas_lidas" not in await ex.search("q")


@pytest.mark.asyncio
async def test_midia_usa_uma_consulta_so():
    backend = _PorConsulta({"hino": [], "anthem": []})
    backend.categorias = None
    ex = _executor(backend)
    await ex.execute("web_search", {"query": "hino", "consultas": ["anthem"], "category": "images"})
    assert backend.consultas == ["hino"]


@pytest.mark.asyncio
async def test_pagina_lida_fica_anotada_no_turno(monkeypatch):
    anotadas: list[str] = []

    class _Aut:
        def note_page_read(self, url):
            anotadas.append(url)

    monkeypatch.setattr("core.authority.turn.current_authority", lambda: _Aut())
    backend = _PorConsulta({"q": [_r("https://a.x/1")]})
    ex = _executor(backend, paginas={"https://a.x/1": "texto"})
    await ex.execute("web_search", {"query": "q"})
    assert anotadas == ["https://a.x/1"]


def _prazo(monkeypatch, segundos):
    from shared.ajustes import ajustes

    base = ajustes()
    cfg = base.model_copy(update={"web": base.web.model_copy(update={"busca_leitura_prazo_s": segundos})})
    monkeypatch.setattr("shared.ajustes.ajustes", lambda: cfg)


@pytest.mark.asyncio
async def test_falha_rapida_passa_a_vaga_ao_proximo():
    backend = _PorConsulta({"q": [_r("https://a.x/1"), _r("https://b.x/2"), _r("https://c.x/3")]})
    ex = _executor(backend, paginas={"https://b.x/2": "bê", "https://c.x/3": "cê"}, esperas={"https://b.x/2": 0.1})
    out = await ex.execute("web_search", {"query": "q"})
    assert ex.lidas == ["https://a.x/1", "https://b.x/2", "https://c.x/3"]
    assert sorted(p["url"] for p in out["paginas_lidas"]) == ["https://b.x/2", "https://c.x/3"]
    assert [n["url"] for n in out["nao_lidas"]] == ["https://a.x/1"]


@pytest.mark.asyncio
async def test_sai_quando_as_paginas_pedidas_chegam():
    backend = _PorConsulta({"q": [_r("https://a.x/1"), _r("https://b.x/2")]})
    ex = _executor(backend, paginas={"https://a.x/1": "a", "https://b.x/2": "b"}, espera_pagina=0.1)
    t0 = time.monotonic()
    out = await ex.execute("web_search", {"query": "q"})
    assert time.monotonic() - t0 < 0.5
    assert len(out["paginas_lidas"]) == 2


@pytest.mark.asyncio
async def test_web_fetch_espera_a_leitura_que_estourou_o_prazo(monkeypatch):
    _prazo(monkeypatch, 0.3)
    backend = _PorConsulta({"q": [_r("https://a.x/1")]})
    ex = _executor(backend, paginas={"https://a.x/1": "texto da página"}, espera_pagina=0.8)
    out = await ex.execute("web_search", {"query": "q"})
    assert out["nao_lidas"][0]["motivo"].startswith("não lida a tempo")
    t0 = time.monotonic()
    pagina = await ex.execute("web_fetch", {"url": "https://a.x/1", "max_chars": 5})
    assert time.monotonic() - t0 < 0.7
    assert ex.lidas == ["https://a.x/1"]
    assert "texto" in pagina["text"] and "página" not in pagina["text"]


def test_trecho_pela_consulta_traz_o_paragrafo_do_assunto():
    texto = "\n".join(
        ["Bitcoin: guia completo."]
        + [f"Parágrafo institucional {i} sem o assunto da pergunta." for i in range(80)]
        + ["Cotação do bitcoin hoje: R$ 512.300,00 às 14h."]
        + [f"Rodapé {i}." for i in range(40)]
    )
    trecho, recortado = trecho_pela_consulta(texto, ["cotação bitcoin agora"], 600)
    assert recortado
    assert trecho.startswith("Bitcoin: guia completo.")
    assert "R$ 512.300,00" in trecho
    assert "[…]" in trecho
    assert len(trecho) <= 600
    curto, recortado = trecho_pela_consulta("pouco texto", ["x"], 600)
    assert (curto, recortado) == ("pouco texto", False)
