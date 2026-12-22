"""Quem é o dono dos cadastros de notícias quando o banco tem mais de um usuário.

A VPS tem 5 usuários (o Daniel e 4 contas de teste de 2026-05/07), então a regra
"o único usuário" das rotas do painel não serve para os scripts. O dono é quem já
tem o cadastro `fontes_noticias`; antes da instalação, quem tem mais sessões.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text


async def resolver_dono(db: Any, explicito: str | None = None) -> uuid.UUID:
    if explicito:
        return uuid.UUID(explicito)
    async with db.get_session() as s:
        dono = (
            await s.execute(
                text("SELECT user_id FROM neo_data_dataset WHERE slug = 'fontes_noticias' LIMIT 1")
            )
        ).scalar()
        if dono is None:
            dono = (
                await s.execute(
                    text(
                        "SELECT user_id FROM conversation_session WHERE user_id IS NOT NULL "
                        "GROUP BY user_id ORDER BY count(*) DESC LIMIT 1"
                    )
                )
            ).scalar()
    if dono is None:
        raise RuntimeError("nenhum usuário encontrado — passe --user <uuid>")
    return uuid.UUID(str(dono))
