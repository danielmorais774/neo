"""Texto do desfecho escrito a partir do recibo (chat, prévia e download dizem o mesmo).

Sai do caminho antigo (chat.py, o interceptador) para sobreviver à F3 do plano
docs/composicao-como-tool-do-cerebro-plan.md: as tools do cérebro usam o mesmo texto.

Cada trecho leva os seus fatos (``core/entrega/turno.Desfecho``): a contagem e os
nomes que faltaram. A resposta do modelo que já os traz, com as próprias palavras,
não ganha o trecho repetido; a que diz 5 para um recibo 4 de 5 ganha.
"""
from __future__ import annotations

import re

_SUPERSEDED = "Uma versão mais recente mudou a lista. Use a proposta mais recente para confirmar a composição."


def plain(value: str) -> str:
    # Impede que um nome vindo de catálogo ou modelo injete marcador de arquivo.
    cleaned = " ".join(value.split()).replace("<", "‹").replace(">", "›")
    return re.sub(r"([\\`*_[\]#|])", r"\\\1", cleaned)


def _lista(lista: dict) -> tuple[str, tuple[str, ...]]:
    """A conferência do "todos de X" (``tools._estado_da_lista``), dita ao usuário."""
    if lista.get("livre"):
        # "livre" não tem conferência: a resposta diz que a escolha foi do Neo, para que
        # um "todos de X" declarado como livre não passe por lista conferida.
        return ("Os itens foram escolhidos por mim; a lista não foi conferida.",
                ("escolhi|escolhidos|escolhidas|escolha",))
    grupo = plain(lista.get("grupo") or "o grupo pedido")
    if not lista.get("conferida"):
        return ("Não consegui conferir se a lista está completa.",
                ("lista", "não", "conferir|verificar|confirmar|conferida|verificada|conferi|verifiquei"))
    faltando = list(lista.get("faltando") or ())
    if not faltando:
        return (f"Conferi a lista pela Wikipédia: nenhum item de {grupo} ficou de fora.",
                ("lista", "conferi|conferida|verifiquei|verificada", "nenhum|completa"))
    nomes = ", ".join(map(plain, faltando))
    if len(faltando) == 1:
        return f"A conferência da lista achou 1 que pode faltar: {nomes}.", tuple(faltando)
    return f"A conferência da lista achou {len(faltando)} que podem faltar: {nomes}.", tuple(faltando)


def outcome_parts(result, lista: dict | None = None) -> list[tuple[str, tuple[str, ...]]]:
    """(trecho, fatos) do desfecho, na ordem da resposta."""
    present, missing = result.get("present", []), result.get("missing", [])
    state = result["state"]
    ready = result.get("file_id")
    if state == "running":
        return [("Já estou montando a composição dessa lista.", ())]
    parts: list[tuple[str, tuple[str, ...]]] = []
    if state == "complete" and ready:
        parts.append((f"Composição pronta. Os **{len(present)} itens** aprovados estão no PNG.", (str(len(present)),)))
    elif state == "partial":
        total = len(present) + len(missing)
        head = f"Conferi **{len(present)} de {total} itens**."
        head += " Segue a versão parcial." if ready else " A composição ainda está incompleta. Nenhum arquivo foi publicado."
        parts.append((head, (str(len(present)), str(total))))
        if missing:
            parts.append(("Faltam: " + ", ".join(map(plain, missing)) + ".", tuple(missing)))
        if present:
            parts.append(("Presentes: " + ", ".join(map(plain, present)) + ".", tuple(present)))
    else:
        text = "Não consegui confirmar a publicação da composição."
        if missing:
            text += " Não consegui confirmar: " + ", ".join(map(plain, missing)) + "."
        if result.get("reason") == "superseded":
            text = _SUPERSEDED
        parts.append((text, ()))
    if lista and state in {"complete", "partial"}:
        parts.append(_lista(lista))
    if ready and state in {"complete", "partial"}:
        parts.append((f"[[IMAGE:file:{ready}]]", ()))
    return parts


def outcome_desfecho(result, lista: dict | None = None) -> dict:
    """O ``desfecho`` do resultado de ``composicao_montar`` (contrato em core/entrega/turno.py)."""
    parts = outcome_parts(result, lista)
    return {
        "chave": "composicao", "texto": "\n\n".join(text for text, _ in parts),
        "partes": [{"texto": text, "fatos": list(facts)} for text, facts in parts],
    }


def outcome_reply(result, lista: dict | None = None):
    text = "\n\n".join(part for part, _ in outcome_parts(result, lista))
    state = result["state"]
    ready = result.get("file_id")
    if state == "running":
        return text, {}
    meta = {
        "composition": {
            key: result[key] for key in ("operation_id", "version", "state", "present", "missing", "reason") if key in result
        }
    }
    if ready and state in {"complete", "partial"}:
        meta["files"] = [{key: result[key] for key in ("file_id", "name", "size_bytes")}]
    return text, meta
