"""Quais trechos de OUTRAS conversas vão ao prompt (docs/contexto-antigo-plan.md).

Puro: recebe o pedido, os trechos que a busca achou e os ajustes; devolve o veredito de
cada trecho. Sem LLM e sem banco, para ser medido sobre os diários
(``scripts/regua_contexto_antigo.py``) do mesmo jeito que roda no turno.

As três camadas, em ordem:

1. lixo certo nunca entra: eco do pedido, repetido, retorno de tarefa, aviso/promessa e
   recusa do Neo;
2. só entra quando a mensagem aponta para o passado ("lembra", "o que te passei");
3. no máximo ``max_trechos``, pela nota da busca.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

#: Por que o trecho sai (ou ``fica``). Vai ao diário e à régua.
MOTIVOS = (
    "fica", "vazio", "continuacao", "eco", "repetido", "aviso", "recusa", "sem_referencia", "teto",
)
_CONTINUACAO = "[continuacao automatica"


def dobrar(texto: str) -> str:
    """Sem acento, minúsculo e com espaços normalizados: o texto que os padrões leem."""
    t = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().casefold()
    return " ".join(t.split())


@dataclass(frozen=True)
class Trecho:
    chave: str
    texto: str
    nota: float
    papel: str | None = None  # "user" | "assistant" | None (resumo de sessão, cache antigo)


@dataclass(frozen=True)
class Veredito:
    chave: str
    fica: bool
    motivo: str


@dataclass
class Avaliacao:
    #: O trecho da mensagem que aponta para o passado ("que pedi para lembrar"), ou None.
    referencia: str | None
    vereditos: list[Veredito] = field(default_factory=list)

    def por_chave(self) -> dict[str, Veredito]:
        return {v.chave: v for v in self.vereditos}

    @property
    def ficam(self) -> list[str]:
        return [v.chave for v in self.vereditos if v.fica]


def _busca(padrao: str, texto: str) -> re.Match | None:
    try:
        return re.search(padrao, texto) if padrao and texto else None
    except re.error:
        return None


def _parecido(a: str, b: str, limite: float) -> bool:
    a, b = a[:200], b[:200]
    if not a or not b:
        return False
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= limite


def referencia_ao_passado(pedido: str, aj: Any) -> str | None:
    """O pedaço do pedido que aponta para uma conversa anterior, ou None."""
    m = _busca(getattr(aj, "referencia_ao_passado", ""), dobrar(pedido))
    return m.group(0) if m else None


def avaliar(pedido: str, trechos: list[Trecho], aj: Any) -> Avaliacao:
    """Veredito de cada trecho, na ordem em que vieram (a da nota da busca)."""
    pedido_d = dobrar(pedido)
    referencia = referencia_ao_passado(pedido, aj)
    limite = float(getattr(aj, "eco_semelhanca", 0.9))
    teto = int(getattr(aj, "max_trechos", 3))
    avaliacao = Avaliacao(referencia=referencia)
    vistos: list[str] = []
    ficaram = 0
    for t in sorted(trechos, key=lambda x: -x.nota):
        d = dobrar(t.texto)
        do_neo = t.papel != "user"
        if not d:
            motivo = "vazio"
        elif d.startswith(_CONTINUACAO):
            motivo = "continuacao"
        elif _parecido(d, pedido_d, limite):
            motivo = "eco"
        elif any(_parecido(d, v, limite) for v in vistos):
            motivo = "repetido"
        elif do_neo and _busca(getattr(aj, "aviso_do_neo", ""), d):
            motivo = "aviso"
        elif do_neo and _busca(getattr(aj, "recusa_do_neo", ""), d):
            motivo = "recusa"
        elif referencia is None:
            motivo = "sem_referencia"
        elif ficaram >= teto:
            motivo = "teto"
        else:
            motivo = "fica"
        if motivo not in ("vazio", "continuacao", "eco", "repetido"):
            vistos.append(d)
        if motivo == "fica":
            ficaram += 1
        avaliacao.vereditos.append(Veredito(t.chave, motivo == "fica", motivo))
    return avaliacao
