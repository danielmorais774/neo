"""Volta longa e rotina genérica (docs/presence-attention-plan.md §20, V0 e V1)."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from core.attention import composer as cp
from core.attention import gatekeeper as gk
from core.attention.policy import ContactPolicy
from core.presence.routine_store import clean_phrase

from tests.test_attention_f3 import NOW, NOW_LOCAL, TZ, _item, _sit, bom_dia  # noqa: F401 (fixture)

ROOT = Path(__file__).resolve().parents[1]


# ── porteiro ────────────────────────────────────────────────────────────────


def test_volta_longa_sem_assunto_fica_calada():
    d = gk.decide(_sit(long_return_due=True))
    assert not d.speak and d.reason == "long_return:no_subject" and d.trigger == gk.LONG_RETURN


def test_volta_longa_fala_com_qualquer_assunto():
    # item abaixo do limiar da volta comum (30 < 40) já é assunto na volta longa
    small = _item(30, source="routine", trigger="arrival")
    assert gk.decide(_sit(items=(small,))).reason == "below_threshold"
    d = gk.decide(_sit(long_return_due=True, items=(small,)))
    assert d.speak and d.trigger == gk.LONG_RETURN and d.item_ids == (small.id,)
    # assunto que não é item (trabalho, uso de app: V2/V3)
    assert gk.decide(_sit(long_return_due=True, topics=1)).speak


def test_volta_longa_respeita_janela_silencio_ocupado_e_orcamento():
    item = (_item(45, source="routine", trigger="arrival"),)
    assert gk.decide(_sit(long_return_due=True, items=item, policy=ContactPolicy(mode="stealth"))).reason == "stealth"
    assert gk.decide(_sit(long_return_due=True, items=item, presence="busy", busy=("fullscreen",))).reason \
        == "busy:fullscreen"
    recent = (NOW - timedelta(minutes=10),)
    assert gk.decide(_sit(long_return_due=True, items=item, contacts=recent)).reason == "budget:gap"


def test_bom_dia_ganha_da_volta_longa_e_volta_longa_pode_ser_voz():
    d = gk.decide(_sit(greeting_due=True, long_return_due=True))
    assert d.trigger == gk.FIRST_OF_DAY
    d = gk.decide(_sit(long_return_due=True, topics=1, policy=ContactPolicy(mode="voice")))
    assert d.mode == "voice" and d.downgrade is None


def test_volta_longa_devida():
    at = NOW - timedelta(minutes=2)
    kw = dict(min_away_min=40, max_delay_min=20)
    assert gk.long_return_due(at, 45 * 60, [], NOW, **kw)
    assert not gk.long_return_due(at, 39 * 60, [], NOW, **kw), "fora menos de 40 min"
    assert not gk.long_return_due(at, None, [], NOW, **kw)
    assert not gk.long_return_due(NOW - timedelta(minutes=25), 3600, [], NOW, **kw), "passou do prazo"
    spoke = [gk.PastContact(ts=NOW - timedelta(minutes=1), trigger="arrival")]
    assert not gk.long_return_due(at, 3600, spoke, NOW, **kw), "já falou depois da volta"
    before = [gk.PastContact(ts=NOW - timedelta(hours=2), trigger="arrival")]
    assert gk.long_return_due(at, 3600, before, NOW, **kw)


# ── redator ─────────────────────────────────────────────────────────────────


def test_abertura_nao_repete_em_sequencia():
    seen: list[str] = []
    for k in range(6):
        when = NOW_LOCAL + timedelta(hours=k)
        op = cp.pick_opener("light", seen, when)
        assert op in cp.OPENERS["light"]
        assert not seen or op != seen[-1]
        seen.append(op)
    assert set(seen[:4]) == set(cp.OPENERS["light"]), "as 4 aparecem antes de repetir"
    assert cp.pick_opener("none", [], NOW_LOCAL) is None
    assert cp.opener_text("w2", NOW_LOCAL.replace(hour=20)) == "Boa noite!"


def test_template_da_volta_longa_e_conversa_sem_lista():
    routine = {"source": "routine", "title": "almoço", "ref_json": {"activity": "almoço", "phrase": "o almoço"}}
    a = {"source": "notification", "title": "Pesquisa de notebooks", "line": "Pronta."}
    b = {"source": "notification", "title": "Portwatch", "line": "XCL subiu."}
    f = cp.Facts(trigger="long_return", now_local=NOW_LOCAL, greeting="light", opener="l2", items=[routine, a, b])
    text, spoken = cp.template(f)
    assert text == "Opa! Como foi o almoço? Enquanto isso: Pesquisa de notebooks: Pronta, e mais 1 coisa."
    assert text.count("?") == 1 and "•" not in text and "\n" not in text and spoken == text
    only = cp.Facts(trigger="long_return", now_local=NOW_LOCAL, greeting="warm", opener="w3", items=[a])
    assert cp.template(only)[0] == "Que bom que voltou! Enquanto isso: Pesquisa de notebooks: Pronta."


def test_redator_recusa_texto_robotico_e_pergunta_demais():
    f = cp.Facts(trigger="long_return", now_local=NOW_LOCAL, greeting="light", opener="l1",
                 items=[{"source": "notification", "title": "X", "line": "ok"}])
    banned = ("bem-vindo de volta", "•")

    def run(reply):
        async def llm(system, user):
            return reply
        return asyncio.run(cp.compose(f, llm=llm, timeout_s=2, max_chars=600, banned=banned))

    assert run("Bem-vindo de volta! X terminou.")[2] == "template:format"
    assert run("E aí! • X terminou")[2] == "template:format"
    # sem rotina nem notícias, não há o que perguntar: nem "tudo bem?"
    assert run("E aí, tudo bem? O X terminou.")[2] == "template:format"
    assert run("E aí! O X terminou enquanto você tava fora.")[2] == "llm"


def test_marcas_roboticas_padrao_pegam_as_variantes():
    from shared.ajustes import Attention

    banned = tuple(Attention().composer_banned)
    f = cp.Facts(trigger="long_return", now_local=NOW_LOCAL, items=[{"source": "notification", "title": "X"}])

    def run(reply):
        async def llm(system, user):
            return reply
        return asyncio.run(cp.compose(f, llm=llm, timeout_s=2, max_chars=600, banned=banned))[2]

    assert run("Bem-vindo... não, não posso dizer isso. O X terminou.") == "template:format"
    assert run("Bem-vinda de volta! O X terminou.") == "template:format"
    assert run("Oi! Chegou uma notificação: o X terminou.") == "template:format"
    assert run("Oi! A notificação de teste do X chegou.") == "llm", "citar o título do item é ok"
    assert run("Oi! O X terminou. Quer que eu te lembre depois?") == "template:format"


def test_perguntas_que_cabem_vem_dos_fatos():
    routine = {"source": "routine", "title": "aula", "ref_json": {"phrase": "a aula"}}
    item = {"source": "notification", "title": "X"}
    lr = dict(trigger="long_return", now_local=NOW_LOCAL)
    assert cp.questions_allowed(cp.Facts(items=[item], **lr)) == 0
    assert cp.questions_allowed(cp.Facts(items=[routine, item], **lr)) == 1
    assert cp.questions_allowed(cp.Facts(trigger="first_of_day", now_local=NOW_LOCAL, news={"topics": 3})) == 1
    assert cp.questions_allowed(cp.Facts(trigger="first_of_day", now_local=NOW_LOCAL)) == 0


def test_fatos_do_redator_sao_genericos_e_completos():
    import json

    routine = {"source": "routine", "title": "aula", "ref_json": {"activity": "aula", "phrase": "a aula"}}
    f = cp.Facts(trigger="long_return", now_local=NOW_LOCAL, greeting="warm", away_min=190,
                 recent=["E aí! A pesquisa terminou."], items=[routine])
    data = json.loads(cp._facts_json(f))
    # O tempo fora só escolhe o tom (código): o redator não recebe, para não comentar.
    assert data["greeting"] == "warm" and "away_min" not in data and data["max_questions"] == 1
    assert data["routine_return"]["phrase"] == "a aula" and data["items"] == []
    assert data["recent"] == ["E aí! A pesquisa terminou."]


def test_prompt_e_codigo_sem_perfil_de_ninguem():
    """§20.6: nada no código da atenção/rotina supõe a vida de uma pessoa específica."""
    pattern = re.compile(r"academia|treino|workout|perna|go treinos|forms|cpf", re.IGNORECASE)
    files = [*ROOT.glob("core/attention/*.py"), *ROOT.glob("core/presence/*.py"),
             *ROOT.glob("modules/attention/*.py"), ROOT / "skills/contato/SKILL.md"]
    hits = [f"{p.name}: {m.group(0)}" for p in files for m in pattern.finditer(p.read_text())]
    assert hits == []


def test_frase_da_rotina_so_com_artigo():
    assert clean_phrase("o almoço", "almoço") == "o almoço"
    assert clean_phrase("", "A aula de inglês") == "a aula de inglês"
    assert clean_phrase("almoço", "almoço") == ""
    assert clean_phrase("", "escola") == ""


# ── de ponta a ponta (dublês do bom dia) ────────────────────────────────────


def _sem_seguradas(monkeypatch, release) -> None:
    async def none(db, ids):
        return []
    monkeypatch.setattr(release, "_held_notifications", none)


def _volta(state, away_min: float) -> None:
    ts = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    state["snap"] = {"state": "active", "busy": [], "first_of_day": None,
                     "last_arrival": {"kind": "arrival", "ts": ts, "away_for_s": away_min * 60}}


def test_volta_longa_com_rotina_sai_num_contato_so(bom_dia, monkeypatch):  # noqa: F811
    _sem_seguradas(monkeypatch, bom_dia.release)
    _volta(bom_dia.state, 47)
    bom_dia.state["items"] = [{
        "id": uuid4(), "source": "routine", "urgency": 40, "trigger": "arrival", "title": "almoço", "line": "",
        "ref_json": {"activity": "almoço", "phrase": "o almoço"}, "hold_reason": None,
    }]
    cid = asyncio.run(bom_dia.release.release_if_due(bom_dia.db, uuid4(), arrived=True, cause="presence"))
    assert cid is not None
    (rec,) = bom_dia.state["recorded"]
    assert rec["trigger"] == "long_return"
    assert "away=47min" in rec["decision_reason"] and "opener=l" in rec["decision_reason"]
    (msg,) = bom_dia.state["pushed"]
    assert "Como foi o almoço?" in msg["body"] and msg["body"].count("?") == 1


def test_volta_longa_sem_nada_fica_calada_e_volta_curta_tambem(bom_dia):  # noqa: F811
    _volta(bom_dia.state, 58)
    assert asyncio.run(bom_dia.release.release_if_due(bom_dia.db, uuid4(), arrived=True)) is None
    _volta(bom_dia.state, 25)
    assert asyncio.run(bom_dia.release.release_if_due(bom_dia.db, uuid4(), arrived=True)) is None
    assert bom_dia.state["pushed"] == []


def test_volta_longa_nao_repete_a_abertura_do_ultimo_contato(bom_dia, monkeypatch):  # noqa: F811
    _sem_seguradas(monkeypatch, bom_dia.release)
    _volta(bom_dia.state, 50)
    item = {"id": uuid4(), "source": "notification", "urgency": 45, "trigger": "any", "title": "Pesquisa",
            "line": "Pronta.", "hold_reason": "presence:away"}
    bom_dia.state["items"] = [item]
    first_op = cp.pick_opener("light", [], datetime.now(timezone.utc).astimezone(TZ))
    bom_dia.state["contacts"] = [{"trigger": "long_return", "text": "x",
                                  "decision_reason": f"long_return; opener={first_op}",
                                  "created_at": datetime.now(timezone.utc) - timedelta(hours=3)}]
    asyncio.run(bom_dia.release.release_if_due(bom_dia.db, uuid4(), arrived=True))
    (rec,) = bom_dia.state["recorded"]
    assert f"opener={first_op}" not in rec["decision_reason"]
