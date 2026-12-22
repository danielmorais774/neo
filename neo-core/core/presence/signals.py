"""O log cru de presença: o que o Mac manda, validado e gravado (F0).

docs/presence-attention-plan.md §3 e §4.1. O ``NeoNotchHost.swift`` observa o
macOS (unlock, lock, tela, sono, ociosidade, mic, tela cheia), o
``presence.rs`` junta e reenvia, e este módulo decide o que entra no banco.

Duas regras que este módulo garante, e não o cliente:

- **Só eventos conhecidos.** Evento fora de ``EVENTS`` é recusado e contado: um
  desktop novo mandando coisa nova aparece como ``rejected`` na resposta, em vez
  de sujar o log.
- **Só o contexto permitido.** ``context`` passa por uma lista fechada de chaves
  (``CONTEXT_KEYS``). Título de janela, URL e conteúdo de tela ficam fora mesmo
  que um cliente os mande (§3.1, "Não coletar").

``late`` é decidido aqui, pelo relógio do core: sinal que ficou preso no buffer
do desktop (core fora, Mac sem rede depois do sono) é registrado, mas a F1 não
pode tratá-lo como chegada.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)

#: Eventos que o Mac pode mandar. ``app_opened`` vem do Rust (abrir o app também
#: é presença); o resto vem do Swift.
EVENTS: frozenset[str] = frozenset({
    "app_opened",
    "unlocked", "locked",
    "screen_wake", "screen_sleep",
    "system_wake", "system_sleep",
    "session_active", "session_inactive",
    "screensaver_start", "screensaver_stop",
    "idle", "resumed",
    "context",
    "heartbeat",
    # Uso de apps (§20.8, V2): segundos por app desde o envio anterior. Não entra
    # no log de presença nem na máquina de estados: vira balde em app_usage_bucket.
    "app_usage",
})

#: Eventos que não são presença: a rota separa antes de gravar e de alimentar o tracker.
USAGE_EVENTS: frozenset[str] = frozenset({"app_usage"})

#: Chaves de ``context`` aceitas, com o tipo. Nada além disto é gravado.
#: - ``frontmost_app``: bundle id do app em frente (nunca o título da janela);
#: - ``mic_users``: quem está com o microfone aberto (bundle id ou nome do
#:   processo), sem os processos do próprio Neo;
#: - ``neo_mic``: algum processo do Neo (wake word, Live) está com o mic aberto;
#: - ``neo_live``: o Modo Live está aberto (no notch ou no app);
#: - ``fullscreen``: um app de outra pessoa cobre a tela inteira;
#: - ``resumed_by``: no ``resumed``, que tipo de entrada acabou com a pausa
#:   (``move``, ``key``, ``click``, ``scroll``) — separa gente de cursor fantasma;
#: - ``synthetic`` / ``synthetic_away_s``: sinal SIMULADO pelo teste rápido
#:   (``core/presence/simulate.py``); fica fora do relatório de calibração;
#: - ``usage`` / ``span_s``: só no ``app_usage`` — ``[{app, name, s}]`` (bundle id,
#:   nome do app, segundos) e a largura do balde. Nunca título de janela.
CONTEXT_KEYS: dict[str, type] = {
    "frontmost_app": str,
    "mic_users": list,
    "neo_mic": bool,
    "neo_live": bool,
    "fullscreen": bool,
    "resumed_by": list,
    "synthetic": bool,
    "synthetic_away_s": float,
    "usage": dict,
    "span_s": float,
}

#: Teto de apps num ``app_usage`` (o resto é descartado).
_USAGE_MAX = 20

_STR_MAX = 200
_LIST_MAX = 10
#: Ociosidade acima disto é lixo de relógio, não pausa (30 dias).
_IDLE_MAX_S = 30 * 24 * 3600.0
#: Relógio do Mac adiantado mais que isto é tratado como desconhecido.
_FUTURE_SLACK_S = 300.0


@dataclass(frozen=True)
class Signal:
    event: str
    device_ts: datetime | None
    idle_s: float | None
    context: dict[str, Any] = field(default_factory=dict)
    late: bool = False


def _clean_context(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for key, kind in CONTEXT_KEYS.items():
        if key not in raw:
            continue
        value = raw[key]
        if kind is bool and isinstance(value, bool):
            out[key] = value
        elif kind is str and isinstance(value, str) and value.strip():
            out[key] = value.strip()[:_STR_MAX]
        elif kind is list and isinstance(value, list):
            out[key] = [str(v).strip()[:_STR_MAX] for v in value if str(v).strip()][:_LIST_MAX]
        elif kind is float and isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = round(min(max(float(value), 0.0), _IDLE_MAX_S), 1)
        elif kind is dict and isinstance(value, list):
            out[key] = _clean_usage(value)
    return out


def _clean_usage(raw: list[Any]) -> list[dict[str, Any]]:
    """``[{app, name, s}]`` — só bundle id, nome do app e segundos (nada de título de janela)."""
    out: list[dict[str, Any]] = []
    for u in raw[:_USAGE_MAX]:
        if not isinstance(u, dict):
            continue
        app = u.get("app")
        secs = u.get("s")
        if not isinstance(app, str) or not app.strip():
            continue
        if isinstance(secs, bool) or not isinstance(secs, (int, float)) or secs <= 0:
            continue
        item: dict[str, Any] = {"app": app.strip()[:_STR_MAX], "s": round(min(float(secs), 3600.0), 1)}
        if isinstance(u.get("name"), str) and u["name"].strip():
            item["name"] = u["name"].strip()[:_STR_MAX]
        out.append(item)
    return out


def _device_ts(raw: Any, now: datetime) -> datetime | None:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw <= 0:
        return None
    try:
        ts = datetime.fromtimestamp(float(raw), tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    if ts > now + timedelta(seconds=_FUTURE_SLACK_S):
        return None
    return ts


def normalize(raw: Any, *, now: datetime, stale_signal_min: float) -> Signal | None:
    """Um sinal do desktop → ``Signal`` gravável, ou ``None`` se não presta. Pura."""
    if not isinstance(raw, dict):
        return None
    event = raw.get("event")
    if not isinstance(event, str) or event not in EVENTS:
        return None

    ts = _device_ts(raw.get("ts"), now)

    idle_raw = raw.get("idle_s")
    idle_s: float | None = None
    if isinstance(idle_raw, (int, float)) and not isinstance(idle_raw, bool):
        idle_s = round(min(max(float(idle_raw), 0.0), _IDLE_MAX_S), 1)

    late = ts is not None and (now - ts) > timedelta(minutes=stale_signal_min)
    return Signal(
        event=event, device_ts=ts, idle_s=idle_s,
        context=_clean_context(raw.get("context")), late=late,
    )


def client_config() -> dict[str, Any]:
    """Os números de ``[presence]`` que o desktop aplica (vão em toda resposta)."""
    from shared.ajustes import ajustes

    p = ajustes().presence
    a = ajustes().activity
    return {
        "sample_s": p.sample_s,
        "idle_sample_s": p.idle_sample_s,
        "idle_emit_s": p.idle_emit_s,
        "heartbeat_s": p.heartbeat_s,
        "debounce_s": p.debounce_s,
        "buffer_max": p.buffer_max,
        # Uso de apps (§20.8): 0 desliga o acumulador no Mac.
        "usage_idle_s": a.usage_idle_s,
        "usage_flush_s": a.usage_flush_s if a.enabled else 0.0,
    }


#: monotonic da última poda neste processo. A poda roda junto com uma gravação,
#: no máximo uma vez por ``_PRUNE_EVERY_S``: sem loop de fundo próprio, e o
#: ``--reload`` só faz ela rodar um pouco mais cedo.
_last_prune: float | None = None
_PRUNE_EVERY_S = 3600.0


async def record(
    db: Any, *, user_id: UUID, device_id: str, signals: list[Signal], retention_days: int,
) -> int:
    """Grava os sinais (e poda o que passou da retenção). Devolve quantos gravou."""
    global _last_prune
    from sqlalchemy import text

    if not signals:
        return 0
    rows = [
        {
            "user_id": user_id,
            "device_id": device_id,
            "event": s.event,
            "device_ts": s.device_ts,
            "idle_s": s.idle_s,
            "context_json": json.dumps(s.context, ensure_ascii=False),
            "late": s.late,
        }
        for s in signals
    ]
    async with db.get_session() as session:
        # Idempotente: o buffer do desktop reenvia o lote quando a RESPOSTA se
        # perde (core recarregando, 24/11: `app_opened` gravado duas vezes). O
        # mesmo sinal tem o mesmo device_ts (microssegundos): não grava de novo.
        await session.execute(
            text(
                "INSERT INTO presence_signal (user_id, device_id, event, device_ts, idle_s, "
                "context_json, late) SELECT CAST(:user_id AS uuid), CAST(:device_id AS varchar), "
                "CAST(:event AS varchar), CAST(:device_ts AS timestamptz), "
                "CAST(:idle_s AS double precision), CAST(:context_json AS JSONB), "
                "CAST(:late AS boolean) WHERE NOT EXISTS ("
                "SELECT 1 FROM presence_signal WHERE user_id = CAST(:user_id AS uuid) "
                "AND device_id = CAST(:device_id AS varchar) AND event = CAST(:event AS varchar) "
                "AND device_ts = CAST(:device_ts AS timestamptz))"
            ),
            rows,
        )
        pruned = 0
        agora = time.monotonic()
        if _last_prune is None or agora - _last_prune >= _PRUNE_EVERY_S:
            _last_prune = agora
            result = await session.execute(
                text(
                    "DELETE FROM presence_signal "
                    "WHERE server_ts < now() - make_interval(days => :days)"
                ),
                {"days": int(retention_days)},
            )
            pruned = result.rowcount or 0
        await session.commit()
    if pruned:
        logger.info("[presence] poda: %d sinal(is) com mais de %d dias", pruned, retention_days)
    return len(rows)
