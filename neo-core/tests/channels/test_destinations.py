"""Quem vai para qual canal (docs/canais-plan.md §4, C1): a conversa da tarefa no
#agenda e o contato da atenção no #geral (atrás de ``[channels] attention_blocks``)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest

from core.scheduler import ScheduleService
from core.scheduler.service import TASK_SESSION_SERVICE
from db.models.conversation import ConversationSession
from tests.scheduler.test_tick import FakeDB, make_task


class FakeChannels:
    def __init__(self, db: FakeDB, *, fail: bool = False) -> None:
        self.db = db
        self.fail = fail
        self.blocks: list = []
        self.attached: list = []

    async def session_for(self, user_id, block, *, metadata=None, service="neo-channel"):
        if self.fail:
            raise RuntimeError("tabela channel não existe")
        self.blocks.append((block, metadata, service))
        sessao = await self.db.create_conversation_session(
            user_id=user_id, service=service, metadata={**(metadata or {}), "title": block.title},
        )
        return sessao.id

    async def attach(self, user_id, session_id, block):
        if self.fail:
            raise RuntimeError("tabela channel não existe")
        self.attached.append((session_id, block.key))
        return session_id


@pytest.mark.asyncio
async def test_conversa_da_tarefa_nasce_no_bloco_do_agenda() -> None:
    db = FakeDB()
    channels = FakeChannels(db)
    service = ScheduleService(db=db, channels=channels)
    task = make_task(name="Portwatch", action_kind="prompt", action_json={"texto": "confere"})
    db.tasks[task.id] = task

    job = await service.materialize(task)

    block, meta, svc = channels.blocks[0]
    assert (block.channel, block.key, block.title) == ("agenda", f"task:{task.id}", "Portwatch")
    assert svc == TASK_SESSION_SERVICE
    assert meta["scheduled_task_id"] == str(task.id)  # é o que a mantém sem expirar
    assert job.session_id == db.tasks[task.id].session_id == db.sessions[job.session_id].id


@pytest.mark.asyncio
async def test_conversa_criada_na_f1_entra_no_agenda_sem_trocar() -> None:
    db = FakeDB()
    channels = FakeChannels(db)
    task = make_task()
    antiga = ConversationSession(id=uuid4(), service=TASK_SESSION_SERVICE,
                                 extra_metadata={"scheduled_task_id": str(task.id)})
    db.sessions[antiga.id] = antiga
    task.session_id = antiga.id
    db.tasks[task.id] = task

    job = await ScheduleService(db=db, channels=channels).materialize(task)

    assert job.session_id == antiga.id
    assert channels.attached == [(antiga.id, f"task:{task.id}")]
    assert channels.blocks == []


@pytest.mark.asyncio
async def test_canal_fora_do_ar_nao_para_a_tarefa() -> None:
    db = FakeDB()
    task = make_task()
    db.tasks[task.id] = task

    job = await ScheduleService(db=db, channels=FakeChannels(db, fail=True)).materialize(task)

    assert job.session_id in db.sessions
    assert db.sessions[job.session_id].extra_metadata["scheduled_task_id"] == str(task.id)


# ── Contato da atenção ────────────────────────────────────────────────────


def _ajustes(on: bool):
    return lambda: SimpleNamespace(channels=SimpleNamespace(attention_blocks=on))


@pytest.mark.asyncio
async def test_contato_vai_para_o_bloco_do_geral_com_a_chave_ligada(monkeypatch) -> None:
    from core.attention import release

    visto: dict = {}
    sessao = ConversationSession(id=uuid4(), service="neo-channel")

    class _Store:
        def __init__(self, db):
            pass

        async def session_for(self, user_id, block, **kw):
            visto["block"] = block
            return sessao.id

    class _DB:
        async def get_conversation_session(self, sid):
            return sessao if sid == sessao.id else None

    async def nao_chama(*a, **k):
        raise AssertionError("com canais, o contato não vai para a conversa do desktop")

    monkeypatch.setattr("shared.ajustes.ajustes", _ajustes(True))
    monkeypatch.setattr("core.channels.ChannelStore", _Store)
    monkeypatch.setattr("core.suporte.painel.sessao_do_desktop", nao_chama)

    got = await release._contact_session(_DB(), uuid4(), "first_of_day", [], date(2026, 11, 25))

    assert got is sessao
    assert visto["block"].key == "day:2026-11-25"


@pytest.mark.asyncio
async def test_contato_continua_na_conversa_do_desktop_com_a_chave_desligada(monkeypatch) -> None:
    from core.attention import release

    conversa = SimpleNamespace(id=uuid4())

    async def desktop(db, user_id):
        return conversa

    class _Nunca:
        def __init__(self, db):
            raise AssertionError("canal desligado não toca no store")

    monkeypatch.setattr("shared.ajustes.ajustes", _ajustes(False))
    monkeypatch.setattr("core.channels.ChannelStore", _Nunca)
    monkeypatch.setattr("core.suporte.painel.sessao_do_desktop", desktop)

    assert await release._contact_session(object(), uuid4(), "arrival", [], date(2026, 11, 25)) is conversa


def test_links_do_que_foi_segurado_uma_vez_por_conversa() -> None:
    from core.attention.release import _links

    s1, s2 = str(uuid4()), str(uuid4())
    held = [
        {"payload": {"session_id": s1, "task_name": "Portwatch"}, "title": "Portwatch"},
        {"payload": {"session_id": s1}, "title": "de novo"},
        {"payload": {"session_id": ""}, "title": "sem dono"},
        {"payload": {"session_id": s2}, "title": "Pesquisa de voos"},
    ]
    assert _links(held) == [{"session_id": s1, "title": "Portwatch"}, {"session_id": s2, "title": "Pesquisa de voos"}]


@pytest.mark.asyncio
async def test_bloco_removido_nao_recebe_mais_disparo() -> None:
    db = FakeDB()
    channels = FakeChannels(db)
    task = make_task()
    removida = ConversationSession(id=uuid4(), service=TASK_SESSION_SERVICE, extra_metadata={
        "scheduled_task_id": str(task.id), "deleted_at": "2026-11-26T20:00:00",
    })
    db.sessions[removida.id] = removida
    task.session_id = removida.id
    db.tasks[task.id] = task

    job = await ScheduleService(db=db, channels=channels).materialize(task)

    assert job.session_id != removida.id
    assert channels.attached == []
    assert channels.blocks[0][0].key == f"task:{task.id}"
