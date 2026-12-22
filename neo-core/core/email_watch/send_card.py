"""O envio pedido por tarefa do vigia fica pendente até o clique do dono."""

from __future__ import annotations

import re
from typing import Any

from core.authority import com_portao
from core.mailbox.client import MailboxError, normalize_recipients
from core.mailbox.tools import MailboxToolExecutor, _caixa_do_neo
from db.models.release_request import STATUS_APROVADA
from shared import ToolCall, get_settings

SEND_RELEASE = "email_watch_send"
_CARD_LIMIT = 600


async def request_send(service: Any, authority: Any, arguments: dict[str, Any]) -> str:
    """Guarda o rascunho no card, junto de todos os destinatários e do assunto."""
    if service is None or authority is None or authority.user_id is None or authority.session_id is None:
        return "O serviço de aprovação está indisponível."
    try:
        recipients = normalize_recipients(arguments.get("para"))
    except MailboxError:
        return "O e-mail precisa de destinatários válidos para abrir o card."
    subject = str(arguments.get("assunto") or "").strip()
    body = str(arguments.get("corpo") or "").strip()
    if not subject or not body or len(subject) > 200 or re.search(r"[\r\n]", subject):
        return "O e-mail precisa de assunto em uma linha e corpo para abrir o card."
    preview = f"Para: {', '.join(recipients)}\nAssunto: {subject}\n\n{body}"
    if len(preview) > _CARD_LIMIT:
        return "Este rascunho passa do limite do card. Mostre-o ao Daniel e deixe o envio para ele."
    view = await service.create(
        user_id=authority.user_id, session_id=authority.session_id,
        campos=["envio de e-mail"], destino=", ".join(recipients), destino_tipo="email",
        finalidade="Enviar o rascunho da tarefa do vigia", origem="agenda",
        tool=SEND_RELEASE, payload=preview, preview=preview, exact_payload=True,
    )
    return f"O rascunho aguarda aprovação no card {view.id}. Encerre o turno sem reenviar."


async def send_approved(row: Any, service: Any, vault: Any) -> str:
    if row.status != STATUS_APROVADA or row.origem != "agenda" or row.user_id != row.decided_by:
        return "Envio do vigia recusado."
    label = _caixa_do_neo()
    if not get_settings().neo_email_send_enabled or not label:
        return "A caixa de envio do Neo está indisponível."
    cards = await service.cards_of([row])
    preview = cards.get(str(row.id), {}).get("preview", "")
    headers, separator, body = preview.partition("\n\n")
    names = headers.splitlines()
    if not separator or len(names) != 2 or not names[0].startswith("Para: ") or not names[1].startswith("Assunto: "):
        return "Não foi possível recuperar o rascunho aprovado."
    await service.consume(row.id, payload=preview)
    executor = com_portao(MailboxToolExecutor(vault), rotulo="envio do vigia aprovado")
    result = await executor.execute_tool_call(ToolCall(
        name="email_send",
        arguments={"para": names[0][6:], "assunto": names[1][9:], "corpo": body, "credential": label},
    ))
    return "O e-mail aprovado foi enviado." if (result.result or {}).get("ok") else "O envio aprovado falhou."
