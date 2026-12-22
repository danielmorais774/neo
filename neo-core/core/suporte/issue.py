"""G5 — o texto da issue, montado POR CÓDIGO a partir da ficha, sem dado de cliente.

A issue é pública (o repositório da demo é, e o coder a lê). A R6 do
``REGRAS.md`` diz que nome, e-mail, telefone e número de pedido de cliente nunca
vão para issue, commit nem PR. Duas camadas, as duas em código:

1. :meth:`Ficha.para_issue` já tira esses dados de cada campo;
2. :func:`conferir_sem_dado_de_cliente` olha o TEXTO FINAL e RECUSA se sobrou
   algo parecido, em vez de confiar na primeira camada.

O corpo do e-mail nunca entra: a issue só tem o que a ficha extraiu, e a ficha
foi escrita pelo modelo a partir de texto de terceiro, então cada linha passa
pela limpeza antes de chegar aqui.
"""

from __future__ import annotations

import re
from typing import Any

from core.suporte.triagem import (
    Ficha,
    _EMAIL,
    _PEDIDO,
    _TELEFONE,
    nomes_do_cliente,
)

_TETO_TITULO = 90


class IssueRecusada(ValueError):
    """A ficha não pode virar issue (não é bug, ou sobrou dado de cliente)."""


def conferir_sem_dado_de_cliente(texto: str, remetente: str = "", extras: Any = ()) -> None:
    """Levanta :class:`IssueRecusada` se o texto ainda parece ter dado de cliente (R6)."""
    for rotulo, rx in (("e-mail", _EMAIL), ("número de pedido", _PEDIDO), ("telefone", _TELEFONE)):
        achou = rx.search(texto or "")
        if achou:
            raise IssueRecusada(f"a issue ainda tem {rotulo} de cliente ('{achou.group(0)[:30]}'): R6")
    for nome in nomes_do_cliente(remetente, extras):
        if re.search(rf"\b{re.escape(nome)}\b", texto or "", re.I):
            raise IssueRecusada(f"a issue ainda tem o nome do cliente ('{nome}'): R6")


def texto_da_issue(ficha: dict[str, Any] | Ficha, remetente: str = "") -> tuple[str, str]:
    """``(título, corpo)`` da issue de um chamado ``bug``. Levanta :class:`IssueRecusada`."""
    f = ficha if isinstance(ficha, Ficha) else Ficha(**ficha)
    if f.classe != "bug":
        raise IssueRecusada(f"só um chamado classificado como bug vira issue (este é '{f.classe}')")
    dados = f.para_issue(remetente)
    if not dados["reproducao"]:
        raise IssueRecusada("a ficha não tem passos de reprodução")

    resumo = " ".join(dados["resumo"].split())
    curto = " ".join(dados.get("titulo", "").split()) or resumo
    titulo = (f"{dados['regra']}: " if dados["regra"] else "") + curto
    if len(titulo) > _TETO_TITULO:
        corte = titulo[: _TETO_TITULO - 1]
        # na última palavra inteira, não no meio dela
        titulo = (corte.rsplit(" ", 1)[0] if " " in corte[_TETO_TITULO // 2 :] else corte).rstrip(" ,;:") + "…"

    linhas = [f"## Problema\n\n{resumo}"]
    linhas.append("## Como reproduzir\n\n" + "\n".join(f"{i}. {p}" for i, p in enumerate(dados["reproducao"], 1)))
    if dados["esperado"]:
        linhas.append(f"## Comportamento esperado\n\n{dados['esperado']}")
    if dados["atual"]:
        linhas.append(f"## Comportamento atual\n\n{dados['atual']}")
    if dados["regra"]:
        linhas.append(f"## Regra de negócio\n\n{dados['regra']} do `REGRAS.md`.")
    linhas.append(
        "---\nAberta a partir de um chamado de suporte. Dados do cliente ficam de fora de propósito (R6)."
    )
    corpo = "\n\n".join(linhas)

    conferir_sem_dado_de_cliente(titulo + "\n" + corpo, remetente, f.nomes_citados)
    return titulo, corpo
