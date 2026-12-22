"""Persistência do vigia. A caixa, as decisões e os jobs compartilham a transação."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, MetaData, String, Table, Text, Uuid, Column, func, select, text
from sqlalchemy.dialects.postgresql import JSONB, insert

from core.email_watch.decide import Decision

_metadata = MetaData()
_state = Table(
    "email_watch_state", _metadata,
    Column("mailbox", Text, primary_key=True),
    Column("uidvalidity", Text),
    Column("read_scope", Text),
)
_seen = Table(
    "email_watch_seen", _metadata,
    Column("mailbox", Text, primary_key=True),
    Column("uidvalidity", Text, primary_key=True),
    Column("uid", Text, primary_key=True),
    Column("seen_at", DateTime(timezone=True)),
    Column("decision", Text),
    Column("actions", JSONB),
    Column("lines", JSONB),
    Column("rules_hash", String(64)),
    Column("model", Text),
    Column("job_id", Uuid),
    Column("note", Text),
)


async def lock_mailbox(db: Any, mailbox: str) -> bool:
    return bool(await db.scalar(
        text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"email-watch:{mailbox}"},
    ))


async def state(db: Any, mailbox: str) -> tuple[str | None, str | None]:
    result = await db.execute(select(_state.c.uidvalidity, _state.c.read_scope).where(_state.c.mailbox == mailbox))
    row = result.one_or_none()
    return tuple(row) if row else (None, None)


async def set_state(db: Any, mailbox: str, epoch: str, read_scope: str) -> None:
    values = {"mailbox": mailbox, "uidvalidity": epoch, "read_scope": read_scope}
    await db.execute(insert(_state).values(**values).on_conflict_do_update(
        index_elements=[_state.c.mailbox], set_={"uidvalidity": epoch, "read_scope": read_scope},
    ))


async def known_uids(db: Any, mailbox: str, epoch: str | None) -> frozenset[str]:
    if epoch is None:
        return frozenset()
    result = await db.scalars(select(_seen.c.uid).where(
        _seen.c.mailbox == mailbox, _seen.c.uidvalidity == epoch,
    ))
    return frozenset(result)


async def save_baseline(
    db: Any, mailbox: str, epoch: str, uids: list[str], rules_hash: str, note: str,
) -> None:
    rows = [
        {"mailbox": mailbox, "uidvalidity": epoch, "uid": uid, "decision": "baseline",
         "actions": [], "lines": [], "rules_hash": rules_hash, "note": note}
        for uid in uids
    ]
    if rows:
        await db.execute(insert(_seen).on_conflict_do_nothing(), rows)


async def save_decision(
    db: Any, mailbox: str, epoch: str, uid: str, decision: Decision,
    rules_hash: str, model: str, mode: str, job_id: Any = None,
) -> None:
    await db.execute(insert(_seen).values(
        mailbox=mailbox, uidvalidity=epoch, uid=uid, decision=mode,
        actions=list(decision.actions), lines=list(decision.lines),
        rules_hash=rules_hash, model=model or None, note=decision.note, job_id=job_id,
    ))


async def count_tasks(db: Any, mailbox: str, since: datetime, mode: str) -> int:
    return int(await db.scalar(select(func.count()).select_from(_seen).where(
        _seen.c.mailbox == mailbox, _seen.c.seen_at >= since,
        _seen.c.decision == mode, _seen.c.actions.contains(["task"]),
    )) or 0)


async def latest(db: Any, limit: int) -> list[dict]:
    async with db.get_session() as session:
        result = await session.execute(select(_seen).order_by(_seen.c.seen_at.desc()).limit(limit))
        return [dict(row) for row in result.mappings()]
