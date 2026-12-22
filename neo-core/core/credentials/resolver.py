"""Qual credencial o cérebro quis dizer, quando ele não escreve o rótulo exato.

Em 28/11 o cofre tinha `campus aurora` e três tarefas seguidas pediram
`campus`, `campus` e `campus-aurora`. A busca era por texto idêntico: as
três rodaram sem login e sem o endereço do site, e o agente foi adivinhar onde
fica o Campus (um blog, um site com certificado vencido, o Bing).

A regra decide sem chutar: rótulo exato; depois o mesmo rótulo sem acento,
caixa e pontuação; depois o domínio; depois as palavras do pedido contidas no
rótulo, na descrição e no domínio de UMA credencial só. Dois candidatos = não
escolhe, e quem chamou recebe a lista.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable

from core.credentials.domain import host_casa, host_limpo

_NAO_PALAVRA = re.compile(r"[^a-z0-9]+")
#: Palavras que aparecem em qualquer pedido de login e não distinguem credencial.
_GENERICAS = frozenset({"login", "conta", "senha", "cofre", "acesso", "usuario", "do", "da", "de"})


def _chave(texto: str) -> str:
    bruto = unicodedata.normalize("NFKD", str(texto or "").lower())
    sem_acento = "".join(c for c in bruto if not unicodedata.combining(c))
    return _NAO_PALAVRA.sub(" ", sem_acento).strip()


def _palavras(texto: str) -> set[str]:
    return {p for p in _chave(texto).split() if len(p) >= 3 and p not in _GENERICAS}


def _texto_da(info: Any) -> str:
    campos = getattr(info, "fields", None) or {}
    return " ".join(
        str(x or "")
        for x in (getattr(info, "label", ""), getattr(info, "description", ""), campos.get("domain"))
    )


def achar(ref: str, infos: Iterable[Any]) -> tuple[Any | None, list[str]]:
    """``(credencial, candidatos)``. Credencial ``None`` com candidatos = ambíguo."""
    lista = list(infos or [])
    ref = str(ref or "").strip()
    if not ref or not lista:
        return None, []
    for info in lista:
        if getattr(info, "label", None) == ref or str(getattr(info, "id", "")) == ref:
            return info, []
    mesma = [i for i in lista if _chave(i.label) == _chave(ref)]
    if len(mesma) == 1:
        return mesma[0], []
    host = host_limpo(ref) if "." in ref else ""
    if host:
        pelo_site = [
            i for i in lista if host_casa(host, str((i.fields or {}).get("domain") or ""))
        ]
        if len(pelo_site) == 1:
            return pelo_site[0], []
        if pelo_site:
            return None, [i.label for i in pelo_site]
    pedidas = _palavras(ref)
    if not pedidas:
        return None, []
    contem = [i for i in lista if pedidas <= _palavras(_texto_da(i))]
    if len(contem) == 1:
        return contem[0], []
    return None, [i.label for i in contem]
