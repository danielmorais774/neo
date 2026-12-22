"""Escada de vias e detector de completude (docs/noticias-plan.md §7).

Os casos vêm das medições da VPS em 21/11: Folha inteira pelo direto, jina com 43
"Assine" no menu e a matéria inteira, Nexo com lead + "torne-se um assinante",
Gazeta com wordCount declarado. Nada aqui toca a rede.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from modules.web_search import vias
from modules.web_search.fetch import FetchedPage, FetchError
from shared.ajustes import ViasDeAcesso

AJ = ViasDeAcesso()


def _pagina(n: int, *, fim: str = "", inicio: str = "", declaradas: int | None = None) -> FetchedPage:
    texto = inicio + " ".join(f"palavra{i}" for i in range(n)) + fim
    return FetchedPage(title="t", text=texto, truncated=False, url="https://x.example/a",
                       palavras_declaradas=declaradas)


# ── julgar ────────────────────────────────────────────────────────────────


def test_materia_inteira_e_completa():
    assert vias.julgar(_pagina(600), AJ).status == "completo"


def test_assine_no_menu_nao_e_paywall():
    menu = "Assine Assine já Assine o jornal " * 43
    v = vias.julgar(_pagina(900, inicio=menu), AJ)
    assert v.status == "completo"


def test_lead_com_torne_se_assinante_no_fim_e_parcial():
    v = vias.julgar(_pagina(200, fim=" Para continuar lendo, torne-se um assinante."), AJ)
    assert v.status == "parcial"
    assert "paywall" in v.motivo


def test_nexo_frase_de_corte_no_meio_e_rodape_depois_e_parcial():
    """O jina do Nexo real: lead, a frase de corte e 530 palavras de rodapé."""
    rodape = " VEJA TAMBÉM EXPRESSO O que é ajuste fiscal SAIBA MAIS" * 60
    pagina = _pagina(239, fim=" Para continuar lendo, torne-se um assinante." + rodape)
    v = vias.julgar(pagina, AJ)
    assert v.status == "parcial"
    assert "para continuar lendo" in v.motivo


def test_folha_frases_de_menu_no_meio_com_materia_inteira_e_completo():
    """O jina da Folha real: 'exclusivo para assinantes' e 'já é assinante' soltos
    pela página, e a matéria inteira."""
    chamadas = " Já é assinante? Faça login. Conteúdo exclusivo para assinantes."
    texto = _pagina(140, fim=chamadas).text + " " + _pagina(800).text
    v = vias.julgar(FetchedPage(title="t", text=texto, truncated=False, url="u"), AJ)
    assert v.status == "completo"


def test_frase_de_menu_no_fim_e_parcial():
    v = vias.julgar(_pagina(400, fim=" Conteúdo exclusivo para assinantes."), AJ)
    assert v.status == "parcial"


def test_bem_menos_que_o_declarado_e_parcial():
    v = vias.julgar(_pagina(300, declaradas=535), AJ)
    assert v.status == "parcial"
    assert "535" in v.motivo


def test_igual_ao_declarado_e_completo():
    assert vias.julgar(_pagina(535, declaradas=535), AJ).status == "completo"


def test_erro_e_texto_minimo():
    assert vias.julgar(FetchError("js_required", "sem texto"), AJ).status == "falhou"
    assert vias.julgar(_pagina(30), AJ).status == "falhou"
    assert vias.julgar(_pagina(120), AJ).status == "parcial"


# ── escada ────────────────────────────────────────────────────────────────


class _Memoria:
    def __init__(self, lembrado=None):
        self.lembrado = lembrado
        self.gravado: list[dict] = []

    async def ler(self, host):
        return self.lembrado

    async def gravar(self, host, **kw):
        self.gravado.append({"host": host, **kw})


def _vias_falsas(monkeypatch, respostas: dict):
    chamadas: list[str] = []

    async def _executar(via, url, aj):
        chamadas.append(via)
        return respostas[via]

    monkeypatch.setattr(vias, "_executar", _executar)
    return chamadas


@pytest.mark.asyncio
async def test_direto_parcial_e_jina_completo(monkeypatch):
    chamadas = _vias_falsas(monkeypatch, {
        "direto": _pagina(200, fim=" Já é assinante? Faça login."),
        "jina": _pagina(800),
    })
    mem = _Memoria()

    leitura = await vias.ler_artigo("https://jornal.example/m", memoria=mem, aj=AJ)

    assert leitura.via == "jina" and leitura.veredito.status == "completo"
    assert chamadas == ["direto", "jina"]
    assert mem.gravado[0]["via"] == "jina" and mem.gravado[0]["direto_testado"] is True


@pytest.mark.asyncio
async def test_via_lembrada_vem_primeiro(monkeypatch):
    chamadas = _vias_falsas(monkeypatch, {"jina": _pagina(800), "direto": _pagina(800)})
    ontem = datetime.utcnow() - timedelta(days=1)
    mem = _Memoria({"via": "jina", "falhas_seguidas": 0, "direto_testado_em": ontem})

    leitura = await vias.ler_artigo("https://jornal.example/m", memoria=mem, aj=AJ)

    assert chamadas == ["jina"]
    assert leitura.via == "jina"
    assert mem.gravado[0]["direto_testado"] is False


@pytest.mark.asyncio
async def test_volta_ao_direto_depois_de_14_dias(monkeypatch):
    chamadas = _vias_falsas(monkeypatch, {"jina": _pagina(800), "direto": _pagina(800)})
    antigo = datetime.utcnow() - timedelta(days=20)
    mem = _Memoria({"via": "jina", "falhas_seguidas": 0, "direto_testado_em": antigo})

    leitura = await vias.ler_artigo("https://jornal.example/m", memoria=mem, aj=AJ)

    assert chamadas == ["direto"]
    assert leitura.via == "direto"


@pytest.mark.asyncio
async def test_falhas_seguidas_ignoram_a_via_lembrada(monkeypatch):
    chamadas = _vias_falsas(monkeypatch, {
        "direto": FetchError("blocked_origin", "403"), "jina": _pagina(800),
    })
    hoje = datetime.utcnow()
    mem = _Memoria({"via": "jina", "falhas_seguidas": 2, "direto_testado_em": hoje})

    await vias.ler_artigo("https://jornal.example/m", memoria=mem, aj=AJ)

    assert chamadas == ["direto", "jina"]  # a ordem padrão, não "jina" primeiro


@pytest.mark.asyncio
async def test_desligada_so_por_override(monkeypatch):
    chamadas = _vias_falsas(monkeypatch, {
        "direto": FetchError("js_required", "x"), "jina": FetchError("fetch_failed", "x"),
        "wayback": _pagina(800), "archive": _pagina(800),
    })

    leitura = await vias.ler_artigo("https://jornal.example/m", aj=AJ)
    assert "wayback" not in chamadas and "archive" not in chamadas
    assert leitura.veredito.status == "falhou"
    assert "direto" in leitura.veredito.motivo and "jina" in leitura.veredito.motivo

    chamadas.clear()
    leitura = await vias.ler_artigo("https://jornal.example/m", override="wayback", aj=AJ)
    assert chamadas == ["wayback"] and leitura.veredito.status == "completo"


@pytest.mark.asyncio
async def test_so_manchete_nao_toca_a_rede(monkeypatch):
    chamadas = _vias_falsas(monkeypatch, {})
    mem = _Memoria()

    leitura = await vias.ler_artigo("https://nexo.example/m", override="so_manchete", memoria=mem, aj=AJ)

    assert chamadas == [] and mem.gravado == []
    assert leitura.via == "so_manchete" and leitura.pagina is None


@pytest.mark.asyncio
async def test_sem_completo_fica_o_maior_parcial(monkeypatch):
    _vias_falsas(monkeypatch, {
        "direto": _pagina(120),
        "jina": _pagina(250, fim=" Para continuar lendo, torne-se assinante."),
    })

    leitura = await vias.ler_artigo("https://nexo.example/m", aj=AJ)

    assert leitura.via == "jina" and leitura.veredito.status == "parcial"


def test_limpeza_do_jina():
    bruto = (
        "Title: Caso Master\nURL Source: https://x\nMarkdown Content:\n"
        "![img](https://x/i.png) O ministro [André](https://x/a) disse https://x/b que sim.\n\n\n\nFim."
    )
    titulo, texto = vias._limpar_jina(bruto)
    assert titulo == "Caso Master"
    assert texto == "O ministro André disse que sim.\n\nFim."


# ── web_fetch: sem `via`, nada muda ───────────────────────────────────────


@pytest.mark.asyncio
async def test_web_fetch_sem_via_e_o_de_sempre(monkeypatch):
    from modules.web_search.executor import WebSearchExecutor

    ex = WebSearchExecutor.__new__(WebSearchExecutor)
    pagina = _pagina(300)

    async def _fetch(url, *, max_chars=None):
        return pagina

    async def _nao_chamar(*a, **k):
        raise AssertionError("sem via não pode subir a escada")

    ex.fetch = _fetch
    ex.fetch_por_via = _nao_chamar
    r = await ex._web_fetch({"url": "https://x.example/a"})
    assert set(r) == {"title", "text", "truncated", "fetched_at"}

    r = await ex._web_fetch({"url": "https://x.example/a", "via": "direto"})
    assert set(r) == {"title", "text", "truncated", "fetched_at"}


@pytest.mark.asyncio
async def test_web_fetch_com_via_auto_diz_a_via(monkeypatch):
    from modules.web_search.executor import WebSearchExecutor

    ex = WebSearchExecutor.__new__(WebSearchExecutor)

    async def _por_via(url, via, *, max_chars=None):
        return _pagina(800), "jina", "completo"

    ex.fetch_por_via = _por_via
    r = await ex._web_fetch({"url": "https://x.example/a", "via": "auto"})
    assert r["via"] == "jina" and r["completude"] == "completo"
    assert r["text"].startswith("<web_content")
