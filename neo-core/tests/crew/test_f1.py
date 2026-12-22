import asyncio
import os
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text

from api.auth.principal import Principal, require_owner
from api.routes import crew
from core.crew.graph import TaskNode, validate_graph
from core.crew.store import CrewStore
from core.zion.cliente import ZionIndisponivel
from db.async_client import AsyncPostgresClient
from shared.ajustes import Crew, Zion


def test_graph_rejects_cycles_and_foreign_dependencies():
    agent, first, second = uuid4(), uuid4(), uuid4()
    validate_graph({first: TaskNode(agent)}, members={agent}, trust="owner", max_tasks=2)
    with pytest.raises(ValueError, match="circular"):
        validate_graph({first: TaskNode(agent, (second,)), second: TaskNode(agent, (first,))},
                       members={agent}, trust="owner", max_tasks=2)
    with pytest.raises(ValueError, match="mesma tarefa"):
        validate_graph({first: TaskNode(agent, (second,))}, members={agent}, trust="owner", max_tasks=2)


class FakeZion:
    available = True

    async def chamar(self, tool, args):
        if not self.available:
            raise ZionIndisponivel("fixture offline")
        if tool == "domain_list":
            return {"domains": [
                {"slug": "neo", "name": "Neo", "status": "active", "repos": [{"path": "/fixture"}]},
                {"slug": "homelab", "name": "Homelab", "status": "active", "repos": []},
                {"slug": "global", "name": "Global", "status": "active", "repos": []},
            ]}
        if tool == "memory_search":
            kind = args["kinds"][0]
            return {"results": [
                {"id": "local", "domain": "neo", "kind": kind, "title": kind, "status": "active"},
                {"id": "foreign", "domain": "global", "kind": kind, "title": "global"},
            ]}
        assert tool == "record_get" and args == {"id": "local"}
        return {"id": "local", "domain": "neo", "progress": {"summary": "1/9 verified"}}


@pytest.mark.asyncio
async def test_office_routes_on_postgres(monkeypatch):
    dsn = os.environ.get("CREW_F1_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F1_TEST_DSN com um Postgres descartável migrado.")
    db = AsyncPostgresClient(dsn)
    user, other = uuid4(), uuid4()
    principal = Principal(kind="device", user_id=user)
    config = Crew(enabled=True)
    zion = FakeZion()

    async def owners():
        return [user]

    monkeypatch.setattr(db, "list_user_ids", owners)
    monkeypatch.setattr(crew, "_db", db)
    monkeypatch.setattr(crew, "ClienteZion", lambda *_args, **_kw: zion)
    monkeypatch.setattr(crew, "ajustes", lambda: type("Settings", (), {"crew": config, "zion": Zion()})())
    app = FastAPI()
    app.include_router(crew.router)
    app.dependency_overrides[require_owner] = lambda: principal
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://fixture/api/v1/crew/",
        ) as client:
            assert (await client.get("status")).json() == {"enabled": True}
            sync = {"git_domains": ["neo", "global", "homelab", "unregistered"]}
            responses = await asyncio.gather(*(client.post("rooms/sync", json=sync) for _ in range(2)))
            assert all(response.status_code == 200 for response in responses)
            room, = (await client.get("rooms")).json()["rooms"]
            assert room["zion_domain"] == "neo"
            assert responses[0].json() == responses[1].json() == {"rooms": [room]}
            agents = (await client.get("agents")).json()["agents"]
            assert {agent["handle"] for agent in agents} == {"claude", "codex", "neo"}
            assert len((await client.get("accounts")).json()["accounts"]) == 2
            assert (await client.post("rooms", json={})).status_code == 422
            assert (await client.post("rooms", json={"domain": "absent"})).status_code == 422
            readonly = (await client.post("rooms", json={"domain": "homelab"})).json()
            assert readonly["settings"]["read_only"] is True

            panel = (await client.get(f"rooms/{room['id']}/zion")).json()
            assert panel["plan"][0]["progress"] == "1/9 verified"
            assert all(len(entries) == 1 and entries[0]["id"] == "local" for entries in panel.values())

            writer = next(agent["id"] for agent in agents if agent["handle"] == "claude")
            payload = {"submission_id": str(uuid4()), "agent_id": writer, "request": "Verificar fixture"}
            task_route = f"rooms/{room['id']}/tasks"
            assert (await client.post(task_route, json={**payload, "trust": "external"})).status_code == 422
            assert (await client.post(f"rooms/{readonly['id']}/tasks", json=payload)).status_code == 422
            results = await asyncio.gather(*(client.post(task_route, json=payload) for _ in range(2)))
            assert sorted(response.status_code for response in results) == [200, 201]
            assert results[0].json() == results[1].json()
            assert results[0].json()["status"] == "proposed"
            assert (await client.post(task_route, json={**payload, "request": "Mudou"})).status_code == 409
            assert (await client.get(task_route)).json() == {"tasks": [results[0].json()]}

            assert await CrewStore(db, other).tasks(room["id"]) == []
            assert await CrewStore(db, other).room(room["id"]) is None
            principal = Principal(kind="device", user_id=other)
            assert (await client.get("domains")).status_code == 403
            principal = Principal(kind="device", user_id=user)
            zion.available = False
            assert (await client.post("rooms/sync", json=sync)).status_code == 503
            assert len((await client.get("rooms")).json()["rooms"]) == 2
            config = Crew(enabled=False)
            assert (await client.get("status")).json() == {"enabled": False}
            assert (await client.post(task_route, json=payload)).status_code == 409
            assert (await client.get(task_route)).status_code == 200

        async with db.get_session() as session:
            assert (await session.execute(text("SELECT count(*) FROM crew_assignment "
                                               "WHERE user_id = :user"), {"user": user})).scalar_one() == 0
    finally:
        await db.dispose()
