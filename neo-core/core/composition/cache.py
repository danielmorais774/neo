"""Cache do resolvedor no Postgres (tabela ``composition_cache``, migração jc4d5e6f7a8b).

Medido na F0: a API do Wikidata limita o IP da VPS em rajada (37 de 192 respostas
429) e o SPARQL oscila de 0,03 a 43 s. Bandeiras, seleções e clubes se repetem
entre pedidos, então a segunda composição com os mesmos itens não vai à rede.
Cache é otimização: sem a tabela (migração ainda não rodada) ele se desliga e a
resolução segue pela rede.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError

from db.models import CompositionCache

logger = logging.getLogger(__name__)


class PostgresCache:
    def __init__(self, db, days: int):
        self.db = db
        self.days = days
        self.disabled = days <= 0

    def _off(self, exc: Exception) -> None:
        if not self.disabled:
            logger.warning("[composition] cache desligado nesta instância: %s", type(exc).__name__)
        self.disabled = True

    async def get_many(self, kind: str, keys: list[str]) -> dict[str, Any]:
        if self.disabled or not keys:
            return {}
        cutoff = datetime.utcnow() - timedelta(days=self.days)
        try:
            async with self.db.get_session() as tx:
                rows = (await tx.execute(
                    select(CompositionCache.key, CompositionCache.value).where(
                        CompositionCache.kind == kind, CompositionCache.key.in_(keys),
                        CompositionCache.fetched_at >= cutoff,
                    )
                )).all()
        except DBAPIError as exc:
            self._off(exc)
            return {}
        return {key: value for key, value in rows}

    async def put_many(self, kind: str, values: dict[str, Any]) -> None:
        if self.disabled or not values:
            return
        now = datetime.utcnow()
        stmt = insert(CompositionCache.__table__).values([
            {"kind": kind, "key": key, "value": value, "fetched_at": now} for key, value in values.items()
        ])
        stmt = stmt.on_conflict_do_update(
            index_elements=["kind", "key"], set_={"value": stmt.excluded.value, "fetched_at": stmt.excluded.fetched_at},
        )
        try:
            async with self.db.get_session() as tx:
                await tx.execute(stmt)
                await tx.commit()
        except DBAPIError as exc:
            self._off(exc)
