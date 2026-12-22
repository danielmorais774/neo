"""A fila de atenção no banco: ``attention_item`` e ``attention_contact`` (§5.1).

SQL cru, sem modelo SQLModel (como ``presence_signal``). Guarda título, uma
linha e o ponteiro (``ref_json``) — nunca corpo de e-mail nem conversa (§11).
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

PENDING = "pending"
DELIVERED = "delivered"
DISMISSED = "dismissed"
EXPIRED = "expired"
SHADOW = "shadow"


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def add_item(
    db: Any, user_id: UUID, *, source: str, title: str, line: str = "", urgency: int = 50,
    notification_class: str | None = None, dedup_key: str | None = None,
    ref: dict[str, Any] | None = None, trigger: str = "any", not_before: datetime | None = None,
    expires_at: datetime | None = None, status: str = PENDING, hold_reason: str | None = None,
) -> UUID:
    """Grava um item. Mesma ``dedup_key`` pendente → atualiza o que existe.

    Na atualização o MAIS NOVO manda: linha, classe, urgência e motivo. É o que
    faz de um job um item só (``job:<id>``): a pergunta do meio vira o resultado
    quando ele chega, e não volta na volta como pergunta em aberto.
    """
    from sqlalchemy import text

    from shared.ajustes import ajustes

    if expires_at is None and status == PENDING:
        expires_at = _now() + timedelta(hours=ajustes().attention.item_ttl_h)
    params = {
        "id": uuid.uuid4(), "u": user_id, "source": source, "cls": notification_class,
        "dk": dedup_key, "title": (title or "")[:300], "line": (line or "")[:600],
        "ref": json.dumps(ref or {}, ensure_ascii=False), "urg": int(urgency),
        "trig": trigger, "nb": not_before, "exp": expires_at, "st": status, "why": hold_reason,
    }
    sql = (
        "INSERT INTO attention_item (id, user_id, source, notification_class, dedup_key, title, "
        "line, ref_json, urgency, trigger, not_before, expires_at, status, hold_reason) VALUES "
        "(:id, :u, :source, :cls, :dk, :title, :line, CAST(:ref AS JSONB), :urg, :trig, :nb, :exp, "
        ":st, :why)"
    )
    if dedup_key and status == PENDING:
        sql += (
            " ON CONFLICT (user_id, dedup_key) WHERE status = 'pending' AND dedup_key IS NOT NULL "
            "DO UPDATE SET title = EXCLUDED.title, line = EXCLUDED.line, ref_json = EXCLUDED.ref_json, "
            "notification_class = EXCLUDED.notification_class, urgency = EXCLUDED.urgency, "
            "hold_reason = EXCLUDED.hold_reason, expires_at = EXCLUDED.expires_at"
        )
    async with db.get_session() as session:
        row = (await session.execute(text(sql + " RETURNING id"), params)).first()
        await session.commit()
    return row[0]


async def pending_by_key(db: Any, user_id: UUID, dedup_key: str) -> UUID | None:
    """O item pendente com esta chave, se houver (no máximo um: índice único)."""
    from sqlalchemy import text

    async with db.get_session() as session:
        row = (await session.execute(
            text(
                "SELECT id FROM attention_item WHERE user_id = :u AND dedup_key = :k "
                "AND status = 'pending' LIMIT 1"
            ),
            {"u": user_id, "k": dedup_key},
        )).first()
    return row[0] if row else None


async def hold_notification(db: Any, notification_id: str, item_id: UUID) -> None:
    """Marca a ``user_notification`` como segurada: o replay do desktop a pula."""
    from sqlalchemy import text

    try:
        nid = UUID(str(notification_id))
    except ValueError:
        return  # notificação sem linha no banco (id sintético): nada a marcar
    async with db.get_session() as session:
        await session.execute(
            text("UPDATE user_notification SET held_by = :item WHERE id = :id"),
            {"item": item_id, "id": nid},
        )
        await session.commit()


async def pending_items(db: Any, user_id: UUID, *, triggers: tuple[str, ...] = ("any",),
                        now: datetime | None = None) -> list[dict[str, Any]]:
    from sqlalchemy import text

    now = now or _now()
    async with db.get_session() as session:
        rows = (await session.execute(
            text(
                "SELECT id, source, notification_class, title, line, ref_json, urgency, trigger, "
                "hold_reason, dedup_key, created_at FROM attention_item WHERE user_id = :u AND status = 'pending' "
                "AND trigger = ANY(:trig) AND (not_before IS NULL OR not_before <= :now) "
                "AND (expires_at IS NULL OR expires_at > :now) "
                "ORDER BY urgency DESC, created_at ASC"
            ),
            {"u": user_id, "trig": list(triggers), "now": now},
        )).mappings().all()
    return [dict(r) for r in rows]


async def users_with_pending(db: Any) -> list[UUID]:
    from sqlalchemy import text

    async with db.get_session() as session:
        rows = (await session.execute(
            text("SELECT DISTINCT user_id FROM attention_item WHERE status = 'pending'")
        )).all()
    return [r[0] for r in rows]


async def mark_delivered(db: Any, item_ids: list[UUID], *, contact_id: UUID | None, channel: str,
                         now: datetime | None = None) -> None:
    """Itens entregues (num contato) — e as notificações que eles seguravam, idem."""
    from sqlalchemy import text

    if not item_ids:
        return
    now = now or _now()
    async with db.get_session() as session:
        await session.execute(
            text(
                "UPDATE attention_item SET status = 'delivered', delivered_at = :now, "
                "channel = :ch, contact_id = :c WHERE id = ANY(:ids) AND status = 'pending'"
            ),
            {"now": now, "ch": channel, "c": contact_id, "ids": list(item_ids)},
        )
        # A notificação segurada saiu resumida no contato: não volta no replay.
        await session.execute(
            text(
                "UPDATE user_notification SET delivered_at = :now "
                "WHERE held_by = ANY(:ids) AND delivered_at IS NULL"
            ),
            {"now": now.replace(tzinfo=None), "ids": list(item_ids)},
        )
        await session.commit()


async def expire(db: Any, now: datetime | None = None) -> int:
    from sqlalchemy import text

    now = now or _now()
    async with db.get_session() as session:
        res = await session.execute(
            text(
                "UPDATE attention_item SET status = 'expired' WHERE status = 'pending' "
                "AND expires_at IS NOT NULL AND expires_at <= :now"
            ),
            {"now": now},
        )
        await session.commit()
    return res.rowcount or 0


async def dismiss(db: Any, user_id: UUID, *, item_id: UUID | None = None,
                  source: str | None = None) -> int:
    from sqlalchemy import text

    where = "user_id = :u AND status = 'pending'"
    params: dict[str, Any] = {"u": user_id}
    if item_id is not None:
        where += " AND id = :id"
        params["id"] = item_id
    if source:
        where += " AND source = :src"
        params["src"] = source
    async with db.get_session() as session:
        res = await session.execute(text(f"UPDATE attention_item SET status = 'dismissed' WHERE {where}"), params)
        await session.commit()
    return res.rowcount or 0


async def record_contact(db: Any, user_id: UUID, *, trigger: str, item_ids: list[UUID], channel: str,
                         mode: str, text_: str, decision_reason: str) -> UUID:
    from sqlalchemy import text

    cid = uuid.uuid4()
    async with db.get_session() as session:
        await session.execute(
            text(
                "INSERT INTO attention_contact (id, user_id, trigger, item_ids, channel, mode, text, "
                "decision_reason) VALUES (:id, :u, :t, CAST(:items AS JSONB), :ch, :m, :txt, :why)"
            ),
            {"id": cid, "u": user_id, "t": trigger, "items": json.dumps([str(i) for i in item_ids]),
             "ch": channel, "m": mode, "txt": text_, "why": decision_reason},
        )
        await session.commit()
    return cid


# ── F3: porteiro, botões e rotina ────────────────────────────────────────────

#: Prefixo do ``decision_reason`` de um contato simulado (teste rápido): nunca
#: conta como o bom dia de verdade.
SIMULATED = "simulated"


async def recent_contacts(db: Any, user_id: UUID, *, since: datetime) -> list[dict[str, Any]]:
    from sqlalchemy import text

    async with db.get_session() as session:
        rows = (await session.execute(
            text(
                "SELECT id, trigger, decision_reason, text, created_at FROM attention_contact "
                "WHERE user_id = :u AND created_at >= :since ORDER BY created_at"
            ),
            {"u": user_id, "since": since},
        )).mappings().all()
    return [dict(r) for r in rows]


async def users_to_attend(db: Any) -> list[UUID]:
    """Quem o laço visita: com item pendente, ou com sinal de presença nas últimas 24 h
    (o bom dia segurado por janela/silêncio sai sem item nenhum na fila)."""
    from sqlalchemy import text

    async with db.get_session() as session:
        rows = (await session.execute(text(
            "SELECT user_id FROM attention_item WHERE status = 'pending' "
            "UNION SELECT user_id FROM presence_signal WHERE server_ts >= now() - interval '1 day'"
        ))).all()
    return [r[0] for r in rows]


async def dedup_seen(db: Any, user_id: UUID, dedup_key: str) -> bool:
    """Já existe item com esta chave (em qualquer estado)? Para "1 por rotina por dia"."""
    from sqlalchemy import text

    async with db.get_session() as session:
        row = (await session.execute(
            text("SELECT 1 FROM attention_item WHERE user_id = :u AND dedup_key = :k LIMIT 1"),
            {"u": user_id, "k": dedup_key},
        )).first()
    return row is not None


async def record_reaction(db: Any, user_id: UUID, contact_id: UUID, reaction: str,
                          now: datetime | None = None) -> bool:
    from sqlalchemy import text

    now = now or _now()
    async with db.get_session() as session:
        res = await session.execute(
            text(
                "UPDATE attention_contact SET reaction = :r, reaction_at = :now "
                "WHERE id = :c AND user_id = :u"
            ),
            {"r": reaction, "now": now, "c": contact_id, "u": user_id},
        )
        await session.commit()
    return bool(res.rowcount)


async def snooze_contact(db: Any, user_id: UUID, contact_id: UUID, *, minutes: float,
                         now: datetime | None = None) -> int:
    """Botão "Depois": os itens do contato voltam à fila, só a partir de ``now + minutes``."""
    from sqlalchemy import text

    now = now or _now()
    nb = now + timedelta(minutes=minutes)
    async with db.get_session() as session:
        res = await session.execute(
            text(
                "UPDATE attention_item SET status = 'pending', not_before = :nb, delivered_at = NULL, "
                "contact_id = NULL, channel = NULL, "
                "expires_at = GREATEST(COALESCE(expires_at, :nb), :nb + interval '1 hour') "
                "WHERE user_id = :u AND contact_id = :c AND status = 'delivered' "
                # O mesmo job já tem item novo na fila (``job:<id>``): esse manda, e a
                # volta deste bateria no índice único das pendentes.
                "AND NOT EXISTS (SELECT 1 FROM attention_item p WHERE p.user_id = attention_item.user_id "
                "AND p.dedup_key = attention_item.dedup_key AND p.status = 'pending')"
            ),
            {"nb": nb, "u": user_id, "c": contact_id},
        )
        await session.commit()
    return res.rowcount or 0
