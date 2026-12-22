"""A conversa de cada tarefa (docs/agenda-conversa-por-tarefa-plan.md, F1).

O defeito medido em prod (D1): no modo ``nova`` o disparo ia sem sessão e o
turno caía na sessão ativa do ``neo-scheduler``, a mesma para todas as tarefas.
A ``dbcaf23e`` tinha 28 mensagens de duas tarefas diferentes; o ar-condicionado,
diário, tinha 31 sessões fechadas. Aqui: uma tarefa, uma conversa, para sempre,
e o turno agendado não lê o histórico bruto dela.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from core.jobs.dispatcher import ProactiveDispatcher
from core.scheduler import ScheduleService
from core.scheduler.service import TASK_SESSION_SERVICE
from core.session.session_manager import PersistentSessionManager, is_scheduled_task_session
from db.models.agent_job import AgentJob
from db.models.conversation import ConversationSession
from tests.scheduler.test_tick import FakeDB, make_task


# ── Scheduler: quem cria e quem reusa ─────────────────────────────────────


@pytest.fixture
def ambiente():
    db = FakeDB()
    return db, ScheduleService(db=db)


@pytest.mark.asyncio
async def test_duas_tarefas_nunca_dividem_a_conversa(ambiente) -> None:
    db, service = ambiente
    vigia = make_task(name="Portwatch", action_kind="prompt", action_json={"texto": "confere"})
    ar = make_task(name="Liga o ar", action_kind="prompt", action_json={"texto": "liga"})
    for t in (vigia, ar):
        db.tasks[t.id] = t

    job_vigia = await service.materialize(vigia)
    job_ar = await service.materialize(ar)

    assert job_vigia.session_id and job_ar.session_id
    assert job_vigia.session_id != job_ar.session_id
    for task, job in ((vigia, job_vigia), (ar, job_ar)):
        sessao = db.sessions[job.session_id]
        assert sessao.service == TASK_SESSION_SERVICE
        assert sessao.extra_metadata["scheduled_task_id"] == str(task.id)
        assert db.tasks[task.id].session_id == job.session_id


@pytest.mark.asyncio
async def test_disparos_seguintes_reusam_a_mesma_conversa(ambiente) -> None:
    """Vale para qualquer ação: o notify também guarda o resultado na conversa dele."""
    db, service = ambiente
    task = make_task(action_kind="notify")
    db.tasks[task.id] = task

    primeiro = await service.materialize(task)
    segundo = await service.materialize(db.tasks[task.id])

    assert primeiro.session_id == segundo.session_id
    assert len(db.sessions) == 1


@pytest.mark.asyncio
async def test_sessao_guardada_que_nao_e_da_tarefa_nao_recebe_disparo(ambiente) -> None:
    """O antigo `propria`/`ativa` podia apontar para uma conversa do usuário."""
    db, service = ambiente
    conversa_dele = ConversationSession(id=uuid4(), service="neo-desktop-tauri", extra_metadata={})
    db.sessions[conversa_dele.id] = conversa_dele
    task = make_task(session_id=conversa_dele.id)
    db.tasks[task.id] = task

    job = await service.materialize(task)

    assert job.session_id != conversa_dele.id
    assert db.sessions[job.session_id].extra_metadata["scheduled_task_id"] == str(task.id)
    assert db.tasks[task.id].session_id == job.session_id


@pytest.mark.asyncio
async def test_conversa_apagada_ganha_outra(ambiente) -> None:
    db, service = ambiente
    task = make_task(session_id=uuid4())  # aponta para uma sessão que não existe mais
    db.tasks[task.id] = task

    job = await service.materialize(task)

    assert job.session_id in db.sessions
    assert db.tasks[task.id].session_id == job.session_id


# ── Sessão: dona de si, como a conversa do usuário ────────────────────────


class _SessionDB:
    def __init__(self, session: ConversationSession) -> None:
        self.sessions = {session.id: session}
        self.created: list[ConversationSession] = []
        self.closed: list[ConversationSession] = []

    async def get_conversation_session(self, session_id):
        return self.sessions.get(session_id)

    async def create_conversation_session(self, session_id=None, user_id=None, service="neo-desktop", metadata=None):
        nova = ConversationSession(id=session_id or uuid4(), user_id=user_id, service=service, extra_metadata=metadata)
        self.sessions[nova.id] = nova
        self.created.append(nova)
        return nova

    async def fetch_session_messages(self, session_id, limit=50):
        return []

    async def update_session(self, session):
        self.sessions[session.id] = session
        if session.status == "closed":
            self.closed.append(session)


class _NoEmbeddings:
    available = False


def _manager(db) -> PersistentSessionManager:
    return PersistentSessionManager(db=db, embedding_service=_NoEmbeddings(), hybrid_search=None, token_counter=None)


def _task_session(hours_idle: float, status: str = "active") -> ConversationSession:
    return ConversationSession(
        id=uuid4(), service=TASK_SESSION_SERVICE, status=status, message_count=6,
        last_activity_at=datetime.utcnow() - timedelta(hours=hours_idle),
        extra_metadata={"scheduled_task_id": str(uuid.uuid4()), "task_name": "Liga o ar"},
    )


@pytest.mark.asyncio
async def test_disparo_diario_reusa_a_conversa_depois_de_24h() -> None:
    """Antes, passadas 12h paradas, cada disparo diário abria sessão nova."""
    velha = _task_session(hours_idle=25)
    db = _SessionDB(velha)

    sessao = await _manager(db).get_or_create_session(
        session_id=velha.id, service=TASK_SESSION_SERVICE, mode=None,
    )

    assert sessao.id == velha.id
    assert sessao.status == "active"
    assert db.created == [] and db.closed == []


@pytest.mark.asyncio
async def test_conversa_de_tarefa_fechada_e_reativada() -> None:
    fechada = _task_session(hours_idle=1, status="closed")
    db = _SessionDB(fechada)

    sessao = await _manager(db).get_or_create_session(session_id=fechada.id, service=TASK_SESSION_SERVICE)

    assert sessao.id == fechada.id
    assert sessao.status == "active"
    assert db.created == []


@pytest.mark.asyncio
async def test_sessao_sem_tarefa_do_scheduler_continua_expirando() -> None:
    """A sessão compartilhada antiga (sem `scheduled_task_id`) segue a regra de antes."""
    antiga = _task_session(hours_idle=25)
    antiga.extra_metadata = {}
    db = _SessionDB(antiga)

    sessao = await _manager(db).get_or_create_session(session_id=antiga.id, service=TASK_SESSION_SERVICE)

    assert sessao.id != antiga.id


@pytest.mark.asyncio
async def test_conversa_de_tarefa_nao_rotaciona() -> None:
    sessao = _task_session(hours_idle=3)
    resultado = await _manager(_SessionDB(sessao)).should_rotate_session(
        sessao, "agora um assunto completamente diferente do anterior, sobre receitas", mode=None,
    )
    assert resultado["should_rotate"] is False
    assert "tarefa agendada" in resultado["reason"]


def test_reconhece_a_conversa_de_tarefa() -> None:
    assert is_scheduled_task_session(_task_session(hours_idle=0))
    assert not is_scheduled_task_session(ConversationSession(id=uuid4(), service="neo-scheduler", extra_metadata=None))


# ── Entrega: o aviso aponta para a conversa da tarefa ──────────────────────


class _DispatchDB:
    def __init__(self) -> None:
        self.messages: list[dict] = []
        self.notifications: list[dict] = []

    async def update_agent_job(self, job_id, **fields):
        return None

    async def save_message(self, **kwargs):
        self.messages.append(kwargs)
        return kwargs

    async def create_notification(self, **kwargs):
        self.notifications.append(kwargs)

        class _N:
            id = uuid4()
            created_at = datetime.utcnow()

        return _N()

    async def get_connected_devices(self, user_id):
        return []


class _Broker:
    def __init__(self) -> None:
        self.published: list = []

    async def publish(self, user_id, notif):
        self.published.append((user_id, notif))


def _scheduled_job(session_id, **over) -> AgentJob:
    base = dict(
        user_id=uuid4(), session_id=session_id, kind="scheduled_notify", title="Lembrete remédio",
        spec_json={}, status="completed", result_summary="Tomar o remédio.", notify_policy="chat",
        extra_metadata={"scheduled_task_id": "t-123", "run_seq": 4, "texto_literal": "Tomar o remédio."},
    )
    base.update(over)
    return AgentJob(**base)


@pytest.mark.asyncio
async def test_aviso_da_agenda_leva_a_conversa_e_a_tarefa() -> None:
    db, broker = _DispatchDB(), _Broker()
    sid = uuid4()
    await ProactiveDispatcher(db=db, broker=broker, llm_router=None).dispatch(_scheduled_job(sid))

    payload = broker.published[0][1]["payload"]
    assert payload["session_id"] == str(sid)
    assert payload["source"] == "schedule"
    assert payload["scheduled_task_id"] == "t-123"
    assert payload["task_name"] == "Lembrete remédio"
    assert payload["run_seq"] == 4
    assert payload["channel"] == "agenda"
    botao = broker.published[0][1]["actions"][0]
    assert botao["action_type"] == "open_channel" and botao["payload"] == {"channel": "agenda", "session_id": str(sid)}
    # e o texto fica guardado na conversa da tarefa
    assert db.messages and db.messages[0]["session_id"] == sid


@pytest.mark.asyncio
async def test_job_comum_nao_ganha_campos_da_agenda() -> None:
    db, broker = _DispatchDB(), _Broker()
    job = _scheduled_job(uuid4(), kind="sandbox_task", extra_metadata={})
    await ProactiveDispatcher(db=db, broker=broker, llm_router=None).dispatch(job)
    assert "source" not in broker.published[0][1]["payload"]


# ── Turno agendado: sem o histórico bruto da conversa ─────────────────────


@pytest.mark.asyncio
async def test_retomada_de_turno_agendado_nao_le_a_conversa() -> None:
    from modules.desktop.ai_service import AIService, AIServiceResponse, IntentType

    class _Sessions:
        async def get_history(self, *a, **kw):
            raise AssertionError("turno agendado não lê o histórico da conversa da tarefa")

    svc = AIService.__new__(AIService)
    svc.file_store = None
    svc.sessions = _Sessions()
    svc._session_attachments = {}
    svc._pending_actuations = {}
    svc._pending_traces = {}
    svc._live_sessions = set()
    svc._image_capable_sessions = set()
    svc._session_registers = {}
    svc._session_disk_evidence = {}
    svc.settings = None
    visto: dict = {}

    async def direto(sid, user_message, history, decision, trace, sys_context, **kw):
        visto["history"] = history
        yield AIServiceResponse(intent=IntentType.DIRECT_RESPONSE, session_id=sid, message="ok", is_final=True)

    async def vazio(*a, **kw):
        return "", {}, False

    svc._handle_direct_response = direto
    # A retomada monta o contexto do sistema numa função só (fai_20261207_8x4r).
    svc._contexto_do_sistema = vazio
    _ = [r async for r in svc._reenter_cognitive(
        uuid4(), user_message="confere o placar", pend={"metadata": {"source": "schedule"}},
        extra_note=None, slog=None, trace=None, steps=[],
    )]
    assert visto["history"] == []


def test_so_a_agenda_e_turno_agendado() -> None:
    from modules.desktop.ai_service import AIService

    assert AIService._is_scheduled_turn({"source": "schedule"})
    assert not AIService._is_scheduled_turn({"source": "desktop"})
    assert not AIService._is_scheduled_turn(None)


# ── Origem: a conversa em que a tarefa foi pedida ─────────────────────────


@pytest.mark.asyncio
async def test_tool_grava_a_conversa_de_origem_e_a_tarefa_ganha_a_dela() -> None:
    from core.scheduler.executor import ScheduleToolExecutor
    from shared import ToolCall

    class _CreateDB(FakeDB):
        async def create_scheduled_task(self, task):
            self.tasks[task.id] = task
            return task

    db = _CreateDB()
    service = ScheduleService(db=db)
    origem = uuid4()
    executor = ScheduleToolExecutor(service=service, user_id=uuid4(), session_id=origem)
    res = await executor.execute_tool_call(ToolCall(name="schedule_create", arguments={
        "nome": "Liga o ar", "quando": "todo dia às 23:00", "acao_tipo": "prompt", "texto": "liga o ar",
    }))
    assert res.result["ok"], res.result
    task = next(iter(db.tasks.values()))
    assert task.origin_session_id == origem

    job = await service.materialize(task)
    assert job.session_id != origem  # a conversa da tarefa é outra
    assert service.to_dict(task)["origin_session_id"] == str(origem)
