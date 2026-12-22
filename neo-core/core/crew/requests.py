"""Decisões da Oficina e amostras de cota recebidas do host."""
import json
import math
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import text

from core.crew.store import TaskConflict
from core.gateway.redact import redact_text


def sanitized_request(raw, limit):
    if not isinstance(raw, dict) or raw.get("kind") not in ("permission", "question"):
        return None
    try:
        request_id = UUID(raw["id"])
        expiry = datetime.fromtimestamp(raw["expires_at"], timezone.utc)
    except (KeyError, ValueError, TypeError, OverflowError, OSError):
        return None

    def label(value, size):
        return redact_text(value[: max(size, limit) * 2])[:size] if isinstance(value, str) else ""

    fields = []
    for field in (raw.get("fields") or [])[:12] if isinstance(raw.get("fields"), list) else []:
        if not isinstance(field, dict) or field.get("id") != str(len(fields)):
            return None
        choices = field.get("choices")
        descriptions = field.get("choice_descriptions")
        companion = field.get("companion_of")
        fields.append({
            "id": field["id"], "label": label(field.get("label"), min(300, limit)),
            "choices": [label(value, min(200, limit)) for value in choices[:12]] if isinstance(choices, list) else None,
            "multiple": field.get("multiple") is True, "boolean": field.get("boolean") is True,
            "description": label(field.get("description"), min(300, limit)) or None,
            "choice_descriptions": (
                [label(value, min(300, limit)) or None for value in descriptions[:12]]
                if isinstance(descriptions, list) else None
            ),
            "required": field.get("required") is True,
            "companion_of": companion if any(
                parent["id"] == companion and parent["choices"] for parent in fields
            ) else None,
        })
    return request_id, raw["kind"], label(raw.get("message"), limit), fields, expiry


def valid_answer(kind, fields, decision, values):
    if decision == "deny":
        return {}
    if kind == "permission":
        if values:
            raise TaskConflict("Permissão não aceita campos de resposta.")
        return {}
    if set(values) - {field["id"] for field in fields}:
        raise TaskConflict("Campo de resposta desconhecido.")
    for field in fields:
        key = field["id"]
        if key not in values:
            if field.get("required"):
                raise TaskConflict("Preencha os campos obrigatórios.")
            continue
        value, options = values[key], field["choices"]
        if options is not None:
            picked = value if field["multiple"] else [value]
            valid = (isinstance(picked, list) and 0 < len(picked) <= len(options)
                     and all(type(index) is int and 0 <= index < len(options) for index in picked))
        elif field["boolean"]:
            valid = type(value) is bool
        else:
            valid = isinstance(value, str) and len(value) <= 500 and value.strip()
        if not valid:
            raise TaskConflict("Resposta fora das opções do pedido.")
    return values


def instant(value):
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        date = datetime.fromisoformat(value)
        return date if date.utcoffset() is not None else None
    except ValueError:
        return None


def measured_quota(raw):
    if not isinstance(raw, dict):
        return None
    try:
        observed = datetime.fromtimestamp(raw["epoch"], timezone.utc)
    except (KeyError, ValueError, TypeError, OverflowError, OSError):
        return None
    if observed > datetime.now(timezone.utc) + timedelta(seconds=30):
        return None
    meters = raw.get("meters")
    if not observed or not isinstance(meters, list) or not meters:
        return None
    result = []
    for meter in meters[:128]:
        if not isinstance(meter, dict):
            continue
        used = meter.get("used_pct")
        if type(used) not in (int, float) or not 0 <= used <= 100 or not math.isfinite(used):
            continue
        reset = instant(meter.get("resets_at"))
        result.append({"used_pct": used, "resets_at": reset.isoformat() if reset else None})
    return (observed, result) if result else None


def quota_info(meters, observed, now, threshold, ttl_min):
    if not isinstance(meters, list) or not observed:
        return {"used_pct": None, "hold_until": None}
    available = []
    holds = []
    for meter in meters:
        if not isinstance(meter, dict) or not isinstance(meter.get("used_pct"), (float, int)):
            continue
        reset = instant(meter.get("resets_at")) or observed + timedelta(minutes=ttl_min)
        if reset <= now:
            continue
        used = meter["used_pct"]
        available.append(used)
        if 0 < used and used >= threshold:
            holds.append(reset)
    return {"used_pct": max(available, default=None), "hold_until": max(holds, default=None)}


def dispatch_quota(cfg, meters, observed, now, wait=None):
    usage = quota_info(meters, observed, now, cfg.quota_hold_pct, cfg.quota_sample_ttl_min)
    if not wait and not usage["hold_until"]:
        return None
    wait = wait or {}
    rejected = instant(wait.get("rejected_at"))
    reset = instant(wait.get("resets_at"))
    measured_after = rejected and observed and observed > rejected and usage["used_pct"] is not None
    unknown_reset = bool(rejected and not reset and not measured_after)
    hold_until = max((date for date in (usage["hold_until"], reset) if date and date > now), default=None)
    auto_resume = wait.get("auto_resume", not rejected)
    retry_now = wait.get("retry_now", False)
    recheck_at = rejected + timedelta(minutes=cfg.quota_sample_ttl_min) if unknown_reset else None
    estimated = bool(hold_until and hold_until != reset and not any(
        instant(meter.get("resets_at")) == hold_until for meter in (meters or []) if isinstance(meter, dict)
    ))
    return {
        "kind": "exhausted" if rejected or usage["used_pct"] == 100 else wait.get("kind", "threshold"),
        "used_pct": usage["used_pct"] if usage["used_pct"] is not None else wait.get("used_pct"),
        "threshold_pct": cfg.quota_hold_pct,
        "hold_until": hold_until,
        "estimated": estimated,
        "auto_resume": auto_resume,
        "recheck_at": recheck_at if recheck_at and recheck_at > now else None,
        "can_retry": not hold_until and not retry_now and (not auto_resume or unknown_reset),
        "blocked": bool(hold_until or (not retry_now and (not auto_resume or (recheck_at and recheck_at > now)))),
    }


class LiveRequests:
    def __init__(self, store):
        self.store = store

    async def sync(self, row, raw, limit, timeout_min):
        request = sanitized_request(raw, limit)
        params = {**self.store.user, "assignment": row["id"],
                  "current": request[0] if request else None}
        async with self.store.db.get_session() as session:
            assignment = (await session.execute(text("""
                SELECT status, stop_requested FROM crew_assignment
                WHERE user_id = :user_id AND id = :assignment FOR UPDATE
            """), params)).one()
            if assignment.stop_requested or assignment.status not in ("starting", "running", "asking", "unknown"):
                request = None
                params["current"] = None
            await session.execute(text("""
                UPDATE crew_request
                SET status = CASE WHEN deadline <= now() THEN 'expired' ELSE 'closed' END
                WHERE user_id = :user_id AND assignment_id = :assignment AND status = 'pending'
                    AND id IS DISTINCT FROM CAST(:current AS uuid)
            """), params)
            record = None
            if request:
                request_id, kind, message, fields, deadline = request
                now = datetime.now(timezone.utc)
                deadline = min(deadline, row["deadline"], now + timedelta(minutes=timeout_min))
                await session.execute(text("""
                    INSERT INTO crew_request (id, user_id, assignment_id, kind, payload, options, deadline, status)
                    VALUES (:current, :user_id, :assignment, :kind, CAST(:payload AS jsonb),
                            CAST(:options AS jsonb), :deadline, 'pending')
                    ON CONFLICT (id) DO NOTHING
                """), {**params, "kind": kind, "payload": json.dumps({"message": message}),
                       "options": json.dumps(fields), "deadline": deadline})
                record = (await session.execute(text("""
                    UPDATE crew_request SET
                        status = CASE WHEN status = 'pending' AND deadline <= now() THEN 'expired' ELSE status END
                    WHERE user_id = :user_id AND assignment_id = :assignment AND id = :current
                    RETURNING id, status, answer
                """), params)).mappings().one_or_none()
            await session.commit()
        return dict(record) if record else None

    async def decide(self, request_id, revision, decision, values):
        params = {**self.store.user, "id": request_id, "revision": revision}
        async with self.store.db.get_session() as session:
            request = (await session.execute(text("""
                SELECT q.kind, q.options FROM crew_request q
                JOIN crew_assignment a ON (a.user_id, a.id) = (q.user_id, q.assignment_id)
                JOIN crew_task t ON (t.user_id, t.id) = (a.user_id, a.task_id)
                WHERE q.user_id = :user_id AND q.id = :id AND a.revision = :revision
                    AND a.revision = t.revision AND NOT a.stop_requested
                    AND a.status IN ('starting', 'running', 'asking', 'unknown')
                    AND q.status = 'pending' AND q.deadline > now()
                FOR UPDATE OF a
            """), params)).mappings().one_or_none()
            if not request:
                raise TaskConflict("O pedido já foi respondido, expirou ou foi encerrado.")
            answer = {"decision": decision, "values": valid_answer(request["kind"], request["options"], decision, values)}
            result = await session.execute(text("""
                UPDATE crew_request SET status = 'answered', answer = CAST(:answer AS jsonb), answered_at = now()
                WHERE user_id = :user_id AND id = :id AND status = 'pending' AND deadline > now()
            """), {**params, "answer": json.dumps(answer)})
            if not result.rowcount:
                raise TaskConflict("O pedido expirou.")
            await session.commit()

    async def inbox(self, device_id=None):
        return await self.store._list("""
            SELECT q.id, q.kind, q.payload->>'message' AS message, q.options AS fields, q.deadline,
                   t.id AS task_id, t.title, t.revision, a.device_id
            FROM crew_request q
            JOIN crew_assignment a ON (a.user_id, a.id) = (q.user_id, q.assignment_id)
            JOIN crew_task t ON (t.user_id, t.id) = (a.user_id, a.task_id)
            WHERE q.user_id = :user_id AND q.status = 'pending' AND q.deadline > now()
                AND a.revision = t.revision AND NOT a.stop_requested
                AND a.status IN ('starting', 'running', 'asking', 'unknown')
                AND (CAST(:device AS text) IS NULL OR a.device_id = :device)
            ORDER BY q.deadline LIMIT 100
        """, device=device_id)
