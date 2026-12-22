import os
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI

from api.routes import crew
from core.crew import bot_models, bot_routines, panel
from core.crew.execution import ExecutionStore
from db.async_client import AsyncPostgresClient
from shared.ajustes import Crew


@pytest.mark.asyncio
@pytest.mark.parametrize("policy,decision,expected", [
    ("ask", "allow", "delivered"), ("ask", "deny", "failed"), ("automatic", None, "delivered"),
])
async def test_custom_neo_model_and_reserve_are_scoped_to_the_turn(monkeypatch, policy, decision, expected):
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com um Postgres descartável migrado.")
    db = AsyncPostgresClient(dsn)
    owner = ExecutionStore(db, uuid4())
    cfg = Crew(enabled=True)
    app = FastAPI()
    app.include_router(crew.router)
    app.dependency_overrides[crew.context] = lambda: crew.Context(owner, cfg, None, 10, None)
    primary = {"provider": "gateway", "model": "model-first", "effort": "medium"}
    reserve = {"provider": "gateway", "model": "model-second", "effort": None}
    calls = []

    async def options(provider, ctx):
        assert provider == "neo"
        return {"choices": [
            {**primary, "efforts": ["medium"]}, {**reserve, "efforts": []},
        ]}

    async def join(prompt, opinions, *, identity, choice, reserve=False):
        # Um bot criado com o cérebro do Neo só usa o modelo: fala em nome próprio, com as instruções no sistema.
        assert opinions is None and "Responda em tópicos." not in prompt
        assert identity["name"] == "Meu Neo" and identity["neo"] is False
        assert identity["instructions"] == "Responda em tópicos."
        calls.append((choice.model, reserve))
        if not reserve:
            raise ConnectionError("indisponível")
        return bot_models.ModelReply("Resposta", {"provider": choice.provider, "model": choice.model, "reserve": True})

    monkeypatch.setattr(crew, "_bot_models", options)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as http:
            config = {"name": "Meu Neo", "provider": "neo", "instructions": "Responda em tópicos.",
                      "models": {"primary": primary, "reserves": [reserve], "policy": policy}}
            invalid = await http.post("/api/v1/crew/bots", json={
                **config, "models": {**config["models"], "primary": {**primary, "effort": "invalid"}},
            })
            assert invalid.status_code == 422
            created = await http.post("/api/v1/crew/bots", json=config)
            assert created.status_code == 201, created.text
            bot = created.json()
            sent = await http.post("/api/v1/crew/direct/chat", json={
                "bot": bot["id"], "request": "Pergunta", "submission_id": str(uuid4()),
            })
            assert sent.status_code == 201, sent.text
            assert sent.json()["owner_agent_id"] == bot["id"]
            task_route = f"/api/v1/crew/tasks/{sent.json()['id']}/execution"
            await panel.advance(owner, join)
            if decision:
                assert (await http.get(task_route)).json()["panel"]["status"] == "asking"
                await panel.advance(owner, join)
                assert calls == [("model-first", False)]
                item, = (await http.get("/api/v1/crew/inbox")).json()["items"]
                assert item["kind"] == "question"
                reply = await http.post(f"/api/v1/crew/requests/{item['id']}/decide", json={
                    "revision": item["revision"], "decision": decision, "values": {"0": 0} if decision == "allow" else {},
                })
                assert reply.status_code == 200, reply.text
                await panel.advance(owner, join)
            result = (await http.get(task_route)).json()["panel"]
            assert result["status"] == expected
            if expected == "delivered":
                assert calls == [("model-first", False), ("model-second", True)]
                assert result["model"]["model"] == "model-second" and result["model"]["reserve"]
            else:
                assert calls == [("model-first", False)]
    finally:
        await db.dispose()


@pytest.mark.asyncio
async def test_provider_change_validates_model_and_routes_next_bot_turn(monkeypatch):
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com um Postgres descartável migrado.")
    db = AsyncPostgresClient(dsn)
    owner = ExecutionStore(db, uuid4())
    cfg = Crew(enabled=True, auto_assign_max_per_root=1)
    app = FastAPI()
    app.include_router(crew.router)
    app.dependency_overrides[crew.context] = lambda: crew.Context(owner, cfg, None, 10, "mac")
    neo = {"provider": "gateway", "model": "neo-test", "effort": None}
    claude = {"provider": "claude", "model": "claude-test", "effort": "high"}

    def selection(choice):
        return {"primary": choice, "reserves": [], "policy": "off"}

    async def options(provider, ctx):
        choice = {"neo": neo, "claude": claude}[provider]
        return {"choices": [{**choice, "efforts": ["high"] if provider == "claude" else []}]}

    async def inspect(device, operation, args):
        assert (device, operation, args["agents"]) == ("mac", "crew.panel.inspect", ["claude"])
        return {"base_sha": None, "profiles": {"claude": "a" * 64}}

    monkeypatch.setattr(crew, "_bot_models", options)
    monkeypatch.setattr(panel, "host_request", inspect)
    try:
        await owner.sync_rooms([{"slug": "config", "name": "Config"}, {"slug": "public", "name": "Public"}], set())
        config_room, public_room = await owner.rooms()
        builtin = next(agent for agent in await owner.agents() if agent["provider"] == "claude")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as http:
            path = "/api/v1/crew/bots"
            created = await http.post(path, json={"name": "Editor", "provider": "neo", "models": selection(neo)})
            assert created.status_code == 201, created.text
            bot = created.json()
            bot_id = UUID(bot["id"])
            await owner.set_room_agents(config_room["id"], [builtin["id"], bot_id], max_readers=1)
            await bot_routines.change_publication(owner, public_room["id"], bot_id, revision=1, max_readers=1)

            update = {"name": "Editor", "provider": "claude", "revision": 1, "models": selection(claude)}
            assert (await http.patch(f"{path}/{bot['id']}", json={**update, "models": selection(neo)})).status_code == 422
            assert (await http.patch(f"{path}/{bot['id']}", json=update)).status_code == 409
            await owner.set_room_agents(config_room["id"], [bot_id], max_readers=1)
            changed = await http.patch(f"{path}/{bot['id']}", json=update)
            assert changed.status_code == 200, changed.text
            saved = changed.json()
            assert (saved["id"], saved["handle"], saved["provider"]) == (bot["id"], bot["handle"], "claude")
            assert saved["spec"]["profile"]["models"] == selection(claude)
            published = await owner.room_agents(await owner.room(public_room["id"]))
            assert next(agent for agent in published if agent["id"] == bot_id)["provider"] == "neo"

            sent = await http.post("/api/v1/crew/direct/chat", json={
                "bot": bot["id"], "request": "Revise.", "submission_id": str(uuid4()),
            })
            assert sent.status_code == 201, sent.text
            assignment, = await owner.active()
            step = assignment["payload"]["step"]
            assert step["provider"] == "claude" and step["model_settings"] == selection(claude)

            switched = await http.patch(f"{path}/{bot['id']}", json={"name": "Editor", "provider": "codex", "revision": 2})
            assert switched.status_code == 200, switched.text
            assert switched.json()["spec"]["profile"]["models"] is None
    finally:
        await db.dispose()


@pytest.mark.asyncio
async def test_builtin_bot_can_switch_chat_provider_and_keep_its_execution_role(monkeypatch):
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com um Postgres descartável migrado.")
    db = AsyncPostgresClient(dsn)
    owner = ExecutionStore(db, uuid4())
    cfg = Crew(enabled=True)
    app = FastAPI()
    app.include_router(crew.router)
    app.dependency_overrides[crew.context] = lambda: crew.Context(owner, cfg, None, 10, "mac")
    domain = {"slug": "demo", "name": "Demo", "repos": []}
    model = {"provider": "codex", "model": "codex-test", "effort": "high"}
    selection = {"primary": model, "reserves": [], "policy": "off"}

    async def options(provider, ctx):
        assert provider == "codex"
        return {"choices": [{**model, "efforts": ["high"]}]}

    async def inspect(device, operation, args):
        assert (device, operation, args["agents"]) == ("mac", "crew.panel.inspect", ["codex"])
        return {"base_sha": None, "profiles": {"codex": "a" * 64}}

    async def domains(ctx):
        return [domain]

    monkeypatch.setattr(crew, "_bot_models", options)
    monkeypatch.setattr(crew, "_domain_list", domains)
    monkeypatch.setattr(panel, "host_request", inspect)
    try:
        await owner.sync_rooms([domain], set())
        room, = await owner.rooms()
        bot = next(agent for agent in await owner.agents() if agent["handle"] == "claude")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as http:
            route = f"/api/v1/crew/bots/{bot['id']}"
            chosen = await http.patch(route, json={"name": "Claude", "provider": "codex", "revision": 0, "models": selection})
            assert chosen.status_code == 200, chosen.text
            stored = chosen.json()
            assert stored["id"] == str(bot["id"])
            assert (stored["provider"], stored["spec"]["permission_profile"]) == ("claude", "writer")
            assert stored["spec"]["chat_provider"] == "codex"
            assert stored["spec"]["profile"]["models"] == selection
            assert "chat_instructions" not in stored["spec"]
            async with db.get_session() as session:
                members = {agent.id: agent for agent in await owner.members(session, room["id"])}
                assert members[bot["id"]].provider == "claude"

            mentioned = await http.post(f"/api/v1/crew/rooms/{room['id']}/chat", json={
                "submission_id": str(uuid4()), "targets": [str(bot["id"])], "request": "Revise isto.",
            })
            assert mentioned.status_code == 201, mentioned.text
            direct = await http.post("/api/v1/crew/direct/chat", json={
                "submission_id": str(uuid4()), "bot": str(bot["id"]), "request": "Olá.",
            })
            assert direct.status_code == 201, direct.text
            pending = await owner.active()
            assert len(pending) == 2
            for assignment in pending:
                assert assignment["agent_id"] == bot["id"]
                step = assignment["payload"]["step"]
                assert step["provider"] == "codex" and step["model_settings"] == selection
            for sent in (mentioned, direct):
                execution = await http.get(f"/api/v1/crew/tasks/{sent.json()['id']}/execution")
                assert execution.json()["panel"]["answers"][0]["provider"] == "codex"

            restored = await http.patch(route, json={"name": "Claude", "provider": "claude", "revision": 1})
            assert restored.status_code == 200, restored.text
            assert restored.json()["spec"]["chat_provider"] == "claude"
            assert restored.json()["spec"]["profile"]["models"] is None
    finally:
        await db.dispose()
