import json
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import DateTime, MetaData
from sqlalchemy.types import NullType

from core.authority import TurnAuthority, bind_authority, reset_authority
from core.crew import legacy
from core.crew.execution import ExecutionStore, reconcile_review, verified_candidate
from core.crew.parity import report
from db.async_client import AsyncPostgresClient
from db.models.agent_job import AgentJob
from shared.ajustes import Crew, Zion


@pytest.mark.asyncio
async def test_external_delivery_uses_host_review_and_exact_test_evidence():
    class UnavailableZion:
        async def chamar(self, *args):
            pytest.fail("Uma tarefa externa abriu o Zion")

    base, head = "a" * 40, "b" * 40
    checks = {"suite_sha": "c" * 64, "count": 2}
    task = uuid4()
    candidate = {"worktree": "/tmp/fixture", "branch": f"crew/{task}", "base_sha": base, "head_sha": head,
                 "tree_stopped": True, "git_diff_check": True, "provider_session_id": str(uuid4()),
                 "zion_session_id": None, "checkpoint_at": None}
    row = {"id": uuid4(), "task_id": task, "trust": "external", "origin": "support", "recipe": "build_review",
           "base_sha": base, "stop_requested": False, "payload": {"approval": {"external_checks": checks}}}
    zion = UnavailableZion()
    assert await verified_candidate(zion, row, candidate)
    assert not await verified_candidate(zion, {**row, "origin": "desktop"}, candidate)
    assert not await verified_candidate(zion, {**row, "trust": "owner"}, candidate)
    assert not await verified_candidate(zion, row, {**candidate, "tree_stopped": False})
    row["payload"]["step"] = {"kind": "review", "candidate": candidate, "source": str(uuid4())}

    details = {"tree_stopped": True, "provider_session_id": str(uuid4()), "zion_session_id": None,
               "verdict_json": json.dumps({"verdict": "approve", "head_sha": head, "changes": []})}
    assert (await reconcile_review(zion, row, details))[0] == "partial"
    details["external_evidence"] = {"suite_sha": checks["suite_sha"], "passed": 1, "head_sha": head}
    assert (await reconcile_review(zion, row, details))[0] == "partial"
    details["external_evidence"]["passed"] = 2
    details["external_evidence"]["head_sha"] = base
    assert (await reconcile_review(zion, row, details))[0] == "partial"
    details["external_evidence"]["head_sha"] = head
    assert (await reconcile_review(zion, row, details))[0] == "delivered"


@pytest.mark.asyncio
async def test_pilot_proposes_once_for_the_registered_repo_and_measures(monkeypatch):
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com a migration da F8 em PostgreSQL descartável.")
    db = AsyncPostgresClient(dsn)
    user = uuid4()
    cfg = SimpleNamespace(crew=Crew(enabled=True, claude_task_pilot_enabled=True), zion=Zion())
    store = ExecutionStore(db, user)
    domain = {"slug": "demo", "name": "Demo", "repos": [{"name": "code", "path": "/Users/owner/dev/code"}]}
    turn = uuid4()
    token = bind_authority(TurnAuthority(user_id=user))

    async def owner(*_):
        return user

    async def catalog(*_):
        return [domain]

    monkeypatch.setattr(legacy, "configured_owner", owner)
    monkeypatch.setattr(legacy.rooms, "domains", catalog)
    try:
        # The lightweight lab has the crew migrations and may lack the legacy table.
        fixture = AgentJob.__table__.to_metadata(MetaData())
        for column in fixture.columns:
            if isinstance(column.type, NullType):
                column.type = DateTime()
        async with db.engine.begin() as conn:
            await conn.run_sync(fixture.create, checkfirst=True)
        await store.sync_rooms([domain], {"demo"})
        args = {"pasta": "~/dev/code", "objetivo": "Corrigir bug"}
        cfg.crew = cfg.crew.model_copy(update={"claude_task_pilot_domains": ["other"]})
        assert await legacy.propose_task(db, cfg, user, turn, "call", args) is None
        cfg.crew = cfg.crew.model_copy(update={"claude_task_pilot_domains": ["demo"]})
        assert await legacy.propose_task(db, cfg, user, turn, "call", {**args, "then": "outro"}) is None
        assert await legacy.propose_task(db, cfg, user, turn, "call", {**args, "pasta": "/outside"}) is None
        first = await legacy.propose_task(db, cfg, user, turn, "call", args)
        retry = await legacy.propose_task(db, cfg, user, turn, "different-retry-id", args)
        assert first["ok"] and retry["reused"]
        assert first["crew_task_id"] == retry["crew_task_id"]
        assert first["status"] == "proposed" and not await store.active()
        room, = await store.rooms()
        proposal, = await store.tasks(room["id"])
        assert proposal["requested_repo"] == "code"
        refusal = await legacy.propose_continuation(
            db, cfg, user, turn, "continue", {"job_id": str(proposal["id"]), "mensagem": "Ajuste"},
        )
        assert refusal["ok"] is False
        noisy = bind_authority(TurnAuthority(user_id=user, tainted=True))
        try:
            assert not (await legacy.propose_task(db, cfg, user, uuid4(), "call", args))["ok"]
        finally:
            reset_authority(noisy)
        assert await store.request_stop(proposal["id"], proposal["revision"])
        assert not await store.request_stop(proposal["id"], proposal["revision"])

        account = next(item for item in await store.accounts() if item["provider"] == "claude")
        start = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        for pct in (65, 90, 12):
            await store.observe_quota(account["id"], {"epoch": start.timestamp(), "meters": [{"used_pct": pct}]},
                                      measure_parity=True)
        measured = await report(db, user, start, start + timedelta(hours=1))
        assert measured["runs"][0]["cancelled"] == 1
        assert measured["accounts"][0]["hours_observed"] == 1
        assert measured["accounts"][0]["peak_pct"] == 90
        assert measured["accounts"][1]["peak_pct"] is None
        assert measured["legacy_jobs"] == []
    finally:
        reset_authority(token)
        await db.dispose()


@pytest.mark.asyncio
async def test_completed_pilot_requests_resume_in_the_same_repository(monkeypatch):
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com a migration da F8 em PostgreSQL descartável.")
    db = AsyncPostgresClient(dsn)
    user = uuid4()
    store = ExecutionStore(db, user)
    cfg = SimpleNamespace(crew=Crew(enabled=True), zion=Zion())
    token = bind_authority(TurnAuthority(user_id=user))

    async def owner(*_):
        return user

    async def resumable(client, domain, session, *, require_host):
        assert domain == "demo" and session == "ses_20261214_pilot" and require_host
        return {"id": session, "provider": "claude", "task": None}

    monkeypatch.setattr(legacy, "configured_owner", owner)
    monkeypatch.setattr(legacy.rooms, "resumable", resumable)
    try:
        await store.sync_rooms([{"slug": "demo", "name": "Demo"}], {"demo"})
        room, = await store.rooms()
        claude = next(agent for agent in await store.agents() if agent["provider"] == "claude")
        task, _ = await store.propose(
            room, agent_id=claude["id"], submission_id=uuid4(), request="Primeira etapa",
            trust="owner", max_tasks=8, requested_repo="pinned", origin="claude_task",
        )
        root = await store.task(task["id"])
        expires = datetime.now(timezone.utc) + timedelta(minutes=15)
        snapshot = {"repo": {"name": "pinned"}, "device_id": "mac", "approval": {"base_sha": "a" * 40}}
        await store.prepare_approval(task["id"], task["revision"], snapshot, expires)
        await store.approve(root, snapshot, expires)
        row, = await store.active()
        assert await store.claim(row, cfg.crew)
        provider_session = str(uuid4())
        assert await store.update({**row, "status": "starting"}, "delivered", result={
            "worktree": "/tmp/fixture", "branch": "crew/demo", "head_sha": "b" * 40,
            "provider_session_id": provider_session, "zion_session_id": "ses_20261214_pilot",
        })
        for origin, args in [
            ("claude_reply", {"job_id": str(task["id"]), "mensagem": "Ajuste"}),
            ("claude_enviar", {"sessao": provider_session, "pedido": "Continue"}),
        ]:
            new = await legacy.propose_continuation(
                db, cfg, user, uuid4(), "call", args, via_session=origin == "claude_enviar",
            )
            assert new["ok"] and new["status"] == "proposed"
            proposed = await store.task(UUID(new["crew_task_id"]))
            assert proposed["recipe"] == "resume" and proposed["origin"] == origin
            assert proposed["requested_repo"] == "pinned"
            assert proposed["zion_refs"] == ["ses_20261214_pilot"]
        assert not await store.active()
    finally:
        reset_authority(token)
        await db.dispose()
