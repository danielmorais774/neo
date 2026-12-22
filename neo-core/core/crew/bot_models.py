"""Modelos selecionados para turnos de leitura da Oficina."""
import asyncio
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import text

from core.crew.store import TaskConflict
from core.llm import catalog
from shared.exceptions import LLMProviderError

OptionId = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[^\x00-\x1f\x7f]{1,160}$")]
ReservePolicy = Literal["inherit", "off", "ask", "automatic"]


class ModelChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: OptionId
    model: OptionId
    effort: OptionId | None = None


class BotModels(BaseModel):
    model_config = ConfigDict(extra="forbid")
    primary: ModelChoice | None = None
    reserves: list[ModelChoice] = Field(default_factory=list, max_length=12)
    policy: ReservePolicy = "inherit"

    @model_validator(mode="after")
    def unique_choices(self):
        choices = [(choice.provider, choice.model) for choice in self.choices()]
        if len(choices) != len(set(choices)):
            raise ValueError("Cada modelo só pode aparecer uma vez.")
        return self

    def choices(self) -> list[ModelChoice]:
        return ([self.primary] if self.primary is not None else []) + self.reserves


@dataclass(frozen=True)
class ModelReply:
    text: str
    model: dict | None = None


class AwaitingReserve(Exception):
    pass


def snapshot(bot: dict | None, default_policy: str, reserve_limit: int) -> dict | None:
    if bot is None:
        return None
    spec = bot["spec"]
    models = spec.get("profile", {}).get("models")
    if not models or spec.get("published_scope"):
        return None
    selection = BotModels.model_validate(models)
    if not selection.choices():
        return None
    data = selection.model_dump(mode="json")
    data["reserves"] = data["reserves"][:reserve_limit]
    if selection.policy == "inherit":
        data["policy"] = default_policy
    return data


def valid_neo_model(choice: ModelChoice) -> bool:
    catalog_now = catalog.current()
    provider = catalog_now.provider_by_name.get(choice.provider)
    return bool(provider and provider.enabled and any(
        entry.id == choice.model and entry.in_selector
        for entry in catalog_now.models_by_provider.get(choice.provider, ())
    ))


def neo_efforts(choice: ModelChoice) -> list[str]:
    provider = catalog.current().provider_by_name.get(choice.provider)
    if provider and provider.adapter == "openrouter" and choice.model.split("@", 1)[0] in {
        "openai/gpt-5.1", "openai/gpt-5.2", "openai/gpt-5.4", "openai/gpt-5.4-mini",
    }:
        return ["low", "medium", "high"]
    return []


def completion_options(choice: ModelChoice | None) -> dict:
    if choice and choice.effort and choice.effort in neo_efforts(choice):
        return {"disable_thinking": False, "extra_body": {"reasoning": {"effort": choice.effort}}}
    return {"disable_thinking": True}


def eligible_failure(exc: BaseException) -> bool:
    """Reserva cobre indisponibilidade, cota e modelo removido pelo provedor."""
    while exc is not None:
        if isinstance(exc, (asyncio.TimeoutError, ConnectionError)):
            return True
        status = getattr(exc, "status_code", None)
        details = getattr(exc, "details", None) or {}
        if status in (402, 404, 408, 429, 500, 502, 503, 504) or (
            isinstance(exc, LLMProviderError) and "available" in details
        ):
            return True
        code = getattr(exc, "code", None)
        if code in ("model_not_found", "insufficient_quota", "rate_limit_exceeded"):
            return True
        exc = exc.__cause__
    return False


async def run_read(session, params, approval, stage, join, prompt, opinions, settings, *, identity=None) -> ModelReply:
    async def invoke(choice=None, *, reserve=False, timeout=None):
        options = {"identity": identity}
        if choice is not None:
            options.update(choice=choice, reserve=reserve)
        request = join(prompt, opinions, **options)
        response = await asyncio.wait_for(request, timeout) if timeout else await request
        return response if isinstance(response, ModelReply) else ModelReply(response or "")

    if not settings:
        return await invoke()
    models = BotModels.model_validate(settings)
    budget = approval["model_timeout_s"]
    attempt = budget / (1 + len(models.reserves)) if models.policy == "automatic" else budget
    ask = approval.get("model_request", {})
    if ask.get("stage") == stage:
        index = ask.get("selected")
        if type(index) is int and 0 <= index < len(models.reserves):
            return await invoke(models.reserves[index], reserve=True, timeout=budget)
        if "selected" not in ask and datetime.fromisoformat(ask["deadline"]) > datetime.now(timezone.utc):
            raise AwaitingReserve
        return ModelReply("")
    try:
        return await invoke(models.primary, timeout=attempt)
    except Exception as exc:
        if not models.reserves or models.policy not in ("ask", "automatic") or not eligible_failure(exc):
            raise
    if models.policy == "ask":
        now = datetime.now(timezone.utc)
        request = {
            "id": str(uuid4()), "stage": stage,
            "deadline": (now + timedelta(seconds=approval["model_decision_seconds"])).isoformat(),
            "choices": [f"{choice.provider} / {choice.model}" for choice in models.reserves],
        }
        await session.execute(text("""
            UPDATE crew_task SET status = 'asking',
                approval = approval || jsonb_build_object('model_request', CAST(:request AS jsonb))
            WHERE user_id = :user_id AND id = :task AND finished_at IS NULL
                AND NOT (approval ? 'stop_requested')
        """), {**params, "request": json.dumps(request)})
        await session.commit()
        raise AwaitingReserve
    for choice in models.reserves:
        try:
            return await invoke(choice, reserve=True, timeout=attempt)
        except Exception as exc:
            if not eligible_failure(exc):
                raise
    return ModelReply("")


async def inbox(store):
    return await store._list("""
        SELECT CAST(approval #>> '{model_request,id}' AS uuid) AS id,
               t.id AS task_id, title, revision, 'question' AS kind,
               'O modelo principal está indisponível. Qual modelo de reserva pode responder?' AS message,
               CAST(approval #>> '{model_request,deadline}' AS timestamptz) AS deadline,
               jsonb_build_array(jsonb_build_object(
                   'id', '0', 'label', 'Modelo de reserva', 'choices', approval #> '{model_request,choices}',
                   'multiple', false, 'boolean', false, 'required', true
               )) AS fields
        FROM crew_task t WHERE user_id = :user_id AND recipe = 'panel' AND finished_at IS NULL
            AND NOT (approval ? 'stop_requested') AND approval ? 'model_request'
            AND NOT ((approval->'model_request') ? 'selected')
            AND CAST(approval #>> '{model_request,deadline}' AS timestamptz) > now()
    """)


async def decide(store, request_id, revision, decision, values) -> bool:
    if decision == "allow" and (set(values) != {"0"} or type(values["0"]) is not int):
        # Only handle these replies once the request is recognized below.
        selected = -1
    else:
        selected = values.get("0") if decision == "allow" else None
    params = {**store.user, "id": str(request_id), "revision": revision}
    async with store.db.get_session() as session:
        request = (await session.execute(text("""
            SELECT t.id, t.revision, approval->'model_request' AS request
            FROM crew_task t WHERE user_id = :user_id AND recipe = 'panel'
                AND finished_at IS NULL AND NOT (approval ? 'stop_requested')
                AND approval #>> '{model_request,id}' = :id
            FOR UPDATE
        """), params)).mappings().one_or_none()
        if request is None:
            return False
        saved = request["request"]
        if request["revision"] != revision or "selected" in saved or (
            datetime.fromisoformat(saved["deadline"]) <= datetime.now(timezone.utc)
        ):
            raise TaskConflict("O pedido de troca já foi respondido ou expirou.")
        if selected is not None and not 0 <= selected < len(saved["choices"]):
            raise TaskConflict("Escolha um dos modelos indicados.")
        await session.execute(text("""
            UPDATE crew_task SET status = 'queued',
                approval = jsonb_set(approval, '{model_request,selected}', CAST(:selection AS jsonb))
            WHERE user_id = :user_id AND id = :task
        """), {**params, "task": request["id"], "selection": json.dumps(selected)})
        await session.commit()
        return True
