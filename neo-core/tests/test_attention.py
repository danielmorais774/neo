"""F2 do presence-attention: portão, fila, política de contato e a volta.

docs/presence-attention-plan.md §5–§6. O que importa aqui é o que é decidido EM
CÓDIGO: a faixa que o parser entende (nunca aproximada), a ordem das guardas do
portão, o planner do PKS barrado nos campos reservados, o "off" idêntico ao envio
de antes, e a volta que entrega o resultado inteiro em silêncio.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from core.attention import gate as gate_mod
from core.attention import release as release_mod
from core.attention.policy import ContactPolicy, policy_from_fields
from core.attention.when import (
    Window, WhenError, describe_window, in_window, is_always, parse_until, parse_window, window_end,
)
from core.notifications import delivery as delivery_mod

TZ = ZoneInfo("America/Fortaleza")


def local(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=TZ)


# ── when.py ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("frase, esperado", [
    ("de 22h às 7h", {"days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"], "start": "22:00", "end": "07:00"}),
    ("seg a sex das 12h às 14h", {"days": ["mon", "tue", "wed", "thu", "fri"], "start": "12:00", "end": "14:00"}),
    ("dias úteis das 9:30 às 11", {"days": ["mon", "tue", "wed", "thu", "fri"], "start": "09:30", "end": "11:00"}),
    ("fim de semana", {"days": ["sat", "sun"], "start": "00:00", "end": "24:00"}),
    ("sexta a segunda de 23h à meia-noite", {"days": ["mon", "fri", "sat", "sun"], "start": "23:00", "end": "24:00"}),
    ("terça e quinta das 2 às 4 da tarde", {"days": ["tue", "thu"], "start": "02:00", "end": "16:00"}),
    ("entre 13h e 14h30", {"days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"], "start": "13:00", "end": "14:30"}),
])
def test_faixas_que_o_parser_entende(frase, esperado):
    assert parse_window(frase) == esperado


@pytest.mark.parametrize("frase", ["de noite", "às 22h", "das 10h às 10h", "quando eu estiver dormindo", "às 25h e 3h"])
def test_frase_sem_faixa_clara_e_erro_nunca_aproximacao(frase):
    with pytest.raises(WhenError):
        parse_window(frase)


def test_janela_que_vira_a_meia_noite():
    w = Window(id="w1", days=("mon", "tue", "wed", "thu", "fri"), start="22:00", end="07:00")
    assert in_window(w, local(2026, 11, 24, 23, 0))          # terça 23h
    assert in_window(w, local(2026, 11, 25, 6, 59))          # quarta 6h59 (noite de terça)
    assert not in_window(w, local(2026, 11, 25, 7, 0))
    assert in_window(w, local(2026, 11, 29, 3, 0)) is False  # domingo 3h: sábado não está na lista
    assert in_window(w, local(2026, 11, 28, 3, 0))           # sábado 3h: noite de sexta
    assert window_end(w, local(2026, 11, 24, 23, 0)) == local(2026, 11, 25, 7, 0)
    assert describe_window(w) == "seg a sex, 22:00–07:00"
    assert is_always(("mon", "tue", "wed", "thu", "fri", "sat", "sun"), "00:00", "24:00")


def test_prazos():
    agora = local(2026, 11, 24, 13, 20)
    assert parse_until("fica quieto até as 15h", agora) == local(2026, 11, 24, 15, 0)
    assert parse_until("até 9h", agora) == local(2026, 11, 25, 9, 0)            # já passou: amanhã
    assert parse_until("até amanhã às 8h30", agora) == local(2026, 11, 25, 8, 30)
    assert parse_until("até amanhã", agora, morning_h=5) == local(2026, 11, 25, 5, 0)
    assert parse_until("daqui a 20 minutos", agora) == agora + timedelta(minutes=20)
    assert parse_until("por 2 horas", agora) == agora + timedelta(hours=2)
    assert parse_until("por meia hora", agora) == agora + timedelta(minutes=30)
    assert parse_until("por uma hora", agora) == agora + timedelta(hours=1)
    with pytest.raises(WhenError):
        parse_until("até eu voltar", agora)


# ── política ─────────────────────────────────────────────────────────────────


def test_politica_do_pks_e_silencio_com_prazo():
    agora = datetime(2026, 11, 24, 16, 0, tzinfo=timezone.utc)
    p = policy_from_fields({
        "contact_mode": {"mode": "stealth", "until": (agora + timedelta(hours=1)).isoformat(),
                         "previous_mode": "voice"},
        "contact_windows": {"windows": [{"id": "w1", "days": ["mon"], "start": "12:00", "end": "14:00",
                                         "scope": "all", "label": "almoço"}]},
    })
    assert p.effective_mode(agora) == "stealth"
    assert p.effective_mode(agora + timedelta(hours=1)) == "voice"
    assert p.stealth_expired(agora + timedelta(hours=2))
    assert p.active_window(local(2026, 11, 23, 12, 30)).label == "almoço"   # segunda
    assert p.active_window(local(2026, 11, 24, 12, 30)) is None             # terça
    assert policy_from_fields({"contact_mode": {"mode": "gritar"}}).mode == "text"
    assert policy_from_fields({}).windows == []


# ── portão ───────────────────────────────────────────────────────────────────

AGORA = datetime(2026, 11, 24, 17, 0, tzinfo=timezone.utc)   # 14h local, terça
AGORA_L = AGORA.astimezone(TZ)
ALMOCO = Window(id="w1", days=("tue",), start="13:00", end="15:00", label="almoço")


@pytest.mark.parametrize("cls, presence, policy, push, reason", [
    ("realtime", "away", ContactPolicy(mode="stealth", windows=[ALMOCO]), True, "realtime"),
    ("awaits_owner", "active", ContactPolicy(windows=[ALMOCO]), False, "window:almoço"),
    ("result", "active", ContactPolicy(mode="stealth"), False, "stealth"),
    # Silêncio vale mesmo com o app fechado (o replay não pode furar).
    ("result", "unknown", ContactPolicy(mode="stealth"), False, "stealth"),
    ("result", "unknown", ContactPolicy(), True, "presence:unknown"),
    ("message", "away", ContactPolicy(), False, "presence:away"),
    ("message", "busy", ContactPolicy(), False, "presence:busy"),
    ("result", "active", ContactPolicy(), True, "presence:active"),
    # O silêncio com prazo vencido não segura mais.
    ("result", "active", ContactPolicy(mode="stealth", until=AGORA - timedelta(minutes=1)), True, "presence:active"),
])
def test_ordem_das_guardas(cls, presence, policy, push, reason):
    d = gate_mod.decide(cls, presence, policy, AGORA, AGORA_L)
    assert (d.push, d.reason) == (push, reason)


def test_classe_na_lista_de_bypass_fura_a_janela():
    d = gate_mod.decide("awaits_owner", "active", ContactPolicy(windows=[ALMOCO]), AGORA, AGORA_L,
                        bypass_classes=frozenset({"awaits_owner"}))
    assert d.push


# ── PKS: o planner não escreve a política ────────────────────────────────────


def test_planner_nao_grava_campo_reservado_nem_a_entidade_da_politica():
    from core.pks.reserved_guard import reserved_violation

    def op(**kw):
        return SimpleNamespace(entity=kw.get("entity"), field=kw.get("field"), relation=kw.get("relation"))

    assert reserved_violation(op(field={"key": "contact_windows", "entity": {"name": "Daniel"}}))
    assert reserved_violation(op(entity={"name": "Preferências de Contato do Neo"}))
    assert reserved_violation(op(field={"key": "horario", "entity": {"name": "preferencias de contato do neo"}}))
    # Falar de horário de dormir é memória comum: passa.
    assert reserved_violation(op(field={"key": "horario_de_dormir", "entity": {"name": "Daniel"}})) is None


# ── deliver: off idêntico, shadow mede, on segura ────────────────────────────


@pytest.fixture
def envio(monkeypatch):
    calls = {"push": [], "items": [], "held": []}

    async def push_now(db, user_id, notif, *, broker=None, devices=True):
        calls["push"].append((notif["id"], broker, devices))
        return 1

    async def add_item(db, user_id, **kw):
        calls["items"].append(kw)
        return uuid4()

    async def hold_notification(db, nid, item_id):
        calls["held"].append(nid)

    monkeypatch.setattr(delivery_mod, "push_now", push_now)
    monkeypatch.setattr("core.attention.queue.add_item", add_item)
    monkeypatch.setattr("core.attention.queue.hold_notification", hold_notification)
    return calls


def _run(coro):
    return asyncio.run(coro)


def _decision(monkeypatch, push, reason):
    async def gate_decision(db, user_id, cls, **kw):
        return gate_mod.GateDecision(push, reason)
    monkeypatch.setattr(delivery_mod, "gate_decision", gate_decision)


NOTIF = {"id": "11111111-1111-1111-1111-111111111111", "title": "Pesquisa pronta", "body": "Terminei a pesquisa.",
         "kind": "chat_message", "payload": {"session_id": "s1"}}


def test_off_envia_pelos_mesmos_canais_e_nao_consulta_o_portao(monkeypatch, envio):
    monkeypatch.setattr(delivery_mod, "attention_mode", lambda: "off")

    async def boom(*a, **k):
        raise AssertionError("off não pode consultar o portão")
    monkeypatch.setattr(delivery_mod, "gate_decision", boom)
    broker = object()
    d = _run(delivery_mod.deliver(None, uuid4(), NOTIF, notification_class="result", broker=broker, devices=False))
    assert d.pushed and envio["push"] == [(NOTIF["id"], broker, False)]
    assert envio["items"] == []


def test_shadow_envia_e_grava_o_que_teria_segurado(monkeypatch, envio):
    monkeypatch.setattr(delivery_mod, "attention_mode", lambda: "shadow")
    _decision(monkeypatch, False, "presence:away")
    d = _run(delivery_mod.deliver(None, uuid4(), NOTIF, notification_class="result"))
    assert d.pushed and d.reason == "shadow:presence:away"
    assert envio["items"][0]["status"] == "shadow" and envio["held"] == []


def test_on_segura_marca_a_notificacao_e_nao_envia(monkeypatch, envio):
    monkeypatch.setattr(delivery_mod, "attention_mode", lambda: "on")
    _decision(monkeypatch, False, "presence:away")
    d = _run(delivery_mod.deliver(None, uuid4(), NOTIF, notification_class="awaits_owner"))
    assert not d.pushed and envio["push"] == []
    assert envio["held"] == [NOTIF["id"]]
    item = envio["items"][0]
    assert item["urgency"] == 85 and item["hold_reason"] == "presence:away"
    assert item["ref"]["notification_id"] == NOTIF["id"] and item["ref"]["session_id"] == "s1"


def test_portao_quebrado_envia_como_sempre(monkeypatch, envio):
    monkeypatch.setattr(delivery_mod, "attention_mode", lambda: "on")

    async def gate_decision(db, user_id, cls, **kw):
        raise RuntimeError("banco fora")
    monkeypatch.setattr(delivery_mod, "gate_decision", gate_decision)
    d = _run(delivery_mod.deliver(None, uuid4(), NOTIF, notification_class="result"))
    assert d.pushed and d.reason == "gate_error"


def test_sem_dono_nao_envia_nada(monkeypatch, envio):
    monkeypatch.setattr(delivery_mod, "attention_mode", lambda: "on")
    d = _run(delivery_mod.deliver(None, None, NOTIF, notification_class="result"))
    assert d.pushed and envio["push"] == []


def test_modo_sem_presenca_fica_off(monkeypatch):
    monkeypatch.setattr("shared.config.get_settings",
                        lambda: SimpleNamespace(neo_attention_mode="on", neo_presence_enabled=False))
    assert delivery_mod.attention_mode() == "off"
    monkeypatch.setattr("shared.config.get_settings",
                        lambda: SimpleNamespace(neo_attention_mode="ON ", neo_presence_enabled=True))
    assert delivery_mod.attention_mode() == "on"


# ── a volta ──────────────────────────────────────────────────────────────────


def test_resumo_por_template():
    items = [
        {"source": "notification", "title": "Pesquisa pronta", "line": "Terminei a pesquisa sobre X.",
         "hold_reason": "presence:away"},
        {"source": "notification", "title": "Liberação", "line": "", "hold_reason": "presence:away"},
        {"source": "reminder", "title": "Lembrete", "line": "ligar pro João", "hold_reason": None},
        {"source": "notification", "title": "Outra", "line": "x", "hold_reason": "presence:away"},
        {"source": "notification", "title": "Mais uma", "line": "y", "hold_reason": "presence:away"},
    ]
    text, trigger = release_mod.compose(items, items_per_contact=3)
    assert trigger == "arrival"
    assert text.splitlines() == [
        "Enquanto você estava fora:",
        "• Pesquisa pronta: Terminei a pesquisa sobre X.",
        "• Liberação",
        "• ligar pro João",
        "• e mais 2 coisas.",
    ]
    assert release_mod.compose([dict(items[0], hold_reason="stealth")], items_per_contact=3)[1] == "mode_exit"
    assert release_mod.compose([dict(items[0], hold_reason="window:dormindo")], items_per_contact=3)[1] == "window_end"
    assert release_mod.compose([items[2]], items_per_contact=3)[0].startswith("Você pediu pra eu lembrar:")


class _FakeDb:
    def __init__(self):
        self.saved, self.created = [], []

    async def save_message(self, **kw):
        self.saved.append(kw)

    async def create_notification(self, **kw):
        self.created.append(kw)
        return SimpleNamespace(id=uuid4(), created_at=datetime(2026, 11, 24, 17, 0))


def test_volta_entrega_resumo_e_o_segurado_em_silencio_menos_o_card(monkeypatch):
    # Contato na conversa do desktop (o destino no #geral é de tests/channels).
    monkeypatch.setattr("core.attention.release._channels_on", lambda: False)
    user = uuid4()
    item_card, item_job = uuid4(), uuid4()
    db = _FakeDb()
    pushed: list[dict] = []
    delivered: list = []

    monkeypatch.setattr(delivery_mod, "attention_mode", lambda: "on")

    class _Store:
        def __init__(self, _db):
            pass

        async def load(self, uid, fresh=False):
            return ContactPolicy()

    monkeypatch.setattr("core.attention.policy.PolicyStore", _Store)

    class _Tracker:
        async def snapshot(self, db, uid, now=None):
            return {"state": "active"}

    monkeypatch.setattr("core.presence.tracker.get_tracker", lambda: _Tracker())

    async def pending_items(db, uid, *, triggers, now):
        assert set(triggers) == {"any", "arrival", "morning"}
        return [
            {"id": item_card, "source": "notification", "notification_class": "awaits_owner", "urgency": 85,
             "title": "Liberação", "line": "Liberar o CPF?", "hold_reason": "presence:away"},
            {"id": item_job, "source": "notification", "notification_class": "result", "urgency": 45,
             "title": "Pesquisa pronta", "line": "Terminei.", "hold_reason": "presence:away"},
        ]

    async def recent_contacts(db, uid, *, since):
        return []

    async def no_routines(db, uid, fresh=False):
        return []

    async def record_contact(db, uid, **kw):
        return uuid4()

    async def mark_delivered(db, ids, **kw):
        delivered.extend(ids)

    async def held(db, ids):
        return [
            {"id": uuid4(), "user_id": user, "mission_id": None, "kind": "release_request", "title": "Liberação",
             "body": "Liberar o CPF?", "payload": {"actions": [{"action_type": "approve"}]},
             "created_at": datetime(2026, 11, 24, 16, 0), "held_by": item_card},
            {"id": uuid4(), "user_id": user, "mission_id": None, "kind": "chat_message", "title": "Pesquisa",
             "body": "Terminei a pesquisa inteira…", "payload": {"session_id": "s1"},
             "created_at": datetime(2026, 11, 24, 16, 5), "held_by": item_job},
        ]

    async def push_now(db, uid, notif, *, broker=None, devices=True):
        pushed.append(notif)
        return 1

    async def sessao(db, uid):
        return SimpleNamespace(id=uuid4())

    monkeypatch.setattr("core.attention.queue.pending_items", pending_items)
    monkeypatch.setattr("core.attention.queue.recent_contacts", recent_contacts)
    monkeypatch.setattr("core.presence.routine_store.routines", no_routines)
    monkeypatch.setattr("core.attention.queue.record_contact", record_contact)
    monkeypatch.setattr("core.attention.queue.mark_delivered", mark_delivered)
    monkeypatch.setattr(release_mod, "_held_notifications", held)
    monkeypatch.setattr(delivery_mod, "push_now", push_now)
    monkeypatch.setattr("core.suporte.painel.sessao_do_desktop", sessao)

    contact = asyncio.run(release_mod.release_if_due(db, user, arrived=True, cause="presence"))
    assert contact is not None
    resumo, card, job = pushed
    assert resumo["title"] == "Neo" and resumo["body"].startswith("Enquanto você estava fora:")
    assert "attention_quiet" not in resumo["payload"]
    assert card["kind"] == "release_request" and "attention_quiet" not in card["payload"]
    assert card["actions"] == [{"action_type": "approve"}], "o card volta com os botões"
    assert job["payload"]["attention_quiet"] is True and job["body"] == "Terminei a pesquisa inteira…"
    assert db.saved[0]["metadata"]["source"] == "attention"
    assert set(delivered) == {item_card, item_job}


def test_volta_nao_entrega_ausente_em_silencio_ou_na_janela(monkeypatch):
    monkeypatch.setattr(delivery_mod, "attention_mode", lambda: "on")
    estados = {"presence": "away", "policy": ContactPolicy()}

    class _Store:
        def __init__(self, _db):
            pass

        async def load(self, uid, fresh=False):
            return estados["policy"]

    class _Tracker:
        async def snapshot(self, db, uid, now=None):
            return {"state": estados["presence"]}

    async def pending_items(*a, **k):
        return [{"id": uuid4(), "source": "notification", "notification_class": "result", "urgency": 60,
                 "title": "Pesquisa", "line": "pronta", "hold_reason": "presence:away"}]

    async def recent_contacts(*a, **k):
        return []

    async def record_contact(*a, **k):
        raise AssertionError("não devia falar")

    async def no_routines(db, uid, fresh=False):
        return []

    monkeypatch.setattr("core.attention.policy.PolicyStore", _Store)
    monkeypatch.setattr("core.presence.tracker.get_tracker", lambda: _Tracker())
    monkeypatch.setattr("core.attention.queue.pending_items", pending_items)
    monkeypatch.setattr("core.attention.queue.recent_contacts", recent_contacts)
    monkeypatch.setattr("core.attention.queue.record_contact", record_contact)
    monkeypatch.setattr("core.presence.routine_store.routines", no_routines)
    assert asyncio.run(release_mod.release_if_due(object(), uuid4())) is None
    estados.update(presence="active", policy=ContactPolicy(mode="stealth"))
    assert asyncio.run(release_mod.release_if_due(object(), uuid4())) is None


# ── tools ────────────────────────────────────────────────────────────────────


class _FakeStore:
    def __init__(self):
        self.policy = ContactPolicy()
        self.calls = []

    async def load(self, uid, fresh=False):
        return self.policy

    async def set_mode(self, uid, mode, *, until, set_by, now):
        self.calls.append(("mode", mode, until))
        self.policy = ContactPolicy(mode=mode, until=until, previous_mode="text" if mode == "stealth" else None)
        return self.policy

    async def add_window(self, uid, **kw):
        self.calls.append(("window", kw))
        return Window(id="abc12345", days=tuple(kw["days"]), start=kw["start"], end=kw["end"],
                      scope=kw["scope"], label=kw["label"])


@pytest.fixture
def ferramentas(monkeypatch):
    from modules.attention import AttentionToolExecutor

    store = _FakeStore()
    ex = AttentionToolExecutor(db=object())
    ex.set_context(uuid4())
    monkeypatch.setattr(ex, "_store", lambda: store)
    monkeypatch.setattr(ex, "_release_soon", lambda cause: None)
    return ex, store


def test_fica_quieto_ate_as_15h(ferramentas):
    ex, store = ferramentas
    out = asyncio.run(ex.execute("contact_mode_set", {"mode": "stealth", "until": "até as 23h59"}))
    assert out["ok"] and out["modo"] == "stealth" and out["ate"].endswith("23:59")
    assert store.calls[0][0] == "mode" and store.calls[0][2].hour == 23
    out = asyncio.run(ex.execute("contact_mode_set", {"mode": "text", "until": "até as 15h"}))
    assert not out["ok"] and "stealth" in out["erro"]
    out = asyncio.run(ex.execute("contact_mode_set", {"mode": "stealth", "until": "até eu voltar"}))
    assert not out["ok"] and "até quando" in out["erro"]


def test_janela_validada_em_codigo(ferramentas):
    ex, store = ferramentas
    ok = asyncio.run(ex.execute("contact_window_add", {"when": "de 22h às 7h", "label": "dormindo"}))
    assert ok == {"ok": True, "id": "abc12345", "janela": "todo dia, 22:00–07:00", "escopo": "all",
                  "nome": "dormindo"}
    sem_fim = asyncio.run(ex.execute("contact_window_add", {"when": "a partir das 22h"}))
    assert not sem_fim["ok"] and "início e do fim" in sem_fim["erro"]
    sempre = asyncio.run(ex.execute("contact_window_add", {"when": "todo dia"}))
    assert not sempre["ok"] and "semana inteira" in sempre["erro"]
    assert len(store.calls) == 1


def test_tools_recusam_sem_usuario():
    from modules.attention import AttentionToolExecutor

    with pytest.raises(ValueError):
        asyncio.run(AttentionToolExecutor(db=object()).execute("contact_policy_get", {}))
