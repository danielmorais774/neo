"""A máquina de estados do presence (docs/presence-attention-plan.md §4.2, F1). Pura.

Entra a sequência de sinais do Mac (``presence_signal``); sai o estado
(``away`` / ``active`` / ``busy`` / ``unknown``), as transições com hora e os
gatilhos de chegada (``first_of_day``, ``arrival``). Sem banco, sem relógio do
sistema: o tempo é o ``ts`` dos sinais e o ``now`` que quem chama passa. É o que
deixa a timeline do painel e o tracker ao vivo darem sempre a mesma resposta
para os mesmos sinais.

Regras que vieram dos dados da F0 (24/11), e não do papel:

- **Bloqueado é um fato à parte do estado.** ``resumed`` chega com o Mac
  bloqueado (mexer no mouse na tela de bloqueio é input de hardware). Só
  ``unlocked``/``session_active`` desfazem o bloqueio.
- **``heartbeat`` nunca é chegada.** O Mac acorda sozinho por instantes durante
  o sono (*dark wake*: heartbeats às 12h33 e 12h49 com ele dormindo desde 12h23).
- **A saída é o último input, não a hora do lock.** O Mac bloqueou sozinho às
  12h23 depois de 18 min parado: a ausência começou às 12h05. Mas o
  ``idle_s`` do macOS não anda com o Mac dormindo (e um unlock por Touch ID não
  zera), então a hora da saída nunca recua para antes da última transição.
- **Ocupado não vira ausente por ociosidade** (vídeo em tela cheia, reunião
  ouvindo). Quando deixa de estar ocupado, a pausa recomeça dali.
- **``unknown`` só a partir de presente.** Se ele saiu (bloqueou, dormiu), o
  silêncio é esperado e o estado continua ``away``. ``unknown`` é "estava aqui e
  os sinais pararam" (app fechou, rede caiu).
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

AWAY = "away"
ACTIVE = "active"
BUSY = "busy"
UNKNOWN = "unknown"
PRESENT = (ACTIVE, BUSY)

#: Mostram que ele está na frente do Mac (se não estiver bloqueado).
PRESENT_EVENTS = frozenset({"unlocked", "resumed", "app_opened", "session_active"})
#: Mostram que ele saiu.
LEAVE_EVENTS = frozenset({
    "locked", "screen_sleep", "system_sleep", "session_inactive", "screensaver_start",
})
#: Depois destes, só ``unlocked``/``session_active`` devolvem a presença.
LOCK_EVENTS = frozenset({"locked", "session_inactive"})
UNLOCK_EVENTS = frozenset({"unlocked", "session_active"})

FIRST_OF_DAY = "first_of_day"
ARRIVAL = "arrival"


@dataclass(frozen=True)
class Rules:
    """Os limiares, de ``[presence]`` no neo.toml (``rules_from_settings``)."""

    away_idle_s: float = 300.0
    arrival_min: float = 15.0
    signal_valid_min: float = 30.0
    day_starts_h: int = 5
    tz: ZoneInfo = field(default_factory=lambda: ZoneInfo("America/Fortaleza"))
    meeting_apps: frozenset[str] = frozenset()
    mic_ignore: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Sig:
    ts: datetime
    event: str
    idle_s: float | None = None
    context: dict[str, Any] = field(default_factory=dict)
    late: bool = False


@dataclass(frozen=True)
class Transition:
    #: Quando o estado novo COMEÇOU (para ``away``: a hora da saída).
    ts: datetime
    state: str
    #: O que causou: o evento, ``idle`` (pausa longa) ou ``silence`` (sinais pararam).
    reason: str
    busy: tuple[str, ...] = ()


@dataclass(frozen=True)
class Trigger:
    kind: str
    ts: datetime
    #: Quanto tempo ficou fora; ``None`` quando não se sabe (sem histórico).
    away_for_s: float | None
    #: Veio de sinal atrasado (buffer do desktop): conta para o dia, mas não fala.
    late: bool
    event: str


def busy_reasons(context: dict[str, Any], rules: Rules) -> tuple[str, ...]:
    """Por que ele está ocupado, a partir do contexto do último sinal."""
    out: list[str] = []
    mic = [u for u in (context.get("mic_users") or []) if u not in rules.mic_ignore]
    if mic:
        out.append("mic:" + ",".join(mic))
    if context.get("fullscreen"):
        out.append("fullscreen")
    app = context.get("frontmost_app")
    if app and app in rules.meeting_apps:
        out.append(f"meeting_app:{app}")
    if context.get("neo_live"):
        out.append("neo_live")
    return tuple(out)


@dataclass
class Machine:
    """Estado de UM aparelho. ``feed`` um sinal por vez, em ordem de chegada."""

    rules: Rules
    state: str = UNKNOWN
    since: datetime | None = None
    locked: bool = False
    #: Último input antes da pausa em curso (``idle`` recebido, ``resumed`` não).
    idle_start: datetime | None = None
    last_signal: datetime | None = None
    context: dict[str, Any] = field(default_factory=dict)
    busy: tuple[str, ...] = ()
    #: Dia (local) em que o ``first_of_day`` já saiu.
    greeted_on: date | None = None
    #: O bloqueio veio de uma saída SIMULADA (teste rápido). Uma entrada real
    #: depois de uma pausa (``resumed`` de verdade) desfaz: o Mac nunca esteve
    #: bloqueado, e um teste esquecido não pode deixá-lo "fora" para sempre.
    synthetic_lock: bool = False
    transitions: list[Transition] = field(default_factory=list)
    triggers: list[Trigger] = field(default_factory=list)

    # ── tempo ────────────────────────────────────────────────────────────

    def _set(self, state: str, ts: datetime, reason: str) -> None:
        if self.since is not None and ts < self.since:
            ts = self.since
        busy = self.busy if state == BUSY else ()
        if state == self.state and busy == (self.transitions[-1].busy if self.transitions else ()):
            return
        self.state, self.since = state, ts
        self.transitions.append(Transition(ts=ts, state=state, reason=reason, busy=busy))

    def advance(self, now: datetime) -> None:
        """As transições que só dependem do relógio (pausa longa, silêncio)."""
        r = self.rules
        if (
            self.state == ACTIVE
            and self.idle_start is not None
            and now - self.idle_start >= timedelta(seconds=r.away_idle_s)
        ):
            self._set(AWAY, self.idle_start, "idle")
        if (
            self.state in PRESENT
            and self.last_signal is not None
            and now - self.last_signal > timedelta(minutes=r.signal_valid_min)
        ):
            self._set(UNKNOWN, self.last_signal, "silence")

    # ── sinais ───────────────────────────────────────────────────────────

    def _departure(self, sig: Sig) -> datetime:
        if self.idle_start is not None:
            return self.idle_start
        if sig.idle_s is not None:
            return sig.ts - timedelta(seconds=sig.idle_s)
        return sig.ts

    def _arrival(self, sig: Sig, away_since: datetime | None, *, allow_first: bool = True) -> Trigger | None:
        r = self.rules
        local = sig.ts.astimezone(r.tz)
        day_start = local.replace(hour=r.day_starts_h, minute=0, second=0, microsecond=0)
        away_for = (sig.ts - away_since).total_seconds() if away_since is not None else None
        long_enough = away_for is not None and away_for >= r.arrival_min * 60
        spans_day_start = away_since is None or away_since.astimezone(r.tz) < day_start
        kind = None
        if allow_first and local >= day_start and self.greeted_on != local.date() and (long_enough or spans_day_start):
            kind = FIRST_OF_DAY
            self.greeted_on = local.date()
        elif long_enough:
            kind = ARRIVAL
        if kind is None:
            return None
        trig = Trigger(kind=kind, ts=sig.ts, away_for_s=away_for, late=sig.late, event=sig.event)
        self.triggers.append(trig)
        return trig

    def feed(self, sig: Sig) -> list[Trigger]:
        """Aplica um sinal. Devolve os gatilhos que ele disparou (0 ou 1)."""
        if self.last_signal is not None and sig.ts < self.last_signal:
            sig = Sig(ts=self.last_signal, event=sig.event, idle_s=sig.idle_s,
                      context=sig.context, late=sig.late)
        self.advance(sig.ts)
        if sig.context:
            self.context = dict(sig.context)
        was_busy = bool(self.busy)
        self.busy = busy_reasons(self.context, self.rules)
        if was_busy and not self.busy and self.idle_start is not None:
            # Estava vendo/ouvindo: a pausa recomeça agora, não lá atrás.
            self.idle_start = sig.ts
        self.last_signal = sig.ts
        e = sig.event
        here = BUSY if self.busy else ACTIVE

        if e == "idle":
            if sig.idle_s is not None:
                self.idle_start = sig.ts - timedelta(seconds=sig.idle_s)
            self._refresh_busy(sig.ts)
            return []

        synthetic = bool(sig.context.get("synthetic"))
        if e in LEAVE_EVENTS:
            if e in LOCK_EVENTS:
                self.locked = True
                self.synthetic_lock = synthetic
            departure = self._departure(sig)
            self.idle_start = None
            if self.state != AWAY:
                self._set(AWAY, departure, e)
            return []

        if e in UNLOCK_EVENTS:
            self.locked = False
            self.synthetic_lock = False

        if e in PRESENT_EVENTS:
            if self.locked and self.synthetic_lock and e == "resumed" and not synthetic:
                # Saída simulada, e ele mexeu de verdade depois de uma pausa: voltou.
                self.locked = self.synthetic_lock = False
            if self.locked:
                return []
            self.idle_start = None
            if self.state in (AWAY, UNKNOWN):
                away_since = self.since
                pretend = sig.context.get("synthetic_away_s")
                if synthetic and pretend:
                    # Teste rápido: "voltei depois de N min" sem esperar N min.
                    away_since = sig.ts - timedelta(seconds=float(pretend))
                self._set(here, sig.ts, e)
                # Simulação nunca é o "bom dia" de verdade (nem o consome).
                trig = self._arrival(sig, away_since, allow_first=not synthetic)
                return [trig] if trig else []
            self._refresh_busy(sig.ts)
            return []

        # heartbeat, context, screen_wake, system_wake, screensaver_stop
        if self.state == UNKNOWN and not self.locked and e in ("heartbeat", "context") \
                and sig.idle_s is not None:
            if sig.idle_s < self.rules.away_idle_s:
                self._set(here, sig.ts, e)
            else:
                self._set(AWAY, sig.ts - timedelta(seconds=sig.idle_s), e)
            return []
        self._refresh_busy(sig.ts)
        return []

    def _refresh_busy(self, ts: datetime) -> None:
        if self.state in PRESENT:
            self._set(BUSY if self.busy else ACTIVE, ts, "context")

    def snapshot(self, now: datetime) -> "Machine":
        """Uma cópia avançada até ``now``, sem mexer nesta."""
        twin = copy.deepcopy(self)
        twin.advance(now)
        return twin


def combine(states: list[str]) -> str:
    """Vários aparelhos: vale o mais presente (§4.2)."""
    for s in (BUSY, ACTIVE, AWAY):
        if s in states:
            return s
    return UNKNOWN


def replay(signals: list[Sig], rules: Rules, *, until: datetime | None = None) -> Machine:
    """A máquina de UM aparelho depois desta sequência (e avançada até ``until``)."""
    m = Machine(rules=rules)
    for s in signals:
        m.feed(s)
    if until is not None:
        m.advance(until)
    return m


def segments(m: Machine, start: datetime, end: datetime) -> list[dict[str, Any]]:
    """As transições como faixas ``[início, fim)`` recortadas na janela."""
    out: list[dict[str, Any]] = []
    marks = list(m.transitions)
    for i, t in enumerate(marks):
        seg_end = marks[i + 1].ts if i + 1 < len(marks) else end
        a, b = max(t.ts, start), min(seg_end, end)
        if b <= a:
            continue
        out.append({"state": t.state, "start": a, "end": b, "reason": t.reason, "busy": list(t.busy)})
    if not out or out[0]["start"] > start:
        first_end = out[0]["start"] if out else end
        out.insert(0, {"state": UNKNOWN, "start": start, "end": first_end, "reason": "no_data", "busy": []})
    return out


def rules_from_settings() -> Rules:
    from shared.ajustes import ajustes
    from shared.config import get_settings

    p = ajustes().presence
    tz_name = getattr(get_settings(), "scheduler_timezone", "America/Fortaleza") or "America/Fortaleza"
    return Rules(
        away_idle_s=p.away_idle_s,
        arrival_min=p.arrival_min,
        signal_valid_min=p.signal_valid_min,
        day_starts_h=p.day_starts_h,
        tz=ZoneInfo(tz_name),
        meeting_apps=frozenset(p.meeting_apps),
        mic_ignore=frozenset(p.mic_ignore),
    )
