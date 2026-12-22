"""F1 de conversas por sala: migração, vínculos e reenvios em Postgres descartável."""

import asyncio
import os
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from core.crew import panel, threads
from core.crew.execution import ExecutionStore, approval_hash
from core.crew.stage import Carta, StageStore
from core.crew.store import TaskConflict
from db.async_client import AsyncPostgresClient
from shared.ajustes import Crew

BASE = "st5e6f7a8b9c"
REVISION = "th1a2b3c4d5e"


def _dsn():
    dsn = os.environ.get("CREW_F1_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F1_TEST_DSN com um Postgres descartável migrado.")
    return dsn


def test_migration_preserves_existing_room_context_and_work():
    engine = create_engine(make_url(_dsn()).set(drivername="postgresql"))
    schema = f"crew_threads_{uuid4().hex}"
    script = ScriptDirectory(str(Path(__file__).resolve().parents[2] / "alembic"))
    try:
        with engine.begin() as connection:
            def run(sql, **params):
                return connection.execute(text(sql), params)

            run(f"CREATE SCHEMA {schema}")
            run(f"SET LOCAL search_path TO {schema}, public")
            with Operations.context(MigrationContext.configure(connection)):
                for revision in reversed(list(script.iterate_revisions(BASE, "ew1a2b3c4d5e"))):
                    revision.module.upgrade()
                user, room, direct_room, bot, deleted, active, child, personal, stage, assignment, key = [
                    uuid4() for _ in range(11)
                ]
                run("""
                    INSERT INTO crew_agent (id, user_id, handle, name, provider, spec)
                    VALUES (:bot, :user, 'claude', 'Claude', 'claude', '{}')
                """, bot=bot, user=user)
                run("""
                    INSERT INTO crew_room (id, user_id, slug, name, zion_domain, settings) VALUES
                    (:room, :user, 'project', 'Projeto', 'project',
                        '{"chat_context":{"since":"2026-12-01T00:00:00+00:00","summary":"Resumo antigo"}}'),
                    (:direct_room, :user, '~direct', 'Diretas', '~direct', '{}')
                """, room=room, direct_room=direct_room, user=user)
                run("""
                    INSERT INTO crew_room_member (user_id, room_id, agent_id)
                    VALUES (:user, :room, :bot)
                """, room=room, bot=bot, user=user)
                run("""
                    INSERT INTO crew_task (id, user_id, room_id, root_id, submission_id, recipe,
                        owner_agent_id, title, request, origin, trust, status, revision, approval, created_at)
                    VALUES
                    (:deleted, :user, :room, :deleted, :key, 'panel', :bot, '', '',
                        'desktop', 'owner', 'deleted', 1,
                        jsonb_build_object('deleted_chat', true, 'fingerprint', CAST(:fingerprint AS text)),
                        '2026-12-02'),
                    (:active, :user, :room, :active, NULL, 'planejador', :bot, 'Plano', 'Investigue',
                        'desktop', 'owner', 'running', 3, '{}', '2026-12-03'),
                    (:child, :user, :room, :active, NULL, 'panel_answer', :bot, 'Leitura', 'Investigue',
                        'crew', 'owner', 'running', 3, '{}', '2026-12-03'),
                    (:personal, :user, :room, :personal, NULL, 'panel', :bot, 'Consulta', 'Olá',
                        'desktop', 'owner', 'delivered', 1,
                        jsonb_build_object('chat', true, 'direct_bot', CAST(:bot AS text)), '2026-12-04')
                """, user=user, room=room, bot=bot, deleted=deleted, active=active, child=child,
                    personal=personal, key=key, fingerprint="fingerprint-antes")
                run("""
                    INSERT INTO crew_assignment (id, user_id, task_id, agent_id, attempt, status, revision,
                                                 device_id, payload, deadline, zion_session_id)
                    VALUES (:id, :user, :child, :bot, 1, 'running', 3, 'mac', '{}', now(), 'ses_legacy')
                """, id=assignment, user=user, child=child, bot=bot)
                run("""
                    INSERT INTO crew_stage (id, user_id, room_id, domain, title, revision, revision_hash, root_id)
                    VALUES (:stage, :user, :room, 'project', 'Diagnóstico', 2, 'hash-anterior', :active)
                """, stage=stage, user=user, room=room, active=active)

                message = uuid4()
                run("""
                    INSERT INTO crew_message (id, user_id, room_id, task_id, author, text)
                    VALUES (:message, :user, :room, :active, '@neo', 'Histórico anterior')
                """, message=message, user=user, room=room, active=active)

                migration = script.get_revision(REVISION).module
                migration.upgrade()

                thread, title, context, seq = run("""
                    SELECT id, title, chat_context, last_seq FROM crew_room_thread
                """).one()
                assert (title, context, seq) == (
                    "Geral", {"since": "2026-12-01T00:00:00+00:00", "summary": "Resumo antigo"}, 2,
                )
                rows = {row.id: tuple(row)[1:] for row in run("""
                    SELECT id, thread_id, thread_seq, status, revision, submission_id, approval->>'fingerprint'
                    FROM crew_task
                """)}
                assert rows == {
                    deleted: (thread, 1, "deleted", 1, key, "fingerprint-antes"),
                    active: (thread, 2, "running", 3, None, None),
                    child: (None, None, "running", 3, None, None),
                    personal: (None, None, "delivered", 1, None, None),
                }
                assert run("SELECT id, thread_id, root_id, revision, revision_hash FROM crew_stage").one() == (
                    stage, thread, active, 2, "hash-anterior",
                )
                assert run("SELECT id, task_id, revision, status, zion_session_id FROM crew_assignment").one() == (
                    assignment, child, 3, "running", "ses_legacy",
                )
                assert run("SELECT id, task_id, text FROM crew_message").one() == (message, active, "Histórico anterior")
                migration.downgrade()
                migration.upgrade()
                assert run("SELECT title, last_seq FROM crew_room_thread").one() == ("Geral", 2)
            run(f"DROP SCHEMA {schema} CASCADE")
    finally:
        engine.dispose()


@pytest_asyncio.fixture
async def office():
    db = AsyncPostgresClient(_dsn())
    store = ExecutionStore(db, uuid4())
    try:
        domains = [{"slug": slug, "name": slug} for slug in ("project", "other")]
        await asyncio.gather(*(store.sync_rooms(domains, {"project", "other"}) for _ in range(3)))
        other, room = await store.rooms()
        async with db.get_session() as session:
            default = (await threads.resolve(session, store.user, room["id"]))["id"]
            assert (await session.execute(text("""
                SELECT count(*) FROM crew_room_thread WHERE user_id = :user_id AND is_default
            """), store.user)).scalar_one() == 2
            alternate = uuid4()
            await session.execute(text("""
                INSERT INTO crew_room_thread (id, user_id, room_id, title)
                VALUES (:thread, :user_id, :room, 'Geral')
            """), {**store.user, "thread": alternate, "room": room["id"]})
            await session.commit()
        yield store, room, other, default, alternate
    finally:
        await db.dispose()


@pytest.mark.asyncio
async def test_chat_roots_serialize_preserve_replay_and_keep_direct_chat_separate(office):
    store, room, other, default, alternate = office
    cfg = Crew(enabled=True)
    neo = next(agent for agent in await store.agents() if agent["provider"] == "neo")
    key = uuid4()

    async def submit(question, *, thread_id=None, submission=None, bot=None):
        return await panel.submit(store, room, cfg, device=None, agents=[], chat=True, repo=None,
                                  submission=submission or uuid4(), question=question, thread_id=thread_id, bot=bot)

    # A row with the legacy intent hash can be replayed using either spelling of Geral.
    fingerprint = approval_hash({
        "room": str(room["id"]), "question": "Turno antigo", "agents": [], "repo": None,
        "chat": True, "direct_bot": None,
    })
    old_task = uuid4()
    async with store.db.get_session() as session:
        seq = await threads.next_seq(session, store.user, room["id"], default)
        await session.execute(text("""
            INSERT INTO crew_task (id, user_id, room_id, root_id, submission_id, recipe,
                owner_agent_id, title, request, origin, trust, status, approval, thread_id, thread_seq, finished_at)
            VALUES (:task, :user_id, :room, :task, :key, 'panel', :bot, 'Turno antigo', 'Turno antigo',
                'desktop', 'owner', 'delivered', jsonb_build_object('chat', true, 'fingerprint', CAST(:hash AS text)),
                :thread, :seq, now())
        """), {**store.user, "task": old_task, "room": room["id"], "key": key, "bot": neo["id"],
               "hash": fingerprint, "thread": default, "seq": seq})
        await session.commit()

    for selection in (None, default):
        row, created = await submit("Turno antigo", thread_id=selection, submission=key)
        assert (row["id"], created) == (old_task, False)
    with pytest.raises(TaskConflict, match="outra conversa"):
        await submit("Turno antigo", thread_id=alternate, submission=key)
    with pytest.raises(LookupError):
        async with store.db.get_session() as session:
            await threads.resolve(session, store.user, other["id"], alternate)
    with pytest.raises(LookupError):
        async with store.db.get_session() as session:
            await threads.resolve(session, {"user_id": uuid4()}, room["id"], alternate)

    await asyncio.gather(*(submit(f"Pergunta {i}", thread_id=alternate) for i in range(8)))
    direct, _ = await submit("Consulta direta", bot=neo)
    standalone_room = await store.start_direct_room()
    standalone, _ = await panel.submit(
        store, standalone_room, cfg, device=None, agents=[], chat=True, repo=None,
        submission=uuid4(), question="Consulta sem projeto", bot=neo,
    )
    await panel.change_chat_history(store, room["id"], "delete")
    with pytest.raises(TaskConflict, match="histórico excluído"):
        await submit("Turno antigo", submission=key)
    async with store.db.get_session() as session:
        rows = (await session.execute(text("""
            SELECT id, thread_id, thread_seq, approval->>'neo_prompt' AS prompt
            FROM crew_task WHERE user_id = :user_id ORDER BY thread_seq NULLS LAST
        """), store.user)).all()
        assert [row.thread_seq for row in rows if row.thread_id == alternate] == list(range(1, 9))
        assert all("Turno antigo" not in row.prompt for row in rows if row.thread_id == alternate)
        assert {row.id for row in rows if row.thread_id is None} == {direct["id"], standalone["id"]}
        assert (await threads.resolve(session, store.user, room["id"], default))["chat_context"]["summary"] == ""
        assert (await threads.resolve(session, store.user, room["id"], alternate))["chat_context"] == {}


@pytest.mark.asyncio
async def test_task_replay_and_stage_follow_the_origin_conversation(office):
    store, room, other, default, alternate = office
    writer = next(agent for agent in await store.agents() if agent["provider"] == "claude")
    args = {"agent_id": writer["id"], "max_tasks": 6, "trust": "owner", "request": "Investigue"}
    key = uuid4()
    results = await asyncio.gather(
        store.propose(room, **args, submission_id=key, thread_id=alternate),
        store.propose(room, **args, submission_id=key, thread_id=default), return_exceptions=True,
    )
    winner, = [result[0] for result in results if isinstance(result, tuple)]
    error, = [result for result in results if isinstance(result, TaskConflict)]
    assert "outra conversa" in str(error)
    root, _ = await store.propose(room, **args, submission_id=uuid4(), thread_id=alternate)
    stages = StageStore(store.db, store.user["user_id"])
    carta = Carta(objetivo="Conferir persistência")
    manual = await stages.create(room, title="Manual", carta=carta, created_by="owner", thread_id=alternate)
    assert (manual["root_id"], manual["thread_id"]) == (None, alternate)
    async with store.db.get_session() as session:
        stage = await stages.insert(session, room, title="Plano", carta=carta, created_by="owner", root_id=root["id"])
        await session.execute(text("""
            INSERT INTO crew_assignment (id, user_id, task_id, agent_id, attempt, status, revision,
                                         device_id, payload, deadline, zion_session_id)
            VALUES (:id, :user_id, :root, :agent, 1, 'delivered', 1, 'mac', '{}', now(), 'ses_origin')
        """), {**store.user, "id": uuid4(), "root": root["id"], "agent": writer["id"]})
        await session.commit()
    assert (await stages.get(stage))["thread_id"] == alternate
    resumed, _ = await store.propose(room, **args, submission_id=uuid4(), recipe="resume", zion_refs=["ses_origin"])
    fallback, _ = await store.propose(room, **args, submission_id=uuid4(), recipe="resume", zion_refs=["ses_office"])
    with pytest.raises(TaskConflict, match="sessão pertence a outra conversa"):
        await store.propose(room, **args, submission_id=uuid4(), recipe="resume",
                            zion_refs=["ses_origin"], thread_id=default)
    async with store.db.get_session() as session:
        assert await threads.root_thread(session, store.user, room["id"], resumed["id"]) == alternate
        assert await threads.root_thread(session, store.user, room["id"], fallback["id"]) == default
        assert await threads.root_thread(session, store.user, room["id"], winner["id"]) in (default, alternate)
    async with store.db.get_session() as session:
        foreign = (await threads.resolve(session, store.user, other["id"]))["id"]
        with pytest.raises(IntegrityError):
            await session.execute(text("""
                UPDATE crew_task SET thread_id = :foreign_thread WHERE user_id = :user_id AND id = :task
            """), {**store.user, "foreign_thread": foreign, "task": resumed["id"]})


@pytest.mark.asyncio
async def test_database_allows_only_one_active_session_per_bot_in_each_conversation(office):
    store, _, _, default, alternate = office
    bot = next(agent for agent in await store.agents() if agent["provider"] == "claude")
    insert = text("""
        INSERT INTO crew_thread_session (id, user_id, thread_id, agent_id, provider, profile)
        VALUES (:id, :user_id, :thread, :bot, 'claude', 'readonly')
    """)
    session_id = uuid4()
    async with store.db.get_session() as session:
        params = {**store.user, "id": session_id, "thread": default, "bot": bot["id"]}
        await session.execute(insert, params)
        await session.execute(insert, {**params, "id": uuid4(), "thread": alternate})
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert, {**params, "id": uuid4()})
        await session.execute(text("UPDATE crew_thread_session SET status = 'lost' WHERE id = :id"),
                              {"id": session_id})
        await session.execute(insert, {**params, "id": uuid4()})
        await session.commit()
