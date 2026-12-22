"""Routing tests for the HOME_ASSISTANT intent (offline fallback + parsing)."""

import pytest

from core.router.intent_router import IntentRouter
from shared import IntentType


@pytest.mark.parametrize("message", [
    "acende a luz da sala",
    "qual a temperatura do termostato?",
    "ativa o modo cinema",
    "qual o clima hoje em são paulo?",
    "manda um oi pra minha mãe",
])
def test_fallback_nao_escolhe_skill_nem_tool(message):
    """Sem classificador, o cérebro decide: ele aciona a casa por
    `[[HANDOFF:home_assistant]]` e o WhatsApp por handoff (fai_20261209_4khj)."""
    router = object.__new__(IntentRouter)
    decision = router._fallback_classify(message)
    assert decision.intent == IntentType.DIRECT_RESPONSE
    assert decision.skill_name is None
    assert decision.tool_name is None
    assert decision.raw_command is None


def test_connected_devices_query_not_routed_to_home_assistant():
    router = object.__new__(IntentRouter)
    # Neo's own connected devices must NOT be mistaken for smart-home control.
    decision = router._fallback_classify("quais dispositivos estão conectados agora?")
    assert decision.intent != IntentType.HOME_ASSISTANT


def test_parse_classification_maps_home_assistant_intent():
    router = object.__new__(IntentRouter)
    raw = (
        '{"intent": "HOME_ASSISTANT", "confidence": 0.95, "skill_name": "home_assistant", '
        '"explanation": "controle de luz"}'
    )
    decision = router._parse_classification(raw, user_message="acende a luz")
    assert decision.intent == IntentType.HOME_ASSISTANT
    assert decision.skill_name == "home_assistant"


def test_referential_question_not_routed_to_home_assistant():
    router = object.__new__(IntentRouter)
    # Even with a fallback, a referential follow-up about a past HA action is a
    # question, not a new command (session 9d61bfba misrouted this).
    decision = router._fallback_classify("como tu chegou nessa conta de 22?")
    assert decision.intent == IntentType.DIRECT_RESPONSE
    assert decision.needs_memory is True


def test_referential_question_detector():
    assert IntentRouter._is_referential_question("como tu chegou nessa conta de 22?") is True
    assert IntentRouter._is_referential_question("de onde veio isso?") is True
    # A real HA command must not be caught by the referential guard.
    assert IntentRouter._is_referential_question("acende a luz da sala") is False
