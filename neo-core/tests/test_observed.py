"""Rotina observada (docs/presence-attention-plan.md §20.7, V4): rollup das saídas e detector."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from core.presence import observed as ob
from core.presence import routine as rt
from core.presence import state as st
from core.presence.observed_store import compute, due

TZ = ZoneInfo("America/Fortaleza")
RULES = st.Rules(tz=TZ, day_starts_h=5)
CFG = ob.Settings(cluster_min=30, min_occurrences=6, min_ratio=0.6, lookback_weeks=4, day_min_known_min=120)


def _t(d: date, hh: int, mm: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=TZ)


def _seg(state: str, a: datetime, b: datetime, reason: str = "x") -> dict:
    return {"state": state, "start": a, "end": b, "reason": reason, "busy": []}


D = date(2026, 11, 23)  # segunda


# ── rollup ───────────────────────────────────────────────────────────────


def test_saidas_juntam_volta_curta_e_ignoram_a_em_curso_e_as_curtas():
    segs = [
        _seg(st.ACTIVE, _t(D, 8), _t(D, 12)),
        _seg(st.AWAY, _t(D, 12), _t(D, 13, 30), "idle"),
        _seg(st.ACTIVE, _t(D, 13, 30), _t(D, 13, 32)),  # desbloqueou 2 min
        _seg(st.AWAY, _t(D, 13, 32), _t(D, 14), "locked"),
        _seg(st.ACTIVE, _t(D, 14), _t(D, 16)),
        _seg(st.AWAY, _t(D, 16), _t(D, 16, 10), "idle"),  # 10 min: curta
        _seg(st.ACTIVE, _t(D, 16, 10), _t(D, 18)),
        _seg(st.AWAY, _t(D, 18), _t(D, 19), "locked"),  # em curso
    ]
    out = ob.absences([segs], until=_t(D, 19), min_min=20, merge_gap_min=5)
    assert [(a.start, a.end, a.reason) for a in out] == [(_t(D, 12), _t(D, 14), "idle")]


def test_outro_aparelho_presente_anula_a_saida():
    mac = [_seg(st.ACTIVE, _t(D, 8), _t(D, 12)), _seg(st.AWAY, _t(D, 12), _t(D, 14)),
           _seg(st.ACTIVE, _t(D, 14), _t(D, 15))]
    outro = [_seg(st.UNKNOWN, _t(D, 8), _t(D, 12, 30)), _seg(st.ACTIVE, _t(D, 12, 30), _t(D, 15))]
    out = ob.absences([mac, outro], until=_t(D, 15), min_min=20, merge_gap_min=5)
    assert [(a.start, a.end) for a in out] == [(_t(D, 12), _t(D, 12, 30))]


def test_minutos_conhecidos_partem_no_comeco_do_dia_logico():
    segs = [_seg(st.ACTIVE, _t(D, 22), _t(D + timedelta(days=1), 1)),
            _seg(st.AWAY, _t(D + timedelta(days=1), 1), _t(D + timedelta(days=1), 8)),
            _seg(st.UNKNOWN, _t(D + timedelta(days=1), 8), _t(D + timedelta(days=1), 9))]
    out = ob.known_minutes([segs], tz=TZ, day_starts_h=5)
    # 22h–5h é do dia D (a madrugada é da noite anterior); 5h–8h já é do dia seguinte.
    assert out[D] == {"known": 420.0, "away": 240.0}
    assert out[D + timedelta(days=1)] == {"known": 180.0, "away": 180.0}


def test_minuto_do_dia_logico_passa_de_1440_na_madrugada():
    assert ob.logical_day(_t(D + timedelta(days=1), 0, 30), TZ, 5) == D
    assert ob.minute_of(_t(D + timedelta(days=1), 0, 30), D, TZ) == 1470
    assert ob.hhmm(1470) == "00:30"


def test_compute_pelo_log_comeca_no_primeiro_dia_inteiro_e_ignora_simulado():
    d0 = date(2026, 11, 24)
    sigs = [
        st.Sig(ts=_t(d0, 11, 38), event="app_opened", idle_s=0),
        st.Sig(ts=_t(d0, 12), event="locked"),  # antes do 1º dia inteiro: fica de fora
        st.Sig(ts=_t(d0, 13), event="unlocked", idle_s=0),
        st.Sig(ts=_t(d0, 23, 50), event="locked"),
        st.Sig(ts=_t(d0 + timedelta(days=1), 8, 40), event="unlocked", idle_s=0),
        st.Sig(ts=_t(d0 + timedelta(days=1), 12), event="locked"),
        st.Sig(ts=_t(d0 + timedelta(days=1), 13, 20), event="unlocked", idle_s=0),
    ]
    now = _t(d0 + timedelta(days=2), 9)
    safe_from, items, days = compute({"mac": sigs}, RULES, now, min_min=20, merge_gap_min=5)
    assert safe_from == _t(d0 + timedelta(days=1), 5)
    # A noite (23h50 → 8h40) começa antes do início seguro: fica para a passada que a viu inteira.
    assert [(a.start, a.end) for a in items] == [(_t(d0 + timedelta(days=1), 12), _t(d0 + timedelta(days=1), 13, 20))]
    assert list(days) == [d0 + timedelta(days=1)]


def test_uma_passada_por_dia_logico():
    now = _t(D, 10)
    assert due(None, now, RULES)
    assert not due(_t(D, 6), now, RULES)
    assert due(_t(D, 4), now, RULES)  # 4h de segunda ainda é domingo
    assert not due(_t(D, 4), _t(D, 4, 30), RULES)


# ── detector ─────────────────────────────────────────────────────────────


def _weekdays(n: int, start: date = date(2026, 11, 2)) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def test_almoco_nos_dias_de_semana_vira_um_candidato_so():
    days = _weekdays(15)
    items = [ob.Absence(_t(d, 12, (i * 7) % 20), _t(d, 13, 30), "locked") for i, d in enumerate(days)]
    out = ob.detect(items, days, today=date(2026, 11, 26), tz=TZ, day_starts_h=5, settings=CFG)
    assert len(out) == 1
    p = out[0].as_dict()
    assert (p["day_class"], p["kind"], p["status"]) == ("weekdays", "away", "candidate")
    assert p["start"].startswith("12:") and p["end"] == "13:30"
    assert p["occurrences"] == 15 and p["class_days"] == 15


def test_sono_atravessa_o_comeco_do_dia_e_vale_todos_os_dias():
    days = [date(2026, 11, 1) + timedelta(days=i) for i in range(20)]
    items = [ob.Absence(_t(d, 23, 40) + timedelta(minutes=(i % 5) * 10), _t(d + timedelta(days=1), 8), "system_sleep")
             for i, d in enumerate(days)]
    out = ob.detect(items, days, today=date(2026, 11, 22), tz=TZ, day_starts_h=5, settings=CFG)
    assert [(p.day_class, p.kind, p.status) for p in out] == [("daily", "sleep", "candidate")]
    assert out[0].as_dict()["end"] == "08:00"


def test_poucos_dias_fica_formando_e_rotina_gravada_cobre():
    days = _weekdays(3, date(2026, 11, 23))
    items = [ob.Absence(_t(d, 19), _t(d, 20, 30), "locked") for d in days]
    out = ob.detect(items, days, today=date(2026, 11, 26), tz=TZ, day_starts_h=5, settings=CFG)
    assert [(p.day_class, p.status) for p in out] == [("weekdays", "forming")]

    aula = rt.Routine(entity_id="r1", name="Aula", schedule=rt.Schedule(
        activity="aula", days=("mon", "tue", "wed"), start="19:00", end="20:30"))
    windows = {d: rt.windows_for_day([aula], d, TZ) for d in days}
    out = ob.detect(items, days, today=date(2026, 11, 26), tz=TZ, day_starts_h=5, settings=CFG,
                    windows_by_day=windows)
    assert [(p.status, p.covered_by) for p in out] == [("covered", "aula")]


def test_padrao_de_um_dia_da_semana_so_nao_vira_dias_de_semana():
    days = _weekdays(15)
    items = [ob.Absence(_t(d, 18), _t(d, 19, 30), "locked") for d in days if d.weekday() == 2]  # quartas
    out = ob.detect(items, days, today=date(2026, 11, 26), tz=TZ, day_starts_h=5,
                    settings=ob.Settings(min_occurrences=3, min_ratio=0.6))
    assert [(p.day_class, p.status, p.occurrences, p.class_days) for p in out] == [("wed", "candidate", 3, 3)]


def test_dia_fora_da_janela_ou_de_hoje_nao_conta():
    days = _weekdays(3, date(2026, 11, 23)) + [date(2026, 11, 26)]
    items = [ob.Absence(_t(d, 12), _t(d, 13), "locked") for d in days]
    out = ob.detect(items, days, today=date(2026, 11, 26), tz=TZ, day_starts_h=5, settings=CFG)
    assert out[0].occurrences == 3 and out[0].class_days == 3


def test_recusa_vale_com_o_inicio_mexendo_um_pouco():
    days = _weekdays(10)
    items = [ob.Absence(_t(d, 12, 20), _t(d, 13, 30), "locked") for d in days]
    out = ob.detect(items, days, today=date(2026, 11, 26), tz=TZ, day_starts_h=5, settings=CFG,
                    dismissed=["weekdays:away:1200"])
    assert out[0].status == "dismissed" and out[0].id == "weekdays:away:1230"


def test_fuso_utc_na_entrada_nao_muda_o_dia():
    d = date(2026, 11, 24)
    a = datetime(2026, 11, 25, 3, 30, tzinfo=timezone.utc)  # 0h30 em Fortaleza
    assert ob.logical_day(a, TZ, 5) == d
