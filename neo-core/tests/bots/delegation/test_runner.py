"""O runner da etapa com banco e turno falsos (docs/bots-sessao-filha-plan.md §4.5)."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from core.bots.self import completion, runner, store
from core.bots.self.envelope import Answer


class FakeStore:
    def __init__(self):
        self.step = {"id": "s1", "origin_session_id": uuid4(), "output": None, "input": {"text": "faz o pdf"},
                     "status": "ready"}
        self.statuses: list[str] = []
        self.open_jobs: list[list] = []  # uma lista por consulta; vazia = nada aberto
        self.files = [{"file_id": "f1", "name": "revolucao.pdf"}]
        self.last_reply = "Montei o PDF."

    def install(self, monkeypatch):
        async def get_step(db, sid):
            return dict(self.step)

        async def set_status(db, sid, st, **kw):
            self.statuses.append(st)
            if "output" in kw and kw["output"] is not None:
                self.step["output"] = kw["output"]
            return True

        async def open_child_jobs(db, child, exclude=None):
            return self.open_jobs.pop(0) if self.open_jobs else []

        async def child_files_since(db, child, since):
            return list(self.files)

        async def owned_files(db, user, ids):
            return {i: {"name": "revolucao.pdf", "size_bytes": 1234, "sha256": "x"} for i in ids}

        async def last_child_reply(db, child, since):
            return self.last_reply

        for nome, fn in dict(get_step=get_step, set_status=set_status, open_child_jobs=open_child_jobs,
                             child_files_since=child_files_since, owned_files=owned_files,
                             last_child_reply=last_child_reply).items():
            monkeypatch.setattr(store, nome, fn)


class FakeAI:
    """`process_user_input` falso: cada chamada roda um "turno" da lista."""

    def __init__(self, fs: FakeStore, turnos):
        self.fs, self.turnos, self.textos, self.metas = fs, list(turnos), [], []
        self.preferences = SimpleNamespace(calls=[])

        async def extract_and_save(**kw):
            self.preferences.calls.append(kw)

        self.preferences.extract_and_save = extract_and_save

    async def process_user_input(self, *, user_message, session_id, user_id, service, metadata):
        self.textos.append(user_message)
        self.metas.append(metadata)
        entrega, final = self.turnos.pop(0)
        if entrega:
            self.fs.step["output"] = Answer(conclusion="Montei o PDF de 4 páginas.", text="## Resumo",
                                            files=[{"file_id": "f1", "name": "revolucao.pdf"}]).as_dict()
        yield SimpleNamespace(is_final=True, message=final, tool_request=None, command_request=None)


class FakeDB:
    async def update_agent_job(self, *a, **k):
        return None


def _job():
    return SimpleNamespace(id=uuid4(), user_id=uuid4(), title="À parte: pdf", extra_metadata={},
                           spec_json={"step_id": "s1", "run_id": "r1", "child_session_id": str(uuid4()),
                                      "child_message": "BRIEFING", "title": "pdf da revolução", "kit": "document"})


@pytest.fixture(autouse=True)
def _rapido(monkeypatch):
    from shared import ajustes as mod

    base = mod.ajustes()
    novo = base.model_copy(update={"delegation": base.delegation.model_copy(update={"quiet_poll_s": 1.0})})
    monkeypatch.setattr(mod, "ajustes", lambda: novo)

    async def sem_espera(_s):
        return None

    monkeypatch.setattr(runner.asyncio, "sleep", sem_espera)


@pytest.mark.asyncio
async def test_entrega_de_primeira_vira_camadas_e_arquivo_no_job_do_pai(monkeypatch):
    fs = FakeStore(); fs.install(monkeypatch)
    ai = FakeAI(fs, [(True, "Entreguei.")])
    terminal = await runner.build_bot_step_runner(db=FakeDB(), ai_service=ai)(_job())
    assert terminal["status"] == "completed"
    meta = terminal["extra_metadata"]
    assert meta["entrega"]["conclusao"] == "Montei o PDF de 4 páginas." and meta["entrega"]["relatorio"] == "## Resumo"
    assert meta["files"][0]["file_id"] == "f1" and meta["bot_step"]["status"] == "done"
    assert ai.textos == ["BRIEFING"] and ai.metas[0]["source"] == "bot_step" and ai.metas[0]["unattended"]
    assert fs.statuses[-1] == "delivered"
    # aprende uma vez, com o literal dele (não o briefing)
    assert ai.preferences.calls[0]["user_message"] == "faz o pdf"


@pytest.mark.asyncio
async def test_sem_step_deliver_cobra_uma_vez_e_entrega(monkeypatch):
    fs = FakeStore(); fs.install(monkeypatch)
    ai = FakeAI(fs, [(False, "Pronto, salvei."), (True, "Entreguei.")])
    terminal = await runner.build_bot_step_runner(db=FakeDB(), ai_service=ai)(_job())
    assert ai.textos[1] == completion.NUDGE_TEXT
    assert terminal["extra_metadata"]["bot_step"]["inferred"] is False


@pytest.mark.asyncio
async def test_nunca_entrega_vira_parcial_montada_pelo_codigo(monkeypatch):
    fs = FakeStore(); fs.install(monkeypatch)
    ai = FakeAI(fs, [(False, "Pronto."), (False, "Já entreguei acima.")])
    terminal = await runner.build_bot_step_runner(db=FakeDB(), ai_service=ai)(_job())
    meta = terminal["extra_metadata"]
    assert terminal["status"] == "completed" and meta["bot_step"]["inferred"] is True
    assert meta["entrega"]["fatos"] and meta["entrega"]["relatorio"] == "Montei o PDF."
    assert meta["files"][0]["file_id"] == "f1"


@pytest.mark.asyncio
async def test_job_aberto_na_filha_espera_antes_de_decidir(monkeypatch):
    fs = FakeStore(); fs.install(monkeypatch)
    fs.open_jobs = [[{"id": "j", "title": "neo_bash longo", "kind": "sandbox_task"}], []]
    ai = FakeAI(fs, [(True, "Comecei, te aviso quando terminar.")])
    terminal = await runner.build_bot_step_runner(db=FakeDB(), ai_service=ai)(_job())
    assert "waiting" in fs.statuses and terminal["status"] == "completed"
    assert len(ai.textos) == 1  # esperou o job; não cobrou


@pytest.mark.asyncio
async def test_sem_nada_para_entregar_falha_e_diz_o_porque(monkeypatch):
    fs = FakeStore(); fs.install(monkeypatch)
    fs.files, fs.last_reply = [], None
    ai = FakeAI(fs, [(False, "Parei este turno aqui."), (False, "Parei este turno aqui.")])
    terminal = await runner.build_bot_step_runner(db=FakeDB(), ai_service=ai)(_job())
    assert terminal["status"] == "failed" and fs.statuses[-1] == "failed"
    assert terminal["result_summary"].startswith("Não consegui terminar à parte")
    assert not ai.preferences.calls
