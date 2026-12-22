import asyncio
import json
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text

from api.routes import crew
from core.crew import panel
from core.crew.chat import room_handles
from core.crew.execution import ExecutionStore
from core.crew.store import TaskConflict
from db.async_client import AsyncPostgresClient
from shared.ajustes import Crew


def test_resolve_room_relay_only_for_an_explicit_request():
    from core.crew.chat import forwarded_message, resolve_relay

    neo = {"id": uuid4(), "name": "Neo", "handle": "neo", "spec": {}}
    claude = {"id": uuid4(), "name": "Claude", "handle": "claude", "spec": {}}
    editor = {"id": uuid4(), "name": "Editor Júnior", "handle": "bot-id",
              "spec": {"chat_instructions": "Revise o texto.", "chat_alias": "editor-antigo"}}
    assert resolve_relay("@neo o @claude já respondeu?", [neo, claude]) is None
    assert resolve_relay("@neo chama @claude de autor desta nota", [neo, claude]) is None
    assert resolve_relay("@neo chama Claude de autor desta nota", [neo, claude]) is None
    assert resolve_relay("@neo: peça ao @editor-junior para revisar", [neo, editor]).request == "revisar"
    assert resolve_relay("@neo:chame @claude e peça que ele revise", [neo, claude]).request == "revise"
    assert resolve_relay("@neo você pode perguntar ao @claude qual foi o placar?", [neo, claude]).request == "qual foi o placar?"
    assert resolve_relay("@neo chama o @claude e pergunta a ele qual foi o placar e depois me fala por aqui",
                         [neo, claude]).request == "qual foi o placar"
    assert resolve_relay("@claude chama o @neo pergunta o quem criou ele", [neo, claude]).request == "quem criou ele"
    assert resolve_relay("@neo chama Editor Junior e pergunta se o texto está claro", [neo, editor]).request == (
        "se o texto está claro"
    )
    assert forwarded_message("@neo chama o @claude e pergunta quando foi") == "e pergunta quando foi"
    assert resolve_relay("@neo chama o Claude pra conferir", [neo, claude]).recipient == claude
    alternate_neo = {**editor, "name": "Neo"}
    with pytest.raises(ValueError, match="Mais de um bot corresponde a Neo"):
        resolve_relay("@claude chama o Neo para conferir", [neo, claude, alternate_neo])
    with pytest.raises(ValueError, match="@codex não está"):
        resolve_relay("@neo chame @codex para revisar", [neo, claude])
    with pytest.raises(ValueError, match="outro bot"):
        resolve_relay("@neo chame @neo para revisar", [neo, claude])


def test_room_aliases_disambiguate_duplicate_and_reserved_names():
    first = {"id": UUID("aabbcc00-0000-4000-8000-000000000001"), "name": "Codex", "handle": "bot-1",
             "spec": {"chat_instructions": ""}}
    second = {**first, "id": UUID("aabbcc00-0000-4000-8000-000000000002"), "handle": "bot-2"}
    literal = {**first, "id": uuid4(), "name": "Codex aabbcc", "handle": "bot-3"}
    everyone = {"id": uuid4(), "name": "Todos", "handle": "neo", "spec": {}}
    codex = {"id": uuid4(), "name": "Codex", "handle": "codex", "spec": {}}
    assert room_handles([first, second, literal, everyone, codex]) == {
        f"codex--{first['id']}": first, f"codex--{second['id']}": second,
        "codex-aabbcc": literal, f"todos-{str(everyone['id'])[:6]}": everyone, "codex": codex,
    }


@pytest.mark.asyncio
async def test_bot_profile_updates_are_owner_scoped_and_keep_the_bot_identity():
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com as migrations da Oficina em um Postgres descartável.")
    db = AsyncPostgresClient(dsn)
    owner = ExecutionStore(db, uuid4())
    visitor = ExecutionStore(db, uuid4())
    cfg = Crew(enabled=True)
    app = FastAPI()
    app.include_router(crew.router)
    app.dependency_overrides[crew.context] = lambda: crew.Context(owner, cfg, None, 10, None)
    try:
        await owner.sync_rooms([{"slug": "demo", "name": "Demo"}], set())
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as http:
            path = "/api/v1/crew/bots"
            created = await http.post(path, json={"name": "Editor", "provider": "codex", "instructions": "Frases curtas."})
            assert created.status_code == 201
            bot = created.json()
            async with db.get_session() as session:
                await session.execute(text("""
                    UPDATE crew_agent SET spec = spec || '{"chat_alias": "editor"}'::jsonb
                    WHERE user_id = :user_id AND id = :bot_id
                """), {**owner.user, "bot_id": UUID(bot["id"])})
                await session.commit()
            profile = {"name": "Revisor", "title": "Revisa textos", "description": "Edita português.",
                       "instructions": "Use português.", "avatar": "book", "color": "green", "revision": 1}
            responses = await asyncio.gather(*[
                http.patch(f"{path}/{bot['id']}", json=profile) for _ in range(2)
            ])
            assert sorted(response.status_code for response in responses) == [200, 409]
            updated = next(response.json() for response in responses if response.status_code == 200)
            assert (updated["id"], updated["handle"], updated["provider"]) == (bot["id"], bot["handle"], bot["provider"])
            assert updated["name"] == "Revisor" and updated["spec"]["profile_revision"] == 2
            assert "chat_alias" not in updated["spec"]
            assert room_handles([updated]) == {"revisor": updated}
            assert updated["spec"]["profile"] == {k: v for k, v in profile.items() if k not in {"name", "revision"}}
            assert "Use português." in panel.chat_prompt("Revise.", [], updated)
            assert (await http.patch(f"{path}/{bot['id']}", json={**profile, "revision": 2, "color": "pink"})).status_code == 422

            neo = next(agent for agent in await owner.agents() if agent["provider"] == "neo")
            revised = await http.patch(f"{path}/{neo['id']}", json={"name": "Neo", "revision": 0, "instructions": "Seja breve."})
            assert revised.status_code == 200
            assert "chat_instructions" not in revised.json()["spec"]
            room, = await owner.rooms()
            assert neo["id"] in {agent["id"] for agent in await owner.room_agents(room)}
            chat = await http.post("/api/v1/crew/direct/chat", json={
                "submission_id": str(uuid4()), "bot": str(neo["id"]), "request": "Oi.",
            })
            assert chat.status_code == 201, chat.text

            async def answer(prompt, opinions, *, identity):
                # O bot do Neo é o próprio Neo, e as instruções dele vão no prompt de sistema.
                assert opinions is None and "Seja breve." not in prompt
                assert identity == {"id": str(neo["id"]), "name": "Neo", "neo": True, "instructions": "Seja breve."}
                assert "Seja breve." in panel.bot_identity.system_prompt(identity, synthesis=False)
                return "Olá."

            await panel.advance(owner, answer)
            task = await http.get(f"/api/v1/crew/tasks/{chat.json()['id']}/execution")
            assert task.json()["panel"]["summary"] == "Olá."

            app.dependency_overrides[crew.context] = lambda: crew.Context(visitor, cfg, None, 10, None)
            assert (await http.patch(f"{path}/{bot['id']}", json={**profile, "revision": 2})).status_code == 404
    finally:
        await db.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize(("requester", "requester_name"), [("claude", "Claude"), ("codex", "Codex")])
async def test_room_relay_returns_the_result_to_the_requester_and_survives_reload(monkeypatch, requester, requester_name):
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com as migrations da Oficina em um Postgres descartável.")
    db = AsyncPostgresClient(dsn)
    user = uuid4()
    owner = ExecutionStore(db, user)
    domains = [{"slug": "demo", "name": "Demo", "repos": []}]
    cfg = Crew(enabled=True)
    inspected = []
    neo_prompts = []

    async def list_domains(_):
        return domains

    async def inspect(device, action, args):
        inspected.append((device, action, args))
        fingerprints = {"claude": "a" * 64, "codex": "c" * 64}
        return {"base_sha": None, "profiles": {provider: fingerprints[provider] for provider in args["agents"]}}

    async def neo_answer(prompt, opinions, **_):
        assert opinions is None
        neo_prompts.append(prompt)
        if "Resultado da consulta:\n" in prompt:
            result = json.loads(prompt.split("Resultado da consulta:\n")[-1])
            assert result["agent"] == "Claude"
            if result["status"] == "timeout":
                assert result["answer"] is None
                return "Claude não respondeu dentro do prazo."
            assert result["answer"] == "8"
            return "Claude respondeu que a soma é 8."
        return "Fui criado por Daniel."

    monkeypatch.setattr(crew, "_domain_list", list_domains)
    monkeypatch.setattr(panel, "host_request", inspect)
    app = FastAPI()
    app.include_router(crew.router)
    app.dependency_overrides[crew.context] = lambda: crew.Context(owner, cfg, None, 10, "mac")

    try:
        await owner.sync_rooms(domains, set())
        room, = await owner.rooms()
        agents = {agent["provider"]: str(agent["id"]) for agent in await owner.agents()}
        path = f"/api/v1/crew/rooms/{room['id']}"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as http:
            forward = {"submission_id": str(uuid4()), "targets": [agents["neo"]],
                       "request": "@neo chama o @claude e pede para ele somar 4 + 4"}
            response = await http.post(f"{path}/chat", json=forward)
            assert response.status_code == 201, response.text
            assert response.json()["relay"] == {"from": "Neo", "to": "Claude"}
            assert response.json()["request"] == forward["request"]
            retry = await http.post(f"{path}/chat", json=forward)
            assert retry.status_code == 200 and retry.json() == response.json()
            assert inspected == [("mac", "crew.panel.inspect", {"agents": ["claude"], "domain": "demo", "repo": None})]
            row, = await owner.active()
            assert str(row["agent_id"]) == agents["claude"]
            assert row["payload"]["request"].endswith("Mensagem atual:\nsomar 4 + 4")
            execution_path = f"/api/v1/crew/tasks/{response.json()['id']}/execution"
            pending = (await http.get(execution_path)).json()["panel"]
            assert pending["forwarded_request"] == "somar 4 + 4"
            assert pending["consultation"] is None
            await panel.advance(owner, neo_answer)
            assert not neo_prompts
            assert await owner.claim(row, cfg)
            assert await owner.update({**row, "status": "starting"}, "delivered", result={"answer": "8"})
            await asyncio.gather(panel.advance(owner, neo_answer), panel.advance(ExecutionStore(db, user), neo_answer))
            assert len(neo_prompts) == 1
            assert forward["request"] in neo_prompts[0]
            execution = await http.get(execution_path)
            delivered = execution.json()["panel"]
            assert delivered["forwarded_request"] == "somar 4 + 4"
            assert delivered["consultation"]["agent"] == "Claude"
            assert delivered["consultation"]["answer"] == "8"
            assert delivered["summary"] == "Claude respondeu que a soma é 8."
            assert delivered["reply_author"] == {"id": agents["neo"], "name": "Neo", "provider": "neo"}
            async with db.get_session() as session:
                await session.execute(text("""
                    UPDATE crew_task SET approval = approval #- '{relay_flow,request}'
                    WHERE id = :task_id
                """), {"task_id": response.json()["id"]})
                await session.commit()
            assert (await http.get(execution_path)).json()["panel"] == delivered

            app.dependency_overrides[crew.context] = lambda: crew.Context(owner, cfg, None, 10, None)
            reverse_body = {
                "submission_id": str(uuid4()), "targets": [agents[requester]],
                "request": f"@{requester} chama o neo pergunta o quem criou ele",
            }
            assert (await http.post(f"{path}/chat", json=reverse_body)).status_code == 403
            app.dependency_overrides[crew.context] = lambda: crew.Context(owner, cfg, None, 10, "mac")
            reverse = await http.post(f"{path}/chat", json=reverse_body)
            assert reverse.status_code == 201, reverse.text
            assert reverse.json()["relay"] == {"from": requester_name, "to": "Neo"}
            assert inspected[-1] == ("mac", "crew.panel.inspect", {"agents": [requester], "domain": "demo", "repo": None})
            assert await owner.active() == []
            await asyncio.gather(panel.advance(owner, neo_answer), panel.advance(ExecutionStore(db, user), neo_answer))
            assert len(neo_prompts) == 2 and neo_prompts[1].endswith("Mensagem atual:\nquem criou ele")
            row, = await owner.active()
            assert str(row["agent_id"]) == agents[requester]
            result = json.loads(row["payload"]["request"].split("Resultado da consulta:\n")[-1])
            assert result["agent"] == "Neo" and result["answer"] == "Fui criado por Daniel."
            await panel.advance(ExecutionStore(db, user), neo_answer)
            assert len(neo_prompts) == 2 and len(await owner.active()) == 1
            assert await owner.claim(row, cfg)
            final_reply = "Neo disse que foi criado por Daniel."
            assert await owner.update({**row, "status": "starting"}, "delivered", result={"answer": final_reply})
            await panel.advance(owner, neo_answer)
            execution = await http.get(f"/api/v1/crew/tasks/{reverse.json()['id']}/execution")
            delivered = execution.json()["panel"]
            assert delivered["forwarded_request"] == "quem criou ele"
            assert delivered["summary"] == final_reply
            assert delivered["reply_author"] == {"id": agents[requester], "name": requester_name, "provider": requester}
            async with db.get_session() as session:
                history = await panel.chat_history(owner, session, room["id"], None)
            assert history[-1]["respostas"] == [
                {"bot_id": agents[requester], "nome": requester_name, "texto": final_reply},
            ]
            persisted = (await http.get(f"{path}/tasks")).json()["tasks"]
            assert [task["relay"] for task in persisted] == [
                {"from": requester_name, "to": "Neo"}, {"from": "Neo", "to": "Claude"},
            ]
            timed_out = await http.post(f"{path}/chat", json={**forward, "submission_id": str(uuid4())})
            assert timed_out.status_code == 201, timed_out.text
            row, = await owner.active()
            assert await owner.claim(row, cfg)
            assert await owner.update({**row, "status": "starting"}, "unknown")
            async with db.get_session() as session:
                await session.execute(text("UPDATE crew_assignment SET deadline = :deadline WHERE id = :id"), {
                    "id": row["id"], "deadline": datetime.now(timezone.utc) - timedelta(seconds=1),
                })
                await session.commit()
            await panel.advance(owner, neo_answer)
            execution = await http.get(f"/api/v1/crew/tasks/{timed_out.json()['id']}/execution")
            expired = execution.json()["panel"]
            assert expired["status"] == "partial"
            assert expired["forwarded_request"] == "somar 4 + 4"
            assert expired["consultation"]["status"] == "timeout"
            assert expired["summary"] == "Claude não respondeu dentro do prazo."
            late, = await owner.active()
            assert late["stop_requested"] and not await owner.update(late, "delivered", result={"answer": "8"}, before_stop=True)
            assert await owner.update(late, "cancelled")

            interrupted = await http.post(f"{path}/chat", json={**forward, "submission_id": str(uuid4())})
            assert interrupted.status_code == 201, interrupted.text
            row, = await owner.active()
            assert await owner.claim(row, cfg)
            assert await owner.update({**row, "status": "starting"}, "delivered", result={"answer": "8"})
            joining, release = asyncio.Event(), asyncio.Event()

            async def delayed_neo_reply(*_, **__):
                joining.set()
                await release.wait()
                return "Esta resposta chegou depois do cancelamento."

            worker = asyncio.create_task(panel.advance(owner, delayed_neo_reply))
            try:
                await asyncio.wait_for(joining.wait(), timeout=2)
                stopped = await http.post(f"/api/v1/crew/tasks/{interrupted.json()['id']}/stop", json={"revision": 1})
                assert stopped.status_code == 202
            finally:
                release.set()
                await worker
            execution = await http.get(f"/api/v1/crew/tasks/{interrupted.json()['id']}/execution")
            assert execution.json()["panel"]["status"] == "cancelled"
            assert execution.json()["panel"]["summary"] is None

            await http.patch(f"{path}/bots", json={"bots": [agents["neo"]]})
            blocked = await http.post(f"{path}/chat", json={**forward, "submission_id": str(uuid4())})
            assert blocked.status_code == 422 and "@claude" in blocked.json()["detail"]
    finally:
        await db.dispose()


@pytest.mark.asyncio
async def test_room_relay_external_requester_uses_its_profile_and_gets_consultation_failure(monkeypatch):
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com as migrations da Oficina em um Postgres descartável.")
    db = AsyncPostgresClient(dsn)
    owner = ExecutionStore(db, uuid4())
    cfg = Crew(enabled=True)
    domains = [{"slug": "demo", "name": "Demo", "repos": []}]

    async def list_domains(_):
        return domains

    async def inspect(_, action, args):
        assert action == "crew.panel.inspect" and args["agents"] == ["claude", "codex"]
        return {"base_sha": None, "profiles": {"claude": "a" * 64, "codex": "c" * 64}}

    async def unexpected_neo(*_, **__):
        pytest.fail("As etapas deste repasse pertencem ao Claude e ao Codex.")

    monkeypatch.setattr(crew, "_domain_list", list_domains)
    monkeypatch.setattr(panel, "host_request", inspect)
    app = FastAPI()
    app.include_router(crew.router)
    app.dependency_overrides[crew.context] = lambda: crew.Context(owner, cfg, None, 10, "mac")

    try:
        await owner.sync_rooms(domains, set())
        room, = await owner.rooms()
        builtin = {agent["provider"]: str(agent["id"]) for agent in await owner.agents()}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as http:
            room_path = f"/api/v1/crew/rooms/{room['id']}"
            bot = (await http.post("/api/v1/crew/bots", json={
                "name": "Editor técnico", "provider": "codex", "instructions": "Explique em uma frase.",
            })).json()
            assert (await http.patch(f"{room_path}/bots", json={"bots": [bot["id"], builtin["claude"]]})).status_code == 200
            sent = await http.post(f"{room_path}/chat", json={
                "submission_id": str(uuid4()), "targets": [bot["id"]],
                "request": "@editor-tecnico peça ao @claude para revisar o resumo",
            })
            assert sent.status_code == 201, sent.text
            consultation, = await owner.active()
            assert consultation["payload"]["step"]["provider"] == "claude"
            assert await owner.claim(consultation, cfg)
            assert await owner.update({**consultation, "status": "starting"}, "failed", result={"reason": "Claude indisponível."})
            await panel.advance(owner, unexpected_neo)
            response, = await owner.active()
            assert str(response["agent_id"]) == bot["id"]
            assert response["payload"]["step"]["profile"] == "c" * 64
            prompt = response["payload"]["request"]
            assert "Explique em uma frase." in prompt
            result = json.loads(prompt.split("Resultado da consulta:\n")[-1])
            assert result["status"] == "failed" and result["reason"] == "Claude indisponível."
            assert await owner.claim(response, cfg)
            assert await owner.update({**response, "status": "starting"}, "delivered",
                                      result={"answer": "Não consegui revisar com Claude."})
            await panel.advance(owner, unexpected_neo)
            task_id = sent.json()["id"]
            execution = (await http.get(f"/api/v1/crew/tasks/{task_id}/execution")).json()["panel"]
            assert execution["status"] == "partial"
            assert execution["reply_author"] == {"id": bot["id"], "name": "Editor técnico", "provider": "codex"}
            assert execution["summary"] == "Não consegui revisar com Claude."

            sent = await http.post(f"{room_path}/chat", json={
                "submission_id": str(uuid4()), "targets": [bot["id"]],
                "request": "@editor-tecnico peça ao @claude para revisar outro resumo",
            })
            assert sent.status_code == 201, sent.text
            consultation, = await owner.active()
            assert await owner.claim(consultation, cfg)
            assert await owner.update({**consultation, "status": "starting"}, "delivered", result={"answer": "Resumo conferido."})

            async def unavailable_account(_, provider):
                assert provider == "codex"
                raise TaskConflict("A conta Codex do Mac está indisponível.")

            monkeypatch.setattr(owner, "account", unavailable_account)
            await panel.advance(owner, unexpected_neo)
            assert await owner.active() == []
            execution = (await http.get(f"/api/v1/crew/tasks/{sent.json()['id']}/execution")).json()["panel"]
            assert execution["status"] == "partial"
            assert execution["consultation"]["answer"] == "Resumo conferido."
            assert execution["summary"] is None and "conta Codex" in execution["reason"]
    finally:
        await db.dispose()


@pytest.mark.asyncio
async def test_room_settings_and_history_isolate_room_chat(monkeypatch):
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com as migrations da Oficina em um Postgres descartável.")
    db = AsyncPostgresClient(dsn)
    owner = ExecutionStore(db, uuid4())
    other = ExecutionStore(db, uuid4())
    domains = [{"slug": "demo", "name": "Demo", "repos": [{"name": "demo", "path": "/fixture"}]}]
    cfg = Crew(enabled=True)
    prompts = []

    async def list_domains(_):
        return domains

    async def inspect(device, action, args):
        assert args["agents"] == ["claude"]
        return {"base_sha": None, "profiles": {"claude": "a" * 64}}

    async def answer(prompt, _, **__):
        prompts.append(prompt)
        return "Resposta do Neo"

    async def summarize(_, __, ___, previous, history):
        assert previous == ""
        assert [turn["mensagem"] for turn in history] == ["Segunda conversa", "Parecer na segunda conversa"]
        assert [(reply["nome"], reply["texto"]) for reply in history[1]["respostas"]] == [("Claude", "Parecer do Claude")]
        assert [(reply["nome"], reply["texto"]) for reply in history[0]["respostas"]] == [("Neo", "Resposta do Neo")]
        return "Resumo exclusivo da sala"

    monkeypatch.setattr(crew, "_domain_list", list_domains)
    monkeypatch.setattr(panel, "host_request", inspect)
    monkeypatch.setattr(panel, "summarize_chat", summarize)
    app = FastAPI()
    app.state.ai_service = SimpleNamespace(llm=object())
    app.include_router(crew.router)
    app.dependency_overrides[crew.context] = lambda: crew.Context(owner, cfg, None, 10, "mac")

    try:
        await owner.sync_rooms(domains, {"demo"})
        await other.sync_rooms(domains, set())
        room, = await owner.rooms()
        other_room, = await other.rooms()
        agents = {agent["provider"]: str(agent["id"]) for agent in await owner.agents()}
        route = f"/api/v1/crew/rooms/{room['id']}"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as http:
            async def send(message, **kwargs):
                body = {"submission_id": str(uuid4()), "request": message, **kwargs}
                response = await http.post(f"{route}/chat", json=body)
                assert response.status_code == 201, response.text
                return response.json(), body

            assert (await http.patch(f"/api/v1/crew/rooms/{other_room['id']}/settings", json={"name": "X"})).status_code == 404
            assert (await http.patch(f"{route}/settings", json={"default_repo": "outro"})).status_code == 422
            saved = await http.patch(f"{route}/settings", json={
                "name": "Projeto", "title": "Escrita", "icon": "book", "instructions": "Escreva em português.",
                "memory_enabled": True, "memories": ["Preferência exclusiva da sala"], "bots": [agents["claude"], agents["neo"]],
                "default_repo": "demo",
            })
            assert saved.status_code == 200, saved.text
            await owner.sync_rooms(domains, {"demo"})
            configured, = await owner.rooms()
            assert configured["name"] == "Projeto"
            assert configured["settings"]["read_only"] is False
            assert configured["settings"]["bot_ids"] == [agents["claude"], agents["neo"]]
            assert configured["settings"]["default_repo"] == "demo"

            first, first_body = await send("Primeira conversa")
            assert (await http.post(f"{route}/history", json={"action": "delete"})).status_code == 409
            assert (await http.post(f"{route}/history", json={"action": "compact"})).status_code == 409
            await panel.advance(owner, answer)
            assert "Escreva em português." in prompts[-1]
            assert "Preferência exclusiva da sala" in prompts[-1]

            await send("Conversa direta", bot=agents["neo"])
            await panel.advance(owner, answer)
            assert "Preferência exclusiva da sala" not in prompts[-1]
            assert "Primeira conversa" not in prompts[-1]

            reset = await http.post(f"{route}/history", json={"action": "new"})
            assert reset.status_code == 200, reset.text
            listed = (await http.get(f"{route}/tasks")).json()["tasks"]
            assert [item["id"] for item in listed] == [first["id"]]
            await send("Segunda conversa")
            await panel.advance(owner, answer)
            assert "Primeira conversa" not in prompts[-1]
            await send("Parecer na segunda conversa", targets=[agents["claude"]])
            row, = await owner.active()
            assert "Escreva em português." in row["payload"]["request"]
            assert "Segunda conversa" in row["payload"]["request"]
            assert await owner.claim(row, cfg)
            assert await owner.update({**row, "status": "starting"}, "delivered", result={"answer": "Parecer do Claude"})
            await panel.advance(owner, answer)

            compacted = await http.post(f"{route}/history", json={"action": "compact"})
            assert compacted.status_code == 200, compacted.text
            await send("Próximo turno")
            await panel.advance(owner, answer)
            assert "Resumo exclusivo da sala" in prompts[-1]
            assert "Parecer do Claude" not in prompts[-1]

            task = await http.post(f"{route}/tasks", json={
                "agent_id": agents["claude"], "submission_id": str(uuid4()), "request": "Proposta preservada",
            })
            assert task.status_code == 201, task.text
            removed = await http.post(f"{route}/history", json={"action": "delete"})
            assert removed.status_code == 200, removed.text
            assert removed.json()["settings"]["chat_context"]["summary"] == ""
            assert removed.json()["settings"]["memories"] == ["Preferência exclusiva da sala"]
            listed = (await http.get(f"{route}/tasks")).json()["tasks"]
            assert [item["id"] for item in listed] == [task.json()["id"]]
            assert (await http.get(f"/api/v1/crew/tasks/{first['id']}/execution")).status_code == 404
            assert (await http.post(f"{route}/chat", json=first_body)).status_code == 409
            assert len((await http.get(f"{route}/tasks", params={"bot": agents["neo"]})).json()["tasks"]) == 1

            assert (await http.patch(f"{route}/settings", json={"memory_enabled": False})).status_code == 200
            await send("Depois da exclusão")
            await panel.advance(owner, answer)
            assert "Resumo exclusivo da sala" not in prompts[-1]
            assert "Preferência exclusiva da sala" not in prompts[-1]
    finally:
        await db.dispose()


@pytest.mark.asyncio
async def test_chat_bot_keeps_its_profile_and_history_out_of_room_turns(monkeypatch):
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com as migrations da Oficina em um Postgres descartável.")

    db = AsyncPostgresClient(dsn)
    owner = ExecutionStore(db, uuid4())
    other = ExecutionStore(db, uuid4())
    domains = [{"slug": "demo", "name": "Demo", "repos": []}]
    cfg = Crew(enabled=True)

    async def list_domains(_):
        return domains

    async def inspect(device, action, args):
        assert (device, action, args["domain"], args["repo"]) == ("mac", "crew.panel.inspect", "demo", None)
        return {"base_sha": None, "profiles": {agent: "a" * 64 for agent in args["agents"]}}

    async def answer_neo(prompt, opinions, **_):
        assert opinions is None
        assert "Olá, Neo" in prompt
        assert "Texto privado" not in prompt
        return "Resposta do Neo"

    monkeypatch.setattr(crew, "_domain_list", list_domains)
    monkeypatch.setattr(panel, "host_request", inspect)
    app = FastAPI()
    app.include_router(crew.router)
    app.dependency_overrides[crew.context] = lambda: crew.Context(owner, cfg, None, 10, "mac")

    try:
        await owner.sync_rooms(domains, set())
        await other.sync_rooms(domains, set())
        room, other_room = (await owner.rooms())[0], (await other.rooms())[0]
        route = f"/api/v1/crew/rooms/{room['id']}"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as http:
            created = await http.post("/api/v1/crew/bots", json={
                "name": "Parceiro de escrita", "provider": "claude", "instructions": "Responda com frases curtas",
            })
            assert created.status_code == 201
            bot = created.json()
            first = {"submission_id": str(uuid4()), "request": "Texto privado", "bot": bot["id"]}
            sent = await http.post(f"{route}/chat", json=first)
            assert sent.status_code == 201
            assert (await http.post(f"{route}/chat", json=first)).json() == sent.json()
            assert (await http.post(f"{route}/tasks", json={
                "agent_id": bot["id"], "submission_id": str(uuid4()), "request": "Proposta de execução",
            })).status_code == 422
            row, = await owner.active()
            assert str(row["agent_id"]) == bot["id"]
            assert "Responda com frases curtas" in row["payload"]["request"]
            assert row["payload"]["step"]["provider"] == "claude"
            assert await owner.claim(row, cfg)
            assert await owner.update({**row, "status": "starting"}, "delivered", result={"answer": "Resposta privada"})
            await panel.advance(owner, answer_neo)

            next_turn = await http.post(f"{route}/chat", json={
                **first, "submission_id": str(uuid4()), "request": "Pode explicar?",
            })
            assert next_turn.status_code == 201
            row, = await owner.active()
            assert "Resposta privada" in row["payload"]["request"]
            assert "Pode explicar?" in row["payload"]["request"]
            assert len((await http.get(f"{route}/tasks", params={"bot": bot["id"]})).json()["tasks"]) == 2
            assert (await http.get(f"{route}/tasks")).json()["tasks"] == []

            group = await http.post(f"{route}/chat", json={"submission_id": str(uuid4()), "request": "Olá, Neo"})
            assert group.status_code == 201
            await panel.advance(owner, answer_neo)
            result = await http.get(f"/api/v1/crew/tasks/{group.json()['id']}/execution")
            assert result.json()["panel"]["summary"] == "Resposta do Neo"
            assert len((await http.get(f"{route}/tasks")).json()["tasks"]) == 1

            app.dependency_overrides[crew.context] = lambda: crew.Context(other, cfg, None, 10, "mac")
            denied = await http.post(f"/api/v1/crew/rooms/{other_room['id']}/chat", json=first)
            assert denied.status_code == 404
    finally:
        await db.dispose()


@pytest.mark.asyncio
async def test_direct_chat_without_zion_and_editable_room_roster(monkeypatch):
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com as migrations da Oficina em um Postgres descartável.")
    db = AsyncPostgresClient(dsn)
    owner = ExecutionStore(db, uuid4())
    domains = [{"slug": "demo", "name": "Demo", "repos": []}]
    cfg = Crew(enabled=True)
    inspected = []
    grants = {}

    async def list_domains(_):
        assert inspected, "A conversa sem contexto deve dispensar até a lista de domínios."
        return domains

    async def inspect(device, action, args):
        assert device == "mac" and action == "crew.panel.inspect"
        inspected.append(args)
        return {"base_sha": None, "profiles": {agent: "a" * 64 for agent in args["agents"]}, "bot_host_grants": grants}

    async def no_neo(*_, **__):
        pytest.fail("O Neo não foi escolhido para responder a essas mensagens.")

    monkeypatch.setattr(crew, "_domain_list", list_domains)
    monkeypatch.setattr(panel, "host_request", inspect)
    app = FastAPI()
    app.include_router(crew.router)
    app.dependency_overrides[crew.context] = lambda: crew.Context(owner, cfg, None, 10, "mac")

    try:
        await owner.sync_rooms(domains, set())
        room, = await owner.rooms()
        route = f"/api/v1/crew/rooms/{room['id']}"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as http:
            async def create(name, instructions):
                response = await http.post("/api/v1/crew/bots", json={
                    "name": name, "provider": "claude", "instructions": instructions,
                })
                assert response.status_code == 201
                return response.json()["id"]

            editor = await create("Editor", "Revise o estilo.")
            tester = await create("Testador", "Cheque a clareza.")
            revision = str(uuid4())
            grants[editor] = {"provider": "claude", "revision": revision}
            grants[tester] = {"provider": "codex", "revision": str(uuid4())}
            editor_access = {"bot": editor, "revision": revision}
            direct = await http.post("/api/v1/crew/direct/chat", json={
                "bot": editor, "submission_id": str(uuid4()), "request": "Pergunta privada sem sala",
            })
            assert direct.status_code == 201, direct.text
            assert inspected == [{"domain": None, "repo": None, "agents": ["claude"]}]
            row, = await owner.active()
            assert row["payload"]["step"]["domain"] is None and row["payload"]["repo"] is None
            assert row["payload"]["step"]["full_access"] == editor_access
            assert "em modo de leitura" not in row["payload"]["request"]
            proof = {"tree_stopped": True, "base_sha": None, "profile": "a" * 64,
                     "provider_session_id": "local", "zion_session_id": None, "answer": "Resposta sem contexto"}
            assert (await panel.verify_answer(None, row, proof))[0] == "partial"
            proof["full_access"] = True
            assert (await panel.verify_answer(None, row, {**proof, "zion_session_id": "ses_20261214_other"}))[0] == "partial"
            status, result = await panel.verify_answer(None, row, proof)
            assert status == "delivered"
            assert await owner.claim(row, cfg)
            assert await owner.update({**row, "status": "starting"}, status, result=result)
            await panel.advance(owner, no_neo)

            listed = await http.get("/api/v1/crew/direct/tasks", params={"bot": editor})
            assert listed.json()["tasks"][0]["id"] == direct.json()["id"]
            assert (await http.get(f"{route}/tasks", params={"bot": editor})).json()["tasks"] == []
            assert len((await http.get("/api/v1/crew/rooms")).json()["rooms"]) == 1

            patch = await http.patch(f"{route}/bots", json={"bots": [editor, tester]})
            assert patch.status_code == 200
            await owner.sync_rooms(domains, set())
            configured, = await owner.rooms()
            assert configured["settings"]["bot_ids"] == [editor, tester]
            named = await http.post(f"{route}/chat", json={
                "targets": [editor, tester], "submission_id": str(uuid4()), "request": "O que podemos melhorar?",
            })
            assert named.status_code == 201, named.text
            assert inspected[-1]["agents"] == ["claude"]
            rows = await owner.active()
            assert {str(row["agent_id"]) for row in rows} == {editor, tester}
            for row in rows:
                prompt = row["payload"]["request"]
                expected = editor_access if str(row["agent_id"]) == editor else None
                assert row["payload"]["step"].get("full_access") == expected
                assert ("em modo de leitura" in prompt) == (expected is None)
                assert "Pergunta privada" not in prompt
                assert ("Revise o estilo." in prompt) == (str(row["agent_id"]) == editor)
                assert ("Cheque a clareza." in prompt) == (str(row["agent_id"]) == tester)
                assert await owner.claim(row, cfg)
                assert await owner.update({**row, "status": "starting"}, "delivered", result={"answer": "Parecer"})
            await panel.advance(owner, no_neo)
            execution = (await http.get(f"/api/v1/crew/tasks/{named.json()['id']}/execution")).json()
            assert {item["name"] for item in execution["panel"]["answers"]} == {"Editor", "Testador"}

            await http.patch(f"{route}/bots", json={"bots": [tester]})
            removed = await http.post(f"{route}/chat", json={
                "targets": [editor], "submission_id": str(uuid4()), "request": "Pode responder?",
            })
            assert removed.status_code == 422
            assert (await http.get(f"{route}/tasks")).json()["tasks"][0]["id"] == named.json()["id"]
    finally:
        await db.dispose()
