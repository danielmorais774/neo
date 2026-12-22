"""Chat na conversa de uma tarefa agendada: o turno vê o estado da tarefa e pode atualizá-lo.

docs/leitura-de-pagina-render-plan.md (G5), aberto desde a agenda-conversa-por-tarefa-plan.md
§F5: o "olha de novo" do Daniel na conversa da tarefa comparava com o TEXTO da resposta
anterior, e a execução seguinte comparava com um estado velho. Aqui, com regra de código:

- ``context_for``: a sessão é a conversa de uma tarefa com memória → o bloco
  ``## Memória desta tarefa`` (variante de chat) entra no turno;
- ``settle_reply``: a resposta final trouxe ``[[STATE]]`` → o estado é gravado, o bloco sai
  do texto que vai ao Daniel e a mensagem salva na conversa é acertada.

Vale para toda tarefa com memória; nada aqui conhece um site ou uma tarefa.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID

from core.scheduler.memory import (
    MemoryStore,
    TaskMemory,
    build_memory_block,
    effective_memory,
    extract_state,
    _STATE_OPEN_RE,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TaskOfSession:
    id: UUID
    name: str
    timezone: str
    memory_on: bool


async def task_of_session(db: Any, session_id: UUID, user_id: UUID | None) -> TaskOfSession | None:
    """A tarefa cuja conversa é esta sessão (a mais recente, se houver mais de uma)."""
    from sqlalchemy import text

    try:
        async with db.get_session() as s:
            row = (await s.execute(
                text(
                    "SELECT id, name, timezone, action_kind, schedule_kind, only_if_changed, memory, user_id "
                    "FROM scheduled_task WHERE session_id = :sid ORDER BY updated_at DESC LIMIT 1"
                ),
                {"sid": session_id},
            )).mappings().first()
    except Exception as exc:  # noqa: BLE001 — sem tarefa, o chat segue como sempre
        logger.warning("[agenda] tarefa da sessão %s ilegível: %s", session_id, exc)
        return None
    if row is None:
        return None
    if user_id is not None and row["user_id"] is not None and row["user_id"] != user_id:
        return None
    ligada, _ = effective_memory(SimpleNamespace(**row), bool(row["memory"]))
    return TaskOfSession(id=row["id"], name=str(row["name"]), timezone=str(row["timezone"] or ""), memory_on=ligada)


async def context_for(db: Any, session_id: UUID, user_id: UUID | None, *, k: int, max_chars: int) -> str | None:
    """O bloco de memória (variante de chat) para um turno na conversa da tarefa, ou ``None``."""
    tarefa = await task_of_session(db, session_id, user_id)
    if tarefa is None or not tarefa.memory_on:
        return None
    store = MemoryStore(db)
    memoria = await store.load(tarefa.id) or TaskMemory(choice=True, state="", state_at=None, state_job_id=None)
    recentes = await store.recent_results(tarefa.id, exclude_job=None, k=k, max_chars=max_chars)
    tz = None
    try:
        from core.scheduler.timing import get_tz

        tz = get_tz(tarefa.timezone) if tarefa.timezone else None
    except Exception:  # noqa: BLE001 — sem fuso, horário em UTC
        tz = None
    return build_memory_block(
        task_name=tarefa.name, run_seq=None, memory=memoria, recent=recentes, tz=tz, chat=True,
    )


async def settle_reply(
    db: Any, session_id: UUID, message: str, since: datetime, *, state_max_chars: int,
) -> str:
    """Tira o ``[[STATE]]`` da resposta; se a sessão é de uma tarefa com memória, grava o estado."""
    if not message or not _STATE_OPEN_RE.search(message):
        return message
    ext = extract_state(message, state_max_chars=state_max_chars)
    tarefa = await task_of_session(db, session_id, None)
    store = MemoryStore(db)
    meta: dict[str, Any] = {}
    if tarefa is not None and tarefa.memory_on and ext.state:
        await store.save_state(tarefa.id, ext.state, None)
        meta = {"state_saved": True, "state_via": "chat"}
        logger.info("[agenda] estado da tarefa '%s' atualizado pelo chat (%d chars)", tarefa.name, len(ext.state))
    # A resposta crua (com o bloco) já foi gravada pelo turno: acertar a mensagem salva.
    await store.mark_reply(session_id, since, text_=ext.text, meta=meta)
    return ext.text
