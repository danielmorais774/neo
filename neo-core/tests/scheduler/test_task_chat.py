"""Chat na conversa da tarefa: o turno vê o estado salvo e o atualiza (G5).

docs/leitura-de-pagina-render-plan.md. Sessão 764c3932 (26/11): o "olha de novo" no
#agenda comparou com o texto da resposta anterior e não mexeu no estado; a execução
seguinte compararia com o estado errado das 8:20.
"""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from core.scheduler import task_chat
from core.scheduler.memory import PastRun, TaskMemory, build_memory_block
from modules.desktop.ai_service import AIService, AIServiceResponse, IntentType


def test_bloco_de_chat_diz_que_nao_e_execucao_e_quando_escrever_o_estado():
    bloco = build_memory_block(
        task_name="PortWatch", run_seq=None,
        memory=TaskMemory(choice=True, state="líder: CGBJ 91,5", state_at=datetime(2026, 11, 26, 12), state_job_id=None),
        recent=[PastRun(seq=1, at=datetime(2026, 11, 26, 11), status="completed", silenced=None, text="aviso")],
        chat=True,
    )
    assert "o Daniel está falando com você agora, não é uma execução" in bloco
    assert "líder: CGBJ 91,5" in bloco and "Últimos resultados" in bloco
    assert "Se só conversou, sem ler a fonte, não escreva [[STATE]]" in bloco
    assert "[[NO_CHANGE]]" not in bloco


class _Store:
    salvos: list = []
    acertos: list = []

    def __init__(self, db):
        pass

    async def save_state(self, task_id, state, job_id):
        _Store.salvos.append((task_id, state, job_id))

    async def mark_reply(self, session_id, since, *, text_, meta):
        _Store.acertos.append((session_id, text_, meta))
        return True


@pytest.fixture
def store(monkeypatch):
    _Store.salvos, _Store.acertos = [], []
    monkeypatch.setattr(task_chat, "MemoryStore", _Store)
    return _Store


def _tarefa(monkeypatch, tarefa):
    async def fake(db, session_id, user_id):
        return tarefa

    monkeypatch.setattr(task_chat, "task_of_session", fake)


@pytest.mark.asyncio
async def test_resposta_sem_marcador_passa_intacta(store, monkeypatch):
    _tarefa(monkeypatch, None)
    out = await task_chat.settle_reply(object(), uuid4(), "CGBJ lidera.", datetime.utcnow(), state_max_chars=4000)
    assert out == "CGBJ lidera." and store.salvos == [] and store.acertos == []


@pytest.mark.asyncio
async def test_estado_do_chat_vira_o_estado_da_tarefa(store, monkeypatch):
    tid, sid = uuid4(), uuid4()
    _tarefa(monkeypatch, task_chat.TaskOfSession(id=tid, name="PortWatch", timezone="", memory_on=True))
    out = await task_chat.settle_reply(
        object(), sid, "CGBJ lidera com 91,5.\n[[STATE]]\nlíder: CGBJ 91,5\n[[/STATE]]", datetime.utcnow(),
        state_max_chars=4000,
    )
    assert out == "CGBJ lidera com 91,5."
    assert store.salvos == [(tid, "líder: CGBJ 91,5", None)]
    assert store.acertos[0][1] == "CGBJ lidera com 91,5." and store.acertos[0][2]["state_via"] == "chat"


@pytest.mark.asyncio
async def test_fora_da_conversa_de_tarefa_o_bloco_some_e_nada_e_salvo(store, monkeypatch):
    _tarefa(monkeypatch, None)
    out = await task_chat.settle_reply(
        object(), uuid4(), "Oi.\n[[STATE]]x[[/STATE]]", datetime.utcnow(), state_max_chars=4000,
    )
    assert out == "Oi." and store.salvos == []


@pytest.mark.asyncio
async def test_tarefa_sem_memoria_nao_recebe_bloco(monkeypatch):
    _tarefa(monkeypatch, task_chat.TaskOfSession(id=uuid4(), name="ar", timezone="", memory_on=False))
    assert await task_chat.context_for(object(), uuid4(), None, k=3, max_chars=600) is None


# ── a costura no AIService ──────────────────────────────────────────────────


def _service(monkeypatch, respostas):
    svc = AIService.__new__(AIService)
    svc.db = object()
    vistos = []

    async def impl(user_message, session_id=None, user_id=None, service="x", metadata=None):
        for r in respostas:
            yield r

    async def settle(session_id, message, since):
        vistos.append(message)
        return message.split("[[STATE]]")[0].strip()

    monkeypatch.setattr(svc, "_process_user_input_impl", impl)
    monkeypatch.setattr(svc, "_settle_task_chat_reply", settle)
    return svc, vistos


@pytest.mark.asyncio
async def test_resposta_final_do_chat_passa_pela_tarefa(monkeypatch):
    sid = uuid4()
    final = AIServiceResponse(intent=IntentType.COGNITIVE, session_id=sid, message="Feito.\n[[STATE]]x[[/STATE]]")
    parcial = AIServiceResponse(intent=IntentType.COGNITIVE, session_id=sid, message="[[status]]", is_final=False)
    svc, vistos = _service(monkeypatch, [parcial, final])
    saida = [r async for r in svc.process_user_input("olha de novo", session_id=sid, metadata={})]
    assert vistos == ["Feito.\n[[STATE]]x[[/STATE]]"] and saida[-1].message == "Feito."


@pytest.mark.asyncio
async def test_turno_agendado_nao_passa_pela_costura(monkeypatch):
    sid = uuid4()
    final = AIServiceResponse(intent=IntentType.COGNITIVE, session_id=sid, message="Aviso.\n[[STATE]]x[[/STATE]]")
    svc, vistos = _service(monkeypatch, [final])
    saida = [r async for r in svc.process_user_input("x", session_id=sid, metadata={"source": "schedule"})]
    assert vistos == [] and "[[STATE]]" in saida[-1].message
