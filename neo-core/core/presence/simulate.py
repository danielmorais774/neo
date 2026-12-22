"""Teste rápido do presence + atenção: sair, voltar e notificar sem esperar minutos.

Testar "bloqueio o Mac 16 min e volto" leva 16 min. Aqui o mesmo caminho de
produção roda em segundos:

- ``simulate_presence(leave)``: grava um ``locked`` SIMULADO
  (``context.synthetic``) no log e na máquina de estados do aparelho dele;
- ``simulate_presence(return, away_min=N)``: grava um ``unlocked`` simulado que
  finge N minutos fora — a chegada sai na hora, e a fila é entregue como numa
  volta de verdade (mesmo ``release_if_due``); com ``greeting=True`` o contato sai
  como bom dia (F3), marcado ``simulated`` no ``decision_reason``;
- ``send_test_notification(classe)``: uma notificação de teste pelo ``deliver()``
  de verdade — diz se o portão segurou ou enviou, e por quê.

Garantias: simulação nunca é (nem consome) o "bom dia" de verdade; uma entrada
real depois de uma pausa desfaz a saída simulada (``Machine.synthetic_lock``); o
relatório de calibração ignora os sinais simulados. Usado pelas rotas
``POST /api/v1/presence/simulate`` e ``POST /api/v1/attention/test``, pelos botões
da tela Presença e por ``scripts/attention_e2e.py``.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)

#: Dispositivo usado quando ele nunca mandou sinal (a simulação ainda funciona).
FALLBACK_DEVICE = "simulado"


async def _device_of(db: Any, user_id: UUID) -> str:
    from sqlalchemy import text

    async with db.get_session() as session:
        found = (await session.execute(
            text("SELECT device_id FROM presence_signal WHERE user_id = :u ORDER BY id DESC LIMIT 1"),
            {"u": user_id},
        )).scalar()
    return found or FALLBACK_DEVICE


async def simulate_presence(db: Any, user_id: UUID, event: str, *, away_min: float | None = None,
                            greeting: bool = False) -> dict[str, Any]:
    from core.attention.release import release_if_due
    from core.presence import signals as presence_signals
    from core.presence import state as st
    from core.presence.tracker import get_tracker
    from shared.ajustes import ajustes

    if event not in ("leave", "return"):
        raise ValueError("event deve ser 'leave' ou 'return'")
    now = datetime.now(timezone.utc)
    context: dict[str, Any] = {"synthetic": True}
    if event == "return" and away_min:
        context["synthetic_away_s"] = float(away_min) * 60
    sig = presence_signals.Signal(
        event="locked" if event == "leave" else "unlocked",
        device_ts=now, idle_s=0.0, context=context, late=False,
    )
    device_id = await _device_of(db, user_id)
    tracker = get_tracker()
    await tracker.ensure(db, user_id)
    await presence_signals.record(db, user_id=user_id, device_id=device_id, signals=[sig],
                                  retention_days=ajustes().presence.retention_days)
    fired = await tracker.feed(db, user_id, device_id, [
        st.Sig(ts=now, event=sig.event, idle_s=0.0, context=context),
    ])
    contact_id = None
    if event == "return":
        # ``greeting``: o contato sai como bom dia (saudação + notícias + rotina),
        # marcado como simulado — o bom dia de verdade continua devido.
        contact_id = await release_if_due(db, user_id, arrived=any(not t.late for t in fired) or greeting,
                                          cause="simulate",
                                          force_trigger="first_of_day" if greeting else None)
    snap = await tracker.snapshot(db, user_id)
    logger.info("[presence] simulação %s (%s): estado %s, gatilhos %s, contato %s",
                event, device_id, snap["state"], [t.kind for t in fired], contact_id)
    return {
        "ok": True,
        "event": event,
        "device_id": device_id,
        "state": snap["state"],
        "line": snap["line"],
        "triggers": [{"kind": t.kind, "away_for_s": t.away_for_s} for t in fired],
        "contact_id": str(contact_id) if contact_id else None,
    }


async def send_test_notification(db: Any, broker: Any, user_id: UUID, notification_class: str) -> dict[str, Any]:
    from core.attention.gate import CLASSES
    from core.notifications.delivery import attention_mode, deliver

    if notification_class not in CLASSES:
        raise ValueError(f"classe inválida: {notification_class} ({', '.join(CLASSES)})")
    sid = ""
    try:
        from core.suporte.painel import sessao_do_desktop

        atual = await sessao_do_desktop(db, user_id)
        sid = str(atual.id) if atual is not None else ""
    except Exception:  # noqa: BLE001
        pass
    from core.presence.state import rules_from_settings

    # No fuso do Neo: o container roda em UTC.
    hora = datetime.now(timezone.utc).astimezone(rules_from_settings().tz).strftime("%H:%M:%S")
    title = "Teste do portão"
    body = f"Notificação de teste ({notification_class}) criada às {hora}."
    payload = {"session_id": sid, "text": body, "kind_detail": "attention_test"}
    row = await db.create_notification(user_id=user_id, mission_id=None, kind="chat_message",
                                       title=title, body=body, payload=payload)
    notif = {
        "id": str(row.id), "user_id": str(user_id), "mission_id": "", "kind": "chat_message",
        "title": title, "body": body, "description": body, "payload": payload,
        "created_at_unix": int(row.created_at.timestamp()) if row.created_at else 0,
    }
    d = await deliver(db, user_id, notif, notification_class=notification_class, broker=broker, devices=True)
    return {"ok": True, "mode": attention_mode(), "class": notification_class, "pushed": d.pushed,
            "devices": d.sent, "reason": d.reason, "item_id": str(d.item_id) if d.item_id else None}
