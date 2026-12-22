"""Canais e blocos por HTTP (docs/canais-plan.md §8).

C1: a lista de canais e os blocos de um canal. C2: a prévia do "Vai para" (o
roteador sem gravar nada), o "mover" e a medida de acerto do roteador. Mandar a
mensagem no canal é pelo turno normal (gRPC/HTTP com ``metadata.channel``).
Guarda de dado pessoal (``require_owner``); o dono sai da credencial, com a
mesma regra da presença e da atenção.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from api.auth.principal import Principal, require_owner
from db.async_client import AsyncPostgresClient

router = APIRouter(prefix="/api/v1/channels", tags=["channels"])
logger = logging.getLogger(__name__)

_db: AsyncPostgresClient | None = None


def set_db(db: AsyncPostgresClient | None) -> None:
    global _db
    _db = db


def _store() -> Any:
    from core.channels import ChannelStore

    if _db is None:
        raise HTTPException(status_code=503, detail="DB unavailable")
    return ChannelStore(_db)


async def _owner(principal: Principal, user_id: str | None, request: Request) -> Any:
    from api.routes import presence as presence_routes

    return await presence_routes._owner(principal, user_id, request)


@router.get("")
async def list_channels(
    request: Request,
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    store = _store()
    dono = await _owner(principal, user_id, request)
    return {"channels": await store.list_channels(dono)}


class CreateBody(BaseModel):
    name: str


@router.post("", status_code=201)
async def create_channel(
    body: CreateBody,
    request: Request,
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    """Canal novo (botão "+" do desktop): blocos por assunto, sem Live."""
    from core.channels.store import ChannelError

    store = _store()
    dono = await _owner(principal, user_id, request)
    try:
        return await store.create_channel(dono, body.name)
    except ChannelError as exc:
        raise _channel_http(exc)


def _channel_http(exc: Exception) -> HTTPException:
    from core.channels.store import ChannelBusyError, ChannelExistsError, ChannelNotFoundError

    if isinstance(exc, ChannelNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, (ChannelExistsError, ChannelBusyError)):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=400, detail=str(exc))


@router.patch("/{slug}")
async def rename_channel(
    slug: str,
    body: CreateBody,
    request: Request,
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    """Renomeia um canal dele (o slug acompanha o nome). #geral e #agenda não mudam."""
    from core.channels.store import ChannelError

    store = _store()
    dono = await _owner(principal, user_id, request)
    try:
        return await store.rename_channel(dono, slug, body.name)
    except ChannelError as exc:
        raise _channel_http(exc)


@router.delete("/{slug}")
async def delete_channel(
    slug: str,
    request: Request,
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    """Apaga um canal dele: some da tela e do roteador, sem apagar nada do banco."""
    from core.channels.store import ChannelError

    store = _store()
    dono = await _owner(principal, user_id, request)
    try:
        return await store.delete_channel(dono, slug)
    except ChannelError as exc:
        raise _channel_http(exc)


@router.get("/{slug}/blocks")
async def list_blocks(
    slug: str,
    request: Request,
    before: str | None = Query(default=None, description="ISO; blocos com atividade antes disto"),
    limit: int = Query(default=20, ge=1, le=100),
    messages: int = Query(default=3, ge=0, le=20),
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    store = _store()
    dono = await _owner(principal, user_id, request)
    antes: datetime | None = None
    if before:
        try:
            antes = datetime.fromisoformat(before.replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(status_code=400, detail="before inválido (use ISO 8601)")
        # As colunas são `timestamp without time zone` em UTC.
        if antes.tzinfo is not None:
            antes = antes.astimezone(timezone.utc).replace(tzinfo=None)
    try:
        blocks = await store.list_blocks(dono, slug, before=antes, limit=limit, messages=messages)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"channel": slug, "blocks": blocks, "count": len(blocks)}


class RouteBody(BaseModel):
    text: str
    #: Bloco escolhido no seletor "Vai para" (R1), ou "new" para um bloco novo.
    pick: str | None = None
    #: Perguntar ao modelo leve (J4, canais-contexto §8): o desktop manda depois de uma pausa,
    #: quando a primeira prévia voltou com ``judge_wanted``. O veredito vale para o turno.
    judge: bool = False


class MoveBody(BaseModel):
    #: Id do bloco de destino, ou "new" para um bloco novo.
    target_session_id: str


@router.get("/stats")
async def route_stats(
    request: Request,
    days: float = Query(default=7, ge=1, le=90),
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    """Acerto do roteador: 1 − movidas/roteadas, por regra (C5 decide a R4 com isto)."""
    store = _store()
    dono = await _owner(principal, user_id, request)
    return await store.route_stats(dono, days=days)


@router.post("/{slug}/route")
async def preview_route(
    slug: str,
    body: RouteBody,
    request: Request,
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    """Prévia do "Vai para": em qual bloco a mensagem entraria, e por quê. Não grava mensagem.

    Com o juiz valendo (``judge_mode = "on"``): ``judge_wanted`` diz que o código não tem
    certeza; com ``judge: true``, o modelo leve decide (R4) e o veredito fica guardado para
    o turno mandar para onde a prévia mostrou.
    """
    from core.channels import judge
    from core.channels.router import Settings, parse_pick, route
    from core.channels.store import route_candidates, route_evidence

    store = _store()
    dono = await _owner(principal, user_id, request)
    try:
        kind = await store.channel_kind(dono, slug)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    try:
        pick = parse_pick(body.pick)
    except ValueError:
        raise HTTPException(status_code=400, detail="pick inválido")
    settings = Settings.from_ajustes()
    blocks = await route_candidates(_db, dono)
    evidence = await route_evidence(_db, dono, body.text, blocks) if settings.body_match else None
    now = datetime.now(timezone.utc)
    r = route(body.text, slug, kind, blocks, now, pick=pick, settings=settings, evidence=evidence)
    ai = getattr(request.app.state, "ai_service", None)
    llm = judge.llm_from_router(_db, ai.llm) if ai is not None and getattr(ai, "llm", None) else None
    try:
        r, extra = await judge.preview(_db, llm, user_id=dono, text=body.text, channel=slug, blocks=blocks,
                                       evidence=evidence, route=r, now=now, rs=settings,
                                       s=judge.JudgeSettings.from_ajustes(), ask=body.judge)
    except Exception as exc:  # noqa: BLE001 — sem o juiz, a prévia é a do código
        logger.warning("[channels] prévia sem o juiz: %s", exc)
        extra = {"judge_wanted": False}
    return {**r.as_dict(), **extra}


@router.get("/{slug}/suggestions")
async def suggestions(
    slug: str,
    request: Request,
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    """Os chips do compositor (canais-contexto §9): ``{enabled, based_on, items: [{text, session_id, title}]}``.

    Gera quando a última mensagem do canal mudou (uma chamada ao slot
    ``channel_router``), senão devolve as guardadas. ``enabled: false`` com
    ``suggest_enabled`` desligado no neo.toml.
    """
    from core.channels import judge
    from core.channels.suggestions import suggestions_for

    store = _store()
    dono = await _owner(principal, user_id, request)
    try:
        await store.channel_kind(dono, slug)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    ai = getattr(request.app.state, "ai_service", None)
    llm = judge.llm_from_router(_db, ai.llm) if ai is not None and getattr(ai, "llm", None) else None
    return await suggestions_for(_db, llm, dono, slug)


@router.delete("/blocks/{session_id}")
async def delete_block(
    session_id: UUID,
    request: Request,
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    """Remove um bloco: some do canal e do roteador, sem apagar nada do banco."""
    from core.channels.store import BlockBusyError, BlockNotFoundError

    store = _store()
    dono = await _owner(principal, user_id, request)
    try:
        return await store.delete_block(dono, session_id)
    except BlockNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except BlockBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/messages/{message_id}/move")
async def move_message(
    message_id: UUID,
    body: MoveBody,
    request: Request,
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    """Leva a mensagem dele e a resposta para outro bloco (ou um novo). Conta como correção."""
    from core.channels.store import MoveError

    store = _store()
    dono = await _owner(principal, user_id, request)
    alvo: UUID | str = "new"
    if body.target_session_id != "new":
        try:
            alvo = UUID(body.target_session_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="target_session_id inválido")
    try:
        return await store.move_message(dono, message_id, alvo)
    except MoveError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
