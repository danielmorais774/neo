"""Avisos operacionais do vigia no bloco da caixa no #geral."""

from datetime import datetime
from typing import Any

from core.channels import ChannelStore
from core.channels.keys import email_block
from core.email_watch.owner import owner_id
from core.scheduler.timing import get_tz


async def warn(db: Any, mailbox: str, text: str) -> None:
    owner = await owner_id(db)
    if owner is None:
        raise RuntimeError("Vigia sem dono para publicar o aviso")
    block = email_block(mailbox, datetime.now(get_tz(None)).date())
    session_id = await ChannelStore(db).session_for(owner, block)
    await db.save_message(
        session_id=session_id, role="assistant", content=text,
        user_id=owner, metadata={"source": "email_watch"},
    )
