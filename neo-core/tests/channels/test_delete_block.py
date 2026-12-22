"""Remover um bloco (docs/canais-plan.md §8.2): esconde, solta a chave e sai do roteador."""

from __future__ import annotations

import inspect
import json
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest

from core.channels import store as store_module
from core.channels.store import BlockBusyError, BlockNotFoundError, ChannelStore


class _Result:
    def __init__(self, rows: list) -> None:
        self.rows = rows

    def first(self):
        return self.rows[0] if self.rows else None


class FakeDB:
    def __init__(self, key: str | None = None, *, found: bool = True, jobs: int = 0, agendas: int = 0) -> None:
        self.key, self.found = key, found
        self.open = {"jobs": jobs, "agendas": agendas}
        self.updates: list[dict] = []

    @asynccontextmanager
    async def get_session(self):
        yield self

    async def execute(self, statement, params):
        if str(statement).startswith("UPDATE conversation_session"):
            self.updates.append(params)
            return _Result([])
        return _Result([(self.key,)] if self.found else [])

    async def commit(self) -> None:
        pass

    async def count_open_work_for_session(self, session_id):
        return self.open


@pytest.mark.asyncio
async def test_esconde_e_solta_a_chave() -> None:
    db, sid = FakeDB("day:2026-11-26"), uuid4()

    out = await ChannelStore(db).delete_block(uuid4(), sid)

    assert out == {"deleted": True, "session_id": str(sid)}
    [update] = db.updates
    assert update["id"] == sid
    assert update["k"].startswith("day:2026-11-26~")
    assert json.loads(update["m"])["deleted_at"]


@pytest.mark.asyncio
async def test_bloco_sem_chave_continua_sem_chave() -> None:
    db = FakeDB(None)

    await ChannelStore(db).delete_block(uuid4(), uuid4())

    assert db.updates[0]["k"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(("db", "error"), [
    (FakeDB(found=False), BlockNotFoundError),
    (FakeDB(jobs=1), BlockBusyError),
    (FakeDB("task:1", agendas=1), BlockBusyError),
])
async def test_recusas_nao_gravam(db: FakeDB, error: type[Exception]) -> None:
    with pytest.raises(error):
        await ChannelStore(db).delete_block(uuid4(), uuid4())

    assert db.updates == []


@pytest.mark.parametrize("reader", [
    ChannelStore.list_channels, ChannelStore.list_blocks, ChannelStore.move_message,
    store_module.route_candidates,
])
def test_leituras_ignoram_bloco_removido(reader) -> None:
    """O filtro é SQL (não há banco no teste): garante que nenhuma leitura o perdeu."""
    assert "s.session_metadata->>'deleted_at' IS NULL" in inspect.getsource(reader)
