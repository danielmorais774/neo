"""Entrega de notificação ao desktop: o PONTO ÚNICO (presence-attention §5.2, F2).

Antes, cinco produtores (jobs, liberação, WhatsApp ×2, eventos) repetiam os
mesmos passos: gravar ``user_notification``, publicar no broker (gRPC) e mandar
a cada aparelho (WebSocket). Não havia onde segurar uma notificação. Agora o
produtor continua gravando a linha e montando a mensagem como antes, e chama
``deliver`` para o "enviar" — que passa pelo portão de atenção:

- ``NEO_ATTENTION_MODE=off``: envia como sempre, pelos MESMOS canais de antes
  (``broker`` e ``devices`` dizem quais; a liberação nunca usou o broker, a
  mensagem de WhatsApp sem missão nunca usou o WebSocket);
- ``shadow``: envia como sempre, mas decide, loga e grava o que TERIA segurado
  (item ``shadow``) — a medição antes de ligar;
- ``on``: segura (ausente, ocupado, modo silencioso, janela de exclusão) ou
  envia. A segurada vira item ``pending`` na fila e ganha ``held_by``; sai num
  contato só quando ele voltar (``core/attention/release.py``).

Qualquer erro no portão = envia como sempre. Perder notificação é pior do que
não segurar.

Duas regras do 26/11 (Sistema X, rotina "lazer" de foco):

- o que ele está ESPERANDO passa o portão mesmo com ele ocupado (``_awaited``:
  mensagem dele na conversa da notificação há menos de ``[attention].awaited_min``);
- um job é UM item na fila (``dedup_key="job:<id>"``): o aviso do meio, a pergunta
  e o resultado se substituem, e o mais novo manda. Se o mais novo sai direto, o
  que estava segurado do mesmo job entra no chat em silêncio antes dele
  (``_flush_superseded``) — senão voltaria na volta como coisa nova.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)

MODE_OFF = "off"
MODE_SHADOW = "shadow"
MODE_ON = "on"


def attention_mode() -> str:
    from shared.config import get_settings

    s = get_settings()
    mode = (getattr(s, "neo_attention_mode", MODE_OFF) or MODE_OFF).strip().lower()
    if mode not in (MODE_OFF, MODE_SHADOW, MODE_ON):
        return MODE_OFF
    # Sem presença não há como decidir: o portão não liga sozinho.
    if mode != MODE_OFF and not getattr(s, "neo_presence_enabled", False):
        return MODE_OFF
    return mode


@dataclass(frozen=True)
class Delivery:
    pushed: bool
    sent: int
    reason: str
    item_id: UUID | None = None


async def push_now(db: Any, user_id: UUID, notif: dict[str, Any], *, broker: Any = None,
                   devices: bool = True) -> int:
    """Envia agora pelos canais pedidos. Devolve em quantos aparelhos chegou. Nunca levanta."""
    if broker is not None:
        try:
            await broker.publish(user_id, notif)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[delivery] broker publish falhou (%s): %s", notif.get("kind"), exc)
    sent: set[str] = set()
    if devices:
        try:
            from core.notifications.device_notif_broadcaster import get_device_notif_broadcaster

            broadcaster = get_device_notif_broadcaster()
            for device in await db.get_connected_devices(user_id):
                for key in (device.device_id, getattr(device, "ws_connection_id", None)):
                    if key and key not in sent and await broadcaster.send_notification(key, notif):
                        sent.add(key)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[delivery] envio por aparelho falhou (%s): %s", notif.get("kind"), exc)
    return len(sent)


async def _awaited(db: Any, session_id: str, now: datetime) -> bool:
    """Ele escreveu nesta conversa há pouco? Então o que chega nela é o que ele espera.

    Mede pela última mensagem ``user`` da sessão (o chat e o painel da aba gravam
    ali). Sem sessão, ou com ``awaited_min`` 0, nunca. Erro = não (o portão segue
    como antes).
    """
    from shared.ajustes import ajustes

    minutes = ajustes().attention.awaited_min
    if not session_id or minutes <= 0:
        return False
    try:
        sid = UUID(str(session_id))
    except ValueError:
        return False
    from sqlalchemy import text

    since = (now - timedelta(minutes=minutes)).astimezone(timezone.utc).replace(tzinfo=None)
    try:
        async with db.get_session() as session:
            row = (await session.execute(
                text(
                    "SELECT 1 FROM conversation_message WHERE session_id = :s AND role = 'user' "
                    "AND created_at >= :since LIMIT 1"
                ),
                {"s": sid, "since": since},
            )).first()
    except Exception as exc:  # noqa: BLE001
        logger.warning("[attention] 'esperando' não medido: %s", exc)
        return False
    return row is not None


async def gate_decision(db: Any, user_id: UUID, notification_class: str, *,
                        session_id: str = "") -> Any:
    """A decisão do portão para esta notificação, agora."""
    from core.attention.gate import decide
    from core.attention.policy import PolicyStore
    from core.presence.state import ACTIVE, BUSY, UNKNOWN, rules_from_settings
    from core.presence.tracker import get_tracker
    from shared.ajustes import ajustes

    now = datetime.now(timezone.utc)
    rules = rules_from_settings()
    try:
        presence = (await get_tracker().snapshot(db, user_id, now))["state"]
    except Exception as exc:  # noqa: BLE001
        logger.warning("[delivery] presença indisponível, tratando como unknown: %s", exc)
        presence = UNKNOWN
    from core.presence import turns
    from core.presence.routine_store import focus_now

    policy = await PolicyStore(db).load(user_id)
    if presence == ACTIVE and await focus_now(db, user_id, now) is not None:
        presence = BUSY  # janela de rotina "focus" (F3b)
    in_turn = turns.in_turn(user_id)
    # No turno também: o que sai na conversa do turno é a resposta (27/11, notícias).
    awaited = (presence == BUSY or in_turn) and await _awaited(db, session_id, now)
    return decide(
        notification_class, presence, policy, now, now.astimezone(rules.tz),
        bypass_classes=frozenset(ajustes().attention.window_bypass_classes),
        in_turn=in_turn, awaited=awaited,
    )


async def _flush_superseded(db: Any, user_id: UUID, dedup_key: str | None) -> int:
    """A mensagem nova do job vai sair direto: o que estava segurado dele sai antes, em silêncio.

    Fica no chat, na ordem (é histórico da conversa), mas sem popup: o que está
    saindo agora já diz onde o job está. O item fecha como entregue (canal
    ``superseded``) e não volta na volta. Nunca levanta.
    """
    if not dedup_key:
        return 0
    try:
        from core.attention import queue
        from core.attention.release import _as_message, _held_notifications

        item_id = await queue.pending_by_key(db, user_id, dedup_key)
        if item_id is None:
            return 0
        held = await _held_notifications(db, [item_id])
        for row in held:
            await push_now(db, user_id, _as_message(row, quiet=True), broker=None, devices=True)
        await queue.mark_delivered(db, [item_id], contact_id=None, channel="superseded")
        logger.info("[attention] %s: %d segurada(s) do mesmo job entregue(s) em silêncio", dedup_key, len(held))
        return len(held)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[attention] segurado do mesmo job não despejado (%s): %s", dedup_key, exc)
        return 0


async def deliver(
    db: Any,
    user_id: UUID | None,
    notif: dict[str, Any],
    *,
    notification_class: str,
    broker: Any = None,
    devices: bool = True,
    failed: bool = False,
    dedup_key: str | None = None,
) -> Delivery:
    """Envia ``notif`` (já gravada em ``user_notification``) ou segura na fila.

    ``dedup_key``: notificações com a mesma chave são UM item na fila (o mais novo
    manda). Os jobs usam ``job:<id>``.
    """
    if user_id is None:
        # Os produtores de antes não enviavam nada sem dono (o _fanout dos jobs
        # pulava os dois canais): idem aqui.
        return Delivery(True, 0, "sem_dono")

    payload = notif.get("payload") or {}
    if payload.get("attention_quiet") is True:
        sent = await push_now(db, user_id, notif, broker=broker, devices=devices)
        return Delivery(True, sent, "quiet")

    mode = attention_mode()
    if mode == MODE_OFF:
        return Delivery(True, await push_now(db, user_id, notif, broker=broker, devices=devices), "off")

    try:
        decision = await gate_decision(db, user_id, notification_class,
                                       session_id=str(payload.get("session_id") or ""))
    except Exception as exc:  # noqa: BLE001
        logger.warning("[attention] portão falhou, enviando como sempre: %s", exc)
        return Delivery(True, await push_now(db, user_id, notif, broker=broker, devices=devices), "gate_error")

    if decision.push:
        logger.info("[attention] %s: envia (%s) — %s", notification_class, decision.reason, notif.get("title"))
        if mode == MODE_ON:
            await _flush_superseded(db, user_id, dedup_key)
        return Delivery(True, await push_now(db, user_id, notif, broker=broker, devices=devices),
                        decision.reason)

    from core.attention import queue
    from core.attention.gate import urgency_for

    item_kwargs = dict(
        source="notification", notification_class=notification_class,
        # A CONCLUSÃO da entrega, quando houver (docs/resposta-final-e-bastidores-plan.md,
        # C7): o corpo inteiro levava o bloco de itens e o caminho do diário para o
        # "Enquanto você estava fora" e para a fala do contato.
        title=str(notif.get("title") or "Neo"),
        line=str(payload.get("conclusion") or notif.get("body") or "")[:600],
        urgency=urgency_for(notification_class, failed=failed),
        ref={"notification_id": str(notif.get("id") or ""), "kind": notif.get("kind"),
             "session_id": payload.get("session_id") or "",
             **({"job_id": str(payload["job_id"])} if payload.get("job_id") else {})},
        hold_reason=decision.reason, dedup_key=dedup_key,
    )
    if mode == MODE_SHADOW:
        try:
            await queue.add_item(db, user_id, status=queue.SHADOW, **item_kwargs)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[attention] sombra não gravou: %s", exc)
        logger.info("[attention:sombra] %s TERIA sido segurada (%s) — %s",
                    notification_class, decision.reason, notif.get("title"))
        return Delivery(True, await push_now(db, user_id, notif, broker=broker, devices=devices),
                        f"shadow:{decision.reason}")

    try:
        item_id = await queue.add_item(db, user_id, **item_kwargs)
        await queue.hold_notification(db, str(notif.get("id") or ""), item_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[attention] não consegui segurar, enviando como sempre: %s", exc)
        return Delivery(True, await push_now(db, user_id, notif, broker=broker, devices=devices), "hold_error")
    logger.info("[attention] %s segurada (%s) — %s", notification_class, decision.reason, notif.get("title"))
    return Delivery(False, 0, decision.reason, item_id)
