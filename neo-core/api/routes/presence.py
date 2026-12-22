"""Sinais de presença do Mac (docs/presence-attention-plan.md §3.2, F0).

``POST /api/v1/presence/signal`` recebe um LOTE (o ``presence.rs`` junta o que
ficou no buffer enquanto o core estava fora) e grava em ``presence_signal``.

**Auth: só aparelho pareado, sempre.** Rota nova, sem cliente antigo para não
quebrar, então não há fase permissiva: sem ``X-Device-Token`` válido é 401, em
qualquer ``NEO_API_AUTH_MODE``. O ``user_id`` e o ``device_id`` saem do token,
nunca do corpo (há 5 usuários no banco, §11).

Com ``NEO_PRESENCE_ENABLED`` desligado a rota responde ``enabled=false`` e não
grava; o desktop descarta os sinais em vez de acumular.

F1: cada lote gravado também alimenta o estado ao vivo (``core/presence/tracker.py``).
Leituras com a guarda de dado pessoal (``require_owner``), para o painel:
``GET /state`` (agora), ``GET /timeline?day=AAAA-MM-DD`` (o dia refeito do log),
``GET /activity?day=`` (uso de apps, V2) e ``GET /observed`` (rotina observada, V4).
"""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from api.auth.principal import DEVICE_TOKEN_HEADER, Principal, owner_of, require_owner
from core.presence import signals as presence_signals
from core.presence import state as presence_state
from core.presence.tracker import get_tracker, timeline as presence_timeline
from db.async_client import AsyncPostgresClient

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/presence", tags=["presence"])

_db: AsyncPostgresClient | None = None


def set_db(db: AsyncPostgresClient | None) -> None:
    global _db
    _db = db


class SignalBatch(BaseModel):
    signals: list[dict[str, Any]] = Field(default_factory=list)


async def _paired_device(request: Request):
    from api.routes import devices as devices_routes

    token = request.headers.get(DEVICE_TOKEN_HEADER) or request.query_params.get("token")
    if not token:
        raise HTTPException(status_code=401, detail="presence exige o token do aparelho pareado")
    return await devices_routes._device_from_token(token)


@router.post("/signal")
async def post_signal(payload: SignalBatch, request: Request) -> dict:
    device = await _paired_device(request)

    from shared.ajustes import ajustes
    from shared.config import get_settings

    config = presence_signals.client_config()
    if not getattr(get_settings(), "neo_presence_enabled", False):
        return {"ok": True, "enabled": False, "recorded": 0, "rejected": 0, "config": config}
    if _db is None:
        raise HTTPException(status_code=503, detail="DB unavailable")

    p = ajustes().presence
    now = datetime.now(timezone.utc)
    raw = payload.signals[: p.buffer_max]
    accepted = [
        s for s in (
            presence_signals.normalize(r, now=now, stale_signal_min=p.stale_signal_min)
            for r in raw
        ) if s is not None
    ]
    rejected = len(payload.signals) - len(accepted)
    if rejected:
        logger.info(
            "[presence] %s: %d sinal(is) recusado(s) de %d (evento desconhecido ou acima do teto)",
            device.device_id, rejected, len(payload.signals),
        )

    # Uso de apps (§20.8): não é presença. Vira balde em app_usage_bucket ANTES de a
    # volta ser avaliada (o lembrete da volta longa lê o bloco que acabou na saída).
    usage = [s for s in accepted if s.event in presence_signals.USAGE_EVENTS]
    accepted = [s for s in accepted if s.event not in presence_signals.USAGE_EVENTS]
    if usage:
        await _record_usage(device.user_id, device.device_id, usage, now)

    tracker = get_tracker()
    # Antes de gravar: se a memória precisar ser refeita do banco, o lote novo
    # ainda não está lá e não é aplicado duas vezes.
    await _quietly(tracker.ensure(_db, device.user_id), "ensure")
    recorded = await presence_signals.record(
        _db, user_id=device.user_id, device_id=device.device_id,
        signals=accepted, retention_days=p.retention_days,
    )
    fired = await _quietly(
        tracker.feed(_db, device.user_id, device.device_id, [_to_sig(s, now) for s in accepted]),
        "feed",
    ) or []
    # F2: ele pode ter voltado — o que a fila segurou sai num contato só. Em
    # segundo plano: o desktop não espera a entrega para ter a resposta do lote.
    arrived = any(not t.late for t in fired)
    _spawn_release(device.user_id, arrived=arrived)
    return {"ok": True, "enabled": True, "recorded": recorded, "rejected": rejected, "config": config}


async def _record_usage(user_id: UUID, device_id: str, usage: list, now: datetime) -> None:
    """Os ``app_usage`` do lote → baldes. Nunca levanta (o uso de app não derruba a presença)."""
    from core.presence import activity, activity_store
    from shared.ajustes import ajustes

    buckets = [b for b in (activity.bucket_from_signal(s.device_ts or now, s.context) for s in usage) if b]
    if buckets:
        await activity_store.record(_db, user_id=user_id, device_id=device_id, buckets=buckets,
                                    retention_days=ajustes().activity.retention_days)


def _spawn_release(user_id: UUID, *, arrived: bool) -> None:
    from core.attention.release import spawn

    spawn(_db, user_id, arrived=arrived, cause="presence")


async def _quietly(coro, what: str) -> Any:
    """O estado ao vivo nunca derruba a gravação: o log é a fonte, o estado se refaz."""
    try:
        return await coro
    except Exception as exc:  # noqa: BLE001
        logger.warning("[presence] tracker %s falhou (o log foi gravado): %s", what, exc)
        get_tracker().forget()
        return None


def _to_sig(s: presence_signals.Signal, now: datetime) -> presence_state.Sig:
    return presence_state.Sig(
        ts=s.device_ts or now, event=s.event, idle_s=s.idle_s, context=s.context, late=s.late,
    )


async def _owner(principal: Principal, user_id: str | None, request: Request) -> UUID:
    """Credencial primeiro; sem ela (painel legado em shadow), quem mandou sinal por último."""
    dono = owner_of(principal, user_id, request=request)
    if dono is not None:
        return dono
    if _db is None:
        raise HTTPException(status_code=503, detail="DB unavailable")
    from sqlalchemy import text

    async with _db.get_session() as session:
        found = (await session.execute(
            text("SELECT user_id FROM presence_signal ORDER BY id DESC LIMIT 1")
        )).scalar()
    if found is None:
        raise HTTPException(status_code=404, detail="nenhum sinal de presença ainda")
    return found


@router.get("/state")
async def get_state(
    request: Request,
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    if _db is None:
        raise HTTPException(status_code=503, detail="DB unavailable")
    dono = await _owner(principal, user_id, request)
    return await get_tracker().snapshot(_db, dono)


@router.get("/timeline")
async def get_timeline(
    request: Request,
    day: str | None = Query(default=None, description="AAAA-MM-DD no fuso do Neo; padrão: hoje"),
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    if _db is None:
        raise HTTPException(status_code=503, detail="DB unavailable")
    dono = await _owner(principal, user_id, request)
    tz = presence_state.rules_from_settings().tz
    try:
        d = date.fromisoformat(day) if day else datetime.now(tz).date()
    except ValueError:
        raise HTTPException(status_code=400, detail="day inválido (use AAAA-MM-DD)")
    start = datetime.combine(d, time(0, 0), tzinfo=tz)
    out = await presence_timeline(_db, dono, start, start + timedelta(days=1))
    out["day"] = d.isoformat()
    out["current"] = await get_tracker().snapshot(_db, dono)
    return out



@router.get("/activity")
async def get_activity(
    request: Request,
    day: str | None = Query(default=None, description="AAAA-MM-DD no fuso do Neo; padrão: hoje"),
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    """Uso de apps de um dia (V2, §20.8): minutos por categoria, por app e por hora. Para as barras da tela."""
    from core.presence import activity as act
    from core.presence.activity_store import catalog, load

    if _db is None:
        raise HTTPException(status_code=503, detail="DB unavailable")
    dono = await _owner(principal, user_id, request)
    tz = presence_state.rules_from_settings().tz
    try:
        d = date.fromisoformat(day) if day else datetime.now(tz).date()
    except ValueError:
        raise HTTPException(status_code=400, detail="day inválido (use AAAA-MM-DD)")
    start = datetime.combine(d, time(0, 0), tzinfo=tz)
    cat = catalog()
    buckets = await load(_db, dono, since=start, until=start + timedelta(days=1))
    t = act.day_totals(buckets, d, tz, cat)
    return {"day": d.isoformat(), "tz": str(tz), **t, "hours": act.hourly(buckets, d, tz, cat),
            "neutral": sorted(cat.neutral)}


@router.get("/observed")
async def get_observed(
    request: Request,
    refresh: bool = Query(default=False, description="refaz o rollup agora (senão, só se o de hoje não rodou)"),
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    """Rotina observada (V4, §20.7), em sombra: padrões de saída, dias observados e as saídas recentes."""
    from core.presence.observed_store import report

    if _db is None:
        raise HTTPException(status_code=503, detail="DB unavailable")
    dono = await _owner(principal, user_id, request)
    return await report(_db, dono, refresh=refresh)


class SimulateBody(BaseModel):
    event: str
    away_min: float | None = None
    #: Com ``event="return"``: a volta vira um bom dia SIMULADO (não consome o de verdade).
    greeting: bool = False
    #: Roda daqui a N segundos (a resposta volta na hora). Para testar o reenvio ao
    #: desktop: clicar, desligar o Wi-Fi e religar depois que o envio saiu (27/11).
    delay_s: float = Field(0.0, ge=0, le=120)


#: Simulações agendadas em andamento (referência forte: a tarefa não some no GC).
_scheduled: set[Any] = set()


@router.post("/simulate")
async def post_simulate(
    body: SimulateBody,
    request: Request,
    user_id: str | None = Query(default=None),
    principal: Principal = Depends(require_owner),
) -> dict:
    """Teste rápido: sair/voltar SIMULADO, pelo mesmo caminho de produção.

    ``event="leave"`` grava um bloqueio simulado; ``event="return"`` desbloqueia
    fingindo ``away_min`` minutos fora (a chegada e a entrega da fila saem na
    hora). Ver ``core/presence/simulate.py``.
    """
    from shared.config import get_settings

    from core.presence.simulate import simulate_presence

    if _db is None:
        raise HTTPException(status_code=503, detail="DB unavailable")
    if not getattr(get_settings(), "neo_presence_enabled", False):
        raise HTTPException(status_code=409, detail="NEO_PRESENCE_ENABLED está desligado")
    dono = await _owner(principal, user_id, request)
    if body.event not in ("leave", "return"):
        raise HTTPException(status_code=400, detail="event deve ser 'leave' ou 'return'")
    if body.delay_s > 0:
        import asyncio

        db = _db

        async def depois() -> None:
            await asyncio.sleep(body.delay_s)
            try:
                await simulate_presence(db, dono, body.event, away_min=body.away_min, greeting=body.greeting)
            except Exception as exc:  # noqa: BLE001 — é teste: loga e segue
                logger.warning("[presence] simulação agendada falhou: %s", exc)

        task = asyncio.get_running_loop().create_task(depois())
        _scheduled.add(task)
        task.add_done_callback(_scheduled.discard)
        logger.info("[presence] simulação %s agendada para daqui a %.0f s", body.event, body.delay_s)
        return {"ok": True, "event": body.event, "scheduled_in_s": body.delay_s, "contact_id": None}
    try:
        return await simulate_presence(_db, dono, body.event, away_min=body.away_min, greeting=body.greeting)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
