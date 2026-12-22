"""A rodada que vem depois do começo do turno usa o contexto do índice do turno (fai_20261207_fxc7).

Diário 9ef4f00f (06/12): "salva o neo-teste-f1.pdf de novo na area de trabalho". O índice
trouxe 161 tokens desta conversa. Depois do Tool Result, a rodada foi ao prompt com 5
trechos da busca antiga ("tenta de novo", "kontopiadej") e sem o contexto do índice:
o contexto nascia no começo do turno e só chegava a duas das chamadas de
`_handle_direct_response`. A volta de ferramenta do cliente, os desvios de
`_handle_client_tool` e o fallback do Home Assistant chamavam sem ele.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from core.agent.register import Register
from core.memory.indice_prompt import ContextoDoIndice
from modules.desktop import ai_service as mod
from modules.desktop.ai_service import AIService
from shared.ajustes import Ajustes, IndiceDeContexto
from shared.config import Settings
from shared.types import IntentType, RoutingDecision

PEDIDO = "salva o neo-teste-f1.pdf de novo na area de trabalho"
BLOCO = "--- DESTA CONVERSA ---\n> o neo-teste-f1.pdf foi salvo na área de trabalho às 18h"
TURNO = "c0ffee00-0000-4000-8000-000000000001"


class _Parou(Exception):
    pass


@pytest.fixture
def dono(monkeypatch):
    """Conta com o índice ligado, como a do piloto."""
    dono = uuid4()
    config = Ajustes(indice=IndiceDeContexto(modo="ligado", contas=[dono], busca_sombra_dono=str(dono)))
    monkeypatch.setattr(mod, "ajustes", lambda: config)
    return dono


def _servico():
    """O handler de verdade, parado logo que o prompt é montado."""
    svc = AIService.__new__(AIService)
    svc.settings = Settings(cognitive_tools_enabled=False)
    svc.sessions = SimpleNamespace(
        recover_context=AsyncMock(return_value=[]),
        get_history=AsyncMock(return_value=[]),
    )
    svc.pks = svc.preferences = svc.skill_library = svc.db = None
    svc._session_birra = {}
    svc._birra_armed = lambda sid: False
    svc._contexto_do_sistema = AsyncMock(return_value=(None, {}, False))
    svc.montado = {}

    async def build_prompt(**kw):
        svc.montado.update(kw)
        raise _Parou

    svc.context_selector = SimpleNamespace(build_prompt=build_prompt)
    return svc


def _contexto():
    return ContextoDoIndice(BLOCO, {"status": "ok", "nivel": "N1", "tokens": 161})


@pytest.mark.asyncio
async def test_volta_de_ferramenta_do_cliente_usa_o_contexto_do_turno_e_nao_a_busca_antiga(dono):
    """O caso da 9ef4f00f: a retomada depois do Tool Result."""
    svc, sid = _servico(), uuid4()
    svc._guardar_estado_do_turno(sid, {"_operation_turn_id": TURNO}, contexto_indice=_contexto())
    pend = {"metadata": {"_operation_turn_id": TURNO}, "user_id": str(dono), "depth": 0, "steps": []}

    with pytest.raises(_Parou):
        async for _ in svc._reenter_cognitive(
            sid, user_message=PEDIDO, pend=pend, extra_note=None, slog=None, trace=None,
        ):
            pass

    svc.sessions.recover_context.assert_not_awaited()
    assert svc.montado["contexto_indice"].texto == BLOCO
    assert svc.montado["recovered_context"] == []


@pytest.mark.asyncio
async def test_desvio_do_client_tool_para_o_cerebro_tambem_usa_o_contexto_do_turno(dono):
    """Outra entrada da mesma classe: o comando do classificador citava o sandbox."""
    svc, sid = _servico(), uuid4()
    svc._fix_command_quoting = lambda comando, *_: comando
    meta = {"_operation_turn_id": TURNO}
    svc._guardar_estado_do_turno(sid, meta, contexto_indice=_contexto())
    decisao = RoutingDecision(
        intent=IntentType.CLIENT_TOOL, needs_memory=True,
        raw_command="cp /workspace/neo-teste-f1.pdf ~/Desktop/",
    )

    with pytest.raises(_Parou):
        async for _ in svc._handle_client_tool(
            sid, PEDIDO, decisao, user_id=dono, metadata=meta, history=[],
        ):
            pass

    svc.sessions.recover_context.assert_not_awaited()
    assert svc.montado["contexto_indice"].texto == BLOCO


@pytest.mark.asyncio
async def test_contexto_de_outro_turno_nao_serve_e_a_busca_antiga_nao_entra_no_lugar(dono):
    svc, sid = _servico(), uuid4()
    svc._guardar_estado_do_turno(sid, {"_operation_turn_id": TURNO}, contexto_indice=_contexto())
    decisao = RoutingDecision(intent=IntentType.DIRECT_RESPONSE, needs_memory=True)

    with pytest.raises(_Parou):
        async for _ in svc._handle_direct_response(
            sid, PEDIDO, [], decisao, user_id=dono, metadata={"_operation_turn_id": "outro-turno"},
        ):
            pass

    svc.sessions.recover_context.assert_not_awaited()
    assert svc.montado["contexto_indice"] is None


@pytest.mark.asyncio
async def test_conta_fora_do_indice_continua_com_a_busca_antiga(dono):
    """Até a F10a, quem não está em `[indice] contas` segue como antes."""
    svc, sid = _servico(), uuid4()
    decisao = RoutingDecision(intent=IntentType.DIRECT_RESPONSE, needs_memory=True)

    with pytest.raises(_Parou):
        async for _ in svc._handle_direct_response(
            sid, PEDIDO, [], decisao, user_id=uuid4(), metadata={"_operation_turn_id": TURNO},
        ):
            pass

    svc.sessions.recover_context.assert_awaited_once()


@pytest.mark.parametrize("fonte", ["schedule", "bot_step"])
def test_turno_agendado_e_sessao_filha_ficam_fora_como_no_comeco_do_turno(fonte):
    dono = uuid4()
    config = IndiceDeContexto(modo="ligado", contas=[dono], busca_sombra_dono=str(dono))
    assert mod._indice_ativo_no_turno(dono, {}, config)
    assert not mod._indice_ativo_no_turno(dono, {"source": fonte}, config)


def test_turno_sem_contexto_apaga_o_do_turno_anterior():
    svc, sid = AIService.__new__(AIService), uuid4()
    svc._guardar_estado_do_turno(sid, {"_operation_turn_id": "t-1"}, contexto_indice=_contexto())
    assert svc._contexto_do_turno(sid, {"_operation_turn_id": "t-1"}).texto == BLOCO

    svc._guardar_estado_do_turno(sid, {"_operation_turn_id": "t-2"}, contexto_indice=None)

    assert svc._contexto_do_turno(sid, {"_operation_turn_id": "t-1"}) is None
    assert svc._contexto_do_turno(sid, {"_operation_turn_id": "t-2"}) is None
    assert svc._contexto_do_turno(sid, {}) is None


@pytest.mark.asyncio
async def test_retomada_leva_o_registro_de_tom_da_sessao_como_as_outras_continuacoes(dono):
    svc, sid = _servico(), uuid4()
    svc._session_registers = {str(sid): Register.OFICINA}
    pend = {"metadata": {"_operation_turn_id": TURNO}, "user_id": str(dono), "depth": 0, "steps": []}

    with pytest.raises(_Parou):
        async for _ in svc._reenter_cognitive(
            sid, user_message=PEDIDO, pend=pend, extra_note=None, slog=None, trace=None,
        ):
            pass

    assert svc.montado["register"] is Register.OFICINA
