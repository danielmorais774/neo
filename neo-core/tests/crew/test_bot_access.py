import json
import os
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from PIL import Image
from pydantic import ValidationError
from sqlalchemy import text

from api.routes import crew
from core.crew import panel
from core.crew.bot_access import (
    BotAccess,
    BotAccessError,
    BotMemory,
    BotSource,
    access_capabilities,
    build_context,
    list_access_sources,
    read_source,
    validate_access,
)
from core.crew.store import CrewStore
from core.crew.execution import ExecutionStore
from core.datasets.registry import DatasetRegistry
from core.datasets.schema import DatasetSchema
from core.datasets.service import DatasetService
from core.files.store import FileStore
from db.async_client import AsyncPostgresClient
from shared.ajustes import Crew


@pytest.mark.asyncio
async def test_capability_inventory_uses_the_selected_rooms_effective_permissions(monkeypatch):
    bot_id, room_id, other_room = uuid4(), uuid4(), uuid4()
    bot = {
        "id": bot_id, "enabled": True, "name": "Codex", "provider": "codex",
        "spec": {"access": {"allow_zion": True}},
    }
    room = {"id": room_id, "zion_domain": "projeto", "settings": {}}
    other = {"id": other_room, "zion_domain": "outro", "settings": {}}
    requests = []

    class Store:
        async def agent(self, agent_id):
            return bot if agent_id == bot_id else None

        async def room(self, selected):
            return {room_id: room, other_room: other}.get(selected)

        async def room_agents(self, selected):
            return [bot] if selected == room else []

    async def host_request(device, action, data):
        requests.append((device, action, data))
        return {"skills": [], "tools": [], "zion_tools": []}

    monkeypatch.setattr(crew, "host_request", host_request)
    app = FastAPI()
    app.include_router(crew.router)
    app.dependency_overrides[crew.context] = lambda: SimpleNamespace(store=Store(), device_id="mac")
    path = f"/api/v1/crew/bots/{bot_id}/capabilities"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        direct = await http.get(path)
        assert direct.status_code == 200
        assert direct.json()["domain"] is None and not direct.json()["allow_repo"]
        scoped = await http.get(path, params={"room_id": str(room_id)})
        assert scoped.status_code == 200
        assert scoped.json()["domain"] == "projeto" and scoped.json()["allow_repo"]
        rejected = await http.get(path, params={"room_id": str(other_room)})
        assert rejected.status_code == 404
        bot["spec"]["access"]["allow_zion"] = False
        restricted = await http.get(path, params={"room_id": str(room_id)})
        assert restricted.status_code == 200 and restricted.json()["domain"] is None
    assert requests == [
        ("mac", "crew.panel.capabilities", {"provider": "codex", "domain": domain})
        for domain in (None, "projeto", None)
    ]


def test_access_settings_validate_and_round_trip():
    room_id = uuid4()
    memory = BotMemory(text="  Preferir português. ", room_id=room_id)
    source = BotSource(kind="file", id=uuid4(), room_id=room_id)
    settings = BotAccess(memory_policy="bot", memories=[memory], sources=[source], allow_zion=False)
    assert BotAccess.from_spec({"access": settings.model_dump(mode="json")}) == settings
    assert memory.text == "Preferir português."
    assert BotAccess.from_spec({}) == BotAccess()
    with pytest.raises(ValidationError):
        BotAccess(memories=[memory, memory])
    with pytest.raises(ValidationError):
        BotAccess(sources=[source, source])
    with pytest.raises(ValidationError):
        BotAccess(memories=[{"text": "  "}])
    with pytest.raises(ValidationError):
        BotAccess(sources=[{"kind": "app", "id": uuid4()}])
    with pytest.raises(ValidationError):
        BotAccess(allow_zion="false")

    assert all(not item["available"] for item in access_capabilities().values())
    assert access_capabilities(datasets_enabled=True)["tables"]["available"]


@pytest.mark.asyncio
async def test_profile_avatar_and_source_revocation_reach_the_direct_chat(tmp_path):
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com a Oficina e o File Store num Postgres descartável.")
    db = AsyncPostgresClient(dsn)
    owner = ExecutionStore(db, uuid4())
    account = owner.user["user_id"]
    cfg = Crew(enabled=True)
    files = FileStore(db=db, root=str(tmp_path))
    app = FastAPI()
    app.include_router(crew.router)
    app.state.file_store = files
    app.dependency_overrides[crew.context] = lambda: crew.Context(owner, cfg, None, 10, None)
    try:
        image = BytesIO()
        Image.new("RGB", (4, 4), "green").save(image, "PNG")
        avatar = await files.ingest_bytes(
            image.getvalue(), name="perfil.png", origin="upload-desktop", mime="image/png", user_id=account,
        )
        foreign = await files.ingest_bytes(
            image.getvalue(), name="outro-perfil.png", origin="upload-desktop", mime="image/png", user_id=uuid4(),
        )
        linked = await files.ingest_bytes(
            b"Conteudo que foi revogado", name="apoio.txt", origin="upload-desktop", mime="text/plain", user_id=account,
        )
        path = "/api/v1/crew/bots"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as http:
            body = {"name": "Bot com fontes", "provider": "neo", "avatar_file_id": str(avatar.id),
                    "access": {"sources": [{"kind": "file", "id": str(linked.id)}]}}
            assert (await http.post(path, json={**body, "avatar_file_id": str(foreign.id)})).status_code == 422
            created = await http.post(path, json=body)
            assert created.status_code == 201, created.text
            bot_id = created.json()["id"]
            assert (await files.get(avatar.id)).retention == "perm"
            good = await http.get(f"{path}/{bot_id}/avatar", params={"file": str(avatar.id)})
            assert good.json()["image"].startswith("data:image/png;base64,")
            assert (await http.get(f"{path}/{bot_id}/avatar", params={"file": str(foreign.id)})).status_code == 404

            sent = await http.post("/api/v1/crew/direct/chat", json={
                "bot": bot_id, "request": "Leia a fonte.", "submission_id": str(uuid4()),
            })
            assert sent.status_code == 201
            updated = await http.patch(f"{path}/{bot_id}", json={
                "name": body["name"], "revision": 1, "access": {"sources": []},
            })
            assert updated.status_code == 200

            captured = []

            async def join(prompt, opinions, **_):
                captured.append(prompt)
                return "Resposta"

            await panel.advance(owner, join, file_store=files)
            assert len(captured) == 1 and "Conteudo que foi revogado" not in captured[0]
            assert (await http.get(f"{path}/{bot_id}/avatar")).status_code == 200
    finally:
        await db.dispose()


async def _save_access(store, bot_id, access):
    async with store.db.get_session() as session:
        await session.execute(text("""
            UPDATE crew_agent SET spec = spec || CAST(:patch AS jsonb)
            WHERE user_id = :user_id AND id = :bot_id
        """), {**store.user, "bot_id": bot_id, "patch": json.dumps({"access": access.model_dump(mode="json")})})
        await session.commit()


@pytest.mark.asyncio
async def test_runtime_resolves_latest_scoped_memory_and_sources(tmp_path):
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com as migrations em um Postgres descartável.")
    db = AsyncPostgresClient(dsn)
    owner_id, visitor_id = uuid4(), uuid4()
    owner, visitor = CrewStore(db, owner_id), CrewStore(db, visitor_id)
    files = FileStore(db=db, root=str(tmp_path))
    registry = DatasetRegistry(db=db)
    datasets = DatasetService(db=db, registry=registry)
    scope = [{"slug": "projeto", "name": "Projeto"}]
    try:
        await owner.sync_rooms(scope, set())
        await visitor.sync_rooms(scope, set())
        room, = await owner.rooms()
        other_room, = await visitor.rooms()
        direct = await owner.start_direct_room()
        await owner.set_room_settings(room["id"], {"memory_enabled": True, "memories": ["orientação da sala"]}, 10)
        bots = {agent["provider"]: agent["id"] for agent in await owner.agents()}
        bot_id, other_bot = bots["neo"], bots["claude"]

        async def upload(label, user_id, **kwargs):
            return await files.ingest_bytes(
                label.encode(), name=f"{label}.txt", origin="upload-desktop", user_id=user_id,
                mime=kwargs.get("mime", "text/plain"),
            )

        owned = await upload("guia privado", owner_id)
        room_file = await upload("guia da sala", owner_id)
        foreign = await upload("guia de outra conta", visitor_id)
        unowned = await upload("guia sem dono", None)
        binary = await upload("arquivo binário", owner_id, mime="application/octet-stream")
        schema = DatasetSchema.model_validate({"fields": [{"name": "item", "type": "texto"}]})
        table = await registry.create(slug="tabela_f6", title="Tabela F6", description="", schema=schema, user_id=owner_id)
        uncreated_table = await registry.create(
            slug="incompleta", title="Incompleta", description="", schema=schema, user_id=owner_id,
        )
        foreign_table = await registry.create(
            slug="tabela_f6", title="Outra conta", description="", schema=schema, user_id=visitor_id,
        )
        await datasets.ensure_table(table)
        await datasets.ensure_table(foreign_table)
        await datasets.create_row(table, user_id=owner_id, campos={"item": "linha autorizada"}, actor="test")
        await datasets.create_row(table, user_id=visitor_id, campos={"item": "linha privada de outra conta"}, actor="test")

        caps = {"file_store": files, "datasets_enabled": True}
        choices = await list_access_sources(owner, **caps)
        assert {(row["kind"], row["id"]) for row in choices} == {
            ("file", str(owned.id)), ("file", str(room_file.id)), ("table", str(table.id)),
        }
        for kind, source_id in (
            ("file", foreign.id), ("file", unowned.id), ("file", binary.id),
            ("table", foreign_table.id), ("table", uncreated_table.id),
        ):
            with pytest.raises(BotAccessError, match="indisponível"):
                await validate_access(owner, BotAccess(sources=[{"kind": kind, "id": source_id}]), **caps)
        with pytest.raises(BotAccessError, match="sala"):
            await validate_access(owner, BotAccess(memories=[{"text": "nota", "room_id": other_room["id"]}]), **caps)

        scope_id = room["id"]
        access = BotAccess(
            memory_policy="bot",
            memories=[{"text": "nota privada"}, {"text": "nota publicada", "room_id": scope_id}],
            sources=[
                {"kind": "file", "id": owned.id},
                {"kind": "file", "id": room_file.id, "room_id": scope_id},
                {"kind": "table", "id": table.id, "room_id": scope_id},
            ],
        )
        await validate_access(owner, access, **caps)
        await _save_access(owner, bot_id, access)

        async def context(*, bot=bot_id, room_id=scope_id, dm=False, store=owner, domain="projeto", **kwargs):
            return await build_context(
                store, bot_id=bot, room_id=room_id, direct=dm, authorized_zion_domain=domain, **caps, **kwargs,
            )

        private = await context(room_id=direct["id"], dm=True)
        assert not private.allow_zion
        assert private.memories == ({"source": "bot", "text": "nota privada"},)
        assert [source["content"] for source in private.sources] == ["guia privado"]
        linked_private = await context(dm=True)
        assert linked_private.allow_zion and linked_private.prompt_data() == private.prompt_data()

        collective = await context()
        assert collective.allow_zion
        assert collective.memories == ({"source": "bot", "text": "nota publicada"},)
        assert [source["name"] for source in collective.sources] == ["guia da sala.txt", "Tabela F6"]
        table_preview = json.loads(collective.sources[1]["content"])
        assert [row["item"] for row in table_preview] == ["linha autorizada"]
        assert not (await context(domain="outro-projeto")).allow_zion
        assert not (await context(requested_sources=set())).sources

        legacy = await context(bot=other_bot)
        assert legacy.memories == ({"source": "room", "text": "orientação da sala"},)
        assert not legacy.sources
        assert not (await context(bot=other_bot, dm=True)).memories
        with pytest.raises(BotAccessError, match="Sala"):
            await context(store=visitor)

        async def read_file(source_id):
            return await read_source(owner, bot_id=bot_id, room_id=scope_id, direct=False,
                                     kind="file", source_id=source_id, **caps)

        with pytest.raises(BotAccessError, match="Fonte"):
            await read_file(owned.id)
        forged = access.model_copy(update={"sources": [BotSource(kind="file", id=foreign.id, room_id=scope_id)]})
        await _save_access(owner, bot_id, forged)
        with pytest.raises(BotAccessError, match="Arquivo"):
            await read_file(foreign.id)
        await _save_access(owner, bot_id, access.model_copy(update={"sources": [], "memory_policy": "off"}))
        assert (await context()).prompt_data() == {"memories": [], "sources": []}
        assert not (await context()).allow_zion
        with pytest.raises(BotAccessError, match="Fonte"):
            await read_file(room_file.id)

        await _save_access(owner, bot_id, access)
        await files.delete(room_file.id)
        await registry.update_meta(table, enabled=False)
        assert not (await context()).sources
        await owner.set_room_agents(scope_id, [other_bot], 10)
        with pytest.raises(BotAccessError, match="Bot"):
            await context()
    finally:
        await db.dispose()
