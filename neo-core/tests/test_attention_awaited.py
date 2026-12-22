"""O que ele está esperando, e um job = um item na fila (presence-attention §21).

O caso que pediu isto (26/11, sessão 64d10267): às 20:10 o Daniel mandou
"continua e responde a proxima" no chat do Sistema X; às 20:12 respondeu a pergunta
da Q5 pelo painel da aba. A rotina "lazer" (foco, 20:00–21:50) deixava o portão
em ``busy`` e TUDO ficou segurado: o aviso do meio, a pergunta, os dois
resultados. Na volta (22:19) saíram três popups no mesmo segundo — o contato, o
aviso da Q4 e a pergunta da Q5 já respondida — e o contato não citou nenhum dos
quatro.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from core.attention import composer as cp
from core.attention import gate as gate_mod
from core.attention import release as release_mod
from core.attention.policy import ContactPolicy
from core.attention.when import Window
from core.notifications import delivery as delivery_mod

TZ = ZoneInfo("America/Fortaleza")
AGORA = datetime(2026, 11, 26, 23, 10, 42, tzinfo=timezone.utc)   # 20:10 local
AGORA_L = AGORA.astimezone(TZ)


def _run(coro):
    return asyncio.run(coro)


# ── portão ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("cls, presence, policy, in_turn, push, reason", [
    # Ocupado (foco, mic, tela cheia) com ele esperando: sai.
    ("result", "busy", ContactPolicy(), False, True, "awaited"),
    ("awaits_owner", "busy", ContactPolicy(), False, True, "awaited"),
    # Ausente continua segurando: ele não está lá para ver.
    ("result", "away", ContactPolicy(), False, False, "presence:away"),
    # Janela e silêncio são vontade dele: "esperando" não fura.
    ("result", "busy", ContactPolicy(mode="stealth"), False, False, "stealth"),
    ("result", "busy", ContactPolicy(windows=[Window(id="w", days=("thu",), start="20:00", end="21:00",
                                                     label="jantar")]), False, False, "window:jantar"),
    # Turno do Neo em andamento e ele esperando: sai. Antes segurava, e o "entrega do
    # guardado" das notícias voltava no fim do turno como contato noutro bloco (27/11).
    ("result", "busy", ContactPolicy(), True, True, "awaited"),
    ("result", "active", ContactPolicy(), True, True, "awaited"),
    # Ativo: nada muda.
    ("result", "active", ContactPolicy(), False, True, "presence:active"),
])
def test_quem_espera_passa_o_ocupado_e_so_ele(cls, presence, policy, in_turn, push, reason):
    d = gate_mod.decide(cls, presence, policy, AGORA, AGORA_L, in_turn=in_turn, awaited=True)
    assert (d.push, d.reason) == (push, reason)


def test_sem_esperar_ocupado_segura_como_antes():
    d = gate_mod.decide("result", "busy", ContactPolicy(), AGORA, AGORA_L)
    assert (d.push, d.reason) == (False, "presence:busy")


def test_turno_sem_esperar_segura_como_antes():
    """Resultado de outra conversa no meio do turno ainda espera o fim dele."""
    d = gate_mod.decide("result", "active", ContactPolicy(), AGORA, AGORA_L, in_turn=True)
    assert (d.push, d.reason) == (False, "neo_turn")
    d = gate_mod.decide("awaits_owner", "active", ContactPolicy(), AGORA, AGORA_L, in_turn=True)
    assert (d.push, d.reason) == (True, "presence:active")


def test_no_turno_mede_o_esperando(monkeypatch):
    """O portão pergunta "ele está esperando?" também com o Neo no turno (antes só no ocupado)."""
    from core.presence import tracker as tracker_mod
    from core.presence import turns as turns_mod
    from core.attention import policy as policy_mod
    from core.presence import routine_store as routine_mod

    class _Tracker:
        async def snapshot(self, db, user_id, now):
            return {"state": "active"}

    class _Policies:
        def __init__(self, db):
            pass

        async def load(self, user_id):
            return ContactPolicy()

    async def no_focus(db, user_id, now):
        return None

    perguntas = []

    async def awaited(db, session_id, now):
        perguntas.append(session_id)
        return True

    monkeypatch.setattr(tracker_mod, "get_tracker", lambda: _Tracker())
    monkeypatch.setattr(policy_mod, "PolicyStore", _Policies)
    monkeypatch.setattr(routine_mod, "focus_now", no_focus)
    monkeypatch.setattr(turns_mod, "in_turn", lambda user_id: True)
    monkeypatch.setattr(delivery_mod, "_awaited", awaited)
    d = _run(delivery_mod.gate_decision(object(), uuid4(), "result", session_id="s-do-turno"))
    assert (d.push, d.reason) == (True, "awaited") and perguntas == ["s-do-turno"]


class _Sess:
    def __init__(self, rows, seen):
        self.rows, self.seen = rows, seen

    async def execute(self, stmt, params):
        self.seen.append((str(stmt), params))
        return SimpleNamespace(first=lambda: self.rows[0] if self.rows else None)


class _Db:
    def __init__(self, rows=()):
        self.rows, self.seen = list(rows), []

    @asynccontextmanager
    async def get_session(self):
        yield _Sess(self.rows, self.seen)


def test_esperando_e_mensagem_dele_na_conversa_ha_pouco(monkeypatch):
    sid = str(uuid4())
    db = _Db(rows=[(1,)])
    assert _run(delivery_mod._awaited(db, sid, AGORA)) is True
    sql, params = db.seen[0]
    assert "role = 'user'" in sql
    # created_at da conversa é UTC sem fuso: a borda vai no mesmo formato.
    assert params["since"] == datetime(2026, 11, 26, 22, 55, 42)
    assert _run(delivery_mod._awaited(_Db(rows=[]), sid, AGORA)) is False


def test_esperando_sem_sessao_ou_desligado_nao_consulta(monkeypatch):
    db = _Db(rows=[(1,)])
    assert _run(delivery_mod._awaited(db, "", AGORA)) is False
    assert _run(delivery_mod._awaited(db, "nao-e-uuid", AGORA)) is False
    monkeypatch.setattr("shared.ajustes.ajustes",
                        lambda: SimpleNamespace(attention=SimpleNamespace(awaited_min=0.0)))
    assert _run(delivery_mod._awaited(db, str(uuid4()), AGORA)) is False
    assert db.seen == []


# ── um job = um item ─────────────────────────────────────────────────────────


@pytest.fixture
def envio(monkeypatch):
    calls = {"push": [], "items": [], "held": [], "flush": []}

    async def push_now(db, user_id, notif, *, broker=None, devices=True):
        calls["push"].append(notif["id"])
        return 1

    async def add_item(db, user_id, **kw):
        calls["items"].append(kw)
        return uuid4()

    async def hold_notification(db, nid, item_id):
        calls["held"].append(nid)

    async def flush(db, user_id, key):
        calls["flush"].append(key)
        return 0

    monkeypatch.setattr(delivery_mod, "push_now", push_now)
    monkeypatch.setattr(delivery_mod, "_flush_superseded", flush)
    monkeypatch.setattr("core.attention.queue.add_item", add_item)
    monkeypatch.setattr("core.attention.queue.hold_notification", hold_notification)
    monkeypatch.setattr(delivery_mod, "attention_mode", lambda: "on")
    return calls


JOB = "c753359a-5412-42a8-8797-4fb2afcfc402"
NOTIF = {"id": "10e678d0-0cf1-459a-9c4f-f75a744a836a", "title": "Sistema X: responder Q5 (extensão)",
         "body": "❓ O atalho…", "kind": "chat_message",
         "payload": {"session_id": "64d10267-9b69-4aca-90ae-5ffeaf2d3a9a", "job_id": JOB}}


def test_segurada_de_job_leva_a_chave_e_o_job(monkeypatch, envio):
    seen = {}

    async def gate_decision(db, user_id, cls, *, session_id=""):
        seen["sid"] = session_id
        return gate_mod.GateDecision(False, "presence:away")
    monkeypatch.setattr(delivery_mod, "gate_decision", gate_decision)
    d = _run(delivery_mod.deliver(None, uuid4(), NOTIF, notification_class="awaits_owner",
                                  dedup_key=f"job:{JOB}"))
    assert not d.pushed
    assert seen["sid"] == NOTIF["payload"]["session_id"], "o portão mede 'esperando' pela conversa"
    item = envio["items"][0]
    assert item["dedup_key"] == f"job:{JOB}" and item["ref"]["job_id"] == JOB
    assert envio["flush"] == []


def test_enviada_de_job_despeja_antes_o_segurado_dele(monkeypatch, envio):
    async def gate_decision(db, user_id, cls, **kw):
        return gate_mod.GateDecision(True, "awaited")
    monkeypatch.setattr(delivery_mod, "gate_decision", gate_decision)
    d = _run(delivery_mod.deliver(None, uuid4(), NOTIF, notification_class="result", dedup_key=f"job:{JOB}"))
    assert d.pushed and d.reason == "awaited"
    assert envio["flush"] == [f"job:{JOB}"] and envio["push"] == [NOTIF["id"]]


def test_despejo_entra_em_silencio_e_fecha_o_item(monkeypatch):
    user, item = uuid4(), uuid4()
    pushed, closed = [], []

    async def pending_by_key(db, uid, key):
        assert key == f"job:{JOB}"
        return item

    async def held(db, ids):
        return [{"id": uuid4(), "user_id": user, "mission_id": None, "kind": "chat_message",
                 "title": "Sistema X", "body": "❓ O atalho…", "payload": {"job_id": JOB},
                 "created_at": datetime(2026, 11, 26, 23, 12, 31), "held_by": item}]

    async def push_now(db, uid, notif, *, broker=None, devices=True):
        pushed.append(notif)
        return 1

    async def mark_delivered(db, ids, *, contact_id, channel, now=None):
        closed.append((ids, contact_id, channel))

    monkeypatch.setattr("core.attention.queue.pending_by_key", pending_by_key)
    monkeypatch.setattr("core.attention.queue.mark_delivered", mark_delivered)
    monkeypatch.setattr(release_mod, "_held_notifications", held)
    monkeypatch.setattr(delivery_mod, "push_now", push_now)
    assert _run(delivery_mod._flush_superseded(None, user, f"job:{JOB}")) == 1
    assert pushed[0]["payload"]["attention_quiet"] is True
    assert closed == [([item], None, "superseded")]


def test_despejo_sem_chave_nao_faz_nada():
    assert _run(delivery_mod._flush_superseded(None, uuid4(), None)) == 0


# ── o dispatcher: aviso ≠ pergunta ───────────────────────────────────────────


@pytest.mark.parametrize("pergunta, cls", [(False, "result"), (True, "awaits_owner")])
def test_so_a_pergunta_do_meio_espera_o_dono(monkeypatch, pergunta, cls):
    from core.jobs.dispatcher import ProactiveDispatcher
    from db.models.agent_job import AgentJob

    calls = []

    async def deliver(db, user_id, notif, **kw):
        calls.append(kw)
        return delivery_mod.Delivery(True, 1, "x")

    async def save_message(**kw):
        return None

    monkeypatch.setattr(delivery_mod, "deliver", deliver)
    db = SimpleNamespace(save_message=save_message)
    disp = ProactiveDispatcher(db=db, broker=None, llm_router=None)

    async def create(job, *, kind, title, body, extra=None):
        return {"id": "n1", "kind": kind, "title": title, "body": body,
                "payload": {"job_id": str(job.id), **(extra or {})}}

    monkeypatch.setattr(disp, "_create_notification", create)
    job = AgentJob(user_id=uuid4(), session_id=uuid4(), kind="browser_local", title="Sistema X",
                   spec_json={}, status="running")
    _run(disp.publicar_durante(job, "Vou enviar essa e seguir até a Q4.", pergunta=pergunta))
    assert calls[0]["notification_class"] == cls
    assert calls[0]["dedup_key"] == f"job:{job.id}"


# ── a volta: um popup por item, e só se ainda espera ─────────────────────────


def _row(item, created, job=JOB, sid="s1"):
    return {"id": uuid4(), "held_by": item, "created_at": created,
            "payload": {"job_id": job, "session_id": sid} if job else {}}


def test_popup_so_da_mais_nova_e_so_se_ainda_espera(monkeypatch):
    q_open, q_done, res, card = uuid4(), uuid4(), uuid4(), uuid4()
    rows = [
        _row(q_open, datetime(2026, 11, 26, 23, 10, 42)),             # aviso antigo do job
        _row(q_open, datetime(2026, 11, 26, 23, 12, 31)),             # a pergunta (a mais nova)
        _row(q_done, datetime(2026, 11, 26, 23, 12, 31), sid="s2"),   # pergunta já respondida
        _row(res, datetime(2026, 11, 26, 23, 13, 8)),                 # resultado
        _row(card, datetime(2026, 11, 26, 23, 0), job=None),          # card de liberação (sem job)
    ]
    cls = {q_open: "awaits_owner", q_done: "awaits_owner", res: "result", card: "awaits_owner"}

    async def answered(db, sid, ts):
        return sid == "s2"

    monkeypatch.setattr(release_mod, "_answered_after", answered)
    popup = _run(release_mod._popup_rows(None, rows, cls))
    assert popup == {str(rows[1]["id"]), str(rows[4]["id"])}


# ── o redator não pode deixar os itens de fora ───────────────────────────────

ITENS = [
    {"source": "notification", "title": "Sistema X: responder Q5 (extensão)",
     "line": "A Q5 foi respondida com D (Atomicidade) e a página avançou para a Q6.",
     "hold_reason": "presence:busy"},
    {"source": "notification", "title": "Sistema X: responder Q4 da avaliação",
     "line": "Q4 respondida com C.", "hold_reason": "presence:busy"},
]
DAS_22H19 = ('E aí! Você tinha parado no Claude Code em "Botões para criar novos canais", do neo. '
             'Quer continuar daí?')


def test_texto_sem_os_itens_nao_passa():
    assert not cp.mentions_items(DAS_22H19, ITENS)
    assert cp.mentions_items("E aí! O Sistema X andou: Q4 e Q5 respondidas, parou na Q6.", ITENS)
    # Sem acento e com outra flexão também vale (o começo da palavra basta).
    assert cp.mentions_items("Respondi a Q4 e a Q5 da avaliacao.", ITENS)
    # A volta de rotina tem a pergunta dela; lembrete conta pela linha.
    assert cp.mentions_items("Como foi a academia?", [{"source": "routine", "title": "academia"}])
    assert cp.mentions_items("Você pediu pra ligar pro João.",
                             [{"source": "reminder", "title": "Lembrete", "line": "ligar pro João"}])
    # Título que não identifica nada não trava o texto.
    assert cp.mentions_items("Opa!", [{"source": "notification", "title": "Neo", "line": "x"}])


def test_redator_que_esquece_os_itens_cai_no_template():
    f = cp.Facts(trigger=cp.LONG_RETURN, now_local=datetime(2026, 11, 26, 22, 19, tzinfo=TZ),
                 items=ITENS, greeting="light", opener="l1",
                 work=[{"source": "Claude Code", "title": "Botões para criar novos canais",
                        "project": "neo", "change": "last_driven"}])

    async def llm(system, user):
        return DAS_22H19

    text, _spoken, how = _run(cp.compose(f, llm=llm, timeout_s=5, max_chars=600))
    assert how == "template:items"
    assert "Sistema X" in text

    async def llm_ok(system, user):
        return "E aí! Saíram as respostas da Q4 e da Q5. Quer retomar a conversa “Botões para criar novos canais”?"

    assert _run(cp.compose(f, llm=llm_ok, timeout_s=5, max_chars=600))[2] == "llm"
