"""O estado de presença ao vivo, por usuário (docs/presence-attention-plan.md §4.2, F1).

Guarda em memória uma ``Machine`` por aparelho e a alimenta com cada lote que a
rota grava. O core roda ``--reload``: a memória some a cada save. Por isso,
antes de usar um usuário, a máquina é REFEITA a partir de ``presence_signal``
das últimas ``REPLAY_H`` horas (o que também lembra se o "bom dia" de hoje já
saiu). Gatilhos achados nessa reconstrução são passado: não são anunciados de
novo.

F1 só registra: o gatilho vai para o log (``[presence] gatilho …``). Quem fala
com ele é a F3.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from core.presence import state as st

logger = logging.getLogger(__name__)

#: Quanto do log a reconstrução relê: cobre a noite inteira e o dia anterior,
#: que é o que o ``first_of_day`` precisa.
REPLAY_H = 36

_STATE_PT = {st.AWAY: "ausente", st.ACTIVE: "ativo", st.BUSY: "ocupado", st.UNKNOWN: "desconhecido"}


def _fmt_dur(seconds: float | None) -> str:
    if seconds is None:
        return "?"
    minutes = int(round(seconds / 60))
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60}h{minutes % 60:02d}"


def describe(state: str, since: datetime | None, busy: tuple[str, ...], last_trigger: st.Trigger | None,
             rules: st.Rules) -> str:
    """Uma linha em português (diário do turno, painel)."""
    parts = [_STATE_PT.get(state, state)]
    if since is not None:
        parts.append(f"desde {since.astimezone(rules.tz):%H:%M}")
    if busy:
        parts.append("(" + ", ".join(busy) + ")")
    line = " ".join(parts)
    if last_trigger is not None:
        line += (
            f"; último gatilho: {last_trigger.kind} às "
            f"{last_trigger.ts.astimezone(rules.tz):%H:%M} depois de {_fmt_dur(last_trigger.away_for_s)} fora"
        )
    return line


def _sig_from_row(ts: datetime, event: str, idle_s: float | None, context: Any, late: bool) -> st.Sig:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return st.Sig(ts=ts, event=event, idle_s=idle_s, context=dict(context or {}), late=bool(late))


class PresenceTracker:
    def __init__(self) -> None:
        self._machines: dict[UUID, dict[str, st.Machine]] = {}
        self._locks: dict[UUID, asyncio.Lock] = {}

    def _lock(self, user_id: UUID) -> asyncio.Lock:
        return self._locks.setdefault(user_id, asyncio.Lock())

    async def _load(self, db: Any, user_id: UUID, rules: st.Rules) -> dict[str, st.Machine]:
        from sqlalchemy import text

        async with db.get_session() as session:
            rows = (await session.execute(
                text(
                    "SELECT device_id, COALESCE(device_ts, server_ts) AS ts, event, idle_s, "
                    "context_json, late FROM presence_signal WHERE user_id = :u "
                    "AND server_ts >= now() - make_interval(hours => :h) ORDER BY id"
                ),
                {"u": user_id, "h": REPLAY_H},
            )).all()
        machines: dict[str, st.Machine] = {}
        for r in rows:
            m = machines.setdefault(r.device_id, st.Machine(rules=rules))
            m.feed(_sig_from_row(r.ts, r.event, r.idle_s, r.context_json, r.late))
        return machines

    async def ensure(self, db: Any, user_id: UUID) -> None:
        """Garante a máquina do usuário em memória (refaz do banco se precisar).

        A rota chama isto ANTES de gravar o lote novo: se chamasse depois, a
        reconstrução já incluiria o lote e o ``feed`` o aplicaria duas vezes.
        """
        async with self._lock(user_id):
            if user_id not in self._machines:
                self._machines[user_id] = await self._load(db, user_id, st.rules_from_settings())

    async def feed(self, db: Any, user_id: UUID, device_id: str, signals: list[st.Sig]) -> list[st.Trigger]:
        await self.ensure(db, user_id)
        fired: list[st.Trigger] = []
        async with self._lock(user_id):
            machines = self._machines[user_id]
            m = machines.get(device_id)
            if m is None:
                m = machines[device_id] = st.Machine(rules=st.rules_from_settings())
            for s in signals:
                fired += m.feed(s)
        for t in fired:
            logger.info(
                "[presence] gatilho %s%s às %s (fora %s) — %s, evento %s",
                t.kind, " (atrasado, não fala)" if t.late else "",
                t.ts.isoformat(timespec="seconds"), _fmt_dur(t.away_for_s), user_id, t.event,
            )
        return fired

    async def snapshot(self, db: Any, user_id: UUID, now: datetime | None = None) -> dict[str, Any]:
        """O estado agora, juntando os aparelhos. Não mexe nas máquinas."""
        await self.ensure(db, user_id)
        now = now or datetime.now(timezone.utc)
        rules = st.rules_from_settings()
        async with self._lock(user_id):
            twins = {d: m.snapshot(now) for d, m in self._machines.get(user_id, {}).items()}
        state = st.combine([m.state for m in twins.values()])
        lead = next((m for m in twins.values() if m.state == state), None)
        last_trigger = max(
            (t for m in twins.values() for t in m.triggers), key=lambda t: t.ts, default=None,
        )
        # F3: o porteiro precisa do bom dia de hoje (mesmo que depois tenha havido
        # outra chegada) e da última chegada que vale (não atrasada).
        first_of_day = max(
            (t for m in twins.values() for t in m.triggers if t.kind == st.FIRST_OF_DAY),
            key=lambda t: t.ts, default=None,
        )
        last_arrival = max(
            (t for m in twins.values() for t in m.triggers if not t.late),
            key=lambda t: t.ts, default=None,
        )
        since = lead.since if lead else None
        busy = lead.busy if lead and state == st.BUSY else ()
        last_signal = max((m.last_signal for m in twins.values() if m.last_signal), default=None)
        return {
            "state": state,
            "since": since.isoformat() if since else None,
            "busy": list(busy),
            "locked": bool(lead.locked) if lead else None,
            "last_signal": last_signal.isoformat() if last_signal else None,
            "last_trigger": (
                {"kind": last_trigger.kind, "ts": last_trigger.ts.isoformat(),
                 "away_for_s": last_trigger.away_for_s, "late": last_trigger.late}
                if last_trigger else None
            ),
            "first_of_day": (
                {"ts": first_of_day.ts.isoformat(), "late": first_of_day.late} if first_of_day else None
            ),
            "last_arrival": (
                {"kind": last_arrival.kind, "ts": last_arrival.ts.isoformat(),
                 "away_for_s": last_arrival.away_for_s}
                if last_arrival else None
            ),
            "devices": {d: m.state for d, m in twins.items()},
            "line": describe(state, since, busy, last_trigger, rules),
        }

    def forget(self, user_id: UUID | None = None) -> None:
        """Esquece a memória (o próximo uso refaz do banco). Para testes e ajuste de regra."""
        if user_id is None:
            self._machines.clear()
        else:
            self._machines.pop(user_id, None)


_tracker: PresenceTracker | None = None


def get_tracker() -> PresenceTracker:
    global _tracker
    if _tracker is None:
        _tracker = PresenceTracker()
    return _tracker


async def timeline(db: Any, user_id: UUID, day_start: datetime, day_end: datetime,
                   now: datetime | None = None) -> dict[str, Any]:
    """A linha do tempo de um dia (painel): refeita do log, independente do tracker.

    Relê desde ``day_start - REPLAY_H`` para o estado das 0h e o "bom dia" saírem
    certos. As faixas são recortadas em ``[day_start, min(day_end, now))``.
    """
    from sqlalchemy import text

    now = now or datetime.now(timezone.utc)
    rules = st.rules_from_settings()
    end = min(day_end, now)
    async with db.get_session() as session:
        rows = (await session.execute(
            text(
                "SELECT id, device_id, COALESCE(device_ts, server_ts) AS ts, event, idle_s, "
                "context_json, late FROM presence_signal WHERE user_id = :u "
                "AND COALESCE(device_ts, server_ts) >= :a AND COALESCE(device_ts, server_ts) < :b "
                "ORDER BY id"
            ),
            {"u": user_id, "a": day_start - timedelta(hours=REPLAY_H), "b": end},
        )).all()

    machines: dict[str, st.Machine] = {}
    day_signals: list[dict[str, Any]] = []
    for r in rows:
        s = _sig_from_row(r.ts, r.event, r.idle_s, r.context_json, r.late)
        machines.setdefault(r.device_id, st.Machine(rules=rules)).feed(s)
        if s.ts >= day_start:
            day_signals.append({
                "ts": s.ts.isoformat(), "event": s.event, "idle_s": s.idle_s, "late": s.late,
                "device_id": r.device_id, "app": s.context.get("frontmost_app"),
                "mic_users": s.context.get("mic_users") or [],
            })

    devices = []
    for device_id, m in machines.items():
        m.advance(end)
        devices.append({
            "device_id": device_id,
            "segments": [
                {**seg, "start": seg["start"].isoformat(), "end": seg["end"].isoformat()}
                for seg in st.segments(m, day_start, end)
            ] if end > day_start else [],
            "triggers": [
                {"kind": t.kind, "ts": t.ts.isoformat(), "away_for_s": t.away_for_s,
                 "late": t.late, "event": t.event}
                for t in m.triggers if day_start <= t.ts < end
            ],
        })
    return {
        "day_start": day_start.isoformat(),
        "day_end": day_end.isoformat(),
        "until": end.isoformat(),
        "tz": str(rules.tz),
        "devices": devices,
        "signals": day_signals,
        "rules": {
            "away_idle_s": rules.away_idle_s, "arrival_min": rules.arrival_min,
            "signal_valid_min": rules.signal_valid_min, "day_starts_h": rules.day_starts_h,
            "meeting_apps": sorted(rules.meeting_apps), "mic_ignore": sorted(rules.mic_ignore),
        },
    }
