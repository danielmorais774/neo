"""Identidade que recebe e administra os e-mails do vigia."""

from typing import Any
from uuid import UUID

from shared.ajustes import ajustes


async def owner_id(db: Any) -> UUID | None:
    username = ajustes().email_watch.owner_username.strip()
    if username:
        user = await db.get_user_by_username(username)
        return user.id if user else None
    ids = await db.list_user_ids()
    return ids[0] if len(ids) == 1 else None
