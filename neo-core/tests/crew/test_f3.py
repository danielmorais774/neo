import json
from uuid import uuid4

import pytest

from core.crew.execution import reconcile_review
from core.crew.recipes import verdict

HEAD = "b" * 40


@pytest.mark.parametrize("raw", [
    "aprovado",
    f'`{{"verdict":"approve","head_sha":"{HEAD}","changes":[]}}`',
    f'{{"verdict":"changes_requested","verdict":"approve","head_sha":"{HEAD}","changes":[]}}',
    json.dumps({"verdict": "approve", "head_sha": "a" * 40, "changes": []}),
    json.dumps({"verdict": "approve", "head_sha": HEAD, "changes": ["Acrescente um teste"]}),
    json.dumps({"verdict": "changes_requested", "head_sha": HEAD, "changes": []}),
    json.dumps({"verdict": "changes_requested", "head_sha": HEAD, "changes": [" "]}),
    json.dumps({"verdict": "approve", "head_sha": HEAD, "changes": [], "merge": True}),
])
def test_review_requires_the_exact_schema_and_head(raw):
    assert verdict(raw, HEAD) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(("attempt", "review", "expected", "correct"), [
    (2, "changes_requested", "delivered", True),
    (4, "changes_requested", "delivered", True),
    (6, "changes_requested", "partial", False),
    (6, "approve", "delivered", False),
])
async def test_review_bounds_correction_rounds(attempt, review, expected, correct):
    assignment = uuid4()
    session = "ses_20261214_abcd"
    writer_session = "ses_20261214_aaaa"
    candidate = {"head_sha": HEAD, "zion_session_id": writer_session, "answer": "Adicionei a validação."}
    row = {
        "id": assignment, "attempt": attempt, "stop_requested": False, "zion_domain": "forno-azul",
        "payload": {"step": {"kind": "review", "candidate": candidate, "source": "writer"}},
        "approval": {"review_max_loops": 2},
    }

    class Zion:
        async def chamar(self, tool, args):
            assert tool == "record_get" and args["id"] == session
            return {"domain": "forno-azul", "agent": "codex", "agent_session_id": "acp",
                    "origin": f"crew:{assignment}", "status": "done", "reviews_session": writer_session}

    changes = ["Cubra o valor de fronteira."] if review == "changes_requested" else []
    proof = {"tree_stopped": True, "provider_session_id": "acp", "zion_session_id": session,
             "verdict_json": json.dumps({"verdict": review, "head_sha": HEAD, "changes": changes})}
    status, result, followup = await reconcile_review(Zion(), row, proof)
    assert status == expected
    assert result["answer"] == candidate["answer"]
    assert result["review"]["head_sha"] == HEAD
    if correct:
        assert followup["step"] == {"kind": "correct", "candidate": candidate, "changes": changes, "source": "writer"}
    else:
        assert followup is None
