"""Política de contato e fila de atenção por HTTP (presence-attention §6.2, F2).

Para o seletor rápido do notch/tray e o painel: ler a política e o que está
guardado, e trocar o modo. Grava pelo mesmo ``PolicyStore`` das tools (que valida
em código e escreve no PKS). Guarda de dado pessoal (``require_owner``).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from api.auth.principal import Principal, owner_of, require_owner
from db.async_client import AsyncPostgresClient

router = APIRouter(prefix="/api/v1/attention", tags=["attention"])

_db: AsyncPostgresClient | None = None


def set_db(db: AsyncPostgresClient | None) -> None:
    global _db
    _db = db


class ModeBody(BaseModel):
    mode: str
    until: str | None = None


async def _owner(principal: Principal, user_id: str | None, request: Request) -> UUID:
    """A mesma regra da rota de presença: credencial; sem ela, quem mandou sinal por último."""
    from api.routes import presence as presence_routes

    return await presence_routes._owner(principal, user_id, request)


def _exec(user_id: UUID) -> Any:
    from modules.attention import AttentionToolExecutor

    if _db is None:
        raise HTTPException(status_code=503, detail="DB unavailable")
    ex = AttentionToolExecutor(db=_db)
    ex.set_context(user_id)
    return ex


@router.get("/policy")
async def get_policy(
    request: Request,
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    return await _exec(await _owner(principal, user_id, request)).execute("contact_policy_get", {})


@router.put("/mode")
async def put_mode(
    body: ModeBody,
    request: Request,
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    out = await _exec(await _owner(principal, user_id, request)).execute(
        "contact_mode_set", {"mode": body.mode, "until": body.until or ""},
    )
    if not out.get("ok"):
        raise HTTPException(status_code=400, detail=out.get("erro") or "modo recusado")
    return out


@router.get("/items")
async def get_items(
    request: Request,
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    from core.attention import queue

    if _db is None:
        raise HTTPException(status_code=503, detail="DB unavailable")
    dono = await _owner(principal, user_id, request)
    items = await queue.pending_items(_db, dono, triggers=("any", "arrival"),
                                      now=datetime.now(timezone.utc))
    return {"items": [
        {"id": str(i["id"]), "source": i["source"], "class": i["notification_class"], "title": i["title"],
         "line": i["line"], "urgency": i["urgency"], "trigger": i["trigger"],
         "hold_reason": i["hold_reason"], "created_at": i["created_at"].isoformat()}
        for i in items
    ]}



class TestBody(BaseModel):
    notification_class: str = "result"


@router.post("/test")
async def post_test_notification(
    body: TestBody,
    request: Request,
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    """Teste rápido: uma notificação pelo ``deliver()`` de verdade (segura ou envia, e por quê)."""
    from core.attention.release import _ctx
    from core.presence.simulate import send_test_notification

    if _db is None:
        raise HTTPException(status_code=503, detail="DB unavailable")
    dono = await _owner(principal, user_id, request)
    try:
        return await send_test_notification(_db, _ctx.get("broker"), dono, body.notification_class)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/contacts")
async def get_contacts(
    request: Request,
    limit: int = Query(default=10, ge=1, le=50),
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    """Os últimos contatos do Neo (o que saiu na volta), para a tela de teste."""
    from sqlalchemy import text

    if _db is None:
        raise HTTPException(status_code=503, detail="DB unavailable")
    dono = await _owner(principal, user_id, request)
    async with _db.get_session() as session:
        rows = (await session.execute(
            text(
                "SELECT id, trigger, channel, mode, text, decision_reason, created_at, "
                "jsonb_array_length(item_ids) AS n FROM attention_contact WHERE user_id = :u "
                "ORDER BY created_at DESC LIMIT :n"
            ),
            {"u": dono, "n": limit},
        )).mappings().all()
    return {"contacts": [
        {"id": str(r["id"]), "trigger": r["trigger"], "channel": r["channel"], "mode": r["mode"],
         "text": r["text"], "reason": r["decision_reason"], "items": r["n"],
         "created_at": r["created_at"].isoformat()}
        for r in rows
    ]}


class ContactActionBody(BaseModel):
    #: ``news`` (tocou o resumo), ``open`` (abriu o chat), ``later`` (Depois),
    #: ``dismiss`` (fechou sem agir).
    action: str


_REACTION = {"news": "accepted", "open": "accepted", "later": "later", "dismiss": "ignored"}


@router.post("/contacts/{contact_id}/action")
async def post_contact_action(contact_id: str, body: ContactActionBody, request: Request) -> dict:
    """Botão do contato no desktop (F3): registra a reação e, no "Depois", devolve os itens à fila.

    Só aparelho pareado (o mesmo token da presença): o dono sai do token, nunca do
    corpo. "Ouvir resumo" toca no próprio Mac (player local); aqui só fica a reação.
    """
    from api.routes import presence as presence_routes
    from core.attention import queue
    from shared.ajustes import ajustes

    if _db is None:
        raise HTTPException(status_code=503, detail="DB unavailable")
    device = await presence_routes._paired_device(request)
    reaction = _REACTION.get(body.action)
    if reaction is None:
        raise HTTPException(status_code=400, detail=f"ação inválida: {body.action} ({', '.join(_REACTION)})")
    try:
        cid = UUID(contact_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="contact_id inválido")
    if not await queue.record_reaction(_db, device.user_id, cid, reaction):
        raise HTTPException(status_code=404, detail="contato não encontrado")
    out: dict[str, Any] = {"ok": True, "reaction": reaction}
    if body.action == "later":
        minutes = ajustes().attention.later_min
        try:
            out["requeued"] = await queue.snooze_contact(_db, device.user_id, cid, minutes=minutes)
        except Exception:  # noqa: BLE001 — item já pendente com a mesma chave: fica o mais novo
            out["requeued"] = 0
        out["minutes"] = minutes
    return out
