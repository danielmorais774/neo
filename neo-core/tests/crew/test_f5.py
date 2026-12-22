import pytest
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from core.crew import rooms
from core.crew import execution
from core.notifications.device_control import DeviceTimeout


@pytest.mark.asyncio
async def test_phase_requires_a_single_matching_task_across_all_pages():
    class Zion:
        async def chamar(self, name, args):
            if name == "memory_search":
                return ({"results": [{"id": "tsk_1", "domain": "demo"}],
                         "omitted": {"results": {"count": 1}}}
                        if args["offset"] == 0 else
                        {"results": [{"id": "tsk_2", "domain": "demo"}]})
            if args["id"] == "pln_1":
                return {"kind": "plan", "domain": "demo", "phases": [
                    {"key": "F2", "title": "Implementar", "status": "pending"}]}
            return {"id": args["id"], "domain": "demo", "plan": "pln_1",
                    "phase": "F2" if args["id"] == "tsk_2" else "F1",
                    "lease": {"session": "ses_holder", "until": "2099-01-01T00:00:00Z"}}

    result = await rooms.phase(Zion(), "demo", "pln_1", "f2")
    assert result["task"]["id"] == "tsk_2"
    assert result["task"]["lease"]["session"] == "ses_holder"


@pytest.mark.asyncio
async def test_resumable_checks_domain_provider_and_original_session():
    class Zion:
        async def chamar(self, name, args):
            return {"kind": "session", "domain": "demo", "status": "paused", "agent": "codex",
                    "agent_session_id": "original", "task": "tsk_1"}

    result = await rooms.resumable(Zion(), "demo", "ses_1")
    assert result == {"id": "ses_1", "provider": "codex", "task": "tsk_1", "plan": None, "phase": None}
    with pytest.raises(ValueError):
        await rooms.resumable(Zion(), "other", "ses_1")


@pytest.mark.asyncio
async def test_phase_reconfirms_evidence_after_a_lost_host_ack(monkeypatch):
    target = {"plan": "pln_1", "phase": "F2", "task": "tsk_1"}
    row = {"payload": {"phase_target": target}, "id": uuid4(), "zion_domain": "demo", "device_id": "mac",
           "deadline": datetime.now(timezone.utc) + timedelta(seconds=10)}
    result = {"head_sha": "b" * 40, "zion_session_id": "ses_writer",
              "review": {"zion_session_id": "ses_reviewer"}}
    verify = ["exit 0: /usr/bin/grep -F esperado README.md"]
    expected = {"commit": result["head_sha"], "task": target["task"], "verify": verify,
                "writer_session": "ses_writer", "review_session": "ses_reviewer"}
    calls = []

    async def host(device, action, args):
        calls.append((device, action, args))
        if len(calls) == 1:
            raise DeviceTimeout("ACK perdido")
        return {"verify": verify}

    class Zion:
        evidence = expected

        async def chamar(self, tool, args):
            return {"kind": "plan", "domain": "demo", "phases": [
                {"key": "F2", "status": "implemented", "evidence": self.evidence}
            ]}

    monkeypatch.setattr(execution, "host_request", host)
    zion = Zion()
    assert (await execution.reconcile_phase(zion, row, result))[::2] == ("running", None)
    assert (await execution.reconcile_phase(zion, row, result))[::2] == ("delivered", None)
    assert calls == [("mac", "crew.implement", {"assignment_id": str(row["id"])})] * 2
    zion.evidence = {**expected, "commit": "a" * 40}
    row["deadline"] = datetime.now(timezone.utc)
    assert (await execution.reconcile_phase(zion, row, result))[::2] == ("partial", None)
