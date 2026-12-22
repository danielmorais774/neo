"""G10 — o vigia do merge."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from core.suporte import estados
from core.suporte.merge import MergeIndisponivel, api_do_pr, build_vigia_de_merge
from db.models.agent_job import AgentJob

PR = "https://github.com/danielmorais774/forno-azul-demo/pull/4"
REMOTO = "github.com/danielmorais774/forno-azul-demo"
FICHA = {"classe": "bug", "regra": "R2", "resumo": "R$ 80 paga entrega.", "esperado": "grátis", "atual": "R$ 8"}


def _chamado(estado=estados.PR_ABERTO, pr=PR):
    return AgentJob(
        kind="chamado", title="x", status="completed", user_id=uuid.uuid4(),
        spec_json={"uid": "1", "de": "Maria Silva <c@x.test>", "assunto": "Entrega"},
        extra_metadata={"chamado": {"estado": estado, "ficha": FICHA, "pr_url": pr, "voltas": 0, "historico": []}},
    )


class _Db:
    def __init__(self, *jobs):
        self.jobs = list(jobs)

    async def list_agent_jobs(self, user_id=None, *, kind=None, limit=50, **_):
        return self.jobs

    async def update_agent_job(self, job_id, **campos):
        j = next(x for x in self.jobs if x.id == job_id)
        for k, v in campos.items():
            setattr(j, k, v)


class _Store:
    def __init__(self, kind="token"):
        self.kind = kind

    async def resolve(self, rotulo):
        return SimpleNamespace(kind=self.kind), "ghp_segredo"


def _montar(db, visto, *, cred="github-x", kind="token", habilitado=True):
    enviados, avisos, consultas = [], [], []

    async def enviar(a, c):
        enviados.append((a, c))
        return {"para": "s+equipe@x.test", "message_id": "<m>"}

    async def avisar(ch, t):
        avisos.append(t)

    async def consultar(url, token):
        consultas.append((url, token))
        return visto

    cfg = SimpleNamespace(suporte=SimpleNamespace(habilitado=habilitado, github_credencial=cred, repo_remoto=REMOTO))
    v = build_vigia_de_merge(db=db, get_store=lambda: _Store(kind), ajustes=lambda: cfg,
                             enviar_equipe=enviar, avisar=avisar, consultar=consultar)
    return v, enviados, avisos, consultas


def test_o_token_so_vai_para_o_repositorio_configurado():
    assert api_do_pr(PR, REMOTO) == "https://api.github.com/repos/danielmorais774/forno-azul-demo/pulls/4"
    for ruim in ("https://github.com/outro/repo/pull/4", "https://evil.test/danielmorais774/forno-azul-demo/pull/4", "x"):
        with pytest.raises(MergeIndisponivel):
            api_do_pr(ruim, REMOTO)


@pytest.mark.asyncio
async def test_merge_visto_manda_o_email_resolve_e_avisa_uma_vez():
    c = _chamado()
    v, enviados, avisos, consultas = _montar(_Db(c), {"estado": "mergeado", "merged_at": "2026-11-21T21:42:00Z"})
    assert await v() == 1
    assert consultas[0][1] == "ghp_segredo" and "/pulls/4" in consultas[0][0]
    assert "2026-11-21T21:42:00Z" in enviados[0][1] and "Daniel confirmou" not in enviados[0][1]
    info = c.extra_metadata["chamado"]
    assert info["estado"] == estados.RESOLVIDO and info["merge_visto_em"] and info["equipe_avisada"]["para"]
    assert "Não conferi o site" in avisos[0]
    assert await v() == 0 and len(enviados) == 1          # resolvido não é olhado de novo


@pytest.mark.asyncio
async def test_pr_aberto_nao_faz_nada():
    c = _chamado()
    v, enviados, avisos, _ = _montar(_Db(c), {"estado": "aberto", "merged_at": ""})
    assert await v() == 0 and not enviados and c.extra_metadata["chamado"]["estado"] == estados.PR_ABERTO


@pytest.mark.asyncio
async def test_pr_fechado_sem_merge_volta_para_a_ficha():
    c = _chamado()
    v, enviados, avisos, _ = _montar(_Db(c), {"estado": "fechado", "merged_at": ""})
    assert await v() == 1 and not enviados
    assert c.extra_metadata["chamado"]["estado"] == estados.FICHA_PRONTA and "sem merge" in avisos[0]


@pytest.mark.asyncio
async def test_email_que_falha_deixa_para_a_proxima_varredura():
    c = _chamado()
    v, _, avisos, _ = _montar(_Db(c), {"estado": "mergeado", "merged_at": "t"})

    async def quebra(a, b):
        raise RuntimeError("smtp")

    v = build_vigia_de_merge(
        db=_Db(c), get_store=lambda: _Store(), ajustes=lambda: SimpleNamespace(suporte=SimpleNamespace(
            habilitado=True, github_credencial="g", repo_remoto=REMOTO)),
        enviar_equipe=quebra, avisar=lambda *a: None, consultar=lambda u, t: _async({"estado": "mergeado", "merged_at": "t"}),
    )
    assert await v() == 0 and c.extra_metadata["chamado"]["estado"] == estados.PR_ABERTO


async def _async(x):
    return x


@pytest.mark.asyncio
@pytest.mark.parametrize("kw", [{"habilitado": False}, {"cred": ""}, {"kind": "email"}])
async def test_desligado_ou_credencial_errada_nao_consulta(kw):
    c = _chamado()
    v, enviados, _, consultas = _montar(_Db(c), {"estado": "mergeado", "merged_at": "t"}, **kw)
    assert await v() == 0 and not consultas and not enviados


@pytest.mark.asyncio
async def test_pr_de_outro_repositorio_nao_recebe_o_token():
    c = _chamado(pr="https://github.com/outro/repo/pull/9")
    v, enviados, _, consultas = _montar(_Db(c), {"estado": "mergeado", "merged_at": "t"})
    assert await v() == 0 and not consultas and not enviados
