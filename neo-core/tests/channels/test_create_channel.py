"""Canal dele (docs/canais-plan.md §8.1): criar, renomear, apagar (esconder) e recusas."""

from __future__ import annotations

from contextlib import asynccontextmanager
from uuid import uuid4

import pytest

from core.channels.store import (
    NAME_MAX, ChannelBusyError, ChannelError, ChannelExistsError, ChannelNotFoundError, ChannelStore,
    channel_slug,
)


class _Result:
    def __init__(self, rows: list) -> None:
        self.rows = rows

    def first(self):
        return self.rows[0] if self.rows else None

    def all(self):
        return self.rows


class FakeDB:
    """Só o que ``ensure`` e ``create_channel`` pedem: o insert devolve a posição, ou nada."""

    def __init__(self, taken: tuple[str, ...] = ()) -> None:
        self.taken = set(taken)
        self.created: list[dict] = []

    @asynccontextmanager
    async def get_session(self):
        yield self

    async def execute(self, statement, params):
        if "RETURNING position" not in str(statement):
            return _Result([])
        if params["slug"] in self.taken:
            return _Result([])
        self.created.append(params)
        return _Result([(2,)])

    async def commit(self) -> None:
        pass


@pytest.mark.parametrize(("name", "slug"), [
    ("Casa & Obras", "casa-obras"),
    ("  Saúde  ", "saude"),
    ("e-mail", "e-mail"),
    ("!!!", ""),
])
def test_slug(name: str, slug: str) -> None:
    assert channel_slug(name) == slug


@pytest.mark.asyncio
async def test_cria_geral_sem_live_no_fim() -> None:
    db = FakeDB()

    out = await ChannelStore(db).create_channel(uuid4(), "  #Casa   Nova ")

    assert out == {"slug": "casa-nova", "name": "Casa Nova", "kind": "general", "live": False,
                   "position": 2, "blocks": 0, "last_activity_at": None}
    assert db.created[0]["kind"] == "general"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["", "###", "x" * (NAME_MAX + 1), "Stats", "messages"])
async def test_nome_recusado_nao_grava(name: str) -> None:
    db = FakeDB()

    with pytest.raises(ChannelError):
        await ChannelStore(db).create_channel(uuid4(), name)

    assert db.created == []


@pytest.mark.asyncio
async def test_nome_repetido() -> None:
    with pytest.raises(ChannelExistsError):
        await ChannelStore(FakeDB(taken=("geral",))).create_channel(uuid4(), "Geral")


class OwnDB:
    """Os canais vivos do usuário, os blocos de um canal e o que há aberto neles."""

    def __init__(self, *slugs: str, blocks: int = 0, jobs: int = 0) -> None:
        self.channels = {s: uuid4() for s in ("geral", "agenda", *slugs)}
        self.blocks = [uuid4() for _ in range(blocks)]
        self.jobs = jobs
        self.updates: list[dict] = []

    @asynccontextmanager
    async def get_session(self):
        yield self

    async def execute(self, statement, params):
        sql = str(statement)
        if sql.startswith("SELECT slug, id FROM channel"):
            return _Result(list(self.channels.items()))
        if sql.startswith("SELECT id FROM conversation_session"):
            return _Result([(b,) for b in self.blocks])
        if sql.startswith("UPDATE channel"):
            self.updates.append(params)
        return _Result([])

    async def commit(self) -> None:
        pass

    async def count_open_work_for_session(self, session_id):
        return {"jobs": self.jobs, "agendas": 0}


@pytest.mark.asyncio
async def test_renomeia_nome_e_slug() -> None:
    db = OwnDB("casa")

    out = await ChannelStore(db).rename_channel(uuid4(), "casa", "Casa Nova")

    assert out == {"slug": "casa-nova", "name": "Casa Nova", "previous_slug": "casa"}
    assert db.updates == [{"name": "Casa Nova", "slug": "casa-nova", "id": db.channels["casa"]}]


@pytest.mark.asyncio
async def test_renomear_so_a_grafia_mantem_o_slug() -> None:
    out = await ChannelStore(OwnDB("saude")).rename_channel(uuid4(), "saude", "Saúde")

    assert (out["slug"], out["name"]) == ("saude", "Saúde")


@pytest.mark.asyncio
async def test_apagar_esconde_e_libera_o_nome() -> None:
    db = OwnDB("casa", blocks=2)

    out = await ChannelStore(db).delete_channel(uuid4(), "casa")

    assert out == {"deleted": True, "slug": "casa", "blocks": 2}
    [update] = db.updates
    assert update["kind"] == "deleted" and update["id"] == db.channels["casa"]
    assert update["slug"].startswith("casa~") and len("x" * NAME_MAX + update["slug"][4:]) <= 40


@pytest.mark.asyncio
async def test_apagar_com_tarefa_aberta_e_recusado() -> None:
    db = OwnDB("casa", blocks=1, jobs=1)

    with pytest.raises(ChannelBusyError):
        await ChannelStore(db).delete_channel(uuid4(), "casa")

    assert db.updates == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("slug", "error"), [
    ("geral", ChannelError), ("agenda", ChannelError), ("sumido", ChannelNotFoundError),
])
async def test_canal_do_neo_ou_inexistente_nao_muda(slug: str, error: type[Exception]) -> None:
    db = OwnDB("casa")
    store = ChannelStore(db)

    with pytest.raises(error):
        await store.rename_channel(uuid4(), slug, "Outro")
    with pytest.raises(error):
        await store.delete_channel(uuid4(), slug)

    assert db.updates == []


@pytest.mark.asyncio
async def test_renomear_para_nome_em_uso() -> None:
    db = OwnDB("casa", "obras")

    with pytest.raises(ChannelExistsError):
        await ChannelStore(db).rename_channel(uuid4(), "casa", "Obras")

    assert db.updates == []
