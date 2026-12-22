"""F0 do presence: o core decide o que do Mac entra no log (docs/presence-attention-plan.md §4.1)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api.routes import devices as devices_routes
from api.routes import presence as presence_route
from core.presence import signals as mod

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc)


def _n(raw, stale=10.0):
    return mod.normalize(raw, now=NOW, stale_signal_min=stale)


# ── normalize (pura) ─────────────────────────────────────────────────────────


def test_evento_conhecido_vira_sinal_com_relogio_do_mac():
    s = _n({"event": "unlocked", "ts": NOW.timestamp() - 3, "idle_s": 12.34})
    assert s is not None
    assert s.event == "unlocked"
    assert s.device_ts == NOW - timedelta(seconds=3)
    assert s.idle_s == 12.3
    assert s.late is False


@pytest.mark.parametrize("raw", [
    {"event": "keylogger"},
    {"event": ""},
    {"ts": NOW.timestamp()},
    "unlocked",
    None,
])
def test_evento_desconhecido_ou_malformado_e_recusado(raw):
    assert _n(raw) is None


def test_contexto_so_leva_as_chaves_permitidas():
    s = _n({
        "event": "context",
        "context": {
            "frontmost_app": "us.zoom.xos",
            "mic_users": ["us.zoom.xos", "", "com.apple.CoreSpeech"],
            "fullscreen": True,
            "neo_mic": "sim",  # tipo errado: some
            "window_title": "Banco do Brasil — extrato",  # nunca gravar
            "url": "https://exemplo.com",
        },
    })
    assert s.context == {
        "frontmost_app": "us.zoom.xos",
        "mic_users": ["us.zoom.xos", "com.apple.CoreSpeech"],
        "fullscreen": True,
    }


def test_sinal_atrasado_do_buffer_vira_late():
    velho = _n({"event": "unlocked", "ts": (NOW - timedelta(minutes=11)).timestamp()})
    novo = _n({"event": "unlocked", "ts": (NOW - timedelta(minutes=9)).timestamp()})
    assert velho.late is True
    assert novo.late is False


def test_relogio_invalido_ou_no_futuro_fica_sem_device_ts():
    assert _n({"event": "locked", "ts": "ontem"}).device_ts is None
    assert _n({"event": "locked", "ts": True}).device_ts is None
    futuro = _n({"event": "locked", "ts": (NOW + timedelta(hours=1)).timestamp()})
    assert futuro.device_ts is None and futuro.late is False


def test_ociosidade_negativa_ou_absurda_e_limitada():
    assert _n({"event": "idle", "idle_s": -5}).idle_s == 0.0
    assert _n({"event": "idle", "idle_s": 10**12}).idle_s == 30 * 24 * 3600.0
    assert _n({"event": "idle", "idle_s": True}).idle_s is None


def test_config_do_cliente_sai_do_neo_toml():
    cfg = mod.client_config()
    assert set(cfg) == {
        "sample_s", "idle_sample_s", "idle_emit_s", "heartbeat_s", "debounce_s", "buffer_max",
        "usage_idle_s", "usage_flush_s",
    }


# ── rota ─────────────────────────────────────────────────────────────────────


class _Session:
    def __init__(self, store):
        self.store = store

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        if sql.startswith("INSERT"):
            self.store["rows"].extend(params)
            return SimpleNamespace(rowcount=len(params))
        if sql.startswith("SELECT"):
            # Reconstrução do tracker e leituras: o banco de mentira começa vazio.
            self.store["selects"] += 1
            return SimpleNamespace(all=lambda: [], scalar=lambda: None)
        self.store["deletes"] += 1
        return SimpleNamespace(rowcount=0)

    async def commit(self):
        self.store["commits"] += 1


class _Db:
    def __init__(self):
        self.store = {"rows": [], "deletes": 0, "commits": 0, "selects": 0}

    def get_session(self):
        return _Session(self.store)


USER = uuid4()


@pytest.fixture
def cliente(monkeypatch):
    db = _Db()

    async def _device_from_token(token):
        if token != "bom":
            raise HTTPException(status_code=401, detail="Token de device inválido")
        return SimpleNamespace(user_id=USER, device_id="mac-do-daniel")

    monkeypatch.setattr(devices_routes, "_device_from_token", _device_from_token)
    monkeypatch.setattr(mod, "_last_prune", None)
    from core.presence.tracker import get_tracker

    get_tracker().forget()
    presence_route.set_db(db)
    flag = {"on": True}
    monkeypatch.setattr(
        "shared.config.get_settings",
        lambda: SimpleNamespace(neo_presence_enabled=flag["on"]),
    )
    app = FastAPI()
    app.include_router(presence_route.router)
    yield TestClient(app), db, flag
    presence_route.set_db(None)


def _post(client, signals, token="bom"):
    headers = {"X-Device-Token": token} if token else {}
    return client.post("/api/v1/presence/signal", json={"signals": signals}, headers=headers)


def test_sem_token_ou_token_errado_e_401_sempre(cliente):
    client, db, _ = cliente
    assert _post(client, [{"event": "unlocked"}], token=None).status_code == 401
    assert _post(client, [{"event": "unlocked"}], token="ruim").status_code == 401
    assert db.store["rows"] == []


def test_grava_com_dono_do_token_e_conta_os_recusados(cliente):
    client, db, _ = cliente
    resp = _post(client, [
        {"event": "unlocked", "ts": datetime.now(timezone.utc).timestamp()},
        {"event": "invented"},
        {"event": "idle", "idle_s": 75, "context": {"frontmost_app": "com.microsoft.VSCode"}},
    ])
    body = resp.json()
    assert resp.status_code == 200
    assert body["enabled"] is True and body["recorded"] == 2 and body["rejected"] == 1
    assert body["config"]["idle_emit_s"] > 0
    assert {r["event"] for r in db.store["rows"]} == {"unlocked", "idle"}
    assert all(r["user_id"] == USER and r["device_id"] == "mac-do-daniel" for r in db.store["rows"])
    # A primeira gravação do processo também poda; a segunda, dentro da hora, não.
    assert db.store["deletes"] == 1
    _post(client, [{"event": "heartbeat"}])
    assert db.store["deletes"] == 1


def test_flag_desligada_nao_grava_e_avisa_o_desktop(cliente):
    client, db, flag = cliente
    flag["on"] = False
    body = _post(client, [{"event": "unlocked"}]).json()
    assert body["enabled"] is False and body["recorded"] == 0
    assert db.store["rows"] == []


def test_lote_acima_do_teto_e_cortado(cliente, monkeypatch):
    client, db, _ = cliente
    from shared.ajustes import Ajustes, Presence

    monkeypatch.setattr(
        "shared.ajustes.ajustes", lambda: Ajustes(presence=Presence(buffer_max=3)),
    )
    body = _post(client, [{"event": "heartbeat"}] * 5).json()
    assert body["recorded"] == 3 and body["rejected"] == 2


# ── relatório da F0 (scripts/presence_report.py) ─────────────────────────────


def test_relatorio_responde_as_perguntas_da_f0():
    from zoneinfo import ZoneInfo

    from scripts.presence_report import Row, analyze, render

    t0 = datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc)

    def at(minutes, event, idle=None, **ctx):
        return Row(ts=t0 + timedelta(minutes=minutes), event=event, idle_s=idle, context=ctx)

    rows = [
        at(0, "app_opened"),
        at(1, "locked"),
        at(30, "screen_wake"),
        at(30.2, "unlocked"),
        at(30.3, "resumed", idle=29 * 60),         # pausa com bloqueio, unlock chegou
        at(40, "screen_wake"),                      # acordou e ninguém desbloqueou
        at(50, "resumed", idle=8 * 60),             # saiu sem bloquear
        at(55, "context", mic_users=["com.apple.CoreSpeech", "us.zoom.xos"], frontmost_app="us.zoom.xos"),
        at(95, "context", mic_users=["com.apple.CoreSpeech"]),
        at(100, "locked"),
        at(160, "resumed", idle=61 * 60),           # bloqueou e o unlock não veio
    ]
    rep = analyze(rows, tz=ZoneInfo("America/Fortaleza"), mic_ignore={"com.apple.CoreSpeech"})

    assert rep.unlocks == 1 and rep.unlocks_without_wake == 0
    assert len(rep.wakes_without_unlock) == 1
    assert rep.pauses_locked["15–30 min"] == 1 and rep.pauses_locked["1–3 h"] == 1
    assert rep.pauses_unlocked["5–10 min"] == 1
    assert len(rep.lock_pause_without_unlock) == 1
    assert [(e[2], e[3]) for e in rep.mic_episodes] == [(["us.zoom.xos"], ["us.zoom.xos"])]
    assert len(rep.gaps) == 2  # 55→95 e 100→160 (1→30 são 29 min: não conta)
    assert "microfone" in render(rep, tz=ZoneInfo("America/Fortaleza"))



def test_lote_alimenta_o_estado_ao_vivo_e_as_leituras(cliente, monkeypatch):
    from api.auth import principal as principal_mod

    monkeypatch.setattr(principal_mod, "auth_mode", lambda: principal_mod.MODE_OFF)
    client, db, _ = cliente
    agora = datetime.now(timezone.utc).timestamp()
    _post(client, [
        {"event": "locked", "ts": agora - 3600, "idle_s": 5},
        {"event": "unlocked", "ts": agora - 10, "idle_s": 3000},
    ])
    estado = client.get(f"/api/v1/presence/state?user_id={USER}").json()
    assert estado["state"] == "active"
    assert estado["last_trigger"]["kind"] in ("first_of_day", "arrival")
    assert "ativo desde" in estado["line"]

    dia = client.get(f"/api/v1/presence/timeline?user_id={USER}").json()
    assert dia["current"]["state"] == "active"
    assert dia["rules"]["mic_ignore"] == ["com.apple.CoreSpeech"]
    assert client.get(f"/api/v1/presence/timeline?day=ontem&user_id={USER}").status_code == 400


def test_contexto_aceita_marcas_da_simulacao_e_do_tipo_de_entrada():
    s = _n({"event": "unlocked", "context": {"synthetic": True, "synthetic_away_s": 960,
                                             "resumed_by": ["move", "key"]}})
    assert s.context == {"synthetic": True, "synthetic_away_s": 960.0, "resumed_by": ["move", "key"]}
    assert _n({"event": "unlocked", "context": {"synthetic_away_s": "muito"}}).context == {}
