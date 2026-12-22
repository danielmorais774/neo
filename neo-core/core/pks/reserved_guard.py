"""Guarda determinística: campos RESERVADOS do PKS não são escritos pelo planner.

A política de contato do Neo (modo silencioso, janelas de exclusão, canal
externo) mora no PKS para o Neo "saber" dela pela memória normal, mas é
**configuração que o código aplica**: uma janela "22h–7h" cala o Neo de verdade.
Se o planner de memória (LLM) pudesse gravar esses campos, uma conversa que só
*menciona* horário de dormir reescreveria a regra sem ninguém pedir.

Quem escreve é ``core/attention/policy.py`` (tools tipadas, tela, endpoint), que
valida em código. Aqui o writer recusa qualquer operação do planner que toque o
campo reservado ou a entidade da política — no mesmo molde do ``ledger_guard``.
(docs/presence-attention-plan.md §6.1)
"""

from __future__ import annotations

import unicodedata
from typing import Any

from core.attention.policy import ENTITY_NAME, RESERVED_KEYS


def _norm(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", (text or "").strip().lower())
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn")


_ENTITY_NORM = _norm(ENTITY_NAME)
#: O horário da rotina (F3b, ``core/presence/routine_store.py``): uma "academia
#: 12h–14h" muda quando o Neo pergunta "como foi?" e o que vira foco/sono. Só a
#: tool ``routine_set`` grava.
ROUTINE_KEYS = frozenset({"schedule"})


def reserved_violation(op: Any) -> str | None:
    """Motivo pelo qual esta operação do planner toca configuração reservada — ou None."""
    entity = getattr(op, "entity", None) or {}
    field = getattr(op, "field", None) or {}
    relation = getattr(op, "relation", None) or {}

    key = field.get("key")
    if key and (_norm(str(key)) in RESERVED_KEYS or _norm(str(key)) in ROUTINE_KEYS):
        return f"reserved_field:{key}"

    names = [
        entity.get("name"),
        (field.get("entity") or {}).get("name"),
        (relation.get("from") or {}).get("name") if isinstance(relation.get("from"), dict) else None,
        (relation.get("to") or {}).get("name") if isinstance(relation.get("to"), dict) else None,
    ]
    for name in names:
        if name and _norm(str(name)) == _ENTITY_NORM:
            return f"reserved_entity:{name}"
    return None
