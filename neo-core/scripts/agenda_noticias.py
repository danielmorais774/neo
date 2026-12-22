"""Cria (uma vez) a regra da agenda que gera o resumo de notícias às 6h, calada.

Idempotente pelo nome: rodar de novo só mostra a regra que já existe. Ver
docs/noticias-plan.md §11.4. Muda o horário pela tela /agenda.

    docker exec neo-core python3 scripts/agenda_noticias.py [--user <uuid>]
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.noticias.dono import resolver_dono  # noqa: E402
from core.scheduler.service import ScheduleService  # noqa: E402
from db.async_client import AsyncPostgresClient  # noqa: E402
from shared.config import get_settings  # noqa: E402

NOME = "Resumo de notícias da manhã"


async def main() -> int:
    explicito = sys.argv[sys.argv.index("--user") + 1] if "--user" in sys.argv else None
    db = AsyncPostgresClient(get_settings().database_url)
    uid = await resolver_dono(db, explicito)
    service = ScheduleService(db=db)
    for tarefa in await service.list(uid):
        if tarefa.name == NOME:
            print(f"já existe: {tarefa.id} próximo={tarefa.next_run_at} ativa={tarefa.enabled}")
            return 0
    tarefa = await service.create(
        {
            "name": NOME,
            "description": (
                "Gera e guarda o resumo de tecnologia, IA e política com o áudio (até 5 min). "
                "Calada: o Daniel pede quando quiser ('me fala o resumo das notícias')."
            ),
            "schedule_kind": "cron",
            "schedule_expr": "0 6 * * *",
            "timezone": "America/Fortaleza",
            "action_kind": "job",
            "action_json": {"kind": "noticias", "spec": {"origem": "agenda"}},
            "notify_policy": "silent",
            "misfire_policy": "skip",
            "overlap_policy": "skip",
        },
        user_id=uid,
    )
    print(f"criada: {tarefa.id} próximo={tarefa.next_run_at} (UTC)")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
