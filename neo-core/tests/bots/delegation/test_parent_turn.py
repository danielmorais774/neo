"""O lado do pai no turno de canal: porta → briefing → etapa ou pergunta (§4.1)."""

from __future__ import annotations

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from core.bots.self import store
from core.bots.self.brief import ParentMessage

PEDIDO = "monta um documento pdf sobre a primeira revolucao industrial em 4 paginas no maximo"
DECISAO = SimpleNamespace(intent=SimpleNamespace(value="cognitive"), onde="sandbox", tool_name=None, skill_hint=None)


def _modo(monkeypatch, mode):
    from shared import ajustes as mod

    base = mod.ajustes()
    novo = base.model_copy(update={"delegation": base.delegation.model_copy(update={"mode": mode})})
    monkeypatch.setattr(mod, "ajustes", lambda: novo)


class _Sessions:
    def __init__(self):
        self.salvas = []

    async def add_message(self, **kw):
        self.salvas.append(kw)


def _svc(monkeypatch, planner_raw):
    from core.bots.self import brief
    from modules.desktop.ai_service import AIService

    svc = AIService.__new__(AIService)
    svc.db, svc.llm, svc.sessions = object(), object(), _Sessions()
    svc.job_manager = SimpleNamespace(poked=0)
    svc.job_manager.poke = lambda: setattr(svc.job_manager, "poked", svc.job_manager.poked + 1)
    svc.bg = []
    svc._spawn_bg = lambda coro, name: svc.bg.append((coro, name))

    async def llm(system, user, max_tokens, temperature):
        svc.ultimo_prompt = user
        return planner_raw

    monkeypatch.setattr(brief, "llm_for_role", lambda db, router, role=brief.ROLE: llm)
    return svc


@pytest.fixture
def banco(monkeypatch):
    marcas, criados = [], []

    async def running_count(db, u):
        return 0

    async def parent_window(db, sid, *, limit, exclude_id):
        return [ParentMessage("m-antiga", "assistant", "Use tópicos curtos e uma linha do tempo no fim.", None)]

    async def parent_search(db, sid, text, *, limit, exclude_ids):
        return []

    async def parent_files(db, sid, limit=20):
        return []

    async def messages_by_ids(db, ids):
        return [ParentMessage(i, "assistant", "Use tópicos curtos e uma linha do tempo no fim.", None) for i in ids]

    async def mark_user_message(db, mid, key, value):
        marcas.append(value)

    async def create(db, **kw):
        criados.append(kw)
        return store.Created(run_id=uuid4(), step_id=uuid4(), child_session_id=uuid4(), job_id=uuid4())

    for nome, fn in dict(running_count=running_count, parent_window=parent_window, parent_search=parent_search,
                         parent_files=parent_files, messages_by_ids=messages_by_ids,
                         mark_user_message=mark_user_message, create=create).items():
        monkeypatch.setattr(store, nome, fn)
    return SimpleNamespace(marcas=marcas, criados=criados)


async def _rodar(svc, metadata=None, route=None):
    route = {"rule": "R6"} if route is None else route
    sid = uuid4()
    plan = await svc._delegation_plan(channel_route=route, user_id=uuid4(), sid=sid,
                                      saved_msg=SimpleNamespace(id=uuid4()), user_message=PEDIDO,
                                      decision=DECISAO, metadata=metadata or {"channel": "geral"})
    saidas = []
    if plan is not None:
        async for r in svc._delegate_turn(plan, sid=sid, user_id=uuid4(), saved_msg=None,
                                          metadata=metadata or {"channel": "geral"}, channel_route=route,
                                          decision=DECISAO):
            saidas.append(r)
    return plan, saidas


@pytest.mark.asyncio
async def test_on_abre_a_filha_e_responde_andamento_sem_llm(monkeypatch, banco):
    _modo(monkeypatch, "on")
    svc = _svc(monkeypatch, json.dumps({"task": "Monte um PDF de até 4 páginas sobre a 1ª Revolução Industrial, "
                                                "em tópicos curtos com linha do tempo.", "refs": ["m1"],
                                        "unresolved": []}))
    plan, saidas = await _rodar(svc)
    assert plan is not None and banco.criados
    filha = banco.criados[0]["child_message"]
    assert PEDIDO in filha and "linha do tempo" in filha and "step_deliver" in filha
    final = saidas[-1]
    assert final.is_final and final.message.startswith("Vou fazer à parte:")
    assert final.metadata["jobs"][0]["kind"] == "bot_step"
    salva = svc.sessions.salvas[0]
    assert salva["metadata"]["tool_trace"][0]["async_job"] is True
    assert svc.job_manager.poked == 1


@pytest.mark.asyncio
async def test_briefing_sem_referente_pergunta_e_a_filha_nao_nasce(monkeypatch, banco):
    _modo(monkeypatch, "on")
    svc = _svc(monkeypatch, json.dumps({"task": "", "refs": [], "unresolved": ["qual forma: tópicos ou relatório?"]}))
    plan, saidas = await _rodar(svc)
    assert not banco.criados
    assert saidas[-1].message == "Antes de começar: qual forma: tópicos ou relatório?"


@pytest.mark.asyncio
async def test_sombra_mede_em_segundo_plano_e_o_turno_segue_no_pai(monkeypatch, banco):
    _modo(monkeypatch, "shadow")
    svc = _svc(monkeypatch, json.dumps({"task": "Monte o PDF.", "refs": [], "unresolved": []}))
    plan, saidas = await _rodar(svc)
    assert plan is None and not saidas and len(svc.bg) == 1
    await svc.bg[0][0]  # a medida roda e grava, sem criar nada
    assert not banco.criados and banco.marcas and banco.marcas[-1]["measure_only"] is True


@pytest.mark.asyncio
async def test_sombra_com_o_icone_a_parte_delega(monkeypatch, banco):
    _modo(monkeypatch, "shadow")
    svc = _svc(monkeypatch, json.dumps({"task": "Monte o PDF de 4 páginas.", "refs": [], "unresolved": []}))
    plan, saidas = await _rodar(svc, metadata={"channel": "geral", "delegate_pick": "force"})
    assert banco.criados and saidas[-1].message.startswith("Vou fazer à parte")


@pytest.mark.asyncio
async def test_off_fora_do_canal_e_falha_do_planejador_ficam_no_pai(monkeypatch, banco):
    _modo(monkeypatch, "off")
    svc = _svc(monkeypatch, "{}")
    assert (await _rodar(svc))[0] is None and not banco.marcas
    _modo(monkeypatch, "on")
    svc = _svc(monkeypatch, "{}")
    plan = await svc._delegation_plan(channel_route=None, user_id=None, sid=uuid4(), saved_msg=None,
                                      user_message=PEDIDO, decision=DECISAO, metadata={})
    assert plan is None
    svc = _svc(monkeypatch, "não sei")  # planejador sem JSON
    assert (await _rodar(svc))[0] is None and not banco.criados
    assert banco.marcas[-1]["brief"]["error"]


@pytest.mark.asyncio
async def test_prefixo_a_parte_forca_mesmo_na_sombra_e_sai_do_pedido(monkeypatch, banco):
    _modo(monkeypatch, "shadow")
    svc = _svc(monkeypatch, json.dumps({"task": "Resuma o artigo.", "refs": [], "unresolved": []}))
    sid = uuid4()
    texto = "à parte, resume esse artigo para mim"
    dec = SimpleNamespace(intent=SimpleNamespace(value="cognitive"), onde="nenhum", tool_name=None, skill_hint=None)
    plan = await svc._delegation_plan(channel_route={"rule": "R6"}, user_id=uuid4(), sid=sid,
                                      saved_msg=SimpleNamespace(id=uuid4()), user_message=texto,
                                      decision=dec, metadata={"channel": "geral"})
    assert plan is not None and plan.text == "resume esse artigo para mim"
    assert plan.title == "resume esse artigo para mim"
