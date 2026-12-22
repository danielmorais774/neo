import asyncio
import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text

from api.routes import crew
from core.crew.execution import ExecutionStore
from db.async_client import AsyncPostgresClient
from shared.ajustes import Crew


@pytest.mark.asyncio
async def test_mcp_scopes_retries_quota_and_revocation(monkeypatch):
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com a migration F7 em um Postgres descartável.")
    db = AsyncPostgresClient(dsn)
    owner = uuid4()
    cfg = Crew(enabled=True, delegation_enabled=True, active_per_room=3, poll_interval_s=0.01)
    monkeypatch.setattr(db, "list_user_ids", _owners(owner))
    monkeypatch.setattr(crew, "_db", db)
    monkeypatch.setattr(crew, "ajustes", lambda: SimpleNamespace(crew=cfg))
    store = ExecutionStore(db, owner)
    app = FastAPI()
    app.include_router(crew.router)

    async def start(session, task, agent, approval, device):
        deadline = datetime.now(timezone.utc) + timedelta(minutes=5)
        token = secrets.token_urlsafe(32)
        assignment_id = await store.queue(session, agent, 1, {
            "task_id": str(task), "revision": 1, "repo": {"name": "demo", "domain": "demo"},
            "approval": approval, "delegation": True,
        }, device, deadline)
        await session.execute(text("""
            UPDATE crew_assignment SET status = 'running', mcp_token_hash = :hash
            WHERE id = :id AND user_id = :user_id
        """), {**store.user, "hash": hashlib.sha256(token.encode()).hexdigest(), "id": assignment_id})
        return token, assignment_id

    try:
        await store.sync_rooms([{"slug": "demo", "name": "Demo"}], {"demo"})
        room = (await store.rooms())[0]
        approval = {"base_sha": "a" * 40}
        async with db.get_session() as session:
            members = await store.members(session, room["id"])
            coder = next(agent for agent in members if agent.provider == "claude")
        roots = []
        for index in range(2):
            task, _ = await store.propose(room, agent_id=coder.id, submission_id=uuid4(),
                                          request=f"Root {index}", trust="owner", max_tasks=8)
            async with db.get_session() as session:
                await session.execute(text("""
                    UPDATE crew_task SET status = 'starting' WHERE user_id = :user_id AND id = :id
                """), {**store.user, "id": task["id"]})
                token, assignment = await start(session, task["id"], coder, approval, "mac")
                await session.commit()
            roots.append((task["id"], token, assignment))
        root, writer, writer_id = roots[0]
        _, other, _ = roots[1]
        url = "/api/v1/crew/mcp"

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
            async def rpc(token, method, params=None):
                return await client.post(url, headers={"Authorization": f"Bearer {token}"}, json={
                    "jsonrpc": "2.0", "id": 1, "method": method, "params": params or {},
                })

            async def call(token, name, **args):
                response = await rpc(token, "tools/call", {"name": name, "arguments": args})
                assert response.status_code == 200, response.text
                message = response.json()["result"]
                return message.get("structuredContent") if not message.get("isError") else message["content"][0]["text"]

            assert (await rpc("x" * 43, "tools/list")).status_code == 401
            assert len((await rpc(writer, "tools/list")).json()["result"]["tools"]) == 4
            request_id = str(uuid4())
            first = await call(writer, "crew_assign", agent="@codex", question="Qual é o valor?", request_id=request_id)
            assert first == await call(writer, "crew_assign", agent="@codex", question="Qual é o valor?", request_id=request_id)
            assert isinstance(await call(writer, "crew_assign", agent="@codex", question="Outro pedido", request_id=request_id), str)
            task_id = first["task_id"]
            assert "fora do escopo" in await call(other, "crew_result", task_id=task_id)
            assert "revisor atribuído" in await call(writer, "crew_reply", answer="Resposta de outro agente")
            active = await store.active()
            child = next(row for row in active if str(row["task_id"]) == task_id)
            child_token = secrets.token_urlsafe(32)
            assert await store.claim(child, cfg, token_hash=hashlib.sha256(child_token.encode()).hexdigest())
            assert "Profundidade" in await call(child_token, "crew_assign", agent="@codex",
                                                 question="Subconsulta", request_id=str(uuid4()))
            concurrent = await asyncio.gather(*(call(writer, "crew_assign", agent="@codex",
                                                      question=f"Pergunta {i}", request_id=str(uuid4()))
                                                for i in range(8)))
            assert sum(isinstance(item, dict) for item in concurrent) == 7
            assert sum("limite" in item for item in concurrent if isinstance(item, str)) == 1

            assert (await call(writer, "crew_result", task_id=task_id))["reply"] is None
            pending = asyncio.create_task(call(writer, "crew_result", task_id=task_id, wait_s=3))
            assert await call(child_token, "crew_reply", answer="Oito") == {"recorded": True}
            assert "já recebeu" in await call(child_token, "crew_reply", answer="Sobreposição")
            assert (await call(writer, "crew_result", task_id=task_id))["reply"] is None
            row = {**child, "status": "starting"}
            assert await store.update(row, "delivered", result={"reply": "Oito"})
            assert (await pending)["reply"] == "Oito"
            assert (await rpc(child_token, "tools/list")).status_code == 401
            assert await store.request_stop(root, 1)
            assert (await rpc(writer, "tools/list")).status_code == 401
            assert all(row["stop_requested"] for row in await store.active()
                       if row["id"] == writer_id or row["recipe"] == "consultation")
            assert (await client.delete(url, headers={"Authorization": f"Bearer {other}"})).status_code == 204
            assert (await rpc(other, "tools/list")).status_code == 401
    finally:
        await db.dispose()


def _owners(owner):
    async def owners():
        return [owner]
    return owners
