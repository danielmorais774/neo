"""Diário local de diagnóstico da prévia."""

import json
import logging
import time
from collections import deque
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Annotated
from uuid import UUID

from pydantic import Field, StringConstraints

from .protocol import Record

LOG_PATH = Path.home() / "Library" / "Logs" / "Neo Bot" / "preview-trace.ndjson"
MAX_EVENTS = 1500
ShortText = Annotated[str, StringConstraints(max_length=280)]


class TraceLink(Record):
    session_id: UUID
    turn_id: UUID


class BrowserEvent(Record):
    event: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.]{0,63}$")]
    at_ms: int = Field(ge=0)
    clock_ms: int = Field(ge=0)
    turn_id: UUID | None = None
    details: dict[str, ShortText | int | float | bool | None] = Field(default_factory=dict, max_length=24)


class TraceBatch(Record):
    session_id: UUID
    events: list[BrowserEvent] = Field(max_length=40)


class PreviewTrace:
    def __init__(self, path: Path | None):
        self.path = path
        self.rows = deque(maxlen=MAX_EVENTS)
        self.handler = None
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            for previous in (path.with_name(path.name + ".1"), path):
                if previous.exists():
                    with previous.open(encoding="utf-8") as stream:
                        for line in deque(stream, maxlen=MAX_EVENTS):
                            try:
                                self.rows.append(json.loads(line))
                            except json.JSONDecodeError:
                                continue
            path.touch(mode=0o600, exist_ok=True)
            self.handler = RotatingFileHandler(path, maxBytes=1024 * 1024, backupCount=2, encoding="utf-8")

    def append(self, row):
        self.rows.append(row)
        if self.handler:
            line = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
            self.handler.emit(logging.LogRecord(__name__, logging.INFO, __file__, 0, line, (), None))

    def server(self, event, link, **details):
        self.append({
            "source": "prévia", "event": event,
            "at_ms": time.time_ns() // 1_000_000,
            "session_id": str(link.session_id), "turn_id": str(link.turn_id),
            "details": details,
        })

    def browser(self, batch):
        for event in batch.events:
            self.append({"source": "navegador", "session_id": str(batch.session_id), **event.model_dump(mode="json")})

    def close(self):
        if self.handler:
            self.handler.close()
