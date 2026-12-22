"""Formato dos avisos individuais e do resumo de e-mails na ilha."""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

from core.attention.island import hold_s
from shared.ajustes import ajustes

NOTICE_KIND = "email_watch_notify"
FALLBACK = "Novo e-mail. Abra a conversa para ver os detalhes."
_DIGEST_CHARS = 320
_MAX_TOPICS = 3


def clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    prefix = text[:limit - 1]
    if prefix and not text[limit - 1].isspace():
        prefix = prefix.rpartition(" ")[0] or prefix
    return prefix.rstrip(" .,;:") + "…"


def presentation(text: str, *, digest: bool = False) -> dict[str, Any] | None:
    cfg = ajustes()
    island = cfg.attention.island
    if not island.enabled:
        return None
    text = clip(text, _DIGEST_CHARS if digest else cfg.email_watch.island_summary_chars)
    if not text:
        return None
    seconds = max(cfg.email_watch.island_min_hold_s, hold_s(text, island))
    if digest:
        seconds = max(seconds, min(25, math.ceil(5 + len(text) * 0.06)))
    return {
        "text": text, "title": "Resumo de e-mails" if digest else "Vigia de e-mail",
        "icon": "suporte", "hold_s": seconds, "busy_wait_s": island.busy_wait_s,
    }


def is_mail_notice(payload: dict[str, Any]) -> bool:
    return (
        payload.get("kind_detail") == NOTICE_KIND
        and isinstance(payload.get("attention_island"), dict)
        and not payload.get("attention_quiet")
    )


def _existing_digest(payload: dict[str, Any]) -> dict[str, Any] | None:
    digest = payload.get("email_island_digest")
    if (
        isinstance(digest, dict) and type(digest.get("count")) is int and digest["count"] > 0
        and isinstance(digest.get("topics"), list)
    ):
        return digest
    return None


def digest_of(payloads: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Conta todos os e-mails, com até três motivos distintos, mais recentes primeiro."""
    count = 0
    topics: list[str] = []
    for payload in payloads:
        existing = _existing_digest(payload)
        if existing:
            count += existing["count"]
            candidates = existing["topics"]
        else:
            count += 1
            candidates = [payload["attention_island"].get("text", "")]
        for topic in candidates:
            topic = " ".join(str(topic or "").split()).strip(" .")
            if topic and topic != FALLBACK.rstrip(".") and topic not in topics:
                topics.append(topic)
    return {"count": count, "topics": topics[:_MAX_TOPICS]}


def digest_text(digest: dict[str, Any]) -> str:
    count, topics = digest["count"], digest["topics"]
    lead = "Chegou 1 e-mail" if count == 1 else f"Chegaram {count} e-mails"
    if not topics:
        return f"{lead}. Abra o #geral para ver os detalhes."
    suffix = f" Mais {count - len(topics)} no #geral." if count > len(topics) else ""
    budget = (_DIGEST_CHARS - len(lead) - len(suffix) - 1) // len(topics) - 2
    sentences = [f"{lead}."]
    for topic in topics:
        line = clip(topic, budget)
        sentences.append(line if line.endswith(("…", "!", "?")) else f"{line}.")
    return " ".join(sentences) + suffix


def compact_replay(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mantém cada id para o ACK e dá só a um deles o resumo visível do replay."""
    selected = []
    for i, msg in enumerate(messages):
        payload = msg.get("payload") or {}
        if not payload.get("attention_quiet") and (is_mail_notice(payload) or _existing_digest(payload)):
            selected.append((i, msg))
    if len(selected) < 2:
        return messages
    selected.sort(key=lambda pair: pair[1].get("created_at_unix") or 0)
    digest = digest_of(msg["payload"] for _, msg in reversed(selected))
    text = digest_text(digest)
    primary = next(
        (i for i, msg in reversed(selected) if _existing_digest(msg["payload"])), selected[-1][0],
    )
    result = messages.copy()
    for i, msg in selected:
        payload = dict(msg["payload"])
        if i == primary:
            # O chat conserva a mensagem original; a ilha ou o popup de reserva mostra o resumo.
            payload.setdefault("text", msg.get("body", ""))
            payload["email_island_digest"] = digest
            payload["attention_island"] = presentation(text, digest=True)
            result[i] = {**msg, "body": text, "description": text, "payload": payload}
        else:
            result[i] = {**msg, "payload": {**payload, "attention_quiet": True}}
    return result
