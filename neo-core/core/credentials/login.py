"""O USUÁRIO de um login guardado — dado que o site da credencial já tem.

Num portal de faculdade ou de governo o usuário é um documento (CPF). Duas
regras, as duas em código:

* no site da credencial ele pode ser digitado: quem cadastrou o login com aquele
  domínio já disse onde o valor vale. Antes, a trava de dado pessoal barrava o
  próprio login dele (sessões 7df0763a e bb009a8f);
* para o modelo ele não aparece quando é documento: o modelo usa o marcador
  ``«cofre:rótulo»`` e o código troca na hora de digitar.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from core.release.sensitive import classificar_valor

#: Tipos de credencial que são um login de site.
TIPOS_DE_LOGIN = ("password", "basic")

_SO_NUMERO = re.compile(r"[\d.\-/\s]+")
#: Sequência numérica escrita num texto, com ou sem máscara.
_NUMERO_NO_TEXTO = re.compile(r"(?<![\w.])\d(?:[\d.\-/ ]{5,}\d)(?![\w])")


def mesmo_login(a: str, b: str) -> bool:
    """O mesmo usuário? Número ignora a máscara (``529.982…`` == ``529982…``)."""
    a, b = str(a or "").strip(), str(b or "").strip()
    if not a or not b:
        return False
    if a.casefold() == b.casefold():
        return True
    if _SO_NUMERO.fullmatch(a) and _SO_NUMERO.fullmatch(b):
        digitos = re.sub(r"\D", "", a)
        return bool(digitos) and digitos == re.sub(r"\D", "", b)
    return False


def usuario_de(info: Any) -> str:
    return str((getattr(info, "fields", None) or {}).get("username") or "").strip()


def e_documento(usuario: str) -> bool:
    """O usuário é um dado pessoal pela forma (CPF, CNPJ, cartão, CEP)?"""
    return classificar_valor(usuario) is not None


def ocultar_logins(texto: str, usuarios: Iterable[str], substituto: str) -> str:
    """Os usuários-documento já digitados saem do que volta ao modelo (a página os mostra)."""
    usuarios = list(usuarios or ())
    if not texto or not usuarios:
        return texto

    def _troca(achado: re.Match) -> str:
        trecho = achado.group(0)
        return substituto if any(mesmo_login(trecho, u) for u in usuarios) else trecho

    return _NUMERO_NO_TEXTO.sub(_troca, texto)


def sem_logins_escritos(texto: str, infos: Iterable[Any], marcador) -> tuple[str, list[str]]:
    """Troca documento-usuário do cofre escrito por extenso por ``marcador(info)``.

    O cérebro (ou o próprio Daniel) escreve o número na tarefa; recusar a tarefa
    inteira por causa do login dele era o beco da bb009a8f. Devolve o texto e os
    rótulos trocados.
    """
    logins = [
        (usuario_de(i), i)
        for i in infos
        if getattr(i, "kind", "") in TIPOS_DE_LOGIN and e_documento(usuario_de(i))
    ]
    trocados: list[str] = []
    if not texto or not logins:
        return texto, trocados

    def _troca(achado: re.Match) -> str:
        trecho = achado.group(0)
        for usuario, info in logins:
            if mesmo_login(trecho, usuario):
                trocados.append(info.label)
                return marcador(info)
        return trecho

    return _NUMERO_NO_TEXTO.sub(_troca, texto), trocados
