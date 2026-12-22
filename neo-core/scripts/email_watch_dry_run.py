#!/usr/bin/env python3
"""Uso: python scripts/email_watch_dry_run.py --mailbox endereço --last 50 --repeat 3."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.credentials import build_credential_store
from core.email_watch.decide import EmailWatchDecider
from core.email_watch.dry_run import DryRun, dry_run
from core.llm.router import LLMRouter
from core.mailbox.client import MailboxError
from core.skills.library import SkillLibrary
from db import AsyncPostgresClient
from modules.llm_catalog.store import refresh
from shared import get_settings
from shared.ajustes import ajustes


def show(run: DryRun, *, show_subjects: bool) -> None:
    decisions = []
    for index, round_ in enumerate(run.rounds, 1):
        by_id = {uid: decision for batch in round_ for uid, decision in batch.decisions.items()}
        decisions.append(by_id)
        calls = [batch for batch in round_ if batch.latency_s is not None]
        fallbacks = sum(decision.fallback for decision in by_id.values())
        print(f"Rodada {index} · {len(by_id)} mensagens, {len(calls)} chamadas, {fallbacks} fallbacks")
        for number, batch in enumerate(calls, 1):
            cost = "não informado" if batch.cost_usd is None else f"US$ {batch.cost_usd:.6f}"
            print(f"  Lote {number} · {batch.model or 'modelo indisponível'} · {batch.latency_s:.2f} s · {cost}")
    print("UID\tRodada\tAções\tLinhas\tNota" + ("\tAssunto" if show_subjects else ""))
    consistent = 0
    consistent_without_fallback = 0
    for message in run.messages:
        actions = set()
        had_fallback = False
        for index, round_ in enumerate(decisions, 1):
            result = round_[message.id]
            actions.add(frozenset(result.actions))
            had_fallback |= result.fallback
            cells = [message.id, str(index), ", ".join(result.actions),
                     ", ".join(map(str, result.lines)) or "—", result.note or "—"]
            if show_subjects:
                cells.append(message.subject)
            print("\t".join(cells))
        if len(actions) == 1:
            consistent += 1
            consistent_without_fallback += int(not had_fallback)
    total = len(run.messages)
    if len(decisions) > 1 and total:
        print(f"Consistência das ações · {consistent}/{total} ({consistent / total:.1%})")
        print(f"Consistência sem fallback · {consistent_without_fallback}/{total} "
              f"({consistent_without_fallback / total:.1%})")


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    db = AsyncPostgresClient(settings.database_url)
    try:
        router = LLMRouter()
        await refresh(db, router, seed_if_empty=False)
        store = build_credential_store(db=db, key=settings.neo_cred_key)
        library = SkillLibrary(ROOT / "skills", settings)
        library.load()
        result = await dry_run(
            library=library, store=store, decider=EmailWatchDecider(db, router), cfg=ajustes().email_watch,
            mailbox=args.mailbox, last=args.last, repeat=args.repeat,
        )
        show(result, show_subjects=args.show_subjects)
        return 0
    except (MailboxError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        await db.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mailbox", required=True)
    parser.add_argument("--last", type=int, default=50)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--show-subjects", action="store_true", help="Exibe assuntos na tabela local.")
    options = parser.parse_args()
    if not 1 <= options.last <= 200 or not 1 <= options.repeat <= 10:
        parser.error("--last aceita 1–200 e --repeat aceita 1–10")
    logging.disable(logging.CRITICAL)
    raise SystemExit(asyncio.run(run(options)))
