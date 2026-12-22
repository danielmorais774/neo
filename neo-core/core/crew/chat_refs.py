"""Referências a mensagens da conversa e dúvidas que ficam fora da linha do tempo."""

from sqlalchemy import text

from core.crew import threads


async def read(session, user, room_id, thread_id, reference, *, allow_question=False):
    rows = await session.execute(text(f"""
        SELECT refs.*, COALESCE(t.approval->'identities'->CAST(refs.author AS text)->>'name', a.name) AS name
        FROM (
            SELECT t.id AS ref, t.id AS root, t.owner_agent_id AS author, t.request AS body,
                t.created_at AS at, t.thread_seq, t.created_at AS root_at, 'question' AS kind
            FROM crew_task t
            WHERE :allow_question AND t.user_id = :user_id AND t.id = :ref AND {threads.TIMELINE_TASKS}
            UNION ALL
            SELECT child.id, child.root_id, child.owner_agent_id, a.result->>'answer', COALESCE(a.ended_at, child.created_at),
                root.thread_seq, root.created_at, 'answer'
            FROM crew_task child
            JOIN crew_task root ON (root.user_id, root.id) = (child.user_id, child.root_id)
            JOIN LATERAL (
                SELECT a.result, a.ended_at FROM crew_assignment a
                WHERE (a.user_id, a.task_id, a.revision) = (child.user_id, child.id, child.revision)
                    AND a.status = 'delivered' AND a.result ? 'answer'
                ORDER BY a.attempt DESC LIMIT 1
            ) a ON true
            WHERE child.user_id = :user_id AND child.id = :ref AND child.recipe = 'panel_answer'
            UNION ALL
            SELECT m.id, t.id, COALESCE(CAST(bot.key AS uuid), t.owner_agent_id), m.text, m.at,
                t.thread_seq, t.created_at, CASE WHEN bot.key IS NULL THEN 'summary' ELSE 'answer' END
            FROM crew_message m JOIN crew_task t ON (t.user_id, t.id) = (m.user_id, m.task_id)
            LEFT JOIN LATERAL jsonb_each(t.approval->'neo_opinions') bot ON m.author = '@opinion:' || bot.key
            WHERE m.user_id = :user_id AND m.room_id = :room AND m.id = :ref
                AND (bot.key IS NOT NULL OR m.author = COALESCE(t.approval->'relay_flow'->'sender'->>'author', '@neo'))
        ) refs
        JOIN crew_task t ON t.user_id = :user_id AND t.id = refs.root
        JOIN crew_agent a ON (a.user_id, a.id) = (t.user_id, refs.author)
        WHERE t.room_id = :room AND t.thread_id = :thread AND t.approval->>'direct_bot' IS NULL
            AND (refs.kind = 'question' OR t.recipe = 'panel')
            AND refs.body IS NOT NULL AND refs.body <> ''
            AND (t.aside_of IS NULL OR t.aside_promoted_at IS NOT NULL)
    """), {**user, "room": room_id, "thread": thread_id, "ref": reference, "allow_question": allow_question})
    row = rows.mappings().one_or_none()
    if row is None:
        raise LookupError("Mensagem não encontrada nesta conversa.")
    return row


async def target(store, room_id, thread_id, reference, *, allow_question=False):
    async with store.db.get_session() as session:
        thread = await threads.resolve(session, store.user, room_id, thread_id)
        return (await read(
            session, store.user, room_id, thread["id"], reference, allow_question=allow_question,
        ))["author"]


def quote(ref, author, limit):
    if ref["kind"] == "question":
        author = "Você"
    return f"Em resposta a {author}, {ref['at'].isoformat()} (mensagem {ref['ref']}):\n{ref['body'][:limit]}"


async def list_asides(store, room_id, thread_id, reference):
    async with store.db.get_session() as session:
        thread = await threads.resolve(session, store.user, room_id, thread_id)
        if reference is not None:
            await read(session, store.user, room_id, thread["id"], reference, allow_question=True)
        return await store._list("""
            SELECT id, room_id, title, request, status, created_at, owner_agent_id, revision, recipe,
                requested_repo, aside_of, aside_promoted_at
            FROM crew_task WHERE user_id = :user_id AND room_id = :room AND thread_id = :thread
                AND aside_of IS NOT NULL AND status <> 'deleted'
                AND (CAST(:ref AS uuid) IS NULL OR aside_of = :ref)
            ORDER BY created_at, id
        """, session=session, room=room_id, thread=thread["id"], ref=reference)


async def promote(store, room_id, thread_id, task_id):
    from core.crew.store import TaskConflict

    async with store.db.get_session() as session:
        selected = await threads.resolve(session, store.user, room_id, thread_id)
        await threads.lock(session, store.user, room_id, selected["id"])
        params = {**store.user, "room": room_id, "thread": selected["id"], "root": task_id}
        task = (await session.execute(text("""
            SELECT t.request, t.status, t.aside_promoted_at, t.owner_agent_id, (
                SELECT m.text FROM crew_message m WHERE (m.user_id, m.task_id) = (t.user_id, t.id)
                    AND m.author = '@neo' ORDER BY m.at DESC LIMIT 1
            ) AS summary, (
                SELECT a.result->>'answer' FROM crew_task child JOIN crew_assignment a
                    ON (a.user_id, a.task_id, a.revision) = (child.user_id, child.id, child.revision)
                WHERE child.user_id = t.user_id AND child.root_id = t.id AND child.id <> t.id
                    AND a.status = 'delivered' AND a.result ? 'answer'
                ORDER BY a.attempt DESC LIMIT 1
            ) AS answer
            FROM crew_task t
            WHERE t.user_id = :user_id AND t.room_id = :room AND t.thread_id = :thread
                AND t.id = :root AND t.aside_of IS NOT NULL AND t.status <> 'deleted'
            FOR UPDATE OF t
        """), params)).mappings().one_or_none()
        if task is None:
            raise LookupError("Dúvida não encontrada nesta conversa.")
        if task["aside_promoted_at"] is not None:
            return {"id": task_id, "aside_promoted_at": task["aside_promoted_at"]}
        answer = task["summary"] or task["answer"]
        if task["status"] not in ("delivered", "partial") or not answer:
            raise TaskConflict("Aguarde a resposta antes de trazer a dúvida para a conversa.")
        promoted = (await session.execute(text("""
            UPDATE crew_task SET aside_promoted_at = clock_timestamp()
            WHERE user_id = :user_id AND id = :root RETURNING aside_promoted_at
        """), params)).scalar_one()
        await threads.event(session, store.user, room_id=room_id, thread_id=selected["id"], root_id=task_id,
                            source_id=task_id, kind="aside", body=f"Pergunta: {task['request']}\nResposta: {answer}")
        await session.commit()
        return {"id": task_id, "aside_promoted_at": promoted}
