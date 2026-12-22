"""Rotina observada no banco: rollup das saídas, backfill e o relatório da tela (presence-attention §20.7, V4).

Duas tabelas (migration ``pa7b8s9e0n1c``), por SQL cru como o ``presence_signal``:

- ``presence_absence(user_id, start_ts, end_ts, reason)``: as saídas ≥
  ``absence_min_min``. O ``presence_signal`` só guarda 14 dias; daqui sai o
  histórico de ``absence_retention_days`` (120) que o detector precisa.
- ``presence_day(user_id, day, known_min, away_min, rolled_at)``: quanto de cada
  dia lógico teve estado conhecido (o dia sem o Mac ligado não conta contra o
  padrão) e quando o rollup passou.

**Rollup** (``rollup``): refaz a máquina de estados com TODO o log que ainda
existe (sem os sinais simulados) e regrava as saídas a partir do primeiro dia
completo do log. O que é mais velho que isso foi gravado quando o log ainda
existia e fica como está. Idempotente: rodar duas vezes dá o mesmo. A primeira
passada é o backfill.

Roda uma vez por dia lógico (``rollup_loop``, ou a tela pedindo). Nunca levanta:
sem as tabelas (migration ainda não rodou), não grava e o relatório vem vazio.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from core.presence import observed as ob
from core.presence import state as st

logger = logging.getLogger(__name__)

_LOOP_S = 3600.0
_BOOT_DELAY_S = 90.0
_warned_missing = False


def _missing(exc: Exception) -> bool:
    global _warned_missing
    msg = str(exc)
    if ("presence_absence" in msg or "presence_day" in msg) and (
            "does not exist" in msg or "UndefinedTable" in type(exc).__name__):
        if not _warned_missing:
            logger.warning("[observed] tabelas presence_absence/presence_day ausentes — rode a migration pa7b8s9e0n1c")
            _warned_missing = True
        return True
    return False


async def _signals(db: Any, user_id: UUID) -> dict[str, list[st.Sig]]:
    """O log inteiro do usuário, por aparelho, sem os sinais simulados (teste rápido)."""
    from sqlalchemy import text

    from core.presence.tracker import _sig_from_row

    async with db.get_session() as session:
        rows = (await session.execute(
            text(
                "SELECT device_id, COALESCE(device_ts, server_ts) AS ts, event, idle_s, context_json, late "
                "FROM presence_signal WHERE user_id = :u ORDER BY id"
            ),
            {"u": user_id},
        )).all()
    out: dict[str, list[st.Sig]] = {}
    for r in rows:
        s = _sig_from_row(r.ts, r.event, r.idle_s, r.context_json, r.late)
        if s.context.get("synthetic"):
            continue
        out.setdefault(r.device_id, []).append(s)
    return out


def compute(signals: dict[str, list[st.Sig]], rules: st.Rules, now: datetime, *, min_min: float,
            merge_gap_min: float) -> tuple[datetime | None, list[ob.Absence], dict[date, dict[str, float]]]:
    """``(início seguro, saídas, dias completos)`` a partir do log. Puro (sem banco).

    Início seguro = o começo do primeiro dia lógico inteiro dentro do log. Só as
    saídas que começam dali em diante, e só os dias completos (fim ≤ ``now``).
    """
    first = min((s[0].ts for s in signals.values() if s), default=None)
    if first is None:
        return None, [], {}
    devices = []
    for sigs in signals.values():
        m = st.replay(sigs, rules, until=now)
        devices.append(st.segments(m, first, now))
    d0 = ob.logical_day(first, rules.tz, rules.day_starts_h)
    safe_from = ob.day_start(d0, rules.tz, rules.day_starts_h)
    if safe_from < first:
        safe_from = ob.day_start(d0 + timedelta(days=1), rules.tz, rules.day_starts_h)
    items = [a for a in ob.absences(devices, until=now, min_min=min_min, merge_gap_min=merge_gap_min)
             if a.start >= safe_from]
    per_day = ob.known_minutes(devices, tz=rules.tz, day_starts_h=rules.day_starts_h)
    full = {
        d: v for d, v in per_day.items()
        if ob.day_start(d, rules.tz, rules.day_starts_h) >= safe_from
        and ob.day_start(d + timedelta(days=1), rules.tz, rules.day_starts_h) <= now
    }
    return safe_from, items, full


async def rollup(db: Any, user_id: UUID, now: datetime | None = None) -> dict[str, Any]:
    """Regrava as saídas e os dias do usuário. Devolve o que fez (para log e para a tela)."""
    from sqlalchemy import text

    from shared.ajustes import ajustes

    now = now or datetime.now(timezone.utc)
    a = ajustes().activity
    rules = st.rules_from_settings()
    signals = await _signals(db, user_id)
    safe_from, items, days = compute(signals, rules, now, min_min=a.absence_min_min,
                                     merge_gap_min=a.absence_merge_gap_min)
    if safe_from is None:
        return {"absences": 0, "days": 0, "safe_from": None}
    try:
        async with db.get_session() as session:
            await session.execute(
                text("DELETE FROM presence_absence WHERE user_id = :u AND start_ts >= :a"),
                {"u": user_id, "a": safe_from},
            )
            if items:
                await session.execute(
                    text(
                        "INSERT INTO presence_absence (user_id, start_ts, end_ts, reason) "
                        "VALUES (:u, :a, :b, :r) ON CONFLICT (user_id, start_ts) DO UPDATE SET "
                        "end_ts = EXCLUDED.end_ts, reason = EXCLUDED.reason"
                    ),
                    [{"u": user_id, "a": x.start, "b": x.end, "r": (x.reason or "")[:32]} for x in items],
                )
            if days:
                await session.execute(
                    text(
                        "INSERT INTO presence_day (user_id, day, known_min, away_min, rolled_at) "
                        "VALUES (:u, :d, :k, :w, :t) ON CONFLICT (user_id, day) DO UPDATE SET "
                        "known_min = EXCLUDED.known_min, away_min = EXCLUDED.away_min, rolled_at = EXCLUDED.rolled_at"
                    ),
                    [{"u": user_id, "d": d, "k": v["known"], "w": v["away"], "t": now} for d, v in days.items()],
                )
            keep = now - timedelta(days=a.absence_retention_days)
            await session.execute(
                text("DELETE FROM presence_absence WHERE user_id = :u AND start_ts < :k"), {"u": user_id, "k": keep},
            )
            await session.execute(
                text("DELETE FROM presence_day WHERE user_id = :u AND day < :k"),
                {"u": user_id, "k": keep.date()},
            )
            await session.commit()
    except Exception as exc:  # noqa: BLE001 — a rotina observada nunca derruba nada
        missing = _missing(exc)
        if not missing:
            logger.warning("[observed] rollup de %s falhou: %s", user_id, exc)
        return {"absences": 0, "days": 0, "safe_from": safe_from.isoformat(),
                "error": "migration pa7b8s9e0n1c pendente" if missing else "rollup falhou (ver log)"}
    logger.info("[observed] rollup %s: %d saída(s), %d dia(s) completo(s) desde %s",
                user_id, len(items), len(days), safe_from.isoformat(timespec="minutes"))
    return {"absences": len(items), "days": len(days), "safe_from": safe_from.isoformat()}


async def last_rollup(db: Any, user_id: UUID) -> datetime | None:
    from sqlalchemy import text

    try:
        async with db.get_session() as session:
            return (await session.execute(
                text("SELECT max(rolled_at) FROM presence_day WHERE user_id = :u"), {"u": user_id},
            )).scalar()
    except Exception as exc:  # noqa: BLE001
        if not _missing(exc):
            logger.warning("[observed] leitura do último rollup falhou: %s", exc)
        return None


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def due(last: datetime | None, now: datetime, rules: st.Rules) -> bool:
    """Uma passada por dia lógico: a de hoje ainda não saiu.

    Sem dia completo gravado ainda (1º dia do log), ``last`` é ``None`` e roda de
    hora em hora: barato (o log de 14 dias tem centenas de linhas).
    """
    if last is None:
        return True
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return ob.logical_day(last, rules.tz, rules.day_starts_h) < ob.logical_day(now, rules.tz, rules.day_starts_h)


async def rollup_if_due(db: Any, user_id: UUID, now: datetime | None = None) -> dict[str, Any] | None:
    now = now or datetime.now(timezone.utc)
    if not due(await last_rollup(db, user_id), now, st.rules_from_settings()):
        return None
    return await rollup(db, user_id, now)


async def _users(db: Any) -> list[UUID]:
    from sqlalchemy import text

    async with db.get_session() as session:
        rows = (await session.execute(
            text("SELECT DISTINCT user_id FROM presence_signal WHERE server_ts >= now() - interval '2 days'")
        )).all()
    return [r[0] for r in rows]


async def rollup_loop(db: Any) -> None:
    """De hora em hora: o rollup de quem mandou sinal nos últimos 2 dias, uma vez por dia lógico."""
    from shared.config import get_settings

    await asyncio.sleep(_BOOT_DELAY_S)
    while True:
        try:
            if getattr(get_settings(), "neo_presence_enabled", False):
                for user_id in await _users(db):
                    await rollup_if_due(db, user_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("[observed] passada do laço falhou: %s", exc)
        await asyncio.sleep(_LOOP_S)


# ── leitura: o relatório da tela Presença ────────────────────────────────


async def _load(db: Any, user_id: UUID, since_day: date) -> tuple[list[ob.Absence], dict[date, dict[str, float]]]:
    from sqlalchemy import text

    rules = st.rules_from_settings()
    since = ob.day_start(since_day, rules.tz, rules.day_starts_h)
    try:
        async with db.get_session() as session:
            abs_rows = (await session.execute(
                text("SELECT start_ts, end_ts, reason FROM presence_absence WHERE user_id = :u AND start_ts >= :a "
                     "ORDER BY start_ts"),
                {"u": user_id, "a": since},
            )).all()
            day_rows = (await session.execute(
                text("SELECT day, known_min, away_min FROM presence_day WHERE user_id = :u AND day >= :d "
                     "ORDER BY day"),
                {"u": user_id, "d": since_day},
            )).all()
    except Exception as exc:  # noqa: BLE001
        if not _missing(exc):
            logger.warning("[observed] leitura falhou: %s", exc)
        return [], {}
    items = [ob.Absence(start=r.start_ts, end=r.end_ts, reason=r.reason or "") for r in abs_rows]
    days = {r.day: {"known": float(r.known_min), "away": float(r.away_min)} for r in day_rows}
    return items, days


async def report(db: Any, user_id: UUID, now: datetime | None = None, *, refresh: bool = False) -> dict[str, Any]:
    """O que a tela mostra: padrões (em sombra), dias observados e as saídas recentes."""
    from core.presence import routine as rt
    from core.presence.routine_store import routines
    from shared.ajustes import ajustes

    now = now or datetime.now(timezone.utc)
    a = ajustes().activity
    rules = st.rules_from_settings()
    cfg = ob.Settings.from_ajustes()
    ran = await (rollup(db, user_id, now) if refresh else rollup_if_due(db, user_id, now))
    today = ob.logical_day(now, rules.tz, rules.day_starts_h)
    since_day = today - timedelta(weeks=cfg.lookback_weeks)
    items, days = await _load(db, user_id, since_day)
    observed_days = [d for d, v in days.items() if v["known"] >= cfg.day_min_known_min]
    try:
        rts = await routines(db, user_id)
    except Exception as exc:  # noqa: BLE001 — sem PKS, o detector roda sem cobertura
        logger.warning("[observed] rotinas não lidas: %s", exc)
        rts = []
    windows = {d: rt.windows_for_day(rts, d, rules.tz) for d in observed_days}
    patterns = ob.detect(items, observed_days, today=today, tz=rules.tz, day_starts_h=rules.day_starts_h,
                         settings=cfg, windows_by_day=windows)
    recent_from = today - timedelta(days=7)
    return {
        "today": today.isoformat(),
        "tz": str(rules.tz),
        "day_starts_h": rules.day_starts_h,
        "data_days": len(observed_days),
        "first_day": min(observed_days).isoformat() if observed_days else None,
        "ask_after_days": a.ask_after_days,
        "ask_ready": len(observed_days) >= a.ask_after_days,
        "last_rollup": _iso(await last_rollup(db, user_id)),
        "rollup": ran,
        "settings": {
            "absence_min_min": a.absence_min_min, "absence_merge_gap_min": a.absence_merge_gap_min,
            "cluster_min": cfg.cluster_min, "min_occurrences": cfg.min_occurrences,
            "min_ratio": cfg.min_ratio, "lookback_weeks": cfg.lookback_weeks,
            "day_min_known_min": cfg.day_min_known_min,
        },
        "patterns": [p.as_dict() for p in patterns],
        "days": [
            {"day": d.isoformat(), "known_min": round(v["known"]), "away_min": round(v["away"]),
             "observed": v["known"] >= cfg.day_min_known_min}
            for d, v in sorted(days.items(), reverse=True)
        ][:14],
        "absences": [
            {"start": x.start.isoformat(), "end": x.end.isoformat(), "minutes": round(x.minutes),
             "reason": x.reason, "day": ob.logical_day(x.start, rules.tz, rules.day_starts_h).isoformat(),
             "sleep": x.start < ob.day_start(ob.logical_day(x.start, rules.tz, rules.day_starts_h)
                                              + timedelta(days=1), rules.tz, rules.day_starts_h) < x.end}
            for x in reversed(items)
            if ob.logical_day(x.start, rules.tz, rules.day_starts_h) >= recent_from
        ],
    }
