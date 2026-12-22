"""Salas, elenco e propostas da Oficina."""
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints
from sqlalchemy.exc import ProgrammingError

from api.auth.principal import Principal, require_owner
from api.routes.crew_automation import router as automation_router
from api.routes.crew_stage import router as stage_router
from core.crew import bot_access, bot_models, bot_routines, bot_skills, chat_refs, mcp, panel, planner, rooms, threads
from core.crew import coordinator_intake, coordinator_work, direct_conversations, live_folder, work_details, workspace
from core.crew.bot_avatar import load_avatar
from core.crew.chat import chat_agent, resolve_relay, room_handles
from core.crew.execution import (
    ExecutionStore, HASH, HostRefused, SHA, approval_hash, configured_owner, external_support, host_request,
    valid_external_checks,
)
from core.crew.store import DIRECT_DOMAIN, TaskConflict, _TASK_FIELDS
from core.crew.requests import LiveRequests, quota_info
from core.gateway.redact import redact_text
from core.notifications.device_control import DeviceOffline, DeviceTimeout
from core.zion.cliente import ClienteZion, ZionIndisponivel, ZionRecusou
from db.async_client import AsyncPostgresClient
from shared.ajustes import Crew, ajustes
from shared.exceptions import LLMProviderError

router = APIRouter(prefix="/api/v1/crew", tags=["crew"])
router.include_router(automation_router)
router.include_router(stage_router)
_db: AsyncPostgresClient | None = None
logger = logging.getLogger(__name__)

Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]


def set_db(db: AsyncPostgresClient | None) -> None:
    global _db
    _db = db


@dataclass(frozen=True)
class Context:
    store: ExecutionStore
    config: Crew
    zion: ClienteZion
    panel_limit: int
    device_id: str | None


async def context(principal: Principal = Depends(require_owner)) -> Context:
    if principal.user_id is None:
        raise HTTPException(403, "A Oficina exige uma conta identificada.")
    if _db is None:
        raise HTTPException(503, "Banco da Oficina indisponível.")

    cfg = ajustes()
    # O Zion configurado pelo Neo é uma memória particular, compartilhada apenas
    # entre os aparelhos da conta que a administra.
    if await configured_owner(_db, cfg.crew) != principal.user_id:
        raise HTTPException(403, "Esta conta não administra a Oficina.")

    return Context(
        ExecutionStore(_db, principal.user_id), cfg.crew,
        ClienteZion(cfg.zion.url, timeout_s=cfg.zion.timeout_s),
        cfg.zion.limite_busca, principal.device_id,
    )


def _check_changes(ctx: Context) -> None:
    if not ctx.config.enabled:
        raise HTTPException(409, "A Oficina está desativada.")


async def _domain_list(ctx: Context) -> list[dict]:
    try:
        return await rooms.domains(ctx.zion, ctx.config.room_skip_domains)
    except (ZionIndisponivel, ZionRecusou) as exc:
        raise HTTPException(503, "Zion indisponível.") from exc


async def _room(ctx: Context, room_id: UUID) -> dict:
    room = await ctx.store.room(room_id)
    if room is None:
        raise HTTPException(404, "Sala não encontrada.")
    return room


@router.api_route("/mcp", methods=["POST", "GET", "DELETE"], include_in_schema=False)
async def agent_mcp(request: Request) -> Response:
    return await mcp.serve(request, _db, ajustes().crew)


@router.get("/status")
async def status(principal: Principal = Depends(require_owner)) -> dict:
    if not ajustes().crew.enabled:
        return {"enabled": False}
    ctx = await context(principal)
    try:
        await ctx.store.rooms()
    except ProgrammingError as exc:
        if getattr(exc.orig, "sqlstate", None) != "42P01":
            raise
        return {"enabled": False, "migration_required": True}
    return {"enabled": True}


@router.get("/domains")
async def list_domains(ctx: Context = Depends(context)) -> dict:
    return {"domains": await _domain_list(ctx)}


@router.get("/rooms")
async def list_rooms(ctx: Context = Depends(context)) -> dict:
    return {"rooms": await ctx.store.rooms()}


class SyncBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    git_domains: set[Slug] = Field(max_length=250)


@router.post("/rooms/sync")
async def sync_rooms(body: SyncBody, ctx: Context = Depends(context)) -> dict:
    _check_changes(ctx)
    matched = [domain for domain in await _domain_list(ctx)
               if domain["slug"] in body.git_domains and domain["repos"]]
    await ctx.store.sync_rooms(matched, {domain["slug"] for domain in matched})
    return {"rooms": await ctx.store.rooms()}


class RoomBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    domain: Slug


class RoomBotsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bots: list[UUID] = Field(max_length=64)


class RoomSettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str | None = Field(default=None, min_length=1, max_length=48)
    title: str | None = Field(default=None, max_length=140)
    instructions: str | None = Field(default=None, max_length=4000)
    icon: Literal["rooms", "sparkles", "code", "book", "folder"] | None = None
    default_repo: str | None = Field(default=None, max_length=140)
    planner_id: UUID | None = None
    coordinator_routing: StrictBool | None = None
    coordinator_review_required: StrictBool | None = None
    coordinator_tests_optional: StrictBool | None = None
    routing_revision: int | None = Field(default=None, ge=0, strict=True)
    memory_enabled: bool | None = None
    memories: list[Annotated[str, StringConstraints(min_length=1, max_length=500)]] | None = Field(
        default=None, max_length=12,
    )
    bots: list[UUID] | None = Field(default=None, max_length=64)


class RoomHistoryBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["new", "compact", "delete"]
    thread_id: UUID | None = None


class WorkspaceLinkBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resource_id: UUID
    alias: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$")
    pre_selecionado: StrictBool | None = None
    candidate_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class WorkspaceLinkEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1)
    alias: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$")
    pre_selecionado: StrictBool
    reader_ids: list[UUID] | None = Field(default=None, max_length=64)


class LiveFolderBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    resource_id: UUID
    alias: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$")
    name: str = Field(min_length=1, max_length=140)
    reader_ids: list[UUID] = Field(min_length=1, max_length=64)


async def _workspace_candidates(room: dict, ctx: Context) -> dict:
    if room["settings"].get("read_only") or not await workspace.has_legacy_repo(ctx.store, room):
        return {}
    domain = next((item for item in await _domain_list(ctx) if item["slug"] == room["zion_domain"]), None)
    return workspace.candidates(room, domain)


async def _workspace_host(ctx: Context, resource_ids: list[UUID]) -> tuple[str, dict]:
    if not ctx.device_id:
        return "offline", {}
    try:
        status = await host_request(ctx.device_id, "crew.workspace.status", {
            "device_id": ctx.device_id, "resource_ids": [str(item) for item in resource_ids],
        })
    except (DeviceOffline, DeviceTimeout):
        return "offline", {}
    except TaskConflict:
        return "unsupported", {}
    if status.get("workspace_multi_root") is not True or not isinstance(status.get("available"), list):
        return "unsupported", {}
    return "online", status


@router.get("/rooms/{room_id}/workspace")
async def room_workspace(room_id: UUID, ctx: Context = Depends(context)) -> dict:
    room = await _room(ctx, room_id)
    links = await workspace.room_links(ctx.store, room_id)
    host, capabilities = await _workspace_host(ctx, [item["resource_id"] for item in links])
    available = {item for item in capabilities.get("available", []) if isinstance(item, str)}
    heads = capabilities.get("heads")
    heads = heads if isinstance(heads, dict) else {}
    choices = await _workspace_candidates(room, ctx) if host == "online" else {}
    repo_candidates = workspace.repo_candidate_ids(capabilities)
    linked_candidates = [repo_candidates.get(str(item["resource_id"])) for item in links if item["kind"] == "git_repo"]
    default = room["settings"].get("default_repo")
    distinct_default = sum(repo["name"] == default for repo in choices.values()) == 1
    return {
        "host": host,
        "workspace_multi_root": host == "online",
        "workspace_multi_edit": host == "online" and capabilities.get("workspace_multi_edit") is True,
        "providers": [item for item in ("claude", "codex") if item in (capabilities.get("providers") or [])],
        "live_folders": capabilities.get("live_folders") is True,
        "live_folder_providers": workspace.live_folder_providers(capabilities),
        "chat_repo_limit": ajustes().crew_workspace.chat_repo_limit,
        "links": [{**item, "available": str(item["resource_id"]) in available,
                   "sha": heads.get(str(item["resource_id"]))} for item in links],
        "resources": await workspace.resources(ctx.store),
        "candidates": [
            {"id": key, "name": repo["name"], "pre_selecionado": distinct_default and repo["name"] == default}
            for key, repo in choices.items() if key not in linked_candidates
        ],
    }


@router.post("/rooms/{room_id}/workspace/links", status_code=201)
async def link_workspace_resource(room_id: UUID, body: WorkspaceLinkBody, ctx: Context = Depends(context)) -> dict:
    _check_changes(ctx)
    room = await _room(ctx, room_id)
    if room["settings"].get("read_only"):
        raise HTTPException(409, "Esta sala não oferece repositórios.")
    candidate = None
    preselected = body.pre_selecionado or False
    if body.candidate_id:
        choices = await _workspace_candidates(room, ctx)
        candidate = choices.get(body.candidate_id)
        if candidate is None:
            raise HTTPException(404, "Candidato indisponível nesta sala.")
        if body.pre_selecionado is None:
            default = room["settings"].get("default_repo")
            preselected = candidate["name"] == default and sum(repo["name"] == default for repo in choices.values()) == 1

    async def register(resource_id, repo, linked_repos):
        host, capabilities = await _workspace_host(ctx, [resource_id, *linked_repos])
        if host != "online":
            raise HTTPException(503, "O Mac com suporte ao Workspace precisa estar conectado.")
        repo_candidates = workspace.repo_candidate_ids(capabilities)
        origin = body.candidate_id or repo_candidates.get(str(resource_id))
        if origin and any(repo_candidates.get(str(linked_id)) == origin for linked_id in linked_repos):
            raise TaskConflict("Este repositório já está vinculado à sala. Edite o vínculo existente.")
        if repo is None:
            if str(resource_id) not in capabilities["available"]:
                raise TaskConflict("A origem do recurso está indisponível neste Mac.")
            return
        result = await host_request(ctx.device_id, "crew.workspace.register_repo", {
            "device_id": ctx.device_id, "resource_id": str(resource_id), "repo": repo,
        })
        if result.get("resource_id") != str(resource_id) or result.get("available") is not True:
            raise TaskConflict("O Mac não confirmou a origem do repositório.")

    try:
        link = await workspace.link_repo(
            ctx.store, room_id, body.resource_id, body.alias, preselected,
            candidate=candidate, limit=ajustes().crew_workspace.room_resource_limit, register=register,
        )
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except (DeviceOffline, DeviceTimeout) as exc:
        raise HTTPException(503, "O Mac não respondeu ao cadastro do repositório.") from exc
    return {**link, "available": True}


@router.post("/rooms/{room_id}/workspace/folders", status_code=201)
async def link_live_folder(room_id: UUID, body: LiveFolderBody, ctx: Context = Depends(context)) -> dict:
    _check_changes(ctx)
    await _room(ctx, room_id)

    async def check_origin(resource):
        host, capabilities = await _workspace_host(ctx, [resource])
        if host != "online" or not capabilities.get("live_folders") or str(resource) not in capabilities["available"]:
            raise TaskConflict("O Mac precisa confirmar a origem escolhida para a pasta.")

    try:
        return await workspace.link_folder(
            ctx.store, room_id, body.resource_id, body.name, body.alias, list(dict.fromkeys(body.reader_ids)),
            ajustes().crew_workspace.room_resource_limit, check_origin,
        )
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.patch("/rooms/{room_id}/workspace/links/{resource_id}")
async def edit_workspace_link(room_id: UUID, resource_id: UUID, body: WorkspaceLinkEdit,
                              ctx: Context = Depends(context)) -> dict:
    _check_changes(ctx)
    await _room(ctx, room_id)
    try:
        return await workspace.change_link(
            ctx.store, room_id, resource_id, body.revision, alias=body.alias, preselected=body.pre_selecionado,
            reader_ids=None if body.reader_ids is None else list(dict.fromkeys(body.reader_ids)),
        )
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.delete("/rooms/{room_id}/workspace/links/{resource_id}")
async def remove_workspace_link(room_id: UUID, resource_id: UUID, revision: Annotated[int, Query(ge=1)],
                                ctx: Context = Depends(context)) -> dict:
    _check_changes(ctx)
    await _room(ctx, room_id)
    try:
        return await workspace.change_link(ctx.store, room_id, resource_id, revision)
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/rooms")
async def create_room(body: RoomBody, ctx: Context = Depends(context)) -> dict:
    _check_changes(ctx)
    domain = next((item for item in await _domain_list(ctx) if item["slug"] == body.domain), None)
    if domain is None:
        raise HTTPException(422, "Escolha um domínio cadastrado no Zion.")
    # A criação manual permite domínios sem Git. A sincronização pode confirmar
    # a raiz posteriormente, quando estiver disponível no Mac.
    await ctx.store.sync_rooms([domain], set())
    return next(room for room in await ctx.store.rooms() if room["zion_domain"] == body.domain)


@router.patch("/rooms/{room_id}/bots")
async def edit_room_bots(room_id: UUID, body: RoomBotsBody, ctx: Context = Depends(context)) -> dict:
    _check_changes(ctx)
    await _room(ctx, room_id)
    try:
        return await ctx.store.set_room_agents(room_id, body.bots, ctx.config.auto_assign_max_per_root)
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.patch("/rooms/{room_id}/settings")
async def edit_room_settings(room_id: UUID, body: RoomSettingsBody, ctx: Context = Depends(context)) -> dict:
    _check_changes(ctx)
    room = await _room(ctx, room_id)
    patch = body.model_dump(mode="json", exclude_none=True, exclude={"bots", "name", "planner_id", "routing_revision"})
    if body.default_repo:
        domain = next((item for item in await _domain_list(ctx) if item["slug"] == room["zion_domain"]), None)
        repos = domain["repos"] if domain else []
        if room["settings"].get("read_only") or sum(repo["name"] == body.default_repo for repo in repos) != 1:
            raise HTTPException(422, "Escolha um repositório Git cadastrado nesta sala.")
    if "planner_id" in body.model_fields_set:
        patch["planner_id"] = str(body.planner_id) if body.planner_id else None
    if body.name is not None:
        patch["display_name"] = body.name
    try:
        return await ctx.store.set_room_settings(
            room_id, patch, ctx.config.auto_assign_max_per_root, agents=body.bots,
            routing_revision=body.routing_revision,
        )
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


class ThreadBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=160)


@router.get("/rooms/{room_id}/threads")
async def list_threads(room_id: UUID, ctx: Context = Depends(context)) -> dict:
    await _room(ctx, room_id)
    async with ctx.store.db.get_session() as session:
        return {"threads": await threads.list_room(session, ctx.store.user, room_id)}


@router.post("/rooms/{room_id}/threads", status_code=201)
async def create_thread(room_id: UUID, body: ThreadBody, ctx: Context = Depends(context)) -> dict:
    return await save_thread(room_id, body, ctx)


@router.patch("/rooms/{room_id}/threads/{thread_id}")
async def save_thread(room_id: UUID, body: ThreadBody, ctx: Context = Depends(context),
                      thread_id: UUID | None = None) -> dict:
    _check_changes(ctx)
    await _room(ctx, room_id)
    try:
        async with ctx.store.db.get_session() as session:
            return await threads.save_title(session, ctx.store.user, room_id, body.title, thread_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/rooms/{room_id}/history")
async def edit_room_history(
    room_id: UUID, body: RoomHistoryBody, request: Request, ctx: Context = Depends(context),
) -> dict:
    _check_changes(ctx)
    await _room(ctx, room_id)

    async def summarize(previous, history):
        llm = getattr(getattr(request.app.state, "ai_service", None), "llm", None)
        if llm is None:
            raise HTTPException(503, "O modelo de resumo está indisponível.")
        try:
            return await panel.summarize_chat(ctx.store.db, llm, ctx.config, previous, history)
        except Exception as exc:
            logger.warning("Oficina: falha na compactação da sala %s", room_id, exc_info=True)
            raise HTTPException(503, "O Neo não conseguiu compactar o contexto. Tente novamente.") from exc

    try:
        return await panel.change_chat_history(ctx.store, room_id, body.action, summarize, thread_id=body.thread_id, cfg=ctx.config)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/rooms/{room_id}/zion")
async def room_panel(room_id: UUID, ctx: Context = Depends(context)) -> dict:
    room = await _room(ctx, room_id)
    # Um domínio removido ou arquivado continua no histórico local da sala.
    if room["zion_domain"] not in {item["slug"] for item in await _domain_list(ctx)}:
        raise HTTPException(404, "Domínio da sala indisponível no Zion.")
    try:
        return await rooms.panel(ctx.zion, room["zion_domain"], ctx.panel_limit)
    except (ZionIndisponivel, ZionRecusou) as exc:
        raise HTTPException(503, "Zion indisponível.") from exc


@router.get("/rooms/{room_id}/plans/{plan_id}/phases/{phase_key}")
async def plan_phase(room_id: UUID, plan_id: str, phase_key: str, ctx: Context = Depends(context)) -> dict:
    room = await _room(ctx, room_id)
    try:
        return await rooms.phase(ctx.zion, room["zion_domain"], plan_id, phase_key)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (ZionIndisponivel, ZionRecusou) as exc:
        raise HTTPException(503, "Zion indisponível.") from exc


@router.get("/rooms/{room_id}/sessions/{session_id}/resume")
async def resume_details(room_id: UUID, session_id: str, ctx: Context = Depends(context)) -> dict:
    room = await _room(ctx, room_id)
    try:
        return await rooms.resumable(ctx.zion, room["zion_domain"], session_id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (ZionIndisponivel, ZionRecusou) as exc:
        raise HTTPException(503, "Zion indisponível.") from exc


@router.get("/agents")
async def agents(ctx: Context = Depends(context)) -> dict:
    return {"agents": await ctx.store.agents()}


class BotProfileBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=48)
    # Teto rígido do contrato; o limite em uso vem de crew.bot_instructions_max_chars.
    instructions: str = Field(default="", max_length=32000)
    title: str = Field(default="", max_length=80)
    description: str = Field(default="", max_length=500)
    avatar: Literal["bot", "sparkles", "code", "book", "folder"] | None = None
    avatar_file_id: UUID | None = None
    color: Literal["green", "blue", "violet", "amber"] | None = None
    models: bot_models.BotModels | None = None
    # Com o cérebro do Neo: True responde como o próprio Neo; False só usa o modelo do Neo (core/crew/bot_identity.py).
    neo_identity: bool | None = None
    access: bot_access.BotAccess = Field(default_factory=bot_access.BotAccess)

    def access_patch(self) -> dict | None:
        return self.access.model_dump(mode="json") if "access" in self.model_fields_set else None

    def profile(self, *, exclude_unset: bool = False) -> dict:
        return self.model_dump(
            mode="json",
            include={"instructions", "title", "description", "avatar", "avatar_file_id", "color", "models", "neo_identity"},
            exclude_unset=exclude_unset,
        )


BotProvider = Literal["claude", "codex", "neo"]


class BotBody(BotProfileBody):
    provider: BotProvider


class EditBotBody(BotProfileBody):
    revision: int = Field(ge=0, strict=True)
    provider: BotProvider | None = None


async def _bot_models(provider: str, ctx: Context) -> dict:
    if provider == "neo":
        from api.routes.desktop import get_model_catalog

        data = await get_model_catalog()
        entries = [
            {"provider": group["name"], "model": model["id"], "label": f"{group['label']} / {model['label']}",
             "efforts": bot_models.neo_efforts(bot_models.ModelChoice(provider=group["name"], model=model["id"]))}
            for group in data["providers"] for model in group["models"]
        ]
        return {"choices": entries, "default": data["default"]}
    if not ctx.device_id:
        raise HTTPException(503, "O catálogo do agente exige o Mac pareado.")
    try:
        data = await host_request(ctx.device_id, "crew.panel.models", {"provider": provider})
    except HostRefused as exc:
        raise HTTPException(503, str(exc)) from exc
    except (DeviceOffline, DeviceTimeout, TaskConflict) as exc:
        raise HTTPException(503, "O host da Oficina não anunciou os modelos deste agente.") from exc
    entries = [
        {"provider": provider, "model": item["value"], "label": item["label"],
         "efforts": [effort["value"] for effort in data.get("efforts", [])]}
        for item in data.get("models", [])
    ]
    return {"choices": entries, "default": {"provider": provider, "model": data["default_model"]}
            if data.get("default_model") else None}


@router.get("/bots/model-options")
async def bot_model_options(provider: BotProvider, ctx: Context = Depends(context)) -> dict:
    return {**await _bot_models(provider, ctx), "reserve_limit": ctx.config.bot_reserve_limit,
            "default_policy": ctx.config.bot_reserve_policy}


def _bot_sources(request: Request) -> dict:
    return {"file_store": getattr(request.app.state, "file_store", None),
            "datasets_enabled": getattr(request.app.state, "dataset_registry", None) is not None}


@router.get("/bots/access-sources")
async def bot_access_sources(request: Request, ctx: Context = Depends(context)) -> dict:
    sources = _bot_sources(request)
    return {"sources": await bot_access.list_access_sources(ctx.store, **sources),
            "capabilities": bot_access.access_capabilities(**sources),
            "limits": {"memories": ctx.config.bot_memory_limit, "sources": ctx.config.bot_source_limit,
                       "instructions": ctx.config.bot_instructions_max_chars}}


@router.get("/bots/{bot_id}/capabilities")
async def bot_capabilities(bot_id: UUID, room_id: UUID | None = None, ctx: Context = Depends(context)) -> dict:
    bot = await ctx.store.agent(bot_id)
    if bot is None or not bot["enabled"]:
        raise HTTPException(404, "Bot indisponível.")
    bot = chat_agent(bot)
    domain = None
    allow_repo = False
    if room_id is not None:
        room = await _room(ctx, room_id)
        member = next((agent for agent in await ctx.store.room_agents(room) if agent["id"] == bot_id), None)
        if member is None:
            raise HTTPException(404, "O bot não participa desta sala.")
        bot = chat_agent(member)
        try:
            scope = bot_access.descriptor(
                bot, direct=False, published=bool(bot["spec"].get("published_scope")),
            )
            access = await bot_access.context_for_turn(
                ctx.store, room_id, {**scope, "sources": []}, room["zion_domain"],
            )
        except bot_access.BotAccessError as exc:
            raise HTTPException(409, str(exc)) from exc
        domain = room["zion_domain"] if access.allow_zion else None
        allow_repo = access.allow_repo and not room["settings"].get("read_only")
    if bot["provider"] not in {"claude", "codex"}:
        raise HTTPException(422, "Este inventário está disponível para Claude e Codex.")
    if not ctx.device_id:
        raise HTTPException(503, "Conecte o Mac pareado para conferir o perfil do bot.")
    try:
        data = await host_request(ctx.device_id, "crew.panel.capabilities", {
            "provider": bot["provider"], "domain": domain,
        })
    except (DeviceOffline, DeviceTimeout) as exc:
        raise HTTPException(503, "O Mac não respondeu à consulta do perfil do bot.") from exc
    except TaskConflict as exc:
        raise HTTPException(503, str(exc)) from exc
    if not all(isinstance(data.get(key), list) for key in ("skills", "tools", "zion_tools")):
        raise HTTPException(503, "O host da Oficina precisa ser atualizado para mostrar as capacidades.")
    return {**data, "domain": domain, "allow_repo": allow_repo,
            "uses_catalog_skills": not bot["spec"].get("published_scope")}


async def _skill_bot(ctx: Context, bot_id: UUID) -> None:
    bot = await ctx.store.agent(bot_id)
    if bot is None or not bot["enabled"]:
        raise HTTPException(404, "Bot indisponível.")
    if chat_agent(bot)["provider"] not in bot_skills.PROVIDERS:
        raise HTTPException(422, "O catálogo está disponível para bots Claude e Codex.")


class BotSkillInstall(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_url: str = Field(min_length=1, max_length=1200)


@router.get("/bots/{bot_id}/skills")
async def list_bot_skills(bot_id: UUID, ctx: Context = Depends(context)) -> dict:
    await _skill_bot(ctx, bot_id)
    return {"skills": await bot_skills.installed(ctx.store, bot_id)}


@router.get("/bots/{bot_id}/skills/catalog")
async def search_bot_skills(
    bot_id: UUID, q: Annotated[str, Query(min_length=1, max_length=200)],
    page: Annotated[int, Query(ge=1)] = 1, ctx: Context = Depends(context),
) -> dict:
    await _skill_bot(ctx, bot_id)
    try:
        return await bot_skills.search(q, page, ctx.config)
    except bot_skills.SourceError as exc:
        raise HTTPException(422, str(exc)) from exc
    except bot_skills.CatalogUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/bots/{bot_id}/skills/catalog/home")
async def bot_skill_catalog_home(bot_id: UUID, ctx: Context = Depends(context)) -> dict:
    await _skill_bot(ctx, bot_id)
    installed = await bot_skills.most_installed(ctx.store, min(4, ctx.config.bot_skill_catalog_page_size))
    try:
        popular = await bot_skills.popular_skills(ctx.config)
    except bot_skills.CatalogUnavailable as exc:
        return {"popular": [], "most_installed": installed, "popular_error": str(exc)}
    return {"popular": popular, "most_installed": installed}


@router.post("/bots/{bot_id}/skills")
async def install_bot_skill(bot_id: UUID, body: BotSkillInstall, ctx: Context = Depends(context)) -> dict:
    _check_changes(ctx)
    await _skill_bot(ctx, bot_id)
    try:
        return {"skills": await bot_skills.install(ctx.store, bot_id, body.source_url, ctx.config)}
    except bot_skills.CatalogUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except bot_skills.SourceError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("/bots/{bot_id}/skills/{skill_id}")
async def remove_bot_skill(
    bot_id: UUID, skill_id: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")],
    ctx: Context = Depends(context),
) -> dict:
    _check_changes(ctx)
    await _skill_bot(ctx, bot_id)
    try:
        return {"skills": await bot_skills.remove(ctx.store, bot_id, skill_id)}
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc


def _avatar_store(request: Request):
    files = getattr(request.app.state, "file_store", None)
    if files is None:
        raise HTTPException(503, "O armazenamento de arquivos está indisponível.")
    return files


async def _validate_bot_profile(
    body: BotProfileBody, provider: str, request: Request, ctx: Context, previous: dict | None = None,
    *, provider_changed: bool = False,
) -> None:
    previous = previous or {}
    profile = previous.get("profile", {})
    if len(body.instructions) > ctx.config.bot_instructions_max_chars:
        raise HTTPException(422, f"As instruções passam de {ctx.config.bot_instructions_max_chars} caracteres.")
    if body.models and body.models.choices() and (
        provider_changed or body.models.model_dump(mode="json") != profile.get("models")
    ):
        if len(body.models.reserves) > ctx.config.bot_reserve_limit:
            raise HTTPException(422, f"Escolha até {ctx.config.bot_reserve_limit} modelos de reserva.")
        entries = await _bot_models(provider, ctx)
        options = {(choice["provider"], choice["model"]): choice["efforts"] for choice in entries["choices"]}
        for choice in body.models.choices():
            efforts = options.get((choice.provider, choice.model))
            if efforts is None or (choice.effort and choice.effort not in efforts):
                raise HTTPException(422, "O modelo ou esforço não está disponível para este agente.")
        if provider != "neo" and body.models.reserves and body.models.primary is None:
            raise HTTPException(422, "Escolha o modelo principal deste agente antes de configurar reservas.")
    if (access := body.access_patch()) is not None and access != previous.get("access"):
        try:
            await bot_access.validate_access(ctx.store, body.access, **_bot_sources(request))
        except bot_access.BotAccessError as exc:
            raise HTTPException(422, str(exc)) from exc
    if body.avatar_file_id and str(body.avatar_file_id) != profile.get("avatar_file_id"):
        files = _avatar_store(request)
        try:
            await load_avatar(files, ctx.store.user["user_id"], body.avatar_file_id)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc


@router.post("/bots", status_code=201)
async def create_bot(body: BotBody, request: Request, ctx: Context = Depends(context)) -> dict:
    _check_changes(ctx)
    await _validate_bot_profile(body, body.provider, request, ctx)
    try:
        return await ctx.store.create_bot(
            body.name, body.provider, body.instructions, body.profile(exclude_unset=True), body.access_patch(),
        )
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.patch("/bots/{bot_id}")
async def edit_bot(bot_id: UUID, body: EditBotBody, request: Request, ctx: Context = Depends(context)) -> dict:
    _check_changes(ctx)
    current = await ctx.store.agent(bot_id)
    if current is None:
        raise HTTPException(404, "Bot não encontrado.")
    if body.revision != current["spec"].get("profile_revision", 0):
        raise HTTPException(409, "O perfil mudou em outro dispositivo. Atualize a Oficina e tente novamente.")
    current_provider = chat_agent(current)["provider"]
    provider = body.provider or current_provider
    provider_changed = provider != current_provider
    await _validate_bot_profile(body, provider, request, ctx, current["spec"], provider_changed=provider_changed)
    try:
        bot = await ctx.store.update_bot(
            bot_id, body.revision, body.name, body.profile(exclude_unset=True), body.access_patch(),
            provider=provider if provider_changed else None, max_readers=ctx.config.auto_assign_max_per_root,
        )
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    if bot is None:
        raise HTTPException(404, "Bot não encontrado.")
    return bot


class PermissionProfileBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    profile: Literal["readonly", "writer"]


@router.patch("/bots/{bot_id}/permission-profile")
async def set_permission_profile(bot_id: UUID, body: PermissionProfileBody, ctx: Context = Depends(context)) -> dict:
    _check_changes(ctx)
    bot = await ctx.store.agent(bot_id)
    if bot is None or not bot["enabled"]:
        raise HTTPException(404, "Bot indisponível.")
    provider = chat_agent(bot)["provider"]
    if provider in ("claude", "codex"):
        if not ctx.device_id:
            raise HTTPException(409, "Confira o acesso total no Mac pareado.")
        try:
            grant = await host_request(ctx.device_id, "crew.workspace.bot_grant", {
                "bot": str(bot_id), "provider": provider,
            })
        except (DeviceOffline, DeviceTimeout, TaskConflict) as exc:
            raise HTTPException(503, "O Mac não confirmou a permissão local.") from exc
        if grant.get("full_access") is not False:
            raise HTTPException(409, "Confirme a revogação do acesso total no Mac antes de mudar o perfil.")
    try:
        return await ctx.store.set_permission_profile(bot_id, body.revision, body.profile, provider)
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/bots/{bot_id}/workspace-access")
async def bot_workspace_access(bot_id: UUID, room_id: UUID, ctx: Context = Depends(context)) -> dict:
    room = await _room(ctx, room_id)
    bot = next((item for item in await ctx.store.room_agents(room) if item["id"] == bot_id and item["enabled"]), None)
    if bot is None:
        raise HTTPException(404, "O bot não participa desta sala.")
    spec = bot["spec"]
    profile = spec.get("permission_profile", "readonly")
    allow_repo = (bot["provider"] != "neo" and not room["settings"].get("read_only")
                  and not spec.get("published_scope") and bot_access.BotAccess.from_spec(spec).allow_repo)
    links = [item for item in await workspace.room_links(ctx.store, room_id)
             if (item["kind"] == "git_repo" and allow_repo)
             or (item["kind"] == "live_folder" and bot_id in item["reader_ids"] and not spec.get("published_scope"))]
    host, capabilities = await _workspace_host(ctx, [link["resource_id"] for link in links])
    allowed_providers = capabilities.get("providers") or []
    can_edit = profile == "writer" and bot["provider"] == "claude" and "chat_instructions" not in spec
    return {
        "profile": profile,
        "host": host,
        "resources": [
            {"resource_id": item["resource_id"], "alias": item["alias"], "kind": item["kind"],
             "available": str(item["resource_id"]) in capabilities.get("available", [])
                           and bot["provider"] in allowed_providers,
             "mode": "read_or_edit" if item["kind"] == "git_repo" and can_edit else "read",
             "pre_selecionado": item["pre_selecionado"]}
            for item in links
        ],
    }


@router.get("/bots/{bot_id}/avatar")
async def bot_avatar(bot_id: UUID, request: Request, file: UUID | None = None, ctx: Context = Depends(context)) -> dict:
    bot = await ctx.store.agent(bot_id)
    file_id = bot and bot["spec"].get("profile", {}).get("avatar_file_id")
    if not file_id or (file is not None and str(file) != file_id):
        raise HTTPException(404, "Este bot não tem avatar de arquivo.")
    try:
        return {"image": await load_avatar(_avatar_store(request), ctx.store.user["user_id"], UUID(file_id))}
    except ValueError as exc:
        raise HTTPException(404, "A imagem do bot está indisponível.") from exc


@router.get("/accounts")
async def accounts(ctx: Context = Depends(context)) -> dict:
    now = datetime.now(timezone.utc)
    values = await ctx.store.accounts()
    for account in values:
        account["usage"] = quota_info(account.get("quota"), account["checked_at"], now,
                                      ctx.config.quota_hold_pct, ctx.config.quota_sample_ttl_min)
        account.pop("quota", None)
    return {"accounts": values}


@router.get("/rooms/{room_id}/tasks")
async def tasks(room_id: UUID, ctx: Context = Depends(context), bot: UUID | None = None,
                thread_id: UUID | None = None) -> dict:
    await _room(ctx, room_id)
    try:
        return {"tasks": await ctx.store.tasks(room_id, bot, thread_id=thread_id)}
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/direct/tasks")
async def direct_tasks(bot: UUID, ctx: Context = Depends(context)) -> dict:
    room = await ctx.store.direct_room()
    return {"tasks": await ctx.store.tasks(room["id"], bot) if room else []}


class TaskBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    agent_id: UUID
    submission_id: UUID
    thread_id: UUID | None = None
    request: str = Field(min_length=1, max_length=20_000)
    recipe: Literal["solo", "build_review", "plan_phase", "resume"] = "solo"
    trust: Literal["owner", "external"] = "owner"
    plan: str | None = Field(default=None, pattern=r"^pln_[a-z0-9_]+$", max_length=64)
    phase: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]+$", max_length=32)
    session: str | None = Field(default=None, pattern=r"^ses_[a-z0-9_]+$", max_length=64)


async def _zion_target(ctx: Context, domain: str, recipe: str, refs: list) -> dict:
    if recipe == "plan_phase":
        selected = await rooms.phase(ctx.zion, domain, *refs)
        task = selected["task"]
        if task:
            rooms.check_lease(task)
            if task["status"] == "blocked":
                raise ValueError("A tarefa da fase está bloqueada no Zion.")
        return {"phase_target": {"plan": selected["plan"], "phase": selected["phase"],
                                 "task": task["id"] if task else None}}
    if recipe == "resume":
        selected = await rooms.resumable(ctx.zion, domain, refs[0], require_host=True)
        if selected["task"]:
            task = await ctx.zion.chamar("record_get", {"id": selected["task"]})
            if task.get("domain") != domain:
                raise ValueError("A tarefa da sessão não pertence à sala.")
            rooms.check_lease(task, owner=selected["id"])
        return {"resume": {"session": selected["id"], "provider": selected["provider"]}}
    return {}


@router.post("/rooms/{room_id}/tasks", status_code=201)
async def propose(
    room_id: UUID, body: TaskBody, response: Response, ctx: Context = Depends(context),
) -> dict:
    _check_changes(ctx)
    room = await _room(ctx, room_id)
    try:
        refs = []
        if body.recipe == "plan_phase" and body.plan and body.phase and not body.session:
            target = await _zion_target(ctx, room["zion_domain"], body.recipe, [body.plan, body.phase])
            refs = [body.plan, target["phase_target"]["phase"]]
        elif body.recipe == "resume" and body.session and not (body.plan or body.phase):
            target = await _zion_target(ctx, room["zion_domain"], body.recipe, [body.session])
            if not any(agent["id"] == body.agent_id and agent["provider"] == target["resume"]["provider"]
                       for agent in await ctx.store.agents()):
                raise ValueError("Selecione o provider da sessão que será retomada.")
            refs = [body.session]
        elif body.recipe in ("plan_phase", "resume") or any((body.plan, body.phase, body.session)):
            raise ValueError("Informe o alvo Zion correspondente à receita.")
        task, created = await ctx.store.propose(
            room, agent_id=body.agent_id, submission_id=body.submission_id,
            request=body.request, trust=body.trust, max_tasks=ctx.config.auto_assign_max_per_root,
            recipe=body.recipe, zion_refs=refs, thread_id=body.thread_id,
        )
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (ZionIndisponivel, ZionRecusou) as exc:
        raise HTTPException(503, "Zion indisponível.") from exc
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not created:
        response.status_code = 200
    return task


class PanelBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    submission_id: UUID
    thread_id: UUID | None = None
    request: str = Field(min_length=1, max_length=20_000)
    agents: list[Literal["claude", "codex"]] = Field(min_length=1, max_length=2)
    repo: str | None = Field(default=None, min_length=1, max_length=140)
    workspace: list[UUID] | None = Field(default=None, max_length=16)
    live_folders: list[UUID] | None = Field(default=None, max_length=16)


@router.post("/rooms/{room_id}/panel", status_code=201)
async def start_panel(room_id: UUID, body: PanelBody, response: Response, ctx: Context = Depends(context)) -> dict:
    return await _start_readonly(room_id, body, response, ctx)


class ChatBody(PanelBody):
    agents: list[Literal["claude", "codex"]] = Field(default_factory=list, max_length=2)
    bot: UUID | None = None
    targets: list[UUID] | None = Field(default=None, min_length=1, max_length=64)
    planner_root: UUID | None = None
    planner_revision: int | None = Field(default=None, ge=1)
    reply_to: UUID | None = None
    quoted_text: str | None = Field(default=None, max_length=20000)
    aside_of: UUID | None = None


class DirectConversationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bot_id: UUID
    context_id: UUID | None = None


class DirectTitleBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=120)


class DirectMessageBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    submission_id: UUID
    request: str = Field(min_length=1, max_length=20_000)
    repo: str | None = Field(default=None, min_length=1, max_length=140)


def _direct_view(row: dict) -> dict:
    contextual = row["zion_domain"] != DIRECT_DOMAIN
    return {
        "id": row["id"], "bot_id": row["bot_id"], "title": row["title"], "is_default": row["is_default"],
        "created_at": row["created_at"], "context_id": row["room_id"] if contextual else None,
        "context_name": row["room_name"] if contextual else None,
        "available": row["archived_at"] is None and row["bot_enabled"],
        "last_activity_at": row.get("last_activity_at", row["created_at"]),
        "last_reply_at": row.get("last_reply_at"), "in_progress": row.get("in_progress", False),
    }


async def _direct_conversation(ctx: Context, conversation_id: UUID) -> dict:
    try:
        async with ctx.store.db.get_session() as session:
            return await direct_conversations.get(session, ctx.store.user, conversation_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/direct/conversations")
async def list_direct_conversations(ctx: Context = Depends(context)) -> dict:
    async with ctx.store.db.get_session() as session:
        rows = await direct_conversations.list_for_user(session, ctx.store.user)
    return {"account_id": ctx.store.user["user_id"], "conversations": [_direct_view(row) for row in rows]}


@router.post("/direct/conversations", status_code=201)
async def create_direct_conversation(body: DirectConversationBody, ctx: Context = Depends(context)) -> dict:
    _check_changes(ctx)
    bot = await ctx.store.agent(body.bot_id)
    if bot is None or not bot["enabled"]:
        raise HTTPException(404, "Bot indisponível.")
    room = await _room(ctx, body.context_id) if body.context_id else await ctx.store.start_direct_room()
    async with ctx.store.db.get_session() as session:
        row = await direct_conversations.create(session, ctx.store.user, room["id"], body.bot_id)
        await session.commit()
    return _direct_view(row)


@router.patch("/direct/conversations/{conversation_id}")
async def rename_direct_conversation(
    conversation_id: UUID, body: DirectTitleBody, ctx: Context = Depends(context),
) -> dict:
    _check_changes(ctx)
    try:
        async with ctx.store.db.get_session() as session:
            row = await direct_conversations.rename(session, ctx.store.user, conversation_id, body.title)
            await session.commit()
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"id": row["id"], "title": row["title"]}


@router.get("/direct/conversations/{conversation_id}/tasks")
async def direct_conversation_tasks(conversation_id: UUID, ctx: Context = Depends(context)) -> dict:
    row = await _direct_conversation(ctx, conversation_id)
    return {"tasks": await ctx.store.tasks(row["room_id"], row["bot_id"], direct_conversation_id=conversation_id)}


@router.post("/direct/conversations/{conversation_id}/chat", status_code=201)
async def send_direct_conversation(
    conversation_id: UUID, body: DirectMessageBody, response: Response, ctx: Context = Depends(context),
) -> dict:
    row = await _direct_conversation(ctx, conversation_id)
    if row["archived_at"] is not None:
        raise HTTPException(409, "O contexto de projeto desta conversa está indisponível.")
    context_id = row["room_id"] if row["zion_domain"] != DIRECT_DOMAIN else None
    if body.repo and context_id is None:
        raise HTTPException(422, "Escolha um contexto de projeto para usar um repositório.")
    return await _start_readonly(
        context_id, ChatBody(bot=row["bot_id"], **body.model_dump()), response, ctx,
        direct_conversation_id=conversation_id,
    )


@router.get("/rooms/{room_id}/threads/{thread_id}/notices")
async def thread_notices(room_id: UUID, thread_id: UUID, ctx: Context = Depends(context)) -> dict:
    await _room(ctx, room_id)
    try:
        async with ctx.store.db.get_session() as session:
            await threads.resolve(session, ctx.store.user, room_id, thread_id)
            notices = await ctx.store._list("""
                SELECT e.seq, e.root_id, e.body, e.created_at, e.author_id, a.name AS author_name,
                       COALESCE(e.author_id = e.user_id, false) AS from_owner,
                       e.kind = 'answer' AS bot_message,
                       e.kind = 'answer' OR EXISTS (SELECT 1 FROM crew_thread_event owner
                               WHERE (owner.user_id, owner.thread_id, owner.source_id) = (e.user_id, e.thread_id, e.source_id)
                                 AND owner.kind = 'notice' AND owner.author_id = owner.user_id)
                       OR EXISTS (SELECT 1 FROM crew_planner_record record
                                  WHERE (record.user_id, record.root_id, record.id) = (e.user_id, e.root_id, e.source_id))
                         AS standalone
                FROM crew_thread_event e
                JOIN crew_task t ON (t.user_id, t.id) = (e.user_id, e.root_id)
                LEFT JOIN crew_agent a ON (a.user_id, a.id) = (e.user_id, e.author_id)
                WHERE e.user_id = :user_id AND e.room_id = :room AND e.thread_id = :thread
                    AND (e.kind = 'notice' OR (e.kind = 'answer' AND t.recipe = 'planejador'))
                    AND NOT COALESCE(t.approval ? 'deleted_chat', false)
                ORDER BY e.seq DESC LIMIT 100
            """, session=session, room=room_id, thread=thread_id)
            return {"notices": notices}
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


class PromoteAsideBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thread_id: UUID | None = None


@router.get("/rooms/{room_id}/asides")
async def list_asides(room_id: UUID, aside_of: UUID | None = None, thread_id: UUID | None = None,
                      ctx: Context = Depends(context)) -> dict:
    await _room(ctx, room_id)
    try:
        return {"asides": await chat_refs.list_asides(ctx.store, room_id, thread_id, aside_of)}
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/rooms/{room_id}/asides/{task_id}/promote")
async def promote_aside(room_id: UUID, task_id: UUID, body: PromoteAsideBody, ctx: Context = Depends(context)) -> dict:
    _check_changes(ctx)
    await _room(ctx, room_id)
    try:
        return await chat_refs.promote(ctx.store, room_id, body.thread_id, task_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/rooms/{room_id}/chat", status_code=201)
async def send_chat(room_id: UUID, body: ChatBody, response: Response, request: Request,
                    ctx: Context = Depends(context)) -> dict:
    room = await _room(ctx, room_id)
    if body.reply_to or body.aside_of:
        if body.bot or body.planner_root or body.planner_revision or (body.reply_to and body.aside_of):
            raise HTTPException(422, "Escolha uma mensagem desta conversa para responder ou tirar dúvida.")
        return await _start_readonly(room_id, body, response, ctx)
    planner_id = room["settings"].get("planner_id")
    pilot = room["settings"].get("coordinator_routing") is True
    by_message = pilot and body.bot is None and body.targets is None and not body.agents
    mention = re.match(r"^@([a-z0-9_-]+)(?=\s|[:,;.!?]|$)", body.request, re.IGNORECASE)
    roster = await ctx.store.room_agents(room) if by_message or (planner_id and (mention or body.targets or body.planner_root)) else []
    handles = room_handles(roster)
    aliases = coordinator_intake.destinatarios_iniciais(body.request) if by_message else ()
    if by_message and not (body.planner_root or body.planner_revision or (
        len(aliases) == 1 and str((handles.get(aliases[0]) or {}).get("id")) == planner_id
        and planner.chat_command(body.request)
    )):
        return await _room_message(room, roster, body, response, request, ctx)
    if planner_id and (mention or body.targets or body.planner_root):
        configured = next((bot for bot in roster if str(bot["id"]) == planner_id), None)
        target_ids = [str(bot) for bot in body.targets or []]
        if by_message:
            named = bool(len(aliases) == 1 and configured and handles.get(aliases[0]) == configured)
        else:
            named = bool(not pilot and configured and mention and handles.get(mention[1].casefold()) == configured)
        planner_targeted = planner_id in target_ids and (not pilot or len(target_ids) == 1)
        if planner_targeted or (named and not target_ids) or (body.planner_root and not mention and not target_ids):
            _check_changes(ctx)
            if body.workspace is not None or body.live_folders:
                raise HTTPException(422, "Use o repositório do trabalho para enviar ao Planejador.")
            if body.bot or body.agents or target_ids and target_ids != [planner_id]:
                raise HTTPException(422, "Envie o trabalho apenas ao Planejador. Peça os especialistas na mensagem.")
            try:
                bot = planner.coordinator(roster, planner_id)
                router_llm = getattr(request.app.state, "crew_llm_router", None)
                command = planner.chat_command(body.request)
                if command:
                    if command[0] == "corrigir" and router_llm is None:
                        raise HTTPException(503, "O modelo do Planejador está indisponível.")
                    result = await planner.control(
                        ctx.store, room, bot, command=command, question=body.request,
                        submission=body.submission_id, root=body.planner_root, revision=body.planner_revision,
                        router=router_llm, crew_cfg=ctx.config, thread_id=body.thread_id,
                    )
                    response.status_code = 200
                    return result
                if body.planner_root:
                    raise HTTPException(422, "Escolha consultar, pausar, retomar, cancelar ou corrigir o objetivo.")
                result, created = await _submit_room_plan(ctx, room, bot, body, router_llm)
            except TaskConflict as exc:
                raise HTTPException(409, str(exc)) from exc
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            except (LLMProviderError, TimeoutError) as exc:
                raise HTTPException(503, "O modelo do Planejador está indisponível.") from exc
            if not created:
                response.status_code = 200
            return result
    if body.planner_root or body.planner_revision:
        raise HTTPException(422, "Escolha o Planejador da sala para controlar este trabalho.")
    return await _start_readonly(room_id, body, response, ctx)


async def _submit_room_plan(ctx, room, bot, body, model, *, correction=None, message_fingerprint=None):
    if body.workspace or body.live_folders:
        raise ValueError("Selecione os recursos no Workspace do trabalho depois de enviar o pedido.")
    if model is None:
        raise HTTPException(503, "O modelo do Coordenador está indisponível.")
    domain = next((item for item in await _domain_list(ctx) if item["slug"] == room["zion_domain"]), None)
    if domain is None:
        raise HTTPException(409, "Domínio da sala indisponível no Zion.")
    repos = [] if room["settings"].get("read_only") else domain["repos"]
    names = [name for name in dict.fromkeys(item["name"] for item in repos)
             if sum(item["name"] == name for item in repos) == 1]
    if body.repo and body.repo not in names:
        raise ValueError("Escolha um repositório Git confirmado nesta sala.")
    return await planner.submit(
        ctx.store, room, bot, question=body.request, submission=body.submission_id,
        requested_repo=body.repo, repo_names=names, router=model, crew_cfg=ctx.config,
        device=ctx.device_id, repos=repos, thread_id=body.thread_id, correction=correction,
        message_fingerprint=message_fingerprint,
    )


async def _existing_room_message(ctx, room, body, fingerprint):
    async with ctx.store.db.get_session() as session:
        rows = await ctx.store._list(f"""
            SELECT {_TASK_FIELDS}, thread_id, origin, approval->>'message_fingerprint' AS message_fingerprint
            FROM crew_task WHERE user_id = :user_id AND submission_id = :submission
        """, session=session, submission=body.submission_id)
        if not rows:
            return None
        prior, = rows
        stored = prior.pop("message_fingerprint")
        origin = prior.pop("origin")
        if stored is None and origin != "desktop_message":
            return None
        prior_thread = prior.pop("thread_id")
        thread_id = body.thread_id
        if thread_id is None and prior["recipe"] == "resume":
            thread_id = prior_thread
        if prior["room_id"] != room["id"]:
            raise TaskConflict("Este identificador já pertence a outra sala.")
        thread = await threads.resolve(session, ctx.store.user, room["id"], thread_id)
        if prior_thread != thread["id"]:
            raise TaskConflict("Este identificador já pertence a outra conversa.")
    if prior["status"] == "deleted":
        raise TaskConflict("Este pedido fazia parte do histórico excluído.")
    same_request = stored == fingerprint if stored is not None else (
        prior["request"] == body.request and prior["requested_repo"] == body.repo and not (body.workspace or body.live_folders)
    )
    if not same_request:
        raise TaskConflict("Este identificador já pertence a outro pedido.")
    return await planner.get(ctx.store, prior["id"]) if prior["recipe"] == planner.RECIPE else prior


async def _zion_room_message(ctx, room, roster, body, proposal, coordinator):
    if room["settings"].get("read_only"):
        raise HTTPException(403, "A execução exige uma sala com Git.")
    if body.workspace or body.live_folders:
        raise ValueError("Escolha o repositório ao confirmar a execução.")
    recipe = "plan_phase" if proposal.fluxo == "executar_fase" else "resume"
    refs = coordinator_intake.alvo_zion(proposal, body.request)
    target = await _zion_target(ctx, room["zion_domain"], recipe, refs)
    if recipe == "plan_phase":
        refs[1] = target["phase_target"]["phase"]
    provider = target.get("resume", {}).get("provider", "claude")
    aliases = coordinator_intake.destinatarios_iniciais(body.request)
    handles = room_handles(roster)
    candidates = [agent for agent in roster if agent["provider"] == provider
                  and "chat_instructions" not in agent["spec"] and not agent["spec"].get("published_scope")]
    writer = next(iter(candidates), None)
    if writer is None:
        raise ValueError(f"Habilite o bot de execução {provider} nesta sala.")
    if aliases and (len(aliases) != 1 or handles.get(aliases[0]) not in (coordinator, writer)):
        raise ValueError(f"Envie o pedido ao Coordenador ou ao bot de execução {provider}.")
    if body.repo:
        repos = [repo for domain in await _domain_list(ctx) if domain["slug"] == room["zion_domain"]
                 for repo in domain["repos"] if repo["name"] == body.repo]
        if len(repos) != 1:
            raise ValueError("Escolha um repositório Git confirmado nesta sala.")
    return await ctx.store.propose(
        room, agent_id=writer["id"], submission_id=body.submission_id, request=body.request,
        trust="owner", max_tasks=ctx.config.auto_assign_max_per_root, recipe=recipe,
        zion_refs=refs, thread_id=body.thread_id, requested_repo=body.repo, origin="desktop_message",
    )


async def _room_message(room, roster, body, response, request, ctx):
    _check_changes(ctx)
    settings = room["settings"]
    model = getattr(request.app.state, "crew_llm_router", None)
    fingerprint = approval_hash({
        "request": body.request, "repo": body.repo,
        "workspace": sorted(map(str, body.workspace)) if body.workspace is not None else None,
        "live_folders": sorted(map(str, body.live_folders or ())),
    })
    try:
        if prior := await _existing_room_message(ctx, room, body, fingerprint):
            response.status_code = 200
            return prior
        try:
            bot = planner.coordinator(roster, settings.get("planner_id"))
        except ValueError as exc:
            raise HTTPException(409, "Escolha um Coordenador disponível nas configurações da sala.") from exc
        if prior := await planner.existing_correction(
            ctx.store, room, bot, body.request, body.repo, body.submission_id, body.thread_id,
        ):
            response.status_code = 200
            return prior
        if model is None:
            raise HTTPException(503, "O modelo do Coordenador está indisponível.")
        sala = coordinator_intake.Sala(roster, settings["planner_id"], frozenset(), frozenset(), {})
        message = coordinator_intake.entrada(body.request, sala)
        raw = await planner.complete(
            model, ajustes().crew_stage, coordinator_intake.Mensagem, coordinator_intake.PROMPT_MENSAGEM, message,
        )
        proposal = coordinator_intake.Mensagem.model_validate_json(raw)
        if proposal.fluxo in coordinator_intake.CORRECOES:
            correction = await coordinator_work.preparar(proposal, body.request, room, roster, ctx.zion)
            correction["details_prompt"] = work_details.prompt(
                coordinator_intake.PROMPT_MENSAGEM, "oficina.coordenar.2", {
                    "Mensagem": json.loads(message)["mensagem_do_dono"],
                    "Bots da sala": ", ".join(room_handles(roster)),
                },
            )
            result, created = await _submit_room_plan(
                ctx, room, bot, body, model, correction=correction, message_fingerprint=fingerprint,
            )
        elif proposal.fluxo == "planejar":
            result, created = await _submit_room_plan(ctx, room, bot, body, model, message_fingerprint=fingerprint)
        elif proposal.fluxo in {"executar_fase", "retomar_sessao"}:
            if proposal.pedido_ambiguo:
                raise ValueError("Indique qual fase ou sessão Zion você quer executar.")
            result, created = await _zion_room_message(ctx, room, roster, body, proposal, bot)
        else:
            consult = coordinator_intake.resolver(proposal, body.request, sala, piloto=True)
            aliases = coordinator_intake.destinatarios_iniciais(body.request)
            if consult.pergunta == "destinatario":
                unknown = next((alias for alias in (*aliases, *proposal.consultados)
                                if alias.casefold() not in room_handles(roster)), None)
                raise ValueError(f"@{unknown} não está entre os bots desta sala." if unknown
                                 else "Escolha os bots da sala que devem responder.")
            if consult.pergunta == "pedido":
                raise ValueError("Qual consulta você quer fazer aos bots da sala?")
            participants = dict.fromkeys(
                (*consult.destinatarios, *consult.consultados) if len(consult.destinatarios) > 1
                else consult.consultados or consult.destinatarios
            )
            selected = body.model_copy(update={"targets": [UUID(item) for item in participants]})
            return await _start_readonly(
                room["id"], selected, response, ctx, routing_revision=settings.get("routing_revision", 0),
                message_fingerprint=fingerprint, synthesis=bot["id"] if consult.sintese and len(participants) > 1 else None,
            )
    except (TaskConflict, HTTPException) as exc:
        if isinstance(exc, HTTPException) and exc.status_code != 409:
            raise
        try:
            if prior := await _existing_room_message(ctx, room, body, fingerprint):
                response.status_code = 200
                return prior
        except TaskConflict as conflict:
            exc = conflict
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(409, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (ZionIndisponivel, ZionRecusou) as exc:
        raise HTTPException(503, "Zion indisponível.") from exc
    except (LLMProviderError, TimeoutError) as exc:
        raise HTTPException(503, "O modelo do Coordenador está indisponível.") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not created:
        response.status_code = 200
    return result


@router.post("/direct/chat", status_code=201)
async def send_direct(body: ChatBody, response: Response, ctx: Context = Depends(context)) -> dict:
    if (not body.bot or body.repo or body.workspace is not None or body.live_folders or body.planner_root or body.planner_revision
            or body.thread_id or body.reply_to or body.aside_of):
        raise HTTPException(422, "Escolha o bot da conversa sem contexto de projeto.")
    return await _start_readonly(None, body, response, ctx)


async def _start_readonly(
    room_id: UUID | None, body: PanelBody, response: Response, ctx: Context,
    *, direct_conversation_id: UUID | None = None, routing_revision: int | None = None,
    message_fingerprint: str | None = None, synthesis: UUID | None = None,
) -> dict:
    _check_changes(ctx)
    chat = isinstance(body, ChatBody)
    bot = None
    targets = None
    relay = None
    agents = body.agents
    reply_to = body.reply_to if chat else None
    aside_of = body.aside_of if chat else None
    if room_id is None:
        room = await ctx.store.start_direct_room()
    else:
        room = await _room(ctx, room_id)
    if routing_revision is not None and (
        not room["settings"].get("coordinator_routing") or room["settings"].get("routing_revision", 0) != routing_revision
    ):
        raise HTTPException(409, "O roteamento da sala mudou. Envie a mensagem novamente.")
    if chat and body.bot:
        if agents or body.targets:
            raise HTTPException(422, "Escolha apenas o bot da conversa direta.")
        bot = await ctx.store.agent(body.bot)
        if bot is None or not bot["enabled"]:
            raise HTTPException(404, "Bot indisponível.")
        bot = chat_agent(bot)
        agents = [] if bot["provider"] == "neo" else [bot["provider"]]
    elif room_id is not None:
        roster = await ctx.store.room_agents(room)
        if reply_to or aside_of:
            try:
                author = await chat_refs.target(
                    ctx.store, room_id, body.thread_id, reply_to or aside_of, allow_question=bool(aside_of),
                )
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
            mentioned = re.match(r"^@([a-z0-9_-]+)(?=\s|[:,.!?]|$)", body.request, re.IGNORECASE)
            if mentioned:
                target = room_handles(roster).get(mentioned[1].casefold())
            else:
                target = next((agent for agent in roster if agent["id"] == author), None)
                if target is None and aside_of:
                    target = next(iter(roster), None)
            targets = [target] if target and target["enabled"] else []
            if len(targets) != 1:
                raise HTTPException(422, "Escolha um bot habilitado da conversa para responder.")
            agents = [] if targets[0]["provider"] == "neo" else [targets[0]["provider"]]
        elif chat and message_fingerprint is None:
            try:
                relay = resolve_relay(body.request, roster)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        if targets is None:
            if relay:
                if agents or body.targets is not None and body.targets != [relay.sender["id"]]:
                    raise HTTPException(422, "Envie o pedido de repasse ao primeiro bot mencionado.")
                targets = [relay.recipient]
                agents = sorted({agent["provider"] for agent in (relay.sender, relay.recipient)
                                 if agent["provider"] != "neo"})
            elif chat and body.targets is not None:
                if agents:
                    raise HTTPException(422, "Escolha os bots da sala uma vez.")
                selected = set(body.targets)
                targets = [agent for agent in roster if agent["id"] in selected]
                if len(targets) != len(body.targets):
                    raise HTTPException(422, "Selecione os bots que estão nesta sala.")
                if message_fingerprint is None and sum(agent["provider"] == "neo" for agent in targets) > 1:
                    raise HTTPException(422, "Mencione um bot Neo de cada vez neste chat.")
                agents = sorted({agent["provider"] for agent in targets if agent["provider"] != "neo"})
            else:
                providers = {a["handle"] for a in roster if "chat_instructions" not in a["spec"]}
                if not set(agents or ["neo"]) <= providers:
                    raise HTTPException(422, "Selecione os bots que estão nesta sala.")
    if agents and not ctx.device_id:
        raise HTTPException(403, "A consulta exige o Mac pareado.")
    domain = None
    if room_id is not None:
        domain = next((item for item in await _domain_list(ctx) if item["slug"] == room["zion_domain"]), None)
        if domain is None:
            raise HTTPException(409, "Domínio da sala indisponível no Zion.")
    if body.workspace is not None:
        if body.repo is not None or not room_id or bot is not None or room["settings"].get("read_only"):
            raise HTTPException(422, "O Workspace só pode ser selecionado em uma conversa da sala.")
        if len(set(body.workspace)) != len(body.workspace) or len(body.workspace) > ajustes().crew_workspace.chat_repo_limit:
            raise HTTPException(422, "Confira os recursos selecionados e o limite do Workspace.")
        if body.workspace and (not agents or any(agent["spec"].get("published_scope")
                or not bot_access.BotAccess.from_spec(agent["spec"]).allow_repo
                for agent in ([relay.sender, relay.recipient] if relay else targets or roster)
                if agent["provider"] in agents)):
            raise HTTPException(422, "Um dos bots selecionados não pode ler o Workspace.")
    if body.live_folders:
        if not chat or not room_id or not agents or bot is not None:
            raise HTTPException(422, "Selecione pastas ao vivo numa conversa da sala com um bot local.")
        if len(set(body.live_folders)) != len(body.live_folders) or len(body.live_folders) > ajustes().crew_workspace.chat_repo_limit:
            raise HTTPException(422, "Confira a seleção de pastas da conversa.")
    repo = None
    if body.repo is not None and not (relay and relay.recipient["provider"] == "neo"):
        matches = [item for item in domain["repos"] if item["name"] == body.repo]
        if len(matches) != 1 or room["settings"].get("read_only") or not agents:
            raise HTTPException(422, "Escolha um repositório Git confirmado nesta sala.")
        if chat and any(agent["spec"].get("published_scope") or not bot_access.BotAccess.from_spec(agent["spec"]).allow_repo
                        for agent in ([relay.sender, relay.recipient] if relay else targets or ([bot] if bot else []))
                        if agent["provider"] != "neo"):
            raise HTTPException(422, "Um dos bots selecionados não tem acesso a este repositório.")
        repo = {"name": body.repo, "path": matches[0]["path"], "domain": room["zion_domain"]}
    try:
        task, created = await panel.submit(
            ctx.store, room, ctx.config, device=ctx.device_id, agents=agents,
            submission=body.submission_id, question=body.request, repo=repo, chat=chat, bot=bot, targets=targets,
            relay=relay, thread_id=body.thread_id, reply_to=reply_to, aside_of=aside_of,
            direct_conversation_id=direct_conversation_id, workspace_ids=body.workspace, live_folder_ids=body.live_folders,
            routing_revision=routing_revision, message_fingerprint=message_fingerprint, synthesis=synthesis,
        )
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (DeviceOffline, DeviceTimeout) as exc:
        raise HTTPException(503, "Mac indisponível para conferir os perfis de leitura.") from exc
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not created:
        response.status_code = 200
    return task


class TaskWorkspaceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    edit: UUID
    edit_more: list[UUID] = Field(default_factory=list, max_length=15)
    read: list[UUID] = Field(default_factory=list, max_length=15)


class PlannerWorkspaceBody(TaskWorkspaceBody):
    revision: int = Field(ge=1)


@router.post("/tasks/{task_id}/planner/workspace")
async def planner_workspace(task_id: UUID, body: PlannerWorkspaceBody, ctx: Context = Depends(context)) -> dict:
    from core.crew import planner_guard, planner_run

    _check_changes(ctx)
    task = await _task(ctx, task_id)
    if task["recipe"] != planner.RECIPE:
        raise HTTPException(404, "Trabalho do Planejador indisponível.")
    if not ctx.device_id or task["settings"].get("read_only"):
        raise HTTPException(403, "O Workspace da tarefa exige o Mac pareado e uma sala Git.")
    if len(body.read) + len(body.edit_more) + 1 > ajustes().crew_workspace.chat_repo_limit:
        raise HTTPException(422, "Reduza o número de recursos da tarefa.")
    try:
        work = await planner.get(ctx.store, task_id)
        links = await workspace.room_links(ctx.store, task["room_id"])
        selection = workspace.task_selection(links, body.edit, body.read, ctx.device_id, body.edit_more)
        target = next(link["name"] for link in links if link["resource_id"] == body.edit)
        edit_ids = {body.edit, *body.edit_more}
        if (target != task["requested_repo"] or any(
                not planner_guard.authorized(work["agreement"], "escrever", link["name"])
                for link in links if link["resource_id"] in edit_ids)):
            raise TaskConflict("Escolha apenas repositórios de edição autorizados pelo acordo.")
        reply = await host_request(ctx.device_id, "crew.workspace.inspect_task", {
            "selection": selection, **coordinator_work.inspect_options(work["agreement"]),
        })
        composition = workspace.confirmed_task(reply, selection)
        await planner_run.set_task_workspace(ctx.store, work, body.revision, composition)
    except (TaskConflict, ValueError) as exc:
        raise HTTPException(409, str(exc)) from exc
    except (DeviceOffline, DeviceTimeout) as exc:
        raise HTTPException(503, "Mac indisponível para conferir o Workspace.") from exc
    return await planner.get(ctx.store, task_id)


class ApprovalTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repo: str | None = Field(default=None, min_length=1, max_length=140)
    workspace: TaskWorkspaceBody | None = None
    thread_id: UUID | None = None
    revision: int = Field(ge=1)


class ApprovalBody(ApprovalTarget):
    fingerprint: str = Field(min_length=64, max_length=64)


class StopBody(BaseModel):
    thread_id: UUID | None = None
    revision: int = Field(ge=1)


async def _task(ctx: Context, task_id: UUID, thread_id: UUID | None = None) -> dict:
    task = await ctx.store.task(task_id)
    if task is None or (thread_id is not None and task["thread_id"] != thread_id):
        raise HTTPException(404, "Tarefa não encontrada.")
    return task


async def _approval(ctx: Context, task_id: UUID, body: ApprovalTarget) -> tuple[dict, dict]:
    _check_changes(ctx)
    task = await _task(ctx, task_id, body.thread_id)
    if task["status"] != "proposed" or task["revision"] != body.revision:
        raise HTTPException(409, "A tarefa mudou ou já recebeu uma decisão.")
    external = external_support(task)
    if (task["recipe"] in ("panel", "panel_answer", planner.RECIPE)
            or task["provider"] not in (("claude", "codex") if task["recipe"] == "resume" else ("claude",))
            or (task["trust"] != "owner" and not external) or not task["enabled"]):
        raise HTTPException(409, "O agente da execução precisa estar habilitado na sala.")
    if ctx.device_id is None or task["settings"].get("read_only"):
        raise HTTPException(403, "A aprovação exige o Mac pareado e uma sala com Git.")
    if body.workspace is not None:
        return task, await _workspace_approval(ctx, task, body)
    if body.repo is None:
        raise HTTPException(422, "Escolha um repositório para editar.")
    if not external and task["recipe"] in ("solo", "build_review"):
        links = [item for item in await workspace.room_links(ctx.store, task["room_id"])
                 if item["kind"] == "git_repo"]
        if links:
            host, _ = await _workspace_host(ctx, [])
            if len(links) > 1 or host == "online":
                raise HTTPException(409, "Escolha o repositório editável nos Recursos da tarefa.")
    if task["requested_repo"] is not None and task["requested_repo"] != body.repo:
        raise HTTPException(409, "O repositório precisa corresponder ao pedido.")
    domains = await _domain_list(ctx)
    repos = [repo for domain in domains if domain["slug"] == task["zion_domain"]
             for repo in domain["repos"] if repo.get("name") == body.repo]
    if len(repos) != 1:
        raise HTTPException(422, "Escolha um repositório cadastrado nesta sala.")
    repo = {"name": body.repo, "path": repos[0]["path"], "domain": task["zion_domain"]}
    delegation = ctx.config.delegation_enabled and not external and task["recipe"] != "resume"
    needs_review = delegation or task["recipe"] in ("build_review", "plan_phase") or task["provider"] == "codex"
    try:
        target = await _zion_target(ctx, task["zion_domain"], task["recipe"], task["zion_refs"])
        if task["recipe"] == "resume" and target["resume"]["provider"] != task["provider"]:
            raise ValueError("O provider da sessão mudou.")
        approval = await host_request(ctx.device_id, "crew.inspect", {
            **repo, **({"review": True} if needs_review else {}), **({"external": True} if external else {}), **target,
        })
    except (ZionIndisponivel, ZionRecusou) as exc:
        raise HTTPException(503, "Zion indisponível.") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (DeviceOffline, DeviceTimeout) as exc:
        raise HTTPException(503, "Mac indisponível para conferir o repositório.") from exc
    base, profile = approval.get("base_sha"), approval.get("profile")
    if not isinstance(base, str) or not SHA.fullmatch(base) or not isinstance(profile, str) or not HASH.fullmatch(profile):
        raise HTTPException(502, "O Mac não confirmou a base e o perfil.")
    snapshot = {
        "device_id": ctx.device_id, "task_id": str(task_id), "revision": task["revision"], "repo": repo,
        "approval": {"base_sha": base, "profile": profile},
        "request_timeout_s": max(1, int(ctx.config.request_timeout_min * 60)),
        "request_hash": approval_hash({"request": task["request"], "refs": task["zion_refs"], "recipe": task["recipe"]}),
        **target,
    }
    if delegation:
        snapshot["delegation"] = True
    if needs_review:
        reviewer, target = approval.get("reviewer"), approval.get("target")
        if not isinstance(reviewer, str) or not HASH.fullmatch(reviewer) or not isinstance(target, str) or not target:
            raise HTTPException(502, "O Mac não confirmou o perfil do revisor e o branch de destino.")
        snapshot["approval"].update(reviewer=reviewer, target=target)
        snapshot.update(max_tasks=ctx.config.auto_assign_max_per_root,
                        review_max_loops=ctx.config.review_max_loops)
    if external:
        checks = approval.get("external_checks")
        if not valid_external_checks(checks):
            raise HTTPException(502, "O Mac não confirmou os testes configurados para o chamado.")
        snapshot["approval"]["external_checks"] = checks
    return task, snapshot


async def _workspace_approval(ctx: Context, task: dict, body: ApprovalTarget) -> dict:
    if body.repo is not None or task["recipe"] not in ("solo", "build_review") or task["trust"] != "owner":
        raise HTTPException(422, "Escolha o Workspace para uma tarefa local de execução ou revisão.")
    if len(body.workspace.read) + len(body.workspace.edit_more) + 1 > ajustes().crew_workspace.chat_repo_limit:
        raise HTTPException(422, "Reduza o número de recursos da tarefa.")
    if body.workspace.edit_more and task["recipe"] != "build_review":
        raise HTTPException(422, "A edição coordenada exige uma tarefa com revisão independente.")
    bot = await ctx.store.agent(task["owner_agent_id"])
    if (bot is None or bot["spec"].get("permission_profile") != "writer"
            or not bot_access.BotAccess.from_spec(bot["spec"]).allow_repo):
        raise HTTPException(403, "A tarefa exige um bot Dev local com acesso a repositórios.")
    links = await workspace.room_links(ctx.store, task["room_id"])
    try:
        selection = workspace.task_selection(links, body.workspace.edit, body.workspace.read, ctx.device_id, body.workspace.edit_more)
        target = next(link["name"] for link in links if link["resource_id"] == body.workspace.edit)
        if task["requested_repo"] is not None and task["requested_repo"] != target:
            raise TaskConflict("O repositório editável precisa corresponder ao pedido.")
        result = await host_request(ctx.device_id, "crew.workspace.inspect_task", {
            "selection": selection, "planner": False, "review": task["recipe"] == "build_review",
        })
        composition = workspace.confirmed_task(result, selection)
    except (DeviceOffline, DeviceTimeout) as exc:
        raise HTTPException(503, "O Mac está indisponível para conferir o Workspace.") from exc
    except (TaskConflict, ValueError) as exc:
        raise HTTPException(409, str(exc)) from exc
    approval = result.get("approval")
    if (not isinstance(approval, dict) or approval.get("base_sha") != composition["edit"]["sha"]
            or not HASH.fullmatch(str(approval.get("profile", "")))
            or (task["recipe"] == "build_review" and not HASH.fullmatch(str(approval.get("reviewer", ""))))
            or (composition.get("edit_more") and approval.get("target") != composition["edit_targets"][0])):
        raise HTTPException(502, "O Mac não confirmou a aprovação do Workspace.")
    snapshot = {
        "device_id": ctx.device_id, "task_id": str(task["id"]), "revision": task["revision"],
        "repo": {"name": composition["edit"]["alias"], "domain": task["zion_domain"]},
        "approval": approval, "task_workspace": composition, "room_domain": task["zion_domain"],
        "request_timeout_s": max(1, int(ctx.config.request_timeout_min * 60)),
        "request_hash": approval_hash({"request": task["request"], "refs": task["zion_refs"], "recipe": task["recipe"]}),
    }
    if task["recipe"] == "build_review":
        snapshot["review_max_loops"] = ctx.config.review_max_loops
        snapshot["max_tasks"] = ctx.config.auto_assign_max_per_root
    return snapshot


@router.get("/tasks/{task_id}/execution")
async def execution_status(task_id: UUID, ctx: Context = Depends(context)) -> dict:
    task = await _task(ctx, task_id)
    if task["recipe"] == planner.RECIPE:
        from core.crew import planner_run

        work = await planner.get(ctx.store, task_id)
        return {"revision": task["revision"], "assignment": None, "planner": work,
                "planner_run": await planner_run.overview(ctx.store, work)}
    if task["recipe"] == "panel":
        return {"revision": task["revision"], "assignment": None,
                "panel": await panel.status(ctx.store, task_id, cfg=ctx.config)}
    return {"revision": task["revision"], "assignment": await ctx.store.assignment(task_id),
            "author": {"name": task["agent_name"], "provider": task["provider"]}}


async def _get_work_details(ctx: Context, task_id: UUID, thread_id: UUID):
    task = await _task(ctx, task_id, thread_id)
    if task["root_id"] != task["id"]:
        raise HTTPException(404, "Selecione um pedido desta conversa.")
    if task["recipe"] == planner.RECIPE:
        from core.crew import planner_run

        work = await planner.get(ctx.store, task_id)
        return await work_details.get(ctx.store, task, work, await planner_run.overview(ctx.store, work))
    return await work_details.get(ctx.store, task)


@router.get("/tasks/{task_id}/details")
async def task_details(task_id: UUID, thread_id: UUID, ctx: Context = Depends(context)) -> dict:
    return await _get_work_details(ctx, task_id, thread_id)


class TaskZionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thread_id: UUID
    record: str = Field(min_length=1, max_length=64)


@router.post("/tasks/{task_id}/details/zion")
async def task_zion_detail(task_id: UUID, body: TaskZionBody, ctx: Context = Depends(context)) -> dict:
    details = await _get_work_details(ctx, task_id, body.thread_id)
    if body.record not in {item["id"] for item in details["references"]}:
        raise HTTPException(404, "Referência indisponível neste pedido.")
    try:
        args = {"id": body.record, "full": True}
        if body.record.startswith("ses_"):
            args["checkpoints"] = 1
        record = await ctx.zion.chamar("record_get", args)
    except ZionIndisponivel as exc:
        raise HTTPException(503, "Zion indisponível.") from exc
    except ZionRecusou as exc:
        raise HTTPException(404, "Referência indisponível neste pedido.") from exc
    if (not isinstance(record, dict) or record.get("id") != body.record
            or record.get("domain") != details["domain"]):
        raise HTTPException(404, "Referência indisponível neste pedido.")
    checkpoints = record.get("checkpoints")
    last = checkpoints[-1] if isinstance(checkpoints, list) and checkpoints else None
    checkpoint = None
    if isinstance(last, dict):
        checkpoint = {"at": work_details.safe(last.get("at"), 50), "goal": work_details.safe(last.get("goal"), 1000)}
        for label in ("done", "verify"):
            values = last.get(label)
            checkpoint[label] = [work_details.safe(item, 500) for item in values[:12]
                                 if isinstance(item, str)] if isinstance(values, list) else []
    return {"id": body.record, "title": work_details.safe(record.get("title"), 200),
            "status": work_details.safe(record.get("status"), 60), "body": work_details.safe(record.get("body"), 12000),
            "checkpoint": checkpoint}


class QuotaResumeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    child_id: UUID
    auto_resume: StrictBool
    retry_now: StrictBool = False


class RereadBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    receipt: UUID


@router.post("/tasks/{task_id}/reread")
async def reread_folder(task_id: UUID, body: RereadBody, ctx: Context = Depends(context)) -> dict:
    await _task(ctx, task_id)
    if not ctx.device_id:
        raise HTTPException(503, "Mac offline.")
    try:
        return await live_folder.reread(ctx.store, task_id, body.receipt, ctx.device_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/tasks/{task_id}/quota_resume")
async def set_quota_resume(task_id: UUID, body: QuotaResumeBody, ctx: Context = Depends(context)) -> dict:
    _check_changes(ctx)
    await _task(ctx, task_id)
    try:
        await panel.set_quota_resume(ctx.store, task_id, body.revision, body.child_id, body.auto_resume,
                                     body.retry_now, ctx.config)
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    return await panel.status(ctx.store, task_id, cfg=ctx.config)


class PendingAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["verificar", "recusar", "liberar", "renovar"]
    pending_id: UUID
    thread_id: UUID | None = None
    version: int = Field(ge=1)
    submission_id: UUID


@router.post("/tasks/{task_id}/planner/pending")
async def answer_planner_pending(task_id: UUID, body: PendingAnswer, ctx: Context = Depends(context)) -> dict:
    """Resposta do dono a uma pendência da raiz pelo cartão (P6). Consumida uma vez, presa à versão mostrada."""
    from core.crew import planner_run

    _check_changes(ctx)
    task = await _task(ctx, task_id, body.thread_id)
    if task["recipe"] != planner.RECIPE:
        raise HTTPException(404, "Trabalho do Planejador não encontrado.")
    try:
        work = await planner.get(ctx.store, task_id)
        await planner_run.answer(ctx.store, work, decision=body.decision, submission=body.submission_id,
                                 pending_id=body.pending_id, version=body.version)
        work = await planner.get(ctx.store, task_id)
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"planner": work, "planner_run": await planner_run.overview(ctx.store, work)}


@router.post("/tasks/{task_id}/preview")
async def approval_preview(task_id: UUID, body: ApprovalTarget, ctx: Context = Depends(context)) -> dict:
    _, snapshot = await _approval(ctx, task_id, body)
    deadline = datetime.now(timezone.utc) + timedelta(minutes=ctx.config.request_timeout_min)
    try:
        offer = await ctx.store.prepare_approval(task_id, body.revision, snapshot, deadline)
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"fingerprint": offer["fingerprint"], "base_sha": snapshot["approval"]["base_sha"],
            "deadline": deadline, "delegation": snapshot.get("delegation", False),
            **({"workspace": snapshot["task_workspace"]} if "task_workspace" in snapshot else {})}


@router.post("/tasks/{task_id}/review-workspace")
async def review_workspace(task_id: UUID, body: StopBody, ctx: Context = Depends(context)) -> dict:
    _check_changes(ctx)
    await _task(ctx, task_id, body.thread_id)
    try:
        return {"revision": await ctx.store.reopen_workspace(task_id, body.revision)}
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/tasks/{task_id}/approve", status_code=202)
async def approve(task_id: UUID, body: ApprovalBody, ctx: Context = Depends(context)) -> dict:
    task, snapshot = await _approval(ctx, task_id, body)
    if approval_hash(snapshot) != body.fingerprint:
        raise HTTPException(409, "Base ou perfil desatualizado. Revise o escopo antes de aprovar.")
    try:
        return await ctx.store.approve(
            task, {**snapshot, "approved_by": str(ctx.store.user["user_id"])},
            datetime.now(timezone.utc) + timedelta(hours=ctx.config.mac_offline_wait_h),
        )
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/tasks/{task_id}/stop", status_code=202)
async def stop(task_id: UUID, body: StopBody, ctx: Context = Depends(context)) -> dict:
    task = await _task(ctx, task_id, body.thread_id)
    if task["recipe"] == planner.RECIPE:
        raise HTTPException(409, "Envie o cancelamento ao Planejador no chat da sala.")
    stopped = (await panel.stop(ctx.store, task_id, body.revision) if task["recipe"] == "panel"
               else await ctx.store.request_stop(task_id, body.revision))
    if not stopped:
        raise HTTPException(409, "A corrida já terminou ou a revisão mudou.")
    return {"stop_requested": True}


class MergeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thread_id: UUID | None = None
    revision: int = Field(ge=1)
    head_sha: str = Field(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
    heads: dict[UUID, Annotated[str, StringConstraints(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")]] | None = Field(
        default=None, max_length=16)


@router.post("/tasks/{task_id}/merge")
async def merge(task_id: UUID, body: MergeBody, ctx: Context = Depends(context)) -> dict:
    _check_changes(ctx)
    task = await _task(ctx, task_id, body.thread_id)
    run = await ctx.store.assignment(task_id, internal=True)
    composition = (run or {}).get("workspace") or {}
    coordinated = bool(composition.get("edit_more"))
    planner_delivery = coordinated and task["recipe"] == "planner_build" and task["root_status"] == "delivered"
    if ((task["recipe"] not in ("build_review", "plan_phase") and not planner_delivery)
            or task["revision"] != body.revision
            or task["status"] not in ("delivered", "merged") or not run
            or run["revision"] != body.revision or run["status"] not in ("delivered", "merged")
            or (composition and not coordinated) or run["head_sha"] != body.head_sha or not ctx.device_id
            or task["settings"].get("read_only")
            or ctx.device_id != run["device_id"]):
        raise HTTPException(409, "A revisão não libera este commit neste Mac.")
    result = run["result"] or {}
    if result.get("review", {}).get("verdict") != "approve" or result["review"].get("head_sha") != body.head_sha:
        raise HTTPException(409, "O commit precisa de um veredito de aprovação.")
    if coordinated:
        return await _merge_workspace(task_id, task, ctx, body, run, composition, result)
    if body.heads is not None:
        raise HTTPException(422, "Informe a composição apenas para edição coordenada.")
    if task["status"] == "merged":
        return {"merged_sha": result["merged_sha"]}
    try:
        receipt = await host_request(ctx.device_id, "crew.merge", {
            "assignment_id": str(run["id"]), "head_sha": body.head_sha,
        })
        merged = receipt.get("merged_sha")
        if not isinstance(merged, str) or not SHA.fullmatch(merged):
            raise TaskConflict("O Mac não confirmou o merge.")
        await ctx.store.record_merge(task_id, body.revision, {"merged_sha": merged})
    except (DeviceOffline, DeviceTimeout) as exc:
        raise HTTPException(503, "A confirmação do merge está indisponível no Mac.") from exc
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"merged_sha": merged}


async def _merge_workspace(task_id, task, ctx, body, run, composition, result):
    if (not workspace.valid_deliveries(composition, result)
            or not workspace.tested_composition(composition, result, result.get("composition_test"))):
        raise HTTPException(409, "A revisão e a suíte precisam confirmar a composição.")
    heads = {item["resource_id"]: item["head_sha"] for item in result["deliveries"]}
    if body.heads is None or {str(key): sha for key, sha in body.heads.items()} != heads:
        raise HTTPException(409, "Confirme os commits de todos os repositórios da entrega.")
    if task["status"] == "merged":
        return {"integration": result["integration"]}
    try:
        links = await workspace.room_links(ctx.store, task["room_id"])
        aliases = {str(link["resource_id"]): link["alias"] for link in links if link["kind"] == "git_repo"}
        if any(aliases.get(item["resource_id"]) != item["alias"] for item in workspace.edits(composition)):
            raise TaskConflict("Os vínculos de edição da sala mudaram.")
        receipt = await host_request(ctx.device_id, "crew.merge", {
            "assignment_id": str(run["id"]), "head_sha": body.head_sha, "heads": heads,
        })
        changed = {item["resource_id"] for item in result["deliveries"] if item["head_sha"] != item["base_sha"]}
        integrated, errors = receipt.get("integrated"), receipt.get("errors")
        if (not isinstance(integrated, dict) or not isinstance(errors, dict)
                or set(integrated) & set(errors) or (set(integrated) | set(errors)) - changed
                or any(not isinstance(sha, str) or not SHA.fullmatch(sha) for sha in integrated.values())
                or any(not isinstance(reason, str) for reason in errors.values())):
            raise TaskConflict("O Mac não confirmou a integração de cada repositório.")
        integration = await ctx.store.record_workspace_merge(task_id, run, {
            "integrated": integrated, "errors": {key: redact_text(reason)[:300] for key, reason in errors.items()},
        }, changed)
    except (DeviceOffline, DeviceTimeout) as exc:
        raise HTTPException(503, "O Mac está indisponível. Tente novamente para recuperar os recibos.") from exc
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"integration": integration}


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    decision: Literal["allow", "deny"]
    values: dict[str, object] = Field(default_factory=dict, max_length=12)


@router.get("/inbox")
async def inbox(ctx: Context = Depends(context)) -> dict:
    if not ctx.config.enabled:
        return {"enabled": False, "items": []}
    items = await LiveRequests(ctx.store).inbox()
    model_requests = await bot_models.inbox(ctx.store)
    offers = await ctx.store.approval_offers(ctx.device_id)
    for item in [*items, *model_requests]:
        item["title"] = redact_text(item["title"])[:120]
        item.pop("device_id", None)
    for offer in offers:
        task_id = offer.pop("id")
        target = f" · {offer['target']}" if offer["target"] else ""
        consultation = " · consultas ao Codex em modo somente leitura" if offer.pop("delegation") else ""
        offer.update(id=task_id, task_id=task_id, kind="plan_approval", fields=[],
                     title=redact_text(offer["title"])[:120],
                     message=redact_text(f"{offer['repo']}{target} · base {offer['base_sha'][:12]}{consultation}"))
    return {"enabled": True, "items": [*items, *model_requests, *offers]}


@router.post("/requests/{request_id}/decide")
async def decide(request_id: UUID, body: DecisionBody, ctx: Context = Depends(context)) -> dict:
    _check_changes(ctx)
    try:
        if not await bot_models.decide(ctx.store, request_id, body.revision, body.decision, body.values):
            await LiveRequests(ctx.store).decide(request_id, body.revision, body.decision, body.values)
    except TaskConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"recorded": True}
