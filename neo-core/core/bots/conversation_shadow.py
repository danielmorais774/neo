"""A sombra parte do turno autenticado e da origem que o Core já resolveu."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import time
from datetime import timezone
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from sqlalchemy import text

from core.pks.ontology import INTERNAL_FIELD_KEYS
from core.pks.sensitivity import is_redacted
from shared.ajustes import ajustes

logger = logging.getLogger(__name__)
_pending: set[asyncio.Task] = set()

_MESSAGES = text("""
    WITH origin AS (
        SELECT m.created_at, m.id
        FROM conversation_message m JOIN conversation_session s ON s.id = m.session_id
        WHERE m.id = :turn AND m.session_id = :conversation AND m.user_id = :owner AND s.user_id = :owner
    ), candidates AS MATERIALIZED (
        SELECT m.id, m.role, m.content, m.created_at
        FROM conversation_message m CROSS JOIN origin
        WHERE m.session_id = :conversation AND m.user_id = :owner
          AND (m.created_at, m.id) < (origin.created_at, origin.id)
          AND m.role IN ('user', 'assistant') AND m.tool_call_id IS NULL AND m.tool_name IS NULL
          AND COALESCE(m.msg_metadata->>'source', '') NOT IN ('schedule', 'bot_step', 'bot_delegate')
          AND COALESCE(m.msg_metadata->>'silenced', '') IN ('', 'false')
          AND btrim(m.content) <> ''
        ORDER BY m.created_at DESC, m.id DESC
        LIMIT 150
    ), recent AS (
        SELECT * FROM candidates ORDER BY created_at DESC, id DESC LIMIT :window
    ), query AS (
        SELECT websearch_to_tsquery('portuguese', :terms) AS value
    ), ranked AS (
        SELECT c.id, c.role, c.created_at, ts_rank_cd(doc.vec, query.value) AS rank,
               CASE WHEN char_length(c.content) <= :evidence_chars THEN c.content
                    ELSE ts_headline('portuguese', left(c.content, 8000), query.value,
                                     'StartSel=[, StopSel=], MaxFragments=1, MaxWords=32, MinWords=10')
               END AS excerpt
        FROM candidates c CROSS JOIN query
        CROSS JOIN LATERAL (SELECT to_tsvector('portuguese', left(c.content, 8000)) AS vec) doc
        WHERE doc.vec @@ query.value AND NOT EXISTS (SELECT 1 FROM recent r WHERE r.id = c.id)
        ORDER BY rank DESC, c.created_at DESC, c.id DESC
        LIMIT :keywords
    )
    SELECT 'window' AS source, id, role, left(content, :window_chars) AS snippet, created_at, 0 AS rank
    FROM recent
    UNION ALL
    SELECT 'keywords', id, role, left(excerpt, :evidence_chars), created_at, rank FROM ranked
    ORDER BY source, rank DESC, created_at ASC, id ASC
""")


def _source(items):
    return {"status": "ok" if items else "empty", "items": items}


async def _messages(db, cfg, payload):
    terms = " OR ".join(dict.fromkeys(re.findall(r"[^\W_]{3,48}", payload["text"].casefold())[:18]))
    async with db.get_session() as db_session:
        rows = (await db_session.execute(_MESSAGES, {
            "turn": payload["turn_id"], "conversation": payload["conversation_id"], "owner": payload["user_id"],
            "terms": terms, "window": cfg.janela, "keywords": cfg.candidatos_lexicais,
            "window_chars": cfg.janela_chars, "evidence_chars": cfg.evidencias_chars,
        })).mappings().all()
    buckets = {"window": [], "keywords": []}
    for row in rows:
        created = row["created_at"]
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        buckets[row["source"]].append({
            "id": str(row["id"]), "author": row["role"], "text": row["snippet"],
            "created_at": created.isoformat(),
        })
    return {name: _source(items) for name, items in buckets.items()}


async def _pks(pks, cfg, payload):
    if pks is None:
        return {"status": "unavailable", "items": []}
    groups = await pks.retriever.rank_existing_fields(
        user_id=payload["user_id"], user_message=payload["text"], budget_tokens=220,
    )
    selected = []
    for entity, fields in groups:
        if is_redacted("", entity.sensitivity):
            continue
        for field in fields:
            if field.key in INTERNAL_FIELD_KEYS or is_redacted(field.key, field.sensitivity) or field.value is None:
                continue
            value = pks.context_builder._format_field_value(field.key, field.value)
            selected.append({"id": str(field.id), "author": "pks",
                             "text": f"{entity.name}: {field.key} = {value}"[:cfg.evidencias_chars]})
            if len(selected) >= cfg.candidatos_pks:
                return _source(selected)
    return _source(selected)


async def _read(coro, seconds, fallback):
    try:
        return await asyncio.wait_for(coro, timeout=seconds)
    except TimeoutError:
        return fallback("timeout")
    except Exception as exc:
        logger.warning("[neo-bot-shadow] fonte de contexto indisponível (%s)", type(exc).__name__)
        return fallback("unavailable")


def _missing(status):
    return {"status": status, "items": []}


async def _send(db, pks, cfg, address, secret, payload):
    trace = payload["trace_id"]
    started = time.monotonic()
    try:
        messages, facts = await asyncio.gather(
            _read(_messages(db, cfg, payload), cfg.timeout_contexto_s,
                  lambda status: {"window": _missing(status), "keywords": _missing(status)}),
            _read(_pks(pks, cfg, payload), cfg.timeout_contexto_s, _missing),
        )
        gathered_ms = round((time.monotonic() - started) * 1000)
        now = int(time.time())
        envelope = {**payload, **messages, "pks": facts, "audience": "neo-bot/shadow-v1",
                    "issued_at": now, "expires_at": now + 30}
        body = json.dumps(envelope, default=str, ensure_ascii=False, separators=(",", ":")).encode()
        signature = hmac.new(secret, body, hashlib.sha256).hexdigest()
        async with httpx.AsyncClient(timeout=cfg.timeout_servico_s, trust_env=False) as client:
            reply = await client.post(address, content=body,
                                      headers={"Content-Type": "application/json", "X-Neo-Bot-Signature": signature})
            reply.raise_for_status()
        result = reply.json()
        if str(result.get("trace_id")) != str(trace):
            logger.warning("[neo-bot-shadow] trace=%s resposta fora do turno", trace)
            return
        decision = result.get("decision") or {}
        status = result.get("status")
        if status not in ("ok", "invalid_header", "missing_reply", "timeout", "provider_error",
                          "stream_incomplete", "duplicate", "capacity", "input_budget"):
            status = "unexpected_response"
        route = decision.get("route")
        work = decision.get("work")
        header_ms = result.get("header_ms")
        logger.info("[neo-bot-shadow] trace=%s turn=%s conversation=%s status=%s route=%s work=%s window=%s keywords=%s pks=%s context_ms=%d header_ms=%s total_ms=%d",
                    trace, payload["turn_id"], payload["conversation_id"],
                    status,
                    route if route in ("reply", "clarify", "silent", "delegate") else None,
                    work if work in ("none", "create") else None,
                    messages["window"]["status"], messages["keywords"]["status"], facts["status"],
                    gathered_ms, header_ms if type(header_ms) is int and 0 <= header_ms <= 60000 else None,
                    round((time.monotonic() - started) * 1000))
    except Exception as exc:
        logger.warning("[neo-bot-shadow] trace=%s turn=%s serviço indisponível (%s)",
                       trace, payload["turn_id"], type(exc).__name__)


def offer(db, pks, *, user_id, device_id, conversation_id, turn_id, channel, utterance, has_attachments):
    origin = os.environ.get("NEO_BOT_SHADOW_URL", "").rstrip("/")
    secret = os.environ.get("NEO_BOT_CORE_SHARED_KEY", "").encode()
    if not origin or len(secret) < 32 or str(user_id) != os.environ.get("NEO_BOT_SHADOW_USER_ID"):
        return None
    url = urlsplit(origin)
    if (not url.hostname or url.username or url.path or url.query or url.fragment
        or not (url.scheme == "https" or url.scheme == "http" and url.hostname in {"127.0.0.1", "::1", "localhost"})):
        return None
    cfg = ajustes().bot_conversacional.f1
    if len(_pending) >= cfg.simultaneos or not utterance.strip() or len(utterance) > cfg.turno_chars:
        return None
    trace = uuid4()
    payload = {"user_id": user_id, "device_id": device_id, "turn_id": turn_id, "trace_id": trace,
               "conversation_id": conversation_id, "channel": channel, "text": utterance,
               "has_attachments": has_attachments}
    task = asyncio.create_task(_send(db, pks, cfg, f"{origin}/bot/v1/turns/shadow", secret, payload))
    _pending.add(task)
    task.add_done_callback(_pending.discard)
    return trace
