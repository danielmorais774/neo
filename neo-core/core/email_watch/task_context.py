"""Referência IMAP que o código fornece ao turno de tarefa do vigia."""

from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class TaskMail:
    mailbox: str
    uidvalidity: str
    uid: str


task_mail: ContextVar[TaskMail | None] = ContextVar("email_watch_task_mail", default=None)
