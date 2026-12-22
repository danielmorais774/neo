"""Ensaio do classificador sem criar jobs, avisos ou registros de vistos."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.email_watch.decide import DecisionBatch, EmailWatchDecider, IncomingMail
from core.email_watch.rules import read_sections
from core.mailbox.client import MailboxError, list_watch_inbox
from core.mailbox.tools import MailboxToolExecutor
from core.skills.library import SkillLibrary
from shared.ajustes import EmailWatch


@dataclass
class DryRun:
    messages: list[IncomingMail]
    rounds: list[list[DecisionBatch]]


async def dry_run(
    *, library: SkillLibrary, store: Any, decider: EmailWatchDecider, cfg: EmailWatch,
    mailbox: str, last: int, repeat: int = 1,
) -> DryRun:
    address = mailbox.strip().lower()
    section = read_sections(library, cfg.skill).get(address)
    if section is None:
        raise MailboxError(f"A caixa {address} precisa de uma seção em {cfg.skill}.")
    connection, _label = await MailboxToolExecutor(store).mailbox_for_address(address, touch=False)
    _epoch, inbox = await list_watch_inbox(**connection, limit=last)
    messages = [IncomingMail.from_inbox(item, cfg.snippet_chars) for item in inbox]
    rounds = []
    for _ in range(repeat):
        rounds.append([
            await decider.decide(section, messages[offset:offset + cfg.max_per_sweep], cfg)
            for offset in range(0, len(messages), cfg.max_per_sweep)
        ])
    return DryRun(messages, rounds)
