"""Turno do Neo em andamento, por usuário (presence-attention §4.2 e §18.2, F3).

Enquanto ele espera a resposta de um turno que ELE começou (chat do desktop ou
Live do notch, os dois pelo stream gRPC ``ExecuteTask``), um resultado de tarefa
que chega não vira popup no meio da conversa: espera o fim do turno, e o fim do
turno é o gatilho ``break`` da fila. Card que espera decisão dele
(``awaits_owner``) passa sempre — é ele que destrava o turno.

Em memória: o core roda ``--reload`` e um turno não sobrevive a ele mesmo. Um
turno esquecido (stream que não fechou) deixa de contar depois de
``[attention].turn_busy_max_min``.
"""

from __future__ import annotations

import time
from uuid import UUID

_active: dict[UUID, dict[int, float]] = {}
_seq = 0


def started(user_id: UUID) -> int:
    global _seq
    _seq += 1
    _active.setdefault(user_id, {})[_seq] = time.monotonic()
    return _seq


def ended(user_id: UUID, token: int) -> None:
    turns = _active.get(user_id)
    if turns is not None:
        turns.pop(token, None)
        if not turns:
            _active.pop(user_id, None)


def in_turn(user_id: UUID | None, *, max_min: float | None = None, now: float | None = None) -> bool:
    if user_id is None:
        return False
    turns = _active.get(user_id)
    if not turns:
        return False
    if max_min is None:
        from shared.ajustes import ajustes

        max_min = ajustes().attention.turn_busy_max_min
    now = time.monotonic() if now is None else now
    return any(now - t < max_min * 60 for t in turns.values())


def reset() -> None:
    """Para testes."""
    _active.clear()
