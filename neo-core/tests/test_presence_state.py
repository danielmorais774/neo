"""F1 do presence: a máquina de estados (docs/presence-attention-plan.md §4.2).

O caso principal é o DIA REAL da F0 (24/11, 29 sinais gravados em prod): fechar
a tampa, dark wake com heartbeat, Touch ID, pausas sem bloqueio.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from core.presence.state import (
    ACTIVE, ARRIVAL, AWAY, BUSY, FIRST_OF_DAY, UNKNOWN,
    Machine, Rules, Sig, busy_reasons, combine, replay, segments,
)

TZ = ZoneInfo("America/Fortaleza")
RULES = Rules(
    away_idle_s=300, arrival_min=15, signal_valid_min=30, day_starts_h=5, tz=TZ,
    meeting_apps=frozenset({"us.zoom.xos"}), mic_ignore=frozenset({"com.apple.CoreSpeech"}),
)


def at(hms: str, day: int = 24) -> datetime:
    h, m, s = map(int, hms.split(":"))
    return datetime(2026, 11, day, h, m, s, tzinfo=TZ).astimezone(timezone.utc)


def sig(hms, event, idle=None, day=24, late=False, **ctx):
    return Sig(ts=at(hms, day), event=event, idle_s=idle, context=ctx, late=late)


VSCODE = {"frontmost_app": "com.microsoft.VSCode"}
SIRI = {"mic_users": ["com.apple.CoreSpeech"]}

# Os 29 sinais de 24/11 (hora local, idle_s arredondado), como estão no banco.
DIA_F0 = [
    sig("11:38:05", "screen_sleep", 610, **VSCODE),
    sig("11:38:05", "locked", 611, **VSCODE),
    sig("11:38:06", "system_sleep", 611),
    sig("11:42:23", "screen_wake", 618),
    sig("11:42:23", "system_wake", 618),
    sig("11:42:25", "unlocked", 620),
    sig("11:42:35", "resumed", 880, **VSCODE),
    sig("11:44:35", "context", 0, **SIRI),
    sig("11:48:35", "idle", 74, **SIRI),
    sig("11:48:41", "resumed", 80, **SIRI),
    sig("11:50:41", "idle", 61, **SIRI),
    sig("11:51:27", "resumed", 107, **SIRI),
    sig("11:52:57", "context", 15, **VSCODE),
    sig("11:53:57", "idle", 75, **VSCODE),
    sig("12:03:59", "heartbeat", 676, **VSCODE),
    sig("12:05:13", "resumed", 750, **VSCODE),
    sig("12:06:43", "idle", 80, **VSCODE),
    sig("12:16:45", "heartbeat", 681, **VSCODE),
    sig("12:23:23", "screen_sleep", 1080, **VSCODE),
    sig("12:23:23", "system_sleep", 1080, **VSCODE),
    sig("12:23:24", "locked", 1080, **VSCODE),
    sig("12:33:27", "heartbeat", 1098),   # dark wake: o Mac "dormindo" manda sinal
    sig("12:49:41", "heartbeat", 1176),
    sig("12:59:29", "screen_wake", 1269),
    sig("12:59:29", "system_wake", 1269),
    sig("12:59:30", "unlocked", 1271),    # Touch ID: sem input, idle alto
    sig("12:59:32", "resumed", 3249, **VSCODE),
    sig("13:01:32", "idle", 72, **VSCODE),
    sig("13:07:25", "resumed", 425, **VSCODE),
]


def test_dia_real_da_f0():
    m = replay(DIA_F0, RULES, until=at("13:10:00"))
    estados = [(t.ts.astimezone(TZ).strftime("%H:%M:%S"), t.state, t.reason) for t in m.transitions]
    assert estados == [
        # A saída é o último input (11:27:55), não a hora do lock.
        ("11:27:55", AWAY, "screen_sleep"),
        ("11:42:25", ACTIVE, "unlocked"),
        # Pausa de 12,5 min sem bloquear: passou dos 5 min, contou como fora.
        ("11:52:42", AWAY, "idle"),
        ("12:05:13", ACTIVE, "resumed"),
        # Saiu às 12:05:23; o Mac bloqueou sozinho às 12:23 e dormiu (dark wakes no meio).
        ("12:05:23", AWAY, "idle"),
        ("12:59:30", ACTIVE, "unlocked"),
        ("13:00:20", AWAY, "idle"),
        ("13:07:25", ACTIVE, "resumed"),
    ]
    # 11:42 voltou depois de 14,5 min: abaixo dos 15, não é chegada. A primeira
    # chegada de verdade do dia (54 min fora) é o "bom dia" — no dia em que a
    # medição começou, é ela.
    gatilhos = [(t.kind, t.ts.astimezone(TZ).strftime("%H:%M"), round(t.away_for_s / 60)) for t in m.triggers]
    assert gatilhos == [(FIRST_OF_DAY, "12:59", 54)]
    assert m.state == ACTIVE and not m.locked


def test_siri_no_mic_nao_e_reuniao_mas_zoom_e():
    assert busy_reasons({"mic_users": ["com.apple.CoreSpeech"]}, RULES) == ()
    assert busy_reasons({"mic_users": ["us.zoom.xos", "com.apple.CoreSpeech"]}, RULES) == ("mic:us.zoom.xos",)
    assert busy_reasons({"frontmost_app": "us.zoom.xos", "fullscreen": True, "neo_live": True}, RULES) == (
        "fullscreen", "meeting_app:us.zoom.xos", "neo_live",
    )


def test_dark_wake_nao_e_chegada():
    m = replay([
        sig("22:00:00", "locked", 5),
        sig("22:00:01", "system_sleep", 6),
        sig("03:10:00", "heartbeat", 0, day=25),   # idle baixo e mesmo assim bloqueado
        sig("03:10:01", "resumed", 2, day=25),    # mexeu no mouse na tela de bloqueio
    ], RULES)
    assert m.state == AWAY and m.triggers == []


def test_bom_dia_uma_vez_e_chegada_depois():
    m = replay([
        sig("23:30:00", "locked", 10, day=23),
        sig("07:40:00", "unlocked", 30000),
        sig("12:00:00", "locked", 20),
        sig("14:05:00", "unlocked", 900),
        sig("14:20:00", "locked", 1),
        sig("14:28:00", "unlocked", 1),           # 8 min fora: nada
    ], RULES)
    assert [(t.kind, t.ts.astimezone(TZ).hour) for t in m.triggers] == [(FIRST_OF_DAY, 7), (ARRIVAL, 14)]
    assert round(m.triggers[1].away_for_s / 60) == 125


def test_virada_da_madrugada_antes_das_5h_nao_e_bom_dia():
    m = replay([
        sig("01:00:00", "locked", 0, day=25),
        sig("03:00:00", "unlocked", 0, day=25),   # 2h fora, mas antes das 5h
        sig("04:00:00", "locked", 0, day=25),
        sig("06:00:00", "unlocked", 0, day=25),
    ], RULES)
    assert [t.kind for t in m.triggers] == [ARRIVAL, FIRST_OF_DAY]


def test_sinal_atrasado_conta_mas_marca_late():
    m = replay([
        sig("22:00:00", "locked", 0, day=23),
        sig("08:00:00", "unlocked", 0, late=True),
    ], RULES)
    assert m.state == ACTIVE
    assert m.triggers[0].kind == FIRST_OF_DAY and m.triggers[0].late is True
    # O "bom dia" do dia foi consumido: a próxima volta é chegada comum.
    m.feed(sig("10:00:00", "locked", 0))
    m.feed(sig("11:00:00", "unlocked", 0))
    assert m.triggers[-1].kind == ARRIVAL


def test_ocupado_nao_vira_ausente_por_ociosidade():
    zoom = {"mic_users": ["us.zoom.xos"], "frontmost_app": "us.zoom.xos"}
    m = replay([
        sig("10:00:00", "unlocked", 0, **VSCODE),
        sig("10:01:00", "context", 30, **zoom),
        sig("10:02:00", "idle", 90, **zoom),
        sig("10:12:00", "heartbeat", 690, **zoom),   # um heartbeat a cada 10 min
        sig("10:22:00", "heartbeat", 1290, **zoom),
        sig("10:32:00", "heartbeat", 1890, **zoom),
        sig("10:40:00", "heartbeat", 2370, **zoom),
    ], RULES, until=at("10:41:00"))
    assert m.state == BUSY and m.busy == ("mic:us.zoom.xos", "meeting_app:us.zoom.xos")
    # A reunião acabou: a pausa recomeça agora, não às 10:00:30.
    m.feed(sig("10:45:00", "context", 2670, **VSCODE))
    assert m.state == ACTIVE
    m.advance(at("10:49:00"))
    assert m.state == ACTIVE
    m.advance(at("10:50:01"))
    assert m.state == AWAY and m.since == at("10:45:00")


def test_silencio_estando_presente_vira_unknown_e_ausente_continua_ausente():
    presente = replay([sig("09:00:00", "unlocked", 0), sig("09:05:00", "heartbeat", 10)], RULES)
    assert presente.snapshot(at("09:34:00")).state == ACTIVE
    snap = presente.snapshot(at("09:36:00"))
    assert snap.state == UNKNOWN and snap.since == at("09:05:00")
    assert presente.state == ACTIVE, "snapshot não mexe na máquina"

    ausente = replay([sig("09:00:00", "locked", 0)], RULES, until=at("20:00:00"))
    assert ausente.state == AWAY


def test_unknown_volta_pela_chegada_com_o_tempo_desde_o_ultimo_sinal():
    m = replay([sig("09:00:00", "unlocked", 0), sig("09:05:00", "heartbeat", 10)], RULES)
    m.feed(sig("10:30:00", "app_opened", None))
    assert m.state == ACTIVE
    assert m.triggers[-1].kind == ARRIVAL and round(m.triggers[-1].away_for_s / 60) == 85


def test_saida_nunca_recua_para_antes_da_ultima_transicao():
    # Touch ID: unlock sem input deixa o idle alto; se bloquear logo, o idle_s
    # mandaria a saída para antes da chegada.
    m = replay([
        sig("08:00:00", "locked", 0),
        sig("09:00:00", "unlocked", 3600),
        sig("09:01:00", "locked", 3660),
    ], RULES)
    assert m.transitions[-1].state == AWAY and m.transitions[-1].ts == at("09:00:00")


def test_segmentos_da_janela_e_combinacao_de_aparelhos():
    m = replay(DIA_F0, RULES, until=at("13:10:00"))
    segs = segments(m, at("11:00:00"), at("13:10:00"))
    assert segs[0]["state"] == UNKNOWN and segs[0]["reason"] == "no_data"
    assert segs[1]["state"] == AWAY and segs[1]["start"] == at("11:27:55")
    assert segs[-1]["state"] == ACTIVE and segs[-1]["end"] == at("13:10:00")
    assert sum((s["end"] - s["start"]).total_seconds() for s in segs) == 130 * 60
    assert combine([AWAY, BUSY]) == BUSY
    assert combine([UNKNOWN, AWAY]) == AWAY
    assert combine([]) == UNKNOWN


def test_machine_vazia_e_unknown():
    assert Machine(rules=RULES).snapshot(at("10:00:00")).state == UNKNOWN


# ── diário do turno (ai_service._log_presence) ───────────────────────────────


def test_diario_do_turno_ganha_a_linha_de_presenca(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from uuid import uuid4

    from core.presence import tracker as tracker_mod
    from modules.desktop.ai_service import AIService

    class _Slog:
        def __init__(self):
            self.events = []

        def log_event(self, title, details=""):
            self.events.append((title, details))

    class _Tracker:
        def __init__(self, boom=False):
            self.boom = boom

        async def snapshot(self, db, uid):
            if self.boom:
                raise RuntimeError("banco fora")
            return {"line": "ativo desde 12:59"}

    def rodar(flag, tracker):
        monkeypatch.setattr(tracker_mod, "get_tracker", lambda: tracker)
        fake = SimpleNamespace(db=object(), settings=SimpleNamespace(neo_presence_enabled=flag))
        slog = _Slog()
        asyncio.run(AIService._log_presence(fake, slog, str(uuid4())))
        return slog.events

    assert rodar(True, _Tracker()) == [("Presença", "- ativo desde 12:59")]
    assert rodar(False, _Tracker()) == []
    assert rodar(True, _Tracker(boom=True)) == []


# ── teste rápido: sinais simulados (core/presence/simulate.py) ──────────────


def test_volta_simulada_finge_o_tempo_fora_e_nunca_e_o_bom_dia():
    m = replay([sig("08:00:00", "unlocked", 0)], RULES)
    m.greeted_on = None   # cenário: o bom dia de hoje ainda não saiu
    m.feed(sig("10:00:00", "locked", 0, synthetic=True))
    assert m.state == AWAY and m.locked and m.synthetic_lock
    m.feed(sig("10:00:05", "unlocked", 0, synthetic=True, synthetic_away_s=16 * 60))
    assert m.state == ACTIVE
    t = m.triggers[-1]
    assert t.kind == ARRIVAL and round(t.away_for_s / 60) == 16
    assert m.greeted_on is None, "simulação não consome o bom dia de verdade"


def test_saida_simulada_esquecida_acaba_na_primeira_entrada_real():
    m = replay([sig("10:00:00", "unlocked", 0), sig("10:01:00", "locked", 0, synthetic=True)], RULES)
    m.feed(sig("10:05:00", "heartbeat", 240))
    assert m.state == AWAY, "heartbeat não é volta"
    m.feed(sig("10:07:00", "resumed", 120))                 # mexeu de verdade depois de 2 min parado
    assert m.state == ACTIVE and not m.locked
    # Bloqueio de verdade continua imune ao `resumed` (tela de bloqueio).
    m.feed(sig("10:10:00", "locked", 0))
    m.feed(sig("10:12:00", "resumed", 120))
    assert m.state == AWAY and m.locked
