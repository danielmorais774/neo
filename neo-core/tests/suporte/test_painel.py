"""Sessão 50586620: a ficha foi entregue numa conversa de maio e o Neo não sabia do chamado."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from core.suporte import estados
from core.suporte.painel import bloco_para_o_cerebro, listar, sessao_do_desktop
from db.models.agent_job import AgentJob

AGORA = datetime(2026, 11, 21, 20, 53)


class Db:
    def __init__(self, sessoes=None, jobs=()):
        self.sessoes = sessoes or {}
        self.jobs = list(jobs)
        self.servicos: list = []

    async def get_active_session(self, user_id=None, service="neo-desktop"):
        self.servicos.append(service)
        return self.sessoes.get(service)

    async def list_agent_jobs(self, user_id=None, *, kind=None, limit=20, **_):
        return [j for j in self.jobs if j.kind == kind][:limit]


def _sessao(nome, minutos_atras):
    return SimpleNamespace(id=nome, user_id=None, last_activity_at=AGORA - timedelta(minutes=minutos_atras))


@pytest.mark.asyncio
async def test_a_conversa_do_tauri_vence_a_legada_mais_velha():
    # o caso da sessão 50586620: a legada era de maio, mas `neo-desktop` era o único filtro
    db = Db({"neo-desktop": _sessao("maio", 60 * 24 * 190), "neo-desktop-tauri": _sessao("agora", 1)})
    assert (await sessao_do_desktop(db)).id == "agora"
    assert set(db.servicos) == {"neo-desktop", "neo-desktop-tauri"}


@pytest.mark.asyncio
async def test_sem_tauri_cai_na_legada_e_sem_nenhuma_e_none():
    assert (await sessao_do_desktop(Db({"neo-desktop": _sessao("velha", 5)}))).id == "velha"
    assert await sessao_do_desktop(Db()) is None


def _chamado(estado, assunto="Cobraram entrega", minutos=0, **info):
    return AgentJob(
        kind="chamado", title="x", status="completed", created_at=AGORA - timedelta(minutes=minutos),
        spec_json={"assunto": assunto, "de": "Maria <m@c.test>"},
        extra_metadata={"chamado": {"estado": estado, "ficha": {"classe": "bug", "regra": "R2"}, **info}},
    )


@pytest.mark.asyncio
async def test_listar_traz_o_status_e_o_proximo_passo_mais_novo_primeiro():
    db = Db(jobs=[
        _chamado(estados.ENCERRADO, "velho", minutos=500),
        _chamado(estados.FICHA_PRONTA, "novo", minutos=1),
        _chamado(estados.AGUARDANDO_MERGE, "com PR", minutos=50, pr_url="https://github.com/a/b/pull/5",
                 revisoes=[{"resultado": "aprovado"}]),
    ])
    todos = await listar(db)
    assert [c["assunto"] for c in todos] == ["novo", "com PR", "velho"]
    assert todos[0]["espera_o_daniel"] and "abre a correção" in todos[0]["proximo_passo"]
    assert todos[1]["pr"].endswith("/pull/5") and todos[1]["ultima_revisao"] == "aprovado"
    assert [c["assunto"] for c in await listar(db, abertos=True)] == ["novo", "com PR"]


@pytest.mark.asyncio
async def test_bloco_do_cerebro_poe_quem_espera_o_daniel_na_frente_e_some_sem_chamado_aberto():
    db = Db(jobs=[_chamado(estados.CODANDO, "andando", minutos=1), _chamado(estados.FICHA_PRONTA, "esperando", minutos=9)])
    bloco = await bloco_para_o_cerebro(db)
    assert "CHAMADOS DE SUPORTE ABERTOS" in bloco and "chamado_listar" in bloco
    linhas = [l for l in bloco.splitlines() if l.startswith("- ")]
    assert "esperando" in linhas[0] and "andando" in linhas[1]
    assert "m@c.test" not in bloco
    assert await bloco_para_o_cerebro(Db(jobs=[_chamado(estados.RESOLVIDO)])) == ""


@pytest.mark.asyncio
async def test_bloco_nunca_derruba_o_turno():
    class Quebrado(Db):
        async def list_agent_jobs(self, *a, **k):
            raise RuntimeError("banco")
    assert await bloco_para_o_cerebro(Quebrado()) == ""


@pytest.mark.asyncio
async def test_tool_chamado_listar_no_executor():
    from core.jobs.executor import JobToolExecutor
    ex = object.__new__(JobToolExecutor)
    ex.db = Db(jobs=[_chamado(estados.FICHA_PRONTA, "novo")])
    r = await ex._chamado_listar({})
    assert r["ok"] and r["esperando_o_daniel"] == 1 and r["chamados"][0]["estado"] == estados.FICHA_PRONTA
    ex.db = Db()
    assert (await ex._chamado_listar({"abertos": False}))["chamados"] == []


def test_server_tool_de_chamado_so_ve_as_tools_de_chamado(monkeypatch):
    """Sessão 66084720: com o catálogo inteiro o agente abriu um browser_task no GitHub."""
    from core.jobs.tools import JOB_TOOLS
    from modules.desktop.ai_service import AIService

    falso = SimpleNamespace(
        agent=SimpleNamespace(tool_registry=SimpleNamespace(get_all=lambda: list(JOB_TOOLS))),
        _claude_code_available=lambda: True,
    )
    familia = {"chamado_abrir", "chamado_listar", "chamado_fechar", "chamado_revisar", "chamado_ajustar"}
    for escolhida in familia:
        nomes = {t.name for t in AIService._server_tool_toolset(falso, escolhida)}
        assert nomes == familia, escolhida
    outro = {t.name for t in AIService._server_tool_toolset(falso, "job_list")}
    assert "browser_task" in outro and "chamado_abrir" in outro


# ── fai_20261209_529d: o chamado mora no bloco dele no #geral ────────────

@pytest.mark.asyncio
async def test_bloco_do_contexto_so_traz_os_chamados_do_dono_da_conversa():
    dono, outro = uuid.uuid4(), uuid.uuid4()
    meu = _chamado(estados.FICHA_PRONTA, assunto="meu")
    meu.user_id = dono
    alheio = _chamado(estados.FICHA_PRONTA, assunto="de outro usuário")
    alheio.user_id = outro
    na_fila = _chamado(estados.TRIANDO, assunto="ainda sem dono")
    bloco = await bloco_para_o_cerebro(Db(jobs=[meu, alheio, na_fila]), dono)
    assert "meu" in bloco and "ainda sem dono" in bloco and "de outro usuário" not in bloco
    assert "#geral" in bloco


@pytest.mark.asyncio
async def test_descartado_nao_entra_no_contexto():
    assert await bloco_para_o_cerebro(Db(jobs=[_chamado(estados.DESCARTADO)])) == ""


@pytest.mark.asyncio
async def test_sessao_do_chamado_e_o_bloco_dele_e_o_dono_vem_do_desktop(monkeypatch):
    from core.suporte.painel import sessao_do_chamado

    dono = uuid.uuid4()
    pedidos = []

    async def session_for(store, user_id, block, **kw):
        pedidos.append((user_id, block))
        return "bloco"

    monkeypatch.setattr("core.channels.store.ChannelStore.session_for", session_for)
    sessao = SimpleNamespace(id="conversa-aberta", user_id=dono, last_activity_at=AGORA)
    chamado = _chamado(estados.RECEBIDO, assunto="Cupom\n  não  vale")
    assert await sessao_do_chamado(Db({"neo-desktop-tauri": sessao}), chamado) == (dono, "bloco")
    [(u, b)] = pedidos
    assert u == dono and b.channel == "geral" and b.key == f"chamado:{chamado.id}"
    assert b.title == "Chamado: Cupom não vale" and "chamado" in b.keywords


@pytest.mark.asyncio
async def test_sessao_do_chamado_sem_dono_nao_abre_bloco():
    from core.suporte.painel import sessao_do_chamado

    assert await sessao_do_chamado(Db(), _chamado(estados.RECEBIDO)) == (None, None)


def test_aviso_poe_na_ilha_so_o_que_espera_o_daniel_numa_linha_curta():
    from core.suporte.painel import aviso

    espera = aviso(estados.FICHA_PRONTA, "Chamado novo · Bug (R2): " + "x " * 200)
    assert espera["classe"] == "awaits_owner"
    ilha = espera["ilha"]
    assert len(ilha["text"]) <= 160 and ilha["text"].endswith("…") and ilha["icon"] == "suporte"
    assert 4 <= ilha["hold_s"] <= 9
    anda = aviso(estados.CODANDO, "o coder está corrigindo")
    assert anda == {"classe": "result"}
