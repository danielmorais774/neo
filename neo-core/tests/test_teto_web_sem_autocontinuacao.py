"""O pedido que parou no teto de web não reabre a web (fai_20261211_t6hd).

Sessão ae96fbb6 (11/12, "resultados da última rodada do Brasileirão"): a pergunta bateu
o teto de 4 rodadas com web e respondeu "não consegui"; o modelo emitiu
``[[HANDOFF:continuar]] vou tentar outras fontes``. O passo de autocontinuação nasce com
a conta de rodadas zerada, buscou mais quatro rodadas e deu uma 2ª resposta final (10
rodadas, 36 s). O teto termina oferecendo aprofundar: quem decide é ele.

A outra porta, achada na revisão do plano: as passadas corretivas e a retomada do mesmo
pedido recomeçavam com o teto desligado e faziam mais uma rodada de web.
docs/busca-rapida-correcoes-pos-teste-plan.md §C2.
"""

from __future__ import annotations

from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from core.agent.repeticao import AVISO_FIM_POR_TETO_WEB, pode_ler_a_web
from core.workbench.tools import WORKBENCH_TOOLS
from modules.desktop import ai_service as mod
from modules.desktop.ai_service import AIService, _EstadoDoLaco, _parou_num_teto
from modules.web_search.tools import WEB_SEARCH_TOOLS
from shared import ToolCall
from shared.ajustes import ajustes
from shared.types import IntentType, Message, MessageRole, RoutingDecision

_WEB = WEB_SEARCH_TOOLS[0]
_FETCH = next(t for t in WEB_SEARCH_TOOLS if t.name == "web_fetch")
_OUTPUT = next(t for t in WORKBENCH_TOOLS if t.name == "output_query")
_TETO = 2


@pytest.fixture(autouse=True)
def _teto_ligado(monkeypatch):
    base = ajustes()
    cfg = base.model_copy(update={"cerebro": base.cerebro.model_copy(update={"pergunta_rodadas_web_max": _TETO})})
    monkeypatch.setattr(mod, "ajustes", lambda: cfg)


def test_pode_ler_a_web_pela_tool_sem_os_argumentos():
    leituras = ajustes().cerebro.paralelo_tools
    assert pode_ler_a_web(_WEB, leituras) and pode_ler_a_web(_FETCH, leituras)
    assert not pode_ler_a_web(_OUTPUT, leituras)
    # Fora das leituras, nada sai da mesa.
    assert not pode_ler_a_web(_FETCH, [])


def test_parou_num_teto_le_o_trace_e_o_estado():
    recall = {"tool": "conversation_recall", "erro": "teto_de_paginas_no_turno"}
    assert _parou_num_teto([recall]) == "recall"
    assert _parou_num_teto(None, _EstadoDoLaco("t", paradas={"web"})) == "web"
    assert _parou_num_teto([], _EstadoDoLaco("t", rodadas_web=9)) is None
    assert _parou_num_teto(None, None) is None


# ── a passada nova de um pedido que já parou no teto ─────────────────────────

from tests.test_repeticao_por_semelhanca import _Provider, _Resp  # noqa: E402


def _svc():
    svc = object.__new__(AIService)

    class _S:
        cognitive_max_tool_rounds = 12
        default_max_tokens = 1024
        cognitive_stream_enabled = False
        cognitive_reasoning_enabled = False

    svc.settings = _S()
    return svc


async def _passada(provider, estado, tools, executor=None):
    from tests.test_cognitive_fim_das_rodadas import _Executor

    return await _svc()._run_cognitive_tool_loop(
        provider=provider, messages=[Message(role=MessageRole.USER, content="qual foi o último jogo?")],
        req_model=None, model_name="m", provider_name="p",
        tools=tools, tool_executor=executor or _Executor({"ok": True, "text": "", "vazio": True}),
        slog=None, trace=None, estado_do_laco=estado, force_tool_first=True,
    )


@pytest.mark.asyncio
async def test_o_teto_marca_o_pedido():
    provider = _Provider([
        *(_Resp(tool_calls=[ToolCall(id=f"b{i}", name="web_search", arguments={"query": f"jogo {i}"})])
          for i in range(_TETO)),
        _Resp(content="Não achei o placar; posso aprofundar."),
    ])
    estado = _EstadoDoLaco("t", pergunta=True)
    await _passada(provider, estado, [_WEB, _FETCH, _OUTPUT])
    assert estado.rodadas_web == _TETO and estado.paradas == {"web"}


@pytest.mark.asyncio
async def test_passada_corretiva_depois_do_teto_fica_sem_as_tools_de_web():
    provider = _Provider([
        _Resp(tool_calls=[ToolCall(id="o1", name="output_query", arguments={"output": "saida-servidor:x", "grep": "placar"})]),
        _Resp(content="O placar foi 2 a 1."),
    ])
    estado = _EstadoDoLaco("t", pergunta=True, rodadas_web=_TETO, paradas={"web"})
    out = await _passada(provider, estado, [_WEB, _FETCH, _OUTPUT])
    assert out == "O placar foi 2 a 1."
    assert provider.mesas[0] == {"output_query"}
    assert estado.rodadas_web == _TETO


@pytest.mark.asyncio
async def test_passada_so_com_tools_de_web_depois_do_teto_so_responde():
    provider = _Provider([_Resp(content="Com o que li: 2 a 1.")])
    estado = _EstadoDoLaco("t", pergunta=True, rodadas_web=_TETO, paradas={"web"})
    out = await _passada(provider, estado, [_WEB, _FETCH])
    assert out == "Com o que li: 2 a 1."
    assert provider.mesas == [None]
    assert provider.rodadas[0][-1].content == AVISO_FIM_POR_TETO_WEB.format(vezes=_TETO)


# ── o turno inteiro: o bloco continuar depois do teto ────────────────────────

def _pergunta() -> RoutingDecision:
    return RoutingDecision(intent=IntentType.DIRECT_RESPONSE, needs_memory=False, speech_act="question")


async def _turno(svc, slog):
    return [
        resp async for resp in svc._run_pipeline(
            decision=_pergunta(), user_message="quais os resultados da última rodada do Brasileirão?",
            history=[], sid=uuid4(), trace=None, sys_context=None, slog=slog, user_id=None,
            metadata={}, saved_msg=None, allow_clarification=False, clarification_round=1,
        )
    ]


def _eventos(slog, nome):
    return [c.args[1] for c in slog.log_event.call_args_list if c.args and c.args[0] == nome]


_BLOCO = "Não consegui confirmar os placares.\n[[HANDOFF:continuar]]Vou tentar outras fontes.[[/HANDOFF]]"


@pytest.mark.asyncio
async def test_bloco_continuar_depois_do_teto_de_web_e_descartado(monkeypatch):
    from tests.test_recusa_trava_continuacao import _svc_chat

    provider = _Provider([
        *(_Resp(tool_calls=[ToolCall(id=f"b{i}", name="web_search", arguments={"query": f"rodada {i}"})])
          for i in range(_TETO)),
        _Resp(content=_BLOCO),
        _Resp(content="Busquei de novo."),
    ])
    svc = _svc_chat(monkeypatch, provider, recusa=False, tools=[_WEB, _FETCH])
    slog = MagicMock()
    respostas = await _turno(svc, slog)
    finais = [r for r in respostas if r.is_final]
    assert len(finais) == 1 and "Não consegui confirmar" in finais[0].message
    assert "HANDOFF" not in finais[0].message
    assert len(provider.rodadas) == _TETO + 1  # o passo de continuação não rodou
    teto = _eventos(slog, "Parada — sem autocontinuação")
    assert teto and f"teto de {_TETO} rodadas com leitura da web" in teto[0]
    assert not _eventos(slog, "Pipeline Handoff")
    svc._verify_promise_continuation.assert_not_awaited()


@pytest.mark.asyncio
async def test_sem_o_teto_o_bloco_continuar_segue_valendo(monkeypatch):
    from tests.test_recusa_trava_continuacao import _svc_chat

    provider = _Provider([
        _Resp(tool_calls=[ToolCall(id="b0", name="web_search", arguments={"query": "rodada"})]),
        _Resp(content=_BLOCO),
        _Resp(content="Busquei de novo e achei."),
    ])
    svc = _svc_chat(monkeypatch, provider, recusa=False, tools=[_WEB, _FETCH])
    slog = MagicMock()
    await _turno(svc, slog)
    assert len(provider.rodadas) == 3  # o passo de continuação rodou
    assert not _eventos(slog, "Parada — sem autocontinuação")
    assert _eventos(slog, "Pipeline Handoff")


# ── as outras paradas do código (E2E 70277d42, 11/12) ────────────────────────
#
# "pesquisa 3 notebooks até R$ 4 mil": o passo 1 parou na rodada 11 por rodadas sem
# avanço, dizendo que faltavam os preços. O verificador de promessa leu isso como
# promessa, e o passo 2 (conta zerada) fez mais 24 rodadas, 70 s, para dizer o mesmo.

@pytest.mark.parametrize("parada", ["web", "liberacao", "suficiencia", "sem_avanco"])
def test_toda_parada_do_laco_fecha_a_autocontinuacao(parada):
    assert _parou_num_teto(None, _EstadoDoLaco("t", paradas={parada})) == parada


@pytest.mark.asyncio
async def test_rodadas_sem_avanco_marcam_a_parada():
    k = ajustes().cerebro.repeticoes_seguidas_max
    mesma = ToolCall(id="r", name="web_search", arguments={"query": "notebook até 4 mil"})
    provider = _Provider([
        *(_Resp(tool_calls=[mesma]) for _ in range(k + 1)),
        _Resp(content="Faltam os preços."),
    ])
    estado = _EstadoDoLaco("t")
    out = await _passada(provider, estado, [_WEB])
    assert out == "Faltam os preços." and "sem_avanco" in estado.paradas


_PROMESSA = "Ainda faltam os preços dos três modelos; vou verificar e te retorno com a tabela."


@pytest.mark.asyncio
@pytest.mark.parametrize("parou", [True, False])
async def test_verificador_de_promessa_nao_roda_depois_da_parada_sem_avanco(monkeypatch, parou):
    from tests.test_recusa_trava_continuacao import _svc_chat

    k = ajustes().cerebro.repeticoes_seguidas_max
    mesma = ToolCall(id="r", name="web_search", arguments={"query": "notebook até 4 mil"})
    rodadas = [_Resp(tool_calls=[mesma]) for _ in range(k + 1)] if parou else [_Resp(tool_calls=[mesma])]
    provider = _Provider([*rodadas, _Resp(content=_PROMESSA)])
    svc = _svc_chat(monkeypatch, provider, recusa=False, tools=[_WEB])
    slog = MagicMock()
    respostas = [
        resp async for resp in svc._run_pipeline(
            decision=RoutingDecision(intent=IntentType.DIRECT_RESPONSE, needs_memory=False),
            user_message="pesquisa 3 notebooks até R$ 4 mil e me faz uma tabela comparando",
            history=[], sid=uuid4(), trace=None, sys_context=None, slog=slog, user_id=None,
            metadata={}, saved_msg=None, allow_clarification=False, clarification_round=1,
        )
    ]
    assert respostas[-1].is_final
    parada = _eventos(slog, "Parada — sem autocontinuação")
    if parou:
        svc._verify_promise_continuation.assert_not_awaited()
        assert parada and "sem dado novo" in parada[0]
    else:
        svc._verify_promise_continuation.assert_awaited()
        assert not parada
