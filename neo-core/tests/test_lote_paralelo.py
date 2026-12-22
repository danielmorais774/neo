"""Leituras do mesmo lote em paralelo (docs/busca-rapida-paralela-e-suficiencia-plan.md, F2).

O lote de 3 leituras leva o tempo da mais lenta, e o que o laço devolve ao
modelo sai idêntico ao da execução em fila.
"""

import asyncio
import time

import pytest

from core.agent.lote_paralelo import LeiturasAdiantadas
from core.agent.repeticao import chave_da_chamada
from modules.desktop.ai_service import AIService
from modules.web_search.tools import WEB_SEARCH_TOOLS
from shared import ToolCall, ToolResult
from shared.types import Message, MessageRole

_ESPERA = 0.2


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

    async def complete(self, *, messages, tools=None, model=None, temperature=0.7, max_tokens=4096, **kwargs):
        return self._responses.pop(0)


class _Leitor:
    """Cada leitura dorme `_ESPERA`; a URL com 'barrada' volta com erro do portão."""

    def __init__(self):
        self.iniciadas: list[str] = []
        self.em_voo = 0
        self.pico = 0

    async def execute_tool_call(self, tc):
        alvo = str((tc.arguments or {}).get("url") or (tc.arguments or {}).get("query") or "")
        self.iniciadas.append(f"{tc.name}:{alvo}")
        self.em_voo += 1
        self.pico = max(self.pico, self.em_voo)
        try:
            await asyncio.sleep(_ESPERA)
        finally:
            self.em_voo -= 1
        if "barrada" in alvo:
            return ToolResult(tool_call_id=tc.id, name=tc.name, result=None, error="URL sem procedência", execution_time=_ESPERA)
        return ToolResult(
            tool_call_id=tc.id, name=tc.name,
            result={"url": alvo, "content": f"texto de {alvo}"}, execution_time=_ESPERA,
        )


def _svc():
    svc = object.__new__(AIService)

    class _S:
        cognitive_max_tool_rounds = 3
        default_max_tokens = 1024
        cognitive_stream_enabled = False
        cognitive_reasoning_enabled = False

    svc.settings = _S()
    return svc


def _com_paralelo(monkeypatch, maximo):
    import modules.desktop.ai_service as ai
    from shared.ajustes import ajustes

    base = ajustes()
    cfg = base.model_copy(update={"cerebro": base.cerebro.model_copy(update={"paralelo_max": maximo})})
    monkeypatch.setattr(ai, "ajustes", lambda: cfg)


def _lote(*urls):
    return [ToolCall(id=str(i), name="web_fetch", arguments={"url": u}) for i, u in enumerate(urls)]


async def _rodar_laco(chamadas):
    leitor = _Leitor()
    messages = [Message(role=MessageRole.USER, content="vai chover mais tarde?")]
    t0 = time.monotonic()
    out = await _svc()._run_cognitive_tool_loop(
        provider=_Provider([_Resp(tool_calls=chamadas), _Resp(content="Respondido.")]),
        messages=messages, req_model=None, model_name="m", provider_name="p",
        tools=list(WEB_SEARCH_TOOLS), tool_executor=leitor, slog=None, trace=None,
    )
    resultados = [m.content for m in messages if m.role == MessageRole.USER][1:]
    return out, resultados, leitor, time.monotonic() - t0


@pytest.mark.asyncio
async def test_lote_de_tres_leituras_leva_o_tempo_da_mais_lenta(monkeypatch):
    _com_paralelo(monkeypatch, 4)
    out, _, leitor, gasto = await _rodar_laco(_lote("https://a.x/1", "https://b.x/2", "https://c.x/3"))
    assert out == "Respondido."
    assert leitor.pico == 3
    assert gasto < 2.5 * _ESPERA


@pytest.mark.asyncio
async def test_saida_do_laco_igual_a_da_fila(monkeypatch):
    chamadas = _lote("https://a.x/1", "https://b.x/barrada", "https://c.x/3", "https://a.x/1")
    _com_paralelo(monkeypatch, 1)
    _, em_fila, leitor_fila, _ = await _rodar_laco(chamadas)
    _com_paralelo(monkeypatch, 4)
    _, paralelo, leitor_par, _ = await _rodar_laco(chamadas)
    assert paralelo == em_fila
    # A repetida (4ª) não roda em nenhum dos dois, e a barrada não derruba as outras.
    assert sorted(leitor_par.iniciadas) == sorted(leitor_fila.iniciadas)
    assert len(leitor_par.iniciadas) == 3
    assert "Error: URL sem procedência" in paralelo[0]
    assert "texto de https://c.x/3" in paralelo[0]
    assert leitor_fila.pico == 1


@pytest.mark.asyncio
async def test_janela_para_na_primeira_que_nao_e_leitura():
    leitor = _Leitor()
    adiantadas = LeiturasAdiantadas(
        leitor, permitidas={"web_fetch", "web_search"}, simultaneas=4, buscas_simultaneas=4,
    )
    chamadas = [
        ToolCall(id="1", name="web_fetch", arguments={"url": "u1"}),
        ToolCall(id="2", name="web_fetch", arguments={"url": "u2"}),
        ToolCall(id="3", name="neo_bash", arguments={"command": "ls"}),
        ToolCall(id="4", name="web_fetch", arguments={"url": "u4"}),
    ]
    chave = lambda c: chave_da_chamada(c.name, c.arguments)  # noqa: E731
    assert adiantadas.adiantar(chamadas, 0, chave=chave, vistas={chave(chamadas[0])}) == 2
    assert adiantadas.adiantada(1) and not adiantadas.adiantada(3)
    primeiro = await adiantadas.resultado(0)
    segundo = await adiantadas.resultado(1)
    assert primeiro.lote is None
    assert segundo.lote is not None and segundo.lote[0] == 2
    # Sozinha na janela: nada muda, o laço executa como antes.
    assert adiantadas.adiantar(chamadas, 3, chave=chave, vistas=set()) == 0
    assert await adiantadas.resultado(3) is None


@pytest.mark.asyncio
async def test_atuacao_listada_continua_em_fila():
    adiantadas = LeiturasAdiantadas(
        _Leitor(), permitidas={"web_fetch", "browser_task"}, simultaneas=4, buscas_simultaneas=4,
    )
    chamadas = [
        ToolCall(id="1", name="web_fetch", arguments={"url": "u1"}),
        ToolCall(id="2", name="browser_task", arguments={"task": "x"}),
    ]
    chave = lambda c: chave_da_chamada(c.name, c.arguments)  # noqa: E731
    assert adiantadas.adiantar(chamadas, 0, chave=chave, vistas=set()) == 0


@pytest.mark.asyncio
async def test_buscas_respeitam_a_fila_propria():
    leitor = _Leitor()
    adiantadas = LeiturasAdiantadas(
        leitor, permitidas={"web_search"}, simultaneas=4, buscas_simultaneas=2,
    )
    chamadas = [ToolCall(id=str(i), name="web_search", arguments={"query": f"q{i}"}) for i in range(4)]
    chave = lambda c: chave_da_chamada(c.name, c.arguments)  # noqa: E731
    assert adiantadas.adiantar(chamadas, 0, chave=chave, vistas=set()) == 4
    for i in range(4):
        await adiantadas.resultado(i)
    assert leitor.pico == 2


@pytest.mark.asyncio
async def test_nao_consumida_e_cancelada():
    leitor = _Leitor()
    adiantadas = LeiturasAdiantadas(leitor, permitidas={"web_fetch"}, simultaneas=4, buscas_simultaneas=4)
    chamadas = _lote("u1", "u2")
    chave = lambda c: chave_da_chamada(c.name, c.arguments)  # noqa: E731
    assert adiantadas.adiantar(chamadas, 0, chave=chave, vistas=set()) == 2
    await adiantadas.resultado(0)
    adiantadas.close()
    assert not adiantadas.adiantada(1)
    await asyncio.sleep(0)
    assert leitor.em_voo == 0
