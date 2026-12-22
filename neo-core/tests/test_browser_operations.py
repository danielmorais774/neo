"""Regression of 052d3052: paraphrasing must not submit a second browser job."""
import asyncio
from uuid import uuid4
from unittest.mock import AsyncMock

import pytest

from core.jobs.executor import JobToolExecutor
from core.jobs.operations import OperationManager
from db.models.agent_job import AgentJob
from shared import ToolCall


class DB:
    def __init__(self):
        self.jobs = {}

    async def get_agent_job_by_operation(self, operation_id):
        return self.jobs.get(operation_id)

    async def create_agent_job(self, job):
        return self.jobs.setdefault(job.operation_id, job)


@pytest.fixture
def setup(monkeypatch):
    from shared.config import get_settings

    monkeypatch.setattr(get_settings(), "browser_agent_enabled", True)
    db, manager = DB(), type("JM", (), {"poke": lambda self: None})()
    uid, sid, turn = uuid4(), uuid4(), uuid4()

    def executor(*, turn_id=turn, slot="main"):
        ex = JobToolExecutor(db=db, job_manager=manager, user_id=uid, session_id=sid,
                             operation_turn_id=turn_id, operation_slot=slot)
        # These are validation/lookup helpers, not enqueue or deduplication.
        ex._sem_login_escrito = AsyncMock(side_effect=lambda args, _: args)
        ex._recusar_dado_literal = lambda *args: None
        ex._sessao_do_navegador = AsyncMock(return_value=("user-default", None, None))
        ex._rotulos_do_cofre = AsyncMock(side_effect=lambda labels: (labels, None))
        return ex
    return db, executor


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["queued", "running", "completed", "failed", "timeout", "cancelled"])
async def test_paraphrase_across_executors_and_terminal_status_reuses_original(setup, status):
    db, executor = setup
    first = await executor()._browser_task({"task": "Finalize a atividade autorizada"})
    job = next(iter(db.jobs.values()))
    job.status, job.result_summary = status, "resultado original"
    original_spec = job.spec_json.copy()
    second = await executor()._browser_task({"task": "Confirme a entrega agora", "operation_id": str(uuid4())})
    assert second["job_id"] == first["job_id"]
    assert second["operation_id"] == first["operation_id"]
    assert second["status"] == status
    assert second["result_summary"] == "resultado original"
    assert second["reused"] is True
    assert len(db.jobs) == 1 and job.spec_json == original_spec


@pytest.mark.asyncio
async def test_new_turn_or_independent_pipeline_step_is_a_distinct_operation(setup):
    db, executor = setup
    results = [await ex._browser_task({"task": "mesmo texto"}) for ex in (
        executor(), executor(turn_id=uuid4()), executor(slot="pipeline:1"),
    )]
    assert len({r["operation_id"] for r in results}) == len(db.jobs) == 3


@pytest.mark.asyncio
async def test_concurrent_creates_publish_same_job_without_overwriting(setup):
    db, executor = setup
    a, b = executor().operations, executor().operations
    j1 = AgentJob(kind="browser", title="first", spec_json={"task": "original"}, user_id=a.user_id, session_id=a.session_id)
    j2 = AgentJob(kind="browser", title="second", spec_json={"task": "rewritten"}, user_id=a.user_id, session_id=a.session_id)
    r1, r2 = await asyncio.gather(a.create(j1), b.create(j2))
    assert r1[0].id == r2[0].id
    assert sum([r1[1], r2[1]]) == 1
    assert len(db.jobs) == 1


@pytest.mark.asyncio
async def test_local_or_server_tool_cannot_start_second_operation(setup):
    db, executor = setup
    ex = executor()
    await ex._browser_task({"task": "authorized task"})
    # The local path returns before resolving devices or sending job_falar.
    out = await executor()._browser_local_task({"task": "a reformulation"})
    assert out["reused"] and len(db.jobs) == 1


@pytest.mark.asyncio
async def test_persistence_error_fails_closed_before_enqueue(setup):
    db, executor = setup
    db.get_agent_job_by_operation = AsyncMock(side_effect=RuntimeError("db unavailable"))
    ex = executor()
    ex._gate_browser = AsyncMock(return_value="browser_task")
    out = await ex.execute_tool_call(ToolCall(id="call", name="browser_task", arguments={"task": "submit"}))
    assert out.error and "db unavailable" in out.error
    assert not db.jobs


def test_owner_and_session_are_part_of_identity():
    uid, sid, turn = uuid4(), uuid4(), uuid4()
    base = OperationManager(None, user_id=uid, session_id=sid, turn_id=turn).operation_id
    assert base != OperationManager(None, user_id=uuid4(), session_id=sid, turn_id=turn).operation_id
    assert base != OperationManager(None, user_id=uid, session_id=uuid4(), turn_id=turn).operation_id


@pytest.mark.asyncio
async def test_operation_lookup_does_not_disclose_another_owner(setup):
    db, executor = setup
    manager = executor().operations
    db.jobs[manager.operation_id] = AgentJob(kind="browser", title="private", user_id=uuid4())
    with pytest.raises(ValueError, match="owner mismatch"):
        await manager.existing()


def test_initial_plan_has_distinct_slots_and_handoffs_inherit_them():
    from tests.pipeline.test_cascade_tool_payload import _svc, _spec
    from core.pipeline.types import Handoff, PipelineStep
    from shared.types import IntentType, RoutingDecision

    decision = RoutingDecision(intent=IntentType.SERVER_TOOL, pipeline_plan=[
        _spec(IntentType.SERVER_TOOL, "consultar primeiro alvo"),
        _spec(IntentType.SERVER_TOOL, "consultar segundo alvo"),
    ])
    steps = _svc()._seed_steps(decision, "consultar dois alvos independentes")
    assert [s.operation_slot for s in steps] == ["main", "pipeline:1"]
    handoff = Handoff(target_intent=IntentType.DIRECT_RESPONSE, input_text="reformular")
    assert PipelineStep.from_handoff(handoff, steps[1]).operation_slot == "pipeline:1"
    assert PipelineStep.self_correction(steps[1], kind="retry").operation_slot == "pipeline:1"


def test_request_executor_receives_code_owned_identity(monkeypatch):
    from modules.desktop.ai_service import AIService
    import core.jobs

    received = []
    monkeypatch.setattr(core.jobs, "JobToolExecutor", lambda **kw: received.append(kw) or object())
    svc = object.__new__(AIService)
    svc.job_manager, svc.db, svc.file_store = object(), object(), None
    uid, sid, turn = uuid4(), uuid4(), uuid4()
    svc._with_job_tools(object(), user_id=uid, session_id=sid,
                        metadata={"_operation_turn_id": str(turn), "_operation_slot": "pipeline:1"})
    assert received[0]["operation_turn_id"] == str(turn)
    assert received[0]["operation_slot"] == "pipeline:1"


@pytest.mark.asyncio
async def test_cognitive_loop_stops_after_accepted_job_without_reformulation(setup):
    from tests.test_cognitive_tool_loop import _svc, _ScriptedProvider, _Resp
    from shared.types import Message, MessageRole
    from core.jobs.tools import JOB_TOOLS

    db, executor = setup
    ex = executor()
    ex._gate_browser = AsyncMock(return_value="browser_task")
    provider = _ScriptedProvider([
        _Resp(tool_calls=[ToolCall(id="a", name="browser_task", arguments={"task": "Finalize a atividade"})]),
        _Resp(tool_calls=[ToolCall(id="b", name="browser_task", arguments={"task": "Confirme a entrega autorizada"})]),
        _Resp(content="A operação já está em execução."),
    ])
    messages = [Message(role=MessageRole.USER, content="Autorizo finalizar")]
    out = await _svc()._run_cognitive_tool_loop(
        provider=provider, messages=messages, req_model=None, model_name="m", provider_name="p",
        tools=[t for t in JOB_TOOLS if t.name == "browser_task"], tool_executor=ex, slog=None, trace=None,
    )
    assert "Navegando" in out
    assert len(provider.tool_flags) == 1  # o job aceito encerra o polling cognitivo
    assert len(db.jobs) == 1
    assert not any("'reused': True" in (m.content or "") for m in messages)


@pytest.mark.asyncio
async def test_pipeline_correction_and_handoff_cannot_mint_new_identity():
    from core.pipeline.types import Handoff
    from modules.desktop.ai_service import AIService, AIServiceResponse
    from shared.config import Settings
    from shared.types import IntentType, RoutingDecision

    svc = object.__new__(AIService)
    svc.settings = Settings(pipeline_handoff_enabled=True, pipeline_self_handoff_enabled=True,
                            pipeline_cascade_enabled=True)
    seen = []
    async def handler(sid, msg, *args, **kwargs):
        seen.append(dict(kwargs.get("metadata") or {}))
        handoffs = ([Handoff(target_intent=IntentType.DIRECT_RESPONSE, input_text="conferir", is_self=True)]
                    if msg == "pedido" else
                    [Handoff(target_intent=IntentType.SERVER_TOOL, input_text="segunda etapa independente")]
                    if msg == "conferir" else [])
        yield AIServiceResponse(intent=IntentType.DIRECT_RESPONSE, session_id=sid, message="andamento",
                                is_final=not handoffs)
        if handoffs:
            yield AIServiceResponse(intent=IntentType.DIRECT_RESPONSE, session_id=sid, is_final=False,
                                    metadata={"__pipeline_handoffs__": handoffs})
    svc._handle_direct_response = svc._handle_server_tool = handler
    turn = str(uuid4())
    metadata = {"_operation_turn_id": turn, "_operation_slot": "main"}
    _ = [r async for r in svc._run_pipeline(
        decision=RoutingDecision(intent=IntentType.DIRECT_RESPONSE, confidence=1.0),
        user_message="pedido", history=[], sid=uuid4(), trace=None, sys_context=None, slog=None,
        user_id=uuid4(), metadata=metadata, saved_msg=None, allow_clarification=False, clarification_round=1,
    )]
    assert len(seen) == 3
    assert [s["_operation_slot"] for s in seen] == ["main", "main", "main"]
    assert all(s["_operation_turn_id"] == turn for s in seen)
    assert metadata == {"_operation_turn_id": turn, "_operation_slot": "main"}
