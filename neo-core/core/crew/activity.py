"""Safe, replayable activity for an Oficina turn."""

import asyncio
import json
import logging
import re
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from core.gateway.redact import redact_text

logger = logging.getLogger(__name__)
TOOL_KINDS = {"read", "edit", "delete", "move", "search", "execute", "fetch", "think", "switch_mode"}
TOOL_STATES = {"pending", "in_progress", "completed", "failed", "cancelled"}
END_EVENTS = {"candidate", "partial", "failed", "cancelled", "unknown", "tested",
              "reviewed", "resumed", "consulted", "panel_answered", "lost"}
TOOL_ID = re.compile(r"[a-zA-Z0-9_-]{1,80}")
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def public_text(value, limit):
    return redact_text(CONTROL.sub("", value)).strip()[:limit] if isinstance(value, str) else ""


def event_payload(event):
    raw = event.get("payload")
    if not isinstance(raw, dict):
        return {}
    item_id = raw.get("id")
    valid_id = isinstance(item_id, str) and TOOL_ID.fullmatch(item_id)
    if event["kind"] == "answer":
        kind = raw.get("kind")
        if valid_id and kind in ("commentary", "summary") and (message := public_text(raw.get("text"), 1200)):
            return {"id": item_id, "kind": kind, "text": message}
        return {"text": message} if (message := public_text(raw.get("text"), 360)) else {}
    if event["kind"] != "tool_call" or not valid_id:
        return {}
    data = {"id": item_id}
    for field, allowed in (("kind", TOOL_KINDS), ("status", TOOL_STATES)):
        if isinstance(value := raw.get(field), str) and value in allowed:
            data[field] = value
    for field, limit in (("title", 200), ("output", 1600)):
        if value := public_text(raw.get(field), limit):
            data[field] = value
    if isinstance(integration := raw.get("integration"), str) and TOOL_ID.fullmatch(integration):
        data["integration"] = integration
    return data


async def runs(session, user, task_id, *, panel=False, revision=None):
    rows = (await session.execute(text("""
        SELECT a.id, a.task_id, a.agent_id, a.attempt, a.status, a.started_at, a.ended_at,
               bot.name, COALESCE(a.payload->'step'->>'provider', bot.provider) AS provider,
               e.seq, e.type, e.payload, e.at
        FROM crew_task t
        JOIN crew_assignment a
            ON (a.user_id, a.task_id, a.revision) = (t.user_id, t.id, COALESCE(:revision, t.revision))
        JOIN crew_agent bot ON (bot.user_id, bot.id) = (a.user_id, a.agent_id)
        LEFT JOIN crew_event e ON (e.user_id, e.assignment_id) = (a.user_id, a.id)
        WHERE t.user_id = :user_id AND (
            (NOT :panel AND t.id = :task)
            OR (:panel AND t.root_id = :task AND t.recipe = 'panel_answer')
        )
        ORDER BY a.started_at NULLS LAST, a.attempt, a.id, e.seq
    """), {**user, "task": task_id, "panel": panel, "revision": revision})).mappings()
    groups = {}
    for row in rows:
        run = groups.setdefault(row["id"], {
            **{key: row[key] for key in ("id", "task_id", "agent_id", "attempt", "name", "provider",
                                         "status", "started_at", "ended_at")},
            "events": [],
        })
        if row["seq"] is not None:
            run["events"].append({key: row[key] for key in ("seq", "type", "payload", "at")})
    for run in groups.values():
        events = run["events"]
        started = next((event["at"] for event in events if event["type"] == "running"), None)
        ended = next((event["at"] for event in reversed(events) if event["type"] in END_EVENTS), None)
        # Host journals predating activity use the timestamps observed by the Core.
        # Several lifecycle events could share the arrival time in those journals.
        if started and (ended is None or ended > started):
            run["started_at"] = started
        if ended and run["started_at"] and ended > run["started_at"]:
            run["ended_at"] = ended
    return list(groups.values())


NEO_PHASES = {"consult": "Preparando o parecer", "return": "Preparando a resposta ao repasse",
              "reply": "Preparando a resposta", "synthesis": "Preparando a síntese",
              "opinion": "Preparando o parecer"}


async def neo_progress(store, params, stage, actor, join, *args, **options):
    """Record the actual completion call with short, independent transactions."""
    run = {"id": str(uuid4()), "task_id": str(params.get("activity_task", params["task"])), "agent_id": actor.get("id"),
           "provider": "neo", "name": actor.get("name", "Neo"), "attempt": 1, "status": "running",
           "started_at": datetime.now(timezone.utc).isoformat(), "ended_at": None,
           "events": [{"seq": 1, "type": "answer", "payload": {"text": NEO_PHASES[stage.partition(":")[0]]}}]}
    await write_neo_progress(store, params, run, starting=True)
    status = "failed"
    try:
        result = await join(*args, **options)
        status = "delivered"
        return result
    except asyncio.CancelledError:
        status = "cancelled"
        raise
    finally:
        await write_neo_progress(store, params, {
            **run, "status": status, "ended_at": datetime.now(timezone.utc).isoformat(),
        }, starting=False)


async def write_neo_progress(store, params, run, *, starting):
    try:
        async with store.db.get_session() as session:
            await session.execute(text("""
                UPDATE crew_task
                SET approval = approval || jsonb_build_object('neo_activity',
                    (SELECT COALESCE(jsonb_object_agg(key, value), '{}'::jsonb)
                     FROM jsonb_each(COALESCE(approval->'neo_activity', '{}'::jsonb))
                     WHERE NOT :starting OR value->>'ended_at' IS NOT NULL
                        OR value->>'task_id' IS DISTINCT FROM CAST(:activity_task AS text))
                    || jsonb_build_object(CAST(:id AS text), CAST(:run AS jsonb)))
                WHERE user_id = :user_id AND id = :task AND finished_at IS NULL
                    AND (NOT :starting OR NOT (approval ? 'stop_requested'))
            """), {**params, "id": run["id"], "run": json.dumps(run), "starting": starting,
                   "activity_task": run["task_id"]})
            await session.commit()
    except SQLAlchemyError:
        logger.warning("Oficina: atividade do Neo indisponível (%s)", params["task"], exc_info=True)
