import asyncio
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from api.routes import crew
from core.crew import panel
from core.crew.execution import ExecutionStore
from db.async_client import AsyncPostgresClient
from shared.ajustes import Crew


@pytest.mark.asyncio
async def test_panel_parallel_idempotency_join_and_stop(monkeypatch):
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com as migrations da Oficina em um Postgres descartável.")
    db = AsyncPostgresClient(dsn)
    owner = uuid4()
    store = ExecutionStore(db, owner)
    cfg = Crew(enabled=True)
    room_data = [{"slug": "demo", "name": "Demo", "repos": []}]
    await store.sync_rooms(room_data, set())
    room = (await store.rooms())[0]

    async def domains(*_):
        return room_data

    async def inspect(device, action, args):
        assert device == "mac"
        assert action == "crew.panel.inspect"
        assert args["domain"] == "demo" and args["repo"] is None
        return {"base_sha": None, "profiles": {agent: "a" * 64 for agent in args["agents"]}}

    monkeypatch.setattr(crew, "_domain_list", domains)
    monkeypatch.setattr(panel, "host_request", inspect)
    app = FastAPI()
    app.include_router(crew.router)
    app.dependency_overrides[crew.context] = lambda: crew.Context(store, cfg, None, 10, "mac")
    data = {"request": "Qual abordagem você usaria?", "agents": ["codex", "claude"],
            "submission_id": str(uuid4())}
    route = f"/api/v1/crew/rooms/{room['id']}/panel"
    joins = []

    async def join(question, opinions, **_):
        assert question == data["request"]
        joins.append(opinions)
        await asyncio.sleep(0.01)
        return "Síntese do Neo"

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as http:
            first, second = await asyncio.gather(
                http.post(route, json=data),
                http.post(route, json={**data, "agents": ["claude", "codex"]}),
            )
            assert {first.status_code, second.status_code} == {200, 201}
            assert first.json() == second.json()
            task = first.json()["id"]
            assert (await http.post(route, json={**data, "request": "Outro pedido"})).status_code == 409
            assert (await http.post(route, json={**data, "trust": "external"})).status_code == 422
            approval = await http.post(f"/api/v1/crew/tasks/{task}/preview", json={"revision": 1, "repo": "demo"})
            assert approval.status_code == 409
            rows = await store.active()
            assert len(rows) == 2
            assert all(row["recipe"] == "panel_answer" and str(row["task_id"]) != task for row in rows)
            assert len(await store.tasks(room["id"])) == 1
            assert all(await asyncio.gather(*(store.claim(row, cfg) for row in rows)))

            started = datetime.now(timezone.utc) - timedelta(seconds=4)
            tool = {"id": "check", "title": "pytest", "kind": "execute", "status": "in_progress",
                    "output": "test_a PASSED\nAuthorization: Bearer synthetic-secret",
                    "rawInput": {"command": "private fixture argument"}}
            for row in rows:
                assert await store.update({**row, "status": "starting"}, "running", events=[
                    {"seq": 1, "kind": "running", "at": started.isoformat()},
                    {"seq": 2, "kind": "answer", "payload": {
                        "id": "comment", "kind": "commentary", "text": "Vou conferir a fonte.",
                        "content": "private fixture text",
                    }},
                    {"seq": 3, "kind": "tool_call", "payload": tool},
                ])
            turn = (await http.get(f"/api/v1/crew/tasks/{task}/execution")).json()["panel"]
            assert len(turn["activity"]) == 2
            for run in turn["activity"]:
                assert run["status"] == "running"
                assert datetime.fromisoformat(run["started_at"]) == started
                assert run["events"][-2]["payload"] == {
                    "id": "comment", "kind": "commentary", "text": "Vou conferir a fonte.",
                }
                recorded = run["events"][-1]["payload"]
                assert recorded["id"] == "check" and "test_a PASSED" in recorded["output"]
                assert "synthetic-secret" not in recorded["output"] and "rawInput" not in recorded

            for row in rows:
                assert await store.update({**row, "status": "running", "last_seq": 3}, "delivered",
                                          events=[{"seq": 4, "kind": "panel_answered",
                                                   "at": (started + timedelta(seconds=3)).isoformat()}],
                                          result={"answer": row["payload"]["step"]["provider"]})
                if row is rows[0]:
                    await panel.advance(store, join)
                    assert not joins
            await asyncio.gather(panel.advance(store, join), panel.advance(store, join))
            current = (await http.get(f"/api/v1/crew/tasks/{task}/execution")).json()
            assert current["panel"]["status"] == "delivered"
            assert current["panel"]["summary"] == "Síntese do Neo"
            history = current["panel"]["activity"]
            assert {run["provider"] for run in history} == {"claude", "codex", "neo"}
            for run in history:
                if run["provider"] != "neo":
                    assert datetime.fromisoformat(run["ended_at"]) - datetime.fromisoformat(run["started_at"]) == timedelta(seconds=3)
            assert joins == [{"claude": "claude", "codex": "codex"}]

            new = await http.post(route, json={**data, "submission_id": str(uuid4())})
            active = new.json()["id"]
            stopped = await http.post(f"/api/v1/crew/tasks/{active}/stop", json={"revision": 1})
            assert stopped.status_code == 202
            for row in await store.active():
                assert row["stop_requested"]
                assert not await store.claim(row, cfg)
                assert await store.update(row, "cancelled")
            await panel.advance(store, join)
            current = (await http.get(f"/api/v1/crew/tasks/{active}/execution")).json()
            assert current["panel"]["status"] == "cancelled"
            assert len(joins) == 1

            new = await http.post(route, json={**data, "submission_id": str(uuid4()), "agents": ["claude"]})
            active = new.json()["id"]
            row, = await store.active()
            assert await store.claim(row, cfg)
            assert await store.update({**row, "status": "starting"}, "delivered", result={"answer": "Claude"})
            joining, release = asyncio.Event(), asyncio.Event()

            async def blocked_join(*_, **__):
                joining.set()
                await release.wait()
                return "Síntese atrasada"

            worker = asyncio.create_task(panel.advance(store, blocked_join))
            try:
                await asyncio.wait_for(joining.wait(), timeout=2)
                turn = (await http.get(f"/api/v1/crew/tasks/{active}/execution")).json()["panel"]
                assert any(run["provider"] == "neo" and run["status"] == "running" for run in turn["activity"])
                stopped = await asyncio.wait_for(
                    http.post(f"/api/v1/crew/tasks/{active}/stop", json={"revision": 1}), timeout=2)
                assert stopped.status_code == 202
            finally:
                release.set()
                await worker
            current = (await http.get(f"/api/v1/crew/tasks/{active}/execution")).json()["panel"]
            assert current["status"] == "cancelled"
            assert current["summary"] is None
    finally:
        await db.dispose()


@pytest.mark.asyncio
async def test_panel_answer_requires_read_profile_and_zion_binding():
    assignment_id = uuid4()
    proof = {"zion_session_id": "ses_20261214_test", "base_sha": None, "tree_stopped": True,
             "provider_session_id": "external", "profile": "a" * 64, "answer": "Parecer"}
    row = {"id": assignment_id, "recipe": "panel_answer", "stop_requested": False,
           "payload": {"step": {"provider": "claude", "profile": proof["profile"]}}, "base_sha": None,
           "zion_domain": "demo"}

    async def record(*_):
        return {"domain": "demo", "agent": "claude_code", "agent_session_id": "external",
                "origin": f"crew:{assignment_id}", "status": "done"}

    zion = SimpleNamespace(chamar=record)
    assert (await panel.verify_answer(zion, row, proof))[0] == "delivered"
    assert (await panel.verify_answer(zion, row, {**proof, "profile": "b" * 64}))[0] == "partial"
    assert (await panel.verify_answer(zion, {**row, "zion_domain": "another"}, proof))[0] == "partial"
