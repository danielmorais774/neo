"""Continuação que só repete a entrega fica calada (fai_20261203_aj4n).

A entrega do navegador, do Claude Code e do lote vai ao chat mesmo com ``then``.
Desde as 3 camadas (28/11) ela já traz a conclusão, e um ``then`` que só manda
relatar virava um segundo balão com a mesma coisa (9 de 9 jobs do navegador com
``then`` desde 29/11; sessão a1c56687). A regra é do código, pelo que o turno
FEZ: sem arquivo e sem tool fora de leitura/caderno, a continuação não fala.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

import shared.ajustes as _ajustes_mod
from core.jobs.manager import JobManager
from core.scheduler.runners import CALADA_ENTREGA_JA_FALOU, build_scheduled_runner
from db.models.agent_job import AgentJob
from tests.test_jobs import _FakeDB, _RecDispatcher, _WritableSandbox
from core.workbench.sandbox import SandboxResult

RESPOSTA = "A tela do sistema mostra o menu lateral e a tabela de projetos."


@pytest.fixture(autouse=True)
def _regra_ligada(monkeypatch):
    """A regra está DESLIGADA no neo.toml desde 03/12 (a91eb8a5); aqui ela é testada ligada."""
    base = _ajustes_mod.Ajustes()
    ligada = base.model_copy(update={"jobs": base.jobs.model_copy(update={"continuacao_calada_sem_trabalho": True})})
    monkeypatch.setattr(_ajustes_mod, "ajustes", lambda: ligada)


# ── lado do JobManager: a continuação nasce sabendo que a entrega já falou ──
async def _continuacao_de(kind: str, *, politica_do_runner: str | None = None) -> AgentJob:
    db = _FakeDB()
    jm = JobManager(db=db, sandbox=_WritableSandbox(SandboxResult(0, "", "")),
                    dispatcher=_RecDispatcher(), tick_interval=1)
    jm.set_scheduled_runner(lambda job: None)
    job = AgentJob(user_id=uuid4(), session_id=uuid4(), kind=kind, title="Ver localhost:3000",
                   spec_json={"task": "abra e descreva", "then": "Resuma o conteúdo visível na tela."},
                   status="running", notify_policy="chat")
    db.jobs[job.id] = job
    terminal = {"status": "completed", "result_summary": "Página aberta."}
    if politica_do_runner:
        terminal["notify_policy"] = politica_do_runner
    await jm._settle(job, terminal)
    return next(j for j in db.jobs.values() if j.kind == "scheduled_prompt")


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["browser_local", "claude_code", "claude_sessao", "lote"])
async def test_continuacao_de_tipo_que_entrega_leva_a_marca(kind):
    cont = await _continuacao_de(kind)
    assert cont.spec_json["entrega_do_job_fala"] is True


@pytest.mark.asyncio
async def test_job_calado_ou_de_outro_tipo_deixa_a_continuacao_falar():
    # A entrega do sandbox é calada pelo `_settle`: a continuação é a única voz.
    assert "entrega_do_job_fala" not in (await _continuacao_de("sandbox_task")).spec_json
    # O próprio runner calou a entrega do navegador: idem.
    calado = await _continuacao_de("browser_local", politica_do_runner="silent")
    assert "entrega_do_job_fala" not in calado.spec_json


# ── lado do runner: o que o turno fez decide se ele fala ──
class _AI:
    def __init__(self, final: str, files=None) -> None:
        self.final, self.files = final, files

    async def process_user_input(self, **kwargs):
        yield SimpleNamespace(session_id=None, tool_request=None, command_request=None, is_final=True,
                              message=self.final, metadata={"files": self.files} if self.files else {})


class _DB:
    """Só o que o runner da continuação lê: as últimas respostas da conversa."""

    def __init__(self, mensagens) -> None:
        self.mensagens = mensagens

    async def fetch_session_messages(self, *, session_id, limit=50, roles=None):
        return self.mensagens[-limit:]


class _Memoria:
    def __init__(self) -> None:
        self.marcadas = []

    async def mark_reply(self, session_id, since, *, text_, meta, message_id=None):
        self.marcadas.append((message_id, meta))
        return True


def _msg(content, *, meta=None, quando=None):
    return SimpleNamespace(id=uuid4(), content=content, extra_metadata=meta,
                           created_at=quando or datetime.utcnow())


def _job_continuacao(*, marca=True) -> AgentJob:
    spec = {"action_kind": "prompt", "action": {"texto": "[Continuação automática…]"},
            "continuation_of": str(uuid4())}
    if marca:
        spec["entrega_do_job_fala"] = True
    return AgentJob(user_id=uuid4(), session_id=uuid4(), kind="scheduled_prompt",
                    title="Continuação: Ver localhost:3000", spec_json=spec, status="running",
                    started_at=datetime.utcnow() - timedelta(seconds=30))


def _conversa(job, *, trace=None, files=None, conteudo=RESPOSTA):
    """A entrega do job (gravada pelo dispatcher) e, depois, a resposta do turno."""
    meta = {}
    if trace is not None:
        meta["tool_trace"] = [{"tool": t, "ok": True} for t in trace]
    if files:
        meta["files"] = files
    entrega = _msg("A página abriu normalmente.", meta={"source": "agent_job", "job_id": "x"},
                   quando=job.started_at + timedelta(seconds=2))
    turno = _msg(conteudo, meta=meta or None, quando=job.started_at + timedelta(seconds=20))
    return [entrega, turno]


async def _rodar(job, mensagens, *, final=RESPOSTA, files=None):
    memoria = _Memoria()
    runner = build_scheduled_runner(db=_DB(mensagens), service=None, ai_service=_AI(final, files), memory=memoria)
    return await runner(job), memoria


@pytest.mark.asyncio
@pytest.mark.parametrize("trace", [None, [], ["wm_read"], ["wm_write", "job_status"]])
async def test_so_relatar_fica_calado_e_marcado(trace):
    job = _job_continuacao()
    mensagens = _conversa(job, trace=trace)
    terminal, memoria = await _rodar(job, mensagens)

    assert terminal["notify_policy"] == "silent"
    assert terminal["extra_metadata"]["silenced"] == CALADA_ENTREGA_JA_FALOU
    # A resposta fica na conversa (o próximo turno a vê), marcada; não a entrega do job.
    assert memoria.marcadas == [(mensagens[1].id, {"silenced": CALADA_ENTREGA_JA_FALOU})]


@pytest.mark.asyncio
@pytest.mark.parametrize("trace", [["file_save"], ["wm_read", "neo_bash"], ["browser_local_task"], ["web_search"]])
async def test_continuacao_que_trabalhou_fala(trace):
    job = _job_continuacao()
    terminal, memoria = await _rodar(job, _conversa(job, trace=trace))
    assert terminal.get("notify_policy") != "silent"
    assert "silenced" not in terminal["extra_metadata"]
    assert memoria.marcadas == []


@pytest.mark.asyncio
async def test_arquivo_entregue_fala_mesmo_sem_tool_no_trace():
    job = _job_continuacao()
    arquivo = [{"file_id": "f1", "name": "questoes.txt"}]
    terminal, _ = await _rodar(job, _conversa(job, trace=[]), files=arquivo)
    assert terminal.get("notify_policy") != "silent"
    terminal, _ = await _rodar(job, _conversa(job, trace=[], files=arquivo))
    assert terminal.get("notify_policy") != "silent"


@pytest.mark.asyncio
async def test_na_duvida_fala():
    job = _job_continuacao()
    # A resposta do turno não está gravada (ou o texto não bate): não dá para saber o que ele fez.
    terminal, _ = await _rodar(job, _conversa(job, trace=[], conteudo="outra coisa"))
    assert terminal.get("notify_policy") != "silent"
    # Só a entrega do job, com o MESMO texto: ela não é a resposta do turno.
    entrega = _msg(RESPOSTA, meta={"source": "agent_job"}, quando=job.started_at + timedelta(seconds=2))
    terminal, _ = await _rodar(job, [entrega])
    assert terminal.get("notify_policy") != "silent"
    # Resposta igual, mas gravada ANTES do início da continuação.
    velha = _msg(RESPOSTA, quando=job.started_at - timedelta(minutes=5))
    terminal, _ = await _rodar(job, [velha])
    assert terminal.get("notify_policy") != "silent"


@pytest.mark.asyncio
async def test_data_com_fuso_no_banco_nao_quebra():
    job = _job_continuacao()
    mensagens = _conversa(job, trace=[])
    mensagens[1].created_at = mensagens[1].created_at.replace(tzinfo=timezone.utc)
    terminal, _ = await _rodar(job, mensagens)
    assert terminal["notify_policy"] == "silent"


@pytest.mark.asyncio
async def test_sem_a_marca_a_continuacao_fala_como_antes():
    # Continuação de um sandbox_task: a entrega dele foi calada, então ela é a única voz.
    job = _job_continuacao(marca=False)
    terminal, _ = await _rodar(job, _conversa(job, trace=[]))
    assert terminal.get("notify_policy") != "silent"


@pytest.mark.asyncio
async def test_ajuste_desligado_fala_como_antes(monkeypatch):
    base = _ajustes_mod.Ajustes()
    desligado = base.model_copy(update={"jobs": base.jobs.model_copy(update={"continuacao_calada_sem_trabalho": False})})
    monkeypatch.setattr(_ajustes_mod, "ajustes", lambda: desligado)
    job = _job_continuacao()
    terminal, _ = await _rodar(job, _conversa(job, trace=[]))
    assert terminal.get("notify_policy") != "silent"


def test_neo_toml_traz_a_lista_e_o_padrao_e_o_mesmo():
    from pathlib import Path

    arquivo = Path(__file__).resolve().parents[1] / "config" / "neo.toml"
    lidos = _ajustes_mod.ler(arquivo).jobs
    padrao = _ajustes_mod.Ajustes().jobs
    # Desligada em 03/12, no arquivo e no padrão: a entrega nem sempre respondia ao pedido.
    assert lidos.continuacao_calada_sem_trabalho is False and padrao.continuacao_calada_sem_trabalho is False
    assert lidos.continuacao_tools_sem_trabalho == padrao.continuacao_tools_sem_trabalho
