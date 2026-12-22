"""Configuração de rotinas e publicação de bots pelo dono da Oficina."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from api.auth.principal import Principal, require_owner
from core.crew import bot_routines
from core.crew.store import TaskConflict
from core.scheduler.service import ScheduleValidationError
from core.scheduler.timing import ScheduleError

router = APIRouter()


async def _context(principal: Principal = Depends(require_owner)):
    from api.routes.crew import context

    return await context(principal)


async def _bot(ctx, bot_id: UUID, *, change: bool = False, require_enabled: bool = True) -> dict:
    if change and not ctx.config.enabled:
        raise HTTPException(409, "A Oficina está desativada.")
    bot = await ctx.store.agent(bot_id)
    if bot is None or require_enabled and not bot["enabled"]:
        raise HTTPException(404, "Bot indisponível.")
    return bot


class RoutineBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=160)
    request: str = Field(min_length=1, max_length=4000)
    schedule_kind: Literal["once", "interval", "cron"]
    schedule_expr: str = Field(min_length=1, max_length=160)
    timezone: str = Field(default="America/Fortaleza", min_length=1, max_length=64)
    source: Literal["none", "room"] = "none"
    room_id: UUID
    condition: Literal["always", "mac_online"] = "always"
    enabled: bool = Field(default=False, strict=True)


class RoutineToggle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(strict=True)


class PublicationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=0, strict=True)
    include_instructions: bool = Field(default=False, strict=True)


def _poke(request: Request) -> None:
    if tick := getattr(request.app.state, "scheduler_tick", None):
        tick.poke()


@router.get("/bots/{bot_id}/routines")
async def routines(bot_id: UUID, ctx=Depends(_context)) -> dict:
    await _bot(ctx, bot_id, require_enabled=False)
    return {"routines": await bot_routines.list_routines(ctx.store, bot_id)}


@router.post("/bots/{bot_id}/routines", status_code=201)
async def create_routine(bot_id: UUID, body: RoutineBody, request: Request, ctx=Depends(_context)) -> dict:
    bot = await _bot(ctx, bot_id, change=True)
    return await _save_routine(request, ctx, bot, body, None)


@router.patch("/bots/{bot_id}/routines/{routine_id}")
async def edit_routine(bot_id: UUID, routine_id: UUID, body: RoutineBody | RoutineToggle,
                       request: Request, ctx=Depends(_context)) -> dict:
    bot = await _bot(ctx, bot_id, change=body.enabled, require_enabled=body.enabled)
    return await _save_routine(request, ctx, bot, body, routine_id)


async def _save_routine(request, ctx, bot, body, routine_id) -> dict:
    try:
        routine = await bot_routines.save_routine(
            ctx.store, bot, body.model_dump(), routine_id=routine_id, device=ctx.device_id,
        )
    except (ScheduleValidationError, ScheduleError) as exc:
        raise HTTPException(422, str(exc)) from exc
    if routine is None:
        raise HTTPException(404, "Rotina não encontrada.")
    _poke(request)
    return routine


@router.delete("/bots/{bot_id}/routines/{routine_id}")
async def delete_routine(bot_id: UUID, routine_id: UUID, ctx=Depends(_context)) -> dict:
    await _bot(ctx, bot_id, require_enabled=False)
    if not await bot_routines.delete_routine(ctx.store, bot_id, routine_id):
        raise HTTPException(404, "Rotina não encontrada.")
    return {"ok": True}


@router.get("/bots/{bot_id}/routines/{routine_id}/history")
async def routine_history(bot_id: UUID, routine_id: UUID, ctx=Depends(_context),
                          limit: int = Query(default=20, ge=1, le=100)) -> dict:
    await _bot(ctx, bot_id, require_enabled=False)
    history = await bot_routines.history(ctx.store, bot_id, routine_id, limit=limit)
    if history is None:
        raise HTTPException(404, "Rotina não encontrada.")
    return {"history": history}


@router.get("/bots/{bot_id}/publications")
async def publications(bot_id: UUID, ctx=Depends(_context)) -> dict:
    bot = await _bot(ctx, bot_id, require_enabled=False)
    return {"publications": await bot_routines.list_publications(ctx.store, bot)}


@router.post("/bots/{bot_id}/publications/{room_id}")
async def publish(bot_id: UUID, room_id: UUID, body: PublicationBody, ctx=Depends(_context)) -> dict:
    await _bot(ctx, bot_id, change=True)
    return await _publication(ctx, room_id, bot_id, body.revision, body.include_instructions)


@router.delete("/bots/{bot_id}/publications/{room_id}")
async def revoke(bot_id: UUID, room_id: UUID, ctx=Depends(_context)) -> dict:
    await _bot(ctx, bot_id, require_enabled=False)
    await _publication(ctx, room_id, bot_id, None, False)
    return {"ok": True}


async def _publication(ctx, room_id, bot_id, revision, include_instructions):
    if await ctx.store.room(room_id) is None:
        raise HTTPException(404, "Sala não encontrada.")
    try:
        return await bot_routines.change_publication(
            ctx.store, room_id, bot_id, revision=revision, include_instructions=include_instructions,
            max_readers=ctx.config.auto_assign_max_per_root,
        )
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc
