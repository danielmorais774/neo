"""Coluna Agenda do desktop: as ligadas, a marca de novo e o grupo Encerradas (agenda F3)."""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

import pytest

from api.routes import desktop, schedules
from core.scheduler import ScheduleService
from tests.scheduler.test_tick import FakeDB, make_task


class _Sessao:
    def __init__(self, rows):
        self.rows = rows

    async def execute(self, *_a, **_k):
        rows = self.rows

        class _R:
            def all(self):
                return rows

        return _R()


class _DB(FakeDB):
    def __init__(self, avisos=()):
        super().__init__()
        self.avisos = list(avisos)

    @asynccontextmanager
    async def get_session(self):
        yield _Sessao(self.avisos)


@pytest.fixture
def ambiente(monkeypatch):
    def montar(avisos=()):
        db = _DB(avisos)
        monkeypatch.setattr(schedules, "_service", ScheduleService(db=db, channels=object()))
        monkeypatch.setattr(schedules, "_tick", None)

        async def dono(*_a, **_k):
            return uuid.uuid4()

        monkeypatch.setattr(desktop, "_resolve_working_memory_user", dono)
        return db

    return montar


async def _listar(db):
    return await desktop.list_agenda(http_request=None, user_id=None, db=db, principal=None)


@pytest.mark.asyncio
async def test_ligadas_encerradas_e_marca_de_novo(ambiente) -> None:
    agora = datetime.utcnow()
    ligada = make_task(name="Portwatch", next_run_at=agora + timedelta(hours=1),
                       action_kind="prompt", action_json={"texto": "x"}, only_if_changed=True)
    pausada = make_task(name="Ar", enabled=False, paused_reason="pausada pelo usuário",
                        updated_at=agora - timedelta(days=1))
    concluida = make_task(name="Email", next_run_at=None, updated_at=agora - timedelta(hours=2))
    velha = make_task(name="Velha", enabled=False, updated_at=agora - timedelta(days=30))
    db = ambiente(avisos=[(str(ligada.id), agora - timedelta(minutes=5))])
    for t in (ligada, pausada, concluida, velha):
        db.tasks[t.id] = t

    page = await _listar(db)

    assert [t["name"] for t in page["tarefas"]] == ["Portwatch"]
    assert page["count"] == 1
    assert page["tarefas"][0]["memory"] is True
    assert page["tarefas"][0]["last_notified_at"].endswith("Z")
    assert [(e["name"], e["state"]) for e in page["encerradas"]] == [("Email", "concluída"), ("Ar", "pausada")]
    assert page["encerradas"][1]["paused_reason"] == "pausada pelo usuário"


@pytest.mark.asyncio
async def test_sem_banco_para_a_marca_a_lista_continua(ambiente) -> None:
    db = ambiente()

    @asynccontextmanager
    async def quebrado():
        raise RuntimeError("sem banco")
        yield  # pragma: no cover

    db.get_session = quebrado
    t = make_task(name="Vigia", next_run_at=datetime.utcnow() + timedelta(minutes=10))
    db.tasks[t.id] = t
    page = await _listar(db)
    assert page["count"] == 1 and page["tarefas"][0]["last_notified_at"] is None


@pytest.mark.asyncio
async def test_tarefa_que_bateu_o_teto_aparece_como_concluida(ambiente) -> None:
    db = ambiente()
    t = make_task(name="Vigia 4x", enabled=False, max_runs=4, run_count=4,
                  paused_reason="concluída: atingiu o teto de 4 execuções", updated_at=datetime.utcnow())
    db.tasks[t.id] = t
    page = await _listar(db)
    assert page["encerradas"][0]["state"] == "concluída"
    assert page["encerradas"][0]["paused_reason"] == "atingiu o teto de 4 execuções"
