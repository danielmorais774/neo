import asyncio
import os
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from fastapi import FastAPI
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from api.routes import crew
from core.crew import panel
from core.crew.execution import ExecutionStore
from db.async_client import AsyncPostgresClient
from shared.ajustes import Crew


def _dsn():
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com um Postgres descartável migrado.")
    return dsn


def test_migrate_direct_roots_without_moving_room_threads_or_pending_work():
    engine = create_engine(make_url(_dsn()).set(drivername="postgresql"))
    schema = f"crew_direct_{uuid4().hex}"
    script = ScriptDirectory(str(Path(__file__).resolve().parents[2] / "alembic"))
    base, revision = "sk1a2b3c4d5e", "dc1a2b3c4d5e"
    user, bot, project, personal, thread, old, pending, standalone, collective, child, assignment, key = [
        uuid4() for _ in range(12)
    ]
    params = {
        "user": user, "bot": bot, "project": project, "personal": personal, "thread": thread,
        "old": old, "pending": pending, "standalone": standalone, "collective": collective,
        "child": child, "assignment": assignment, "key": key,
    }
    try:
        with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            def run(sql):
                return conn.execute(text(sql), params)

            run(f"CREATE SCHEMA {schema}")
            run(f"SET LOCAL search_path TO {schema}, public")
            for step in reversed(list(script.iterate_revisions(base, "ew1a2b3c4d5e"))):
                step.module.upgrade()
            run("""
                INSERT INTO crew_agent (id, user_id, handle, name, provider, spec)
                VALUES (:bot, :user, 'claude', 'Claude', 'claude', '{}')
            """)
            run("""
                INSERT INTO crew_room (id, user_id, slug, name, zion_domain) VALUES
                    (:project, :user, 'project', 'Projeto', 'project'),
                    (:personal, :user, '~direct', 'Diretas', '~direct')
            """)
            run("""
                INSERT INTO crew_room_member (user_id, room_id, agent_id)
                VALUES (:user, :project, :bot), (:user, :personal, :bot)
            """)
            run("""
                INSERT INTO crew_room_thread (id, user_id, room_id, title, is_default)
                VALUES (:thread, :user, :project, 'Geral', true)
            """)
            run("""
                INSERT INTO crew_task (id, user_id, room_id, root_id, recipe, owner_agent_id, title, request,
                                       origin, trust, status, approval, submission_id, thread_id, thread_seq)
                SELECT id, :user, room_id, root_id, recipe, :bot, 'Título', 'Pedido', 'desktop', 'owner',
                       status, CASE WHEN direct THEN jsonb_build_object('chat', true, 'direct_bot', CAST(:bot AS text))
                                    ELSE '{"chat": true}'::jsonb END, submission, thread, seq
                FROM (VALUES
                    (:old, :project, :old, 'panel', 'delivered', true, NULL, NULL, NULL),
                    (:pending, :project, :pending, 'panel', 'running', true, CAST(:key AS uuid), NULL, NULL),
                    (:standalone, :personal, :standalone, 'panel', 'delivered', true, NULL, NULL, NULL),
                    (:collective, :project, :collective, 'panel', 'delivered', false, NULL, CAST(:thread AS uuid), 1),
                    (:child, :project, :pending, 'panel_answer', 'running', false, NULL, NULL, NULL)
                ) v(id, room_id, root_id, recipe, status, direct, submission, thread, seq)
            """)
            run("""
                INSERT INTO crew_assignment (id, user_id, task_id, agent_id, attempt, status, revision,
                                             device_id, payload, deadline)
                VALUES (:assignment, :user, :child, :bot, 1, 'running', 1, 'mac', '{}', now())
            """)

            migration = script.get_revision(revision).module
            migration.upgrade()
            rows = {row.id: row for row in run("""
                SELECT id, room_id, direct_conversation_id, submission_id, status, thread_id FROM crew_task
            """)}
            defaults = dict(run("SELECT room_id, id FROM crew_direct_conversation WHERE is_default").tuples().all())
            assert set(defaults) == {personal, project}
            assert rows[old].direct_conversation_id == rows[pending].direct_conversation_id == defaults[project]
            assert rows[standalone].direct_conversation_id == defaults[personal]
            assert rows[pending].submission_id == key
            assert rows[pending].status == "running"
            assert rows[child].direct_conversation_id is rows[collective].direct_conversation_id is None
            assert rows[collective].thread_id == thread
            assert run("SELECT id, task_id, status FROM crew_assignment").one() == (assignment, child, "running")
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(text("UPDATE crew_task SET direct_conversation_id = :other WHERE id = :id"),
                             {"other": defaults[personal], "id": old})
            migration.downgrade()
            migration.upgrade()
            assert run("SELECT count(*) FROM crew_task WHERE direct_conversation_id IS NOT NULL").scalar_one() == 3
            run(f"DROP SCHEMA {schema} CASCADE")
    finally:
        engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("contextual", [False, True])
async def test_direct_api_isolates_prompts_retries_legacy_history_and_activity(monkeypatch, contextual):
    db = AsyncPostgresClient(_dsn())
    owner, visitor = ExecutionStore(db, uuid4()), ExecutionStore(db, uuid4())
    domains = [{"slug": "project", "name": "Projeto", "repos": []}]
    cfg = Crew(enabled=True)
    app = FastAPI()
    app.include_router(crew.router)
    app.dependency_overrides[crew.context] = lambda: crew.Context(owner, cfg, None, 10, None)

    async def list_domains(_):
        return domains

    monkeypatch.setattr(crew, "_domain_list", list_domains)
    try:
        await owner.sync_rooms(domains, set())
        room, = await owner.rooms()
        bot = next(agent for agent in await owner.agents() if agent["handle"] == "neo")
        bot_id = str(bot["id"])
        prefix = "/api/v1/crew"
        path = f"{prefix}/direct/conversations"
        legacy = f"{prefix}/rooms/{room['id']}" if contextual else f"{prefix}/direct"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as http:
            body = {"bot_id": bot_id, "context_id": str(room["id"]) if contextual else None}
            created = [await http.post(path, json=body) for _ in range(2)]
            assert [response.status_code for response in created] == [201, 201]
            a, b = (response.json()["id"] for response in created)
            assert a != b
            assert (await http.get(f"{path}/{a}/tasks")).json() == {"tasks": []}

            original = {"submission_id": str(uuid4()), "request": "Marcador de A"}
            replies = await asyncio.gather(*[http.post(f"{path}/{a}/chat", json=original) for _ in range(2)])
            assert sorted(response.status_code for response in replies) == [200, 201]
            assert replies[0].json()["id"] == replies[1].json()["id"]
            assert (await http.post(f"{path}/{b}/chat", json=original)).status_code == 409
            assert (await http.post(f"{path}/{b}/chat", json={
                "submission_id": str(uuid4()), "request": "Marcador de B",
            })).status_code == 201
            legacy_message = {"bot": bot_id, "submission_id": str(uuid4()), "request": "Conversa antiga"}
            replies = await asyncio.gather(*[http.post(f"{legacy}/chat", json=legacy_message) for _ in range(2)])
            assert sorted(response.status_code for response in replies) == [200, 201]
            assert replies[0].json()["id"] == replies[1].json()["id"]
            default_tasks = (await http.get(f"{legacy}/tasks", params={"bot": bot_id})).json()["tasks"]
            assert [task["request"] for task in default_tasks] == ["Conversa antiga"]
            assert (await http.get(f"{legacy}/tasks", params={"bot": str(uuid4())})).json() == {"tasks": []}
            overview = (await http.get(path)).json()
            assert overview["account_id"] == str(owner.user["user_id"])
            assert len(overview["conversations"]) == 3
            assert all(item["in_progress"] and item["last_reply_at"] is None for item in overview["conversations"])

            async def answer(prompt, _opinions, **_):
                return "Resposta ao marcador."

            await panel.advance(owner, answer)
            overview = (await http.get(path)).json()["conversations"]
            assert all(not item["in_progress"] and item["last_reply_at"] for item in overview)
            follow = await http.post(f"{path}/{a}/chat", json={
                "submission_id": str(uuid4()), "request": "Continue em A",
            })
            assert follow.status_code == 201
            async with db.get_session() as session:
                prompt = (await session.execute(text("""
                    SELECT approval->>'neo_prompt' FROM crew_task WHERE id = :id
                """), {"id": follow.json()["id"]})).scalar_one()
            assert "Marcador de A" in prompt and "Resposta ao marcador" in prompt
            assert "Marcador de B" not in prompt and "Conversa antiga" not in prompt
            assert (await http.patch(f"{path}/{a}", json={"title": "Minha conversa"})).json()["title"] == "Minha conversa"
            assert [t["request"] for t in (await http.get(f"{path}/{b}/tasks")).json()["tasks"]] == ["Marcador de B"]

            if contextual:
                collective = (await http.get(f"{legacy}/tasks")).json()["tasks"]
                assert collective == []
                async with db.get_session() as session:
                    await session.execute(text("UPDATE crew_room SET archived_at = now() WHERE id = :id"), {"id": room["id"]})
                    await session.commit()
                assert (await http.get(f"{path}/{a}/tasks")).status_code == 200
                assert (await http.post(f"{path}/{a}/chat", json=original)).status_code == 409

            app.dependency_overrides[crew.context] = lambda: crew.Context(visitor, cfg, None, 10, None)
            assert (await http.get(path)).json()["conversations"] == []
            assert (await http.get(f"{path}/{a}/tasks")).status_code == 404
            assert (await http.post(f"{path}/{a}/chat", json=original)).status_code == 404
            assert (await http.patch(f"{path}/{a}", json={"title": "Outro"})).status_code == 404
    finally:
        await db.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["claude", "codex"])
async def test_direct_reader_receives_only_the_prompt_of_its_conversation(monkeypatch, provider):
    db = AsyncPostgresClient(_dsn())
    owner = ExecutionStore(db, uuid4())
    cfg = Crew(enabled=True)
    app = FastAPI()
    app.include_router(crew.router)
    app.dependency_overrides[crew.context] = lambda: crew.Context(owner, cfg, None, 10, "mac")
    fingerprint = "a" * 64

    async def inspect(device, action, payload):
        assert (device, action, payload) == ("mac", "crew.panel.inspect", {
            "domain": None, "repo": None, "agents": [provider],
        })
        return {"base_sha": None, "profiles": {provider: fingerprint}}

    async def no_neo(*_, **__):
        pytest.fail("A conversa selecionou um bot de leitura.")

    monkeypatch.setattr(panel, "host_request", inspect)
    try:
        await owner.sync_rooms([], set())
        bot = next(item for item in await owner.agents() if item["handle"] == provider)
        path = "/api/v1/crew/direct/conversations"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as http:
            a, b = [(await http.post(path, json={"bot_id": str(bot["id"])})).json()["id"] for _ in range(2)]

            async def send(id, message):
                response = await http.post(f"{path}/{id}/chat", json={
                    "submission_id": str(uuid4()), "request": message,
                })
                assert response.status_code == 201, response.text

            await send(a, "Marcador da primeira guia")
            await send(b, "Marcador da segunda guia")
            running = (await http.get(path)).json()["conversations"]
            assert {item["id"] for item in running if item["in_progress"]} == {a, b}
            for row in await owner.active():
                assert await owner.claim(row, cfg)
                status, result = await panel.verify_answer(None, row, {
                    "tree_stopped": True, "base_sha": None, "profile": fingerprint, "provider_session_id": "local",
                    "zion_session_id": None, "answer": "Resposta do bot de leitura.",
                })
                assert status == "delivered"
                assert await owner.update({**row, "status": "starting"}, status, result=result)
            await panel.advance(owner, no_neo)
            finished = (await http.get(path)).json()["conversations"]
            assert {item["id"] for item in finished if item["last_reply_at"] and not item["in_progress"]} == {a, b}
            await send(a, "Continue a primeira guia")
            next_turn, = await owner.active()
            prompt = next_turn["payload"]["request"]
            assert "Marcador da primeira guia" in prompt and "Resposta do bot de leitura" in prompt
            assert "Marcador da segunda guia" not in prompt
    finally:
        await db.dispose()
