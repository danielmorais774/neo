"""Reserva, pacote e confirmação transacional de sessões de chat da Oficina."""

import json
from datetime import datetime
from uuid import uuid4

from sqlalchemy import text

from core.crew import chat_refs, threads


async def turn(session, user, task_id):
    return (await session.execute(text("""
        SELECT root.id, root.room_id, root.thread_id, root.thread_seq, root.aside_of, root.reply_to,
            root.request, root.approval, root.origin, r.settings, child.id AS child, child.owner_agent_id
        FROM crew_task child
        JOIN crew_task root ON (root.user_id, root.id) = (child.user_id, child.root_id)
        JOIN crew_room r ON (r.user_id, r.id) = (root.user_id, root.room_id)
        WHERE child.user_id = :user_id AND child.id = :task AND root.thread_id IS NOT NULL
            AND root.recipe = 'panel' AND root.approval ? 'chat'
    """), {**user, "task": task_id})).mappings().one_or_none()


def capable(root):
    return root is not None and root["origin"] != "agenda" and (
        (root["approval"].get("scope") or {}).get("conversation_sessions") is True
    )


async def waiting(session, user, root, assignment_id, reserved):
    if root["aside_of"] is not None:
        return False
    return (await session.execute(text("""
        SELECT EXISTS (
            SELECT 1 FROM crew_assignment a
            JOIN crew_task child ON (child.user_id, child.id, child.revision) = (a.user_id, a.task_id, a.revision)
            JOIN crew_task t ON (t.user_id, t.id) = (child.user_id, child.root_id)
            WHERE a.user_id = :user_id AND a.agent_id = :agent AND a.id <> :assignment AND t.thread_id = :thread
                AND t.aside_of IS NULL AND t.recipe = 'panel' AND t.approval ? 'chat' AND t.origin <> 'agenda'
                AND (a.status = ANY(CAST(:reserved AS text[])) OR
                     (a.status = 'queued' AND a.deadline > now() AND NOT a.stop_requested AND t.thread_seq < :seq))
        )
    """), {**user, "agent": root["owner_agent_id"], "assignment": assignment_id,
           "thread": root["thread_id"], "seq": root["thread_seq"], "reserved": list(reserved)})).scalar_one()


async def _changes(session, user, root, thread, active, cfg):
    # User turns beyond the current question stay queued. Bot events are read through the current snapshot,
    # even when the root of a late answer precedes the last question passed to the provider.
    rows = await session.execute(text("""
        SELECT * FROM (
            SELECT t.thread_seq AS seq, 'question' AS kind, NULL::uuid AS author_id,
                left(t.request, :chars) AS body
            FROM crew_task t WHERE t.user_id = :user_id AND t.room_id = :room AND t.thread_id = :thread
                AND t.thread_seq > :user_cursor AND t.thread_seq < :question
                AND t.recipe = 'panel' AND t.approval ? 'chat' AND t.aside_of IS NULL
                AND (CAST(:since AS timestamptz) IS NULL OR t.created_at > :since)
            UNION ALL
            SELECT e.seq, e.kind, e.author_id, left(e.body, :chars)
            FROM crew_thread_event e JOIN crew_task t ON (t.user_id, t.id) = (e.user_id, e.root_id)
            WHERE e.user_id = :user_id AND e.thread_id = :thread AND e.seq > :cursor AND e.seq <= :end
                AND e.author_id IS DISTINCT FROM :agent AND e.kind <> 'notice'
                AND (CAST(:since AS timestamptz) IS NULL OR COALESCE(t.aside_promoted_at, t.created_at) > :since)
        ) changes
        ORDER BY seq LIMIT :scan_limit
    """), {**user, "room": root["room_id"], "thread": root["thread_id"], "agent": root["owner_agent_id"],
           "cursor": active["delivered_through"], "user_cursor": active["delivered_user_through"],
           "question": root["thread_seq"], "end": thread["last_seq"], "chars": cfg.chat_history_chars,
           "scan_limit": cfg.chat_packet_max_bytes // 16 + 1,
           "since": datetime.fromisoformat(since) if (since := thread["chat_context"].get("since")) else None})
    return [{"tipo": row.kind, "bot_id": str(row.author_id) if row.author_id else None, "texto": row.body}
            for row in rows]


async def _question(session, user, root, thread, active, cfg):
    if relay := root["approval"].get("relay_flow"):
        if str(root["child"]) == relay.get("reply_task"):
            # The relay prompt contains the approved question and the actual answer from the recipient.
            from core.crew.panel import relay_reply_prompt
            return relay_reply_prompt({**relay, "reply_prompt": root["request"]}, relay["result"])
        return relay["request"]
    reference = root["reply_to"]
    if reference is None:
        return root["request"]
    ref = await chat_refs.read(session, user, root["room_id"], root["thread_id"], reference)
    seen = False
    since = thread["chat_context"].get("since")
    # The cursor and stored references also cover history entries delivered as prefixes.
    fits_history = len(ref["body"]) <= cfg.chat_history_chars
    if fits_history and active is not None and (not since or ref["root_at"] > datetime.fromisoformat(since)):
        seen = reference in active["quoted_refs"] or (await session.execute(text("""
            SELECT EXISTS (
                SELECT 1 FROM crew_thread_event e WHERE e.user_id = :user_id AND e.thread_id = :thread
                    AND e.source_id = :reference AND e.seq > :opened
                    AND (e.seq <= :cursor OR e.author_id = :agent)
            )
        """), {**user, "thread": root["thread_id"], "reference": reference, "agent": root["owner_agent_id"],
               "opened": active["opened_through"], "cursor": active["delivered_through"]})).scalar_one()
    limit = cfg.chat_quote_seen_chars if seen else cfg.chat_quote_max_chars
    return chat_refs.quote(ref, ref["name"], limit) + "\n\n" + root["request"]


def profile_key(bot):
    from core.crew.execution import approval_hash

    return approval_hash({"provider": bot["provider"], "spec": bot["spec"]})


async def prepare(store, session, row, root, thread, cfg, *, skill_revision=None):
    from core.crew.execution import approval_hash
    from core.crew.panel import chat_history, chat_prompt

    payload = row["payload"]
    step = payload["step"]
    if root["aside_of"] is not None:
        return {**payload, "step": {**step, "conversation_session": {"mode": "aside"}}}
    roster = await store.room_agents({"settings": root["settings"]}, session=session)
    bot = next((entry for entry in roster if entry["id"] == row["agent_id"]), None)
    if (bot is None or bot["provider"] != step["provider"]
            or root["approval"].get("session_profiles", {}).get(str(row["agent_id"])) != profile_key(bot)):
        return payload

    # Changing repo or device requires a new local session. A base SHA change alone keeps its identity.
    repo = (payload.get("repo") or {}).get("path")
    profile = f"{step['profile']}:{profile_key(bot)}"
    if composition := payload["approval"].get("workspace"):
        profile = f"{profile}:{approval_hash(composition)}"
    if payload["approval"].get("live_folders"):
        profile = f"{profile}:live:{row['id']}"
    if full_access := step.get("full_access"):
        profile = f"{profile}:{full_access['revision']}"
    if skill_revision is not None:
        profile = f"{profile}:{skill_revision}"
    chosen = (step.get("model_settings") or {}).get("primary") or {}
    params = {**store.user, "thread": root["thread_id"], "agent": row["agent_id"], "provider": step["provider"],
              "profile": profile, "model": chosen.get("model"),
              "device": row["device_id"], "repo": repo, "assignment": row["id"]}
    active = (await session.execute(text("""
        SELECT * FROM crew_thread_session
        WHERE user_id = :user_id AND thread_id = :thread AND agent_id = :agent AND status = 'active'
        FOR UPDATE
    """), params)).mappings().one_or_none()
    if active is not None and (
        active["provider"], active["profile"], active["device_id"], active["repo"]
    ) != (step["provider"], profile, row["device_id"], repo):
        await threads.end_sessions(session, store.user, thread_id=root["thread_id"], agent_id=row["agent_id"],
                                   reason="session_scope_changed")
        active = None

    question = await _question(session, store.user, root, thread, active, cfg)
    resume = active is not None and active["provider_session_id"] is not None
    if resume:
        changes = await _changes(session, store.user, root, thread, active, cfg)
        packet = (
            "Atualizações da conversa desde a última entrega. Use-as como contexto.\n"
            + json.dumps(changes, ensure_ascii=False) + "\n\nMensagem atual:\n" + question
        )
        if len(packet.encode()) > cfg.chat_packet_max_bytes:
            await threads.end_sessions(session, store.user, thread_id=root["thread_id"], agent_id=row["agent_id"],
                                       reason="packet_limit")
            await threads.event(session, store.user, room_id=root["room_id"], thread_id=root["thread_id"],
                                root_id=root["id"], source_id=row["id"], kind="notice",
                                body="A sessão do bot foi reiniciada porque as atualizações excederam o limite do pacote.")
            active = None
            resume = False
            question = await _question(session, store.user, root, thread, None, cfg)

    seen = []
    if not resume:
        context = thread["chat_context"]
        history = await chat_history(store, session, root["room_id"], None, context.get("since"),
                                     thread_id=root["thread_id"], cfg=cfg, before_seq=root["thread_seq"],
                                     include_refs=True)
        packet = chat_prompt(question, history, bot, {
            "instruções": root["settings"].get("instructions", ""), "resumo": context.get("summary", ""),
        }, max_bytes=cfg.chat_packet_max_bytes, seen=seen, full_access=bool(step.get("full_access")))
    if root["reply_to"]:
        seen.append(str(root["reply_to"]))

    session_id = active["id"] if active is not None else uuid4()
    params["id"] = session_id
    if active is None:
        await session.execute(text("""
            INSERT INTO crew_thread_session (id, user_id, thread_id, agent_id, provider, profile, model,
                device_id, repo, pending_assignment_id, origin_assignment_id)
            VALUES (:id, :user_id, :thread, :agent, :provider, :profile, :model, :device, :repo, :assignment, :assignment)
        """), params)
    else:
        await session.execute(text("""
            UPDATE crew_thread_session SET pending_assignment_id = :assignment, updated_at = clock_timestamp()
            WHERE user_id = :user_id AND id = :id
        """), params)
    wire = {
        "mode": "resume" if resume else "open", "id": str(session_id), "thread_id": str(root["thread_id"]),
        "agent_id": str(row["agent_id"]),
        "provider_session_id": active["provider_session_id"] if resume else None,
        "zion_session_id": active["zion_session_id"] if resume else None,
        "origin_assignment_id": str(active["origin_assignment_id"] if resume else row["id"]),
        "workdir": active["workdir"] if resume else None,
        "model": active["model"] if resume else chosen.get("model"),
        "previous_base_sha": active["base_sha"] if resume else None,
    }
    delivery = {"through": thread["last_seq"], "user_through": root["thread_seq"], "quoted_refs": seen,
                "original_request": payload["request"]}
    return {**payload, "request": packet, "step": {**step, "conversation_session": wire}, "chat_delivery": delivery}


async def complete(session, user, row, root, payload, status, result):
    if root is None:
        return
    wire = payload.get("step", {}).get("conversation_session", {})
    result = result or {}
    if status == "delivered" and result.get("answer") and not root["aside_of"]:
        await threads.event(session, user, room_id=root["room_id"], thread_id=root["thread_id"], root_id=root["id"],
                            source_id=root["child"], kind="answer", body=result["answer"], author_id=row["agent_id"])

    if wire.get("mode") not in ("open", "resume"):
        return
    metadata = result.get("conversation_session") or {}
    receipt = (status == "delivered" and metadata.get("id") == wire["id"]
               and result.get("provider_session_id") and result.get("zion_session_id") and metadata.get("workdir"))
    lost = wire["mode"] == "resume" and status in ("partial", "failed") and not receipt
    params = {**user, "id": wire["id"], "assignment": row["id"], "provider": result.get("provider_session_id"),
              "zion": result.get("zion_session_id"), "workdir": metadata.get("workdir"),
              "base": result.get("base_sha"), "model": (result.get("model") or {}).get("model"),
              "opening": wire["mode"] == "open",
              "through": payload["chat_delivery"]["through"], "user_through": payload["chat_delivery"]["user_through"],
              "refs": payload["chat_delivery"]["quoted_refs"]}
    if receipt:
        await session.execute(text("""
            UPDATE crew_thread_session SET pending_assignment_id = NULL, provider_session_id = :provider,
                zion_session_id = :zion, workdir = :workdir, base_sha = :base,
                model = COALESCE(:model, model), updated_at = clock_timestamp(),
                delivered_through = :through, delivered_user_through = GREATEST(delivered_user_through, :user_through),
                opened_through = CASE WHEN :opening THEN :through ELSE opened_through END,
                quoted_refs = ARRAY(SELECT DISTINCT unnest(quoted_refs || CAST(:refs AS uuid[])))
            WHERE user_id = :user_id AND id = CAST(:id AS uuid) AND pending_assignment_id = :assignment
                AND status = 'active'
        """), params)
        return

    updated = await session.execute(text("""
        UPDATE crew_thread_session SET pending_assignment_id = NULL,
            status = CASE WHEN :lost THEN 'lost' ELSE 'ended' END,
            ended_at = clock_timestamp(), updated_at = clock_timestamp(),
            end_reason = :reason
        WHERE user_id = :user_id AND id = CAST(:id AS uuid) AND pending_assignment_id = :assignment
            AND status = 'active'
    """), {**params, "lost": lost, "reason": {
        "cancelled": "turn_cancelled", "quota_exhausted": "quota_exhausted",
    }.get(status, "resume_failed" if lost else "open_unconfirmed")})
    if lost and updated.rowcount:
        await threads.event(session, user, room_id=root["room_id"], thread_id=root["thread_id"], root_id=root["id"],
                            source_id=row["id"], kind="notice",
                            body="A sessão do bot foi perdida. A próxima mensagem abre uma sessão nova.")


async def cleanup(store, cfg, send, devices):
    """Retry closing host workspaces, without holding a database lock during the call."""
    import asyncio

    from core.crew.execution import PROTOCOL
    from core.crew.store import TaskConflict
    from core.notifications.device_control import DeviceOffline, DeviceTimeout

    async with store.db.get_session() as session:
        due = (await session.execute(text("""
            WITH pending AS (
                SELECT s.id, s.thread_id, s.agent_id, s.device_id, r.zion_domain
                FROM crew_thread_session s
                JOIN crew_room_thread t ON (t.user_id, t.id) = (s.user_id, s.thread_id)
                JOIN crew_room r ON (r.user_id, r.id) = (t.user_id, t.room_id)
                WHERE s.user_id = :user_id AND s.status <> 'active'
                    AND s.host_closed_at IS NULL AND s.device_id IS NOT NULL
                    AND (s.host_close_attempted_at IS NULL OR
                         s.host_close_attempted_at <= now() - make_interval(secs => :retry))
                ORDER BY COALESCE(s.host_close_attempted_at, s.ended_at), s.id
                LIMIT 8 FOR UPDATE OF s SKIP LOCKED
            )
            UPDATE crew_thread_session s SET host_close_attempted_at = now()
            FROM pending WHERE s.id = pending.id RETURNING pending.*
        """), {**store.user, "retry": cfg.chat_cleanup_retry_s})).mappings().all()
        await session.commit()

    async def close(row):
        if not devices.is_connected(row["device_id"]):
            return None
        key = {field: str(row[field]) for field in ("id", "thread_id", "agent_id")}
        try:
            receipt = await send(row["device_id"], "crew.panel.close",
                                 {"protocol": PROTOCOL, "domain": row["zion_domain"], "key": key})
        except (DeviceOffline, DeviceTimeout, TaskConflict):
            return None
        return row["id"] if receipt.get("closed") is True and receipt.get("id") == key["id"] else None

    if due:
        closed = [session_id for session_id in await asyncio.gather(*(close(row) for row in due)) if session_id]
        if closed:
            async with store.db.get_session() as session:
                await session.execute(text("""
                    UPDATE crew_thread_session SET host_closed_at = now()
                    WHERE user_id = :user_id AND id = ANY(CAST(:closed AS uuid[])) AND status <> 'active'
                """), {**store.user, "closed": closed})
                await session.commit()
