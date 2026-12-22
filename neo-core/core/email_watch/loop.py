"""Varredura em sombra, baseline e registro das decisões do vigia."""

from __future__ import annotations

import asyncio
import logging
import time
import traceback
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from core.email_watch import store
from core.email_watch.actions import WatchActions
from core.email_watch.decide import Decision, EmailWatchDecider, IncomingMail, notice, precheck
from core.email_watch.rules import RuleSection, read_sections
from core.mailbox.client import MailboxError, list_watch_inbox
from core.mailbox.tools import MailboxToolExecutor
from core.scheduler.timing import get_tz
from core.skills.library import SkillLibrary
from shared.ajustes import EmailWatch

logger = logging.getLogger(__name__)


def limit_task(decision: Decision, message: IncomingMail, remaining: int) -> Decision:
    if "task" not in decision.actions or remaining > 0:
        return decision
    warning = notice(message, "Teto de tarefas do dia")
    actions = tuple(action for action in decision.actions if action != "task")
    return replace(
        decision, actions=tuple(dict.fromkeys((*actions, "notify"))),
        text=warning.text, note=warning.note,
    )


class EmailWatchLoop:
    def __init__(
        self, *, db: Any, library: SkillLibrary, get_store: Callable[[], Any],
        decider: EmailWatchDecider, config: Callable[[], EmailWatch],
        warn: Callable[[str, str], Awaitable[None]],
        actions: WatchActions,
    ) -> None:
        self.db = db
        self.library = library
        self.get_store = get_store
        self.decider = decider
        self.config = config
        self.warn = warn
        self.actions = actions
        self._last_good: dict[str, dict[str, RuleSection]] = {}
        self._warnings: dict[str, str] = {}
        self._task: asyncio.Task | None = None
        self._last_started: float | None = None
        # (caixa, UIDVALIDITY, UID) -> (falhas, quando tentar de novo). Em memória: um reload
        # zera a contagem e o e-mail ganha tentativas extras, nunca menos.
        self._retries: dict[tuple[str, str, str], tuple[int, float]] = {}

    def _retry_due(self, key: tuple[str, str, str], now: float) -> bool:
        return key not in self._retries or self._retries[key][1] <= now

    def _postpone(self, key: tuple[str, str, str], decision: Decision, cfg: EmailWatch, now: float) -> bool:
        """Adia o e-mail cuja decisão veio de fallback. False quando o teto acabou e o aviso vale."""
        if not decision.fallback:
            self._retries.pop(key, None)
            return False
        failures = self._retries.get(key, (0, 0.0))[0] + 1
        if failures >= cfg.decision_attempts:
            self._retries.pop(key, None)
            logger.warning(
                "[email-watch] UID %s de %s: %s em %d tentativa(s); gravando o aviso genérico",
                key[2], key[0], decision.note, failures,
            )
            return False
        self._retries[key] = (failures, now + cfg.decision_retry_s)
        logger.info(
            "[email-watch] UID %s de %s: %s; tentativa %d de %d, nova em %ss",
            key[2], key[0], decision.note, failures, cfg.decision_attempts, cfg.decision_retry_s,
        )
        return True

    async def tick(self) -> None:
        cfg = self.config()
        if not cfg.enabled or (self._task is not None and not self._task.done()):
            return
        now = time.monotonic()
        if self._last_started is not None and now - self._last_started < cfg.interval_s:
            return
        self._last_started = now
        self._task = asyncio.create_task(self.sweep(cfg), name="email-watch")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task

    async def _warning(self, key: str, message: str) -> None:
        if self._warnings.get(key) == message:
            return
        logger.warning("[email-watch] %s", message)
        try:
            await self.warn(key, message)
        except Exception:  # O aviso de uma caixa não impede as outras de rodar.
            logger.warning("[email-watch] não foi possível publicar o aviso de %s", key)
            return
        self._warnings[key] = message

    async def sweep(self, cfg: EmailWatch) -> None:
        if not cfg.enabled:
            return
        try:
            sections = read_sections(self.library, cfg.skill)
        except (OSError, ValueError):
            await self._warning("email-watch", f"Revise a skill {cfg.skill}. O vigia usa a última versão válida.")
            sections = self._last_good.get(cfg.skill, {})
        else:
            self._last_good[cfg.skill] = sections
            self._warnings.pop("email-watch", None)
        for section in sections.values():
            if not section.active:
                continue
            try:
                await self._sweep_mailbox(section, cfg)
            except MailboxError as exc:
                await self._warning(section.mailbox, str(exc))
            except Exception as exc:
                # Só tipo e ponto de origem: a mensagem da exceção pode trazer trechos do e-mail.
                frame = traceback.extract_tb(exc.__traceback__)[-1]
                logger.warning(
                    "[email-watch] varredura de %s falhou: %s em %s:%s (%s)",
                    section.mailbox, type(exc).__name__, frame.filename.rsplit("/", 1)[-1], frame.lineno, frame.name,
                )
                await self._warning(section.mailbox, f"Falha na varredura de {section.mailbox}.")
            else:
                self._warnings.pop(section.mailbox, None)

    async def _sweep_mailbox(self, section: RuleSection, cfg: EmailWatch) -> None:
        address = section.mailbox
        async with self.db.get_session() as db, db.begin():
            if not await store.lock_mailbox(db, address):
                return
            old_epoch, old_scope = await store.state(db, address)
            known = await store.known_uids(db, address, old_epoch)
            expanded_scope = old_scope == "unread" and cfg.read_scope == "all"
            connection, _label = await MailboxToolExecutor(self.get_store()).mailbox_for_address(address)
            epoch, inbox = await list_watch_inbox(
                **connection, minutes=cfg.window_min, unread_only=cfg.read_scope == "unread",
                known_epoch=old_epoch, known_uids=known, baseline=expanded_scope,
                limit=2 * cfg.max_per_sweep,
            )
            # Esquece a tentativa do e-mail que saiu da janela, foi lido em outro lugar ou mudou de época.
            listed = {(address, epoch, str(item["id"])) for item in inbox}
            for key in [key for key in self._retries if key[0] == address and key not in listed]:
                del self._retries[key]
            if old_epoch != epoch or expanded_scope:
                note = "janela inicial" if old_epoch is None else "mudança de UIDVALIDITY ou escopo de leitura"
                await store.save_baseline(db, address, epoch, [item["id"] for item in inbox], section.rules_hash, note)
                await store.set_state(db, address, epoch, cfg.read_scope)
                return
            if old_scope != cfg.read_scope:
                await store.set_state(db, address, epoch, cfg.read_scope)
            if not inbox:
                return

            now = time.monotonic()
            checked = []
            pending = []
            for item in reversed(inbox):
                message = IncomingMail.from_inbox(item, cfg.snippet_chars)
                early = precheck(section, message)
                if early is not None:
                    checked.append((message, early, ""))
                elif not self._retry_due((address, epoch, message.id), now):
                    continue
                elif len(pending) < cfg.max_per_sweep:
                    pending.append(message)
            if pending:
                batch = await self.decider.decide(section, pending, cfg)
                checked.extend(
                    (message, batch.decisions[message.id], batch.model) for message in pending
                    if not self._postpone(
                        (address, epoch, message.id), batch.decisions[message.id], cfg, time.monotonic(),
                    )
                )
            midnight = datetime.now(get_tz(None)).replace(hour=0, minute=0, second=0, microsecond=0)
            tasks = await store.count_tasks(db, address, midnight.astimezone(timezone.utc), cfg.mode)
            current = self.config()
            if not current.enabled or current.mode != cfg.mode or current.read_scope != cfg.read_scope:
                return
            for message, decision, model in checked:
                decision = limit_task(decision, message, current.max_tasks_per_day - tasks)
                job_id = None
                if cfg.mode == "on":
                    decision, job_id = await self.actions.enqueue(db, section, epoch, message, decision)
                tasks += int("task" in decision.actions)
                await store.save_decision(
                    db, address, epoch, message.id, decision, section.rules_hash, model, cfg.mode, job_id,
                )
