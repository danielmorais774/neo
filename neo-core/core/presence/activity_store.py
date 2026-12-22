"""Uso de apps no banco: grava os baldes do Mac e lê de volta (presence-attention §20.8, V2).

Tabela ``app_usage_bucket`` (migration ``wa1c2t3v4u5s``): uma linha por
(usuário, aparelho, início do balde, app). Reenvio do buffer do desktop é
idempotente: o UPSERT SUBSTITUI os segundos, nunca soma.

Tudo aqui é por SQL cru (como o ``presence_signal``) e nunca levanta: sem a
tabela (migration ainda não rodou), grava nada, lê nada, e o resto do presence
segue igual.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from core.presence import activity as act

logger = logging.getLogger(__name__)

_last_prune: float | None = None
_PRUNE_EVERY_S = 3600.0
#: Avisou da tabela ausente neste processo (uma vez só, não a cada lote).
_warned_missing = False


def catalog() -> act.Catalog:
    from shared.ajustes import ajustes

    a = ajustes().activity
    return act.Catalog.from_settings(a.categories, a.neutral_categories, a.category_labels, a.app_names)


def _missing(exc: Exception) -> bool:
    global _warned_missing
    if "app_usage_bucket" in str(exc) and ("does not exist" in str(exc) or "UndefinedTable" in type(exc).__name__):
        if not _warned_missing:
            logger.warning("[activity] tabela app_usage_bucket ausente — rode a migration wa1c2t3v4u5s")
            _warned_missing = True
        return True
    return False


async def record(db: Any, *, user_id: UUID, device_id: str, buckets: list[act.Bucket], retention_days: int) -> int:
    """Grava os baldes. Devolve quantas linhas (app × balde) escreveu."""
    global _last_prune
    from sqlalchemy import text

    rows = [
        {"u": user_id, "d": device_id, "bs": b.start, "be": b.end, "app": app[:200],
         "name": (b.names.get(app) or "")[:200], "s": float(secs)}
        for b in buckets for app, secs in b.seconds.items()
    ]
    if not rows:
        return 0
    try:
        async with db.get_session() as session:
            await session.execute(
                text(
                    "INSERT INTO app_usage_bucket (user_id, device_id, bucket_start, bucket_end, app, name, seconds) "
                    "VALUES (:u, :d, :bs, :be, :app, :name, :s) "
                    "ON CONFLICT (user_id, device_id, bucket_start, app) DO UPDATE SET "
                    "seconds = EXCLUDED.seconds, bucket_end = EXCLUDED.bucket_end, name = EXCLUDED.name"
                ),
                rows,
            )
            agora = time.monotonic()
            if _last_prune is None or agora - _last_prune >= _PRUNE_EVERY_S:
                _last_prune = agora
                await session.execute(
                    text("DELETE FROM app_usage_bucket WHERE bucket_start < now() - make_interval(days => :days)"),
                    {"days": int(retention_days)},
                )
            await session.commit()
    except Exception as exc:  # noqa: BLE001 — o uso de app nunca derruba a presença
        if not _missing(exc):
            logger.warning("[activity] gravação falhou: %s", exc)
        return 0
    return len(rows)


async def load(db: Any, user_id: UUID, *, since: datetime, until: datetime | None = None) -> list[act.Bucket]:
    """Os baldes do usuário (todos os aparelhos) que começam em ``[since, until)``."""
    from sqlalchemy import text

    until = until or datetime.now(timezone.utc)
    try:
        async with db.get_session() as session:
            rows = (await session.execute(
                text(
                    "SELECT device_id, bucket_start, bucket_end, app, name, seconds FROM app_usage_bucket "
                    "WHERE user_id = :u AND bucket_start >= :a AND bucket_start < :b "
                    "ORDER BY bucket_start"
                ),
                {"u": user_id, "a": since, "b": until},
            )).mappings().all()
    except Exception as exc:  # noqa: BLE001
        if not _missing(exc):
            logger.warning("[activity] leitura falhou: %s", exc)
        return []
    grouped: dict[tuple[str, datetime], dict[str, Any]] = {}
    for r in rows:
        key = (r["device_id"], r["bucket_start"])
        g = grouped.setdefault(key, {"start": r["bucket_start"], "end": r["bucket_end"], "s": {}, "n": {}})
        g["s"][r["app"]] = float(r["seconds"])
        if r["name"]:
            g["n"][r["app"]] = r["name"]
    return [act.Bucket(start=g["start"], end=g["end"], seconds=g["s"], names=g["n"]) for g in grouped.values()]


async def before_leave(db: Any, user_id: UUID, departure: datetime) -> dict[str, Any] | None:
    """O bloco de uso que terminou na saída, já filtrado para o contato (ou ``None``)."""
    from datetime import timedelta

    from shared.ajustes import ajustes

    a = ajustes().activity
    if not a.enabled:
        return None
    cat = catalog()
    buckets = await load(db, user_id, since=departure - timedelta(hours=a.block_lookback_h),
                         until=departure + timedelta(minutes=1))
    block = act.block_before(buckets, departure, cat, gap_min=a.block_gap_min, share=a.block_share,
                             app_min_min=a.app_min_min)
    if not block or block["minutes"] < a.block_min_min:
        return None
    apps = act.work_apps(block, cat, min_minutes=a.app_min_min)
    if not apps:
        return None
    return {"minutes": block["minutes"], "apps": apps[:2],
            "end": block["end"]}


async def yesterday(db: Any, user_id: UUID, now: datetime, tz: Any) -> list[dict[str, Any]]:
    """As categorias de ontem para o bom dia ("ontem: 5h de código")."""
    from datetime import timedelta

    from shared.ajustes import ajustes

    a = ajustes().activity
    if not a.enabled:
        return []
    day = now.astimezone(tz).date() - timedelta(days=1)
    start = datetime(day.year, day.month, day.day, tzinfo=tz)
    buckets = await load(db, user_id, since=start - timedelta(hours=1), until=start + timedelta(days=1, hours=1))
    cat = catalog()
    return act.yesterday_line(act.day_totals(buckets, day, tz, cat), cat, min_minutes=a.yesterday_min_min)
