"""Rotina no PKS: ler, gravar a hora e responder as perguntas do porteiro (presence-attention §7.2, F3b).

O horário mora no campo ``schedule`` (json) da entidade ``routine``. O campo é
RESERVADO (``core/pks/reserved_guard.py``): o planner de memória (LLM) não grava
hora de rotina por conta própria; quem grava é a tool ``routine_set``, que valida
em código pelo mesmo parser das janelas (``core/attention/when.py``).

Leitura com cache curto, invalidado na escrita: o portão pergunta "está em foco?"
a cada notificação.
"""

from __future__ import annotations

import logging
import time
import unicodedata
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from core.presence import routine as rt

logger = logging.getLogger(__name__)

FIELD = "schedule"
SOURCE = "routine_set"
_CACHE_S = 30.0
_cache: dict[UUID, tuple[float, list[rt.Routine]]] = {}
_STOP = {"de", "da", "do", "das", "dos", "pra", "para", "a", "o", "as", "os", "e", "minha", "meu", "na", "no"}


def _norm(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", (text or "").strip().lower())
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn")


def forget(user_id: UUID | None = None) -> None:
    if user_id is None:
        _cache.clear()
    else:
        _cache.pop(user_id, None)


def _value(row: Any) -> Any:
    return row["value_json"] if row["value_json"] is not None else row["value_text"]


async def _workspace(session: Any, db: Any, user_id: UUID) -> Any:
    from core.pks.repository import PKSRepository

    return await PKSRepository(db.session_factory).get_personal_workspace(session, user_id)


async def _load(db: Any, user_id: UUID) -> list[rt.Routine]:
    """As rotinas com hora (``schedule`` válido), com os membros de cada dia da semana."""
    from sqlalchemy import text

    async with db.get_session() as session:
        ws = await _workspace(session, db, user_id)
        if ws is None:
            return []
        heads = (await session.execute(
            text(
                "SELECT e.id, e.name, f.value_json, f.value_text FROM pks_entity e "
                "LEFT JOIN pks_entity_field f ON f.entity_id = e.id AND lower(f.key) = 'schedule' "
                "AND f.deleted_at IS NULL "
                "WHERE e.workspace_id = :ws AND e.type = 'routine' AND e.deleted_at IS NULL"
            ),
            {"ws": ws.id},
        )).mappings().all()
        if not heads:
            return []
        ids = [h["id"] for h in heads]
        members = (await session.execute(
            text(
                "SELECT r.from_entity_id AS rid, "
                "max(CASE WHEN lower(f.key) = 'weekday' THEN COALESCE(f.value_text, f.value_json #>> '{}') END) AS weekday, "
                "max(CASE WHEN lower(f.key) = 'label' THEN COALESCE(f.value_text, f.value_json #>> '{}') END) AS label "
                "FROM pks_entity_relation r JOIN pks_entity m ON m.id = r.to_entity_id AND m.deleted_at IS NULL "
                "LEFT JOIN pks_entity_field f ON f.entity_id = m.id AND f.deleted_at IS NULL "
                "AND lower(f.key) IN ('weekday', 'label') "
                "WHERE r.from_entity_id = ANY(:ids) AND r.relation_type = 'has_member' AND r.deleted_at IS NULL "
                "GROUP BY r.from_entity_id, m.id"
            ),
            {"ids": ids},
        )).mappings().all()
    by_routine: dict[Any, list[rt.Member]] = {}
    for m in members:
        code = rt.weekday_code(m["weekday"])
        if code:
            by_routine.setdefault(m["rid"], []).append(rt.Member(weekday=code, label=str(m["label"] or "")))
    scheduled: list[rt.Routine] = []
    for h in heads:
        sched = rt.Schedule.from_value(_value(h), fallback_activity=h["name"]) \
            if (h["value_json"] is not None or h["value_text"]) else None
        if sched is not None:
            scheduled.append(rt.Routine(entity_id=str(h["id"]), name=h["name"], schedule=sched,
                                        members=tuple(by_routine.get(h["id"], ()))))
    return scheduled


async def routines(db: Any, user_id: UUID, *, fresh: bool = False) -> list[rt.Routine]:
    hit = _cache.get(user_id)
    if hit and not fresh and time.monotonic() - hit[0] < _CACHE_S:
        return hit[1]
    try:
        scheduled = await _load(db, user_id)
    except Exception as exc:  # noqa: BLE001 — sem rotina, o resto funciona
        logger.warning("[routine] leitura do PKS falhou: %s", exc)
        return []
    _cache[user_id] = (time.monotonic(), scheduled)
    return scheduled


def _tz() -> Any:
    from core.presence.state import rules_from_settings

    return rules_from_settings().tz


async def windows_now(db: Any, user_id: UUID, now: datetime) -> list[rt.Window]:
    return rt.windows_around(await routines(db, user_id), now, _tz())


async def focus_now(db: Any, user_id: UUID, now: datetime) -> rt.Window | None:
    """Janela ``focus`` em curso (vira "ocupado"). Nunca levanta."""
    try:
        return rt.active(await windows_now(db, user_id, now), now, "focus")
    except Exception as exc:  # noqa: BLE001
        logger.debug("[routine] foco não avaliado: %s", exc)
        return None


async def today(db: Any, user_id: UUID, now: datetime) -> list[rt.Window]:
    """O que ele tem hoje (para o bom dia): ``out`` e ``focus`` que ainda não acabaram."""
    tz = _tz()
    wins = rt.windows_for_day(await routines(db, user_id), now.astimezone(tz).date(), tz)
    return [w for w in wins if w.kind in ("out", "focus") and w.end > now]


async def sleep_windows(db: Any, user_id: UUID) -> list[Any]:
    """As rotinas ``sleep`` como janelas de exclusão ``all`` (origem ``routine``)."""
    from core.attention.when import Window

    out = []
    for r in await routines(db, user_id):
        s = r.schedule
        if s.kind == "sleep":
            out.append(Window(id=f"r-{r.entity_id[:8]}", days=s.days, start=s.start, end=s.end,
                              scope="all", label=s.activity, source="routine"))
    return out


async def check_return(db: Any, user_id: UUID, *, arrived_at: datetime, away_for_s: float | None) -> rt.Window | None:
    """Ele está voltando de uma rotina ``out``? (``returned_from`` com os números do toml)."""
    from shared.ajustes import ajustes

    if not away_for_s:
        return None
    a = ajustes().attention
    away_start = arrived_at - timedelta(seconds=away_for_s)
    wins = rt.windows_around(await routines(db, user_id), arrived_at, _tz())
    return rt.returned_from(away_start, arrived_at, wins, slack_min=a.routine_slack_min,
                            min_cover=a.routine_min_cover)


# ── escrita (só pela tool) ───────────────────────────────────────────────────


#: Artigos que abrem uma ``phrase`` válida ("o almoço", "a aula", "as aulas").
_ARTICLES = ("o ", "a ", "os ", "as ")


def clean_phrase(phrase: str, activity: str) -> str:
    """A ``phrase`` só vale se começar com artigo e falar da atividade; senão, vazia. Pura.

    O código não adivinha gênero: sem uma frase boa, o template não nomeia a
    rotina (§20.4). A atividade que já vem com artigo ("o almoço") serve.
    """
    for raw in (phrase, activity):
        text = " ".join((raw or "").split())[:60]
        if text.lower().startswith(_ARTICLES) and len(text) > 2:
            return text[:1].lower() + text[1:]
    return ""


def _match(activity: str, routine_hint: str | None, heads: list[dict[str, Any]]) -> dict[str, Any] | None:
    if routine_hint:
        hint = _norm(routine_hint)
        exact = [h for h in heads if _norm(h["name"]) == hint]
        if exact:
            return exact[0]
    tokens = [t for t in _norm(activity).replace("-", " ").split() if len(t) >= 4 and t not in _STOP]
    if not tokens:
        return None
    hits = [h for h in heads if all(t in _norm(h["name"]) for t in tokens)]
    return hits[0] if len(hits) == 1 else None


async def set_schedule(db: Any, user_id: UUID, *, activity: str, days: list[str], start: str, end: str,
                       kind: str = "out", place: str = "", phrase: str = "",
                       routine_hint: str | None = None) -> tuple[str, rt.Schedule, bool]:
    """Grava a hora na rotina que bate com ``activity`` (ou cria uma). (nome, horário, criou?)."""
    from sqlalchemy import text

    from core.pks.repository import PKSRepository
    from core.pks.schemas import UpsertEntityInput, UpsertFieldInput

    if kind not in rt.KINDS:
        raise ValueError(f"tipo inválido: {kind} (out, focus ou sleep)")
    activity = " ".join((activity or "").split())[:60]
    if not activity:
        raise ValueError("Diga qual atividade (ex.: almoço, aula, dormir).")
    sched = rt.Schedule(activity=activity, days=tuple(days), start=start, end=end, kind=kind,
                        place=" ".join((place or "").split())[:80], phrase=clean_phrase(phrase, activity))
    repo = PKSRepository(db.session_factory)
    async with db.get_session() as session:
        ws = await repo.get_personal_workspace(session, user_id)
        ws_id = ws.id if ws is not None else await repo.ensure_workspace(session, user_id, "Pessoal")
        heads = [dict(r) for r in (await session.execute(
            text("SELECT id, name FROM pks_entity WHERE workspace_id = :ws AND type = 'routine' "
                 "AND deleted_at IS NULL"),
            {"ws": ws_id},
        )).mappings().all()]
        hit = _match(activity, routine_hint, heads)
        created = hit is None
        if hit is None:
            ent, _ = await repo.upsert_entity(session, UpsertEntityInput(
                workspace_id=ws_id, name=activity[:1].upper() + activity[1:], type="routine",
                aliases=[activity], source=SOURCE, confidence=1.0,
            ))
            entity_id, name = ent.id, ent.name
        else:
            entity_id, name = hit["id"], hit["name"]
        await repo.upsert_field(session, UpsertFieldInput(
            entity_id=entity_id, key=FIELD, value_type="json", value=sched.as_dict(),
            source=SOURCE, actor="tool", confidence=1.0,
        ))
        await session.commit()
    forget(user_id)
    _forget_policy(user_id)
    return name, sched, created


async def clear_schedule(db: Any, user_id: UUID, activity: str) -> str | None:
    """Tira a hora da rotina (a rotina continua no PKS). Devolve o nome, ou ``None``."""
    from sqlalchemy import text

    want = _norm(activity)
    hit = next((r for r in await routines(db, user_id, fresh=True)
                if _norm(r.schedule.activity) == want or _norm(r.name) == want), None)
    if hit is None:
        hit = next((r for r in await routines(db, user_id) if want and want in _norm(r.name)), None)
    if hit is None:
        return None
    async with db.get_session() as session:
        await session.execute(
            text("UPDATE pks_entity_field SET deleted_at = now() WHERE entity_id = :e "
                 "AND lower(key) = 'schedule' AND deleted_at IS NULL"),
            {"e": UUID(hit.entity_id)},
        )
        await session.commit()
    forget(user_id)
    _forget_policy(user_id)
    return hit.name


def _forget_policy(user_id: UUID) -> None:
    try:
        from core.attention.policy import forget as forget_policy

        forget_policy(user_id)
    except Exception:  # noqa: BLE001
        pass
