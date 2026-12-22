"""Comando recusado não volta pela continuação automática (fai_20261207_sgj5, F2).

Na session-72e2a568 o Daniel negou o nono comando da busca no histórico do Codex.
O turno seguinte ("parece que entrou em loop e nao respondeu") recebeu no contexto
duas mensagens sobre o mesmo comando: "permissão para comando local foi negada" e
"a conexão com o dispositivo foi encerrada antes de a execução retornar". A segunda
era falsa: o gRPC lia o pendente na aprovação sem tirá-lo, e o fim do stream o
fechava como queda de conexão (17 de 17 recusas no app.log de 08/12). O modelo
acreditou na queda, prometeu "restabelecer a conexão", o verificador de promessa
virou isso em continuação, e o Neo voltou a pedir comandos até nova recusa.

Estes testes fixam:

* a recusa no gRPC não deixa pendente para o fim do stream fechar como queda;
* a recusa fica registrada na mensagem salva (comando, pedido, turno, horário);
* a trava vale até o fim do turno seguinte do usuário e cai com uma aprovação;
* com a trava, nenhum dos caminhos de continuação automática despacha, e o
  diário registra cada descarte.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

import neo_desktop_pb2
from grpc_server import NeoDesktopServicer
from modules.desktop import ai_service as mod
from modules.desktop.ai_service import (
    AIService,
    AIServiceResponse,
    _RECUSA_DE_COMANDO,
    _mensagem_de_recusa,
    _recusa_na_janela,
)
from shared.config import Settings
from shared.types import IntentType, RoutingDecision

AGORA = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
RECUSA = {"comando": "python3 - <<'PY' …", "pedido": "e do codex vc consegue?", "turno": "t5",
          "em": AGORA.isoformat()}


def _msg(role: str, meta: dict | None = None):
    return SimpleNamespace(role=role, extra_metadata=meta or {"session_id": "s"})


def _recusada():
    return _msg("assistant", {_RECUSA_DE_COMANDO: RECUSA})


# ── a janela da trava ──────────────────────────────────────────────────────


def test_trava_no_turno_seguinte_e_solta_no_outro():
    antes = [_msg("user"), _msg("assistant"), _recusada()]
    assert _recusa_na_janela(antes + [_msg("user")], 1) == RECUSA
    # A pergunta do turno seguinte já respondida, e ainda dentro dele (passos).
    assert _recusa_na_janela(antes + [_msg("user"), _msg("assistant")], 1) == RECUSA
    assert _recusa_na_janela(antes + [_msg("user"), _msg("assistant"), _msg("user")], 1) is None
    assert _recusa_na_janela(antes + [_msg("user"), _msg("assistant"), _msg("user")], 2) == RECUSA


def test_aprovacao_depois_da_recusa_solta_a_trava():
    conversa = [_recusada(), _msg("user")]
    assert _recusa_na_janela(conversa, 1, AGORA + timedelta(seconds=5)) is None
    assert _recusa_na_janela(conversa, 1, AGORA - timedelta(seconds=5)) == RECUSA


def test_sem_recusa_ou_trava_desligada_nao_trava():
    assert _recusa_na_janela([_msg("user"), _msg("assistant"), _msg("user")], 1) is None
    assert _recusa_na_janela([_recusada(), _msg("user")], 0) is None
    assert _recusa_na_janela(None, 1) is None


@pytest.mark.asyncio
async def test_recusa_em_aberto_le_a_sessao_e_a_aprovacao_da_memoria():
    sid = uuid4()
    svc = object.__new__(AIService)
    svc.db = SimpleNamespace(fetch_session_messages=AsyncMock(return_value=[_recusada(), _msg("user")]))
    assert await svc._recusa_em_aberto(sid) == RECUSA
    kw = svc.db.fetch_session_messages.await_args.kwargs
    assert kw["roles"] == ["user", "assistant"] and kw["limit"] >= 8

    svc._aprovacoes_por_sessao = {str(sid): AGORA + timedelta(minutes=1)}
    assert await svc._recusa_em_aberto(sid) is None


@pytest.mark.asyncio
async def test_recusa_em_aberto_sem_banco_ou_com_erro_nao_trava():
    svc = object.__new__(AIService)
    svc.db = None
    assert await svc._recusa_em_aberto(uuid4()) is None
    svc.db = SimpleNamespace(fetch_session_messages=AsyncMock(side_effect=RuntimeError("caiu")))
    assert await svc._recusa_em_aberto(uuid4()) is None


# ── o registro da recusa e da aprovação ──────────────────────────────────────


def _svc_aprovacao(sid):
    svc = object.__new__(AIService)
    svc._pending_traces = {}
    svc._pending_actuations = {str(sid): {
        "kind": "shell", "command": "sqlite3 x.db .tables", "user_message": "e do codex",
        "metadata": {"_operation_turn_id": "turno-5"},
    }}
    svc.sessions = SimpleNamespace(
        get_or_create_session=AsyncMock(return_value=SimpleNamespace(id=sid, user_id=None)),
        add_message=AsyncMock(),
    )
    return svc


@pytest.mark.asyncio
async def test_recusa_fica_na_mensagem_salva():
    sid = uuid4()
    svc = _svc_aprovacao(sid)
    out = [r async for r in svc.process_command_approval(
        session_id=sid, command_id="c1", approved=False, command="sqlite3 x.db .tables",
        user_message="e do codex",
    )]
    assert out[-1].is_final and "negada" in out[-1].message
    assert "`sqlite3 x.db .tables`" in out[-1].message
    assert svc.sessions.add_message.await_args.kwargs["content"] == out[-1].message
    kw = svc.sessions.add_message.await_args.kwargs
    recusa = kw["metadata"][_RECUSA_DE_COMANDO]
    assert recusa["comando"] == "sqlite3 x.db .tables" and recusa["pedido"] == "e do codex"
    assert recusa["turno"] == "turno-5"
    assert datetime.fromisoformat(recusa["em"]).tzinfo is not None
    assert str(sid) not in svc._pending_actuations


@pytest.mark.asyncio
async def test_aprovacao_fica_na_memoria_e_solta_a_trava():
    sid = uuid4()
    svc = _svc_aprovacao(sid)
    recusa = {**RECUSA, "em": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()}
    svc.db = SimpleNamespace(fetch_session_messages=AsyncMock(return_value=[
        _msg("assistant", {_RECUSA_DE_COMANDO: recusa}), _msg("user"),
    ]))
    assert await svc._recusa_em_aberto(sid) == recusa
    [r async for r in svc.process_command_approval(
        session_id=sid, command_id="c2", approved=True, command="sqlite3 x.db .tables",
    )]
    assert await svc._recusa_em_aberto(sid) is None


# ── gRPC: a recusa não vira "a conexão caiu" ─────────────────────────────────


class _Contexto:
    def invocation_metadata(self):
        return ()

    async def abort(self, *a, **k):  # pragma: no cover - não pode acontecer aqui
        raise AssertionError("stream abortado")


async def _mensagens(*msgs):
    for m in msgs:
        yield m


def _servicer(aprovacao):
    salvas: list[str] = []

    async def add_message(**kw):
        salvas.append(kw["content"])

    ai = SimpleNamespace(
        db=None,
        sessions=SimpleNamespace(add_message=add_message),
        process_command_approval=aprovacao,
    )
    servicer = NeoDesktopServicer(ai)
    return servicer, salvas


@pytest.mark.asyncio
async def test_recusa_no_grpc_nao_deixa_pendente_para_o_fim_do_stream():
    sid = str(uuid4())

    async def negar(**kw):
        yield AIServiceResponse(
            intent=IntentType.CLIENT_TOOL, session_id=kw["session_id"],
            message="Execução cancelada: permissão para comando local foi negada.", is_final=True,
        )

    servicer, salvas = _servicer(negar)
    servicer._pending[sid] = {"flow": "client_command", "command": "python3 - <<'PY'", "session_id": sid}
    msg = neo_desktop_pb2.DesktopMessage(
        session_id=sid, command_approval=neo_desktop_pb2.CommandApproval(command_id="c9", approved=False),
    )
    saidas = [m async for m in servicer.ExecuteTask(_mensagens(msg), _Contexto())]
    import asyncio
    await asyncio.sleep(0)  # o `_persist` do fechamento roda numa task

    assert any("negada" in m.response.message for m in saidas)
    assert servicer._pending == {}
    assert not any("conexão com o dispositivo foi encerrada" in s for s in salvas)


@pytest.mark.asyncio
async def test_aprovacao_no_grpc_guarda_o_pendente_do_comando_aprovado():
    sid = str(uuid4())
    vistos = {}

    async def aprovar(**kw):
        vistos.update(kw)
        yield AIServiceResponse(
            intent=IntentType.CLIENT_TOOL, session_id=kw["session_id"], is_final=False,
            tool_request={"tool_call_id": "t1", "tool_name": "execute_command",
                          "arguments": "{}", "requires_approval": False},
            metadata={"flow": "client_command_approved", "tool_call_id": "t1", "command": "ls"},
        )

    servicer, _ = _servicer(aprovar)
    servicer._pending[sid] = {"flow": "client_command", "command": "ls", "user_message": "lista",
                              "session_id": sid}
    msg = neo_desktop_pb2.DesktopMessage(
        session_id=sid, command_approval=neo_desktop_pb2.CommandApproval(command_id="c1", approved=True),
    )
    guardados = []
    tirar = servicer._take_pending

    def espiar(chave):
        guardados.append(dict(servicer._pending.get(chave) or {}))
        return tirar(chave)

    servicer._take_pending = espiar
    [m async for m in servicer.ExecuteTask(_mensagens(msg), _Contexto())]
    assert vistos["command"] == "ls" and vistos["user_message"] == "lista"
    # No fim do stream o pendente é o do comando aprovado, com a pergunta de origem.
    assert guardados[-1]["flow"] == "client_command_approved"
    assert guardados[-1]["user_message"] == "lista" and guardados[-1]["tool_call_id"] == "t1"


# ── os caminhos de continuação, no handler de verdade ────────────────────────


def _raiz() -> RoutingDecision:
    return RoutingDecision(intent=IntentType.DIRECT_RESPONSE, needs_memory=False, onde="maquina")


def _svc_chat(monkeypatch, provider, *, recusa, max_rounds=None, tools=()):
    from tests.test_cognitive_fim_das_rodadas import _Executor

    extra = {"cognitive_max_tool_rounds": max_rounds} if max_rounds else {}
    svc = AIService.__new__(AIService)
    svc.settings = Settings(
        cognitive_tools_enabled=True, cognitive_stream_enabled=False, workbench_enabled=False,
        pipeline_handoff_enabled=True, pipeline_self_handoff_enabled=True, **extra,
    )
    svc.pks = svc.preferences = svc.skill_library = svc.db = svc.context_selector = svc.schedule_service = None
    svc.sessions = SimpleNamespace(add_message=AsyncMock(), recover_context=AsyncMock(return_value=[]))
    svc.agent = SimpleNamespace(tool_executor=None)
    svc._build_legacy_prompt = AsyncMock(return_value="Responda.")
    svc._build_home_assistant_context_note = AsyncMock(return_value=None)
    svc._client_brain = AsyncMock(return_value=("teste", "m"))
    svc.llm = SimpleNamespace(get_provider=lambda _: provider)
    svc._with_composition_tools = lambda ex, **_: ex
    svc._com_busca_por_item = lambda ex, **_: ([], ex)
    svc._fresh_image_attachments = AsyncMock(return_value={})
    svc._verify_promise_continuation = AsyncMock(return_value=None)
    svc._pendurar_promessa_da_retomada = AsyncMock(return_value=False)
    svc._spawn_bg = lambda coro, **_: coro.close()
    svc._recusa_em_aberto = AsyncMock(return_value=RECUSA if recusa else None)
    monkeypatch.setattr(mod, "CognitiveReadExecutor", lambda **_: _Executor({"ok": True}))
    monkeypatch.setattr(mod, "cognitive_tools_for", lambda _: list(tools))
    return svc


async def _turno(svc, slog):
    return [
        resp async for resp in svc._run_pipeline(
            decision=_raiz(), user_message="parece que entrou em loop e nao respondeu",
            history=[], sid=uuid4(), trace=None, sys_context=None, slog=slog, user_id=None,
            metadata={}, saved_msg=None, allow_clarification=False, clarification_round=1,
        )
    ]


def _descartes(slog) -> list[str]:
    return [
        c.args[1] for c in slog.log_event.call_args_list
        if c.args and c.args[0] == "Continuação descartada (comando recusado)"
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("recusa", [True, False])
async def test_bloco_continuar_escrito_pelo_modelo(monkeypatch, recusa):
    from tests.test_cognitive_fim_das_rodadas import _Provider, _Resp

    provider = _Provider([
        _Resp(content="A conexão caiu.\n[[HANDOFF:continuar]]Rode de novo a consulta no banco do Codex.[[/HANDOFF]]"),
        _Resp(content="Rodei de novo."),
    ])
    svc = _svc_chat(monkeypatch, provider, recusa=recusa)
    slog = MagicMock()
    respostas = await _turno(svc, slog)
    assert respostas[-1].is_final
    assert len(provider.rodadas) == (1 if recusa else 2)
    descartes = _descartes(slog)
    assert bool(descartes) is recusa
    if recusa:
        assert "[[HANDOFF:continuar]]" in descartes[0] and "Rode de novo a consulta" in descartes[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("recusa", [True, False])
async def test_verificador_de_promessa(monkeypatch, recusa):
    from tests.test_cognitive_fim_das_rodadas import _Provider, _Resp

    provider = _Provider([_Resp(content="A execução travou. Vou tentar restabelecer a conexão e retomar.")])
    svc = _svc_chat(monkeypatch, provider, recusa=recusa)
    slog = MagicMock()
    respostas = await _turno(svc, slog)
    assert respostas[-1].is_final
    if recusa:
        svc._verify_promise_continuation.assert_not_awaited()
        assert "verificador de promessa" in _descartes(slog)[0]
    else:
        svc._verify_promise_continuation.assert_awaited()
        assert _descartes(slog) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("recusa", [True, False])
async def test_teto_de_rodadas(monkeypatch, recusa):
    from core.cognitive import cognitive_tools_for
    from shared import ToolCall
    from tests.test_cognitive_fim_das_rodadas import _Provider, _Resp

    tools = [t for t in cognitive_tools_for(uuid4()) if t.name == "search_pks"]
    provider = _Provider([
        _Resp(tool_calls=[ToolCall(name="search_pks", arguments={"query": "codex"})]),
        _Resp(content="Li o que havia."),
        _Resp(content="Terminei."),
    ])
    svc = _svc_chat(monkeypatch, provider, recusa=recusa, max_rounds=1, tools=tools)
    slog = MagicMock()
    respostas = await _turno(svc, slog)
    assert respostas[-1].is_final
    if recusa:
        assert len(provider.rodadas) == 2
        assert "teto de rodadas" in _descartes(slog)[0]
    else:
        assert len(provider.rodadas) == 3  # o passo de continuação do teto rodou


@pytest.mark.asyncio
@pytest.mark.parametrize("recusa", [True, False])
async def test_then_de_job_no_turno_retomado(monkeypatch, recusa):
    from tests.test_cognitive_fim_das_rodadas import _Provider, _Resp

    provider = _Provider([_Resp(content="Abri a tarefa e vou comparar os resultados quando ela terminar.")])
    svc = _svc_chat(monkeypatch, provider, recusa=recusa)
    slog = MagicMock()
    [r async for r in svc._handle_direct_response(
        uuid4(), "compara os dois", [], _raiz(), slog=slog, enable_handoff=False,
    )]
    if recusa:
        svc._pendurar_promessa_da_retomada.assert_not_awaited()
        assert "then de job" in _descartes(slog)[0]
    else:
        svc._pendurar_promessa_da_retomada.assert_awaited()


@pytest.mark.asyncio
async def test_turno_sem_nada_para_continuar_nao_consulta_a_sessao(monkeypatch):
    from tests.test_cognitive_fim_das_rodadas import _Provider, _Resp

    provider = _Provider([_Resp(content="O comando foi recusado no card, então parei ali.")])
    svc = _svc_chat(monkeypatch, provider, recusa=True)
    await _turno(svc, MagicMock())
    svc._recusa_em_aberto.assert_not_awaited()


# ── o cérebro pede de novo o comando negado (sessão 3040abb6, 08/12) ─────────
#
# Depois da recusa, "parece que entrou em loop e nao respondeu" foi ao cognitivo, e a
# 1ª rodada chamou `run_command` com o MESMO `sqlite3`: abriu outro card e não disse
# que o comando tinha sido negado. A 1ª chamada recebe o aviso; a 2ª vai ao card.

SQL = 'sqlite3 ~/.codex/thread_history_1.sqlite ".tables"'
RECUSA_SQL = {"comando": SQL, "pedido": "roda no terminal sqlite3 … e me diz quais tabelas tem",
              "turno": None, "em": "2026-12-08T14:45:42.908709+00:00"}


def _run_command(comando: str, n: int = 1):
    from shared import ToolCall

    return ToolCall(id=f"rc{n}", name="run_command", arguments={"command": comando, "working_dir": "/Users/usuario"})


async def _laco(recusa, respostas, estado=None):
    from core.authority import TurnAuthority, bind_authority, reset_authority
    from core.cognitive import cognitive_tools_for
    from modules.desktop.tools import DESKTOP_TOOLS
    from shared.types import Message, MessageRole
    from tests.test_cognitive_url_de_memoria_e_imagem import _Executor, _Provider, _svc

    svc = _svc()
    svc._recusa_em_aberto = AsyncMock(return_value=recusa)
    provider = _Provider(respostas)
    slog = MagicMock()
    token = bind_authority(TurnAuthority(session_id="3040abb6-a03f-4aac-89a4-f4bb45f78f01"))
    try:
        await svc._run_cognitive_tool_loop(
            provider=provider,
            messages=[Message(role=MessageRole.USER, content="parece que entrou em loop e nao respondeu")],
            req_model=None, model_name="m", provider_name="p",
            tools=cognitive_tools_for(uuid4()) + DESKTOP_TOOLS, tool_executor=_Executor({}),
            slog=slog, trace=None, estado_do_laco=estado,
        )
    finally:
        reset_authority(token)
    return provider, slog, svc


@pytest.mark.asyncio
async def test_mesmo_comando_negado_vira_aviso_e_nao_abre_card():
    from tests.test_cognitive_url_de_memoria_e_imagem import _Resp

    provider, slog, svc = await _laco(RECUSA_SQL, [
        _Resp(tool_calls=[_run_command("sqlite3   ~/.codex/thread_history_1.sqlite  \".tables\"")]),
        _Resp(content="O comando ficou sem a sua permissão, então não rodou."),
    ])
    aviso = provider.rodadas[-1][-1].content
    assert "NEGOU este mesmo comando no card às 14:45 UTC" in aviso
    assert "conexão" not in aviso and "tentar de novo" in aviso
    assert any(c.args[0] == "Comando recusado pedido de novo" for c in slog.log_event.call_args_list)
    svc._recusa_em_aberto.assert_awaited_once_with("3040abb6-a03f-4aac-89a4-f4bb45f78f01")


@pytest.mark.asyncio
async def test_segundo_pedido_no_mesmo_turno_vai_ao_card():
    from modules.desktop.ai_service import ClientActuationRequested
    from tests.test_cognitive_url_de_memoria_e_imagem import _Resp

    with pytest.raises(ClientActuationRequested) as pedido:
        await _laco(RECUSA_SQL, [
            _Resp(tool_calls=[_run_command(SQL, 1)]),
            _Resp(tool_calls=[_run_command(SQL, 2)]),
            _Resp(content="x"),
        ])
    assert pedido.value.tool_name == "run_command" and pedido.value.arguments["command"] == SQL


@pytest.mark.asyncio
@pytest.mark.parametrize("recusa", [None, {**RECUSA_SQL, "comando": "ls ~/.codex"}])
async def test_sem_recusa_ou_outro_comando_vai_ao_card(recusa):
    from modules.desktop.ai_service import ClientActuationRequested
    from tests.test_cognitive_url_de_memoria_e_imagem import _Resp

    with pytest.raises(ClientActuationRequested):
        await _laco(recusa, [_Resp(tool_calls=[_run_command(SQL)]), _Resp(content="x")])


@pytest.mark.asyncio
async def test_aviso_vale_uma_vez_no_pedido_mesmo_depois_de_ir_ao_mac():
    from modules.desktop.ai_service import ClientActuationRequested, _EstadoDoLaco
    from tests.test_cognitive_url_de_memoria_e_imagem import _Resp

    estado = _EstadoDoLaco(turno="t")
    await _laco(RECUSA_SQL, [_Resp(tool_calls=[_run_command(SQL)]), _Resp(content="Ficou sem permissão.")], estado)
    # a passada seguinte do mesmo pedido (volta do Mac) não avisa de novo: vai ao card
    with pytest.raises(ClientActuationRequested):
        await _laco(RECUSA_SQL, [_Resp(tool_calls=[_run_command(SQL)]), _Resp(content="x")], estado)


# ── o histórico diz o que foi negado; o atalho do classificador não chuta ────
#
# session-3040abb6 (08/12): depois de duas recusas do sqlite3, "pode tentar de
# novo" foi ao atalho do classificador, que escolheu `df -h` (o exemplo do próprio
# prompt) e abriu card para ele. O histórico só dizia "permissão para comando
# local foi negada", sem o comando.


def test_mensagem_de_recusa_nomeia_o_comando():
    assert _mensagem_de_recusa("sqlite3  ~/.codex/x.sqlite \".tables\"") == (
        "Execução cancelada: permissão negada para o comando "
        "`sqlite3 ~/.codex/x.sqlite \".tables\"`."
    )
    assert _mensagem_de_recusa("") == "Execução cancelada: permissão para comando local foi negada."
    longo = _mensagem_de_recusa("echo " + "a" * 400)
    assert len(longo) < 260 and "…`" in longo


def test_janela_do_atalho_cobre_a_conversa_da_3040abb6():
    """Recusa, "parece que entrou em loop de novo", resposta, "pode tentar de novo"."""
    conversa = [_recusada(), _msg("user"), _msg("assistant"), _msg("user")]
    assert _recusa_na_janela(conversa, 1) is None
    assert _recusa_na_janela(conversa, 3) == RECUSA


def _atalho(comando="df -h"):
    return RoutingDecision(
        intent=IntentType.CLIENT_TOOL, confidence=1.0, tool_name="run_command",
        tool_arguments={"command": comando, "working_dir": None, "timeout": 60},
        raw_command=comando, requires_approval=True,
    )


@pytest.mark.asyncio
async def test_atalho_de_comando_depois_de_recusa_vai_ao_cerebro():
    svc = object.__new__(AIService)
    svc._recusa_em_aberto = AsyncMock(return_value=RECUSA)
    slog = MagicMock()
    decision = await svc._atalho_de_comando_depois_de_recusa(_atalho(), "s1", slog)
    assert decision.intent == IntentType.DIRECT_RESPONSE
    assert decision.tool_name is None and decision.raw_command is None
    assert decision.tool_arguments is None and decision.requires_approval is False
    svc._recusa_em_aberto.assert_awaited_once_with("s1", turnos=3)
    titulo, texto = slog.log_event.call_args.args
    assert titulo == "Atalho de comando depois de recusa" and "`df -h`" in texto


@pytest.mark.asyncio
async def test_atalho_sem_recusa_segue_para_o_card():
    svc = object.__new__(AIService)
    svc._recusa_em_aberto = AsyncMock(return_value=None)
    original = _atalho()
    assert await svc._atalho_de_comando_depois_de_recusa(original, "s1") is original


@pytest.mark.asyncio
async def test_atalho_com_janela_zero_nao_le_a_sessao(monkeypatch):
    svc = object.__new__(AIService)
    svc._recusa_em_aberto = AsyncMock(return_value=RECUSA)
    cfg = SimpleNamespace(cerebro=SimpleNamespace(recusa_atalho_turnos=0, recusa_trava_turnos=1))
    monkeypatch.setattr(mod, "ajustes", lambda: cfg)
    original = _atalho()
    assert await svc._atalho_de_comando_depois_de_recusa(original, "s1") is original
    svc._recusa_em_aberto.assert_not_awaited()


@pytest.mark.asyncio
async def test_recusa_em_aberto_usa_a_janela_pedida():
    sid = uuid4()
    svc = object.__new__(AIService)
    svc.db = SimpleNamespace(fetch_session_messages=AsyncMock(return_value=[
        _recusada(), _msg("user"), _msg("assistant"), _msg("user"),
    ]))
    assert await svc._recusa_em_aberto(sid) is None
    assert await svc._recusa_em_aberto(sid, turnos=3) == RECUSA
