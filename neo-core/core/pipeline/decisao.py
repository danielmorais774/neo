"""Decisão derivada: o que um passo sem classificador herda do pedido que o gerou.

docs/busca-por-item-plan.md §4.7. Continuação do cérebro e desvio de um comando para ele
montavam um ``RoutingDecision`` do zero, e todo rótulo do classificador virava o padrão
do modelo: ``needs_memory=True`` (recuperação que ele tinha dispensado), ``onde=None`` (a
rodada que escolhe a tool ia à temperatura de conversa). Medido em 30 dias de diário:
10 de 11 e 12 de 12 continuações (02/12/2026, session-c3659794).

``HERDA`` descreve o PEDIDO, que é o mesmo. ``ZERA`` descreve o que já foi despachado, e
herdar repetiria a ação. Campo novo do ``RoutingDecision`` entra numa das duas listas:
``tests/pipeline/test_decisao_derivada.py`` falha enquanto não entrar.
"""

from __future__ import annotations

from typing import Any

from shared.types import IntentType, RoutingDecision

HERDA = frozenset({
    "needs_memory", "knowledge_keywords", "consulta_anterior", "onde", "midia", "tipo_tarefa", "pede_arquivo",
    "gravity", "register_hint", "speech_act", "navegador_do_usuario", "conjunto",
})
ZERA = frozenset({
    # O destino e a explicação são do passo novo.
    "intent", "confidence", "explanation",
    # Ação já despachada pelo passo anterior.
    "tool_name", "tool_arguments", "raw_command", "requires_approval",
    "needs_plan", "pipeline_plan",
    # Skill: ``skill_hint`` empurraria um segundo handoff da mesma skill.
    "skill_name", "skill_hint",
    # Diário do classificador: este passo não passou por ele.
    "classifier_raw", "classifier_payload",
})


def decisao_derivada(
    raiz: RoutingDecision, *, explanation: str, confidence: float = 1.0, **mudancas: Any
) -> RoutingDecision:
    """Decisão para o cérebro continuar o pedido de ``raiz`` (``mudancas`` vence a herança)."""
    campos: dict[str, Any] = {campo: getattr(raiz, campo) for campo in HERDA}
    campos.update(mudancas)
    campos.setdefault("intent", IntentType.DIRECT_RESPONSE)
    return RoutingDecision(confidence=confidence, explanation=explanation, **campos)
