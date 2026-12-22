"""Persistência e resolução de conversas da Oficina dentro da transação do chamador."""

from uuid import uuid4

from sqlalchemy import text


async def provision_default(session, user, room_id):
    await session.execute(text("""
        INSERT INTO crew_room_thread (id, user_id, room_id, title, is_default)
        VALUES (:id, :user_id, :room, 'Geral', true)
        ON CONFLICT (user_id, room_id) WHERE is_default DO NOTHING
    """), {**user, "id": uuid4(), "room": room_id})


async def resolve(session, user, room_id, thread_id=None, *, required=True):
    row = (await session.execute(text("""
        SELECT id, is_default, chat_context FROM crew_room_thread
        WHERE user_id = :user_id AND room_id = :room
            AND CASE WHEN CAST(:thread AS uuid) IS NULL THEN is_default ELSE id = :thread END
    """), {**user, "room": room_id, "thread": thread_id})).mappings().one_or_none()
    if row is None and required:
        raise LookupError("Conversa não encontrada nesta sala.")
    return row


async def next_seq(session, user, room_id, thread_id):
    # The update locks the conversation row until the root and its children commit.
    return (await session.execute(text("""
        UPDATE crew_room_thread SET last_seq = last_seq + 1
        WHERE user_id = :user_id AND room_id = :room AND id = :thread
        RETURNING last_seq
    """), {**user, "room": room_id, "thread": thread_id})).scalar_one()


async def root_thread(session, user, room_id, task_id):
    return (await session.execute(text("""
        SELECT root.thread_id FROM crew_task task JOIN crew_task root
            ON (root.user_id, root.room_id, root.id) = (task.user_id, task.room_id, task.root_id)
        WHERE task.user_id = :user_id AND task.room_id = :room AND task.id = :task
    """), {**user, "room": room_id, "task": task_id})).scalar_one_or_none()


async def resume_thread(session, user, room_id, zion_session_id):
    # The caller has already checked the session with Zion. Consult persisted assignments
    # for its origin, including read-only results whose session ID lives in result.
    return (await session.execute(text("""
        SELECT root.thread_id
        FROM crew_assignment a
        JOIN crew_task task ON (task.user_id, task.id) = (a.user_id, a.task_id)
        JOIN crew_task root ON (root.user_id, root.room_id, root.id) = (task.user_id, task.room_id, task.root_id)
        WHERE a.user_id = :user_id AND root.room_id = :room AND root.thread_id IS NOT NULL
            AND a.status = 'delivered'
            AND (a.zion_session_id = :zion OR a.result->>'zion_session_id' = :zion)
        ORDER BY a.ended_at DESC NULLS LAST, a.id LIMIT 1
    """), {**user, "room": room_id, "zion": zion_session_id})).scalar_one_or_none()


# Keep the activity watermark within the same history window the Desktop can display.
TIMELINE_TASKS = """
    t.recipe NOT IN ('panel_answer', 'planejamento')
    AND NOT COALESCE(t.approval ? 'deleted_chat', false)
    AND (t.aside_of IS NULL OR t.aside_promoted_at IS NOT NULL)
"""
TIMELINE_ORDER = "COALESCE(t.aside_promoted_at, t.created_at) DESC, t.id"
TIMELINE_LIMIT = 100


async def list_room(session, user, room_id):
    from core.crew.execution import IN_PROGRESS

    rows = await session.execute(text(f"""
        SELECT thread.id, thread.title, thread.is_default, thread.created_at,
            EXISTS (
                SELECT 1 FROM crew_task t
                WHERE (t.user_id, t.room_id, t.thread_id) = (thread.user_id, thread.room_id, thread.id)
                    AND (t.status = 'awaiting' OR t.status = ANY(CAST(:active AS text[])))
            ) OR EXISTS (
                SELECT 1 FROM crew_task child JOIN crew_assignment a
                    ON (a.user_id, a.task_id, a.revision) = (child.user_id, child.id, child.revision)
                JOIN crew_task root ON (root.user_id, root.id) = (child.user_id, child.root_id)
                WHERE (root.user_id, root.room_id, root.thread_id) = (thread.user_id, thread.room_id, thread.id)
                    AND a.status = ANY(CAST(:active AS text[]))
            ) AS in_progress,
            GREATEST(activity.last_reply_at, (
                SELECT max(e.created_at) FROM crew_thread_event e
                JOIN crew_task t ON (t.user_id, t.id) = (e.user_id, e.root_id)
                WHERE (e.user_id, e.thread_id) = (thread.user_id, thread.id)
                    AND e.kind = 'answer' AND t.recipe = 'planejador'
                    AND NOT COALESCE(t.approval ? 'deleted_chat', false)
            )) AS last_reply_at
        FROM crew_room_thread thread
        LEFT JOIN LATERAL (
            SELECT max(turn.finished_at) AS last_reply_at
            FROM (
                SELECT t.id, t.recipe, t.status, t.finished_at, t.approval
                FROM crew_task t
                WHERE (t.user_id, t.room_id, t.thread_id) = (thread.user_id, thread.room_id, thread.id)
                    AND t.approval->>'direct_bot' IS NULL AND {TIMELINE_TASKS}
                ORDER BY {TIMELINE_ORDER} LIMIT {TIMELINE_LIMIT}
            ) turn
            WHERE turn.status IN ('delivered', 'merged') OR (
                turn.recipe = 'panel' AND turn.status = 'partial' AND (
                    EXISTS (SELECT 1 FROM crew_message m
                            WHERE (m.user_id, m.task_id) = (thread.user_id, turn.id)
                              AND m.author = COALESCE(turn.approval->'relay_flow'->'sender'->>'author', '@neo'))
                    OR EXISTS (
                        SELECT 1 FROM crew_task child JOIN crew_assignment a
                            ON (a.user_id, a.task_id, a.revision) = (child.user_id, child.id, child.revision)
                        WHERE child.user_id = thread.user_id AND child.root_id = turn.id
                            AND child.recipe = 'panel_answer' AND a.status = 'delivered' AND a.result ? 'answer'
                    )
                )
            )
        ) activity ON true
        WHERE thread.user_id = :user_id AND thread.room_id = :room
        ORDER BY thread.is_default DESC, thread.created_at, thread.id
    """), {**user, "room": room_id, "active": list(IN_PROGRESS)})
    return [dict(row) for row in rows.mappings()]


async def save_title(session, user, room_id, title, thread_id=None):
    params = {**user, "room": room_id, "title": title, "thread": thread_id or uuid4()}
    if thread_id is None:
        row = await session.execute(text("""
            INSERT INTO crew_room_thread (id, user_id, room_id, title)
            VALUES (:thread, :user_id, :room, :title)
            RETURNING id, title, is_default, created_at
        """), params)
    else:
        row = await session.execute(text("""
            UPDATE crew_room_thread SET title = :title
            WHERE user_id = :user_id AND room_id = :room AND id = :thread
            RETURNING id, title, is_default, created_at
        """), params)
    saved = row.mappings().one_or_none()
    if saved is None:
        raise LookupError("Conversa não encontrada nesta sala.")
    await session.commit()
    return dict(saved)


async def lock(session, user, room_id, thread_id):
    return (await session.execute(text("""
        SELECT id, is_default, chat_context, last_seq
        FROM crew_room_thread WHERE user_id = :user_id AND room_id = :room AND id = :thread
        FOR NO KEY UPDATE
    """), {**user, "room": room_id, "thread": thread_id})).mappings().one()


async def end_sessions(session, user, *, reason, thread_id=None, agent_id=None, room_id=None):
    await session.execute(text("""
        UPDATE crew_thread_session s
        SET status = 'ended', end_reason = :reason, pending_assignment_id = NULL,
            ended_at = clock_timestamp(), updated_at = clock_timestamp()
        FROM crew_room_thread t
        WHERE (t.user_id, t.id) = (s.user_id, s.thread_id) AND s.user_id = :user_id AND s.status = 'active'
            AND (CAST(:thread AS uuid) IS NULL OR s.thread_id = :thread)
            AND (CAST(:agent AS uuid) IS NULL OR s.agent_id = :agent)
            AND (CAST(:room AS uuid) IS NULL OR t.room_id = :room)
    """), {**user, "reason": reason, "thread": thread_id, "agent": agent_id, "room": room_id})


async def event(session, user, *, room_id, thread_id, root_id, source_id, kind, body, author_id=None):
    seq = await next_seq(session, user, room_id, thread_id)
    await session.execute(text("""
        INSERT INTO crew_thread_event (user_id, room_id, thread_id, seq, root_id, source_id, kind, body, author_id)
        VALUES (:user_id, :room, :thread, :seq, :root, :source, :kind, :body, :author)
    """), {**user, "room": room_id, "thread": thread_id, "seq": seq, "root": root_id,
           "source": source_id, "kind": kind, "body": body, "author": author_id})
