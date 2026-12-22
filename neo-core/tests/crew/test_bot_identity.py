import json
import os
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from api.routes import crew
from core.crew import panel
from core.crew.bot_identity import neo_identity, snapshot, system_prompt
from core.crew.execution import ExecutionStore
from db.async_client import AsyncPostgresClient
from shared.ajustes import Crew

PERSONA = "Você é o Neo."


def _bot(handle, provider, **profile):
    return {"id": uuid4(), "handle": handle, "name": "Bot", "provider": provider, "spec": {"profile": profile}}


def test_only_the_neo_bot_is_the_neo_unless_the_profile_says_otherwise():
    assert neo_identity(_bot("neo", "neo"))
    assert not neo_identity(_bot("bot-1", "neo"))
    assert not neo_identity({**_bot("claude", "claude"), "spec": {"chat_provider": "neo", "profile": {}}})
    assert neo_identity(_bot("bot-1", "neo", neo_identity=True))
    assert not neo_identity(_bot("neo", "neo", neo_identity=False))
    # Os CLIs respondem pelo próprio harness: o ajuste só vale com o cérebro do Neo.
    assert not neo_identity(_bot("bot-1", "claude", neo_identity=True))
    assert "neo" not in snapshot(_bot("bot-1", "codex"))


def test_system_prompt_gives_the_bot_its_own_identity_or_the_neo_persona():
    own = {"id": "b1", "name": "Relator", "neo": False, "instructions": "Resuma em tópicos."}
    prompt = system_prompt(own, synthesis=False)
    assert prompt.startswith("Você é Relator, um bot da Oficina. Seu identificador fixo é b1")
    assert PERSONA not in prompt and "Daniel Morais" not in prompt
    assert "não é o Neo" in prompt and prompt.endswith("Resuma em tópicos.")
    assert "Você é Relator e está" not in system_prompt(own, synthesis=True)
    assert "sintetizando pareceres" in system_prompt(own, synthesis=True)

    embodied = system_prompt({**own, "neo": True}, synthesis=False)
    assert embodied.startswith(PERSONA) and "Fui criado por Daniel Morais." in embodied
    assert "o bot por onde você responde se chama Relator" in embodied and embodied.endswith("Resuma em tópicos.")
    assert "por onde você responde" not in system_prompt({**own, "name": "Neo", "neo": True}, synthesis=False)
    # Pedidos gravados antes do registro de identidades seguem com o Neo.
    assert system_prompt(None, synthesis=True).startswith(PERSONA)


@pytest.mark.asyncio
async def test_renamed_bot_keeps_its_history_by_id_and_answers_as_itself_with_the_neo_brain(monkeypatch):
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com as migrations da Oficina em um Postgres descartável.")
    db = AsyncPostgresClient(dsn)
    owner = ExecutionStore(db, uuid4())
    cfg = Crew(enabled=True)
    calls = []

    async def inspect(device, action, args):
        return {"base_sha": None, "profiles": {agent: "a" * 64 for agent in args["agents"]}}

    async def join(prompt, opinions, *, identity):
        calls.append((json.loads(prompt[prompt.index("{"):prompt.rindex("\n\nMensagem atual:")]), identity))
        return "Sou o Relator." if not identity["neo"] else "Sou o Neo atendendo como Relator."

    monkeypatch.setattr(panel, "host_request", inspect)
    app = FastAPI()
    app.include_router(crew.router)
    app.dependency_overrides[crew.context] = lambda: crew.Context(owner, cfg, None, 10, "mac")
    try:
        await owner.sync_rooms([{"slug": "demo", "name": "Demo"}], set())
        bot = next(agent for agent in await owner.agents() if agent["handle"] == "claude")
        bot_id = str(bot["id"])
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as http:
            async def send(message):
                sent = await http.post("/api/v1/crew/direct/chat", json={
                    "submission_id": str(uuid4()), "bot": bot_id, "request": message,
                })
                assert sent.status_code == 201, sent.text
                return sent.json()["id"]

            # Turno 1: o bot ainda se chama Claude e responde pelo CLI.
            await send("Você é o ChatGPT ou o Claude?")
            row, = await owner.active()
            assert await owner.claim(row, cfg)
            assert await owner.update({**row, "status": "starting"}, "delivered", result={"answer": "Sou o ChatGPT."})
            await panel.advance(owner, join)

            # Turno 2: renomeado para Relator e com o cérebro do Neo. Só usa o modelo do Neo.
            edited = await http.patch(f"/api/v1/crew/bots/{bot_id}", json={
                "name": "Relator", "provider": "neo", "revision": bot["spec"].get("profile_revision", 0),
            })
            assert edited.status_code == 200, edited.text
            relator_turn = await send("e agora?")
            await panel.advance(owner, join)
            data, identity = calls[-1]
            assert identity == {"id": bot_id, "name": "Relator", "neo": False, "instructions": ""}
            assert data["perfil"] == {"bot_id": bot_id, "nome": "Relator"}
            # A resposta antiga continua ligada ao mesmo id, com o nome que o bot tinha na época.
            assert data["histórico"][0]["respostas"] == [{"bot_id": bot_id, "nome": "Claude", "texto": "Sou o ChatGPT."}]

            # Turno 3: o dono liga "ser o Neo" neste bot.
            embodied = await http.patch(f"/api/v1/crew/bots/{bot_id}", json={
                "name": "Relator", "neo_identity": True, "revision": edited.json()["spec"]["profile_revision"],
            })
            assert embodied.status_code == 200, embodied.text
            assert embodied.json()["spec"]["profile"]["neo_identity"] is True
            await send("e agora?")
            await panel.advance(owner, join)
            data, identity = calls[-1]
            assert identity["neo"] is True
            assert data["histórico"][-1]["respostas"] == [{"bot_id": bot_id, "nome": "Relator", "texto": "Sou o Relator."}]
            assert "neo" not in data["histórico"][-1]

            renamed = await http.patch(f"/api/v1/crew/bots/{bot_id}", json={
                "name": "Editor", "revision": embodied.json()["spec"]["profile_revision"],
            })
            assert renamed.status_code == 200, renamed.text
            previous = await http.get(f"/api/v1/crew/tasks/{relator_turn}/execution")
            assert previous.json()["panel"]["summary_author_name"] == "Relator"
    finally:
        await db.dispose()
