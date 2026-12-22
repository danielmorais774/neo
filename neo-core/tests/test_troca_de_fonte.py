"""Troca de fonte quando a busca se esgota (fai_20261207_mfnz).

session-2d66817b, interação 1: cinco `conversation_recall`, três "Busca sem
resultado novo", e a sexta rodada foi sem tools ("não consegui recuperar os
detalhes"). As três tools do Zion estavam na mesa o tempo todo, e na interação
seguinte o `zion_search` achou o registro. A classe: busca sem avanço encerra o
turno com outra fonte da MESMA família ainda não tentada.

O que estes testes fixam:

* a família é declarada na tool (``ToolSchema.fonte``), e só tool da mesa entra;
* no ponto em que o turno encerraria por repetição, a rodada seguinte vai só com as
  fontes da família ainda não tentadas, com tool obrigatória e o aviso no fim;
* tool sem família, teto de trocas e fonte já tentada encerram como antes;
* o ``AgentExecutor`` (SERVER_TOOL, skills) troca do mesmo jeito.
"""

from __future__ import annotations

import pytest

from core.agent.repeticao import aviso_de_troca, fontes_alternativas
from core.zion import ZION_TOOLS
from modules.conversation_recall.tools import CONVERSATION_RECALL_TOOLS
from modules.desktop.ai_service import AIService, _AVISO_FIM_POR_REPETICAO, _assinatura_dos_resultados
from modules.pks_search.tools import PKS_SEARCH_TOOLS
from modules.web_search.tools import WEB_SEARCH_TOOLS
from shared import ToolCall, ToolResult
from shared.ajustes import ajustes
from shared.types import Message, MessageRole

_RECALL = CONVERSATION_RECALL_TOOLS[0]
_PKS = next(t for t in PKS_SEARCH_TOOLS if t.name == "search_pks")
_WEB = WEB_SEARCH_TOOLS[0]
_ZION = {t.name for t in ZION_TOOLS}


def _mesa(*extras):
    return [_RECALL, *ZION_TOOLS, *extras]


# ── a família, em código ─────────────────────────────────────────────────────

def test_memoria_declarada_nas_fontes_de_leitura():
    assert _RECALL.fonte == "memoria"
    assert _PKS.fonte == "memoria"
    assert {t.fonte for t in ZION_TOOLS} == {"memoria"}
    assert _WEB.fonte is None


def test_alternativas_sao_da_mesma_familia_e_ainda_nao_tentadas():
    alt = fontes_alternativas(_mesa(_PKS, _WEB), {"conversation_recall"}, {"conversation_recall"})
    assert {t.name for t in alt} == _ZION | {"search_pks"}
    alt = fontes_alternativas(_mesa(_PKS), {"conversation_recall"}, {"conversation_recall", "zion_search"})
    assert "zion_search" not in {t.name for t in alt}


def test_sem_familia_ou_fora_da_mesa_nao_ha_alternativa():
    assert fontes_alternativas([_WEB, _RECALL], {"web_search"}, set()) == []
    # O Zion desligado nem chega à mesa: a troca não o inventa.
    assert fontes_alternativas([_RECALL, _WEB], {"conversation_recall"}, {"conversation_recall"}) == []


def test_aviso_cita_esgotada_e_alternativas():
    texto = aviso_de_troca({"conversation_recall"}, [ZION_TOOLS[1]])
    assert "`conversation_recall`" in texto and "`zion_search`" in texto


# ── assinatura declarada na tool ─────────────────────────────────────────────

def test_assinatura_pela_tool_e_pelo_resultado():
    r = {"results": [{"url": "a", "title": "t"}]}
    assert _assinatura_dos_resultados("web_search", r, _WEB) == _assinatura_dos_resultados(
        "web_search", {"results": [{"url": "a", "title": "t"}]}, _WEB
    )
    assert _assinatura_dos_resultados("web_search", r, None) is None
    pronta = {"ok": True, "zion": {}, "assinatura_acertos": "abc"}
    assert _assinatura_dos_resultados("zion_search", pronta, ZION_TOOLS[1]) == "zion_search:abc"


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
        self.tool_choice: list[str | None] = []
        self.rodadas: list[list[Message]] = []

    async def complete(self, *, messages, tools=None, **kwargs):
        self.mesas.append({t.name for t in tools} if tools else None)
        self.tool_choice.append(kwargs.get("tool_choice"))
        self.rodadas.append(list(messages))
        return self._responses.pop(0)


class _Executor:
    """Recall sempre com o mesmo conjunto; o Zion acha o registro."""

    def __init__(self):
        self.calls: list[str] = []

    async def execute_tool_call(self, tool_call):
        self.calls.append(tool_call.name)
        if tool_call.name == "conversation_recall":
            result = {"assinatura_acertos": "mesmo", "resumo": "3 conversa(s) de outro assunto", "bloco": ""}
        elif tool_call.name == "zion_search":
            result = {"ok": True, "zion": {"results": [{"id": "ses_x", "title": "a tarefa"}]},
                      "assinatura_acertos": "z1"}
        else:
            result = {"ok": True, "results": [{"url": "u", "title": "t"}]}
        return ToolResult(tool_call_id=tool_call.id, name=tool_call.name, result=result, execution_time=0.0)


def _svc(max_rounds=32):
    svc = object.__new__(AIService)

    class _S:
        cognitive_max_tool_rounds = max_rounds
        default_max_tokens = 1024
        cognitive_stream_enabled = False
        cognitive_reasoning_enabled = False

    svc.settings = _S()
    return svc


async def _rodar(svc, provider, executor, tools):
    return await svc._run_cognitive_tool_loop(
        provider=provider, messages=[Message(role=MessageRole.USER, content="como anda aquilo que eu tô fazendo?")],
        req_model=None, model_name="m", provider_name="p",
        tools=tools, tool_executor=executor, slog=None, trace=None,
    )


def _recalls(n, nome="conversation_recall", campo="query"):
    """1 busca nova + n repetidas (argumentos diferentes, mesmo conjunto)."""
    return [_Resp(tool_calls=[ToolCall(id=f"r{i}", name=nome, arguments={campo: f"termo {i}"})])
            for i in range(n + 1)]


@pytest.mark.asyncio
async def test_busca_esgotada_abre_rodada_so_com_as_outras_fontes():
    vezes = ajustes().cerebro.repeticoes_seguidas_max
    provider = _Provider([
        *_recalls(vezes),
        _Resp(tool_calls=[ToolCall(id="z", name="zion_search", arguments={"query": "tarefa em andamento"})]),
        _Resp(content="Achei no Zion: a tarefa está na fase 2."),
    ])
    executor = _Executor()
    out = await _rodar(_svc(), provider, executor, _mesa(_WEB))

    assert out.startswith("Achei no Zion")
    assert executor.calls[-1] == "zion_search"
    troca = vezes + 1
    assert provider.mesas[troca] == _ZION
    assert provider.tool_choice[troca] == "required"
    ultima = provider.rodadas[troca][-1]
    assert ultima.role == MessageRole.SYSTEM and "`zion_search`" in ultima.content
    # Depois da troca a mesa volta inteira, e nenhuma rodada foi sem tools.
    assert provider.mesas[troca + 1] == _ZION | {"conversation_recall", "web_search"}
    assert all(m is not None for m in provider.mesas)
    # A assinatura é do laço: o modelo não a lê.
    assert not any("assinatura_acertos" in (m.content or "") for m in provider.rodadas[-1])


@pytest.mark.asyncio
async def test_sem_fonte_alternativa_encerra_como_antes():
    vezes = ajustes().cerebro.repeticoes_seguidas_max
    provider = _Provider([*_recalls(vezes), _Resp(content="Não achei.")])
    out = await _rodar(_svc(), provider, _Executor(), [_RECALL, _WEB])
    assert out == "Não achei."
    assert provider.mesas[-1] is None
    assert provider.rodadas[-1][-1].content == _AVISO_FIM_POR_REPETICAO.format(vezes=vezes)


@pytest.mark.asyncio
async def test_tool_sem_familia_encerra_como_antes():
    vezes = ajustes().cerebro.repeticoes_seguidas_max
    provider = _Provider([*_recalls(vezes, nome="web_search"), _Resp(content="Parei.")])
    out = await _rodar(_svc(), provider, _Executor(), _mesa(_WEB))
    assert out == "Parei."
    assert provider.mesas[-1] is None


@pytest.mark.asyncio
async def test_teto_de_trocas_zerado_encerra_como_antes(monkeypatch):
    import modules.desktop.ai_service as ai

    base = ajustes()
    cfg = base.model_copy(update={"cerebro": base.cerebro.model_copy(update={"trocas_de_fonte_max": 0})})
    monkeypatch.setattr(ai, "ajustes", lambda: cfg)
    vezes = cfg.cerebro.repeticoes_seguidas_max
    provider = _Provider([*_recalls(vezes), _Resp(content="Não achei.")])
    await _rodar(_svc(), provider, _Executor(), _mesa())
    assert provider.mesas[-1] is None


# ── o AgentExecutor ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_agent_executor_troca_de_fonte_em_vez_da_rodada_final():
    from tests.test_agent_laco_sem_amnesia import _Provider as _P, _Resp as _R, _Tools, _agent
    from shared.types import ToolSchema

    a = ToolSchema(name="busca_a", description="a", parameters={}, module="t", fonte="memoria")
    b = ToolSchema(name="busca_b", description="b", parameters={}, module="t", fonte="memoria")
    repetida = _R(tool_calls=[ToolCall(name="busca_a", arguments={"q": "x"})])
    provider = _P([
        repetida, repetida, repetida, repetida,
        _R(tool_calls=[ToolCall(name="busca_b", arguments={"q": "x"})]),
        _R(content="Achei na outra fonte."),
    ])
    tools = _Tools()
    agent = _agent(provider, tools)
    agent._trocas_de_fonte_max = lambda: 1  # type: ignore[method-assign]
    out = await agent.execute(
        task="me explica", provider="fake", model="fake-model", available_tools=[a, b],
    )
    assert [n for n, _ in tools.rodou] == ["busca_a", "busca_b"]
    troca = provider.calls[4]
    assert [t.name for t in troca["tools"]] == ["busca_b"]
    assert troca.get("tool_choice") == "required"
    assert "Achei na outra fonte" in str(out.get("final_response") or out)
