"""F3 do presence/atenção: porteiro, redator, bom dia, rotina, turno do Neo (docs/presence-attention-plan.md §18)."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from core.attention import composer as cp
from core.attention import gatekeeper as gk
from core.attention.facts import parse_summary
from core.attention.policy import ContactPolicy
from core.attention.when import Window as PolicyWindow
from core.presence import routine as rt
from core.presence import turns

TZ = ZoneInfo("America/Fortaleza")
NOW = datetime(2026, 11, 25, 13, 0, tzinfo=timezone.utc)  # 10:00 em Fortaleza, quarta
NOW_LOCAL = NOW.astimezone(TZ)


def _sit(**kw) -> gk.Situation:
    base = dict(trigger=gk.ARRIVAL, presence="active", now=NOW, now_local=NOW_LOCAL, policy=ContactPolicy())
    base.update(kw)
    return gk.Situation(**base)


def _item(urgency=45, source="notification", trigger="any", **kw) -> gk.Item:
    return gk.Item(id=kw.pop("id", uuid4()), source=source, urgency=urgency, trigger=trigger, **kw)


# ── porteiro ────────────────────────────────────────────────────────────────


def test_janela_silencio_e_ausencia_seguram_antes_de_tudo():
    win = PolicyWindow(id="w1", days=("wed",), start="09:00", end="11:00", label="foco")
    urgent = (_item(99),)
    assert gk.decide(_sit(policy=ContactPolicy(windows=[win]), items=urgent)).reason == "window:foco"
    assert gk.decide(_sit(policy=ContactPolicy(mode="stealth"), items=urgent)).reason == "stealth"
    assert gk.decide(_sit(presence="away", items=urgent)).reason == "presence:away"
    # nem o bom dia fura
    assert not gk.decide(_sit(presence="away", greeting_due=True)).speak


def test_ocupado_so_o_urgente_e_mudo():
    d = gk.decide(_sit(presence="busy", busy=("mic:us.zoom.xos",), items=(_item(60),)))
    assert not d.speak and d.reason == "busy:mic:us.zoom.xos"
    urgent, normal = _item(96), _item(60)
    d = gk.decide(_sit(presence="busy", items=(urgent, normal)))
    assert d.speak and d.muted and d.mode == "text" and d.item_ids == (urgent.id,)


def test_turno_do_neo_e_ocupado():
    d = gk.decide(_sit(in_turn=True, trigger=gk.TICK, items=(_item(60),)))
    assert not d.speak and d.reason == "busy:neo_turn"


def test_bom_dia_fala_sempre_mesmo_sem_nada_na_fila():
    d = gk.decide(_sit(trigger=gk.ARRIVAL, greeting_due=True))
    assert d.speak and d.trigger == gk.FIRST_OF_DAY and d.item_ids == ()


def test_item_pequeno_nao_abre_contato_mas_pega_carona():
    small, big = _item(30, source="routine"), _item(45)
    assert gk.decide(_sit(items=(small,))).reason == "below_threshold"
    d = gk.decide(_sit(items=(small, big)))
    assert d.speak and d.item_ids == (big.id, small.id)


def test_item_de_chegada_e_de_manha_so_no_gatilho_deles():
    reminder = _item(90, source="reminder", trigger="arrival")
    morning = _item(40, source="news", trigger="morning")
    assert not gk.decide(_sit(trigger=gk.TICK, items=(reminder, morning))).speak
    assert gk.decide(_sit(trigger=gk.TICK, items=(reminder,), arrived_since_contact=True)).item_ids == (reminder.id,)
    assert gk.decide(_sit(trigger=gk.ARRIVAL, items=(reminder, morning))).item_ids == (reminder.id,)
    assert set(gk.decide(_sit(greeting_due=True, items=(reminder, morning))).item_ids) == {reminder.id, morning.id}


def test_orcamento_segura_o_proativo_mas_nao_o_devido():
    recent = (NOW - timedelta(minutes=10),)
    routine = _item(40, source="routine", trigger="arrival")
    assert gk.decide(_sit(items=(routine,), contacts=recent)).reason == "budget:gap"
    two = (NOW - timedelta(minutes=50), NOW - timedelta(minutes=40))
    assert gk.decide(_sit(items=(routine,), contacts=two)).reason == "budget:hour"
    many = tuple(NOW - timedelta(hours=h + 1) for h in range(8))
    assert gk.decide(_sit(items=(routine,), contacts=many)).reason == "budget:day"
    # resultado de tarefa segurado é push adiado: sai na hora, como na F2
    assert gk.decide(_sit(items=(routine, _item(45)), contacts=recent)).speak
    # o bom dia não conta orçamento
    assert gk.decide(_sit(greeting_due=True, contacts=many)).speak


def test_voice_so_na_chegada_e_no_bom_dia():
    voice = ContactPolicy(mode="voice")
    assert gk.decide(_sit(policy=voice, items=(_item(),))).mode == "voice"
    d = gk.decide(_sit(policy=voice, trigger=gk.BREAK, items=(_item(),)))
    assert d.mode == "text" and d.downgrade == "trigger:break"
    win = PolicyWindow(id="w", days=("wed",), start="09:00", end="11:00", scope="voice", label="reunião")
    d = gk.decide(_sit(policy=ContactPolicy(mode="voice", windows=[win]), items=(_item(),)))
    assert d.mode == "text" and d.downgrade == "window_voice:reunião"
    d = gk.decide(_sit(policy=voice, presence="unknown", items=(_item(),)))
    assert d.mode == "text" and d.downgrade == "presence:unknown"


def test_bom_dia_devido():
    first = gk.FirstOfDay(ts=NOW - timedelta(minutes=5))
    kw = dict(tz=TZ, max_delay_min=120)
    assert gk.greeting_due(first, [], NOW, **kw)
    assert not gk.greeting_due(None, [], NOW, **kw)
    assert not gk.greeting_due(gk.FirstOfDay(ts=first.ts, late=True), [], NOW, **kw)
    assert not gk.greeting_due(first, [], NOW + timedelta(hours=3), **kw)
    given = gk.PastContact(ts=NOW - timedelta(minutes=4), trigger=gk.FIRST_OF_DAY)
    assert not gk.greeting_due(first, [given], NOW, **kw)
    simulated = gk.PastContact(ts=NOW - timedelta(minutes=4), trigger=gk.FIRST_OF_DAY, simulated=True)
    assert gk.greeting_due(first, [simulated], NOW, **kw), "simulação não consome o bom dia"
    yesterday = gk.FirstOfDay(ts=NOW - timedelta(days=1))
    assert not gk.greeting_due(yesterday, [], NOW, tz=TZ, max_delay_min=5000)


def test_chegou_depois_do_ultimo_contato():
    c = [gk.PastContact(ts=NOW - timedelta(minutes=30), trigger="arrival")]
    assert gk.arrived_since(NOW - timedelta(minutes=5), c)
    assert not gk.arrived_since(NOW - timedelta(minutes=40), c)
    assert gk.arrived_since(NOW, [])
    assert not gk.arrived_since(None, [])


# ── redator ─────────────────────────────────────────────────────────────────


def _facts(**kw) -> cp.Facts:
    base = dict(trigger="first_of_day", now_local=NOW_LOCAL)
    base.update(kw)
    return cp.Facts(**base)


def test_template_do_bom_dia():
    f = _facts(
        name="Daniel", news={"topics": 18, "audio_s": 295},
        routine=[{"activity": "academia", "start": "12:00", "end": "14:00", "detail": "Perna"}],
        items=[{"source": "notification", "title": "Pesquisa pronta", "line": "Terminei.",
                "hold_reason": "presence:away"}],
    )
    text, spoken = cp.template(f)
    first, *rest = text.splitlines()
    assert first == ("Bom dia, Daniel! As notícias de hoje estão prontas (18 assuntos, 5 min de áudio). "
                     "Quer ouvir? Hoje: academia das 12:00 às 14:00 (Perna).")
    assert rest == ["Guardei pra você:", "• Pesquisa pronta: Terminei."]
    assert "•" not in spoken and spoken.endswith("Guardei pra você: Pesquisa pronta: Terminei.")
    assert cp.template(_facts(now_local=NOW_LOCAL.replace(hour=14)))[0] == "Boa tarde!"


def test_template_pergunta_da_rotina_e_generica():
    item = {"source": "routine", "title": "aula de inglês", "line": "",
            "ref_json": {"activity": "aula de inglês", "phrase": "a aula de inglês"}}
    assert cp.template(_facts(trigger="arrival", items=[item]))[0] == "E aí, como foi a aula de inglês?"
    # sem a frase com artigo, o código não adivinha "o"/"a": não nomeia
    bare = {"source": "routine", "title": "academia", "ref_json": {"activity": "academia"}}
    assert cp.template(_facts(trigger="arrival", items=[bare]))[0] == "E aí, como foi lá?"
    # bom dia com a volta de uma rotina: a oferta das notícias deixa de ser pergunta
    text, _ = cp.template(_facts(news={"topics": 3}, items=[item]))
    assert text.count("?") == 1 and "já estão prontas" in text


def test_template_fim_de_turno_e_silencio():
    it = {"source": "notification", "title": "Pesquisa", "line": "ok", "hold_reason": "neo_turn"}
    assert cp.template(_facts(trigger="break", items=[it]))[0].startswith("Chegou enquanto eu respondia:")
    it2 = dict(it, hold_reason="stealth")
    assert cp.template(_facts(trigger="tick", items=[it2]))[0].startswith("Enquanto você estava no modo silencioso:")


def test_redator_cai_no_template_quando_falha():
    f = _facts(news={"topics": 3})

    async def slow(system, user):
        await asyncio.sleep(1)
        return "x"

    async def broken(system, user):
        raise RuntimeError("402")

    async def chatty(system, user):
        return "x" * 900

    async def good(system, user):
        assert "news" in user and "first_of_day" in user
        return "Bom dia! As notícias de hoje já estão prontas, quer ouvir?"

    run = lambda llm, **kw: asyncio.run(cp.compose(f, llm=llm, timeout_s=kw.get("t", 2), max_chars=600))
    assert run(slow, t=0.05)[2] == "template:timeout"
    assert run(broken)[2] == "template:error"
    assert run(chatty)[2] == "template:format"
    assert run(None)[2] == "template"
    text, spoken, how = run(good)
    assert how == "llm" and text == spoken == "Bom dia! As notícias de hoje já estão prontas, quer ouvir?"


def test_resumo_do_job_de_noticias():
    assert parse_summary("24 fontes, 18 tópicos, áudio de 295s") == {"topics": 18, "audio_s": 295}
    assert parse_summary("23 fontes, 18 tópicos, áudio de 294s, 1 falha(s)")["topics"] == 18
    assert parse_summary(None) == {}


# ── rotina ──────────────────────────────────────────────────────────────────


def _gym() -> rt.Routine:
    sched = rt.Schedule(activity="academia", days=("mon", "tue", "wed", "thu", "fri"), start="12:00",
                        end="14:00", place="Go Treinos")
    members = (rt.Member("mon", "Peito e Tríceps"), rt.Member("tue", "Costas e Bíceps"),
               rt.Member("tue", "Antebraço e Punho"), rt.Member("wed", "Perna"))
    return rt.Routine(entity_id="e1", name="Plano de treino de academia", schedule=sched, members=members)


def test_janelas_do_dia_com_o_treino_do_dia():
    tue = rt.windows_for_day([_gym()], date(2026, 11, 24), TZ)
    assert len(tue) == 1 and tue[0].detail == "Costas e Bíceps + Antebraço e Punho"
    assert tue[0].as_fact()["start"] == "12:00" and tue[0].as_fact()["end"] == "14:00"
    assert rt.windows_for_day([_gym()], date(2026, 11, 29), TZ) == []  # domingo


def test_voltou_da_academia():
    wed = rt.windows_for_day([_gym()], date(2026, 11, 25), TZ)
    at = lambda h, m=0: datetime(2026, 11, 25, h, m, tzinfo=TZ)
    hit = rt.returned_from(at(11, 50), at(14, 10), wed, slack_min=45, min_cover=0.5)
    assert hit is not None and hit.detail == "Perna"
    assert rt.returned_from(at(11, 50), at(13, 20), wed, slack_min=45, min_cover=0.5) is not None
    # saiu 13h30 e voltou 14h05: cobriu só 25% da janela
    assert rt.returned_from(at(13, 30), at(14, 5), wed, slack_min=45, min_cover=0.5) is None
    # voltou muito depois (17h): não é "da academia"
    assert rt.returned_from(at(11, 50), at(17, 0), wed, slack_min=45, min_cover=0.5) is None


def test_sono_atravessa_a_meia_noite_e_foco_e_ativo():
    sleep = rt.Routine("s", "Sono", rt.Schedule("dormir", tuple(rt.DAYS), "23:00", "07:00", kind="sleep"))
    focus = rt.Routine("f", "Foco", rt.Schedule("foco", ("wed",), "09:00", "11:00", kind="focus"))
    wins = rt.windows_around([sleep, focus], NOW, TZ)
    assert rt.active(wins, NOW, "focus").activity == "foco"
    night = datetime(2026, 11, 25, 2, 0, tzinfo=TZ)
    assert rt.active(rt.windows_around([sleep], night, TZ), night, "sleep") is not None


def test_horario_invalido_nao_vira_rotina():
    assert rt.Schedule.from_value({"days": ["mon"], "start": "25:00", "end": "26:00"}) is None
    assert rt.Schedule.from_value({"days": [], "start": "12:00", "end": "14:00"}) is None
    assert rt.Schedule.from_value("12h") is None
    s = rt.Schedule.from_value({"days": ["mon"], "start": "12:00", "end": "14:00", "kind": "xx"},
                               fallback_activity="Academia")
    assert s.kind == "out" and s.activity == "Academia"
    assert rt.weekday_code("monday") == "mon" and rt.weekday_code("Terça-feira") == "tue"


def test_planner_nao_grava_horario_de_rotina():
    from core.pks.reserved_guard import reserved_violation

    op = SimpleNamespace(field={"key": "schedule", "entity": {"name": "Plano de treino de academia"}},
                         entity=None, relation=None)
    assert reserved_violation(op) == "reserved_field:schedule"


# ── turno do Neo ────────────────────────────────────────────────────────────


def test_turno_em_andamento_com_teto():
    turns.reset()
    u = uuid4()
    t = turns.started(u)
    assert turns.in_turn(u, max_min=10)
    assert not turns.in_turn(u, max_min=10, now=__import__("time").monotonic() + 601)
    turns.ended(u, t)
    assert not turns.in_turn(u, max_min=10)


def test_portao_no_meio_do_turno_segura_resultado_mas_nao_o_card():
    from core.attention.gate import decide

    p = ContactPolicy()
    assert decide("result", "active", p, NOW, NOW_LOCAL, in_turn=True).reason == "neo_turn"
    assert decide("awaits_owner", "active", p, NOW, NOW_LOCAL, in_turn=True).push
    assert decide("realtime", "active", p, NOW, NOW_LOCAL, in_turn=True).push


# ── o bom dia de ponta a ponta (dublês) ─────────────────────────────────────


class _Db:
    def __init__(self):
        self.saved, self.created, self.updated = [], [], []
        self.session = SimpleNamespace(id=uuid4(), extra_metadata={"x": 1})

    async def save_message(self, **kw):
        self.saved.append(kw)

    async def create_notification(self, **kw):
        self.created.append(kw)
        return SimpleNamespace(id=uuid4(), created_at=datetime(2026, 11, 25, 9, 0))

    async def get_conversation_session(self, sid):
        return self.session

    async def update_session(self, sess):
        self.updated.append(dict(sess.extra_metadata))


@pytest.fixture
def bom_dia(monkeypatch):
    from core.attention import release as release_mod
    from core.notifications import delivery as delivery_mod

    # Contato na conversa do desktop (o destino no #geral é de tests/channels).
    monkeypatch.setattr(release_mod, "_channels_on", lambda: False)

    db = _Db()
    state: dict = {"policy": ContactPolicy(), "contacts": [], "pushed": [], "recorded": []}
    monkeypatch.setattr(delivery_mod, "attention_mode", lambda: "on")

    class _Store:
        def __init__(self, _db):
            pass

        async def load(self, uid, fresh=False):
            return state["policy"]

    class _Tracker:
        async def snapshot(self, db, uid, now=None):
            if state.get("snap"):
                return state["snap"]
            ts = datetime.now(timezone.utc).isoformat()
            return {"state": "active", "busy": [], "first_of_day": {"ts": ts, "late": False},
                    "last_arrival": {"kind": "first_of_day", "ts": ts, "away_for_s": 36000}}

    async def pending_items(db, uid, *, triggers, now):
        return list(state.get("items", []))

    async def recent_contacts(db, uid, *, since):
        return state["contacts"]

    async def record_contact(db, uid, **kw):
        state["recorded"].append(kw)
        return uuid4()

    async def mark_delivered(*a, **k):
        return None

    async def push_now(db, uid, notif, *, broker=None, devices=True):
        state["pushed"].append(notif)
        return 1

    async def news(db, uid, now, *, tz, day_starts_h):
        return {"topics": 18, "audio_s": 295, "at": "06:02"}

    async def no_routines(db, uid, fresh=False):
        return []

    async def name(db, uid):
        return "Daniel"

    async def sessao(db, uid):
        return db.session

    monkeypatch.setattr("core.attention.policy.PolicyStore", _Store)
    monkeypatch.setattr("core.presence.tracker.get_tracker", lambda: _Tracker())
    monkeypatch.setattr("core.attention.queue.pending_items", pending_items)
    monkeypatch.setattr("core.attention.queue.recent_contacts", recent_contacts)
    monkeypatch.setattr("core.attention.queue.record_contact", record_contact)
    monkeypatch.setattr("core.attention.queue.mark_delivered", mark_delivered)
    monkeypatch.setattr("core.attention.facts.news_today", news)
    monkeypatch.setattr("core.attention.facts.first_name", name)
    monkeypatch.setattr("core.presence.routine_store.routines", no_routines)
    monkeypatch.setattr(delivery_mod, "push_now", push_now)
    monkeypatch.setattr("core.suporte.painel.sessao_do_desktop", sessao)
    monkeypatch.setattr(release_mod, "_ctx", {"db": None, "broker": None, "llm_router": None})
    turns.reset()
    return SimpleNamespace(db=db, state=state, release=release_mod)


def test_bom_dia_oferece_as_noticias_com_botao_e_arma_a_skill(bom_dia):
    cid = asyncio.run(bom_dia.release.release_if_due(bom_dia.db, uuid4(), arrived=True, cause="presence"))
    assert cid is not None
    (msg,) = bom_dia.state["pushed"]
    assert msg["body"].split(",")[0] in ("Bom dia", "Boa tarde", "Boa noite")
    assert "Quer ouvir?" in msg["body"]
    assert [a["action_type"] for a in msg["actions"]] == ["attention_news"], "sem item, sem 'Depois'"
    assert "attention_voice" not in msg["payload"]
    (rec,) = bom_dia.state["recorded"]
    assert rec["trigger"] == "first_of_day" and "news" in rec["decision_reason"]
    assert bom_dia.db.updated[-1]["active_skill"] == {"name": "noticias", "turns_left": 2}
    assert bom_dia.db.saved[0]["metadata"]["attention_trigger"] == "first_of_day"


def test_bom_dia_em_voice_leva_a_fala_e_nao_repete(bom_dia):
    bom_dia.state["policy"] = ContactPolicy(mode="voice")
    asyncio.run(bom_dia.release.release_if_due(bom_dia.db, uuid4(), arrived=True, cause="presence"))
    (msg,) = bom_dia.state["pushed"]
    assert msg["payload"]["attention_voice"]["text"].startswith(msg["body"].split("!")[0])
    # já foi dado hoje: a próxima volta não cumprimenta de novo
    bom_dia.state["contacts"] = [{"trigger": "first_of_day", "decision_reason": "first_of_day",
                                  "created_at": datetime.now(timezone.utc)}]
    assert asyncio.run(bom_dia.release.release_if_due(bom_dia.db, uuid4(), arrived=True)) is None


def test_bom_dia_simulado_nao_consome_o_de_verdade(bom_dia):
    asyncio.run(bom_dia.release.release_if_due(bom_dia.db, uuid4(), arrived=True, cause="simulate",
                                               force_trigger="first_of_day"))
    (rec,) = bom_dia.state["recorded"]
    assert rec["decision_reason"].startswith("simulated; first_of_day")
    past = gk.PastContact(ts=NOW, trigger="first_of_day", simulated=True)
    assert gk.greeting_due(gk.FirstOfDay(ts=NOW - timedelta(minutes=1)), [past], NOW, tz=TZ, max_delay_min=120)


# ── tool da rotina ──────────────────────────────────────────────────────────


def test_routine_set_valida_em_codigo(monkeypatch):
    from modules.attention import AttentionToolExecutor

    calls = []

    async def set_schedule(db, uid, **kw):
        calls.append(kw)
        return "Plano de treino de academia", rt.Schedule(kw["activity"], tuple(kw["days"]), kw["start"],
                                                           kw["end"], kw["kind"]), False

    monkeypatch.setattr("core.presence.routine_store.set_schedule", set_schedule)
    ex = AttentionToolExecutor(db=object())
    ex.set_context(uuid4())
    out = asyncio.run(ex.execute("routine_set", {"activity": "academia", "when": "seg a sex das 12h às 14h"}))
    assert out["ok"] and out["rotina"] == "Plano de treino de academia" and out["faixa"] == "seg a sex, 12:00–14:00"
    assert calls[0]["days"] == ["mon", "tue", "wed", "thu", "fri"] and calls[0]["kind"] == "out"
    assert not asyncio.run(ex.execute("routine_set", {"activity": "academia", "when": "seg a sex"}))["ok"]
    assert not asyncio.run(ex.execute("routine_set", {"activity": "academia", "when": "às 12h"}))["ok"]
    assert not asyncio.run(ex.execute("routine_set", {"activity": "x", "when": "das 12h às 14h",
                                                      "kind": "nap"}))["ok"]
    assert len(calls) == 1
