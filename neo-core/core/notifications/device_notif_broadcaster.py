"""Device notifications broadcaster — push notifications to specific device via WebSocket.

Entrega com confirmação (27/11, bom dia que sumiu): o Mac acordou às 08:19, voltou
a dormir, e às 08:22 o core empurrou o bom dia pela conexão das 08:19, já morta. O
item saiu da fila em memória, o ``send_json`` falhou e ninguém reenviou.

Agora, o aparelho que se declara com ``ack=1`` confirma cada notificação pelo
``id``. Até confirmar, ela fica na lista do aparelho (``_pending``, por
``device_id``, não por conexão) e volta a ser enviada quando ele reconecta, se
ainda for recente (``[notifications].replay_window_s``). Também fica guardada a
notificação que chega no intervalo em que o aparelho está sem conexão. Aparelho
que não se declara segue como antes: o que se perde, se perde.

A lista vive em memória: um reload do neo-core a apaga. É o mesmo destino da fila.
Por isso a rota também reenvia do banco, na conexão, o que nunca foi entregue (``add_backlog``).
"""

import asyncio
import logging
import time
from collections import OrderedDict
from typing import Any

logger = logging.getLogger(__name__)


class DeviceNotificationsBroadcaster:
    """Sends notifications to a specific device's WebSocket connection.

    Uses the ws_connection_id stored in the DB to identify the connection.
    Each device can have one active WS connection for notifications.
    """

    def __init__(self) -> None:
        # Maps ws_connection_id -> queue for that connection
        self._connections: dict[str, asyncio.Queue] = {}
        # Aparelhos que confirmam (ack=1) -> {id da notificação: (mensagem, quando)}
        self._pending: dict[str, OrderedDict[str, tuple[dict[str, Any], float]]] = {}
        self._lock = asyncio.Lock()
        self._clock = time.monotonic  # trocável nos testes

    async def connect(self, key: str, *, ack: bool = False) -> asyncio.Queue:
        """Registra a conexão de ``key`` e devolve a fila dela.

        Com ``ack``, a fila já nasce com o que o aparelho não confirmou e ainda é
        recente, na ordem em que foi enviado. É feito sob o mesmo lock do envio:
        nada chega duas vezes por corrida entre o reenvio e uma notificação nova.

        Uma conexão nova do mesmo aparelho substitui a antiga: a antiga, quando
        perceber que morreu, só se desregistra se ainda for ela (``disconnect``).
        """
        async with self._lock:
            queue: asyncio.Queue = asyncio.Queue()
            backlog: list[dict[str, Any]] = []
            if ack:
                self._pending.setdefault(key, OrderedDict())
                backlog = self._recent(key)
                for msg in backlog:
                    queue.put_nowait(msg)
            self._connections[key] = queue
            logger.info(f"[NotifBroadcaster] Connected ws_conn_id={key} total={len(self._connections)}"
                        + (f" ack, reenviando {len(backlog)}" if ack else ""))
        return queue

    async def add_backlog(
        self, key: str, queue: asyncio.Queue, notifications: list[dict[str, Any]], *, compact_mail: bool = False,
    ) -> int:
        """Soma à conexão ``queue`` de ``key`` notificações vindas do banco; devolve quantas entraram.

        Pula as que a lista em memória já tem (o ``id`` é o mesmo) e não faz nada se a
        conexão já foi substituída. Entram também na lista de espera: sem confirmação,
        voltam na conexão seguinte, como as outras.
        """
        async with self._lock:
            if self._connections.get(key) is not queue:
                return 0
            pend = self._pending.get(key)
            if pend is None:
                return 0
            entraram = 0
            for n in notifications:
                nid = str(n.get("id") or "")
                if not nid or nid in pend:
                    continue
                if self._stash(key, n):
                    queue.put_nowait(n)
                    entraram += 1
            if compact_mail:
                from core.email_watch.island import compact_replay

                # Antes de a rota iniciar o envio. A fila já contém tanto a
                # memória quanto o banco, sem duas cópias do mesmo id.
                backlog = []
                while not queue.empty():
                    backlog.append(queue.get_nowait())
                    queue.task_done()
                for msg in compact_replay(backlog):
                    nid = str(msg.get("id") or "")
                    if nid in pend:
                        pend[nid] = msg, pend[nid][1]
                    queue.put_nowait(msg)
            return entraram

    def _recent(self, key: str) -> list[dict[str, Any]]:
        """O que ``key`` não confirmou e ainda é recente; o resto sai da lista. Sob o lock."""
        from shared.ajustes import ajustes

        pend = self._pending.get(key)
        if not pend:
            return []
        window = ajustes().notifications.replay_window_s
        now = self._clock()
        for nid in [n for n, (_, ts) in pend.items() if now - ts > window]:
            pend.pop(nid, None)
        return [msg for msg, _ in pend.values()]

    async def disconnect(self, key: str, queue: asyncio.Queue) -> None:
        async with self._lock:
            if self._connections.get(key) is queue:
                self._connections.pop(key, None)
        logger.info(f"[NotifBroadcaster] Disconnected ws_conn_id={key}")

    async def register(self, ws_connection_id: str) -> tuple[str, Any]:
        """Register a new WebSocket connection for notifications.

        Returns (connection_id, async_generator).
        The generator yields notifications until disconnect.
        """
        queue = await self.connect(ws_connection_id)
        try:
            while True:
                item = await queue.get()
                yield item
        except asyncio.CancelledError:
            pass
        finally:
            await self.disconnect(ws_connection_id, queue)

    def _stash(self, key: str, notification: dict[str, Any]) -> bool:
        """Guarda até a confirmação, se ``key`` confirma e a notificação tem ``id``. Sob o lock."""
        pend = self._pending.get(key)
        nid = str(notification.get("id") or "")
        if pend is None or not nid:
            return False
        from shared.ajustes import ajustes

        cfg = ajustes().notifications
        pend[nid] = (notification, self._clock())
        pend.move_to_end(nid)
        while len(pend) > cfg.replay_max:
            pend.popitem(last=False)
        return True

    async def send_notification(self, ws_connection_id: str, notification: dict[str, Any]) -> bool:
        """Send a notification to a specific device by its ws_connection_id.

        Returns True if sent, False if device not connected. Aparelho que confirma
        e está sem conexão: a notificação fica guardada para quando ele voltar
        (e o retorno é False, porque não chegou a lugar nenhum ainda).
        """
        async with self._lock:
            self._stash(ws_connection_id, notification)
            queue = self._connections.get(ws_connection_id)
            if not queue:
                return False
            try:
                queue.put_nowait(notification)
                return True
            except asyncio.QueueFull:
                logger.warning(f"[NotifBroadcaster] Queue full for {ws_connection_id}")
                return False

    async def ack(self, key: str, notification_id: str) -> bool:
        """O aparelho confirmou: sai da lista. True se estava lá."""
        async with self._lock:
            pend = self._pending.get(key)
            return bool(pend is not None and pend.pop(str(notification_id), None) is not None)

    async def unconfirmed(self, key: str) -> list[dict[str, Any]]:
        """O que ``key`` ainda não confirmou e é recente, do mais velho ao mais novo."""
        async with self._lock:
            return self._recent(key)

    async def broadcast_to_all(self, notification: dict[str, Any]) -> int:
        """Broadcast notification to all connected devices. Returns count."""
        sent = 0
        async with self._lock:
            for ws_conn_id, queue in list(self._connections.items()):
                try:
                    queue.put_nowait(notification)
                    sent += 1
                except asyncio.QueueFull:
                    pass
        return sent

    @property
    def connection_count(self) -> int:
        return len(self._connections)


_device_notif_broadcaster: DeviceNotificationsBroadcaster | None = None


def get_device_notif_broadcaster() -> DeviceNotificationsBroadcaster:
    global _device_notif_broadcaster
    if _device_notif_broadcaster is None:
        _device_notif_broadcaster = DeviceNotificationsBroadcaster()
    return _device_notif_broadcaster
