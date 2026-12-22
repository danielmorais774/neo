"""Uso de apps (docs/presence-attention-plan.md §20.8, V2): catálogo, bloco antes da saída, totais."""

from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from core.attention import composer as cp
from core.presence import activity as act
from core.presence import signals as sig

from tests.test_attention_f3 import bom_dia  # noqa: F401 (fixture)
from tests.test_presence_signal import _post, cliente  # noqa: F401 (fixture)

TZ = ZoneInfo("America/Fortaleza")
CAT = act.Catalog(
    categories={
        "design": ("com.figma.Desktop", "com.adobe.*"),
        "code": ("com.microsoft.VSCode",),
        "browser": ("com.brave.Browser",),
        "ignore": ("com.apple.loginwindow", "neo-desktop"),
        "special": ("com.adobe.Premiere",),
    },
    labels={"design": "design", "code": "código"},
    names={"com.microsoft.VSCode": "VS Code"},
)
DEP = datetime(2026, 11, 25, 17, 0, tzinfo=timezone.utc)  # 14:00 em Fortaleza


def _b(end_min_before: float, span_min: float = 5, **secs) -> act.Bucket:
    end = DEP - timedelta(minutes=end_min_before)
    apps = {k.replace("_", "."): v for k, v in secs.items()}
    return act.Bucket(start=end - timedelta(minutes=span_min), end=end, seconds=apps,
                      names={"com.figma.Desktop": "Figma", "com.brave.Browser": "Brave Browser"})


def test_catalogo_nome_exato_ganha_do_prefixo_e_ignore_nao_conta():
    assert CAT.category("com.adobe.Photoshop") == "design"
    assert CAT.category("com.adobe.Premiere") == "special"
    assert CAT.category("org.blender") == act.OTHER
    assert not CAT.counts("com.apple.loginwindow") and CAT.counts("org.blender")
    assert CAT.name("com.microsoft.VSCode", {"com.microsoft.VSCode": "Code"}) == "VS Code"
    assert CAT.name("org.blender.app", {}) == "app"


def test_bloco_antes_da_saida_para_no_buraco():
    buckets = [
        _b(0, com_figma_Desktop=280),
        _b(5, com_figma_Desktop=250, com_brave_Browser=40),
        _b(10, com_microsoft_VSCode=200),
        _b(15, com_figma_Desktop=290),
        # 40 min de buraco: o que vem antes é outro bloco
        _b(60, com_microsoft_VSCode=300),
        _b(-10, com_figma_Desktop=300),  # depois da saída: fora
    ]
    block = act.block_before(buckets, DEP, CAT, gap_min=15, share=0.25, app_min_min=10)
    assert block["minutes"] == round((280 + 250 + 40 + 200 + 290) / 60)
    assert [a["name"] for a in block["apps"]] == ["Figma"], "VS Code (200 s) < 25% e < 10 min"
    assert block["start"] == DEP - timedelta(minutes=20)


def test_bloco_ignora_o_que_nao_conta_e_apps_neutros_nao_viram_lembrete():
    buckets = [_b(0, com_apple_loginwindow=300), _b(5, com_brave_Browser=290), _b(10, com_brave_Browser=290)]
    block = act.block_before(buckets, DEP, CAT, gap_min=15, share=0.25, app_min_min=10)
    assert block["apps"][0]["name"] == "Brave Browser"
    assert act.work_apps(block, CAT, min_minutes=5) == []
    assert act.block_before([_b(0, com_apple_loginwindow=300)], DEP, CAT, gap_min=15, share=0.25,
                            app_min_min=10) is None


def test_totais_do_dia_e_linha_de_ontem():
    day = DEP.astimezone(TZ).date()
    buckets = [_b(m * 5, com_microsoft_VSCode=300) for m in range(60)] + [_b(400, com_figma_Desktop=1800, span_min=30)]
    t = act.day_totals(buckets, day, TZ, CAT)
    assert t["categories"][0]["category"] == "code" and t["categories"][0]["minutes"] == 300
    line = act.yesterday_line(t, CAT, min_minutes=30)
    assert line == [{"label": "código", "minutes": 300}, {"label": "design", "minutes": 30}]
    assert act.day_totals(buckets, date(2026, 1, 1), TZ, CAT)["minutes"] == 0


def test_formato_dos_minutos():
    assert [act.fmt_minutes(m) for m in (0, 45, 60, 70, 125)] == ["0 min", "45 min", "1h", "1h10", "2h05"]


def test_sinal_de_uso_e_limpo_e_vira_balde():
    raw = {"event": "app_usage", "ts": DEP.timestamp(), "context": {
        "span_s": 300, "usage": [
            {"app": "com.figma.Desktop", "name": "Figma", "s": 250, "window_title": "Segredo.fig"},
            {"app": "", "s": 10}, {"app": "x", "s": -1}, "lixo",
        ]}}
    s = sig.normalize(raw, now=DEP + timedelta(seconds=5), stale_signal_min=10)
    assert s.event == "app_usage"
    assert s.context["usage"] == [{"app": "com.figma.Desktop", "s": 250.0, "name": "Figma"}]
    assert "window_title" not in json.dumps(s.context)
    b = act.bucket_from_signal(s.device_ts, s.context)
    assert b.start == DEP - timedelta(seconds=300) and b.seconds == {"com.figma.Desktop": 250.0}


def test_rota_manda_o_uso_para_o_balde_e_nao_para_o_log(cliente, monkeypatch):  # noqa: F811
    client, db, _ = cliente
    got = []

    async def record(db_, *, user_id, device_id, buckets, retention_days):
        got.extend(buckets)
        return len(buckets)

    monkeypatch.setattr("core.presence.activity_store.record", record)
    now = datetime.now(timezone.utc).timestamp()
    body = _post(client, [
        {"event": "app_usage", "ts": now, "context": {"span_s": 300, "usage": [{"app": "com.figma.Desktop", "s": 200}]}},
        {"event": "unlocked", "ts": now},
    ]).json()
    assert body["recorded"] == 1 and {r["event"] for r in db.store["rows"]} == {"unlocked"}
    assert len(got) == 1 and got[0].seconds == {"com.figma.Desktop": 200.0}
    assert body["config"]["usage_flush_s"] > 0


# ── redator ─────────────────────────────────────────────────────────────────

NOW_LOCAL = DEP.astimezone(TZ)
BEFORE = {"minutes": 75, "apps": [{"name": "Figma", "category": "design", "minutes": 70}]}


def test_lembrete_do_app_so_pergunta_sobre_a_rotina():
    f = cp.Facts(trigger="long_return", now_local=NOW_LOCAL, greeting="light", opener="l1", before_leave=BEFORE)
    assert cp.template(f)[0] == "E aí! Antes de sair, você estava usando Figma."
    assert cp.questions_allowed(f) == 0
    routine = {"source": "routine", "title": "almoço", "ref_json": {"phrase": "o almoço"}}
    f2 = cp.Facts(trigger="long_return", now_local=NOW_LOCAL, greeting="light", opener="l1",
                  before_leave=BEFORE, items=[routine])
    text = cp.template(f2)[0]
    assert text == "E aí! Como foi o almoço? Antes de sair, você estava usando Figma." and text.count("?") == 1
    data = json.loads(cp._facts_json(f))
    assert data["before_leave"] == {"apps": [{"name": "Figma", "tempo": "1h10", "category": "design"}]}


def test_bom_dia_com_ontem():
    f = cp.Facts(trigger="first_of_day", now_local=NOW_LOCAL.replace(hour=8),
                 yesterday=[{"label": "código", "minutes": 300}, {"label": "design", "minutes": 80}])
    assert cp.template(f)[0] == "Bom dia! Ontem foram 5h de código e 1h20 de design."


# ── volta longa com a fila vazia, mas com o que ele fazia ───────────────────


def test_volta_longa_sem_fila_fala_do_que_ele_fazia(bom_dia, monkeypatch):  # noqa: F811
    seen = {}

    async def before_leave(db, uid, departure):
        seen["departure"] = departure
        return BEFORE

    monkeypatch.setattr("core.presence.activity_store.before_leave", before_leave)
    arrival = datetime.now(timezone.utc) - timedelta(minutes=1)
    bom_dia.state["snap"] = {"state": "active", "busy": [], "first_of_day": None,
                             "last_arrival": {"kind": "arrival", "ts": arrival.isoformat(), "away_for_s": 55 * 60}}
    cid = asyncio.run(bom_dia.release.release_if_due(bom_dia.db, uuid4(), arrived=True))
    assert cid is not None
    (rec,) = bom_dia.state["recorded"]
    assert rec["trigger"] == "long_return" and "before_leave=" in rec["decision_reason"]
    assert abs((seen["departure"] - (arrival - timedelta(minutes=55))).total_seconds()) < 1
    (msg,) = bom_dia.state["pushed"]
    assert "você estava usando Figma" in msg["body"]
    assert "?" not in msg["body"]


def test_por_hora_soma_o_uso_e_diz_o_app_de_maior_tempo():
    d = date(2026, 11, 25)
    b1 = act.Bucket(start=datetime(2026, 11, 25, 9, 0, tzinfo=TZ), end=datetime(2026, 11, 25, 9, 5, tzinfo=TZ),
                    seconds={"com.figma.Desktop": 200, "com.apple.loginwindow": 100}, names={"com.figma.Desktop": "Figma"})
    b2 = act.Bucket(start=datetime(2026, 11, 25, 9, 30, tzinfo=TZ), end=datetime(2026, 11, 25, 9, 35, tzinfo=TZ),
                    seconds={"com.microsoft.VSCode": 300})
    outro_dia = act.Bucket(start=datetime(2026, 11, 26, 9, 0, tzinfo=TZ), end=datetime(2026, 11, 26, 9, 5, tzinfo=TZ),
                           seconds={"com.microsoft.VSCode": 300})
    h = act.hourly([b1, b2, outro_dia], d, TZ, CAT)
    assert len(h) == 24
    assert h[9] == {"hour": 9, "minutes": 8, "top": "VS Code", "category": "code"}  # loginwindow não conta
    assert h[10] == {"hour": 10, "minutes": 0, "top": None, "category": None}
