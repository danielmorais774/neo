"""Poda de prévias consultáveis durante o laço, sem perder as evidências originais."""
from uuid import uuid4

import pytest

import modules.desktop.ai_service as modulo
from core.authority.turn import turno_de_fundo
from core.workbench.outputs import OUTPUTS_DIR
from core.workbench.recibos import recibo_da_saida_salva
from core.workbench.tools import WORKBENCH_TOOLS
from shared import ToolCall, ToolResult
from shared.ajustes import Ajustes, ToolOutput
from shared.types import Message, MessageRole
from tests.test_cognitive_tool_loop import _Resp, _ScriptedProvider, _svc


@pytest.mark.asyncio
@pytest.mark.parametrize(("poda", "teto", "espera_recibo"), [(True, 100, True), (False, 100, False), (True, 12000, False)])
async def test_saida_antiga_vira_recibo_no_envio_apos_duas_rodadas(monkeypatch, poda, teto, espera_recibo):
    dono = uuid4()
    config = Ajustes(tool_output=ToolOutput(poda=poda, poda_teto_tokens=teto, contas=[dono]))
    monkeypatch.setattr(modulo, "ajustes", lambda: config)
    ref = "20261205-100000-1affa1.json"
    dados = {
        "ok": True, "truncated": True, "output": ref, "saved_to": f"{OUTPUTS_DIR}/{ref}",
        "stdout": "PREVIA-ANTIGA " * 60,
    }
    notas = [
        dados,
        {"ok": True, "stdout": "RESULTADO-RECENTE-1"},
        {"ok": True, "stdout": "RESULTADO-RECENTE-2"},
    ]

    class Provider(_ScriptedProvider):
        async def complete(self, *, messages, **kwargs):
            enviados.append("\n".join(m.content for m in messages))
            return await super().complete(messages=messages, **kwargs)

    class Executor:
        async def execute_tool_call(self, tool_call):
            return ToolResult(
                tool_call_id=tool_call.id, name=tool_call.name,
                result=notas.pop(0), execution_time=0.0,
            )

    enviados = []
    provider = Provider([
        *[_Resp(tool_calls=[ToolCall(
            id=str(uuid4()), name="neo_bash", arguments={"command": f"echo {i}"},
        )]) for i in range(3)],
        _Resp(content="A consulta terminou."),
    ])
    messages = [Message(role=MessageRole.USER, content="Consulte os três resultados.")]
    with turno_de_fundo(user_id=dono):
        saida = await _svc({"cognitive_max_tool_rounds": 4})._run_cognitive_tool_loop(
            provider=provider, messages=messages, req_model=None, model_name="m",
            provider_name="p", tools=list(WORKBENCH_TOOLS), tool_executor=Executor(),
            slog=None, trace=None,
        )

    assert saida == "A consulta terminou."
    assert "PREVIA-ANTIGA" in enviados[-2]
    assert "RESULTADO-RECENTE-1" in enviados[-1] and "RESULTADO-RECENTE-2" in enviados[-1]
    assert ("PREVIA-ANTIGA" not in enviados[-1]) is espera_recibo
    assert (f"output_query(output={ref!r})" in enviados[-1]) is espera_recibo
    assert any("PREVIA-ANTIGA" in m.content for m in messages)


def test_referencia_irrecuperavel_preserva_o_resultado_original():
    assert recibo_da_saida_salva("neo_bash", {
        "ok": True, "truncated": True, "output": "20261205-100000-1affa1.json",
    }) is None
    assert recibo_da_saida_salva("email_buscar", {
        "ok": True, "truncated": True, "output": "20261205-100000-1affa1.json",
        "saved_to": f"{OUTPUTS_DIR}/20261205-100000-1affa1.json",
    }) is None
