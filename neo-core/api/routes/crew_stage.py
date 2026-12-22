"""Etapa de planejamento da Oficina: carta, itens, revisões e aprovação por hash (P1 de pln_20261216_wqba).

A receita `planejamento` (P2) despacha os passos E0–E3 aos bots dos papéis e grava as respostas validadas.
"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.exc import ProgrammingError

from api.auth.principal import Principal, require_owner
from core.crew import bot_access, planning
from core.crew.stage import Carta, ItemIn, MotivoRecusa, RequiredStep, StageBlocked, StageStore
from core.crew.store import TaskConflict
from core.notifications.device_control import DeviceOffline, DeviceTimeout
from shared.ajustes import ajustes

router = APIRouter()
Chave = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9:_.-]{1,160}$")]
Hash = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


async def _context(principal: Principal = Depends(require_owner)):
    from api.routes.crew import context

    return await context(principal)


def _stages(ctx) -> StageStore:
    return StageStore(ctx.store.db, ctx.store.user["user_id"])


def _author(ctx) -> str:
    return f"owner:{ctx.store.user['user_id']}"


async def _run(call):
    try:
        return await call
    except StageBlocked as exc:
        return JSONResponse(status_code=409, content={"detail": str(exc), "blockers": exc.blockers})
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except (DeviceOffline, DeviceTimeout) as exc:
        raise HTTPException(503, "Mac indisponível para conferir os perfis de leitura.") from exc
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except ProgrammingError as exc:
        if getattr(exc.orig, "sqlstate", None) == "42P01":
            raise HTTPException(503, "A etapa de planejamento exige a migration da Oficina (st1a2b3c4d5e).") from exc
        if getattr(exc.orig, "sqlstate", None) == "42703":
            raise HTTPException(503, "A receita da etapa exige a migration da Oficina (st2b3c4d5e6f).") from exc
        raise


def _changes(ctx) -> None:
    if not ctx.config.enabled:
        raise HTTPException(409, "A Oficina está desativada.")


class StageBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=160)
    carta: Carta
    thread_id: UUID | None = None
    required_steps: list[RequiredStep] = Field(default_factory=list, max_length=32)
    plan_path: str | None = Field(default=None, max_length=300)
    # Papel → bot da sala. Com papéis, a etapa roda a receita e os pareceres obrigatórios saem deles.
    papeis: dict[str, UUID] | None = Field(default=None, max_length=len(planning.PAPEIS))


class RevisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_revision: int = Field(ge=1)
    carta: Carta | None = None
    proposta: str | None = Field(default=None, max_length=40_000)


class ApprovalBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision_hash: Hash


class WriteBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    write_key: Chave
    step: str = Field(min_length=1, max_length=80)
    author_bot_id: UUID | None = None
    items: list[ItemIn] = Field(min_length=1, max_length=50)


class ItemDecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    status: Literal["aceito", "recusado"] | None = None
    motivo_recusa: MotivoRecusa | None = None
    prova: dict | None = None


class CancelBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)


class StepBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    thread_id: UUID | None = None
    step: Literal["E0", "E1", "E2", "E3"]
    submission_id: UUID
    repo: str | None = Field(default=None, min_length=1, max_length=140)
    papeis: list[str] | None = Field(default=None, min_length=1, max_length=len(planning.PAPEIS))


async def _with_steps(ctx, details):
    """Acrescenta o estado dos passos da receita, decidido em código, aos detalhes da etapa."""
    if not isinstance(details, dict) or "current" not in details:
        return details
    runs = await planning.stage_runs(ctx.store, details["id"])
    return {**details, "steps": planning.steps_view(details, runs)}


@router.get("/rooms/{room_id}/stages")
async def list_stages(room_id: UUID, thread_id: UUID | None = None, ctx=Depends(_context)) -> dict:
    if await ctx.store.room(room_id) is None:
        raise HTTPException(404, "Sala não encontrada.")
    return {"stages": await _run(_stages(ctx).stages(room_id, thread_id))}


@router.post("/rooms/{room_id}/stages", status_code=201)
async def create_stage(room_id: UUID, body: StageBody, ctx=Depends(_context)):
    _changes(ctx)
    room = await ctx.store.room(room_id)
    if room is None:
        raise HTTPException(404, "Sala não encontrada.")
    roster = await ctx.store.room_agents(room)
    bots = {agent["id"] for agent in roster}
    if any(step.author_bot_id not in bots for step in body.required_steps):
        raise HTTPException(422, "Os pareceres obrigatórios precisam ser de bots desta sala.")
    required = body.required_steps
    if body.papeis is not None:
        if body.required_steps:
            raise HTTPException(422, "Com papéis, os pareceres obrigatórios saem deles.")
        try:
            required = planning.check_papeis(body.papeis, roster, ajustes().crew_stage.papeis_obrigatorios)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    return await _with_steps(ctx, await _run(_stages(ctx).create(
        room, title=body.title, carta=body.carta, created_by=_author(ctx), required_steps=required,
        plan_path=body.plan_path, papeis=body.papeis, thread_id=body.thread_id)))


@router.get("/stages/proof-events")
async def proof_events(after: datetime | None = None, limit: int = Query(default=100, ge=1, le=500),
                       ctx=Depends(_context)) -> dict:
    """Eventos `achado_comprovado` não consumidos (§6). A F4 da memória dos bots é quem os consome."""
    from core.crew import planner_run

    return {"events": await _run(planner_run.proof_events(ctx.store, after, limit))}


@router.get("/stages/{stage_id}")
async def stage_details(stage_id: UUID, ctx=Depends(_context)):
    stage = await _run(_stages(ctx).get(stage_id))
    if stage is None:
        raise HTTPException(404, "Etapa não encontrada.")
    return await _with_steps(ctx, stage)


@router.get("/stages/{stage_id}/diff")
async def stage_diff(stage_id: UUID, start: int = Query(alias="from", ge=1), end: int = Query(alias="to", ge=1),
                     ctx=Depends(_context)):
    return await _run(_stages(ctx).diff(stage_id, start, end))


@router.post("/stages/{stage_id}/revisions", status_code=201)
async def revise_stage(stage_id: UUID, body: RevisionBody, ctx=Depends(_context)):
    _changes(ctx)
    if body.carta is None and body.proposta is None:
        raise HTTPException(422, "Envie a carta ou a proposta da nova revisão.")
    return await _with_steps(ctx, await _run(_stages(ctx).revise(stage_id, base_revision=body.base_revision, created_by=_author(ctx),
                                          carta=body.carta, proposta=body.proposta)))


@router.post("/stages/{stage_id}/carta/approve")
async def approve_carta(stage_id: UUID, body: ApprovalBody, ctx=Depends(_context)):
    _changes(ctx)
    return await _with_steps(ctx, await _run(_stages(ctx).approve_carta(stage_id, revision_hash_=body.revision_hash,
                                                 approved_by=_author(ctx))))


@router.post("/stages/{stage_id}/items", status_code=201)
async def write_items(stage_id: UUID, body: WriteBody, ctx=Depends(_context)):
    _changes(ctx)
    result = await _run(_stages(ctx).write(stage_id, write_key=body.write_key, step=body.step,
                                           author_bot_id=body.author_bot_id, items=body.items))
    if isinstance(result, dict) and not result["created"]:
        return JSONResponse(status_code=200, content=_json(result))
    return result


@router.patch("/stages/{stage_id}/items/{item_id}")
async def decide_item(stage_id: UUID, item_id: UUID, body: ItemDecisionBody, ctx=Depends(_context)):
    _changes(ctx)
    verified = False
    if isinstance(body.prova, dict) and body.prova.get("tipo") == "falha":
        # Falha citada como prova só conta corrigida ou verificada no Zion (§6, referência verificável).
        try:
            record = await ctx.zion.chamar("record_get", {"id": str(body.prova.get("referencia", ""))})
        except Exception as exc:
            raise HTTPException(503, "Zion indisponível para conferir a falha citada como prova.") from exc
        verified = isinstance(record, dict) and record.get("kind") == "failure" and record.get("status") in (
            "fixed", "verified")
    return await _with_steps(ctx, await _run(_stages(ctx).close_item(
        stage_id, item_id, version=body.version, status=body.status, motivo_recusa=body.motivo_recusa,
        prova=body.prova, falha_verificada=verified)))


@router.post("/stages/{stage_id}/approve")
async def approve_stage(stage_id: UUID, body: ApprovalBody, ctx=Depends(_context)):
    _changes(ctx)
    return await _with_steps(ctx, await _run(_stages(ctx).approve(stage_id, revision_hash_=body.revision_hash, approved_by=_author(ctx))))


@router.post("/stages/{stage_id}/cancel")
async def cancel_stage(stage_id: UUID, body: CancelBody, ctx=Depends(_context)):
    _changes(ctx)
    return await _with_steps(ctx, await _run(_stages(ctx).cancel(stage_id, version=body.version)))


@router.post("/stages/{stage_id}/unblock")
async def unblock_stage(stage_id: UUID, body: CancelBody, ctx=Depends(_context)):
    _changes(ctx)
    return await _with_steps(ctx, await _run(_stages(ctx).unblock(stage_id, version=body.version)))


@router.post("/stages/{stage_id}/steps", status_code=201)
async def run_step(stage_id: UUID, body: StepBody, ctx=Depends(_context)):
    """Despacha um passo da receita aos bots dos papéis pendentes (E0–E3)."""
    _changes(ctx)
    stage = await _run(_stages(ctx).get(stage_id))
    if stage is None:
        raise HTTPException(404, "Etapa não encontrada.")
    if body.thread_id is not None and stage["thread_id"] != body.thread_id:
        raise HTTPException(404, "Etapa não encontrada nesta conversa.")
    room = await ctx.store.room(stage["room_id"])
    if room is None:
        raise HTTPException(404, "Sala não encontrada.")
    roster = await ctx.store.room_agents(room)
    repo = None
    if body.repo is not None:
        from api.routes.crew import _domain_list

        domain = next((item for item in await _domain_list(ctx) if item["slug"] == room["zion_domain"]), None)
        matches = [item for item in (domain or {}).get("repos", []) if item["name"] == body.repo]
        if len(matches) != 1 or room["settings"].get("read_only"):
            raise HTTPException(422, "Escolha um repositório Git confirmado nesta sala.")
        bots = {str(agent["id"]): agent for agent in roster}
        if any(not bot_access.BotAccess.from_spec(bots[str(bot_id)]["spec"]).allow_repo
               or bots[str(bot_id)]["spec"].get("published_scope")
               for bot_id in (stage.get("papeis") or {}).values() if str(bot_id) in bots
               and bots[str(bot_id)]["provider"] in planning.LEITORES):
            raise HTTPException(422, "Um dos bots dos papéis não tem acesso a este repositório.")
        repo = {"name": body.repo, "path": matches[0]["path"], "domain": room["zion_domain"]}
    root, created = await _run(planning.dispatch(
        ctx.store, ctx.config, ajustes().crew_stage, room, roster, stage_id=stage_id, step=body.step,
        submission=body.submission_id, device=ctx.device_id, repo=repo, only=body.papeis))
    details = await _with_steps(ctx, await _run(_stages(ctx).get(stage_id)))
    content = _json({**details, "dispatched": root})
    return JSONResponse(status_code=201 if created else 200, content=content)


def _json(value):
    from fastapi.encoders import jsonable_encoder

    return jsonable_encoder(value)
