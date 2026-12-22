"""Owner-scoped Oficina publications and Agenda routines for read-only room turns."""

from datetime import datetime, timezone
from uuid import UUID, uuid4, uuid5

from sqlalchemy import select, text

from core.crew import threads
from core.crew.chat import agent_alias, chat_agent
from core.crew.store import TaskConflict
from core.scheduler.service import ScheduleValidationError, normalize_payload
from core.scheduler.timing import utcnow
from db.models.agent_job import AgentJob
from db.models.scheduled_task import CREW_ROUTINE_ACTION as ACTION
from db.models.scheduled_task import CREW_ROUTINE_JOB_KIND as JOB_KIND
from db.models.scheduled_task import MAX_CONSECUTIVE_ERRORS, ScheduledTask

_ROSTER_KEY = "bot_publications"
_APPEARANCE = ("title", "description", "avatar", "color")
_ACTIVE = ("queued", "running")


def room_roster(settings: dict, agents: list[dict]) -> list[dict]:
    """Combine independent room membership with the published profile revision."""
    selected = settings.get("bot_ids")
    publications = settings.get(_ROSTER_KEY) or {}
    roster = []
    for agent in agents:
        if not agent["enabled"]:
            continue
        key = str(agent["id"])
        if published := publications.get(key):
            public = published["profile"]
            profile = {field: public[field] for field in (*_APPEARANCE, "instructions", "neo_identity") if field in public}
            spec = {"profile": profile, "profile_revision": published["revision"],
                    "permission_profile": "readonly", "published_scope": True}
            if "chat_instructions" in agent["spec"]:
                spec["chat_instructions"] = profile.get("instructions", "")
            roster.append({**agent, "name": public["name"], "provider": public.get("provider", agent["provider"]), "spec": spec})
        elif key in selected if selected is not None else "chat_instructions" not in agent["spec"]:
            roster.append(chat_agent(agent))
    return roster


def publication_snapshot(bot: dict, include_instructions: bool) -> dict:
    from core.crew.bot_identity import neo_identity

    spec = bot["spec"]
    profile = spec.get("profile") or {}
    visible = {field: profile[field] for field in _APPEARANCE if isinstance(profile.get(field), str)}
    if include_instructions:
        visible["instructions"] = profile.get("instructions", spec.get("chat_instructions", ""))
    return {
        "revision": spec.get("profile_revision", 0),
        "include_instructions": include_instructions,
        "profile": {**visible, "name": bot["name"], "handle": bot["handle"],
                    "provider": chat_agent(bot)["provider"], "alias": agent_alias(bot), "neo_identity": neo_identity(bot)},
    }


async def list_publications(store, bot: dict) -> list[dict]:
    key = str(bot["id"])
    return [{"room_id": room["id"], "current_revision": bot["spec"].get("profile_revision", 0),
             **room["settings"][_ROSTER_KEY][key]}
            for room in await store.rooms() if key in (room["settings"].get(_ROSTER_KEY) or {})]


async def change_publication(store, room_id: UUID, bot_id: UUID, *, revision: int | None,
                             include_instructions: bool = False, max_readers: int) -> dict | None:
    key = str(bot_id)
    async with store.db.get_session() as session:
        settings = await store.lock_room(session, room_id)
        publications = dict(settings.get(_ROSTER_KEY) or {})
        if revision is None:
            publications.pop(key, None)
            result = None
        else:
            if settings.get("planner_id") == key:
                raise TaskConflict("Troque o Coordenador da sala antes de publicar este bot nela.")
            params = {**store.user, "bot": bot_id}
            row = (await session.execute(text("""
                SELECT id, handle, name, provider, spec, enabled FROM crew_agent
                WHERE user_id = :user_id AND id = :bot AND enabled FOR SHARE
            """), params)).mappings().one_or_none()
            if row is None:
                raise TaskConflict("Bot indisponível.")
            snapshot = publication_snapshot(dict(row), include_instructions)
            if snapshot["revision"] != revision:
                raise TaskConflict("O perfil mudou. Atualize as configurações antes de publicar.")
            publications[key] = snapshot
            agents = await store.agents(session=session)
            old = sum(a["provider"] != "neo" for a in room_roster(settings, agents))
            new = sum(a["provider"] != "neo"
                      for a in room_roster({**settings, _ROSTER_KEY: publications}, agents))
            if new > max_readers and new > old:
                raise TaskConflict(f"Escolha até {max_readers} bots de leitura por sala.")
            result = {"room_id": room_id, "current_revision": revision, **snapshot}
        await store.update_room_settings(session, room_id, {_ROSTER_KEY: publications})
        if publications != (settings.get(_ROSTER_KEY) or {}):
            await threads.end_sessions(session, store.user, room_id=room_id, agent_id=bot_id,
                                       reason="bot_publication_changed")
        await session.commit()
        return result


def _bindings(user_id: UUID, bot_id: UUID):
    return (ScheduledTask.user_id == user_id, ScheduledTask.action_kind == ACTION,
            ScheduledTask.action_json["bot_id"].astext == str(bot_id))


async def list_routines(store, bot_id: UUID) -> list[dict]:
    async with store.db.get_session() as session:
        query = select(ScheduledTask).where(*_bindings(store.user["user_id"], bot_id))
        tasks = (await session.execute(query.order_by(ScheduledTask.created_at.desc()))).scalars()
        return [await routine_dict(session, task) for task in tasks]


async def save_routine(store, bot: dict, payload: dict, *, routine_id: UUID | None, device: str | None) -> dict | None:
    user_id = store.user["user_id"]
    async with store.db.get_session() as session:
        task = None
        if routine_id is not None:
            query = select(ScheduledTask).where(ScheduledTask.id == routine_id, *_bindings(user_id, bot["id"]))
            task = (await session.execute(query.with_for_update())).scalar_one_or_none()
            if task is None:
                return None
        baseline = _routine_fields(task) if task is not None else {}
        data = {**baseline, **payload}
        enabled = data["enabled"]
        if task is not None and set(payload) == {"enabled"} and task.enabled == enabled:
            return await routine_dict(session, task)
        if task is not None and set(payload) == {"enabled"} and not enabled:
            task.enabled = False
            task.next_run_at = None
            task.paused_reason = "pausada pelo usuário"
            task.action_json = {**task.action_json, "revision": str(uuid4())}
        else:
            room_id = UUID(str(data["room_id"]))
            room = await store.room(room_id, session=session)
            roster = await store.room_agents(room, session=session) if room else []
            entry = next((agent for agent in roster if agent["id"] == bot["id"]), None)
            if room is None or entry is None:
                raise ScheduleValidationError("Escolha uma sala em que este bot participa.")
            device = device or ((task.action_json or {}).get("device") if task else None)
            if enabled and (entry["provider"] != "neo" or data["condition"] == "mac_online") and not device:
                raise ScheduleValidationError("Ative esta rotina em um Mac pareado.")
            action = {"bot_id": str(bot["id"]), "room_id": str(room_id), "source": data["source"],
                      "request": data["request"], "device": device, "condition": data["condition"],
                      "requires_publication": bool(entry["spec"].get("published_scope")),
                      "revision": str(uuid4())}
            fields = normalize_payload(
                {**data, "notify_policy": "silent", "misfire_policy": "run_once"}, user_id=user_id,
                crew_routine=action,
            )
            fields.update(
                paused_reason="" if enabled else "pausada pelo usuário",
                consecutive_errors=0,
            )
            if not enabled:
                fields["next_run_at"] = None
            if task is None:
                task = ScheduledTask(**fields)
            else:
                for name, value in fields.items():
                    setattr(task, name, value)
        task.updated_at = utcnow()
        session.add(task)
        await session.flush()
        result = await routine_dict(session, task)
        await session.commit()
        return result


async def delete_routine(store, bot_id: UUID, routine_id: UUID) -> bool:
    async with store.db.get_session() as session:
        query = select(ScheduledTask).where(ScheduledTask.id == routine_id,
                                            *_bindings(store.user["user_id"], bot_id)).with_for_update()
        task = (await session.execute(query)).scalar_one_or_none()
        if task is None:
            return False
        await session.delete(task)
        await session.commit()
        return True


def _stamp(value: datetime | None) -> str | None:
    return value.replace(tzinfo=timezone.utc).isoformat() if value else None


def _routine_fields(task: ScheduledTask) -> dict:
    return {"id": str(task.id), "name": task.name, "enabled": task.enabled, "schedule_kind": task.schedule_kind,
            "schedule_expr": task.schedule_expr, "timezone": task.timezone,
            **{field: task.action_json[field] for field in ("request", "source", "room_id", "condition")}}


async def routine_dict(session, task: ScheduledTask) -> dict:
    day = _stamp(task.next_run_at) if task.enabled else None
    last = await session.get(AgentJob, task.last_job_id) if task.last_job_id else None
    outcome = await _crew_outcome(session, last) if last else None
    return {**_routine_fields(task), "next_run_at": day, "paused_reason": task.paused_reason,
            "last_status": outcome["status"] if outcome else last.status if last else task.last_status}


async def _crew_outcome(session, job: AgentJob, *, with_result: bool = False) -> dict | None:
    row = (await session.execute(text("""
        SELECT t.id, t.status, t.finished_at
        FROM crew_task t WHERE t.user_id = :user AND t.submission_id = :job
            AND t.recipe = 'panel' AND t.approval ? 'scheduled_routine'
    """), {"user": job.user_id, "job": job.id})).mappings().one_or_none()
    if row is None:
        return None
    result = dict(row)
    if with_result and row["status"] in ("delivered", "partial"):
        result["summary"] = (await session.execute(text("""
            SELECT left(COALESCE(
                (SELECT m.text FROM crew_message m WHERE m.user_id = :user AND m.task_id = :task
                 ORDER BY m.at, m.id LIMIT 1),
                (SELECT COALESCE(a.result->>'answer', a.result->>'reason') FROM crew_task child
                 JOIN crew_assignment a
                   ON (a.user_id, a.task_id, a.revision) = (child.user_id, child.id, child.revision)
                 WHERE child.user_id = :user AND child.parent_id = :task
                 ORDER BY child.created_at LIMIT 1)
            ), 1000)
        """), {"user": job.user_id, "task": row["id"]})).scalar_one()
    return result


async def history(store, bot_id: UUID, routine_id: UUID, *, limit: int) -> list[dict] | None:
    async with store.db.get_session() as session:
        query = select(ScheduledTask).where(ScheduledTask.id == routine_id,
                                            *_bindings(store.user["user_id"], bot_id))
        task = (await session.execute(query)).scalar_one_or_none()
        if task is None:
            return None
        jobs = (await session.execute(select(AgentJob).where(
            AgentJob.user_id == task.user_id, AgentJob.kind == JOB_KIND,
            AgentJob.extra_metadata["scheduled_task_id"].as_string() == str(routine_id),
        ).order_by(AgentJob.created_at.desc()).limit(limit))).scalars().all()
        result = []
        for job in jobs:
            outcome = await _crew_outcome(session, job, with_result=True)
            result.append({"id": job.id, "status": outcome["status"] if outcome else job.status,
                           "result": outcome.get("summary") if outcome else job.result_summary,
                           "room_id": job.spec_json["action"]["room_id"], "fire_at": job.spec_json["fire_at"],
                           "crew_task_id": outcome["id"] if outcome else None})
        return result


async def enqueue_occurrence(service, claimed: ScheduledTask, now: datetime) -> None:
    """Advance the Agenda clock and create the occurrence in the same transaction."""
    due = claimed.next_run_at
    async with service.db.get_session() as session:
        query = select(ScheduledTask).where(ScheduledTask.id == claimed.id).with_for_update()
        task = (await session.execute(query)).scalar_one_or_none()
        if task is None or not task.enabled or task.action_kind != ACTION or task.next_run_at != due:
            return
        if task.last_job_id:
            last = await session.get(AgentJob, task.last_job_id)
            if last and await _still_running(session, last):
                task.skipped_count += 1
                task.next_run_at = service.compute_next(task, after=now)
                await session.commit()
                return
        occurrence = uuid5(task.id, due.isoformat())
        task.next_run_at = service.compute_next(task, after=now)
        if await session.get(AgentJob, occurrence) is not None:
            await session.commit()
            return
        job = AgentJob(
            id=occurrence, operation_id=occurrence, user_id=task.user_id, kind=JOB_KIND,
            title=task.name, status="queued", notify_policy="silent",
            spec_json={"action_kind": ACTION, "action": task.action_json, "fire_at": _stamp(due),
                       "scheduled_task_id": str(task.id)},
            extra_metadata={"scheduled_task_id": str(task.id), "fire_at": _stamp(due)},
        )
        session.add(job)
        task.last_job_id = job.id
        task.last_run_at = now
        task.last_status = "queued"
        task.run_count += 1
        await session.commit()
    if service.job_manager is not None:
        service.job_manager.poke()


async def _still_running(session, job: AgentJob) -> bool:
    if job.status in _ACTIVE:
        return True
    outcome = await _crew_outcome(session, job)
    return outcome is not None and outcome["finished_at"] is None


async def validate_submission(store, session, routine: dict, room: dict, agent: dict, settings: dict,
                              *, submission: UUID, question: str) -> None:
    """Revalidate the occurrence and room roster before committing the read-only task."""
    task = await session.get(ScheduledTask, UUID(routine["id"]), with_for_update=True)
    if (task is None or task.user_id != store.user["user_id"] or not task.enabled
            or task.action_kind != ACTION or task.last_job_id != submission
            or task.action_json.get("revision") != routine["revision"]
            or task.action_json.get("request") != question or task.action_json.get("source") != routine["source"]
            or task.action_json.get("room_id") != str(room["id"])
            or task.action_json.get("bot_id") != str(agent["id"])):
        raise TaskConflict("Rotina pausada, removida ou alterada.")
    if task.action_json["requires_publication"] and str(agent["id"]) not in (settings.get(_ROSTER_KEY) or {}):
        raise TaskConflict("A publicação do bot foi revogada nesta sala.")


async def run_occurrence(db, job: AgentJob) -> dict:
    from core.crew import panel
    from core.crew.execution import ExecutionStore, configured_owner
    from core.notifications.device_control import DeviceOffline, DeviceTimeout, get_device_control_broadcaster
    from shared.ajustes import ajustes

    spec = job.spec_json
    routine_id = UUID(spec["scheduled_task_id"])
    action = spec["action"]
    room_id = UUID(action["room_id"])
    bot_id = UUID(action["bot_id"])
    cfg = ajustes().crew
    status, summary = "cancelled", "Rotina pausada, removida ou alterada."
    store = ExecutionStore(db, job.user_id)
    async with db.get_session() as session:
        queued = await _crew_outcome(session, job)
    task = await db.get_scheduled_task(routine_id)
    if queued:
        status, summary = "completed", "Disparo encaminhado para a sala da Oficina."
    elif job.user_id is None or not cfg.enabled or await configured_owner(db, cfg) != job.user_id:
        status, summary = "failed", "A Oficina está indisponível para esta conta."
    elif (task and task.user_id == job.user_id and task.enabled and task.action_kind == ACTION
          and task.action_json == action and task.last_job_id == job.id):
        room = await store.room(room_id)
        roster = await store.room_agents(room) if room else []
        agent = next((member for member in roster if member["id"] == bot_id), None)
        if agent is None or action["requires_publication"] and not agent["spec"].get("published_scope"):
            summary = "Bot ou sala indisponível. Confira os participantes e a publicação na Oficina."
        else:
            device = action["device"]
            connected = False
            if device and (agent["provider"] != "neo" or action["condition"] == "mac_online"):
                paired = await db.get_connected_device(device)
                connected = (paired is not None and paired.user_id == job.user_id
                             and get_device_control_broadcaster().is_connected(device))
            if action["condition"] == "mac_online" and not connected:
                summary = "Condição da rotina: o Mac pareado estava indisponível."
            elif agent["provider"] != "neo" and not connected:
                status, summary = "failed", "Mac pareado indisponível. Consulte o próximo disparo na Agenda."
            else:
                routine = {"id": str(routine_id), "source": action["source"], "revision": action["revision"]}
                agents = [] if agent["provider"] == "neo" else [agent["provider"]]
                try:
                    await panel.submit(store, room, cfg, device=device if agents else None, agents=agents,
                                       submission=job.id, question=action["request"], repo=None,
                                       chat=True, targets=[agent], routine=routine)
                except (DeviceOffline, DeviceTimeout):
                    status, summary = "failed", "Mac indisponível para conferir o perfil de leitura."
                except TaskConflict as exc:
                    summary = str(exc)
                except ValueError as exc:
                    status, summary = "failed", str(exc)
                else:
                    status, summary = "completed", "Disparo encaminhado para a sala da Oficina."
    await _settle_occurrence(db, job, routine_id, status)
    return {"status": status, "result_summary": summary, "notify_policy": "silent"}


async def _settle_occurrence(db, job: AgentJob, routine_id: UUID, status: str) -> None:
    async with db.get_session() as session:
        task = await session.get(ScheduledTask, routine_id, with_for_update=True)
        if (task is None or task.user_id != job.user_id or task.last_job_id != job.id or not task.enabled
                or task.action_json != job.spec_json["action"]):
            return
        if task.last_status == status:
            return
        task.last_status = status
        if status == "failed":
            task.consecutive_errors += 1
        elif status == "completed":
            task.consecutive_errors = 0
        if task.consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
            task.enabled = False
            task.next_run_at = None
            task.paused_reason = "pausada após falhas seguidas. Consulte o histórico."
        elif task.next_run_at is None:
            task.enabled = False
            task.paused_reason = "sem próximos disparos"
        await session.commit()
