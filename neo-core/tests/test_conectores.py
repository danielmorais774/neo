"""F10 — conectores da pesquisa: Openverse (imagem com licença) e dados oficiais (BCB/IBGE).

Sem rede: as APIs são trocadas por respostas gravadas (formato real medido em 02/12/2026).
"""

from __future__ import annotations

from decimal import Decimal

import httpx
import pytest

from core.conectores import CONECTORES_TOOLS, dados_oficiais as do, openverse, tools as T
from shared.ajustes import Conectores


def _aj(**kw):
    return Conectores(**{"openverse": True, "dados_oficiais": True, **kw})


@pytest.fixture
def ligado(monkeypatch):
    monkeypatch.setattr(T, "_aj", lambda: _aj())


# ── dados oficiais ─────────────────────────────────────────────────────────────


def _cliente(respostas: dict[str, object]):
    """AsyncClient cujo transporte devolve o JSON pelo trecho da URL."""

    def handler(req: httpx.Request) -> httpx.Response:
        for trecho, corpo in respostas.items():
            if trecho in str(req.url):
                if corpo is None:
                    return httpx.Response(404, json={"error": "endpoint not found!"})
                if isinstance(corpo, int):
                    return httpx.Response(corpo)
                return httpx.Response(200, json=corpo)
        raise AssertionError(f"URL inesperada: {req.url}")

    real = httpx.AsyncClient

    def fabrica(*a, **kw):
        kw["transport"] = httpx.MockTransport(handler)
        return real(*a, **kw)

    return fabrica


_CAB = {"NC": "Nível Territorial (Código)", "V": "Valor"}


def _sidra(*pares):
    return [_CAB] + [{"V": v, "D3C": m.replace("-", "")} for m, v in pares]


@pytest.mark.asyncio
async def test_ipca_de_outubro_vem_com_valor_unidade_fonte_e_conferido_nas_duas(monkeypatch):
    monkeypatch.setattr(do.httpx, "AsyncClient", _cliente({
        "bcdata.sgs.433": [{"data": "01/10/2025", "valor": "0.09"}],
        "apisidra": _sidra(("2025-10", "0.09")),
    }))
    r = await do.consultar(do.serie_por_nome("ipca"), "2025-10", prazo_s=5, pontos_max=24, user_agent="t")
    assert r["ok"] and r["estado_conferencia"] == "conferido"
    assert r["valores"] == [{"periodo": "2025-10", "valor": "0.09", "texto": "0,09% no mês"}]
    assert r["unidade"] == "% no mês"
    assert {f["nome"].split(" (")[0] for f in r["fontes"]} == {"Banco Central do Brasil", "IBGE"}


@pytest.mark.asyncio
async def test_valores_diferentes_entre_bcb_e_ibge_saem_os_dois_sem_escolher(monkeypatch):
    monkeypatch.setattr(do.httpx, "AsyncClient", _cliente({
        "bcdata.sgs.433": [{"data": "01/10/2025", "valor": "0.09"}],
        "apisidra": _sidra(("2025-10", "0.10")),
    }))
    r = await do.consultar(do.serie_por_nome("ipca"), "2025-10", prazo_s=5, pontos_max=24, user_agent="t")
    assert r["estado_conferencia"] == "divergente"
    assert r["divergencias"] == [{"periodo": "2025-10", "bcb": "0.09", "ibge": "0.10"}]
    assert "DIFERENTES" in r["conferencia"]


@pytest.mark.asyncio
async def test_ibge_fora_do_ar_usa_o_bcb_e_diz_que_e_uma_fonte_so(monkeypatch):
    monkeypatch.setattr(do.httpx, "AsyncClient", _cliente({
        "bcdata.sgs.433": [{"data": "01/10/2025", "valor": "0.09"}],
        "apisidra": 503,
    }))
    r = await do.consultar(do.serie_por_nome("ipca"), "2025-10", prazo_s=5, pontos_max=24, user_agent="t")
    assert r["ok"] and r["estado_conferencia"] == "uma_fonte"
    assert r["fontes_que_falharam"] and "IBGE" in r["fontes_que_falharam"][0]


@pytest.mark.asyncio
async def test_serie_so_do_bcb_nao_consulta_o_ibge(monkeypatch):
    monkeypatch.setattr(do.httpx, "AsyncClient", _cliente({"bcdata.sgs.189": [{"data": "01/11/2026", "valor": "1.24"}]}))
    r = await do.consultar(do.serie_por_nome("igpm"), None, prazo_s=5, pontos_max=24, user_agent="t")
    assert r["valores"][0]["texto"] == "1,24% no mês" and len(r["fontes"]) == 1


@pytest.mark.asyncio
async def test_periodo_ainda_nao_publicado_diz_o_ultimo_e_nao_estima(monkeypatch):
    monkeypatch.setattr(do.httpx, "AsyncClient", _cliente({
        "dataInicial": None,
        "ultimos/1": [{"data": "01/10/2026", "valor": "0.14"}],
        "apisidra": [_CAB],
    }))
    r = await do.consultar(do.serie_por_nome("ipca"), "2099-01", prazo_s=5, pontos_max=24, user_agent="t")
    assert not r["ok"] and "não tem valor publicado" in r["erro"]
    assert r["ultimo_publicado"] == {"periodo": "2026-10", "texto": "0,14% no mês"}
    assert "não estime" in r["proximo_passo"]


@pytest.mark.asyncio
async def test_as_duas_fontes_fora_do_ar_nao_inventa_numero(monkeypatch):
    monkeypatch.setattr(do.httpx, "AsyncClient", _cliente({"bcdata": 500, "apisidra": 500}))
    r = await do.consultar(do.serie_por_nome("ipca"), "2025-10", prazo_s=5, pontos_max=24, user_agent="t")
    assert not r["ok"] and r["erro"] == "as fontes oficiais não responderam"
    assert "Não invente" in r["proximo_passo"]


@pytest.mark.asyncio
async def test_intervalo_maior_que_o_teto_devolve_os_mais_recentes_e_avisa(monkeypatch):
    sgs = [{"data": f"01/{m:02d}/2025", "valor": str(m)} for m in range(1, 7)]
    monkeypatch.setattr(do.httpx, "AsyncClient", _cliente({"bcdata.sgs.189": sgs}))
    r = await do.consultar(do.serie_por_nome("igpm"), "2025-01..2025-06", prazo_s=5, pontos_max=3, user_agent="t")
    assert [v["periodo"] for v in r["valores"]] == ["2025-04", "2025-05", "2025-06"]
    assert "3 mais recentes" in r["aviso"]


@pytest.mark.parametrize(
    "txt,ini,fim",
    [
        ("2025-10", "2025-10-01", "2025-10-31"),
        ("2024-02", "2024-02-01", "2024-02-29"),
        ("2025-01..2025-10", "2025-01-01", "2025-10-31"),
        ("2025-10-15", "2025-10-15", "2025-10-15"),
    ],
)
def test_periodo(txt, ini, fim):
    a, b = do.intervalo(txt)
    assert (a.isoformat(), b.isoformat()) == (ini, fim)


@pytest.mark.parametrize("txt", ["outubro de 2025", "2025-13", "2025-10..2025-01", "2025-02-30"])
def test_periodo_invalido_e_recusado(txt):
    with pytest.raises(do.PeriodoInvalido):
        do.intervalo(txt)


@pytest.mark.parametrize(
    "valor,unidade,esperado",
    [
        ("0.09", "% no mês", "0,09% no mês"),
        ("4.6", "% em 12 meses", "4,60% em 12 meses"),
        ("13.75", "% ao ano", "13,75% ao ano"),
        ("5.5686", "R$ por US$", "R$ 5,5686 por US$"),
        ("-0.31", "% no mês", "-0,31% no mês"),
        ("15", "% ao ano", "15,00% ao ano"),
    ],
)
def test_texto_do_valor(valor, unidade, esperado):
    assert do.texto_valor(Decimal(valor), unidade) == esperado


def test_apelidos_da_serie():
    assert do.serie_por_nome("Selic").chave == "selic_meta"
    assert do.serie_por_nome("inflação").chave == "ipca"
    assert do.serie_por_nome("IPCA-12m") is None or do.serie_por_nome("ipca_12m").chave == "ipca_12m"
    assert do.serie_por_nome("bitcoin") is None


def test_toda_serie_do_catalogo_tem_codigo_e_unidade():
    for s in do.CATALOGO:
        assert s.sgs > 0 and s.unidade and s.descricao
        assert s.periodicidade in ("mensal", "diaria")


# ── Openverse ───────────────────────────────────────────────────────────────────

_ITEM = {
    "title": "Logo  studio kafka", "creator": "Studio Kafka", "license": "by-sa", "license_version": "4.0",
    "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
    "url": "https://upload.wikimedia.org/x/Logo.svg", "foreign_landing_url": "https://commons.wikimedia.org/p",
    "thumbnail": "https://api.openverse.org/t/", "source": "wikimedia", "width": 512, "height": 474,
}


def test_licenca_com_rotulo_e_exigencia():
    assert openverse.rotulo_licenca("by-sa", "4.0") == "CC BY-SA 4.0"
    assert openverse.rotulo_licenca("cc0", "1.0") == "CC0 1.0"
    assert openverse.rotulo_licenca("", None) == "licença não informada"
    [i] = openverse.itens_de({"results": [_ITEM]}, 5)
    assert i["licenca"] == "CC BY-SA 4.0" and "mesma licença" in i["exige"]
    assert i["titulo"] == "Logo studio kafka"
    assert i["atribuicao"].startswith("“Logo studio kafka” de Studio Kafka")
    assert "CC BY-SA 4.0" in i["atribuicao"] and "creativecommons.org" in i["atribuicao"]


def test_item_sem_arquivo_http_sai_da_lista():
    sem = {**_ITEM, "url": ""}
    assert openverse.itens_de({"results": [sem, _ITEM]}, 5)[0]["arquivo"] == _ITEM["url"]
    assert len(openverse.itens_de({"results": [sem]}, 5)) == 0


def test_nao_comercial_diz_que_so_uso_nao_comercial():
    [i] = openverse.itens_de({"results": [{**_ITEM, "license": "by-nc"}]}, 5)
    assert "NÃO comercial" in i["exige"]


@pytest.mark.asyncio
async def test_429_do_openverse_vira_erro_claro(monkeypatch):
    monkeypatch.setattr(openverse.httpx, "AsyncClient", _cliente({"openverse": 429}))
    itens, _, erro = await openverse.buscar("x", uso="qualquer", n=3, prazo_s=5, user_agent="t")
    assert not itens and "excesso de pedidos" in erro


@pytest.mark.asyncio
async def test_uso_comercial_vai_como_filtro_da_api(monkeypatch):
    vistos = []

    def handler(req):
        vistos.append(dict(req.url.params))
        return httpx.Response(200, json={"result_count": 1, "results": [_ITEM]})

    real = httpx.AsyncClient
    monkeypatch.setattr(openverse.httpx, "AsyncClient", lambda *a, **kw: real(*a, **{**kw, "transport": httpx.MockTransport(handler)}))
    itens, total, erro = await openverse.buscar("kafka", uso="comercial", n=3, prazo_s=5, user_agent="t")
    assert vistos[0]["license_type"] == "commercial" and vistos[0]["mature"] == "false"
    assert len(itens) == 1 and total == 1 and not erro


# ── tools e flags ───────────────────────────────────────────────────────────────


def test_as_duas_tools_existem_para_o_cerebro_e_por_flag(monkeypatch):
    assert {t.name for t in CONECTORES_TOOLS} == {
        "neo_imagem_licenciada", "neo_dado_oficial", "neo_codigo_trecho", "neo_codigo_versoes"
    }
    monkeypatch.setattr(T, "_aj", lambda: _aj(openverse=False))
    assert [t.name for t in T.tools_ligadas()] == ["neo_dado_oficial"]
    monkeypatch.setattr(T, "_aj", lambda: _aj(dados_oficiais=False, openverse=False))
    assert T.tools_ligadas() == []


def test_o_arquivo_do_repo_nasce_com_os_dois_conectores_desligados_ou_ligados_so_apos_aceite():
    # Só garante que a flag existe no modelo e é booleana; quem liga é o aceite.
    c = Conectores()
    assert c.openverse is False and c.dados_oficiais is False


@pytest.mark.asyncio
async def test_conector_desligado_recusa_e_manda_usar_a_busca(monkeypatch):
    monkeypatch.setattr(T, "_aj", lambda: _aj(dados_oficiais=False))
    r = await T.ConectoresExecutor().execute("neo_dado_oficial", {"serie": "ipca"})
    assert not r["ok"] and "desligado" in r["erro"]


@pytest.mark.asyncio
async def test_serie_desconhecida_lista_as_que_existem(ligado):
    r = await T.ConectoresExecutor().execute("neo_dado_oficial", {"serie": "bitcoin"})
    assert not r["ok"] and "ipca" in r["series"] and "web_search" in r["proximo_passo"]


@pytest.mark.asyncio
async def test_periodo_invalido_volta_erro_e_nao_excecao(ligado):
    r = await T.ConectoresExecutor().execute("neo_dado_oficial", {"serie": "ipca", "periodo": "ontem"})
    assert not r["ok"] and "AAAA-MM" in r["erro"]


@pytest.mark.asyncio
async def test_imagem_recusa_arquivo_que_serve_pagina_e_ordena_conferido_primeiro(ligado, monkeypatch):
    from modules.web_search import formato

    itens = [
        {"titulo": "a", "arquivo": "https://x/a.jpg"},
        {"titulo": "b", "arquivo": "https://x/b.jpg"},
        {"titulo": "c", "arquivo": "https://x/c"},
    ]

    async def conferir(url, *, esperada=None, prazo_s=6.0, n_bytes=512):
        return {
            "https://x/a.jpg": formato.Formato("recusado", "text/html", "página"),
            "https://x/b.jpg": formato.Formato("conferido", "image/jpeg"),
            "https://x/c": formato.Formato("nao_conferido", "", "HTTP 403"),
        }[url]

    monkeypatch.setattr(formato, "conferir", conferir)
    saida = await T.ConectoresExecutor()._conferir(itens, _aj())
    assert [i["titulo"] for i in saida] == ["b", "c"]
    assert saida[0]["formato_conferido"] == "image/jpeg" and saida[1]["formato_conferido"] == "não conferido"


@pytest.mark.asyncio
async def test_imagem_com_api_fora_nao_afirma_licenca(ligado, monkeypatch):
    async def buscar(*a, **kw):
        return [], 0, "ConnectError: x"

    monkeypatch.setattr(openverse, "buscar", buscar)
    r = await T.ConectoresExecutor().execute("neo_imagem_licenciada", {"consulta": "gato"})
    assert not r["ok"] and "Não afirme licença" in r["proximo_passo"]


# ── câmbio PTAX além do dólar (fai_20261211_bjyx) ───────────────────────────
#
# Sessão e137b84e (11/12): "quanto tá o dólar e o euro hoje em reais?" levou 7 rodadas,
# repetiu o dólar e respondeu "não consegui confirmar o euro": o catálogo só tinha o
# dólar. Os códigos do SGS foram conferidos contra a API PTAX (Olinda) em 11/12.

_PTAX = {
    "euro_ptax": 21619, "iene_ptax": 21621, "libra_ptax": 21623, "franco_suico_ptax": 21625,
    "coroa_dinamarquesa_ptax": 21627, "coroa_norueguesa_ptax": 21629, "coroa_sueca_ptax": 21631,
    "dolar_australiano_ptax": 21633, "dolar_canadense_ptax": 21635,
}


@pytest.mark.parametrize("chave,sgs", sorted(_PTAX.items()))
def test_moedas_da_ptax_no_catalogo_e_no_enum_da_tool(chave, sgs):
    s = do.serie_por_nome(chave)
    assert s is not None and s.sgs == sgs and s.periodicidade == "diaria" and s.sidra is None
    assert s.unidade.startswith("R$ por ") and "venda" in s.nome
    schema = next(t for t in CONECTORES_TOOLS if t.name == "neo_dado_oficial")
    assert chave in schema.parameters["serie"].enum


@pytest.mark.parametrize("apelido,chave", [
    ("euro", "euro_ptax"), ("EUR", "euro_ptax"), ("libra", "libra_ptax"), ("Libra Esterlina", "libra_ptax"),
    ("iene", "iene_ptax"), ("franco suíço", "franco_suico_ptax"), ("dólar canadense", "dolar_canadense_ptax"),
    ("dólar", "dolar_ptax"), ("usd", "dolar_ptax"),
])
def test_apelidos_das_moedas(apelido, chave):
    assert do.serie_por_nome(apelido).chave == chave


@pytest.mark.asyncio
async def test_euro_sai_do_sgs_com_a_unidade_em_reais(monkeypatch):
    vistos = []

    async def falso(cli, url, params=None):
        vistos.append(url)
        return [{"data": "09/12/2026", "valor": "6.1867000"}]

    monkeypatch.setattr(do, "_get_json", falso)
    r = await do.consultar(do.serie_por_nome("euro"), "2026-12-09", prazo_s=5, pontos_max=24, user_agent="t")
    assert r["ok"] and r["chave"] == "euro_ptax"
    assert r["valores"] == [{"periodo": "2026-12-09", "valor": "6.1867000", "texto": "R$ 6,1867 por euro"}]
    assert vistos == [do.SGS_URL.format(codigo=21619)]
