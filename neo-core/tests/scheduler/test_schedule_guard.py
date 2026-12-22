"""Pedido com hora respondido sem tool de agenda (sessão edde6ca3, 25/11).

"Hoje às 23h liga o ar do quarto se estiver desligado." → o cérebro respondeu
"Agendado: hoje às 23h eu confiro o ar…" sem chamar schedule_create e mandou um
[[HANDOFF:home_assistant]], que ligou o ar na hora.
"""

from core.scheduler.memory import normalize_state
from core.scheduler.nlp import pede_hora_futura
from modules.desktop.ai_service import AIService, _schedule_without_tool

PEDIDO = "Hoje às 23h liga o ar do quarto se estiver desligado."
RESPOSTA = (
    "Agendado: hoje às 23h eu confiro o ar do quarto e ligo se estiver desligado.\n\n"
    "[[HANDOFF:home_assistant]]verificar se o ar-condicionado do quarto está desligado e, "
    "se estiver, ligar[[/HANDOFF]]"
)


def test_o_caso_do_ar_e_barrado() -> None:
    assert _schedule_without_tool(PEDIDO, RESPOSTA, set()) == "as 23h"


def test_com_schedule_create_no_turno_passa() -> None:
    assert _schedule_without_tool(PEDIDO, RESPOSTA, {"schedule_create"}) is None


def test_so_o_handoff_ja_basta_e_so_o_agendado_tambem() -> None:
    assert _schedule_without_tool(PEDIDO, "[[HANDOFF:home_assistant]]ligar[[/HANDOFF]]", set())
    assert _schedule_without_tool("me lembra amanhã de pagar a luz", "Agendado!", set()) == "amanha"


def test_pedido_para_agora_ou_sobre_o_passado_passa() -> None:
    assert _schedule_without_tool("liga o ar do quarto", RESPOSTA, set()) is None
    assert _schedule_without_tool(
        "ontem às 23h o ar desligou sozinho, liga ele", "[[HANDOFF:home_assistant]]ligar[[/HANDOFF]]", set()
    ) is None
    # Pergunta com hora, resposta sem agendar nem executar: nada a corrigir.
    assert _schedule_without_tool("o que eu tenho às 15h?", "Nada na agenda às 15h.", set()) is None


def test_detector_de_hora_futura() -> None:
    assert pede_hora_futura("De 10 em 10 minutos confere o tracker") == "de 10 em 10"
    assert pede_hora_futura("toda segunda às 9h me manda o resumo") in ("toda segunda", "as 9h")
    assert pede_hora_futura("daqui a pouco me lembra") == "daqui a"
    assert pede_hora_futura("que horas são?") is None
    assert pede_hora_futura("liga a luz da sala") is None


def test_a_guarda_fica_antes_do_extract_handoffs() -> None:
    import inspect

    fonte = inspect.getsource(AIService)
    guarda = fonte.index("_schedule_without_tool(user_message, full_response, _used_tools)")
    assert guarda < fonte.index("full_response, pipeline_handoffs = extract_handoffs(")


def test_estado_ignora_data_hora_da_fonte() -> None:
    a = '{"leader": "Belobug", "last_updated": "2026-11-25T16:22:16.626Z"}'
    b = '{"leader": "Belobug", "last_updated": "2026-11-25T19:08:07.442Z"}'
    assert normalize_state(a) == normalize_state(b)
    assert normalize_state("changes: 25/11 DexNom takes #1") != normalize_state("changes: 26/11 DexNom takes #1")
