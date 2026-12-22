"""Vínculo de publicação usado pelo catálogo, oferta e downloads."""
from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from difflib import SequenceMatcher
from uuid import UUID

_operation: ContextVar[UUID | None] = ContextVar("composition_publication", default=None)
_MARKER = re.compile(
    r"\[\[(?:IMAGE|FILE):file:([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})(?:\|[^\]]*)?\]\]", re.I,
)
#: Todo marcador de arquivo do catálogo, inclusive o que não tem id de verdade
#: ("[[IMAGE:file:NA]]" da session-983aa6ba: o PNG ficou no sandbox, sem file_save).
ANY_FILE_MARKER = re.compile(r"\[\[(?:IMAGE|FILE):file:([^\]|]*)(?:\|[^\]]*)?\]\]", re.I)
#: Link de markdown para o catálogo ("[Baixar](file:<id>)"): nenhum cliente abre. O arquivo
#: chega por cartão ou por marcador. Dez deles na session-c886ab1c.
_LINK_DE_CATALOGO = re.compile(r"!?\[([^\]]*)\]\(file:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\)", re.I)
_UUID = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$", re.I)
#: Dito quando um marcador sai: "A grade está pronta:" sozinho seria alegação falsa.
MARCADOR_RETIRADO = "O arquivo citado acima não chegou a ser entregue."


@contextmanager
def publication_scope(operation_id: UUID):
    """Escopo instalado pelo servidor. Paths e argumentos de tools não o alteram."""
    token = _operation.set(operation_id)
    try:
        yield
    finally:
        _operation.reset(token)


def active_operation() -> UUID | None:
    return _operation.get()


def operation_of(entry) -> UUID | None:
    if entry is None:
        return None
    source = (getattr(entry, "meta_json", None) or {}).get("source") or {}
    operation = source.get("composition_id")
    return UUID(str(operation)) if operation else None


def owned_delivery(entry, user_id) -> bool:
    """Arquivos comuns seguem o catálogo existente. Composição exige o dono."""
    operation = operation_of(entry)
    if active_operation() is not None and operation != active_operation():
        return False
    return not operation or bool(user_id and str(entry.user_id) == str(user_id))


def verified_entry(row, entry) -> bool:
    if not row or not entry or entry.status != "available":
        return False
    result = row.result or {}
    receipt = result.get("receipt") or {}
    expected = {item["id"] for item in row.contract.get("items", [])}
    ids = [placement.get("item_id") for placement in receipt.get("placements", [])]
    covered = set(ids)
    state = result.get("state")
    valid_coverage = (
        state == "complete" and covered == expected
        or state == "partial" and row.contract.get("allow_partial") and covered < expected
    )

    return bool(
        valid_coverage and covered and len(covered) == len(ids)
        and entry.id == row.file_id and operation_of(entry) == row.id
        and entry.user_id == row.user_id and entry.session_id == row.session_id
        and entry.sha256 == receipt.get("sha256") and receipt.get("operation_id") == str(row.id)
        and receipt.get("version") == row.version and entry.mime == "image/png"
    )


def corrigir_ids_copiados(text: str, ruins, conhecidos, minimo: float) -> tuple[str, list[str]]:
    """Troca, nos marcadores ``ruins``, o id quase igual ao de um arquivo do turno.

    session-9f115264: "7dbf0f0f-…" no lugar de "7dbf0f60-…" custou uma rodada extra, e
    o modelo trocou a resposta por "o botão está aí". Quem tem o id certo é o código.
    Devolve o texto e os marcadores que continuam sem arquivo.
    """
    conhecidos = [str(fid).lower() for fid in conhecidos if fid]
    sobram: list[str] = []
    for marker in ruins:
        match = ANY_FILE_MARKER.fullmatch(marker)
        fid = match[1].strip().lower() if match else ""
        best = max(conhecidos, key=lambda known: SequenceMatcher(None, fid, known).ratio(), default=None)
        if _UUID.match(fid) and best and SequenceMatcher(None, fid, best).ratio() >= minimo:
            text = text.replace(marker, marker.replace(match[1], best))
        else:
            sobram.append(marker)
    return text, sobram


async def screen_catalog_delivery(store, user_id, text, files=(), images=()):
    """Retira referências não ofertáveis antes de gravar a mensagem ou repassá-la.

    Vale para todo marcador ``file:``: o que não aponta para arquivo disponível do
    usuário sai, inclusive o id que nem tem forma de id ("file:NA"). Se algum saiu, a
    resposta diz que o arquivo não foi entregue (``MARCADOR_RETIRADO``). Link de markdown
    para ``file:<id>`` vira só o texto dele.
    """
    text = _LINK_DE_CATALOGO.sub(r"\1", text or "")
    matches = list(ANY_FILE_MARKER.finditer(text))

    def file_id(item):
        return str(item.get("file_id") or item.get("id") or "").lower() if isinstance(item, dict) else ""

    ids = dict.fromkeys(
        [match[1].strip().lower() for match in matches]
        + [file_id(item) for item in (*files, *images) if file_id(item)]
    )
    allowed = set()
    for fid in ids:
        if not _UUID.match(fid):
            continue
        entry = await store.get(fid)
        if entry is not None and entry.status == "available" and owned_delivery(entry, user_id):
            allowed.add(fid)
    removed = 0

    def keep(match):
        nonlocal removed
        if match[1].strip().lower() in allowed:
            return match[0]
        removed += 1
        return ""

    screened = ANY_FILE_MARKER.sub(keep, text)
    if removed and MARCADOR_RETIRADO not in screened:
        screened = f"{screened.rstrip()}\n\n{MARCADOR_RETIRADO}" if screened.strip() else MARCADOR_RETIRADO
    return (
        screened,
        [item for item in files if not file_id(item) or file_id(item) in allowed],
        [item for item in images if not file_id(item) or file_id(item) in allowed],
    )
