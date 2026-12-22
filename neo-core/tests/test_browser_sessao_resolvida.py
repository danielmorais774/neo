"""A sessão do navegador do servidor é decidida no código (sessão 5f497ad4, 28/11).

"Detalha as tarefas do Campus": o cérebro mandou como `session` o job_id da
leitura anterior. O nome virou um perfil NOVO no container: aba vazia, sem login,
sem credencial, e a tarefa falhou dizendo "não há sessão do Campus". A anterior
tinha rodado na `user-default`, logada e parada na home do Campus.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from core.jobs.executor import JobToolExecutor

CONVERSA = UUID("5f497ad4-ee93-484f-b295-2c666c6facb6")
LEITURA = UUID("d722d6c1-6637-42e7-b03a-df2c921840ad")


class _FakeDB:
    def __init__(self, jobs=None, falas=None) -> None:
        self.jobs = jobs or []
        self.falas = falas or []
        self.criados = []

    async def list_agent_jobs(self, user_id, *, statuses=None, limit=20, kind=None):
        vivos = [j for j in self.jobs if not statuses or j.status in statuses]
        return [j for j in vivos if kind is None or j.kind == kind][:limit]

    async def create_agent_job(self, job):
        if getattr(job, "id", None) is None:
            job.id = uuid4()
        self.criados.append(job)
        return job

    async def fetch_session_messages(self, session_id, limit=6, roles=None):
        return [
            SimpleNamespace(content=f, created_at=datetime.utcnow(), extra_metadata={})
            for f in self.falas
        ]


def _leitura_do_campus(conversa=CONVERSA):
    return SimpleNamespace(
        id=LEITURA, kind="browser", status="completed", session_id=conversa,
        created_at=datetime.utcnow() - timedelta(minutes=2),
        spec_json={"task": "Acesse o Campus…", "session": "user-default",
                   "credentials": ["campus aurora"]},
    )


def _executor(*, jobs=None, falas=None, mensagem=""):
    return JobToolExecutor(
        db=_FakeDB(jobs, falas),
        job_manager=SimpleNamespace(poke=lambda: None),
        user_id=uuid4(),
        session_id=CONVERSA,
        user_message=mensagem,
    )


@pytest.fixture(autouse=True)
def _ligado(monkeypatch):
    from shared.config import get_settings

    monkeypatch.setattr(get_settings(), "browser_agent_enabled", True, raising=False)
    monkeypatch.setattr(get_settings(), "browser_default_session", "user-default", raising=False)


# ── o caso: job_id no lugar do nome ──────────────────────────────────────────


@pytest.mark.asyncio
async def test_job_id_como_sessao_roda_na_sessao_daquela_tarefa_com_o_login_dela():
    ex = _executor(jobs=[_leitura_do_campus()], mensagem="sim")
    r = await ex._browser_task({
        "task": "Retomar a sessão do Campus e listar os nomes das seis tarefas pendentes.",
        "title": "Detalhar tarefas pendentes no Campus",
        "session": str(LEITURA),
    })
    assert r["ok"] and r["session"] == "user-default"
    spec = ex.db.criados[-1].spec_json
    assert spec["session"] == "user-default"
    assert spec["credentials"] == ["campus aurora"]
    assert "aviso_sessao" not in r


@pytest.mark.asyncio
async def test_comeco_do_job_id_tambem_aponta_a_tarefa():
    ex = _executor(jobs=[_leitura_do_campus()])
    assert (await ex._sessao_do_navegador("d722d6c1"))[:2] == ("user-default", ex.db.jobs[0])


@pytest.mark.asyncio
async def test_login_de_tarefa_de_outra_conversa_nao_vem_junto():
    """A nota da credencial manda o agente direto para o site dela: numa tarefa nova, desviaria."""
    ex = _executor(jobs=[_leitura_do_campus(conversa=uuid4())])
    await ex._browser_task({"task": "Liste as tarefas.", "title": "t", "session": str(LEITURA)})
    spec = ex.db.criados[-1].spec_json
    assert spec["session"] == "user-default" and "credentials" not in spec


@pytest.mark.asyncio
async def test_credencial_mandada_pelo_cerebro_vence_a_herdada():
    ex = _executor(jobs=[_leitura_do_campus()])
    await ex._browser_task({"task": "Liste.", "title": "t", "session": str(LEITURA),
                            "credentials": "outro-login"})
    assert ex.db.criados[-1].spec_json["credentials"] == ["outro-login"]


@pytest.mark.asyncio
async def test_id_que_nao_e_de_tarefa_nenhuma_vai_para_o_padrao_e_avisa():
    ex = _executor(jobs=[])
    r = await ex._browser_task({"task": "Liste.", "title": "t", "session": str(uuid4())})
    assert r["session"] == "user-default"
    assert "parece um id" in r["aviso_sessao"]


# ── nomes ─────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("pedida", [None, "", "user-default", "  user-default "])
async def test_sem_nome_ou_o_padrao_fica_no_padrao(pedida):
    assert await _executor()._sessao_do_navegador(pedida) == ("user-default", None, None)


@pytest.mark.asyncio
async def test_nome_que_ninguem_usou_nem_pediu_vira_o_padrao_com_aviso():
    """O nome do site solto não é pedido de sessão separada."""
    ex = _executor(falas=["Entra no Campus pelo seu navegador interno e lista as tarefas"])
    sessao, _, aviso = await ex._sessao_do_navegador("campus")
    assert sessao == "user-default" and "não existe" in aviso


@pytest.mark.asyncio
async def test_nome_ja_usado_por_tarefa_dele_continua_valendo():
    antiga = SimpleNamespace(id=uuid4(), kind="browser", status="completed", session_id=uuid4(),
                             created_at=datetime.utcnow(), spec_json={"session": "trabalho"})
    assert await _executor(jobs=[antiga])._sessao_do_navegador("trabalho") == ("trabalho", None, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("fala, nome", [
    ("abre numa sessão separada chamada trabalho e entra no github", "trabalho"),
    ("usa o perfil teste pra isso", "teste"),
    ("faz isso na sessão 'faculdade'", "faculdade"),
    ("cria uma sessão nova chamada conta dois", "conta_dois"),
])
async def test_sessao_nova_so_quando_ele_pede_pelo_nome(fala, nome):
    ex = _executor(falas=[fala])
    assert await ex._sessao_do_navegador(nome) == (nome, None, None)


@pytest.mark.asyncio
async def test_sem_banco_nome_desconhecido_vira_o_padrao():
    ex = JobToolExecutor(db=None, job_manager=None, user_id=uuid4(), session_id=None)
    sessao, apontada, aviso = await ex._sessao_do_navegador("qualquer")
    assert sessao == "user-default" and apontada is None and aviso
