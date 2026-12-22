"""Memória das tarefas agendadas (docs/agenda-conversa-por-tarefa-plan.md, F2).

O caso real (D2): o Portwatch mandava o modelo anotar o snapshot no caderno; ele
escreveu `[[wm_write …]]` como texto, disse que anotou e anunciou o mesmo líder
como novidade quatro vezes. Aqui o estado é guardado pelo código.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from core.scheduler.memory import (
    PastRun,
    TaskMemory,
    build_memory_block,
    effective_memory,
    extract_state,
    normalize_state,
)
from core.scheduler.runners import build_scheduled_runner
from db.models.agent_job import AgentJob
from tests.scheduler.test_tick import FakeDB, make_task

# ── Extração dos marcadores ───────────────────────────────────────────────


def test_o_estado_some_do_texto_entregue() -> None:
    e = extract_state("Belobug passou o ZETTROX.\n\n[[STATE]]\nlíder: Belobug 77,4%\n[[/STATE]]")
    assert e.text == "Belobug passou o ZETTROX."
    assert e.state == "líder: Belobug 77,4%"
    assert not e.no_change


def test_vale_o_ultimo_estado_e_todos_os_blocos_somem() -> None:
    e = extract_state("[[STATE]]velho[[/STATE]] Mudou X. [[state]] novo [[/STATE]]")
    assert e.state == "novo"
    assert e.text == "Mudou X."


def test_sem_mudancas_marcado() -> None:
    e = extract_state("[[NO_CHANGE]] Nada novo no tracker.\n[[STATE]]líder: Belobug[[/STATE]]")
    assert e.no_change and e.text == "Nada novo no tracker." and e.state == "líder: Belobug"
    so_marcador = extract_state("[[NO_CHANGE]]")
    assert so_marcador.text == "Sem mudanças." and so_marcador.state is None


def test_tool_escrita_como_texto_e_apagada() -> None:
    e = extract_state('Anotei. [[wm_write note="portwatch-gta6-monitor" text="x"]]')
    assert e.text == "Anotei." and e.fake_tools == 1


def test_estado_aberto_e_nunca_fechado_ainda_conta() -> None:
    e = extract_state("Resumo.\n[[STATE]] líder: CGBJ 72")
    assert e.text == "Resumo." and e.state == "líder: CGBJ 72"


def test_estado_tem_teto() -> None:
    e = extract_state("ok [[STATE]]" + "x" * 5000 + "[[/STATE]]", state_max_chars=600)
    assert len(e.state) == 600


def test_estado_igual_sem_ligar_para_forma() -> None:
    assert normalize_state("Líder: Belobug, 77,4%.") == normalize_state("lider   belobug 77 4%")
    assert normalize_state("líder: Belobug") != normalize_state("líder: CGBJ")


# ── Quem liga a memória (§3.3) ────────────────────────────────────────────


def _t(**over):
    base = dict(action_kind="prompt", schedule_kind="interval", only_if_changed=False)
    base.update(over)
    return SimpleNamespace(**base)


def test_regra_de_quem_liga() -> None:
    assert effective_memory(_t(only_if_changed=True), False)[0] is True
    assert effective_memory(_t(), True)[0] is True
    assert effective_memory(_t(), False)[0] is False
    assert effective_memory(_t(schedule_kind="once", only_if_changed=True), True)[0] is False
    assert effective_memory(_t(action_kind="notify", only_if_changed=True), True)[0] is False


# ── O bloco do turno ──────────────────────────────────────────────────────


def test_bloco_tem_o_estado_e_os_ultimos_resultados() -> None:
    agora = datetime(2026, 11, 25, 14, 23)
    mem = TaskMemory(choice=True, state="líder: Belobug 77,4%", state_at=agora - timedelta(hours=2), state_job_id=None)
    recentes = [
        PastRun(seq=11, at=agora - timedelta(hours=2), status="completed", silenced=None, text="Belobug assumiu."),
        PastRun(seq=10, at=agora - timedelta(hours=4), status="completed", silenced="estado igual ao anterior", text="..."),
    ]
    bloco = build_memory_block(task_name="Portwatch GTA VI", run_seq=12, memory=mem, recent=recentes)
    assert "Execução #12 de \"Portwatch GTA VI\"" in bloco
    assert "líder: Belobug 77,4%" in bloco
    assert "- #11 25/11 12:23 (avisado): Belobug assumiu." in bloco
    assert "(calado: estado igual ao anterior)" in bloco
    assert "[[STATE]]" in bloco and "[[NO_CHANGE]]" in bloco


def test_primeira_execucao_pede_o_estado_inicial() -> None:
    bloco = build_memory_block(task_name="X", run_seq=1, memory=TaskMemory(True, "", None, None), recent=[])
    assert "Não há estado anterior" in bloco


# ── O runner com memória (fluxo inteiro, com dublês) ──────────────────────


class FakeMemory:
    def __init__(self, mem: TaskMemory | None, recent: list[PastRun] | None = None) -> None:
        self.mem = mem
        self.recent = recent or []
        self.saved: list = []
        self.marked: list = []

    async def load(self, task_id):
        return self.mem

    async def recent_results(self, task_id, *, exclude_job, k, max_chars):
        return self.recent[:k]

    async def save_state(self, task_id, state, job_id):
        self.saved.append((task_id, state, job_id))

    async def mark_reply(self, session_id, since, *, text_, meta):
        self.marked.append((session_id, text_, meta))
        return True


class FakeAI:
    def __init__(self, final: str) -> None:
        self.final = final
        self.metadata: dict | None = None

    async def process_user_input(self, **kwargs):
        self.metadata = kwargs.get("metadata")
        yield SimpleNamespace(session_id=None, tool_request=None, command_request=None, is_final=True,
                              message=self.final, metadata={})


def _cenario(final: str, *, mem: TaskMemory | None, only_if_changed=True, recent=None, last_fp=None):
    db = FakeDB()
    task = make_task(name="Portwatch GTA VI", action_kind="prompt", action_json={"texto": "confere"},
                     only_if_changed=only_if_changed)
    db.tasks[task.id] = task
    job = AgentJob(
        user_id=task.user_id, session_id=uuid4(), kind="scheduled_prompt", title=task.name, status="running",
        spec_json={"scheduled_task_id": str(task.id), "action_kind": "prompt", "action": {"texto": "confere"},
                   "only_if_changed": only_if_changed, "last_fingerprint": last_fp},
        extra_metadata={"scheduled_task_id": str(task.id), "run_seq": 12},
        started_at=datetime.utcnow(),
    )
    memory, ai = FakeMemory(mem, recent), FakeAI(final)
    runner = build_scheduled_runner(db=db, service=None, ai_service=ai, memory=memory)
    return runner, job, task, memory, ai


ESTADO = TaskMemory(choice=True, state="líder: ZETTROX 64,2%", state_at=datetime.utcnow(), state_job_id=None)


@pytest.mark.asyncio
async def test_turno_com_memoria_recebe_o_bloco_e_o_estado_novo_e_gravado() -> None:
    runner, job, task, memory, ai = _cenario(
        "Belobug assumiu a liderança.\n[[STATE]]líder: Belobug 77,4%[[/STATE]]", mem=ESTADO,
        recent=[PastRun(11, datetime.utcnow(), "completed", None, "ZETTROX lidera.")],
    )
    terminal = await runner(job)

    assert ai.metadata["schedule_memory"] is True
    assert "líder: ZETTROX 64,2%" in ai.metadata["schedule_context"]
    assert "ZETTROX lidera." in ai.metadata["schedule_context"]
    assert terminal["extra_metadata"]["texto_literal"] == "Belobug assumiu a liderança."
    assert terminal.get("notify_policy") != "silent"
    assert memory.saved == [(task.id, "líder: Belobug 77,4%", job.id)]
    # a resposta crua do turno vira o texto limpo na conversa da tarefa
    assert memory.marked == [(job.session_id, "Belobug assumiu a liderança.", {"state_saved": True})]
    assert not any(k.startswith("_") for k in terminal)  # nada interno vai para o job


@pytest.mark.asyncio
async def test_estado_igual_cala_e_fica_marcado() -> None:
    runner, job, task, memory, _ = _cenario("ZETTROX segue na frente.\n[[STATE]]Líder: ZETTROX, 64,2%.[[/STATE]]",
                                            mem=ESTADO)
    terminal = await runner(job)

    assert terminal["notify_policy"] == "silent"
    assert terminal["extra_metadata"]["silenced"] == "estado igual ao anterior"
    assert memory.marked[0][2] == {"silenced": "estado igual ao anterior", "state_saved": True}


@pytest.mark.asyncio
async def test_no_change_cala() -> None:
    runner, job, _, memory, _ = _cenario("[[NO_CHANGE]] Nada mudou.\n[[STATE]]líder: ZETTROX 64,2%[[/STATE]]",
                                         mem=ESTADO)
    terminal = await runner(job)
    assert terminal["notify_policy"] == "silent"
    assert terminal["extra_metadata"]["silenced"] == "o turno disse que nada mudou"
    assert memory.marked[0][1] == "Nada mudou."


@pytest.mark.asyncio
async def test_sem_o_bloco_o_estado_anterior_fica() -> None:
    runner, job, _, memory, _ = _cenario("Belobug assumiu.", mem=ESTADO)
    terminal = await runner(job)
    assert memory.saved == []
    assert terminal["extra_metadata"]["state_missing"] is True
    assert terminal.get("notify_policy") != "silent"


@pytest.mark.asyncio
async def test_memoria_desligada_nao_tem_bloco() -> None:
    runner, job, _, memory, ai = _cenario(
        "Ar ligado.", mem=TaskMemory(choice=False, state="", state_at=None, state_job_id=None), only_if_changed=False,
    )
    terminal = await runner(job)
    assert "schedule_context" not in ai.metadata
    assert memory.saved == [] and memory.marked == []
    assert terminal["extra_metadata"]["texto_literal"] == "Ar ligado."


@pytest.mark.asyncio
async def test_sem_a_migration_a_tarefa_roda_sem_memoria() -> None:
    runner, job, _, memory, ai = _cenario("Belobug assumiu.\n[[STATE]]x[[/STATE]]", mem=None)
    terminal = await runner(job)
    assert "schedule_context" not in ai.metadata
    assert memory.saved == []
    # o marcador ainda sai do texto entregue
    assert terminal["extra_metadata"]["texto_literal"] == "Belobug assumiu."


# ── Entrega: a execução calada fica na conversa da tarefa ─────────────────


class _DispatchDB:
    def __init__(self) -> None:
        self.messages: list[dict] = []

    async def update_agent_job(self, job_id, **fields):
        return None

    async def save_message(self, **kwargs):
        self.messages.append(kwargs)
        return kwargs

    async def fetch_session_messages(self, **kwargs):
        return []


@pytest.mark.asyncio
async def test_execucao_calada_de_notify_fica_gravada_com_silenced() -> None:
    from core.jobs.dispatcher import ProactiveDispatcher

    db = _DispatchDB()
    sid = uuid4()
    job = AgentJob(user_id=uuid4(), session_id=sid, kind="scheduled_notify", title="Lembrete", status="completed",
                   notify_policy="silent", result_summary="(sem mudança…)\nTomar o remédio.",
                   extra_metadata={"scheduled_task_id": "t1", "texto_literal": "Tomar o remédio.",
                                   "silenced": "resposta igual à anterior"})
    await ProactiveDispatcher(db=db, broker=None, llm_router=None).dispatch(job)
    assert db.messages and db.messages[0]["session_id"] == sid
    assert db.messages[0]["content"] == "Tomar o remédio."
    assert db.messages[0]["metadata"]["silenced"] == "resposta igual à anterior"


@pytest.mark.asyncio
async def test_job_calado_por_outro_motivo_nao_grava() -> None:
    from core.jobs.dispatcher import ProactiveDispatcher

    db = _DispatchDB()
    job = AgentJob(user_id=uuid4(), session_id=uuid4(), kind="scheduled_job", title="x", status="completed",
                   notify_policy="silent", result_summary="filho avisa", extra_metadata={})
    await ProactiveDispatcher(db=db, broker=None, llm_router=None).dispatch(job)
    assert db.messages == []


def test_bloco_de_memoria_entra_no_contexto_do_turno() -> None:
    from modules.desktop.ai_service import AIService

    ctx = AIService._build_system_context({"schedule_context": "## Memória desta tarefa\nlíder: X"})
    assert ctx and "## Memória desta tarefa" in ctx
