"""Contrato de sombra da conversa, versão 1."""

import json
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Evidence(Record):
    id: UUID
    author: Literal["user", "assistant", "pks"]
    text: str = Field(min_length=1, max_length=600)
    created_at: datetime | None = None


class Source(Record):
    status: Literal["ok", "empty", "timeout", "unavailable"]
    items: list[Evidence] = Field(default_factory=list, max_length=12)


class Turn(Record):
    audience: Literal["neo-bot/shadow-v1"]
    issued_at: int
    expires_at: int
    user_id: UUID
    device_id: str = Field(min_length=1, max_length=128)
    turn_id: UUID
    trace_id: UUID
    conversation_id: UUID
    channel: str | None = Field(default=None, max_length=64)
    text: str = Field(min_length=1, max_length=4096)
    has_attachments: bool = False
    window: Source
    keywords: Source
    pks: Source


class Decision(Record):
    playback: Literal["keep", "hold", "resume", "replace"]
    route: Literal["silent", "reply", "clarify", "delegate"]
    work: Literal["none", "status", "create", "revise", "cancel"]
    target: str | None


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate keys")
    return obj


def parse_header(line: str) -> Decision:
    if not line.startswith("{") or not line.rstrip("\r").endswith("}"):
        raise ValueError("invalid framing")
    decision = Decision.model_validate(json.loads(line, object_pairs_hook=_unique_object))
    # A entrada F1 só tem texto. A F2 fornece o registro de tarefas resolvidas.
    if decision.playback != "keep" or decision.target is not None or decision.work not in ("none", "create"):
        raise ValueError("decision outside the current state")
    if decision.work == "create" and decision.route != "delegate":
        raise ValueError("work requires delegation")
    return decision
