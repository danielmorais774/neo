"""Relatório da F8 a partir dos registros da Oficina e do caminho anterior."""

import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import json
from uuid import UUID

from core.crew.parity import report
from db.async_client import AsyncPostgresClient
from shared.config import get_settings


async def run(owner, start, end):
    db = AsyncPostgresClient(get_settings().database_url)
    try:
        data = await report(db, owner, start, end)
        print(json.dumps(data, ensure_ascii=False, indent=2))
    finally:
        await db.dispose()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--user", type=UUID, required=True, help="UUID do dono da Oficina")
    cli.add_argument("--since", type=datetime.fromisoformat, required=True, help="Início ISO 8601, com fuso")
    cli.add_argument("--until", type=datetime.fromisoformat, help="Fim exclusivo, com fuso")
    args = cli.parse_args()
    if args.since.utcoffset() is None or args.until and args.until.utcoffset() is None:
        cli.error("informe o fuso em --since e --until")
    now = datetime.now(timezone.utc)
    end = args.until or min(now, args.since + timedelta(days=7))
    if end <= args.since or end > now:
        cli.error("o intervalo precisa estar no passado e ter duração positiva")
    asyncio.run(run(args.user, args.since, end))
