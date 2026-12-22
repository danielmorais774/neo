"""Entrega num bloco de canal e o ``aviso`` do produtor (fai_20261209_529d).

O chamado de suporte mora num bloco do #geral: o popup leva o "Abrir no canal", a
ilha da notch mostra a linha curta, e o portão de atenção recebe a classe certa.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from core.jobs.dispatcher import ProactiveDispatcher, classe_do_aviso
from db.models.agent_job import AgentJob


class _Db:
    def __init__(self):
        self.notificacoes: list[dict] = []

    async def create_notification(self, **kw):
        self.notificacoes.append(kw)
        return SimpleNamespace(id=uuid.uuid4(), created_at=None)


def _job(**meta):
    return AgentJob(kind="chamado", title="Chamado: x", status="completed", user_id=uuid.uuid4(),
                    session_id=uuid.uuid4(), notify_policy="chat", extra_metadata=meta)


@pytest.fixture
def canal(monkeypatch):
    blocos: dict = {}

    async def block_of(store, session_id):
        return blocos.get(session_id, (None, None))

    monkeypatch.setattr("core.channels.store.ChannelStore.block_of", block_of)
    return blocos


@pytest.mark.asyncio
async def test_entrega_num_bloco_leva_o_canal_e_o_abrir_no_canal(canal):
    job = _job()
    canal[job.session_id] = ("geral", f"chamado:{job.id}")
    notif = await ProactiveDispatcher(db=_Db(), broker=None)._create_notification(
        job, kind="chat_message", title="t", body="b")
    assert notif["payload"]["channel"] == "geral"
    [acao] = notif["actions"]
    assert acao["action_type"] == "open_channel"
    assert acao["payload"] == {"channel": "geral", "session_id": str(job.session_id)}


@pytest.mark.asyncio
async def test_conversa_comum_continua_sem_canal(canal):
    notif = await ProactiveDispatcher(db=_Db(), broker=None)._create_notification(
        _job(), kind="chat_message", title="t", body="b")
    assert "channel" not in notif["payload"] and "actions" not in notif


@pytest.mark.asyncio
async def test_canal_indisponivel_nao_derruba_a_entrega(monkeypatch):
    async def quebrado(store, session_id):
        raise RuntimeError("banco fora")

    monkeypatch.setattr("core.channels.store.ChannelStore.block_of", quebrado)
    notif = await ProactiveDispatcher(db=_Db(), broker=None)._create_notification(
        _job(), kind="chat_message", title="t", body="b")
    assert "channel" not in notif["payload"]


@pytest.mark.asyncio
async def test_aviso_com_ilha_vira_attention_island_e_a_classe_vai_ao_portao(canal, monkeypatch):
    ilha = {"text": "Chamado novo · Bug (R2): entrega", "hold_s": 5.0, "icon": "suporte", "title": "Suporte"}
    job = _job(aviso={"classe": "awaits_owner", "ilha": ilha})
    canal[job.session_id] = ("geral", f"chamado:{job.id}")
    enviados = []

    async def deliver(db, user_id, notif, *, notification_class, **kw):
        enviados.append((notif, notification_class))

    monkeypatch.setattr("core.notifications.delivery.deliver", deliver)
    await ProactiveDispatcher(db=_Db(), broker=None)._publish_chat_message(job, "a ficha inteira")
    [(notif, classe)] = enviados
    assert classe == "awaits_owner"
    assert notif["payload"]["attention_island"] == ilha and notif["payload"]["channel"] == "geral"
    assert notif["body"] == "a ficha inteira"


def test_classe_desconhecida_ou_ausente_e_result():
    assert classe_do_aviso(_job()) == "result"
    assert classe_do_aviso(_job(aviso={"classe": "inventada"})) == "result"
    assert classe_do_aviso(_job(aviso="lixo")) == "result"
