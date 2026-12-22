"""O rótulo que o cérebro escreve não precisa ser o do cofre (sessão aa812a4d, 28/11).

O cofre tinha `campus aurora`; três tarefas pediram `campus`, `campus` e
`campus-aurora`. A busca exata falhou nas três: sem login, sem o endereço do
site, e o agente foi adivinhar onde fica o Campus.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from core.credentials.browser import build_browser_credentials
from core.credentials.resolver import achar
from core.jobs.executor import JobToolExecutor
from tests.test_vault_typed import _FakeStore, _info

CAMPUS = _info("campus aurora", "password",
               {"username": "u1", "domain": "https://campus.aurora.edu.br/"},
               "Login de acesso do portal campus aurora")
LINKEDIN = _info("linkedin-do-neo", "password", {"username": "neo@x.com", "domain": "linkedin.com"})
NEO_APP = _info("sistema-demo.exemplo.app · neo@x.com · Neo 12/11", "password",
                {"username": "neo@x.com", "domain": "sistema-demo.exemplo.app"})
COFRE = [CAMPUS, LINKEDIN, NEO_APP]


@pytest.mark.parametrize(
    "pedido",
    ["campus aurora", "campus", "campus-aurora", "Campus Aurora", "CAMPUS_aurora",
     "campus.aurora.edu.br", "login do campus", "aurora"],
)
def test_os_jeitos_de_pedir_o_mesmo_login(pedido):
    assert achar(pedido, COFRE)[0] is CAMPUS


@pytest.mark.parametrize("pedido", ["gmail", "banco", "", "cofre", "login"])
def test_pedido_que_nao_e_de_ninguem_nao_escolhe(pedido):
    assert achar(pedido, COFRE)[0] is None


def test_dois_candidatos_nao_escolhe_e_diz_quais():
    outro = _info("campus antigo", "password", {"username": "u2", "domain": "campus.aurora.edu.br"})
    achada, candidatos = achar("campus", [*COFRE, outro])
    assert achada is None and set(candidatos) == {"campus aurora", "campus antigo"}


@pytest.mark.asyncio
async def test_navegador_do_servidor_recebe_login_e_endereco_com_rotulo_aproximado():
    store = _FakeStore([(CAMPUS, "s3nh4"), (LINKEDIN, "x")])
    creds = await build_browser_credentials(store, ["campus-aurora"])
    assert list(creds.sensitive_data) == ["*.campus.aurora.edu.br"]
    assert creds.sites == ["campus.aurora.edu.br"]
    assert "https://campus.aurora.edu.br/" in " ".join(creds.notes)
    assert not creds.problems


@pytest.mark.asyncio
async def test_despacho_reescreve_o_rotulo_ou_recusa_com_a_lista():
    ex = JobToolExecutor(db=None, job_manager=None, user_id=uuid4(), session_id=uuid4(),
                         credential_store=_FakeStore([(i, "s") for i in COFRE]))
    assert await ex._rotulos_do_cofre(["campus-aurora"]) == (["campus aurora"], None)
    _, recusa = await ex._rotulos_do_cofre(["gmail"])
    assert recusa["ok"] is False and "campus aurora" in recusa["error"]


# ── herança de contexto só na mesma conversa ───────────────────────────────


@pytest.mark.asyncio
async def test_tarefa_anterior_de_outra_conversa_nao_entra_no_prompt(tmp_path, monkeypatch):
    import httpx

    from core.jobs.runner_browser import build_browser_runner
    from tests.test_browser_runner_diagnosis import _FakeDB, _client_devolvendo, _job

    pedidos = []
    Base = _client_devolvendo({"ok": True, "success": True, "final_result": "ok"})

    class _Cliente(Base):
        async def post(self, url, json=None):
            pedidos.append(json)
            return await super().post(url, json=json)

    monkeypatch.setattr(httpx, "AsyncClient", _Cliente)
    from datetime import datetime, timedelta

    for mesma in (False, True):
        db = _FakeDB()
        job = _job(db)
        job.created_at = datetime.utcnow()
        anterior = SimpleNamespace(
            id=uuid4(), kind="browser", spec_json={"session": "user-default"},
            session_id=job.session_id if mesma else uuid4(),
            created_at=job.created_at - timedelta(minutes=3),
        )

        async def _listar(user_id, limit=20, _a=anterior):
            return [_a]

        db.list_agent_jobs = _listar
        await build_browser_runner(db=db, base_url="http://x", trace_dir=str(tmp_path))(job)
        assert pedidos[-1]["carry_over"] is mesma
