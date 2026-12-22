"""Busca rápida F5: busca sem fonte nova, ganho por chamada e teto da pergunta.

docs/busca-rapida-paralela-e-suficiencia-plan.md §F5. Na régua de 10/12 (F3, no
gpt-6-luna) o P7 ("qual a cotação do bitcoin agora?") e o P11 ("quanto custa o
iPhone 17 no Brasil?") bateram as 12 rodadas, ~45 s cada:

* P7: 10 buscas que voltavam com o mesmo punhado de sites, cada vez numa versão de
  idioma diferente da página. Só 1 das 10 repetiu as URLs; por site, 5 das 10;
* P11: a mesma página consultada 4 vezes com ``grep`` em forma de regex numa saída
  do servidor, onde o grep era literal. 3 voltaram vazias.

O que estes testes fixam:

* o site de uma URL e a busca sem fonte nova, com as URLs gravadas do caso de
  origem (session-b8a91f73) e do P7;
* a leitura que roda sem trazer nada (erro, vazia, sem fonte nova) conta como
  chamada sem ganho, e a rodada com só isso soma na sequência sem avanço; fora das
  leituras nada muda;
* o teto de rodadas com leitura da web vale só para pergunta, conta rodada e não
  chamada (o lote de buscas em paralelo vale uma rodada);
* o grep das saídas do servidor aceita os termos separados por ``|``;
* o ``AgentExecutor`` conta do mesmo jeito.
"""

from __future__ import annotations

import pytest

from core.agent.repeticao import (
    AVISO_FIM_POR_TETO_WEB,
    busca_sem_fonte_nova,
    ganho_da_chamada,
    leitura_da_web,
    leitura_vazia,
    site_da_url,
)
from core.workbench.saidas_servidor import _recortar, _termos_do_grep
from core.workbench.tools import WORKBENCH_TOOLS
from modules.desktop.ai_service import AIService, _EstadoDoLaco, _pedido_e_pergunta
from modules.web_search.tools import WEB_SEARCH_TOOLS
from shared import ToolCall, ToolResult
from shared.ajustes import ajustes
from shared.types import Message, MessageRole

_WEB = WEB_SEARCH_TOOLS[0]
_FETCH = next(t for t in WEB_SEARCH_TOOLS if t.name == "web_fetch")
_OUTPUT = next(t for t in WORKBENCH_TOOLS if t.name == "output_query")
_LEITURAS = ajustes().cerebro.paralelo_tools


# ── o site de uma URL ────────────────────────────────────────────────────────

@pytest.mark.parametrize("url,site", [
    ("https://br.investing.com/crypto/bitcoin", "investing.com"),
    ("https://www.investing.com/crypto/bitcoin", "investing.com"),
    ("https://www.amazon.com.br/dp/B0FQHPGWXV?tag=x", "amazon.com.br"),
    ("https://previsao.inmet.gov.br/", "inmet.gov.br"),
    ("https://www.ce.gov.br/funceme/", "ce.gov.br"),
    ("https://news.bbc.co.uk/a", "bbc.co.uk"),
    ("https://www.binance.tr/en/price/btc", "binance.tr"),
    ("https://coinmarketcap.com/", "coinmarketcap.com"),
    ("http://10.0.0.1:8000/x", "10.0.0.1"),
    ("não é url", None),
    ("", None),
])
def test_site_da_url(url, site):
    assert site_da_url(url) == site


# ── busca sem fonte nova, com as URLs gravadas ───────────────────────────────

#: session-b8a91f73 (o caso de origem): as 3 buscas distintas da interação 2.
_ORIGEM = [
    [
        "https://www.climatempo.com.br/previsao-do-tempo/agora/cidade/5805/belacruz-ce",
        "https://www.ce.gov.br/funceme/",
        "https://www.climatempo.com.br/previsao-do-tempo/fim-de-semana/cidade/5179/cruz-ce",
        "https://previsao.inmet.gov.br/",
        "https://www.instagram.com/portalbelacruz/?hl=de",
    ],
    [
        "https://www.climatempo.com.br/previsao-do-tempo/fim-de-semana/cidade/5179/cruz-ce",
        "https://www.ce.gov.br/funceme/",
        "https://www.climatempo.com.br/previsao-do-tempo",
        "https://previsao.inmet.gov.br/",
        "https://www.instagram.com/portalbelacruz/?hl=de",
    ],
    [
        "https://www.agrolink.com.br/regional/ce/bela-cruz/tempo",
        "https://www.climatempo.com.br/previsao-do-tempo/agora/cidade/5805/belacruz-ce",
        "https://www.ce.gov.br/funceme/",
        "https://www.climatempo.com.br/previsao-do-tempo/fim-de-semana/cidade/5179/cruz-ce",
        "https://www.meteored.com.br/morrinhos_ceara-l113631.htm",
    ],
]

#: P7 da régua F3 (10/12): as 10 buscas do bitcoin, na ordem.
_P7 = [
    ["https://br.tradingview.com/symbols/BTCUSD/", "https://br.investing.com/crypto/bitcoin/btc-usd",
     "https://www.coingecko.com/pt-br/moedas/bitcoin", "https://www.tradingview.com/symbols/BTCUSD/",
     "https://www.binance.com/en/trade/BTC_USDT"],
    ["https://br.investing.com/crypto/bitcoin", "https://www.coingecko.com/en/coins/bitcoin",
     "https://br.tradingview.com/symbols/BTCBRL/", "https://www.binance.com/ru/price/bitcoin",
     "https://coinmarketcap.com/currencies/bitcoin/"],
    ["https://br.investing.com/crypto/bitcoin", "https://coinmarketcap.com/pt-br/currencies/bitcoin/",
     "https://bitnoticias.com.br/mercado/preco-do-bitcoin-hoje", "https://btc.tokenview.io/en/address/x",
     "https://www.coinglass.com/LiquidationHeatMap/BTC"],
    ["https://www.coingecko.com/pt-br/moedas/bitcoin", "https://www.coingecko.com/en/currencies/btc",
     "https://coinmarketcap.com/currencies/bitcoin/", "https://tr.investing.com/crypto/bitcoin/chart",
     "https://tr.tradingview.com/symbols/BTCUSDT.P/"],
    ["https://coinmarketcap.com/", "https://coinmarketcap.com/currencies/bitcoin/",
     "https://www.coingecko.com/en/coins/bitcoin", "https://www.binance.com/en/price/bitcoin",
     "https://www.coindesk.com/price/bitcoin"],
    ["https://coinmarketcap.com/currencies/bitcoin/", "https://www.coingecko.com/en/coins/bitcoin",
     "https://finance.yahoo.com/quote/BTC-USD/", "https://www.binance.com/en/price/bitcoin",
     "https://www.binance.tr/en/price/btc"],
    ["https://coinmarketcap.com/pt-br/currencies/bitcoin/", "https://br.investing.com/crypto/bitcoin",
     "https://www.binance.com/ru/price/bitcoin", "https://capitalistas.com.br/cotacao-do-bitcoin-hoje/",
     "https://portaldobitcoin.uol.com.br/valor-do-bitcoin"],
    ["https://www.coingecko.com/", "https://www.investing.com/crypto/bitcoin",
     "https://coinmarketcap.com/currencies/bitcoin/", "https://dolar.app.br/cotacoes/the-graph/",
     "https://www.coingecko.com/en/coins/celo"],
    ["https://br.investing.com/crypto/bitcoin", "https://www.coingecko.com/",
     "https://coinmarketcap.com/pt-br/currencies/bitcoin/", "https://www.tradingview.com/symbols/BTCUSD/",
     "https://www.coinglass.com/LiquidationHeatMap/BTC"],
    ["https://www.binance.com/ru/price/bitcoin", "https://coinmarketcap.com/pt-br/currencies/bitcoin/",
     "https://www.coindesk.com/markets/2026/12/10/bitcoin-falls", "https://bitaps.com/bc1q3p87",
     "https://www.financebr.com/382000-BTC-to-NGN"],
]


def _sem_fonte_nova(buscas):
    cfg = ajustes().cerebro
    vistos: set[str] = set()
    return [
        i for i, urls in enumerate(buscas, start=1)
        if busca_sem_fonte_nova(urls, vistos, cfg.repeticao_sobreposicao, cfg.repeticao_novos_min)
    ]


def test_caso_de_origem_a_segunda_busca_nao_traz_fonte_nova():
    # A 2ª busca (rodada 3 do caso) voltou com os mesmos 4 sites. A 3ª trouxe a
    # Agrolink e a Meteored, e a Agrolink foi lida depois: essa trouxe fonte nova.
    assert _sem_fonte_nova(_ORIGEM) == [2]


def test_p7_metade_das_buscas_do_bitcoin_nao_traz_fonte_nova():
    # Por URL, só a 9ª repetia o conjunto. Por site, 5 das 10.
    assert _sem_fonte_nova(_P7) == [2, 4, 5, 8, 9]


def test_primeira_busca_nunca_e_sem_fonte_nova():
    vistos: set[str] = set()
    assert busca_sem_fonte_nova(["https://a.com/1"], vistos, 0.0, 99) is None
    assert vistos == {"a.com"}


def test_sites_repetidos_na_mesma_lista_contam_uma_vez():
    vistos = {"a.com"}
    av = busca_sem_fonte_nova(["https://a.com/1", "https://www.a.com/2", "https://b.com/"], vistos, 0.5, 2)
    assert av is not None and (av.sites, av.ja_vistos, av.novos) == (2, 1, 1)


# ── ganho por chamada ────────────────────────────────────────────────────────

def _ganho(nome, args, resultado, erro=None, schema=None, vistos=None):
    return ganho_da_chamada(
        nome, args, resultado, erro, schema, leituras=_LEITURAS,
        sites_vistos=vistos if vistos is not None else set(), sobreposicao=0.6, novos_min=2,
    )


def test_fora_das_leituras_nada_muda():
    # Erro de comando no sandbox é o passo de quem depura, não falta de avanço.
    assert not _ganho("neo_bash", {"command": "x"}, None, erro="exit 1").sem_ganho


def test_leitura_com_erro_vazia_ou_ok_false_nao_traz_ganho():
    assert _ganho("web_fetch", {"url": "https://a.com"}, None, erro="403").motivo == "erro"
    assert _ganho("get_weather", {}, {"ok": False, "error": "x"}).motivo == "erro"
    assert _ganho("output_query", {"output": "o"}, {"ok": True, "text": "", "vazio": True}).motivo == "vazia"
    assert _ganho("web_search", {"query": "q"}, {"results": []}, schema=_WEB).motivo == "vazia"
    assert not _ganho("output_query", {"output": "o"}, {"ok": True, "text": "achou"}).sem_ganho


def test_pagina_aberta_anota_o_site():
    vistos: set[str] = set()
    _ganho("web_fetch", {"url": "https://www.a.com/x"}, {"text": "t"}, vistos=vistos)
    assert vistos == {"a.com"}


def test_busca_sem_fonte_nova_leva_o_aviso():
    vistos = {"a.com", "b.com"}
    g = _ganho("web_search", {"query": "q"}, {"results": [{"url": "https://a.com/2"}, {"url": "https://b.com/9"}]},
               schema=_WEB, vistos=vistos)
    assert g.sem_ganho and g.motivo == "sem_fonte_nova"
    assert "2 de 2" in g.nota


def test_leitura_vazia_pela_lista_da_assinatura():
    assert leitura_vazia({"results": []}, _WEB)
    assert not leitura_vazia({"results": [], "redirect": "x"}, _WEB)
    assert not leitura_vazia({"results": []}, None)


def test_leitura_da_web_pela_assinatura_ou_pela_url():
    assert leitura_da_web("web_search", {"query": "q"}, _WEB, _LEITURAS)
    assert leitura_da_web("web_fetch", {"url": "https://a.com"}, _FETCH, _LEITURAS)
    assert not leitura_da_web("get_weather", {"city": "x"}, None, _LEITURAS)
    assert not leitura_da_web("neo_bash", {"url": "https://a.com"}, None, _LEITURAS)


# ── pergunta ─────────────────────────────────────────────────────────────────

class _D:
    def __init__(self, **kw):
        self.__dict__.update({"speech_act": "question", "pede_arquivo": False, "conjunto": "nao", **kw})


def test_pedido_e_pergunta():
    assert _pedido_e_pergunta(_D())
    assert _pedido_e_pergunta(_D(conjunto=None))
    assert not _pedido_e_pergunta(_D(speech_act="imperative"))
    assert not _pedido_e_pergunta(_D(pede_arquivo=True))
    assert not _pedido_e_pergunta(_D(conjunto="pasta"))


# ── grep das saídas do servidor ──────────────────────────────────────────────

def test_grep_do_servidor_aceita_termos_separados_por_barra():
    # O grep que o P11 mandou três vezes, escrito como regex do sandbox.
    assert _termos_do_grep(r"R\$|preço|Preço|à vista|parcel") == ["R$", "preço", "Preço", "à vista", "parcel"]
    assert _termos_do_grep(r"8\.299") == ["8.299"]
    assert _termos_do_grep("a||b|") == ["a", "b"]
    corpo = "cabeçalho\nO preço é R$ 8.299 à vista\nfim"
    assert "8.299" in _recortar(corpo, {"grep": r"parcel|R\$"}, 100)["text"]
    vazio = _recortar(corpo, {"grep": "nada|zzz"}, 100)
    assert vazio["vazio"] is True and vazio["text"] == "" and "'zzz'" in vazio["note"]


# ── o laço cognitivo ─────────────────────────────────────────────────────────

class _Resp:
    def __init__(self, content="", tool_calls=None):
        self._content = content
        self._tc = tool_calls or []

    def get_content(self):
        return self._content

    def get_tool_calls(self):
        return self._tc


class _Provider:
    def __init__(self, responses):
        self._responses = list(responses)
        self.mesas: list[set[str] | None] = []
        self.rodadas: list[list[Message]] = []

    async def complete(self, *, messages, tools=None, **kwargs):
        self.mesas.append({t.name for t in tools} if tools else None)
        self.rodadas.append(list(messages))
        return self._responses.pop(0)


class _Executor:
    """Cada busca traz 3 sites novos; output_query não acha nada."""

    def __init__(self, sites_por_busca=None):
        self.calls: list[str] = []
        self._n = 0
        self._sites = sites_por_busca

    async def execute_tool_call(self, tool_call):
        self.calls.append(tool_call.name)
        if tool_call.name == "web_search":
            self._n += 1
            sites = self._sites[self._n - 1] if self._sites else [f"s{self._n}-{i}.com" for i in range(3)]
            # A página muda a cada busca (como a versão de idioma no P7): o conjunto
            # nunca é idêntico, só os sites se repetem.
            result = {"results": [{"url": f"https://{s}/p{self._n}", "title": s, "snippet": "x"} for s in sites]}
        elif tool_call.name == "output_query":
            result = {"ok": True, "text": "", "vazio": True, "note": "Nenhum trecho contém 'x'."}
        else:
            result = {"ok": True, "text": "página"}
        return ToolResult(tool_call_id=tool_call.id, name=tool_call.name, result=result, execution_time=0.0)


def _svc(max_rounds=12):
    svc = object.__new__(AIService)

    class _S:
        cognitive_max_tool_rounds = max_rounds
        default_max_tokens = 1024
        cognitive_stream_enabled = False
        cognitive_reasoning_enabled = False

    svc.settings = _S()
    return svc


_TETO = 4


@pytest.fixture(autouse=True)
def _teto_ligado(monkeypatch):
    """O teto da pergunta ligado nestes testes, qualquer que seja o neo.toml."""
    import modules.desktop.ai_service as ai

    base = ajustes()
    cfg = base.model_copy(update={"cerebro": base.cerebro.model_copy(update={"pergunta_rodadas_web_max": _TETO})})
    monkeypatch.setattr(ai, "ajustes", lambda: cfg)


async def _rodar(provider, executor, *, pergunta=True, tools=None, max_rounds=12):
    estado = _EstadoDoLaco("t", pergunta=pergunta)
    out = await _svc(max_rounds)._run_cognitive_tool_loop(
        provider=provider, messages=[Message(role=MessageRole.USER, content="qual a cotação do bitcoin agora?")],
        req_model=None, model_name="m", provider_name="p",
        tools=tools or [_WEB, _FETCH, _OUTPUT], tool_executor=executor, slog=None, trace=None,
        estado_do_laco=estado,
    )
    return out, estado


def _busca(i, n=1):
    return _Resp(tool_calls=[
        ToolCall(id=f"b{i}-{j}", name="web_search", arguments={"query": f"bitcoin {i} {j}"}) for j in range(n)
    ])


@pytest.mark.asyncio
async def test_pergunta_para_no_teto_de_rodadas_com_web():
    teto = _TETO
    provider = _Provider([*(_busca(i) for i in range(teto)), _Resp(content="US$ 61 mil, pela CoinMarketCap.")])
    out, estado = await _rodar(provider, _Executor())
    assert out.startswith("US$ 61 mil")
    assert estado.rodadas_web == teto
    assert provider.mesas[teto] is None
    assert provider.rodadas[teto][-1].content == AVISO_FIM_POR_TETO_WEB.format(vezes=teto)


@pytest.mark.asyncio
async def test_sem_pergunta_nao_ha_teto():
    teto = _TETO
    provider = _Provider([*(_busca(i) for i in range(teto + 2)), _Resp(content="Pronto.")])
    out, estado = await _rodar(provider, _Executor(), pergunta=False)
    assert out == "Pronto."
    assert estado.rodadas_web == teto + 2
    assert all(m is not None for m in provider.mesas[:-1])


@pytest.mark.asyncio
async def test_lote_de_buscas_conta_uma_rodada():
    teto = _TETO
    provider = _Provider([_busca(0, n=3), _Resp(content="Respondi.")])
    out, estado = await _rodar(provider, _Executor())
    assert out == "Respondi." and estado.rodadas_web == 1 < teto


@pytest.mark.asyncio
async def test_busca_sem_fonte_nova_chega_ao_modelo_com_o_aviso():
    # Os mesmos 3 sites nas duas buscas: a 2ª ainda é entregue, com o aviso.
    sites = [["a.com", "b.com", "c.com"], ["a.com", "b.com", "c.com"]]
    provider = _Provider([_busca(0), _busca(1), _Resp(content="ok")])
    await _rodar(provider, _Executor(sites))
    resultado = provider.rodadas[2][-1].content
    assert "https://a.com/p2" in resultado and "mesmos sites das anteriores" in resultado


@pytest.mark.asyncio
async def test_rodadas_de_leitura_vazia_somam_na_sequencia_sem_avanco():
    # O P11: consultas diferentes à mesma saída, todas vazias. Antes cada uma
    # contava como chamada nova e zerava a conta.
    vezes = ajustes().cerebro.repeticoes_seguidas_max
    consultas = [
        _Resp(tool_calls=[ToolCall(id=f"o{i}", name="output_query", arguments={"output": "o", "grep": f"t{i}"})])
        for i in range(vezes)
    ]
    provider = _Provider([*consultas, _Resp(content="Não achei o preço.")])
    out, _ = await _rodar(provider, _Executor(), pergunta=False)
    assert out == "Não achei o preço."
    assert provider.mesas[vezes] is None


@pytest.mark.asyncio
async def test_rodada_com_uma_leitura_que_trouxe_dado_zera_a_conta():
    vezes = ajustes().cerebro.repeticoes_seguidas_max
    vazia = lambda i: ToolCall(id=f"o{i}", name="output_query", arguments={"output": "o", "grep": f"t{i}"})  # noqa: E731
    respostas = [_Resp(tool_calls=[vazia(i)]) for i in range(vezes - 1)]
    respostas.append(_Resp(tool_calls=[vazia(99), ToolCall(id="f", name="web_fetch", arguments={"url": "https://x.com/a"})]))
    respostas.append(_Resp(tool_calls=[vazia(100)]))
    respostas.append(_Resp(content="fim"))
    provider = _Provider(respostas)
    out, _ = await _rodar(provider, _Executor(), pergunta=False)
    assert out == "fim"
    assert all(m is not None for m in provider.mesas[:-1])


# ── o AgentExecutor ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_agent_executor_rodadas_de_leitura_vazia_encerram():
    from shared.types import ToolSchema
    from tests.test_agent_laco_sem_amnesia import _Provider as _P, _Resp as _R, _agent

    class _Vazias:
        def __init__(self):
            self.rodou = []

        async def execute_tool_call(self, tc):
            self.rodou.append((tc.name, tc.arguments))
            # A nota muda com o termo: o detector de laço do executor (resultados
            # iguais) não dispara, e quem encerra é a conta de rodadas sem ganho.
            nota = f"Nenhum trecho contém {tc.arguments.get('grep')!r}."
            return ToolResult(tool_call_id=tc.id, name=tc.name,
                              result={"ok": True, "text": "", "vazio": True, "note": nota}, execution_time=0.0)

    leitura = ToolSchema(name="output_query", description="q", parameters={}, module="t")
    vezes = ajustes().cerebro.repeticoes_seguidas_max
    provider = _P([
        *(_R(tool_calls=[ToolCall(name="output_query", arguments={"grep": f"t{i}"})]) for i in range(vezes)),
        _R(content="Não achei."),
    ])
    tools = _Vazias()
    agent = _agent(provider, tools)
    agent._trocas_de_fonte_max = lambda: 0  # type: ignore[method-assign]
    out = await agent.execute(task="ache o preço", provider="fake", model="fake-model", available_tools=[leitura])
    assert len(tools.rodou) == vezes
    assert not provider.calls[vezes].get("tools")
    assert "Não achei" in str(out.get("final_response") or out)
