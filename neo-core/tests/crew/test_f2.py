import asyncio
import os
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text

from api.auth.principal import Principal, require_owner
from api.routes import crew
from core.crew import execution
from core.notifications.device_control import DeviceTimeout
from db.async_client import AsyncPostgresClient
from shared.ajustes import Crew, Zion


class Lab:
    def __init__(self):
        self.base = "a" * 40
        self.profile = "b" * 64
        self.starts = []
        self.gap = True
        self.stale = True
        self.stops = []

    def is_connected(self, device):
        return device == "test-mac"

    async def request(self, device, action, payload):
        assert self.is_connected(device)
        if action == "crew.inspect":
            return {"ok": True, "result": {"base_sha": self.base, "profile": self.profile}}
        if action == "crew.start":
            self.starts.append(payload)
            raise DeviceTimeout("ACK lost")
        if action == "crew.stop":
            self.stops.append(payload["assignment_id"])
        assert action in ("crew.stop", "crew.status")
        assert self.starts
        assignment = self.starts[-1]
        assert payload["assignment_id"] == assignment["assignment_id"]
        if action == "crew.stop":
            status = "cancelled"
        else:
            status = "candidate"
        self.checkpoint = "2000-01-01T00:00:00Z" if self.stale else execution.datetime.now(execution.timezone.utc).isoformat()
        events = [{"seq": i, "kind": kind} for i, kind in enumerate(("accepted", "running", status), 1)]
        if self.gap:
            events = events[1:]
        return {"ok": True, "result": {
            "status": status, "last_seq": 3, "events": [event for event in events if event["seq"] > payload["after"]],
            "result": {
                "base_sha": self.base, "head_sha": "c" * 40, "git_diff_check": True, "tree_stopped": True,
                "zion_session_id": "ses_20261214_abcd", "provider_session_id": "claude-fixture",
                "checkpoint_at": self.checkpoint, "worktree": "/fixture/current",
                "branch": "crew/" + assignment["task_id"],
                "answer": "Ajustei a entrega e conferi a alteração.",
            },
        }}

    async def chamar(self, tool, arguments):
        if tool == "domain_list":
            return {"domains": [{"slug": "forno-azul", "name": "Demo", "status": "active",
                                "repos": [{"name": "demo", "path": "/fixture/demo"}]}]}
        assert tool == "record_get" and arguments["id"] == "ses_20261214_abcd"
        return {"domain": "forno-azul", "agent": "claude_code", "agent_session_id": "claude-fixture",
                "origin": "crew:" + self.starts[-1]["task_id"], "status": "done",
                "checkpoints": [{"at": self.checkpoint, "type": "semantic", "verify": ["git diff --check"],
                                "done": ["Alteração concluída"]}]}


@pytest.mark.asyncio
async def test_approval_dispatch_ack_gap_checkpoint_and_stop(monkeypatch):
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com a migration F2 num Postgres descartável.")
    db = AsyncPostgresClient(dsn)
    user_id = uuid4()
    lab = Lab()
    cfg = Crew(enabled=True)

    async def owners():
        return [user_id]

    monkeypatch.setattr(db, "list_user_ids", owners)
    monkeypatch.setattr(crew, "_db", db)
    monkeypatch.setattr(crew, "ClienteZion", lambda *_args, **_kwargs: lab)
    monkeypatch.setattr(crew, "ajustes", lambda: SimpleNamespace(crew=cfg, zion=Zion()))
    monkeypatch.setattr(execution, "get_device_control_broadcaster", lambda: lab)
    app = FastAPI()
    app.include_router(crew.router)
    app.dependency_overrides[require_owner] = lambda: Principal(kind="device", user_id=user_id, device_id="test-mac")
    store = execution.ExecutionStore(db, user_id)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1/crew/") as http:
            room, = (await http.post("rooms/sync", json={"git_domains": ["forno-azul"]})).json()["rooms"]
            agents = (await http.get("agents")).json()["agents"]
            claude = next(agent for agent in agents if agent["handle"] == "claude")

            async def propose():
                result = await http.post(f"rooms/{room['id']}/tasks", json={
                    "submission_id": str(uuid4()), "agent_id": claude["id"], "request": "Ajustar a entrega",
                })
                assert result.status_code == 201, result.text
                return f"tasks/{result.json()['id']}/"

            async def approve(route):
                body = {"revision": 1, "repo": "demo"}
                previous = (await http.post(route + "preview", json=body)).json()
                base = lab.base
                lab.base = "f" * 40
                refused = await http.post(route + "approve", json={**body, "fingerprint": previous["fingerprint"]})
                assert refused.status_code == 409
                lab.base = base
                fresh = (await http.post(route + "preview", json=body)).json()
                response = await http.post(route + "approve", json={**body, "fingerprint": fresh["fingerprint"]})
                assert response.status_code == 202, response.text

            async def read(route):
                return (await http.get(route + "execution")).json()["assignment"]

            route = await propose()
            await execution.cycle(store, cfg, lab)
            assert not lab.starts and await read(route) is None
            await approve(route)
            await asyncio.gather(execution.cycle(store, cfg, lab), execution.cycle(store, cfg, lab))
            assert len(lab.starts) == 1 and (await read(route))["status"] == "unknown"

            restarted = execution.ExecutionStore(db, user_id)
            await execution.cycle(restarted, cfg, lab)
            assert (await read(route))["last_seq"] == 0
            lab.gap = False
            await execution.cycle(restarted, cfg, lab)
            assert (await read(route))["status"] == "running"
            lab.stale = False
            await execution.cycle(restarted, cfg, lab)
            await execution.cycle(restarted, cfg, lab)
            result = await read(route)
            assert result["status"] == "delivered"
            assert result["result"]["answer"] == "Ajustei a entrega e conferi a alteração."
            assert [event["seq"] for event in result["events"]] == [1, 2, 3]
            assert len(lab.starts) == 1

            route = await propose()
            await approve(route)
            assert (await http.post(route + "stop", json={"revision": 2})).status_code == 409
            assert (await http.post(route + "stop", json={"revision": 1})).status_code == 202
            await execution.cycle(store, cfg, lab)
            assert (await read(route))["status"] == "cancelled"
            assert len(lab.starts) == 1

            route = await propose()
            await approve(route)
            await execution.cycle(store, cfg, lab)
            await http.post(route + "stop", json={"revision": 1})
            await execution.cycle(store, cfg, lab)
            assert (await read(route))["status"] == "cancelled"
            assert len(lab.stops) == 1
    finally:
        await db.dispose()
