#!/usr/bin/env python3
"""Relatório da F0 do presence (docs/presence-attention-plan.md §10).

A F0 só grava sinais do Mac em ``presence_signal``. Este script responde, com os
dias reais, as perguntas que calibram a F1:

1. O ``unlocked`` sempre chega? Existe ``screen_wake`` sem unlock?
2. Qual pausa (``resumed.idle_s``) separa "lendo" de "saiu"? Separado entre
   pausas COM bloqueio no meio e SEM (saiu sem bloquear).
3. Pausa com bloqueio cuja volta não teve ``unlocked`` (o unlock que não chegou).
4. O microfone acusa reunião? Episódios de mic aberto por OUTRO app (sem os
   processos do Neo e sem os ignorados, ``corespeechd`` por padrão).
5. Buracos sem sinal nenhum acima de 30 min (app fechado ou Mac dormindo).

Uso (dentro do container, que já tem o banco):

    docker exec neo-core python3 scripts/presence_report.py --days 3
    docker exec neo-core python3 scripts/presence_report.py --days 3 --user <uuid>

Só lê. Não imprime nada além de evento, hora, bundle id e duração.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

WAKE_EVENTS = {"screen_wake", "system_wake", "screensaver_stop"}
LOCK_EVENTS = {"locked", "screen_sleep", "system_sleep", "screensaver_start"}
#: Janela para casar um wake com o unlock que o segue (e vice-versa).
PAIR_S = 120.0
LOCK_SLACK_S = 60.0
GAP_MIN = 30.0
PAUSE_BUCKETS = [
    (2, "< 2 min"), (5, "2–5 min"), (10, "5–10 min"), (15, "10–15 min"),
    (30, "15–30 min"), (60, "30–60 min"), (180, "1–3 h"), (float("inf"), "> 3 h"),
]


@dataclass(frozen=True)
class Row:
    ts: datetime  # device_ts quando há, senão server_ts
    event: str
    idle_s: float | None
    context: dict[str, Any]
    late: bool = False


@dataclass
class Report:
    per_day: dict[str, Counter] = field(default_factory=dict)
    unlocks: int = 0
    unlocks_without_wake: int = 0
    wakes_without_unlock: list[datetime] = field(default_factory=list)
    pauses_locked: Counter = field(default_factory=Counter)
    pauses_unlocked: Counter = field(default_factory=Counter)
    lock_pause_without_unlock: list[tuple[datetime, float]] = field(default_factory=list)
    mic_episodes: list[tuple[datetime, datetime, list[str], list[str]]] = field(default_factory=list)
    gaps: list[tuple[datetime, datetime, str, str]] = field(default_factory=list)
    late: int = 0
    total: int = 0


def _bucket(seconds: float) -> str:
    minutes = seconds / 60
    for limit, label in PAUSE_BUCKETS:
        if minutes < limit:
            return label
    return PAUSE_BUCKETS[-1][1]


def _near(rows: list[Row], center: datetime, events: set[str], before: float, after: float) -> bool:
    lo, hi = center - timedelta(seconds=before), center + timedelta(seconds=after)
    return any(r.event in events and lo <= r.ts <= hi for r in rows)


def analyze(rows: list[Row], *, tz: ZoneInfo, mic_ignore: set[str]) -> Report:
    """As métricas da F0. Pura: recebe as linhas já ordenadas por ``ts``."""
    rows = sorted(rows, key=lambda r: r.ts)
    rep = Report(total=len(rows), late=sum(1 for r in rows if r.late))

    per_day: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        per_day[r.ts.astimezone(tz).strftime("%Y-%m-%d %a")][r.event] += 1
    rep.per_day = dict(per_day)

    for r in rows:
        if r.event == "unlocked":
            rep.unlocks += 1
            if not _near(rows, r.ts, WAKE_EVENTS, PAIR_S, 0):
                rep.unlocks_without_wake += 1
        elif r.event == "screen_wake" and not _near(rows, r.ts, {"unlocked"}, 0, PAIR_S):
            rep.wakes_without_unlock.append(r.ts)

    for r in rows:
        if r.event != "resumed" or r.idle_s is None:
            continue
        start = r.ts - timedelta(seconds=r.idle_s)
        # Folga antes do início: mexer no mouse JÁ na tela de bloqueio conta como
        # input, e aí a pausa "começa" depois do `locked` que a causou.
        had_lock = any(
            x.event in LOCK_EVENTS and start - timedelta(seconds=LOCK_SLACK_S) <= x.ts <= r.ts
            for x in rows
        )
        (rep.pauses_locked if had_lock else rep.pauses_unlocked)[_bucket(r.idle_s)] += 1
        if had_lock and not _near(rows, r.ts, {"unlocked"}, PAIR_S, PAIR_S):
            rep.lock_pause_without_unlock.append((r.ts, r.idle_s))

    # Microfone: a lista de quem está com ele, sinal a sinal.
    open_at: datetime | None = None
    users: set[str] = set()
    apps: set[str] = set()
    for r in rows:
        if "mic_users" not in r.context:
            continue
        now_users = {u for u in r.context["mic_users"] if u not in mic_ignore}
        if now_users and open_at is None:
            open_at, users, apps = r.ts, set(now_users), set()
        if open_at is not None:
            users |= now_users
            if r.context.get("frontmost_app"):
                apps.add(r.context["frontmost_app"])
            if not now_users:
                rep.mic_episodes.append((open_at, r.ts, sorted(users), sorted(apps)))
                open_at = None
    if open_at is not None:
        rep.mic_episodes.append((open_at, rows[-1].ts, sorted(users), sorted(apps)))

    for a, b in zip(rows, rows[1:]):
        if (b.ts - a.ts) > timedelta(minutes=GAP_MIN):
            rep.gaps.append((a.ts, b.ts, a.event, b.event))
    return rep


def render(rep: Report, *, tz: ZoneInfo) -> str:
    def hm(ts: datetime) -> str:
        return ts.astimezone(tz).strftime("%d/%m %H:%M")

    out = [f"sinais: {rep.total} (late: {rep.late})", "", "## por dia"]
    for day, counts in sorted(rep.per_day.items()):
        out.append(f"{day}: " + ", ".join(f"{e}={n}" for e, n in counts.most_common()))

    out += ["", "## 1. unlock"]
    out.append(f"unlocked: {rep.unlocks}; sem wake nos {PAIR_S:.0f}s antes: {rep.unlocks_without_wake}")
    out.append(f"screen_wake sem unlock nos {PAIR_S:.0f}s seguintes: {len(rep.wakes_without_unlock)}")
    for ts in rep.wakes_without_unlock[:15]:
        out.append(f"  - {hm(ts)}")

    out += ["", "## 2. pausas (resumed.idle_s)", f"{'faixa':<10} {'com bloqueio':>13} {'sem bloqueio':>13}"]
    for _, label in PAUSE_BUCKETS:
        out.append(f"{label:<10} {rep.pauses_locked[label]:>13} {rep.pauses_unlocked[label]:>13}")

    out += ["", "## 3. pausa com bloqueio e volta sem unlocked", f"total: {len(rep.lock_pause_without_unlock)}"]
    for ts, idle in rep.lock_pause_without_unlock[:15]:
        out.append(f"  - {hm(ts)} (pausa de {idle / 60:.0f} min)")

    out += ["", "## 4. microfone aberto por outro app", f"episódios: {len(rep.mic_episodes)}"]
    for start, end, users, apps in rep.mic_episodes[:30]:
        mins = (end - start).total_seconds() / 60
        out.append(f"  - {hm(start)} → {hm(end)} ({mins:.0f} min) mic={','.join(users)} em frente={','.join(apps) or '-'}")

    out += ["", f"## 5. buracos sem sinal > {GAP_MIN:.0f} min", f"total: {len(rep.gaps)}"]
    for a, b, ea, eb in rep.gaps[:30]:
        mins = (b - a).total_seconds() / 60
        out.append(f"  - {hm(a)} ({ea}) → {hm(b)} ({eb}): {mins:.0f} min")
    return "\n".join(out)


async def _load(days: int, user: str | None) -> list[Row]:
    from sqlalchemy import text

    from db.async_client import AsyncPostgresClient

    db = AsyncPostgresClient()
    try:
        sql = (
            "SELECT COALESCE(device_ts, server_ts) AS ts, event, idle_s, context_json, late "
            "FROM presence_signal WHERE server_ts >= now() - make_interval(days => :days)"
        )
        params: dict[str, Any] = {"days": days}
        if user:
            sql += " AND user_id = CAST(:user AS uuid)"
            params["user"] = user
        async with db.get_session() as s:
            result = await s.execute(text(sql + " ORDER BY ts"), params)
            # Sinal simulado (teste rápido) não é medição: fica fora.
            return [
                Row(ts=r.ts if r.ts.tzinfo else r.ts.replace(tzinfo=timezone.utc),
                    event=r.event, idle_s=r.idle_s, context=r.context_json or {}, late=r.late)
                for r in result
                if not (r.context_json or {}).get("synthetic")
            ]
    finally:
        await db.dispose()


def main() -> int:
    from shared.config import get_settings

    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--days", type=int, default=3)
    parser.add_argument("--user", default=None, help="user_id (padrão: todos)")
    parser.add_argument("--mic-ignore", default="com.apple.CoreSpeech",
                        help="processos de mic a ignorar, separados por vírgula")
    args = parser.parse_args()

    tz = ZoneInfo(get_settings().scheduler_timezone)
    rows = asyncio.run(_load(args.days, args.user))
    ignore = {x.strip() for x in args.mic_ignore.split(",") if x.strip()}
    print(render(analyze(rows, tz=tz, mic_ignore=ignore), tz=tz))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
