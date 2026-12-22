from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from core.crew.requests import dispatch_quota, quota_info, sanitized_request, valid_answer
from core.crew.store import TaskConflict
from shared.ajustes import Crew


def test_quota_holds_until_the_last_window_above_threshold():
    now = datetime.now(timezone.utc)
    resets = now + timedelta(hours=1)
    later = now + timedelta(hours=2)
    last = now + timedelta(hours=3)
    meters = [
        {"used_pct": 99, "resets_at": resets.isoformat()},
        {"used_pct": 88, "resets_at": later.isoformat()},
        {"used_pct": 85, "resets_at": last.isoformat()},
    ]
    assert quota_info(meters, now, now, 85, 15) == {"used_pct": 99, "hold_until": last}
    assert quota_info(meters, now, later, 85, 15) == {"used_pct": 85, "hold_until": last}
    assert quota_info(meters, now, last, 85, 15) == {"used_pct": None, "hold_until": None}
    assert quota_info([{"used_pct": 95}], now, now + timedelta(minutes=16), 85, 15) == {
        "used_pct": None, "hold_until": None,
    }


def test_quota_without_reset_date_rechecks_only_after_the_sample_interval():
    cfg = Crew()
    now = datetime.now(timezone.utc)
    wait = {"rejected_at": now.isoformat(), "auto_resume": True}
    quota = dispatch_quota(cfg, None, None, now, wait)
    assert quota["hold_until"] is None
    assert quota["recheck_at"] == now + timedelta(minutes=cfg.quota_sample_ttl_min)
    assert quota["blocked"] and quota["can_retry"]
    assert not dispatch_quota(cfg, None, None, quota["recheck_at"], wait)["blocked"]
    assert dispatch_quota(cfg, None, None, quota["recheck_at"], {**wait, "auto_resume": False})["blocked"]


def test_request_fields_are_redacted_and_answers_are_indexed():
    now = datetime.now(timezone.utc)
    identifier = uuid4()
    raw = {"id": str(identifier), "kind": "question", "expires_at": now.timestamp(),
           "message": "Escolha.", "fields": [{"id": "0", "label": "Escolha",
           "choices": ["Primeira", "Segunda"], "multiple": False, "boolean": False}]}
    request_id, kind, message, fields, _ = sanitized_request(raw, 500)
    assert request_id == identifier and message == "Escolha."
    assert valid_answer(kind, fields, "allow", {"0": 1}) == {"0": 1}
    assert valid_answer(kind, fields, "deny", {"0": 0}) == {}
    for invalid in ({"0": True}, {"0": 2}, {"0": "Segunda"}, {"9": 0}):
        with pytest.raises(TaskConflict):
            valid_answer(kind, fields, "allow", invalid)


def test_question_preserves_display_metadata_and_validates_required_answers():
    raw = {
        "id": str(uuid4()), "kind": "question", "message": "Qual área?",
        "expires_at": datetime.now(timezone.utc).timestamp(),
        "fields": [
            {"id": "0", "label": "Área", "description": "Escolha uma área.", "choices": ["API", "Desktop"],
             "choice_descriptions": ["Autenticação e rotas.", None]},
            {"id": "1", "label": "Outra", "companion_of": "0"},
            {"id": "2", "label": "Incluir testes?", "boolean": True, "required": True},
        ],
    }
    _, kind, _, fields, _ = sanitized_request(raw, 500)
    assert fields[0]["description"] == "Escolha uma área."
    assert fields[0]["choice_descriptions"] == ["Autenticação e rotas.", None]
    assert fields[1]["companion_of"] == "0"
    assert valid_answer(kind, fields, "allow", {"0": 0, "2": False}) == {"0": 0, "2": False}
    assert valid_answer(kind, fields, "allow", {"1": "Documentação", "2": True}) == {"1": "Documentação", "2": True}
    assert valid_answer(kind, fields, "deny", {}) == {}
    with pytest.raises(TaskConflict, match="campos obrigatórios"):
        valid_answer(kind, fields, "allow", {"0": 0})


@pytest.mark.asyncio
async def test_known_quota_blocks_the_postgres_dispatch():
    import os

    from core.crew.execution import ExecutionStore, approval_hash
    from db.async_client import AsyncPostgresClient
    dsn = os.environ.get("CREW_F2_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F2_TEST_DSN com um Postgres descartável.")
    db = AsyncPostgresClient(dsn)
    cfg = Crew(enabled=True)
    store = ExecutionStore(db, uuid4())
    try:
        await store.sync_rooms([{"slug": "forno-azul", "name": "Forno Azul"}], {"forno-azul"})
        room, = await store.rooms()
        writer = next(row for row in await store.agents() if row["provider"] == "claude")
        proposal, _ = await store.propose(room, agent_id=writer["id"], submission_id=uuid4(),
                                          request="Corrigir entrega", max_tasks=cfg.auto_assign_max_per_root,
                                          trust="owner")
        task = await store.task(proposal["id"])
        now = datetime.now(timezone.utc)
        deadline = now + timedelta(hours=1)
        snapshot = {"repo": {"name": "forno-azul"}, "device_id": "test",
                    "approval": {"base_sha": "a" * 40, "profile": "b" * 64}}
        offer = await store.prepare_approval(task["id"], task["revision"], snapshot, deadline)
        assert offer["fingerprint"] == approval_hash(snapshot)
        await store.approve(task, snapshot, deadline)
        row, = await store.active()
        sample = {"epoch": now.timestamp(), "meters": [{"used_pct": 95, "resets_at": deadline.isoformat()}]}
        await store.observe_quota(row["account_id"], sample)
        assert not await store.claim(row, cfg)
        assert (await store.assignment(task["id"]))["status"] == "queued"
        sample["meters"][0]["used_pct"] = 40
        await store.observe_quota(row["account_id"], sample)
        assert await store.claim(row, cfg)
    finally:
        await db.dispose()
