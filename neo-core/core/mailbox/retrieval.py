"""Planejamento e seleção de trechos da busca de e-mails."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from datetime import date


@dataclass(frozen=True)
class Busca:
    """Filtros que se somam. Vários remetentes valem qualquer um."""

    de: tuple[str, ...] = ()
    assunto: str = ""
    texto: str = ""
    desde: date | None = None
    ate: date | None = None  # inclusivo
    consulta: str = ""
    variantes: tuple[str, ...] = ()
    expandir: bool = True


_PREFIXOS = frozenset({"banco", "cartao", "empresa", "grupo", "loja", "equipe", "time"})
_PALAVRA = re.compile(r"[^\W_]+")
_OPERADOR = re.compile(r"[:{}()\[\]\\\"\r\n]|\b(?:OR|AND|NOT)\b|^[-+]")


def _sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if not unicodedata.combining(c))


def _alias(nome: str) -> str | None:
    partes = nome.split()
    if len(partes) > 1 and _sem_acento(partes[0]).lower() in _PREFIXOS:
        return " ".join(partes[1:])
    return None


def plano(busca: Busca, limite: int) -> list[tuple[str, Busca]]:
    """Consulta original, aliases do remetente e reescritas do tópico.

    Aliases automáticos ficam restritos a nomes de exibição. Para uma busca com
    tópico estruturado, uma variante aceita a menção à marca no conteúdo e
    exige o tópico também. Remetentes de domínio/endereço e consulta livre
    são preservados. Todas as consultas repetem as datas explícitas.
    """
    base = replace(busca, variantes=())
    alternativas = iter(busca.variantes)
    if not (base.assunto or base.texto):
        base = replace(base, texto=next(alternativas, ""))
    consultas = [("original", base)]

    aliases: list[str] = []
    mencoes: list[str] = []
    if busca.expandir:
        for nome in busca.de:
            if not all(p.isalnum() for p in nome.split()):
                continue  # domínio, endereço ou expressão literal
            sem_acento = _sem_acento(nome)
            if sem_acento != nome:
                aliases.append(sem_acento)
            abreviado = _alias(nome)
            if abreviado and len(abreviado) >= 2:
                aliases.append(abreviado)
                mencoes.append(abreviado)
        if aliases:
            consultas.append(("remetente", replace(base, de=tuple(dict.fromkeys(aliases)))))

    campo = "assunto" if base.assunto else "texto"
    for variante in alternativas:
        consultas.append(("reformulada", replace(base, **{campo: variante})))

    if len(busca.de) == 1 and base.assunto and not base.texto:
        for mencao in mencoes:
            consultas.append(("mencao", replace(base, de=(), texto=mencao)))

    unicas: dict[Busca, str] = {}
    for origem, consulta in consultas:
        unicas.setdefault(consulta, origem)
    return [(origem, consulta) for consulta, origem in list(unicas.items())[:max(1, limite)]]


def variantes_validas(valores: object, limite: int) -> tuple[str, ...]:
    if not isinstance(valores, (list, tuple)):
        raise ValueError("'variantes' deve ser uma lista de termos sobre o assunto da mensagem.")
    termos: dict[str, str] = {}
    for valor in valores[:limite]:
        if not isinstance(valor, str) or _OPERADOR.search(valor.strip()):
            raise ValueError("Use termos simples em 'variantes'. Use 'consulta' para operadores do Gmail.")
        termo = " ".join(valor.split())[:300]
        if termo:
            termos.setdefault(termo.casefold(), termo)
    return tuple(termos.values())


def trecho(texto: str, tamanho: int, termos: frozenset[str]) -> str:
    """Prioriza o primeiro termo do tópico quando ele fica fora da abertura."""
    if len(texto) <= tamanho or not termos:
        return texto[:tamanho]
    for palavra in _PALAVRA.finditer(texto):
        if _sem_acento(palavra.group()).casefold() not in termos:
            continue
        if palavra.end() <= tamanho:
            break
        inicio = max(0, palavra.start() - tamanho // 3)
        return "…" + texto[inicio : inicio + tamanho - 1]
    return texto[:tamanho]


def termos_do_topico(busca: Busca) -> frozenset[str]:
    texto = " ".join((busca.assunto, busca.texto, *busca.variantes))
    return frozenset(p for p in _PALAVRA.findall(_sem_acento(texto).casefold()) if len(p) >= 4)
