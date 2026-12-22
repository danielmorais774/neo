"""Aprova, reserva, reconcilia e verifica as corridas da Oficina."""
import asyncio
import hashlib
import json
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from core.crew import activity, bot_skills, chat_session, rooms, threads
from core.crew.recipes import validate_steps, verdict
from core.crew.requests import LiveRequests, dispatch_quota, instant, measured_quota, quota_info
from core.crew.store import CrewStore, TaskConflict
from core.gateway.redact import redact_text
from core.notifications.device_control import DeviceOffline, DeviceTimeout, get_device_control_broadcaster
from core.zion.cliente import ClienteZion, ZionIndisponivel, ZionRecusou
from shared.ajustes import ajustes

logger = logging.getLogger(__name__)
PROTOCOL = 1
SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
HASH = re.compile(r"[0-9a-f]{64}")
SESSION = re.compile(r"ses_[0-9]{8}_[a-z0-9]{4,8}")
RESERVED = ("starting", "running", "asking", "unknown")
IN_PROGRESS = ("queued", *RESERVED)
FINAL = ("delivered", "partial", "failed", "cancelled")


def external_support(task: dict) -> bool:
    return (task.get("trust"), task.get("origin"), task.get("recipe")) == ("external", "support", "build_review")


def planner_build(row: dict) -> bool:
    return (row.get("recipe") == "planner_build" and row.get("trust") == "owner"
            and isinstance(row["payload"].get("planner"), dict))


def valid_external_checks(checks) -> bool:
    return (
        isinstance(checks, dict) and set(checks) == {"suite_sha", "count"}
        and isinstance(checks["suite_sha"], str) and HASH.fullmatch(checks["suite_sha"]) is not None
        and type(checks["count"]) is int and 1 <= checks["count"] <= 20
    )


async def configured_owner(db, cfg) -> UUID | None:
    from shared.config import get_settings

    settings = get_settings()
    username = settings.neo_crew_owner_username if settings.neo_environment == "development" else None
    username = username or cfg.owner_username
    if username:
        owner = await db.get_user_by_username(username)
        return owner.id if owner else None
    owners = await db.list_user_ids()
    return owners[0] if len(owners) == 1 else None


def approval_hash(data: dict) -> str:
    return hashlib.sha256(
        json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class HostRefused(TaskConflict):
    """O Mac respondeu e recusou o pedido. Diferente de timeout ou Mac desligado, o pedido foi processado."""


async def host_request(device: str, action: str, data: dict) -> dict:
    broadcaster = get_device_control_broadcaster()
    if action == "crew.panel.capabilities":
        answer = await broadcaster.request(device, action, data, timeout=ajustes().crew.panel_capabilities_timeout_s)
    elif action == "crew.plan.record":
        answer = await broadcaster.request(device, action, data, timeout=ajustes().crew_stage.planner_record_timeout_s)
    elif action.startswith("crew.workspace."):
        answer = await broadcaster.request(device, action, data, timeout=ajustes().crew_workspace.host_timeout_s)
    else:
        answer = await broadcaster.request(device, action, data)
    if not answer.get("ok") or not isinstance(answer.get("result"), dict):
        if action in ("crew.inspect", "crew.panel.inspect", "crew.panel.models", "crew.panel.capabilities",
                      "crew.workspace.register_repo", "crew.workspace.inspect_task",
                      "crew.workspace.folder", "crew.plan.record") and isinstance(answer.get("error"), str):
            raise HostRefused(redact_text(answer["error"])[:300])
        if action in ("crew.start", "crew.panel.start") and isinstance(answer.get("error"), str):
            raise HostRefused(f"O Mac recusou o início: {redact_text(answer['error'])[:240]}")
        raise HostRefused("O Mac recusou a operação da Oficina.")
    return answer["result"]


class ExecutionStore(CrewStore):
    async def task(self, task_id: UUID) -> dict | None:
        rows = await self._list("""
            SELECT t.id, t.room_id, t.root_id, root.status AS root_status, t.title, t.request, t.recipe, t.revision, t.status, t.trust,
                   t.zion_refs, t.origin, t.owner_agent_id, t.requested_repo, root.thread_id,
                   r.zion_domain, r.settings, a.provider, a.name AS agent_name, a.enabled
            FROM crew_task t JOIN crew_room r ON (r.user_id, r.id) = (t.user_id, t.room_id)
            JOIN crew_task root ON (root.user_id, root.id) = (t.user_id, t.root_id)
            JOIN crew_agent a ON (a.user_id, a.id) = (t.user_id, t.owner_agent_id)
            WHERE t.user_id = :user_id AND t.id = :id AND r.archived_at IS NULL
                AND NOT COALESCE(t.approval ? 'deleted_chat', false)
        """, id=task_id)
        return rows[0] if rows else None

    async def prepare_approval(self, task_id, revision, snapshot, deadline):
        offer = {"snapshot": snapshot, "fingerprint": approval_hash(snapshot), "deadline": deadline.isoformat()}
        async with self.db.get_session() as session:
            changed = await session.execute(text("""
                UPDATE crew_task SET approval = CAST(:offer AS jsonb)
                WHERE user_id = :user_id AND id = :id AND revision = :revision AND status = 'proposed'
            """), {**self.user, "id": task_id, "revision": revision, "offer": json.dumps(offer)})
            if not changed.rowcount:
                raise TaskConflict("A tarefa mudou ou já recebeu uma decisão.")
            await session.commit()
        return offer

    async def approval_offers(self, device_id):
        if not device_id:
            return []
        return await self._list("""
            SELECT id, title, revision, approval->>'deadline' AS deadline,
                   approval->>'fingerprint' AS fingerprint,
                   approval->'snapshot'->'approval'->>'base_sha' AS base_sha,
                   approval->'snapshot'->'repo'->>'name' AS repo,
                   approval->'snapshot'->'approval'->>'target' AS target,
                   COALESCE((approval->'snapshot'->>'delegation')::boolean, false) AS delegation
            FROM crew_task WHERE user_id = :user_id AND status = 'proposed'
                AND approval->'snapshot'->>'device_id' = :device
                AND CAST(approval->>'deadline' AS timestamptz) > now()
            ORDER BY created_at DESC LIMIT 50
        """, device=device_id)

    async def approve(self, task: dict, snapshot: dict, deadline: datetime) -> dict:
        external = external_support(task)
        if task["requested_repo"] is not None and snapshot["repo"]["name"] != task["requested_repo"]:
            raise TaskConflict("O repositório precisa corresponder ao pedido.")
        checks = snapshot["approval"].get("external_checks")
        if (external and (not valid_external_checks(checks) or task["zion_refs"]
                          or snapshot.get("delegation") or snapshot.get("resume") or snapshot.get("phase_target"))
                or not external and (task["trust"] != "owner" or checks is not None)):
            raise TaskConflict("O escopo de aprovação não corresponde à origem da tarefa.")
        params = {**self.user, "task_id": task["id"], "revision": task["revision"]}
        async with self.db.get_session() as session:
            updated = (await session.execute(text("""
                UPDATE crew_task
                SET status = 'queued', approved_at = now(), approval = CAST(:snapshot AS jsonb)
                WHERE user_id = :user_id AND id = :task_id AND revision = :revision
                    AND status = 'proposed' AND trust = :trust AND origin = :origin AND request = :request
                    AND requested_repo IS NOT DISTINCT FROM CAST(:requested_repo AS text)
                    AND recipe = :recipe AND zion_refs = CAST(:refs AS jsonb)
                    AND approval->>'fingerprint' = :fingerprint
                    AND CAST(approval->>'deadline' AS timestamptz) > now()
                RETURNING id, owner_agent_id
            """), {**params, "snapshot": json.dumps(snapshot), "request": task["request"],
                    "recipe": task["recipe"], "trust": task["trust"], "origin": task["origin"],
                    "requested_repo": task["requested_repo"],
                    "refs": json.dumps(task["zion_refs"]),
                    "fingerprint": approval_hash({k: v for k, v in snapshot.items() if k != "approved_by"})})).first()
            if updated is None:
                raise TaskConflict("A tarefa mudou ou já recebeu uma decisão.")
            target = snapshot.get("phase_target") or snapshot.get("resume")
            if target:
                await session.execute(text("""
                    SELECT id FROM crew_room WHERE user_id = :user_id AND id = :room FOR UPDATE
                """), {**self.user, "room": task["room_id"]})
                existing = (await session.execute(text("""
                    SELECT 1 FROM crew_task WHERE user_id = :user_id AND room_id = :room
                        AND id <> :task_id AND recipe = :recipe AND zion_refs = CAST(:refs AS jsonb)
                        AND status = ANY(CAST(:active AS text[])) LIMIT 1
                """), {**params, "room": task["room_id"], "recipe": task["recipe"],
                        "refs": json.dumps(task["zion_refs"]), "active": [*IN_PROGRESS]})).first()
                if existing:
                    raise TaskConflict("Já existe uma execução ativa para este alvo no Zion.")
            members = await self.members(session, task["room_id"])
            provider = snapshot.get("resume", {}).get("provider", "claude")
            writer = next((agent for agent in members if agent.id == updated.owner_agent_id
                           and agent.provider == provider), None)
            if writer is None:
                raise TaskConflict("O Claude não está habilitado na sala.")
            payload = {
                "protocol": PROTOCOL, "task_id": str(task["id"]), "revision": task["revision"],
                "repo": snapshot["repo"], "approval": snapshot["approval"],
                "request": task["request"], "zion_refs": task["zion_refs"],
                **({"request_timeout_s": snapshot["request_timeout_s"]} if "request_timeout_s" in snapshot else {}),
                **{key: snapshot[key] for key in ("phase_target", "resume", "delegation", "task_workspace", "room_domain")
                   if key in snapshot},
            }
            if task["recipe"] in ("build_review", "plan_phase"):
                reviewer = next((agent for agent in members if agent.provider == "codex"), None)
                if reviewer is None:
                    raise TaskConflict("O Codex não está habilitado na sala.")
                await self.account(session, reviewer.provider)
            assignment = await self.queue(session, writer, 1, payload, snapshot["device_id"], deadline)
            await session.commit()
        return {"id": assignment, "status": "queued"}

    async def account(self, session, provider):
        account = (await session.execute(text("""
            SELECT id FROM crew_account
            WHERE user_id = :user_id AND provider = :provider AND host = 'mac'
            ORDER BY label, id LIMIT 1
        """), {**self.user, "provider": provider})).scalar_one_or_none()
        if account is None:
            raise TaskConflict(f"A conta {provider} do Mac está indisponível.")
        return account

    async def queue(self, session, agent, attempt, payload, device_id, deadline, *, account_id=None):
        assignment = uuid4()
        payload = {**payload, "assignment_id": str(assignment), "attempt": attempt}
        if (composition := payload.get("task_workspace")) and not payload.get("planner"):
            from core.crew import planner_guard as guard

            child = UUID(payload["task_id"])
            grant = await guard.derive(
                session, {**self.user, "root": child},
                {"agreement": {}, "status": "queued", "agreement_version": payload["revision"],
                 "agreement_hash": approval_hash(composition)},
                action="escrever", target=payload["repo"]["name"], binding=f"workspace:{child}:{payload['revision']}:{attempt}",
                scope={"task_workspace": composition, "child_id": str(child), "attempt": attempt,
                       "base_sha": payload["approval"]["base_sha"]},
                origin="dono", ttl_min=ajustes().crew_stage.autorizacao_prazo_min,
            )
            deadline = min(deadline, grant["expires_at"])
            payload["workspace_grant"] = {"id": str(grant["id"]), "child": str(child), "attempt": attempt,
                                          "expires_at": deadline.isoformat(), "task_workspace": composition}
        await session.execute(text("""
            INSERT INTO crew_assignment (id, user_id, task_id, agent_id, account_id, attempt, repo,
                                         status, revision, device_id, payload, deadline, base_sha)
            VALUES (:id, :user_id, :task, :agent, :account, :attempt, :name,
                    'queued', :revision, :device_id, CAST(:payload AS jsonb), :deadline, :base)
        """), {**self.user, "id": assignment, "task": UUID(payload["task_id"]), "agent": agent.id,
               "account": account_id or await self.account(session, agent.provider), "attempt": attempt,
               "revision": payload["revision"], "device_id": device_id, "deadline": deadline,
               "name": (payload["repo"] or {}).get("name"), "base": payload["approval"]["base_sha"],
               "payload": json.dumps(payload)})
        return assignment

    async def active(self) -> list[dict]:
        return await self._list("""
            SELECT a.*, t.room_id, t.recipe, t.approval, t.trust, t.origin, t.owner_agent_id, r.zion_domain FROM crew_assignment a
            JOIN crew_task t ON (t.user_id, t.id) = (a.user_id, a.task_id)
            JOIN crew_room r ON (r.user_id, r.id) = (t.user_id, t.room_id)
            WHERE a.user_id = :user_id AND a.status = ANY(CAST(:statuses AS text[]))
            ORDER BY a.deadline, t.created_at, a.id LIMIT 64
        """, statuses=list(IN_PROGRESS))

    async def assignment(self, task_id: UUID, *, internal: bool = False) -> dict | None:
        rows = await self._list("""
            SELECT id, status, attempt, device_id, revision, last_seq, stop_requested, result, worktree, branch,
                   provider_session_id, zion_session_id, base_sha, head_sha,
                   (payload->'task_workspace') - 'device_id' AS workspace
            FROM crew_assignment WHERE user_id = :user_id AND task_id = :id
                AND revision = (SELECT revision FROM crew_task WHERE user_id = :user_id AND id = :id)
            ORDER BY revision DESC, attempt DESC LIMIT 1
        """, id=task_id)
        if not rows:
            return None
        data = rows[0]
        if not internal:
            data.pop("device_id")
            async with self.db.get_session() as session:
                data["activity"] = await activity.runs(session, self.user, task_id, revision=data["revision"])
            data["events"] = [
                {"seq": event["seq"], "type": event["type"], "attempt": run["attempt"]}
                for run in data["activity"] for event in run["events"]
            ]
        return data

    async def reopen_workspace(self, task_id: UUID, revision: int) -> int:
        async with self.db.get_session() as session:
            await self.lock_task(session, task_id)
            changed = (await session.execute(text("""
                UPDATE crew_task t SET revision = revision + 1, status = 'proposed',
                    approval = NULL, approved_at = NULL, finished_at = NULL
                WHERE user_id = :user_id AND id = :id AND revision = :revision AND status = 'failed'
                    AND recipe IN ('solo', 'build_review') AND id = root_id
                    AND EXISTS (
                        SELECT 1 FROM crew_assignment a
                        WHERE a.user_id = t.user_id AND a.task_id = t.id AND a.revision = t.revision
                            AND a.result->'workspace_stale' = 'true'::jsonb AND a.started_at IS NULL
                    )
                RETURNING revision
            """), {**self.user, "id": task_id, "revision": revision})).scalar_one_or_none()
            if changed is None:
                raise TaskConflict("A tarefa já mudou ou o escopo não está desatualizado.")
            await session.commit()
            return changed

    async def stop_delegates(self, session, task_id, assignment_id=None):
        await session.execute(text("""
            UPDATE crew_assignment a SET stop_requested = true, mcp_token_hash = NULL
            FROM crew_task t
            WHERE a.user_id = :user_id AND (a.user_id, a.task_id) = (t.user_id, t.id)
                AND (t.root_id = :task OR t.parent_id = :task)
                AND t.delegated_by IS NOT NULL
                AND (CAST(:assignment AS uuid) IS NULL OR t.delegated_by = :assignment)
                AND a.status = ANY(CAST(:statuses AS text[]))
        """), {**self.user, "task": task_id, "assignment": assignment_id, "statuses": list(IN_PROGRESS)})

    async def root_id(self, session, task_id):
        return (await session.execute(text("""
            SELECT root_id FROM crew_task WHERE user_id = :user_id AND id = :task
        """), {**self.user, "task": task_id})).scalar_one_or_none()

    async def request_stop(self, task_id: UUID, revision: int) -> bool:
        async with self.db.get_session() as session:
            root = await self.root_id(session, task_id)
            if root is None:
                return False
            status = await self.lock_task(session, root)
            if task_id == root and status == "proposed":
                cancelled = await session.execute(text("""
                    UPDATE crew_task SET status = 'cancelled', finished_at = now()
                    WHERE user_id = :user_id AND id = :id AND revision = :rev AND status = 'proposed'
                """), {**self.user, "id": task_id, "rev": revision})
                await session.commit()
                return bool(cancelled.rowcount)
            stop = await session.execute(text("""
                UPDATE crew_assignment SET stop_requested = true, mcp_token_hash = NULL
                WHERE user_id = :user_id AND task_id = :id AND revision = :rev
                    AND status = ANY(CAST(:statuses AS text[]))
            """), {**self.user, "id": task_id, "rev": revision, "statuses": list(IN_PROGRESS)})
            if stop.rowcount:
                await self.stop_delegates(session, task_id)
            await session.commit()
            return bool(stop.rowcount)

    async def lock_task(self, session, task_id):
        return (await session.execute(text("""
            SELECT status FROM crew_task WHERE user_id = :user_id AND id = :task FOR UPDATE
        """), {**self.user, "task": task_id})).scalar_one_or_none()

    async def record_merge(self, task_id: UUID, revision: int, receipt: dict) -> None:
        async with self.db.get_session() as session:
            status = await self.lock_task(session, task_id)
            if status == "merged":
                return
            if status != "delivered":
                raise TaskConflict("A revisão já não permite integrar o branch.")
            params = {**self.user, "id": task_id, "revision": revision, "receipt": json.dumps(receipt)}
            await session.execute(text("""
                UPDATE crew_task SET status = 'merged'
                WHERE user_id = :user_id AND id = :id AND revision = :revision
            """), params)
            await session.execute(text("""
                UPDATE crew_assignment SET status = 'merged', result = result || CAST(:receipt AS jsonb)
                WHERE user_id = :user_id AND id = (
                    SELECT id FROM crew_assignment WHERE user_id = :user_id AND task_id = :id
                        AND revision = :revision ORDER BY attempt DESC LIMIT 1
                )
            """), params)
            await session.commit()

    async def record_workspace_merge(self, task_id, run, receipt, changed):
        async with self.db.get_session() as session:
            await self.lock_task(session, task_id)
            params = {**self.user, "id": run["id"], "task": task_id, "revision": run["revision"]}
            row = (await session.execute(text("""
                SELECT status, result FROM crew_assignment WHERE user_id = :user_id
                    AND id = :id AND task_id = :task AND revision = :revision FOR UPDATE
            """), params)).mappings().one()
            if row["status"] not in ("delivered", "merged"):
                raise TaskConflict("A entrega mudou durante a integração.")
            old = (row["result"] or {}).get("integration") or {}
            integrated = {**old.get("integrated", {}), **receipt["integrated"]}
            errors = {key: reason for key, reason in receipt["errors"].items() if key not in integrated}
            state = "integrated" if set(integrated) == changed else "partial" if integrated else "pending"
            result = {"state": state, "integrated": integrated, "errors": errors}
            await session.execute(text("""
                UPDATE crew_assignment SET result = result || CAST(:result AS jsonb),
                    status = CASE WHEN :done THEN 'merged' ELSE status END
                WHERE user_id = :user_id AND id = :id
            """), {**params, "result": json.dumps({"integration": result}), "done": state == "integrated"})
            if state == "integrated":
                await session.execute(text("""
                    UPDATE crew_task SET status = 'merged'
                    WHERE user_id = :user_id AND id = :task AND revision = :revision AND status = 'delivered'
                """), params)
            await session.commit()
            return result

    async def claim(self, row: dict, cfg, *, token_hash: str | None = None) -> dict | None:
        params = {**self.user, "id": row["id"], "room": row["room_id"], "account": row["account_id"],
                  "reserved": list(RESERVED), "token_hash": token_hash}
        async with self.db.get_session() as session:
            planner = row["payload"].get("planner") if planner_build(row) else None
            step = row["payload"].get("step", {}).get("kind")
            if planner and step in (None, "correct"):
                target = (row["payload"].get("task_workspace") or {}).get("edit", {}).get("resource_id") or row["payload"]["repo"]["path"]
                await session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:path, 0))"),
                                      {"path": f"crew-planner-write:{target}"})
                other = (await session.execute(text("""
                    SELECT 1 FROM crew_assignment
                    WHERE COALESCE(payload#>>'{task_workspace,edit,resource_id}', payload->'repo'->>'path') = :path AND payload ? 'planner'
                        AND status = ANY(CAST(:reserved AS text[]))
                        AND COALESCE(payload->'step'->>'kind', 'build') IN ('build', 'correct')
                    LIMIT 1
                """), {**params, "path": target})).first()
                if other:
                    return None
            if composition := row["payload"].get("task_workspace"):
                from core.crew import bot_access, planner_guard as guard, workspace

                payload = row["payload"]
                plain = payload.get("workspace_grant")
                grant_id = plain["id"] if plain else payload["planner"]["grant"]
                try:
                    lease = await guard.check(session, self.user, UUID(grant_id))
                except guard.Negada as exc:
                    raise TaskConflict(str(exc)) from exc
                expected_root = plain["child"] if plain else payload["planner"]["root"]
                if (lease["action"] != "escrever" or lease["target"] != payload["repo"]["name"]
                        or str(lease["root_id"]) != expected_root
                        or lease["scope"].get("task_workspace") != composition
                        or lease["scope"].get("child_id") != payload["task_id"]
                        or lease["scope"].get("attempt") != row["attempt"]
                        or lease["scope"].get("base_sha") != row["base_sha"]):
                    raise TaskConflict("A autorização não corresponde à composição da tarefa.")
                room = await self.room(row["room_id"], session=session)
                roster = await self.room_agents(room, session=session) if room else []
                agent = next((bot for bot in roster if bot["id"] == row["agent_id"]), None)
                edit, reads = composition["edit"], composition["read"]
                links = await workspace.room_links(self, row["room_id"], session=session)
                requested = workspace.task_selection(links, UUID(edit["resource_id"]),
                                                     [UUID(item["resource_id"]) for item in reads], row["device_id"],
                                                     workspace.selection_ids(composition, "edit_more"))
                if planner and composition.get("edit_more"):
                    ids = {item["resource_id"] for item in workspace.edits(composition)}
                    names = {link["name"] for link in links if str(link["resource_id"]) in ids}
                    if names != set(lease["scope"].get("destinos", [])):
                        raise TaskConflict("Os destinos de edição mudaram após a aprovação.")
                if (not room or room["settings"].get("read_only") or not agent or not agent["enabled"]
                        or agent["spec"].get("published_scope")
                        or not bot_access.BotAccess.from_spec(agent["spec"]).allow_repo
                        or (step in (None, "correct") and agent["spec"].get("permission_profile") != "writer")
                        or not workspace.same_task_selection(requested, composition)):
                    raise TaskConflict("O Workspace ou as permissões do bot mudaram. Revise o escopo.")
            account = (await session.execute(text("""
                SELECT quota, checked_at FROM crew_account
                WHERE user_id = :user_id AND id = :account FOR NO KEY UPDATE
            """), params)).one()
            now = datetime.now(timezone.utc)
            quota = quota_info(account.quota, account.checked_at, now, cfg.quota_hold_pct,
                               cfg.quota_sample_ttl_min)
            if quota["hold_until"] and step != "verify":
                if step == "panel_answer":
                    await session.execute(text("""
                        UPDATE crew_assignment a SET deadline = :deadline
                        FROM crew_task t JOIN crew_task root ON (root.user_id, root.id) = (t.user_id, t.root_id)
                        WHERE a.user_id = :user_id AND a.id = :id AND a.status = 'queued' AND NOT a.stop_requested
                            AND (t.user_id, t.id, t.revision) = (a.user_id, a.task_id, a.revision)
                            AND a.deadline < :deadline AND root.recipe = 'panel' AND root.approval ? 'chat'
                            AND NOT (root.approval ? 'relay_flow') AND root.origin <> 'agenda'
                    """), {**params, "deadline": quota["hold_until"] + timedelta(hours=cfg.mac_offline_wait_h)})
                    await session.commit()
                return None
            await session.execute(text("""
                SELECT id FROM crew_room WHERE user_id = :user_id AND id = :room FOR UPDATE
            """), params)
            if planner and (correction := planner.get("correction")):
                from core.crew import coordinator_work

                role = correction["roles"]["reviewer" if step == "review" else "writer"]
                room = await self.room(row["room_id"], session=session)
                roster = await self.room_agents(room, session=session) if room else []
                eligible = coordinator_work.participantes(roster, read_only=not room or room["settings"].get("read_only"))
                if (not role or role["id"] != str(row["agent_id"])
                        or not coordinator_work.elegivel(eligible.get(role["id"]), role, writer=step != "review")):
                    raise TaskConflict("O perfil de execução mudou após a autorização da tentativa.")
            turn = await chat_session.turn(session, self.user, row["task_id"]) if step == "panel_answer" else None
            capable = chat_session.capable(turn)
            thread = await threads.lock(session, self.user, row["room_id"], turn["thread_id"]) if capable else None
            if capable and await chat_session.waiting(session, self.user, turn, row["id"], RESERVED):
                return None
            counts = (await session.execute(text("""
                SELECT count(*) FILTER (WHERE a.account_id = :account AND NOT (
                           :chat AND COALESCE(a.payload->'step' ? 'conversation_session', false)
                       )) AS accounts,
                       count(*) FILTER (WHERE a.account_id = :account AND
                           a.payload->'step' ? 'conversation_session') AS chats,
                       count(*) FILTER (WHERE t.room_id = :room AND NOT (
                           :aside AND a.payload->'step'->'conversation_session'->>'mode' IS DISTINCT FROM 'aside'
                       )) AS rooms
                FROM crew_assignment a JOIN crew_task t ON (t.user_id, t.id) = (a.user_id, a.task_id)
                WHERE a.user_id = :user_id AND a.status = ANY(CAST(:reserved AS text[]))
            """), {**params, "chat": capable, "aside": capable and turn["aside_of"] is not None})).one()
            if (counts.accounts >= cfg.max_running_per_account or counts.rooms >= cfg.active_per_room
                    or (capable and counts.chats >= cfg.chat_parallel_per_account)):
                return None
            if await self.lock_task(session, await self.root_id(session, row["task_id"])) is None:
                return None
            payload = row["payload"]
            if step == "panel_answer":
                # Use the choice saved under the same lock as the reservation.
                payload = (await session.execute(text("""
                    SELECT payload FROM crew_assignment WHERE user_id = :user_id AND id = :id FOR UPDATE
                """), params)).scalar_one()
                wait = payload.get("quota_wait")
                if wait and dispatch_quota(cfg, account.quota, account.checked_at, now, wait)["blocked"]:
                    return None
            changed = await session.execute(text("""
                UPDATE crew_assignment a SET status = 'starting', started_at = now(), mcp_token_hash = :token_hash
                FROM crew_task t JOIN crew_task root ON (root.user_id, root.id) = (t.user_id, t.root_id)
                WHERE a.user_id = :user_id AND a.id = :id AND a.status = 'queued'
                    AND NOT a.stop_requested AND a.deadline > now()
                    AND (t.user_id, t.id, t.revision, t.status) =
                        (a.user_id, a.task_id, a.revision, 'queued')
                    AND (root.recipe <> 'planejador' OR (
                        root.status IN ('proposed', 'running') AND (
                            (t.recipe = 'panel_answer' AND a.payload->'step'->>'kind' = 'panel_answer')
                            OR (t.recipe = 'planner_build' AND EXISTS (
                                SELECT 1 FROM crew_planner_grant g
                                JOIN crew_stage s ON (s.user_id, s.root_id) = (g.user_id, g.root_id)
                                JOIN LATERAL (
                                    SELECT graph_revision, agreement FROM crew_planner_agreement
                                    WHERE user_id = g.user_id AND root_id = g.root_id
                                    ORDER BY version DESC LIMIT 1
                                ) v ON true
                                WHERE g.user_id = a.user_id AND g.root_id = root.id
                                    AND g.id::text = a.payload->'planner'->>'grant'
                                    AND g.agreement_hash = a.payload->'planner'->>'agreement_hash'
                                    AND g.action = 'escrever' AND g.status = 'ativa' AND g.expires_at > now()
                                    AND g.target = a.repo AND g.scope->>'child_id' = t.id::text
                                    AND g.scope->>'attempt' = a.attempt::text
                                    AND g.scope->>'base_sha' = a.base_sha
                                    AND g.scope->>'step' = COALESCE(a.payload->'step'->>'kind', 'build')
                                    AND g.scope->>'plan_hash' = s.revision_hash
                                    AND s.revision_hash = a.payload->'planner'->>'plan_hash'
                                    AND v.graph_revision::text = a.payload->'planner'->>'graph_revision'
                                    AND (NOT (a.payload->'planner' ? 'correction') OR (
                                        g.scope->>'agent_id' = a.agent_id::text
                                        AND g.scope->'correction' = a.payload->'planner'->'correction'
                                        AND v.agreement->'correcao' = g.scope->'correction'
                                    ))
                                    AND v.agreement->'autorizacoes' @> jsonb_build_array(
                                        jsonb_build_array('escrever', g.target, 'pedido'))
                            ))
                        )
                        -- P6: a autorização derivada do despacho é conferida de novo na reserva.
                        AND NOT EXISTS (
                            SELECT 1 FROM crew_planner_grant g
                            WHERE g.user_id = a.user_id AND g.root_id = root.id
                                AND g.scope->>'child_id' = t.id::text AND t.recipe = 'panel_answer'
                                AND (g.status <> 'ativa' OR g.expires_at <= now())
                        )
                    ))
            """), params)
            if not changed.rowcount:
                return None
            documents = []
            if step == "panel_answer" and payload["step"].get("load_catalog_skills") is True:
                documents = await bot_skills.documents(session, self.user, row["agent_id"])
                ceiling = payload["step"].get("catalog_skill_max_bytes", bot_skills.LEGACY_HOST_SKILL_BYTES)
                if any(len(skill["body"].encode()) > ceiling for skill in documents):
                    raise ValueError("Atualize o Neo Desktop para carregar as skills maiores deste bot.")
            if capable:
                skill_revision = approval_hash({"skills": documents}) if documents else None
                payload = await chat_session.prepare(
                    self, session, {**row, "payload": payload}, turn, thread, cfg, skill_revision=skill_revision,
                )
                await session.execute(text("""
                    UPDATE crew_assignment SET payload = CAST(:payload AS jsonb)
                    WHERE user_id = :user_id AND id = :id
                """), {**params, "payload": json.dumps(payload)})
            await session.commit()
            if step == "panel_answer" and "load_catalog_skills" in payload["step"]:
                dispatch = {key: value for key, value in payload["step"].items()
                            if key not in ("load_catalog_skills", "catalog_skill_max_bytes")}
                if documents:
                    dispatch["catalog_skills"] = documents
                payload = {**payload, "step": dispatch}
            return payload

    async def observe_quota(self, account_id, raw, *, measure_parity=False):
        sample = measured_quota(raw)
        if sample is None:
            return
        observed, meters = sample
        async with self.db.get_session() as session:
            await session.execute(text("""
                UPDATE crew_account SET quota = CAST(:meters AS jsonb), checked_at = :observed
                WHERE user_id = :user_id AND id = :account
                    AND (checked_at IS NULL OR checked_at <= :observed)
            """), {**self.user, "meters": json.dumps(meters), "observed": observed, "account": account_id})
            if measure_parity:
                await session.execute(text("""
                    INSERT INTO crew_quota_hour (user_id, account_id, hour, peak_pct, observed_at)
                    VALUES (:user_id, :account, :hour, :peak, :observed)
                    ON CONFLICT (user_id, account_id, hour) DO UPDATE
                    SET peak_pct = GREATEST(crew_quota_hour.peak_pct, excluded.peak_pct),
                        observed_at = GREATEST(crew_quota_hour.observed_at, excluded.observed_at)
                    WHERE excluded.peak_pct > crew_quota_hour.peak_pct
                        OR excluded.observed_at > crew_quota_hour.observed_at
                """), {**self.user, "account": account_id, "observed": observed,
                       "hour": observed.replace(minute=0, second=0, microsecond=0),
                       "peak": max(meter["used_pct"] for meter in meters)})
            await session.commit()

    async def update(self, row: dict, status: str, *, events: list | None = None,
                     result: dict | None = None, before_stop: bool = False, followup: dict | None = None,
                     close_mcp: bool = False, quota_retry: dict | None = None) -> bool:
        events = events or []
        if any(event.get("seq") != row["last_seq"] + i or event.get("kind") not in {
            "accepted", "running", "candidate", "partial", "failed", "cancelled", "unknown",
            "answer", "tool_call", "tool_edit", "tool_read", "tested", "reviewed", "resumed", "consulted", "panel_answered",
            "lost",
        } for i, event in enumerate(events, 1)):
            raise TaskConflict("Sequência incompleta no diário do Mac.")
        params = {**self.user, "id": row["id"], "previous": row["status"], "status": status,
                  "old_seq": row["last_seq"], "last_seq": row["last_seq"] + len(events),
                  "result": json.dumps(result), "terminal": status in FINAL, "before_stop": before_stop,
                  "close_mcp": close_mcp or status in FINAL}
        async with self.db.get_session() as session:
            turn = None
            if params["terminal"] and row.get("recipe") == "panel_answer":
                turn = await chat_session.turn(session, self.user, row["task_id"])
                if turn is not None:
                    await threads.lock(session, self.user, row["room_id"], turn["thread_id"])
            await self.lock_task(session, await self.root_id(session, row["task_id"]))
            # Only chat turns may be replayed automatically. Planner dispatches and
            # consultations with their own deadline keep the provider failure.
            if quota_retry and (turn is None or turn["approval"].get("relay_flow") or turn["origin"] == "agenda"):
                quota_retry = None
            agent = None
            if followup:
                try:
                    agent = await self.next_agent(session, row)
                    await self.account(session, agent.provider)
                except (TaskConflict, ValueError) as exc:
                    followup = None
                    status = "partial"
                    result = {"reason": str(exc)}
                    params.update(status=status, result=json.dumps(result), terminal=True)
            task = (await session.execute(text("""
                UPDATE crew_assignment
                SET status = :status, last_seq = :last_seq,
                    result = COALESCE(NULLIF(CAST(:result AS jsonb), 'null'), result),
                    ended_at = CASE WHEN :terminal THEN now() ELSE ended_at END,
                    mcp_token_hash = CASE WHEN :close_mcp THEN NULL ELSE mcp_token_hash END
                WHERE user_id = :user_id AND id = :id AND last_seq = :old_seq AND status = :previous
                    AND (NOT :before_stop OR NOT stop_requested)
                RETURNING task_id, revision, payload
            """), params)).first()
            if task is None:
                return False
            if followup:
                await self.queue(session, agent, row["attempt"] + 1, followup,
                                 row["device_id"], row["deadline"])
            if quota_retry:
                wait = quota_retry["wait"]
                payload = {**task.payload, "quota_wait": wait}
                delivery = payload.pop("chat_delivery", None)
                if delivery:
                    payload["request"] = delivery.get("original_request", turn["request"])
                payload["step"] = {key: value for key, value in payload["step"].items()
                                   if key != "conversation_session"}
                await self.queue(session, SimpleNamespace(id=row["agent_id"]), row["attempt"] + 1,
                                 payload, row["device_id"], quota_retry["deadline"], account_id=row["account_id"])
            if params["terminal"]:
                await chat_session.complete(session, self.user, row, turn, task.payload,
                                            "quota_exhausted" if quota_retry else status, result)
                await self.stop_delegates(session, row["task_id"], row["id"])
                if planner_build(row):
                    from core.crew import planner_guard

                    await planner_guard.close(
                        session, self.user, UUID(row["payload"]["planner"]["grant"]),
                        "usada" if status == "delivered" else "revogada", f"A tentativa terminou ({status}).")
                elif lease := row["payload"].get("workspace_grant"):
                    from core.crew import planner_guard as guard

                    await guard.close(session, self.user, UUID(lease["id"]),
                                      "usada" if status == "delivered" or followup else "revogada",
                                      f"A tentativa terminou ({status}).")
            if (result and status == "delivered" and row.get("recipe") not in ("consultation", "panel_answer")
                    and "worktree" in result):
                await session.execute(text("""
                    UPDATE crew_assignment SET worktree = :worktree, branch = :branch, head_sha = :head,
                        provider_session_id = :provider, zion_session_id = :zion
                    WHERE user_id = :user_id AND id = :id
                """), {**params, "worktree": result["worktree"], "branch": result["branch"],
                       "head": result["head_sha"], "provider": result["provider_session_id"],
                       "zion": result["zion_session_id"]})
            if events:
                await session.execute(text("""
                    INSERT INTO crew_event (user_id, assignment_id, seq, type, payload, at)
                    VALUES (:user_id, :id, :seq, :kind, CAST(:payload AS jsonb), COALESCE(:at, now()))
                    ON CONFLICT DO NOTHING
                """), [
                    {**self.user, "id": row["id"], "seq": event["seq"], "kind": event["kind"],
                     "payload": json.dumps(activity.event_payload(event)), "at": instant(event.get("at"))}
                    for event in events
                ])
            await session.execute(text("""
                UPDATE crew_task SET status = :display,
                    finished_at = CASE WHEN :terminal AND :display <> 'queued' THEN now() ELSE finished_at END
                WHERE user_id = :user_id AND id = :task AND revision = :revision
            """), {**params, "display": "queued" if followup or quota_retry else status,
                   "task": task.task_id, "revision": task.revision})
            await session.commit()
            return True

    async def next_agent(self, session, row: dict):
        members = await self.members(session, row["room_id"])
        writer = next((agent for agent in members if agent.id == row["owner_agent_id"]
                       and agent.provider == "claude"), None)
        reviewer = next((agent for agent in members if agent.provider == "codex"), None)
        if writer is None or reviewer is None:
            raise TaskConflict("Claude e Codex precisam continuar habilitados na sala.")
        depth = row["attempt"] + (2 if row["attempt"] % 2 == 0 else 1)
        steps = [writer, reviewer] * (depth // 2)
        validate_steps([agent.id for agent in steps], {agent.id for agent in members},
                       row["trust"], row["approval"]["max_tasks"], allow_external=external_support(row))
        return steps[row["attempt"]]


async def verified_candidate(zion: ClienteZion, row: dict, proof: dict) -> bool:
    zion_session = proof.get("zion_session_id")
    head = proof.get("head_sha")
    provider = proof.get("provider_session_id")
    from core.crew import workspace

    composition = row.get("payload", {}).get("task_workspace") or {}
    coordinated = bool(composition.get("edit_more"))
    branch_prefix = "oficina" if composition else "crew"
    if not (
        isinstance(head, str) and SHA.fullmatch(head)
        and (workspace.valid_deliveries(composition, proof) if coordinated else head != row["base_sha"])
        and isinstance(provider, str) and provider
        and proof.get("base_sha") == row["base_sha"]
        and proof.get("branch") == f"{branch_prefix}/{row['task_id']}"
        and isinstance(proof.get("worktree"), str)
        and proof.get("tree_stopped") is True and proof.get("git_diff_check") is True
    ):
        return False
    if planner_build(row) and (correction := row["payload"]["planner"].get("correction")):
        return bool(correction["tests_optional"] or valid_external_checks(row["payload"]["approval"].get("external_checks")))
    if external_support(row) or planner_build(row):
        return (valid_external_checks((row["payload"].get("approval") or {}).get("external_checks"))
                and zion_session is None and proof.get("checkpoint_at") is None)
    if row.get("trust", "owner") != "owner" or not isinstance(zion_session, str) or not SESSION.fullmatch(zion_session):
        return False
    record = await zion.chamar("record_get", {"id": zion_session, "checkpoints": 1})
    if not isinstance(record, dict) or any(record.get(key) != value for key, value in {
        "domain": row["zion_domain"], "agent": "claude_code", "agent_session_id": provider,
        "origin": f"crew:{row['task_id']}",
    }.items()) or record.get("status") not in ("done", "paused"):
        return False
    checkpoints = record.get("checkpoints") or []
    latest = checkpoints[-1] if isinstance(checkpoints, list) and checkpoints else {}
    if not isinstance(latest, dict) or any(
        not isinstance(latest.get(key), list)
        or not any(isinstance(item, str) and item.strip() for item in latest[key])
        for key in ("done", "verify")
    ):
        return False
    if latest.get("type") != "semantic" or latest.get("at") != proof.get("checkpoint_at"):
        return False
    try:
        at = datetime.fromisoformat(latest["at"])
        # Zion's clock is recorded to seconds.
        return at >= row["started_at"].replace(microsecond=0)
    except (KeyError, TypeError, ValueError):
        return False


async def reconcile(store: ExecutionStore, row: dict, zion: ClienteZion, cfg) -> None:
    cursor = {"protocol": PROTOCOL, "assignment_id": str(row["id"]), "after": row["last_seq"]}
    try:
        state = await host_request(row["device_id"], "crew.stop" if row["stop_requested"] else "crew.status", cursor)
    except (DeviceOffline, DeviceTimeout, TaskConflict):
        if row["status"] != "unknown":
            await store.update(row, "unknown", result={"reason": "Aguardando confirmação do Mac."})
        return
    status = state.get("status")
    if status == "missing":
        if row["stop_requested"]:
            # O Mac confere o diário sob o mesmo lock do início: sem diário, nada roda nesta tentativa nem vai
            # rodar. Sem isso, um início recusado pelo Mac deixava cancelamento e revogação esperando para sempre.
            await store.update(row, "cancelled", result={
                "reason": "Parada confirmada: o Mac não tem diário desta tentativa, então nada roda nela."})
            return
        if (row.get("result") or {}).get("inicio_recusado"):
            # O Mac recusou o início e confirma que não há diário: a tentativa nunca começou.
            await store.update(row, "failed", result=row["result"])
            return
        if row["status"] != "unknown":
            await store.update(row, "unknown", result={"reason": "O diário desta corrida não está disponível no Mac."})
        return
    events = state.get("events")
    if not isinstance(events, list) or any(not isinstance(event, dict) for event in events):
        raise TaskConflict("Diário do Mac inválido.")
    if state.get("last_seq") != row["last_seq"] + len(events):
        raise TaskConflict("Diário do Mac com lacuna de sequência.")
    await store.observe_quota(row["account_id"], state.get("quota"),
                             measure_parity=cfg.parity_metrics_enabled)
    request = await LiveRequests(store).sync(row, state.get("request") if status == "running" else None,
                                             cfg.event_text_max_chars, cfg.request_timeout_min)
    if request and request["status"] in ("answered", "expired"):
        try:
            await host_request(row["device_id"], "crew.reply", {
                "protocol": PROTOCOL, "assignment_id": str(row["id"]), "request_id": str(request["id"]),
                "decision": request["answer"] or {"decision": "deny", "values": {}},
            })
        except (DeviceOffline, DeviceTimeout, TaskConflict):
            # A mesma decisão pode ser reenviada. O Mac registra uma única resposta por pedido.
            pass
    raw = state.get("result")
    details = raw if isinstance(raw, dict) else {}
    followup = None
    quota_retry = None
    wire = row["payload"].get("step", {}).get("conversation_session", {})
    if status == "lost" and wire.get("mode") == "resume":
        status, details = "partial", {"reason": "A sessão do bot não pôde ser retomada."}
    elif status == "panel_answered":
        from core.crew.panel import verify_answer

        status, details = await verify_answer(zion, row, details)
    elif status == "tested" and planner_build(row):
        status, details = reconcile_planner_tests(row, details)
    elif status == "reviewed":
        status, details, followup = await reconcile_review(zion, row, details)
    elif status == "consulted":
        status, details = await reconcile_consultation(store, zion, row, details)
    elif status == "resumed":
        status, details = await reconcile_resume(zion, row, details)
    elif status == "candidate":
        proof = {key: details.get(key) for key in (
            "worktree", "branch", "base_sha", "head_sha", "provider_session_id", "zion_session_id",
            "checkpoint_at", "tree_stopped", "git_diff_check",
        )}
        if (row["payload"].get("task_workspace") or {}).get("edit_more"):
            proof["deliveries"] = details.get("deliveries")
        if planner_build(row) and (correction := row["payload"]["planner"].get("correction")):
            proof.update(_optional_checkpoint(details, correction["roles"]["writer"]))
        verified = False
        try:
            verified = await verified_candidate(zion, row, proof)
        except (ZionIndisponivel, ZionRecusou):
            pass
        if row["stop_requested"]:
            status, details = "partial", {
                **(proof if verified and planner_build(row) else {}),
                "reason": "O Mac criou um commit antes de confirmar a parada."}
        elif verified:
            status, details = "delivered", proof
            if isinstance(raw, dict) and isinstance(raw.get("answer"), str) and raw["answer"].strip():
                proof["answer"] = redact_text(raw["answer"].strip())[:cfg.event_text_max_chars]
            if row["recipe"] in ("build_review", "plan_phase"):
                followup = {**row["payload"], "step": {"kind": "review", "candidate": proof,
                                                      "source": str(row["id"])}}
        elif not external_support(row) and not planner_build(row) and datetime.now(timezone.utc) < row["deadline"]:
            status, details = "running", {"reason": "Aguardando a confirmação do checkpoint pelo Zion."}
        else:
            reason = ("O Mac não comprovou a entrega do chamado."
                      if external_support(row) else "O checkpoint do Zion não foi confirmado no prazo.")
            status, details = "partial", {"reason": reason}
    elif status in ("accepted", "running"):
        status, details = ("starting" if status == "accepted" else "running"), {}
        if request:
            status = "asking"
    elif status == "partial" and details.get("quota_exhausted") is True and (
        row["payload"].get("step", {}).get("kind") == "panel_answer"
        and row["payload"]["step"].get("provider") == "codex"
    ):
        if row["stop_requested"]:
            status, details = "cancelled", {}
        else:
            now = datetime.now(timezone.utc)
            reset = instant(details.get("quota_resets_at"))
            if not reset or reset <= now:
                sample = measured_quota(state.get("quota"))
                reset = max((date for meter in (sample[1] if sample else [])
                             if meter["used_pct"] == 100
                             and (date := instant(meter["resets_at"])) and date > now), default=None)
            previous = row["payload"].get("quota_wait", {})
            wait = {"kind": "exhausted", "rejected_at": now.isoformat(), "used_pct": 100,
                    "resets_at": reset.isoformat() if reset else None,
                    "auto_resume": previous.get("auto_resume", False)}
            deadline = row["deadline"]
            if reset or not previous.get("rejected_at"):
                deadline = max(deadline, (reset or now) + timedelta(hours=cfg.mac_offline_wait_h))
            quota_retry = {"wait": wait, "deadline": deadline}
            details = {"reason": "O Codex informou que a cota de uso acabou."}
    elif status in ("failed", "partial", "cancelled", "unknown"):
        reason = details.get("reason")
        auth_required = status == "partial" and details.get("failure_kind") == "authentication_required"
        details = {"reason": reason[:300]} if isinstance(reason, str) else {}
        if auth_required:
            details["failure_kind"] = "authentication_required"
        if status == "unknown" and row["payload"].get("step", {}).get("kind") == "panel_answer":
            # O diário do Mac encerrou esta leitura sem resposta. Um novo
            # despacho é seguro para leitura e precisa poder reservar a conta.
            status = "partial"
    else:
        raise TaskConflict("Estado do Mac desconhecido.")
    if events or status != row["status"]:
        await store.update(row, status, events=events, result=details, followup=followup,
                           before_stop=status == "delivered" or quota_retry is not None, quota_retry=quota_retry,
                           close_mcp=state["status"] in ("candidate", "consulted", "reviewed", "resumed"))


async def reconcile_consultation(store, zion, row, details):
    if row["stop_requested"]:
        return "cancelled", {}
    provider = details.get("provider_session_id")
    session = details.get("zion_session_id")
    if (row["recipe"] != "consultation" or details.get("tree_stopped") is not True
            or not isinstance(provider, str) or not provider
            or not isinstance(session, str) or not SESSION.fullmatch(session)):
        return "partial", {"reason": "O Mac não confirmou a conclusão da consulta."}
    try:
        record = await zion.chamar("record_get", {"id": session, "checkpoints": 1})
    except (ZionIndisponivel, ZionRecusou):
        if datetime.now(timezone.utc) < row["deadline"]:
            return "running", {"reason": "Aguardando a confirmação da consulta pelo Zion."}
        return "partial", {"reason": "O Zion não confirmou a consulta no prazo."}
    if not isinstance(record, dict) or any(record.get(key) != value for key, value in {
        "domain": row["zion_domain"], "agent": "codex", "agent_session_id": provider,
        "origin": f"crew:{row['id']}", "status": "done",
    }.items()):
        return "partial", {"reason": "O Zion não confirmou o vínculo da consulta."}
    replies = await store._list("""
        SELECT delegation_reply FROM crew_task WHERE user_id = :user_id AND id = :task
    """, task=row["task_id"])
    if not replies or not replies[0]["delegation_reply"]:
        return "partial", {"reason": "O revisor encerrou sem publicar uma resposta."}
    return "delivered", {"zion_session_id": session, "provider_session_id": provider,
                         "base_sha": row["base_sha"], "reply": replies[0]["delegation_reply"]}


def reconcile_planner_tests(row: dict, details: dict) -> tuple[str, dict]:
    if row["stop_requested"]:
        return "cancelled", {}
    step = row["payload"].get("step", {})
    suite = row["payload"]["approval"].get("external_checks")
    composition = row["payload"].get("task_workspace") or {}
    if step.get("kind") == "verify" and composition.get("edit_more") and (
            details.get("deliveries") != step["candidate"].get("deliveries")
            or details.get("references") != composition["read"]):
        return "partial", {"reason": "Os testes não correspondem à composição entregue."}
    if (step.get("kind") == "verify" and valid_external_checks(suite)
            and details.get("head_sha") == step["candidate"]["head_sha"]
            and details.get("source") == step["source"] and details.get("suite_sha") == suite["suite_sha"]
            and details.get("tree_stopped") is True):
        commands = details.get("commands")
        if (type(details.get("passed")) is int and details["passed"] == suite["count"]
                and isinstance(commands, list) and len(commands) == suite["count"]
                and all(isinstance(command, str) and command.startswith("exit 0: ") for command in commands)):
            return "delivered", {**details, "commands": [redact_text(command) for command in commands]}
        failed, code, command = (details.get(key) for key in ("failed_command", "exit_code", "command"))
        if (type(failed) is int and 1 <= failed <= suite["count"] and type(code) is int
                and 1 <= code <= 255 and isinstance(command, str) and 0 < len(command) <= 950):
            receipt = {key: details[key] for key in (
                "head_sha", "source", "suite_sha", "tree_stopped", "deliveries", "references",
            ) if key in details}
            receipt.update(failed_command=failed, exit_code=code, command=redact_text(command))
            if isinstance(details.get("stderr"), str):
                receipt["stderr"] = redact_text(details["stderr"])[:800]
            if details.get("failure_kind") == "toolchain_unavailable":
                receipt["diagnostic"] = ("O executor de testes não conseguiu abrir as ferramentas de desenvolvimento do Mac. "
                                         "Instale as Command Line Tools ou use um interpretador compatível na suíte e revise o objetivo.")
            return "delivered", receipt
    return "partial", {"reason": "O Mac não confirmou o resultado dos testes neste commit."}


async def reconcile_review(zion, row: dict, details: dict) -> tuple[str, dict, dict | None]:
    step = (row["payload"] or {}).get("step", {})
    candidate = step.get("candidate", {})
    head = candidate.get("head_sha")
    if row["stop_requested"]:
        return "cancelled", {}, None
    if not head or step.get("kind") != "review":
        raise TaskConflict("Revisão sem entrega vinculada.")
    autonomous = planner_build(row)
    review = verdict(details.get("verdict_json"), head,
                     criteria=row["payload"]["planner"]["criteria"] if autonomous else None)
    session = details.get("zion_session_id")
    provider_session = details.get("provider_session_id")
    if (review is None or details.get("tree_stopped") is not True
            or not isinstance(provider_session, str) or not provider_session):
        return "partial", {"reason": "O veredito do Codex não confirmou o SHA e o formato exigidos."}, None
    external = external_support(row)
    correction = row["payload"]["planner"].get("correction") if autonomous else None
    if correction:
        if not correction["review"] or correction["roles"]["reviewer"] is None:
            return "partial", {"reason": "A revisão não faz parte do acordo."}, None
        checkpoint = _optional_checkpoint(details, correction["roles"]["reviewer"])
        session = checkpoint["zion_session_id"]
    elif external or autonomous:
        checks = (row["payload"].get("approval") or {}).get("external_checks")
        if not valid_external_checks(checks) or session is not None or candidate.get("zion_session_id") is not None:
            return "partial", {"reason": "O Mac não confirmou a revisão do chamado sem Zion."}, None
    else:
        if row.get("trust", "owner") != "owner" or not isinstance(session, str) or not SESSION.fullmatch(session):
            return "partial", {"reason": "O Codex não confirmou a sessão no Zion."}, None
        try:
            record = await zion.chamar("record_get", {"id": session, "checkpoints": 1})
        except (ZionIndisponivel, ZionRecusou):
            if datetime.now(timezone.utc) < row["deadline"]:
                return "running", {"reason": "Aguardando a confirmação da revisão pelo Zion."}, None
            return "partial", {"reason": "O Zion não confirmou a revisão no prazo."}, None
        if not isinstance(record, dict) or any(record.get(key) != value for key, value in {
            "domain": row["zion_domain"], "agent": "codex", "agent_session_id": provider_session,
            "origin": f"crew:{row['id']}", "status": "done",
            "reviews_session": candidate.get("zion_session_id"),
        }.items()):
            return "partial", {"reason": "A revisão não corresponde à sessão vinculada no Zion."}, None
    result = {**candidate, "review": {**review, "zion_session_id": session},
              "source_assignment": step["source"]}
    if correction:
        result["review"].update(checkpoint)
    composition = row["payload"].get("task_workspace") or {}
    if composition.get("edit_more"):
        from core.crew import workspace

        receipt = details.get("composition_test")
        if not workspace.tested_composition(composition, candidate, receipt):
            return "partial", {"reason": "Os testes da composição não correspondem aos commits revisados."}, None
        result["composition_test"] = {
            key: receipt[key] for key in ("suite_sha", "passed", "deliveries", "references")
        }
    if autonomous:
        return "delivered", result, None
    if review["verdict"] == "approve":
        if external:
            evidence = details.get("external_evidence")
            if (not isinstance(evidence, dict) or type(evidence.get("passed")) is not int
                    or evidence != {"suite_sha": checks["suite_sha"], "passed": checks["count"], "head_sha": head}):
                return "partial", {"reason": "O Mac não confirmou os testes configurados no SHA revisado."}, None
            result["external_evidence"] = evidence
        if row["payload"].get("phase_target"):
            return await reconcile_phase(zion, row, result)
        return "delivered", result, None
    if row["attempt"] // 2 > row["approval"]["review_max_loops"]:
        return "partial", {**result, "reason": "O limite de rodadas de ajustes foi atingido."}, None
    followup = {**row["payload"], "step": {"kind": "correct", "candidate": candidate,
                                         "changes": review["changes"], "source": step["source"]}}
    return "delivered", result, followup


def _optional_checkpoint(details, role):
    session, timestamp = details.get("zion_session_id"), details.get("checkpoint_at")
    if not role.get("zion") or not isinstance(session, str) or not SESSION.fullmatch(session):
        return {"zion_session_id": None, "checkpoint_at": None}
    try:
        at = datetime.fromisoformat(timestamp)
        timestamp = timestamp if at.tzinfo is not None else None
    except (ValueError, TypeError):
        timestamp = None
    return {"zion_session_id": session, "checkpoint_at": timestamp}


async def reconcile_phase(zion, row, result):
    target = row["payload"]["phase_target"]
    try:
        receipt = await host_request(row["device_id"], "crew.implement", {"assignment_id": str(row["id"])})
        if receipt.get("reason"):
            return "partial", {**result, "reason": receipt["reason"]}, None
        phase = await rooms.phase_record(zion, row["zion_domain"], target["plan"], target["phase"])
        expected = {
            "commit": result["head_sha"], "task": target["task"], "verify": receipt.get("verify"),
            "writer_session": result["zion_session_id"], "review_session": result["review"]["zion_session_id"],
        }
        evidence = phase.get("evidence")
        if (phase["status"] == "implemented" and isinstance(evidence, dict)
                and isinstance(expected["verify"], list) and expected["verify"]
                and all(evidence.get(key) == value for key, value in expected.items())):
            return "delivered", {**result, "phase": target, "verify": expected["verify"]}, None
    except (DeviceOffline, DeviceTimeout, TaskConflict, ValueError, ZionIndisponivel, ZionRecusou):
        pass
    reason = "Aguardando confirmação da fase e das evidências no Zion."
    if datetime.now(timezone.utc) < row["deadline"]:
        return "running", {"reason": reason}, None
    return "partial", {**result, "reason": "O Zion não confirmou a atualização da fase no prazo."}, None


async def reconcile_resume(zion, row, details):
    target = row["payload"]["resume"]
    if row["stop_requested"]:
        return "partial", {"reason": "A parada foi pedida antes da confirmação da retomada."}
    try:
        record = await zion.chamar("record_get", {"id": target["session"], "checkpoints": 1})
        latest = (record.get("checkpoints") or [{}])[-1]
        agent = {"claude": "claude_code", "codex": "codex"}[target["provider"]]
        if (details.get("tree_stopped") is True and details.get("zion_session_id") == target["session"]
                and record.get("domain") == row["zion_domain"] and record.get("agent") == agent
                and record.get("agent_session_id") == details.get("provider_session_id")
                and record.get("status") in ("paused", "done") and latest.get("type") == "semantic"
                and latest.get("at") == details.get("checkpoint_at")
                and latest.get("done") and latest.get("verify")):
            return "delivered", {
                **details, "answer": redact_text(str(details.get("answer") or ""))[:1000],
            }
    except (ZionIndisponivel, ZionRecusou):
        if datetime.now(timezone.utc) < row["deadline"]:
            return "running", {"reason": "Aguardando o novo checkpoint da sessão no Zion."}
    return "partial", {"reason": "O Zion não confirmou o novo checkpoint da sessão retomada."}


async def cycle(store: ExecutionStore, cfg, zion: ClienteZion, *, file_store=None, datasets_enabled=False) -> None:
    devices = get_device_control_broadcaster()
    for row in await store.active():
        try:
            if row["status"] != "queued":
                await reconcile(store, row, zion, cfg)
                continue
            if row["stop_requested"]:
                await store.update(row, "cancelled")
                continue
            if row["deadline"] <= datetime.now(timezone.utc):
                reason = ("O prazo para retomar o pedido após a pausa por cota terminou."
                          if row["payload"].get("quota_wait") else "O Mac não recebeu o despacho no prazo.")
                await store.update(row, "failed", result={"reason": reason})
                continue
            if not cfg.enabled or not devices.is_connected(row["device_id"]):
                continue
            payload = row["payload"]
            step = payload.get("step", {}).get("kind")
            composition = payload.get("task_workspace")
            if composition and step is None:
                from core.crew import coordinator_work, workspace

                try:
                    selection = workspace.unpin_task(composition)
                    if not composition.get("edit_more"):
                        selection["read"] = []
                    options = {"planner": bool(payload.get("planner")), "review": bool(payload["approval"].get("reviewer"))}
                    if correction := (payload.get("planner") or {}).get("correction"):
                        options = coordinator_work.inspect_options({"correcao": correction})
                    current = await host_request(row["device_id"], "crew.workspace.inspect_task", {
                        "selection": selection, **options,
                    })
                    preview = workspace.confirmed_task(current, selection)
                    if not workspace.current_edit_scope(preview, composition):
                        await store.update(row, "failed", result={
                            "reason": "Base desatualizada. Revise o escopo antes de despachar.",
                            "workspace_stale": True,
                        })
                        continue
                except (DeviceOffline, DeviceTimeout):
                    continue
                except TaskConflict as exc:
                    await store.update(row, "failed", result={"reason": str(exc)})
                    continue
            consultation = step == "consultation"
            if consultation and not cfg.delegation_enabled:
                await store.update(row, "cancelled")
                continue
            token = None
            if (payload["approval"].get("live_folders") or cfg.delegation_enabled and (
                consultation or (payload.get("delegation") and step != "review")
            )):
                token = secrets.token_urlsafe(32)
            token_hash = hashlib.sha256(token.encode()).hexdigest() if token else None
            try:
                claimed = await store.claim(row, cfg, token_hash=token_hash)
            except (LookupError, ValueError) as exc:
                await store.update(row, "failed", result={"reason": str(exc)})
                continue
            if claimed is None:
                continue
            row = {**row, "status": "starting", "payload": claimed}
            payload = {key: value for key, value in claimed.items()
                       if key not in ("chat_delivery", "quota_wait", "details_prompt")}
            if token:
                payload["crew_token"] = token
            if composition := payload["approval"].get("workspace"):
                from core.crew import bot_access, workspace

                room = await store.room(row["room_id"])
                roster = await store.room_agents(room) if room else []
                bot = next((item for item in roster if item["id"] == row["agent_id"]), None)
                refs = [{key: item[key] for key in ("resource_id", "alias")} for item in composition["resources"]]
                try:
                    current = await workspace.read_selection(store, row["room_id"], [UUID(item["resource_id"]) for item in refs])
                    if (not room or room["settings"].get("read_only") or bot is None
                            or not bot["enabled"] or bot["spec"].get("published_scope")
                            or not bot_access.BotAccess.from_spec(bot["spec"]).allow_repo or current != refs):
                        raise TaskConflict("O Workspace ou as permissões do bot mudaram após o envio.")
                except TaskConflict as exc:
                    await store.update(row, "failed", result={"reason": str(exc)})
                    continue
            if step == "panel_answer" and payload["step"].get("access_context"):
                from core.crew import bot_access

                dispatch_step = dict(payload["step"])
                scope = dispatch_step.pop("access_context")
                try:
                    access = await bot_access.context_for_turn(
                        store, row["room_id"], scope, dispatch_step.get("domain"),
                        file_store=file_store, datasets_enabled=datasets_enabled,
                    )
                    if (payload.get("repo") or payload["approval"].get("workspace")) and not access.allow_repo:
                        raise bot_access.BotAccessError("O bot não tem acesso ao repositório selecionado.")
                except bot_access.BotAccessError as exc:
                    await store.update(row, "failed", result={"reason": str(exc)})
                    continue
                if dispatch_step.get("domain") and not access.allow_zion:
                    dispatch_step["zion_read"] = False
                payload = {**payload, "step": dispatch_step}
                if dispatch_step.get("conversation_session", {}).get("mode") != "resume":
                    payload["request"] = bot_access.append_context(
                        payload["request"], access, max_bytes=cfg.chat_packet_max_bytes,
                    )
            try:
                action = "crew.panel.start" if step == "panel_answer" else "crew.start"
                await host_request(row["device_id"], action, payload)
            except HostRefused as exc:
                # O Mac respondeu e recusou: se o diário confirmar que não existe, a tentativa falhou de vez.
                await store.update(row, "unknown", result={"reason": str(exc), "inicio_recusado": True})
            except (DeviceOffline, DeviceTimeout, TaskConflict):
                # O ACK só confirma recebimento. Consultar o diário antes de decidir.
                await store.update(row, "unknown")
        except TaskConflict as exc:
            logger.warning("Oficina: %s (%s)", exc, row["id"])

    await chat_session.cleanup(store, cfg, host_request, devices)


async def loop(db, *, file_store=None, datasets_enabled=False) -> None:
    while True:
        cfg = ajustes()
        try:
            owner = await configured_owner(db, cfg.crew)
            if owner:
                await cycle(
                    ExecutionStore(db, owner), cfg.crew,
                    ClienteZion(cfg.zion.url, timeout_s=cfg.zion.timeout_s),
                    file_store=file_store, datasets_enabled=datasets_enabled,
                )
        except ProgrammingError as exc:
            if getattr(exc.orig, "sqlstate", None) not in {"42P01", "42703"}:
                logger.exception("Falha ao reconciliar a Oficina")
        except Exception:
            logger.exception("Falha ao reconciliar a Oficina")
        await asyncio.sleep(cfg.crew.poll_interval_s)
