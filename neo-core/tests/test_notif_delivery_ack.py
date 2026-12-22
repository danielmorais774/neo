"""Entrega ao aparelho com confirmação (27/11: o bom dia foi para a conexão de antes
do sono e sumiu). ``core/notifications/device_notif_broadcaster.py`` e a rota
``/ws/devices/notifications``."""

from __future__ import annotations

import asyncio
import json

import pytest

from api.routes import devices
from core.notifications import device_notif_broadcaster as mod
from core.notifications.device_notif_broadcaster import DeviceNotificationsBroadcaster


def _msg(nid: str, **extra) -> dict:
    return {"id": nid, "kind": "chat_message", "title": "Neo", "body": "Bom dia", **extra}


def _drain(q: asyncio.Queue) -> list[dict]:
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out


@pytest.mark.asyncio
async def test_aparelho_sem_ack_segue_como_antes():
    b = DeviceNotificationsBroadcaster()
    assert await b.send_notification("mac", _msg("n1")) is False
    q = await b.connect("mac")
    assert _drain(q) == []


@pytest.mark.asyncio
async def test_o_que_chega_sem_conexao_volta_quando_ele_reconecta():
    b = DeviceNotificationsBroadcaster()
    q1 = await b.connect("mac", ack=True)
    await b.disconnect("mac", q1)
    assert await b.send_notification("mac", _msg("n1")) is False  # guardada, não entregue
    q2 = await b.connect("mac", ack=True)
    assert [m["id"] for m in _drain(q2)] == ["n1"]


@pytest.mark.asyncio
async def test_enviada_e_nao_confirmada_volta_na_conexao_seguinte():
    """O caso de 27/11: saiu da fila, o envio falhou, a conexão morreu."""
    b = DeviceNotificationsBroadcaster()
    q1 = await b.connect("mac", ack=True)
    assert await b.send_notification("mac", _msg("bomdia", payload={"attention_quiet": False}))
    assert [m["id"] for m in _drain(q1)] == ["bomdia"]  # a rota tirou e não conseguiu mandar
    await b.disconnect("mac", q1)
    q2 = await b.connect("mac", ack=True)
    again = _drain(q2)
    assert [m["id"] for m in again] == ["bomdia"]
    assert again[0]["payload"] == {"attention_quiet": False}  # a mesma mensagem, inteira


@pytest.mark.asyncio
async def test_confirmada_nao_volta():
    b = DeviceNotificationsBroadcaster()
    q1 = await b.connect("mac", ack=True)
    await b.send_notification("mac", _msg("n1"))
    await b.send_notification("mac", _msg("n2"))
    _drain(q1)
    assert await b.ack("mac", "n1") is True
    assert await b.ack("mac", "n1") is False  # segunda confirmação: nada a tirar
    await b.disconnect("mac", q1)
    q2 = await b.connect("mac", ack=True)
    assert [m["id"] for m in _drain(q2)] == ["n2"]


@pytest.mark.asyncio
async def test_passou_da_janela_nao_volta():
    from shared.ajustes import ajustes

    window = ajustes().notifications.replay_window_s
    b = DeviceNotificationsBroadcaster()
    t = [1000.0]
    b._clock = lambda: t[0]
    q1 = await b.connect("mac", ack=True)
    await b.send_notification("mac", _msg("velha"))
    t[0] += window - 1
    await b.send_notification("mac", _msg("nova"))
    t[0] += 2  # a "velha" passou da janela; a "nova" não
    await b.disconnect("mac", q1)
    q2 = await b.connect("mac", ack=True)
    assert [m["id"] for m in _drain(q2)] == ["nova"]
    assert await b.unconfirmed("mac") == [_msg("nova")]


@pytest.mark.asyncio
async def test_lista_tem_teto_e_saem_as_mais_velhas():
    from shared.ajustes import ajustes

    cap = ajustes().notifications.replay_max
    b = DeviceNotificationsBroadcaster()
    q = await b.connect("mac", ack=True)
    await b.disconnect("mac", q)
    for i in range(cap + 3):
        await b.send_notification("mac", _msg(f"n{i}"))
    ids = [m["id"] for m in await b.unconfirmed("mac")]
    assert len(ids) == cap and ids[0] == "n3" and ids[-1] == f"n{cap + 2}"


@pytest.mark.asyncio
async def test_sem_id_nao_entra_na_lista():
    b = DeviceNotificationsBroadcaster()
    q = await b.connect("mac", ack=True)
    await b.send_notification("mac", {"kind": "x"})
    assert await b.unconfirmed("mac") == []
    assert _drain(q) == [{"kind": "x"}]


@pytest.mark.asyncio
async def test_conexao_velha_morrendo_nao_derruba_a_nova():
    """Ele reconecta antes de o core perceber que a antiga morreu."""
    b = DeviceNotificationsBroadcaster()
    velha = await b.connect("mac", ack=True)
    nova = await b.connect("mac", ack=True)
    await b.disconnect("mac", velha)
    assert await b.send_notification("mac", _msg("n1")) is True
    assert [m["id"] for m in _drain(nova)] == ["n1"]
    assert _drain(velha) == []


def test_ack_id():
    assert devices._ack_id(json.dumps({"type": "ack", "id": " abc "})) == "abc"
    assert devices._ack_id(json.dumps({"type": "hello", "id": "abc"})) == ""
    assert devices._ack_id(json.dumps(["ack"])) == ""
    assert devices._ack_id("não é json") == ""
    assert devices._ack_id(None) == ""


# ── a rota ──────────────────────────────────────────────────────────────────


class _FakeWS:
    def __init__(self, *, fail_send: bool = False) -> None:
        self.sent: list[dict] = []
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.fail_send = fail_send

    async def accept(self) -> None:
        pass

    async def send_json(self, data: dict) -> None:
        if self.fail_send:
            raise RuntimeError("Connection reset")
        self.sent.append(data)

    async def receive(self) -> dict:
        return await self.inbox.get()


async def _until(cond, timeout: float = 2.0) -> None:
    async def wait() -> None:
        while not cond():
            await asyncio.sleep(0.01)

    await asyncio.wait_for(wait(), timeout)


@pytest.fixture
def rota(monkeypatch):
    b = DeviceNotificationsBroadcaster()
    marcadas: list[str] = []

    async def autorizado(*_a, **_k):
        return True

    async def marcar(nid: str) -> None:
        marcadas.append(nid)

    monkeypatch.setattr(mod, "get_device_notif_broadcaster", lambda: b)
    monkeypatch.setattr(devices, "_device_ws_authorized", autorizado)
    monkeypatch.setattr(devices, "_marcar_entregue", marcar)
    return b, marcadas


@pytest.mark.asyncio
async def test_rota_reenvia_o_que_faltou_e_grava_a_confirmacao(rota):
    b, marcadas = rota
    q = await b.connect("mac", ack=True)
    await b.disconnect("mac", q)
    await b.send_notification("mac", _msg("bomdia"))  # caiu no intervalo sem conexão

    ws = _FakeWS()
    task = asyncio.create_task(devices.ws_device_notifications(ws, "mac", token=None, ack=1))
    await _until(lambda: [m["id"] for m in ws.sent] == ["bomdia"])
    ws.inbox.put_nowait({"type": "websocket.receive", "text": json.dumps({"type": "ack", "id": "bomdia"})})
    await _until(lambda: marcadas == ["bomdia"])
    ws.inbox.put_nowait({"type": "websocket.disconnect"})
    await asyncio.wait_for(task, 2)
    assert await b.unconfirmed("mac") == []
    assert b.connection_count == 0


@pytest.mark.asyncio
async def test_rota_envio_falhou_fica_para_a_proxima(rota):
    b, marcadas = rota
    ws = _FakeWS(fail_send=True)
    task = asyncio.create_task(devices.ws_device_notifications(ws, "mac", token=None, ack=1))
    await _until(lambda: b.connection_count == 1)
    await b.send_notification("mac", _msg("bomdia"))
    await asyncio.wait_for(task, 2)  # o envio falhou: a rota encerra
    assert b.connection_count == 0 and marcadas == []
    assert [m["id"] for m in await b.unconfirmed("mac")] == ["bomdia"]


@pytest.mark.asyncio
async def test_reconexao_compacta_e_mails_da_memoria_e_do_banco(rota, monkeypatch):
    b, marcadas = rota

    def mail(nid, body):
        return _msg(nid, body=body, payload={
            "kind_detail": "email_watch_notify", "text": body,
            "attention_island": {"text": body},
        })

    first = mail("e1", "Pedido enviado com entrega prevista para amanhã.")
    second = mail("e2", "O fornecedor pediu confirmação dos itens até sexta.")
    card = _msg("aprovar", kind="release_request")
    q = await b.connect("mac", ack=True)
    await b.disconnect("mac", q)
    await b.send_notification("mac", first)

    async def replay_db(_):
        return [first, card, second]  # e1 já está em memória

    monkeypatch.setattr(devices, "_nao_entregues", replay_db)
    ws = _FakeWS()
    task = asyncio.create_task(devices.ws_device_notifications(ws, "mac", token=None, ack=1))
    try:
        await _until(lambda: len(ws.sent) == 3)
        old, approval, digest = ws.sent
        assert old["id"] == "e1" and old["payload"]["attention_quiet"]
        assert approval == card
        assert digest["id"] == "e2" and digest["payload"]["text"] == second["body"]
        assert "Chegaram 2 e-mails" in digest["payload"]["attention_island"]["text"]
        for message in ws.sent:
            ws.inbox.put_nowait({
                "type": "websocket.receive", "text": json.dumps({"type": "ack", "id": message["id"]}),
            })
        await _until(lambda: marcadas == ["e1", "aprovar", "e2"])
    finally:
        ws.inbox.put_nowait({"type": "websocket.disconnect"})
        await asyncio.wait_for(task, 2)


@pytest.mark.asyncio
async def test_rota_sem_ack_nao_guarda_nada(rota):
    b, _ = rota
    ws = _FakeWS()
    task = asyncio.create_task(devices.ws_device_notifications(ws, "mac", token=None, ack=0))
    await _until(lambda: b.connection_count == 1)
    await b.send_notification("mac", _msg("n1"))
    await _until(lambda: len(ws.sent) == 1)
    ws.inbox.put_nowait({"type": "websocket.disconnect"})
    await asyncio.wait_for(task, 2)
    assert await b.unconfirmed("mac") == []


# ── reenvio do banco (fai_20261209_x32h: o Mac estava fechado e o core recarregou) ──


@pytest.mark.asyncio
async def test_do_banco_entra_na_conexao_e_na_lista_de_espera():
    b = DeviceNotificationsBroadcaster()
    q1 = await b.connect("mac", ack=True)
    assert await b.add_backlog("mac", q1, [_msg("a"), _msg("b")]) == 2
    assert [m["id"] for m in _drain(q1)] == ["a", "b"]
    await b.disconnect("mac", q1)
    q2 = await b.connect("mac", ack=True)          # sem confirmar, volta de novo
    assert [m["id"] for m in _drain(q2)] == ["a", "b"]


@pytest.mark.asyncio
async def test_do_banco_nao_duplica_o_que_a_memoria_ja_tem():
    b = DeviceNotificationsBroadcaster()
    q1 = await b.connect("mac", ack=True)
    await b.disconnect("mac", q1)
    await b.send_notification("mac", _msg("a"))     # guardada em memória
    q2 = await b.connect("mac", ack=True)
    assert [m["id"] for m in _drain(q2)] == ["a"]
    assert await b.add_backlog("mac", q2, [_msg("a"), _msg("c")]) == 1
    assert [m["id"] for m in _drain(q2)] == ["c"]


@pytest.mark.asyncio
async def test_do_banco_ignora_conexao_substituida_e_aparelho_sem_ack():
    b = DeviceNotificationsBroadcaster()
    velha = await b.connect("mac", ack=True)
    await b.connect("mac", ack=True)                # a nova substitui a velha
    assert await b.add_backlog("mac", velha, [_msg("a")]) == 0
    sem_ack = await b.connect("tablet")
    assert await b.add_backlog("tablet", sem_ack, [_msg("a")]) == 0


def test_linha_do_banco_vira_a_mensagem_do_websocket():
    from datetime import datetime
    import uuid

    nid, uid = uuid.uuid4(), uuid.uuid4()
    acoes = [{"action_type": "open_channel", "label": "Abrir no canal", "payload": {"channel": "geral"}}]
    msg = devices._notificacao_da_linha({
        "id": nid, "user_id": uid, "kind": "chat_message", "title": "Chamado: x", "body": "ficha",
        "payload": {"channel": "geral", "actions": acoes, "attention_island": {"text": "oi"}},
        "created_at": datetime(2026, 12, 9, 14, 5, 44),
    })
    assert msg["id"] == str(nid) and msg["user_id"] == str(uid) and msg["description"] == "ficha"
    assert msg["actions"] == acoes and msg["payload"]["attention_island"] == {"text": "oi"}
    assert msg["created_at_unix"] == 1796825144


@pytest.mark.asyncio
async def test_sem_banco_ou_com_a_janela_zerada_nao_reenvia_nada(monkeypatch):
    monkeypatch.setattr(devices, "_db", None)
    assert await devices._nao_entregues("mac") == []
    from types import SimpleNamespace

    monkeypatch.setattr(devices, "_db", object())
    monkeypatch.setattr("shared.ajustes.ajustes", lambda: SimpleNamespace(
        notifications=SimpleNamespace(replay_db_window_s=0, replay_max=50)))
    assert await devices._nao_entregues("mac") == []
