"""Trava determinística contra comando que cruza o sandbox e o disco do usuário.

Um comando para a máquina dele que cita `/workspace` (o sandbox da VPS) nunca roda lá:
vira turno do cérebro. E `save_generated_file` só sai com `file_id` que existe no
catálogo. A classificação de erro que morava aqui saiu com o roteiro de recuperação
(docs/terminal-e-busca-local-plan.md, F1a); a falha de shell agora vai direto ao
cérebro, ver tests/test_falha_de_shell_vai_ao_cerebro.py.
"""

from uuid import uuid4

import pytest

from modules.desktop.ai_service import AIService
from shared.types import IntentType, RoutingDecision


def _svc():
    return object.__new__(AIService)


# ── Trava determinística contra comando cruzando sandbox↔disco do usuário ──
# sessão ef4f723c: a explicação de topologia estava no prompt do classificador
# NESSA MESMA chamada e ele gerou `mv /workspace/...` mesmo assim — prosa
# sozinha não é confiável o bastante, então trava por código também.

def _svc_que_desvia():
    """O comando com /workspace não é mais beco sem saída: vira turno do cérebro
    (sessão f33632b4, interações 8 e 9 — o pedido morria num "baixe pelo botão")."""
    svc = _svc()
    capturado: dict = {}

    async def _cerebro(session_id, user_message, history, decision, trace, sys_context, **kw):
        capturado["decision"] = decision
        from modules.desktop.ai_service import AIServiceResponse

        yield AIServiceResponse(intent=IntentType.DIRECT_RESPONSE, session_id=session_id, message="cérebro", is_final=True)

    svc._handle_direct_response = _cerebro

    # O contexto do turno que o cérebro recebe (fai_20261207_8x4r) não é o assunto aqui.
    async def _sem_contexto(*a, **kw):
        return "", {}, False

    svc._contexto_do_sistema = _sem_contexto
    return svc, capturado


@pytest.mark.asyncio
async def test_client_tool_blocks_raw_command_referencing_workspace():
    svc, capturado = _svc_que_desvia()
    decision = RoutingDecision(
        intent=IntentType.CLIENT_TOOL,
        raw_command="mv /workspace/extrato.xlsx /Users/usuario/Desktop/extrato.xlsx",
        needs_plan=False,
    )
    responses = [
        r async for r in svc._handle_client_tool(
            session_id=uuid4(),
            user_message="coloca esse arquivo na minha area de trabalho",
            decision=decision,
        )
    ]
    assert all(r.command_request is None and r.tool_request is None for r in responses)
    assert responses[-1].message == "cérebro"
    assert capturado["decision"].intent is IntentType.DIRECT_RESPONSE
    assert "/workspace" in capturado["decision"].explanation


@pytest.mark.asyncio
async def test_client_tool_blocks_workspace_in_tool_arguments_command():
    svc, capturado = _svc_que_desvia()
    decision = RoutingDecision(
        intent=IntentType.CLIENT_TOOL,
        tool_name="run_command",
        tool_arguments={"command": "curl -o /Users/usuario/Desktop/x.csv http://localhost/workspace/x.csv"},
        needs_plan=False,
    )
    responses = [
        r async for r in svc._handle_client_tool(
            session_id=uuid4(), user_message="baixa esse arquivo", decision=decision,
        )
    ]
    assert all(r.command_request is None and r.tool_request is None for r in responses)
    assert capturado["decision"].intent is IntentType.DIRECT_RESPONSE


# ── Camada 3: file_id não fundamentado nunca é despachado pro desktop ─────
# sessão bd7a304d: o cognitivo gerou o CSV mas nunca chamou file_save (não
# existe file_id real). Numa mensagem seguinte ("envia pra area de
# trabalho"), o classificador inventou file_id="f8d" a partir do PREFIXO de
# um id de TRANSAÇÃO financeira não relacionada que aparecia no histórico
# (fin_statement: "id f8d35492") — o mesmo 404 de test_http_404_is_not_command_not_found
# acima, só que pego ANTES do dispatch em vez de depois do erro.

class _FakeFileStore:
    def __init__(self, known: dict[str, object] | None = None):
        self._known = known or {}

    async def get(self, file_id):
        return self._known.get(str(file_id))


@pytest.mark.asyncio
async def test_client_tool_blocks_save_generated_file_with_ungrounded_file_id():
    svc, capturado = _svc_que_desvia()
    svc.file_store = _FakeFileStore()  # catálogo vazio — "f8d" não existe
    decision = RoutingDecision(
        intent=IntentType.CLIENT_TOOL,
        tool_name="save_generated_file",
        tool_arguments={
            "file_id": "f8d",
            "file_name": "relatorio_financas.csv",
            "destination": "desktop",
        },
        needs_plan=False,
    )
    responses = [
        r async for r in svc._handle_client_tool(
            session_id=uuid4(), user_message="envia para area de trabalho", decision=decision,
        )
    ]
    assert all(r.tool_request is None for r in responses)
    # Não despacha E não morre em "peça de novo": o cérebro assume (sessão 9b0b10cc).
    assert capturado["decision"].intent is IntentType.DIRECT_RESPONSE
    assert "sem arquivo no catálogo" in capturado["decision"].explanation


@pytest.mark.asyncio
async def test_client_tool_allows_save_generated_file_with_real_file_id():
    """Controle: file_id que existe de verdade no catálogo passa reto pro dispatch."""
    svc = _svc()
    real_id = "b6e6c9d0-6e60-4f7a-9f2a-3d9a4e9b2f10"
    svc.file_store = _FakeFileStore({real_id: object()})
    decision = RoutingDecision(
        intent=IntentType.CLIENT_TOOL,
        tool_name="save_generated_file",
        tool_arguments={
            "file_id": real_id,
            "file_name": "relatorio_financas.csv",
            "destination": "desktop",
        },
        needs_plan=False,
    )
    responses = [
        r async for r in svc._handle_client_tool(
            session_id=uuid4(), user_message="envia para area de trabalho", decision=decision,
        )
    ]
    assert any(r.tool_request is not None for r in responses)


@pytest.mark.asyncio
async def test_client_tool_allows_normal_command():
    """Comando legítimo (sem /workspace/) passa reto pela trava."""
    svc = _svc()
    decision = RoutingDecision(
        intent=IntentType.CLIENT_TOOL,
        raw_command="df -h",
        explanation="Verificando espaço em disco",
        needs_plan=False,
    )
    responses = [
        r async for r in svc._handle_client_tool(
            session_id=uuid4(), user_message="quanto espaço tenho no disco?", decision=decision,
        )
    ]
    assert len(responses) == 2
    assert responses[1].command_request is not None
    assert responses[1].command_request["command"] == "df -h"
