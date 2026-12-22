"""Ensaio e diário do vigia, acessíveis pelo painel."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.exc import ProgrammingError

from api.auth import resolve_principal
from core.email_watch.dry_run import dry_run
from core.email_watch.owner import owner_id
from core.email_watch.rules import read_sections
from core.email_watch.store import latest
from core.mailbox.client import MailboxError
from shared.ajustes import ajustes

async def require_watch_owner(request: Request) -> None:
    principal = await resolve_principal(request)
    if principal.user_id is None:
        raise HTTPException(403, "Entre com a conta do dono para acessar o vigia de e-mail.")
    decider = getattr(request.app.state, "email_watch_decider", None)
    if decider is None:
        raise HTTPException(503, "O vigia de e-mail está indisponível.")
    if principal.user_id != await owner_id(decider.db):
        raise HTTPException(403, "Esta conta não é a dona do vigia de e-mail.")


router = APIRouter(prefix="/email-watch", tags=["email-watch"], dependencies=[Depends(require_watch_owner)])


class DryRunRequest(BaseModel):
    mailbox: str = Field(min_length=3, max_length=254)
    last: int = Field(default=20, ge=1, le=50)


@router.get("")
async def status(request: Request, limit: int = 25):
    state = request.app.state
    library = getattr(state, "skill_library", None)
    if library is None:
        raise HTTPException(503, "Biblioteca de skills indisponível.")
    cfg = ajustes().email_watch
    try:
        sections = read_sections(library, cfg.skill)
        decisions = await latest(state.email_watch_decider.db, max(1, min(limit, 100)))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except ProgrammingError as exc:
        if getattr(exc.orig, "sqlstate", None) != "42P01":
            raise
        decisions = []
    return {"mailboxes": list(sections), "decisions": decisions}


@router.post("/dry-run")
async def preview(payload: DryRunRequest, request: Request):
    state = request.app.state
    library = getattr(state, "skill_library", None)
    if library is None:
        raise HTTPException(503, "Biblioteca de skills indisponível.")
    try:
        run = await dry_run(
            library=library, store=getattr(state, "credential_store", None),
            decider=state.email_watch_decider, cfg=ajustes().email_watch,
            mailbox=payload.mailbox, last=payload.last,
        )
    except (MailboxError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    by_id = {uid: decision for batch in run.rounds[0] for uid, decision in batch.decisions.items()}
    return {
        "messages": [
            {"uid": mail.id, "subject": mail.subject, "sender": mail.sender,
             "actions": by_id[mail.id].actions, "lines": by_id[mail.id].lines, "note": by_id[mail.id].note}
            for mail in run.messages
        ],
    }
