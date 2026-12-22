"""Os fatos que o contato pode citar, lidos do banco (presence-attention §18, F3).

Cada função devolve um fato pronto (ou ``None``) e nunca levanta: um fato que
faltou só deixa o contato mais curto.

- ``news_today``: a edição das 6h (job ``noticias`` da agenda) concluída hoje.
  Consulta, não produtor (§18.2): o despachante de jobs não precisa saber da fila.
- ``first_name``: o primeiro nome do dono, da entidade do usuário no PKS.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)

_TOPICS = re.compile(r"(\d+)\s+t[óo]picos?")
_AUDIO = re.compile(r"[áa]udio de (\d+)\s*s")


def parse_summary(summary: str | None) -> dict[str, Any]:
    """'24 fontes, 18 tópicos, áudio de 295s' → ``{"topics": 18, "audio_s": 295}``. Puro."""
    out: dict[str, Any] = {}
    s = summary or ""
    if m := _TOPICS.search(s):
        out["topics"] = int(m.group(1))
    if m := _AUDIO.search(s):
        out["audio_s"] = int(m.group(1))
    return out


async def news_today(db: Any, user_id: UUID, now: datetime, *, tz: Any, day_starts_h: int) -> dict[str, Any] | None:
    """A edição de hoje, se saiu e ele ainda não pediu as notícias depois dela."""
    from sqlalchemy import text

    local = now.astimezone(tz)
    day_start = local.replace(hour=day_starts_h, minute=0, second=0, microsecond=0)
    if local < day_start:
        day_start -= timedelta(days=1)
    # agent_job guarda UTC sem fuso.
    since = day_start.astimezone(timezone.utc).replace(tzinfo=None)
    try:
        async with db.get_session() as session:
            row = (await session.execute(
                text(
                    "SELECT finished_at, result_summary FROM agent_job WHERE user_id = :u "
                    "AND kind = 'noticias' AND status = 'completed' AND spec_json->>'origem' = 'agenda' "
                    "AND finished_at >= :since ORDER BY finished_at DESC LIMIT 1"
                ),
                {"u": user_id, "since": since},
            )).first()
            if row is None:
                return None
            # Já pediu as notícias depois da edição? Então não oferece de novo.
            asked = (await session.execute(
                text(
                    "SELECT 1 FROM agent_job WHERE user_id = :u AND kind = 'noticias' "
                    "AND spec_json->>'origem' = 'pedido' AND created_at >= :t LIMIT 1"
                ),
                {"u": user_id, "t": row[0]},
            )).first()
    except Exception as exc:  # noqa: BLE001
        logger.warning("[attention] edição de notícias não lida: %s", exc)
        return None
    if asked is not None:
        return None
    finished = row[0].replace(tzinfo=timezone.utc) if row[0].tzinfo is None else row[0]
    return {**parse_summary(row[1]), "at": finished.astimezone(tz).strftime("%H:%M")}


async def first_name(db: Any, user_id: UUID) -> str | None:
    try:
        from core.pks.repository import PKSRepository

        repo = PKSRepository(db.session_factory)
        async with db.get_session() as session:
            ws = await repo.get_personal_workspace(session, user_id)
            if ws is None:
                return None
            ent = await repo.get_primary_user_entity(session, ws.id)
    except Exception as exc:  # noqa: BLE001
        logger.debug("[attention] nome do dono não lido: %s", exc)
        return None
    name = (getattr(ent, "name", None) or "").strip()
    return name.split()[0] if name else None
