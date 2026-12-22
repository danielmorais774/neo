"""Retomada do trabalho na volta longa (docs/presence-attention-plan.md §20.5, V3)."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

from core.attention import composer as cp
from core.attention import work as wk

from tests.test_attention_f3 import bom_dia  # noqa: F401 (fixture)

TZ = ZoneInfo("America/Fortaleza")
NOW_LOCAL = datetime(2026, 11, 26, 14, 30, tzinfo=TZ)
MAC = [
    {"fonte": "claude_code", "titulo": "Commit de todas as mudanças", "projeto": "neo", "change": "last_driven", "minutos": 55},
    {"fonte": "antigravity", "titulo": "Zion Project MCP Skill Integration", "projeto": "zion", "change": "running", "minutos": 1},
    {"fonte": "claude_code", "titulo": "Temas da Notch Island", "projeto": "neo", "change": "finished", "minutos": 30},
    {"fonte": "claude_code", "titulo": "", "change": "finished"},
    {"fonte": "x", "titulo": "lixo", "change": "inventado"},
]


def test_escolhe_terminou_depois_rodando_depois_onde_parou():
    got = wk.pick(MAC, max_n=2)
    assert [(w["change"], w["source"]) for w in got] == [("finished", "Claude Code"), ("running", "Antigravity")]
    assert len(wk.pick(MAC, max_n=5)) == 3, "sem título e change desconhecido caem"
    assert wk.pick(MAC, max_n=0) == [] and wk.pick(None, max_n=2) == []


def test_nota_do_motivo_nunca_leva_titulo():
    n = wk.note(wk.pick(MAC, max_n=3))
    assert n == "work=finished:1,last_driven:1,running:1" and "Temas" not in n


def test_template_cita_as_sessoes_e_pergunta_so_sem_rotina():
    work = wk.pick(MAC, max_n=2)
    f = cp.Facts(trigger="long_return", now_local=NOW_LOCAL, greeting="light", opener="l2", work=work,
                 before_leave={"minutes": 80, "apps": [{"name": "VS Code", "minutes": 70}]})
    assert cp.template(f)[0] == (
        "Opa! A sessão “Temas da Notch Island” (Claude Code) terminou enquanto você tava fora. "
        "A sessão “Zion Project MCP Skill Integration” (Antigravity) ainda tá rodando."
    ), "a sessão ganha do app (é mais específica)"
    # mesmo estado = uma frase; com item, a pergunta vai para o fim
    two = [dict(w, change="running") for w in work]
    item = {"source": "notification", "title": "Pesquisa", "line": "Pronta."}
    f3 = cp.Facts(trigger="long_return", now_local=NOW_LOCAL, greeting="light", opener="l3", work=two, items=[item])
    assert cp.template(f3)[0] == (
        "Oi de novo! As sessões “Temas da Notch Island” (Claude Code) e “Zion Project MCP Skill Integration” "
        "(Antigravity) ainda tão rodando. Enquanto isso: Pesquisa: Pronta."
    )
    assert cp.questions_allowed(f) == 0
    data = json.loads(cp._facts_json(f))
    assert data["before_leave"] is None and data["work"][0]["change"] == "finished"
    routine = {"source": "routine", "title": "almoço", "ref_json": {"phrase": "o almoço"}}
    f2 = cp.Facts(trigger="long_return", now_local=NOW_LOCAL, greeting="light", opener="l2",
                  work=wk.pick(MAC[:1], max_n=1), items=[routine])
    text = cp.template(f2)[0]
    assert text == "Opa! Como foi o almoço? Você estava na conversa “Commit de todas as mudanças” (Claude Code)."
    assert text.count("?") == 1


def test_volta_longa_sem_fila_cita_a_sessao(bom_dia, monkeypatch):  # noqa: F811
    async def work_since(snap, departure, cfg):
        return wk.pick(MAC, max_n=1)

    monkeypatch.setattr(bom_dia.release, "_work_since", work_since)
    arrival = datetime.now(timezone.utc) - timedelta(minutes=1)
    bom_dia.state["snap"] = {"state": "active", "busy": [], "first_of_day": None,
                             "last_arrival": {"kind": "arrival", "ts": arrival.isoformat(), "away_for_s": 50 * 60}}
    assert asyncio.run(bom_dia.release.release_if_due(bom_dia.db, uuid4(), arrived=True)) is not None
    (rec,) = bom_dia.state["recorded"]
    assert rec["trigger"] == "long_return" and "work=finished:1" in rec["decision_reason"]
    assert "Temas da Notch Island" not in rec["decision_reason"]
    (msg,) = bom_dia.state["pushed"]
    assert "“Temas da Notch Island”" in msg["body"]


def test_pergunta_ao_mac_presente_e_engole_falha(monkeypatch):
    from core.attention import release
    from core.notifications.device_control import DeviceOffline

    calls = []

    class _B:
        def __init__(self, fail=False):
            self.fail = fail

        async def request(self, device_id, action, args=None, timeout=0):
            calls.append((device_id, action, args, timeout))
            if self.fail:
                raise DeviceOffline("fora")
            return {"ok": True, "result": {"foto": True, "sessoes": MAC}}

    cfg = SimpleNamespace(work_max=2, work_timeout_s=5.0)
    dep = datetime(2026, 11, 26, 16, 0, tzinfo=timezone.utc)
    snap = {"devices": {"ipad": "away", "mac-1": "active"}}
    monkeypatch.setattr("core.notifications.device_control.get_device_control_broadcaster", lambda: _B())
    got = asyncio.run(release._work_since(snap, dep, cfg))
    assert [w["change"] for w in got] == ["finished", "running"]
    assert calls[0] == ("mac-1", "trabalho.retomada", {"since_ms": int(dep.timestamp() * 1000)}, 5.0)
    monkeypatch.setattr("core.notifications.device_control.get_device_control_broadcaster", lambda: _B(fail=True))
    assert asyncio.run(release._work_since(snap, dep, cfg)) == []
    assert asyncio.run(release._work_since({"devices": {"mac-1": "away"}}, dep, cfg)) == []
    assert asyncio.run(release._work_since(snap, dep, SimpleNamespace(work_max=0, work_timeout_s=5))) == []


def test_app_sem_tarefa_nao_autoriza_pergunta_de_retomada():
    f = cp.Facts(trigger="long_return", now_local=NOW_LOCAL, opener="l2",
                 before_leave={"apps": [{"name": "Editor", "minutes": 27}]})
    assert cp.template(f)[0] == "Opa! Antes de sair, você estava usando Editor."
    assert cp.questions_allowed(f) == 0

    async def llm(system, user):
        assert json.loads(user)["max_questions"] == 0
        return "Opa! Você estava no Editor. Quer continuar daí?"

    assert asyncio.run(cp.compose(f, llm=llm, timeout_s=2, max_chars=600))[2] == "template:format"


def test_retomada_exige_conversa_identificada_na_pergunta():
    f = cp.Facts(trigger="long_return", now_local=NOW_LOCAL, opener="l2",
                 work=[{"source": "Assistente", "title": "Revisar relatório", "change": "last_driven"}])

    def run(reply):
        async def llm(system, user):
            assert json.loads(user)["resume_question"] == 'Quer retomar a conversa “Revisar relatório”?'
            return reply
        return asyncio.run(cp.compose(f, llm=llm, timeout_s=2, max_chars=600))

    assert cp.questions_allowed(f) == 1
    text, _, how = run("Opa! Você estava no Assistente. Quer continuar daí?")
    assert how == "template:resume_question"
    assert text.endswith('Quer retomar a conversa “Revisar relatório”?')
    assert run('Opa! Quer retomar a conversa “Revisar relatório”?')[2] == "llm"
    # Duas conversas anteriores não dão um alvo único para a pergunta.
    f.work.append({"source": "Assistente", "title": "Outro relatório", "change": "last_driven"})
    assert cp.questions_allowed(f) == 0
    assert "?" not in cp.template(f)[0]
