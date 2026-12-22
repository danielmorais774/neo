"""Deliver pilot outcomes once to the owner's #geral and island."""

import asyncio
from datetime import datetime, timezone
import logging

from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from core.channels import ChannelStore
from core.channels.keys import Block, GERAL
from core.crew.execution import ExecutionStore, configured_owner
from core.crew.legacy import CLAUDE_ORIGINS
from core.gateway.redact import redact_text
from core.notifications.delivery import push_now
from db.models.conversation import ConversationMessage
from db.models.user_notification import UserNotification
from shared.ajustes import ajustes

logger = logging.getLogger(__name__)

_LABELS = {
    "delivered": "A Oficina entregou a tarefa.",
    "partial": "A Oficina concluiu a tarefa parcialmente.",
    "failed": "A tarefa da Oficina falhou.",
    "cancelled": "A tarefa da Oficina foi cancelada.",
}


async def publish(store, limit):
    rows = await store._list("""
        SELECT t.id, t.title, t.status, a.result
        FROM crew_task t
        LEFT JOIN LATERAL (
            SELECT result FROM crew_assignment
            WHERE user_id = t.user_id AND task_id = t.id AND revision = t.revision
            ORDER BY attempt DESC LIMIT 1
        ) a ON true
        WHERE t.user_id = :user_id AND t.origin = ANY(CAST(:origins AS text[]))
            AND t.status = ANY(CAST(:states AS text[])) AND t.finished_at IS NOT NULL
            AND NOT EXISTS (SELECT 1 FROM user_notification n WHERE n.id = t.id)
        ORDER BY t.finished_at LIMIT 20
    """, origins=list(CLAUDE_ORIGINS), states=list(_LABELS))
    owner = store.user["user_id"]
    for row in rows:
        task_id = row["id"]
        title = "Oficina · " + redact_text(row["title"])[:110]
        block = Block(GERAL, f"crew:{task_id}", title)
        session_id = await ChannelStore(store.db).session_for(owner, block)
        result = row["result"] or {}
        line = _LABELS[row["status"]]
        details = [str(result[key]) for key in ("reason", "answer") if result.get(key)]
        if result.get("head_sha"):
            details.append(f"Commit {result['head_sha']}")
        report = redact_text("\n".join(details))
        body = f"{line}\n\n{report[:limit]}".rstrip()
        actions = [{"action_type": "open_channel", "label": "Abrir no canal",
                    "payload": {"channel": GERAL, "session_id": str(session_id)}}]
        payload = {"channel": GERAL, "session_id": str(session_id), "source": "crew",
                   "crew_task_id": str(task_id), "attention_island": {"title": "Oficina", "text": line},
                   "actions": actions}
        now = datetime.now(timezone.utc)
        async with store.db.get_session() as session:
            if await store.lock_task(session, task_id) is None or await session.get(UserNotification, task_id):
                continue
            session.add(ConversationMessage(
                id=task_id, user_id=owner, session_id=session_id, role="assistant", content=body,
                extra_metadata={"source": "crew", "crew_task_id": str(task_id)},
            ))
            session.add(UserNotification(
                id=task_id, user_id=owner, kind="chat_message", title=title, body=body, payload=payload,
            ))
            await session.execute(text("""
                UPDATE conversation_session SET last_activity_at = :now,
                    message_count = COALESCE(message_count, 0) + 1
                WHERE id = :session AND user_id = :user_id
            """), {**store.user, "now": now.replace(tzinfo=None), "session": session_id})
            await session.commit()
        await push_now(store.db, owner, {
            "id": str(task_id), "user_id": str(owner), "kind": "chat_message", "title": title,
            "body": body, "description": body, "payload": payload, "actions": actions,
            "created_at_unix": int(now.timestamp()),
        })


async def loop(db):
    while True:
        cfg = ajustes().crew
        try:
            if cfg.enabled and (owner := await configured_owner(db, cfg)):
                await publish(ExecutionStore(db, owner), cfg.event_text_max_chars)
        except ProgrammingError as exc:
            if getattr(exc.orig, "sqlstate", None) not in {"42P01", "42703"}:
                logger.exception("Falha ao publicar os resultados da Oficina")
        except Exception:
            logger.exception("Falha ao publicar os resultados da Oficina")
        await asyncio.sleep(cfg.poll_interval_s)
