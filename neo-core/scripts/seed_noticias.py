"""Carrega as fontes de `scripts/data/noticias_fontes.csv` no cadastro `fontes_noticias`.

Idempotente pela `url`: linha que já existe é ATUALIZADA com o que está no CSV, sem
tocar no que o Neo escreve sozinho (`acesso_aprendido`, `ultima_analise`,
`ultima_falha`). Ver docs/noticias-plan.md §5.

    docker exec neo-core python3 scripts/seed_noticias.py --dry-run
    docker exec neo-core python3 scripts/seed_noticias.py [--user <uuid>]
"""

from __future__ import annotations

import asyncio
import csv
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.datasets.registry import DatasetRegistry  # noqa: E402
from core.datasets.service import DatasetService  # noqa: E402
from core.noticias.dono import resolver_dono  # noqa: E402
from db.async_client import AsyncPostgresClient  # noqa: E402
from shared.config import get_settings  # noqa: E402

CSV = Path(__file__).resolve().parent / "data" / "noticias_fontes.csv"
INTEIROS = {"intervalo_horas"}
BOOLEANOS = {"ativa"}


def _campos(linha: dict[str, str]) -> dict:
    campos: dict = {}
    for chave, valor in linha.items():
        valor = (valor or "").strip()
        if not valor:
            continue
        if chave in INTEIROS:
            campos[chave] = int(valor)
        elif chave in BOOLEANOS:
            campos[chave] = valor.lower() == "true"
        else:
            campos[chave] = valor
    return campos


async def main() -> int:
    seco = "--dry-run" in sys.argv
    explicito = sys.argv[sys.argv.index("--user") + 1] if "--user" in sys.argv else None

    db = AsyncPostgresClient(get_settings().database_url)
    uid = await resolver_dono(db, explicito)
    registry = DatasetRegistry(db=db)
    ds = await registry.get("fontes_noticias", user_id=uid)
    if ds is None:
        print(f"cadastro fontes_noticias não existe para {uid} — instale a skill noticias antes")
        return 2
    service = DatasetService(db=db, registry=registry)

    criadas = atualizadas = falhas = 0
    with CSV.open(encoding="utf-8") as f:
        linhas = list(csv.DictReader(f))
    for linha in linhas:
        campos = _campos(linha)
        existe = await service.list_rows(ds, user_id=uid, filtro={"url": campos["url"]}, limite=1)
        if seco:
            print(("atualizar" if existe["linhas"] else "criar"), campos["nome"])
            continue
        try:
            if existe["linhas"]:
                r = await service.update_row(
                    ds, user_id=uid, row_id=uuid.UUID(existe["linhas"][0]["id"]),
                    campos=campos, actor="seed",
                )
                atualizadas += 1 if r.get("ok") else 0
            else:
                r = await service.create_row(ds, user_id=uid, campos=campos, actor="seed")
                criadas += 1 if r.get("ok") else 0
            if not r.get("ok"):
                falhas += 1
                print("FALHOU (sem conferido):", campos["nome"])
        except Exception as exc:  # noqa: BLE001 — uma linha ruim não para a carga
            falhas += 1
            print("FALHOU:", campos.get("nome"), "—", exc)
    print(f"dono={uid} linhas_csv={len(linhas)} criadas={criadas} atualizadas={atualizadas} falhas={falhas}")
    return 1 if falhas else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
