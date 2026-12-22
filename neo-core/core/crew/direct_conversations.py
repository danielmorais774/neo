"""Conversas privadas com bots, incluindo a conversa padrão dos clientes antigos."""

from uuid import uuid4

from sqlalchemy import text

from core.crew import threads


async def provision_default(session, user, room_id, bot_id):
    await session.execute(text("""
        INSERT INTO crew_direct_conversation (id, user_id, room_id, bot_id, title, is_default)
        VALUES (:id, :user_id, :room, :bot, 'Conversa anterior', true)
        ON CONFLICT (user_id, room_id, bot_id) WHERE is_default DO NOTHING
    """), {**user, "id": uuid4(), "room": room_id, "bot": bot_id})


async def resolve_default(session, user, room_id, bot_id):
    return (await session.execute(text("""
        SELECT id FROM crew_direct_conversation
        WHERE user_id = :user_id AND room_id = :room AND bot_id = :bot AND is_default
    """), {**user, "room": room_id, "bot": bot_id})).scalar_one_or_none()


async def get(session, user, conversation_id):
    row = (await session.execute(text("""
        SELECT c.id, c.bot_id, c.room_id, c.title, c.is_default, c.created_at,
               r.zion_domain, r.name AS room_name, r.archived_at, a.enabled AS bot_enabled
        FROM crew_direct_conversation c
        JOIN crew_room r ON (r.user_id, r.id) = (c.user_id, c.room_id)
        JOIN crew_agent a ON (a.user_id, a.id) = (c.user_id, c.bot_id)
        WHERE c.user_id = :user_id AND c.id = :id
    """), {**user, "id": conversation_id})).mappings().one_or_none()
    if row is None:
        raise LookupError("Conversa direta não encontrada.")
    return dict(row)


async def lock(session, user, room_id, bot_id, conversation_id):
    found = (await session.execute(text("""
        SELECT id FROM crew_direct_conversation
        WHERE user_id = :user_id AND room_id = :room AND bot_id = :bot AND id = :id
        FOR UPDATE
    """), {**user, "room": room_id, "bot": bot_id, "id": conversation_id})).scalar_one_or_none()
    if found is None:
        raise LookupError("Conversa direta não encontrada para este bot e contexto.")


async def create(session, user, room_id, bot_id):
    conversation_id = uuid4()
    await session.execute(text("""
        INSERT INTO crew_direct_conversation (id, user_id, room_id, bot_id, title, auto_title)
        VALUES (:id, :user_id, :room, :bot, 'Nova conversa', true)
    """), {**user, "id": conversation_id, "room": room_id, "bot": bot_id})
    return await get(session, user, conversation_id)


async def rename(session, user, conversation_id, title):
    updated = await session.execute(text("""
        UPDATE crew_direct_conversation SET title = :title, auto_title = false
        WHERE user_id = :user_id AND id = :id
    """), {**user, "id": conversation_id, "title": title})
    if not updated.rowcount:
        raise LookupError("Conversa direta não encontrada.")
    return await get(session, user, conversation_id)


async def title_from_first_turn(session, user, conversation_id, question):
    lines = question.strip().splitlines()
    if not lines:
        return
    title = lines[0][:120].strip()
    await session.execute(text("""
        UPDATE crew_direct_conversation SET title = :title, auto_title = false
        WHERE user_id = :user_id AND id = :id AND auto_title
    """), {**user, "id": conversation_id, "title": title})


async def list_for_user(session, user):
    from core.crew.execution import IN_PROGRESS

    rows = await session.execute(text(f"""
        SELECT c.id, c.bot_id, c.room_id, c.title, c.is_default, c.created_at,
               r.zion_domain, r.name AS room_name, r.archived_at, a.enabled AS bot_enabled,
               GREATEST(c.created_at, activity.last_activity) AS last_activity_at,
               COALESCE(activity.in_progress, false) AS in_progress, activity.last_reply_at
        FROM crew_direct_conversation c
        JOIN crew_room r ON (r.user_id, r.id) = (c.user_id, c.room_id)
        JOIN crew_agent a ON (a.user_id, a.id) = (c.user_id, c.bot_id)
        LEFT JOIN LATERAL (
            SELECT max(GREATEST(turn.created_at, turn.finished_at)) AS last_activity,
                   bool_or(turn.status = ANY(CAST(:active AS text[]))) AS in_progress,
                   max(turn.finished_at) FILTER (WHERE turn.status = 'delivered' OR (
                       turn.status = 'partial' AND EXISTS (
                           SELECT 1 FROM crew_task child JOIN crew_assignment assignment
                               ON (assignment.user_id, assignment.task_id, assignment.revision)
                                = (child.user_id, child.id, child.revision)
                           WHERE child.user_id = c.user_id AND child.root_id = turn.id
                               AND child.recipe = 'panel_answer' AND assignment.status = 'delivered'
                               AND assignment.result ? 'answer'
                       )
                   )) AS last_reply_at
            FROM (
                SELECT t.id, t.created_at, t.status, t.finished_at
                FROM crew_task t
                WHERE (t.user_id, t.room_id, t.direct_conversation_id) = (c.user_id, c.room_id, c.id)
                    AND {threads.TIMELINE_TASKS}
                ORDER BY {threads.TIMELINE_ORDER} LIMIT {threads.TIMELINE_LIMIT}
            ) turn
        ) activity ON true
        WHERE c.user_id = :user_id
        ORDER BY last_activity_at DESC, c.id
    """), {**user, "active": list(IN_PROGRESS)})
    return [dict(row) for row in rows.mappings()]
