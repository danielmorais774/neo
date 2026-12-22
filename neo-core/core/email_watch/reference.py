"""Identidade do e-mail consultado e dos avisos do Vigia."""

import re
from email.utils import parseaddr
from typing import Any


_LEGACY_NOTICE_PREFIXES = frozenset({
    "A decisão veio inválida",
    "E-mail suspeito",
    "Modelo de decisão indisponível",
    "O vigia de suporte anterior ainda está ligado",
    "Prazo da decisão estourado",
    "Teto de tarefas do dia",
})


def notice_email_reference(spec: dict[str, Any], literal: str | None) -> dict[str, Any] | None:
    reference = spec.get("email_reference")
    if isinstance(reference, dict):
        return reference
    if not literal:
        return None
    line = literal.splitlines()[0]
    if line.startswith("Novo e-mail de "):
        rest = line.removeprefix("Novo e-mail de ")
    else:
        prefix, _, rest = line.partition(" · ")
        if prefix not in _LEGACY_NOTICE_PREFIXES:
            return None
    sender, sep, subject = rest.partition(" · ")
    if sep and sender and subject:
        return {"sender": sender, "subject": subject}
    return None


def sender_address(ref: dict[str, Any]) -> str:
    address = parseaddr(str(ref.get("sender") or ""))[1].casefold()
    return address if re.fullmatch(r"[^\s<>@]+@[^\s<>@]+", address) else ""


def subject_key(ref: dict[str, Any]) -> str:
    return " ".join(str(ref.get("subject") or "").casefold().split())


def list_or_thread(ref: dict[str, Any]) -> tuple[str, frozenset[str]]:
    headers = ref.get("headers") or {}
    list_header = headers.get("list-id", "").strip()
    ids = re.findall(r"<([^<>\s]+)>", list_header)
    list_id = (ids[0] if len(ids) == 1 else list_header).casefold()
    messages = {
        value.casefold()
        for name in ("message-id", "references", "in-reply-to")
        for value in re.findall(r"<([^<>\s]+)>", headers.get(name, ""))
    }
    # O Thread-Index do Outlook inclui a raiz (22 bytes) seguida dos passos de resposta.
    if index := headers.get("thread-index"):
        import base64
        import binascii

        try:
            decoded = base64.b64decode(index, validate=True)
        except (ValueError, binascii.Error):
            pass
        else:
            if len(decoded) >= 22:
                messages.add("thread-index:" + decoded[:22].hex())
    return list_id, frozenset(messages)


def same_email_series(anchor: dict[str, Any], candidate: dict[str, Any]) -> bool:
    sender = sender_address(anchor)
    if not sender or sender != sender_address(candidate):
        return False
    original_list, original_thread = list_or_thread(anchor)
    new_list, new_thread = list_or_thread(candidate)
    # Quando os dois e-mails declaram uma lista, a lista precisa coincidir.
    if original_list and new_list:
        return original_list == new_list
    return bool(original_thread & new_thread)


def notice_label(destinations: tuple[str, ...] | list[str]) -> str:
    label = "Notificação automática · Vigia de e-mail"
    if "geral" in destinations:
        label += " · publicado no #geral"
    additional = [name for key, name in (("notch", "ilha"), ("whatsapp", "WhatsApp")) if key in destinations]
    if additional:
        label += " · destinos do aviso: " + ", ".join(additional)
    return label
