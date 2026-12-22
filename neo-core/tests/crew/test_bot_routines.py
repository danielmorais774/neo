import asyncio
import importlib
import os
from datetime import datetime, timedelta, timezone
from io import BytesIO
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from PIL import Image
from sqlalchemy import text

from api.routes import crew_automation
from core.crew import bot_routines, execution, panel
from core.crew.execution import ExecutionStore
from core.files.store import FileStore
from core.scheduler.runners import build_scheduled_runner
from core.scheduler.service import ScheduleService, ScheduleValidationError
from core.scheduler.tick import SchedulerTick
from db.async_client import AsyncPostgresClient
from shared.ajustes import Crew


@pytest.fixture
def routine_db():
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com as tabelas da Oficina e Agenda num Postgres descartável.")
    return AsyncPostgresClient(dsn)


async def _setup(db, *, prefix: str):
    store = ExecutionStore(db, uuid4())
    await store.sync_rooms([
        {"slug": f"{prefix}-alpha", "name": "Alfa"}, {"slug": f"{prefix}-beta", "name": "Beta"},
    ], set())
    first, second = await store.rooms()
    return store, first, second


async def _dispose(db, *owners):
    async with db.get_session() as session:
        for owner in owners:
            for table in ("agent_job", "scheduled_task", "crew_message", "crew_assignment", "crew_task", "crew_room_member", "crew_room",
                          "crew_agent", "crew_account", "crew_mcp_server"):
                await session.execute(text(f"DELETE FROM {table} WHERE user_id = :owner"),
                                      {"owner": owner.user["user_id"]})
        await session.commit()
    await db.dispose()


@pytest.mark.asyncio
async def test_publication_is_an_owner_scoped_room_snapshot_and_revocation_keeps_manual_members(routine_db, tmp_path):
    db = routine_db
    owner, alpha, beta = await _setup(db, prefix="publish")
    visitor, visitor_room, _ = await _setup(db, prefix="visitor")
    image = BytesIO()
    Image.new("RGB", (4, 4), "green").save(image, "PNG")
    files = FileStore(db=db, root=str(tmp_path))
    avatar = await files.ingest_bytes(image.getvalue(), name="avatar.png", mime="image/png",
                                      origin="upload-desktop", user_id=owner.user["user_id"])
    bot = await owner.create_bot("Editor", "neo", "Instruções privadas",
                                 {"title": "Revisor", "avatar": "book", "avatar_file_id": str(avatar.id),
                                  "access": {"memories": ["privada"]}, "model": {"primary": "privado"}})
    app = FastAPI()
    app.include_router(crew_automation.router)
    app.dependency_overrides[crew_automation._context] = lambda: SimpleNamespace(
        store=owner, config=Crew(enabled=True), device_id=None,
    )
    base = f"/bots/{bot['id']}/publications"
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
            assert (await http.post(f"{base}/{visitor_room['id']}", json={"revision": 1})).status_code == 404
            published = await http.post(f"{base}/{alpha['id']}", json={"revision": 1})
            assert published.status_code == 200
            assert published.json()["profile"] == {
                "name": "Editor", "provider": "neo", "handle": bot["handle"], "alias": "editor",
                "title": "Revisor", "avatar": "book", "neo_identity": False,
            }
            assert len((await http.get(base)).json()["publications"]) == 1
            assert bot["id"] not in {agent["id"] for agent in await owner.room_agents(beta)}
            changed = await owner.update_bot(bot["id"], 1, "Revisor novo", {"instructions": "Nova orientação"})
            profiles = await owner.room_agents(await owner.room(alpha["id"]))
            room_bot = next(agent for agent in profiles if agent["id"] == bot["id"])
            assert room_bot["name"] == "Editor"
            assert room_bot["spec"]["published_scope"] is True
            assert "access" not in room_bot["spec"]["profile"]
            queued, _ = await panel.submit(
                owner, alpha, Crew(enabled=True), device=None, agents=[], submission=uuid4(), targets=[room_bot],
                question="Use a versão publicada", repo=None, chat=True,
            )
            assert (await http.post(f"{base}/{alpha['id']}", json={"revision": 1})).status_code == 409
            latest = await http.post(f"{base}/{alpha['id']}", json={"revision": changed["spec"]["profile_revision"],
                                                                  "include_instructions": True})
            assert latest.json()["profile"]["instructions"] == "Nova orientação"
            assert latest.json()["profile"]["alias"] == "revisor-novo"
            delivered = []

            async def answer(prompt, opinions, **_):
                delivered.append((prompt, opinions))
                return "Resposta."

            await panel.advance(owner, answer)
            assert not delivered
            assert (await panel.status(owner, queued["id"]))["status"] == "failed"

            await owner.set_room_agents(beta["id"], [bot["id"]], 8)
            await http.post(f"{base}/{beta['id']}", json={"revision": 2})
            assert (await http.delete(f"{base}/{beta['id']}")).status_code == 200
            assert (await owner.room_agents(await owner.room(beta["id"])))[0]["name"] == "Revisor novo"

            assert (await http.delete(f"{base}/{alpha['id']}")).status_code == 200
            roster = await owner.room_agents(await owner.room(alpha["id"]))
            assert {agent["provider"] for agent in roster} == {"neo", "codex", "claude"}
            assert bot["id"] not in {agent["id"] for agent in roster}
            app.dependency_overrides[crew_automation._context] = lambda: SimpleNamespace(
                store=visitor, config=Crew(enabled=True), device_id=None,
            )
            assert (await http.get(base)).status_code == 404
    finally:
        await _dispose(db, owner, visitor)


@pytest.mark.asyncio
async def test_concurrent_occurrence_restarts_and_pause_use_the_read_only_room_queue(routine_db, monkeypatch):
    db = routine_db
    store, alpha, beta = await _setup(db, prefix="routine")
    bot = next(agent for agent in await store.agents() if agent["provider"] == "neo")
    cfg = Crew(enabled=True)
    config_module = importlib.import_module("shared.ajustes")
    monkeypatch.setattr(config_module, "ajustes", lambda: SimpleNamespace(crew=cfg))

    async def configured_owner(*_):
        return store.user["user_id"]

    monkeypatch.setattr(execution, "configured_owner", configured_owner)
    await store.set_room_settings(alpha["id"], {"instructions": "Nota da sala", "memory_enabled": True,
                                               "memories": ["Memória autorizada"]}, 8)
    app = FastAPI()
    app.include_router(crew_automation.router)
    app.dependency_overrides[crew_automation._context] = lambda: SimpleNamespace(store=store, config=cfg, device_id=None)
    service = ScheduleService(db=db)
    runner = build_scheduled_runner(db=db, service=service)
    tick = SchedulerTick(db=db, service=service)
    route = f"/bots/{bot['id']}/routines"

    async def occurrence(routine_id):
        due = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)
        await db.update_scheduled_task(routine_id, next_run_at=due)
        first, second = await asyncio.gather(db.claim_due_scheduled_tasks(), db.claim_due_scheduled_tasks())
        claimed = [item for item in first + second if item.id == routine_id]
        assert len(claimed) == 2
        await asyncio.gather(*(tick._fire(item) for item in claimed))
        task = await db.get_scheduled_task(routine_id)
        return await db.get_agent_job(task.last_job_id)

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
            data = {"name": "Resumo", "request": "Confira o progresso", "room_id": str(alpha["id"]),
                    "schedule_kind": "interval", "schedule_expr": "1h", "source": "none"}
            response = await http.post(route, json=data)
            assert response.status_code == 201, response.text
            routine = response.json()
            assert routine["enabled"] is False and routine["next_run_at"] is None
            routine_id = UUID(routine["id"])
            endpoint = f"{route}/{routine_id}"
            assert await service.get(routine_id) is None
            assert await service.set_enabled(routine_id, True) is None
            assert all(item.id != routine_id for item in await service.list(store.user["user_id"]))
            with pytest.raises(ScheduleValidationError):
                await service.create({**data, "action_kind": bot_routines.ACTION}, user_id=store.user["user_id"])

            assert (await http.patch(endpoint, json={"enabled": True})).json()["next_run_at"]
            job = await occurrence(routine_id)
            assert job.kind == bot_routines.JOB_KIND and job.notify_policy == "silent" and job.session_id is None
            assert (await db.get_scheduled_task(routine_id)).run_count == 1
            terminal = await runner(job)
            assert terminal["status"] == "completed"
            await db.update_agent_job(job.id, **terminal)
            assert (await runner(job))["status"] == "completed"
            chat_task, = await store.tasks(alpha["id"])
            assert await store.tasks(beta["id"]) == []
            async with db.get_session() as session:
                approval = (await session.execute(text("SELECT approval FROM crew_task WHERE id = :id"),
                                                  {"id": chat_task["id"]})).scalar_one()
                assert approval["kind"] == "readonly"
                assert approval["target"] == {"domain": None, "repo": None}
                assert approval["scheduled_routine"]["source"] == "none"
                assert "Memória autorizada" not in approval["neo_prompt"]

            async def answer(question, opinions, **_):
                assert opinions is None and "Confira o progresso" in question
                return "Relatório"

            await panel.advance(store, answer)
            history = (await http.get(f"{endpoint}/history")).json()["history"]
            assert len(history) == 1 and history[0]["status"] == "delivered"
            assert history[0]["crew_task_id"] == str(chat_task["id"])
            assert history[0]["result"] == "Relatório"
            assert (await panel.status(store, chat_task["id"]))["summary"] == "Relatório"

            next_job = await occurrence(routine_id)
            assert (await http.patch(endpoint, json={"enabled": False})).json()["next_run_at"] is None
            assert (await runner(next_job))["status"] == "cancelled"
            assert len(await store.tasks(alpha["id"])) == 1

            publication = f"/bots/{bot['id']}/publications/{alpha['id']}"
            assert (await http.post(publication, json={"revision": 0})).status_code == 200
            configured = await http.post(route, json={**data, "name": "Rotina publicada", "enabled": True})
            assert configured.status_code == 201, configured.text
            published_job = await occurrence(UUID(configured.json()["id"]))
            assert (await http.delete(publication)).status_code == 200
            revoked = await runner(published_job)
            assert revoked["status"] == "cancelled"
            assert len(await store.tasks(alpha["id"])) == 1

            configured = await http.post(route, json={**data, "source": "room", "enabled": True})
            assert configured.status_code == 201, configured.text
            scoped_job = await occurrence(UUID(configured.json()["id"]))
            assert (await runner(scoped_job))["status"] == "completed"

            async def scoped_answer(question, _opinions, **_):
                assert "Nota da sala" in question and "Memória autorizada" in question
                assert "Relatório" not in question
                return "Novo relatório"

            await panel.advance(store, scoped_answer)
            assert len(await store.tasks(alpha["id"])) == 2
    finally:
        await _dispose(db, store)


@pytest.mark.asyncio
@pytest.mark.parametrize(("condition", "expected"), [("always", "failed"), ("mac_online", "cancelled")])
async def test_native_routine_records_an_offline_mac_without_opening_a_turn(
    routine_db, monkeypatch, condition, expected,
):
    db = routine_db
    store, room, _ = await _setup(db, prefix="native")
    bot = next(agent for agent in await store.agents() if agent["provider"] == "claude")
    cfg = Crew(enabled=True)
    config_module = importlib.import_module("shared.ajustes")
    monkeypatch.setattr(config_module, "ajustes", lambda: SimpleNamespace(crew=cfg))

    async def configured_owner(*_):
        return store.user["user_id"]

    async def unpaired_device(device_id):
        assert device_id == "mac"
        return None

    async def unexpected_submit(*_args, **_kwargs):
        pytest.fail("Uma rotina nativa com Mac indisponível não abre um turno.")

    monkeypatch.setattr(execution, "configured_owner", configured_owner)
    monkeypatch.setattr(db, "get_connected_device", unpaired_device)
    monkeypatch.setattr(panel, "submit", unexpected_submit)
    try:
        routine = await bot_routines.save_routine(
            store, bot, {"name": "Relatório", "room_id": room["id"], "request": "Informe o andamento",
                         "schedule_kind": "interval", "schedule_expr": "1h", "timezone": "America/Fortaleza",
                         "source": "none", "condition": condition, "enabled": True}, routine_id=None, device="mac",
        )
        routine_id = UUID(routine["id"])
        due = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)
        scheduled = await db.update_scheduled_task(routine_id, next_run_at=due)
        service = ScheduleService(db=db)
        await bot_routines.enqueue_occurrence(service, scheduled, datetime.now(timezone.utc).replace(tzinfo=None))
        scheduled = await db.get_scheduled_task(routine_id)
        job = await db.get_agent_job(scheduled.last_job_id)
        runner = build_scheduled_runner(db=db, service=service)
        terminal = await runner(job)
        assert terminal["status"] == expected
        assert "Mac pareado" in terminal["result_summary"]
        await db.update_agent_job(job.id, **terminal)
        history, = await bot_routines.history(store, bot["id"], routine_id, limit=20)
        assert history["status"] == expected and history["crew_task_id"] is None
        assert (await db.get_scheduled_task(routine_id)).next_run_at > due
    finally:
        await _dispose(db, store)
