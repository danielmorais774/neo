"""Busca rápida F4: parada por suficiência (as fontes lidas já respondem a pergunta).

docs/busca-rapida-paralela-e-suficiencia-plan.md §F4. O juiz pequeno só diz se as
fontes respondem e cita o trecho; quem decide parar é o código, depois de achar o
trecho, letra por letra, na fonte citada.

O que estes testes fixam:

* as fontes do pedido: um id por acerto de busca, por página lida e por resultado
  de tool; a mesma URL fica no mesmo id;
* a conferência: ``sim`` só vale com evidência e com todo trecho na fonte citada;
  trecho inventado, fonte inexistente ou sem evidência viram ``parcial``; prazo,
  erro e JSON inválido viram ``falhou``;
* o material que vai ao juiz respeita o teto, com a vez da rodada mais recente;
* no laço: ``ligado`` tira as tools da rodada seguinte e manda o aviso com os
  trechos; ``sombra`` só anota; fora de pergunta, desligado ou no teto da web o
  juiz nem é chamado.
"""

from __future__ import annotations

import asyncio
import json
from datetime import date, datetime
from uuid import uuid4

import pytest

from core.agent.suficiencia import (
    AVISO_FIM_POR_SUFICIENCIA,
    Evidencia,
    Fontes,
    conferir,
    conferir_datas,
    dados_do_juiz,
    julgar,
    trecho_bate,
)
from core.memory.consulta_anterior import ConsultaAnterior, Fala
from modules.conversation_recall import CONVERSATION_RECALL_TOOLS
from modules.desktop.ai_service import AIService, _EstadoDoLaco, _ultima_resposta_do_assistente
from modules.web_search.tools import WEB_SEARCH_TOOLS
from shared import ToolCall, ToolResult
from shared.ajustes import ajustes
from shared.types import Message, MessageRole

_WEB = WEB_SEARCH_TOOLS[0]
_FETCH = next(t for t in WEB_SEARCH_TOOLS if t.name == "web_fetch")

_BUSCA = {
    "results": [
        {"title": "Bitcoin hoje", "url": "https://br.investing.com/crypto/bitcoin",
         "snippet": "Cotação do Bitcoin hoje: US$ 61.234,50, alta de 1,2%."},
        {"title": "BTC price", "url": "https://coinmarketcap.com/currencies/bitcoin/",
         "snippet": "The live Bitcoin price today is $61,180 USD."},
    ],
    "paginas_lidas": [
        {"title": "Bitcoin hoje", "url": "https://br.investing.com/crypto/bitcoin",
         "text": '<web_content url="https://br.investing.com/crypto/bitcoin">\nBitcoin (BTC)\n'
                 "Último preço: US$ 61.234,50\nVariação no dia: +1,2%\n</web_content>"},
    ],
}


# ── as fontes do pedido ──────────────────────────────────────────────────────

def test_busca_vira_uma_fonte_por_acerto_e_a_pagina_lida_fica_no_id_da_url():
    fontes = Fontes()
    assert fontes.anotar("web_search", {"query": "bitcoin"}, _BUSCA, 1) == 3
    assert len(fontes) == 2
    investing = fontes.por_id("F1")
    assert investing.url == "https://br.investing.com/crypto/bitcoin"
    assert "Último preço: US$ 61.234,50" in investing.texto and "<web_content" not in investing.texto
    assert "alta de 1,2%" in investing.texto  # o trecho do acerto continua lá
    assert fontes.por_id("[f2]").origem == "coinmarketcap.com"


def test_a_mesma_leitura_de_novo_nao_e_fonte_nova():
    fontes = Fontes()
    fontes.anotar("web_search", {"query": "bitcoin"}, _BUSCA, 1)
    assert fontes.anotar("web_search", {"query": "bitcoin hoje"}, _BUSCA, 2) == 0


def test_pagina_aberta_e_tool_de_dado_viram_uma_fonte():
    fontes = Fontes()
    fontes.anotar("web_fetch", {"url": "https://g1.globo.com/x"},
                  {"title": "G1", "text": '<web_content url="https://g1.globo.com/x">\nFlamengo 2 x 1 Bahia\n</web_content>'}, 1)
    fontes.anotar("get_weather", {"location": "Sobral"},
                  {"ok": True, "local": "Sobral", "proximas_horas": [{"de": "15h", "chance_max": 70}]}, 2)
    assert fontes.por_id("F1").texto == "Flamengo 2 x 1 Bahia"
    clima = fontes.por_id("F2")
    assert clima.tool == "get_weather" and not clima.web
    assert clima.texto == "local: Sobral\nproximas_horas:\n  - de: 15h\n    chance_max: 70"
    assert trecho_bate("de: 15h chance_max: 70", clima.texto, 6)


def test_dado_de_tool_vai_inteiro_ao_juiz_e_a_pagina_vai_recortada_pela_pergunta():
    # P2 da régua (10/12): o recorte pelos termos deixou o clima com 422 caracteres,
    # sem o bloco dos dias, e o juiz disse que faltava a previsão de amanhã.
    clima = {"local": "Curitiba", "proximas_horas": [{"de": f"{h}h", "chance_max": 10} for h in range(0, 24, 3)],
             "dias": [{"dia": "sexta 11/12", "chance_max": 90, "chuva_mm": 12.5}]}
    pagina = "\n".join([f"Parágrafo de apresentação número {i} sem nada." for i in range(80)]
                       + ["A previsão para Curitiba amanhã: chuva forte, 90%."]
                       + [f"Rodapé {i}." for i in range(40)])
    fontes = Fontes()
    fontes.anotar("get_weather", {"location": "Curitiba"}, clima, 1)
    fontes.anotar("web_fetch", {"url": "https://clima.com/ctba"}, {"title": "t", "text": pagina}, 1)
    material = dict((f.id, t) for f, t in fontes.material(8000, 300, "vai chover amanhã em Curitiba?"))
    assert "dia: sexta 11/12" in material["F1"] and "chance_max: 90" in material["F1"]
    assert "A previsão para Curitiba amanhã: chuva forte, 90%." in material["F2"]
    assert material["F2"].startswith("Parágrafo de apresentação número 0") and "[…]" in material["F2"]
    assert 250 <= len(material["F2"]) <= 300


def test_material_respeita_o_teto_com_a_vez_da_rodada_mais_recente():
    fontes = Fontes()
    fontes.anotar("web_fetch", {"url": "https://a.com/1"}, {"text": "A" * 900, "title": "a"}, 1)
    fontes.anotar("web_fetch", {"url": "https://b.com/1"}, {"text": "B" * 900, "title": "b"}, 2)
    material = fontes.material(teto_chars=1000, fonte_chars=900)
    assert [f.id for f, _ in material] == ["F2"]
    material = fontes.material(teto_chars=1500, fonte_chars=900)
    assert [f.id for f, _ in material] == ["F1", "F2"]  # a mais antiga entra cortada
    assert len(material[0][1]) == 600


def test_dados_do_juiz_trazem_data_pergunta_contexto_e_fontes():
    fontes = Fontes()
    fontes.anotar("web_search", {"query": "bitcoin"}, _BUSCA, 1)
    dados = dados_do_juiz("qual a cotação do bitcoin?", "Agora está nublado.", fontes.material(8000, 2500), "quinta, 10/12/2026")
    assert dados.startswith("Hoje: quinta, 10/12/2026")
    assert "Resposta anterior do assistente" in dados and "[F2] web_search · BTC price" in dados


# ── a conferência em código ──────────────────────────────────────────────────

def _material():
    fontes = Fontes()
    fontes.anotar("web_search", {"query": "bitcoin"}, _BUSCA, 1)
    return fontes, fontes.material(8000, 2500)


@pytest.mark.parametrize("trecho", [
    "Último preço: US$ 61.234,50",
    "  último   PREÇO: us$ 61.234,50 ",       # espaço e caixa
    "«Último preço: US$ 61.234,50»",          # aspas nas pontas
    "Bitcoin (BTC) … Último preço: US$ 61.234,50",  # reticências separam pedaços
])
def test_trecho_que_bate(trecho):
    _, material = _material()
    assert trecho_bate(trecho, material[0][1], 6)


@pytest.mark.parametrize("trecho", [
    "Último preço: US$ 62.000,00",  # número trocado
    "Bitcoin custa US$ 61 mil",     # resumo, não cópia
    "US$",                          # curto demais
    "",
])
def test_trecho_que_nao_bate(trecho):
    _, material = _material()
    assert not trecho_bate(trecho, material[0][1], 6)


def test_sim_com_trecho_na_fonte_vale():
    _, material = _material()
    v = conferir({"responde": "sim", "evidencias": [{"fonte": "F1", "trecho": "US$ 61.234,50"}], "falta": ""},
                 material, trecho_min_chars=6)
    assert v.suficiente and v.conferido == "sim" and v.evidencias[0].fonte == "F1"


@pytest.mark.parametrize("evidencias,motivo", [
    ([{"fonte": "F1", "trecho": "US$ 65.000"}], "trecho_nao_bate"),
    ([{"fonte": "F9", "trecho": "US$ 61.234,50"}], "trecho_nao_bate"),  # fonte que não existe
    ([{"fonte": "F2", "trecho": "US$ 61.234,50"}], "trecho_nao_bate"),  # trecho de OUTRA fonte
    ([], "sem_evidencia"),
    ([{"fonte": "F1", "trecho": "US$ 61.234,50"}, {"fonte": "F2", "trecho": "inventado aqui"}], "trecho_nao_bate"),
])
def test_sim_sem_conferencia_vira_parcial(evidencias, motivo):
    _, material = _material()
    v = conferir({"responde": "sim", "evidencias": evidencias, "falta": ""}, material, trecho_min_chars=6)
    assert not v.suficiente and v.conferido == "parcial" and v.motivo == motivo


def test_parcial_e_nao_ficam_como_vieram():
    _, material = _material()
    for responde in ("parcial", "nao"):
        v = conferir({"responde": responde, "evidencias": [], "falta": "o preço em reais"}, material, trecho_min_chars=6)
        assert v.conferido == responde and v.falta == "o preço em reais" and not v.suficiente


@pytest.mark.parametrize("bruto", [None, "sim", {"responde": "talvez"}, {}])
def test_json_invalido_falha(bruto):
    _, material = _material()
    v = conferir(bruto, material, trecho_min_chars=6)
    assert v.conferido == "falhou" and v.motivo == "json_invalido"


# ── as datas, conferidas em código ───────────────────────────────────────────

_HOJE = date(2026, 12, 10)


def _ev(*pares):
    return tuple(Evidencia("F1", "x", d, t) for t, d in pares)


@pytest.mark.parametrize("pares,motivo", [
    # C8 da régua (2ª volta): "próxima reunião do Copom: 8 e 9 de dezembro" no dia 10,
    # ao lado da Selic atual (cada parte da pergunta com o seu tempo).
    ((("atual", "2026-12-09"), ("futuro", "2026-12-09")), "data_passada"),
    ((("atual", "2026-12-09"), ("futuro", "2027-01-27")), None),
    ((("futuro", ""),), None),
    # C4: top 10 de julho para "o último fim de semana".
    ((("recente", "2026-07-26"),), "data_fora"),
    ((("recente", "2026-12-06"),), None),
    ((("recente", ""),), "sem_data"),
    # P5 (3ª volta): o último jogo e, de contexto, dois anteriores — vale a mais nova.
    ((("recente", "2026-12-02"), ("recente", "2026-11-29"), ("recente", "2026-11-21")), None),
    ((("recente", "2026-07-26"), ("recente", "2026-08-01"), ("recente", "2026-06-04")), "data_fora"),
    ((("recente", "2026-12-06"), ("recente", "")), None),
    ((("recente", "2026-12-20"),), "data_fora"),
    # P10: a versão de outubro era a mais recente — "atual" não confere data.
    ((("atual", "2026-10-25"),), None),
    ((("livre", "2020-01-01"),), None),
    ((("recente", "10/12/2026"),), "sem_data"),  # data ilegível vale como sem data
])
def test_conferir_datas(pares, motivo):
    assert conferir_datas(_ev(*pares), _HOJE, 14) == motivo


def test_sim_com_data_fora_do_tempo_da_pergunta_vira_parcial():
    _, material = _material()
    bruto = {"responde": "sim", "falta": "", "evidencias": [
        {"fonte": "F1", "trecho": "US$ 61.234,50", "tempo": "recente", "data": "2026-07-26"}]}
    v = conferir(bruto, material, trecho_min_chars=6, hoje=_HOJE, recente_dias=14)
    assert v.conferido == "parcial" and v.motivo == "data_fora" and v.quando == "recente"
    bruto["evidencias"][0]["data"] = "2026-12-09"
    assert conferir(bruto, material, trecho_min_chars=6, hoje=_HOJE, recente_dias=14).suficiente


# ── valor de agora só do que foi lido agora (régua da F6, 10/12) ─────────────
# O acerto da busca traz título e trecho do índice do buscador. No P10 o juiz parou com
# "Latest: Python 3.15.2" (trecho da home do python.org, não lida) e a página de
# downloads, lida na mesma busca, trazia a 3.15.3. No P7, toda volta parou com a
# descrição da CoinGecko ("hoje é $46.260,26"), cuja página lida não tinha preço.

_PYTHON = {
    "results": [
        {"title": "Welcome to Python.org", "url": "https://www.python.org/?ref=x",
         "snippet": "Getting Started. Help. Downloads.Latest: Python 3.15.2. Docs."},
        {"title": "Download Python", "url": "https://www.python.org/downloads/",
         "snippet": "The official home of the Python Programming Language"},
    ],
    "paginas_lidas": [
        {"title": "Download Python", "url": "https://www.python.org/downloads/",
         "text": "Download the latest release for macOS\nDownload Python 3.15.3\nReleased Dec. 8, 2026"},
    ],
}


def _sim(fonte, trecho, tempo):
    return {"responde": "sim", "falta": "", "evidencias": [{"fonte": fonte, "trecho": trecho, "tempo": tempo}]}


def test_valor_atual_so_no_trecho_da_busca_nao_para():
    fontes = Fontes()
    fontes.anotar("web_search", {"query": "python latest"}, _PYTHON, 1)
    material = fontes.material(8000, 2500)
    v = conferir(_sim("F1", "Latest: Python 3.15.2.", "atual"), material, trecho_min_chars=6, hoje=_HOJE)
    assert v.conferido == "parcial" and v.motivo == "atual_so_na_busca"
    # A página lida na mesma busca vale.
    assert conferir(_sim("F2", "Download Python 3.15.3", "atual"), material, trecho_min_chars=6, hoje=_HOJE).suficiente
    # Sem tempo de agora (fato que não muda), o trecho da busca basta.
    assert conferir(_sim("F1", "Latest: Python 3.15.2.", "livre"), material, trecho_min_chars=6, hoje=_HOJE).suficiente


def test_a_pagina_lida_depois_e_que_libera_o_valor_do_acerto():
    acerto = {"results": [{"title": "Bitcoin", "url": "https://www.coingecko.com/pt/moedas/bitcoin",
                           "snippet": "A cotação de Bitcoin (BTC) hoje é $46.260,26."}]}
    fontes = Fontes()
    fontes.anotar("web_search", {"query": "bitcoin"}, acerto, 1)
    bruto = _sim("F1", "A cotação de Bitcoin (BTC) hoje é $46.260,26.", "atual")
    assert conferir(bruto, fontes.material(8000, 2500), trecho_min_chars=6).motivo == "atual_so_na_busca"
    # A página lida sem o preço não muda nada.
    fontes.anotar("web_fetch", {"url": "https://www.coingecko.com/pt/moedas/bitcoin"},
                  {"title": "Bitcoin", "text": "Capitalização de mercado e volume. Dados indisponíveis."}, 2)
    assert conferir(bruto, fontes.material(8000, 2500), trecho_min_chars=6).motivo == "atual_so_na_busca"
    # Lida com o preço, vale.
    fontes.anotar("web_fetch", {"url": "https://www.coingecko.com/pt/moedas/bitcoin"},
                  {"title": "Bitcoin", "text": "Preço: A cotação de Bitcoin (BTC) hoje é $46.260,26."}, 3)
    assert conferir(bruto, fontes.material(8000, 2500), trecho_min_chars=6).suficiente


def test_dado_de_tool_e_pagina_aberta_contam_como_lidos():
    fontes = Fontes()
    fontes.anotar("neo_dado_oficial", {"serie": "dolar"}, {"ok": True, "valor": "5,7344", "data": "2026-12-10"}, 1)
    fontes.anotar("web_fetch", {"url": "https://g1.globo.com/x"}, {"title": "G1", "text": "Selic em 13,75% ao ano"}, 1)
    material = fontes.material(8000, 2500)
    assert conferir(_sim("F1", "valor: 5,7344", "atual"), material, trecho_min_chars=6).suficiente
    assert conferir(_sim("F2", "Selic em 13,75% ao ano", "atual"), material, trecho_min_chars=6).suficiente


# ── a chamada do juiz ────────────────────────────────────────────────────────

def _resposta(responde="sim", fonte="F1", trecho="US$ 61.234,50", tempo="atual", data=""):
    return json.dumps({"responde": responde, "falta": "",
                       "evidencias": [{"fonte": fonte, "trecho": trecho, "tempo": tempo, "data": data}]})


@pytest.mark.asyncio
async def test_julgar_aceita_o_json_no_meio_do_texto():
    _, material = _material()

    async def chamar(instrucao, dados):
        assert "COPIADO" in instrucao and "[F1]" in dados
        return "Claro! " + _resposta() + " Espero ter ajudado."

    v = await julgar(chamar, pergunta="bitcoin?", resposta_anterior="", material=material, hoje="hoje",
                     prazo_ms=1000, trecho_min_chars=6)
    assert v.suficiente and v.ms >= 0


@pytest.mark.asyncio
async def test_julgar_com_prazo_estourado_ou_erro_falha_sem_levantar():
    _, material = _material()

    async def lento(instrucao, dados):
        await asyncio.sleep(1)
        return _resposta()

    async def quebra(instrucao, dados):
        raise RuntimeError("403 chave sem saldo")

    v = await julgar(lento, pergunta="p", resposta_anterior="", material=material, hoje="h",
                     prazo_ms=50, trecho_min_chars=6)
    assert v.conferido == "falhou" and v.motivo == "prazo"
    v = await julgar(quebra, pergunta="p", resposta_anterior="", material=material, hoje="h",
                     prazo_ms=1000, trecho_min_chars=6)
    assert v.conferido == "falhou" and "403 chave sem saldo" in v.motivo


def test_ultima_resposta_do_assistente():
    msgs = [
        Message(role=MessageRole.SYSTEM, content="sistema"),
        Message(role=MessageRole.USER, content="como tá o tempo em Sobral?"),
        Message(role=MessageRole.ASSISTANT, content="Nublado, 27 °C."),
        Message(role=MessageRole.USER, content="e chove mais tarde?"),
    ]
    assert _ultima_resposta_do_assistente(msgs) == "Nublado, 27 °C."
    assert _ultima_resposta_do_assistente(msgs[:2]) == ""


# ── no laço cognitivo ────────────────────────────────────────────────────────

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
    def __init__(self):
        self._n = 0

    async def execute_tool_call(self, tool_call):
        self._n += 1
        url = f"https://br.investing.com/crypto/bitcoin?v={self._n}"
        result = {"results": [
            {"url": url, "title": "Bitcoin hoje", "snippet": f"Cotação do Bitcoin hoje: US$ 61.234,50 (leitura {self._n})."},
            {"url": f"https://site{self._n}.com/x", "title": "outro", "snippet": "nada a ver"},
        ], "paginas_lidas": [  # a página lida na busca (F3): o valor de agora vale dela, não do trecho
            {"url": url, "title": "Bitcoin hoje", "text": f"Cotação do Bitcoin hoje: US$ 61.234,50 (leitura {self._n})."},
        ]}
        return ToolResult(tool_call_id=tool_call.id, name=tool_call.name, result=result, execution_time=0.0)


class _Juiz:
    def __init__(self, resposta, atraso=0.0):
        self.resposta = resposta
        self.atraso = atraso
        self.chamadas: list[str] = []

    async def __call__(self, instrucao, dados):
        self.chamadas.append(dados)
        if self.atraso:
            await asyncio.sleep(self.atraso)
        return self.resposta


def _svc(juiz, max_rounds=12):
    svc = object.__new__(AIService)

    class _S:
        cognitive_max_tool_rounds = max_rounds
        default_max_tokens = 1024
        cognitive_stream_enabled = False
        cognitive_reasoning_enabled = False

    svc.settings = _S()

    async def _juiz_de_suficiencia(cfg):
        return juiz, "fake/juiz"

    svc._juiz_de_suficiencia = _juiz_de_suficiencia
    return svc


@pytest.fixture
def modo(monkeypatch):
    import modules.desktop.ai_service as ai

    def _usar(valor, teto_web=4, prazo_ms=500):
        base = ajustes()
        cfg = base.model_copy(update={"cerebro": base.cerebro.model_copy(update={
            "suficiencia": valor, "pergunta_rodadas_web_max": teto_web, "suficiencia_prazo_ms": prazo_ms,
        })})
        monkeypatch.setattr(ai, "ajustes", lambda: cfg)

    return _usar


def _busca(i):
    return _Resp(tool_calls=[ToolCall(id=f"b{i}", name="web_search", arguments={"query": f"bitcoin {i}"})])


async def _rodar(juiz, provider, *, pergunta=True, max_rounds=12):
    estado = _EstadoDoLaco("t", pergunta=pergunta)
    out = await _svc(juiz, max_rounds)._run_cognitive_tool_loop(
        provider=provider,
        messages=[Message(role=MessageRole.USER, content="qual a cotação do bitcoin agora?")],
        req_model=None, model_name="m", provider_name="p",
        tools=[_WEB, _FETCH], tool_executor=_Executor(), slog=None, trace=None,
        estado_do_laco=estado, pedido="qual a cotação do bitcoin agora?",
    )
    if estado.suficiencia.pendentes:
        await asyncio.gather(*estado.suficiencia.pendentes)
    return out, estado


@pytest.mark.asyncio
async def test_ligado_com_trecho_conferido_tira_as_tools_da_rodada_seguinte(modo):
    modo("ligado")
    juiz = _Juiz(_resposta(trecho="Cotação do Bitcoin hoje: US$ 61.234,50"))
    provider = _Provider([_busca(0), _busca(1), _Resp(content="US$ 61.234,50, pelo Investing.")])
    out, estado = await _rodar(juiz, provider)
    assert out.startswith("US$ 61.234,50")
    assert len(juiz.chamadas) == 1 and "qual a cotação do bitcoin agora?" in juiz.chamadas[0]
    assert provider.mesas[1] is None  # a 2ª busca nem foi pedida
    aviso = provider.rodadas[1][-1]
    assert aviso.role == MessageRole.SYSTEM
    assert aviso.content.startswith(AVISO_FIM_POR_SUFICIENCIA.split("{")[0])
    assert "F1 (investing.com): «Cotação do Bitcoin hoje: US$ 61.234,50»" in aviso.content
    assert estado.suficiencia.suficiente_na_rodada == 1


@pytest.mark.asyncio
async def test_ligado_com_trecho_inventado_segue(modo):
    modo("ligado")
    juiz = _Juiz(_resposta(trecho="Bitcoin a US$ 70.000"))
    provider = _Provider([_busca(0), _Resp(content="Respondi.")])
    out, estado = await _rodar(juiz, provider)
    assert out == "Respondi." and provider.mesas[1] is not None
    assert estado.suficiencia.suficiente_na_rodada is None


@pytest.mark.asyncio
async def test_ligado_com_juiz_lento_segue(modo):
    modo("ligado", prazo_ms=50)
    juiz = _Juiz(_resposta(trecho="US$ 61.234,50"), atraso=1)
    provider = _Provider([_busca(0), _Resp(content="Respondi.")])
    out, _ = await _rodar(juiz, provider)
    assert out == "Respondi." and provider.mesas[1] is not None


@pytest.mark.asyncio
async def test_sombra_so_anota_onde_pararia(modo):
    modo("sombra")
    juiz = _Juiz(_resposta(trecho="US$ 61.234,50"))
    provider = _Provider([_busca(0), _busca(1), _Resp(content="Respondi.")])
    out, estado = await _rodar(juiz, provider)
    assert out == "Respondi."
    assert provider.mesas[1] is not None and provider.mesas[2] is not None
    assert estado.suficiencia.suficiente_na_rodada == 1
    assert 1 <= len(juiz.chamadas) <= 2


@pytest.mark.asyncio
@pytest.mark.parametrize("trecho, suficiente", [
    ("Conferimos juntos o Clancy v1.9.2", True), ("O Vigia publicou a release v1.9.7", False),
    ("Resposta de diálogo na própria sessão", False),
])
async def test_juiz_da_consulta_recebe_a_ancora_validada_e_o_mesmo_corte(modo, trecho, suficiente):
    modo("sombra")
    sessao, id_ancora = uuid4(), uuid4()
    texto = "Conferimos juntos o Clancy v1.9.2 em 16 de dezembro."
    ancora = Fala(id_ancora, "assistant", texto, datetime(2026, 12, 16), {})
    limite = datetime(2026, 12, 18, 3, 11)
    consulta = ConsultaAnterior("contestar", "Qual release olhamos antes?", sessao, limite,
                                ancora=ancora, trecho=texto, acompanhamento="O Vigia publicou a release v1.9.7")
    estado = _EstadoDoLaco("t", pergunta=True, consulta_anterior=consulta)
    juiz = _Juiz(_resposta(trecho=trecho, tempo="livre"))
    provider = _Provider([_Resp(content="A que vimos juntos foi a v1.9.2.")])
    out = await _svc(juiz)._run_cognitive_tool_loop(
        provider=provider, messages=[Message(role=MessageRole.ASSISTANT, content="Vimos a v1.9.7."),
                                     Message(role=MessageRole.USER, content="Tem certeza?")],
        req_model=None, model_name="m", provider_name="p", tools=[_WEB],
        tool_executor=_Executor(), slog=None, trace=None, estado_do_laco=estado,
    )
    if estado.suficiencia.pendentes:
        await asyncio.gather(*estado.suficiencia.pendentes)
    assert "v1.9.2" in out and provider.mesas == []
    dados, = juiz.chamadas
    assert "Qual release olhamos antes?" in dados
    assert "A referência da pergunta é a consulta feita nesta conversa" in dados
    assert str(id_ancora) in dados and limite.isoformat() in dados and texto in dados
    assert "v1.9.7" not in dados
    assert (estado.suficiencia.suficiente_na_rodada == 0) is suficiente


@pytest.mark.asyncio
async def test_reconsulta_pede_fonte_externa_na_primeira_rodada(modo):
    modo("desligado")
    sessao = uuid4()
    consulta = ConsultaAnterior("atualizar", "olha de novo", sessao, datetime(2026, 12, 18))
    estado = _EstadoDoLaco("t", consulta_anterior=consulta)
    recall, = CONVERSATION_RECALL_TOOLS

    class Provider(_Provider):
        async def complete(self, *, messages, tools=None, **kwargs):
            if not self.mesas:
                assert kwargs.get("tool_choice") == "required"
                assert {t.name for t in tools} == {"web_search"}
            return await super().complete(messages=messages, tools=tools, **kwargs)

    provider = Provider([_busca(0), _Resp(content="Conferi a fonte atual.")])
    out = await _svc(_Juiz(_resposta()))._run_cognitive_tool_loop(
        provider=provider, messages=[Message(role=MessageRole.USER, content="olha de novo")],
        req_model=None, model_name="m", provider_name="p", tools=[_WEB, recall],
        tool_executor=_Executor(), slog=None, trace=None, estado_do_laco=estado,
    )
    assert out == "Conferi a fonte atual."


@pytest.mark.asyncio
async def test_sem_pergunta_ou_desligado_o_juiz_nao_e_chamado(modo):
    modo("ligado")
    juiz = _Juiz(_resposta())
    await _rodar(juiz, _Provider([_busca(0), _Resp(content="ok")]), pergunta=False)
    assert juiz.chamadas == []
    modo("desligado")
    await _rodar(juiz, _Provider([_busca(0), _Resp(content="ok")]))
    assert juiz.chamadas == []


@pytest.mark.asyncio
async def test_no_teto_da_web_o_juiz_nao_e_chamado(modo):
    modo("ligado", teto_web=1)
    juiz = _Juiz(_resposta())
    provider = _Provider([_busca(0), _Resp(content="ok")])
    await _rodar(juiz, provider)
    assert juiz.chamadas == [] and provider.mesas[1] is None


@pytest.mark.asyncio
async def test_juiz_que_disse_parcial_e_chamado_de_novo_com_a_fonte_nova(modo):
    modo("ligado")
    juiz = _Juiz(json.dumps({"responde": "parcial", "evidencias": [], "falta": "o preço em reais"}))
    provider = _Provider([_busca(0), _busca(1), _Resp(content="ok")])
    await _rodar(juiz, provider)
    assert len(juiz.chamadas) == 2
    assert "[F3]" in juiz.chamadas[1] and "[F3]" not in juiz.chamadas[0]
