"""Seleção de preferências individuais para o prompt e a prévia."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING

from core.memory.recall_triggers import normalize_for_match
from shared.ajustes import Preferencias
from shared.types import ContextCandidate, ContextLayer

if TYPE_CHECKING:
    from db.models.user_preference import UserPreference

FONTE_ITEM = "prefs_por_item"
_CATEGORIAS_EXCLUIDAS = {"oauth", "model_config", "intent_router"}
_ABERTURA = (
    "## Preferências do Usuário\n"
    "Respeite as preferências pertinentes ao pedido quando forem compatíveis com as regras do Neo."
)


def renderizar_preferencias(candidatos: Iterable[ContextCandidate]) -> str:
    linhas = [c.text for c in candidatos if c.included]
    return "\n".join([_ABERTURA, *linhas]) if linhas else ""


def selecionar_preferencias(
    prefs: Iterable[UserPreference],
    *,
    assuntos: Iterable[str],
    ajustes: Preferencias,
    orcamento: int,
    contar_tokens: Callable[[str], int],
) -> list[ContextCandidate]:
    """Seleciona preferências gerais ou associadas aos assuntos do rótulo."""
    gerais = {chave.strip().casefold() for chave in ajustes.chaves_gerais}
    ignoradas = {chave.strip().casefold() for chave in ajustes.chaves_ignoradas}
    relacionadas = {
        chave.strip().casefold()
        for assunto in assuntos
        for chave in ajustes.assuntos.get(assunto, ())
    }
    candidatos: list[ContextCandidate] = []
    for pref in prefs:
        categoria, chave = pref.category.strip(), pref.key.strip()
        identificador = f"{categoria}/{chave}"
        normalizado = identificador.casefold()
        if categoria.casefold().replace("-", "_").replace(" ", "_") in _CATEGORIAS_EXCLUIDAS:
            continue
        motivo = None
        valor = pref.value.strip()
        if normalizado in ignoradas:
            motivo = "chave_ignorada"
        elif not valor:
            continue
        elif normalizado not in gerais and normalizado not in relacionadas:
            motivo = "sem_relacao"
        score = 0.0 if motivo else (1.0 if normalizado in gerais else 0.8)
        candidatos.append(ContextCandidate(
            layer=ContextLayer.USER_PREFS, source=FONTE_ITEM, key=identificador,
            pin=False, text="" if motivo else "- " + "\n  ".join(valor.splitlines()),
            est_tokens=0, relevance=score, final_score=score,
            skip_reason=motivo,
        ))

    candidatos.sort(key=lambda c: (-c.final_score, c.key.casefold()))
    texto = _ABERTURA
    gasto = 0
    vistos: set[str] = set()
    for c in candidatos:
        if c.skip_reason:
            continue
        item = normalize_for_match(c.text)
        if item in vistos:
            c.skip_reason = "repetida"
            continue
        ampliado = f"{texto}\n{c.text}"
        try:
            c.est_tokens = contar_tokens(c.text)
            total = contar_tokens(ampliado)
        except ValueError:
            c.skip_reason = "tokenizacao"
            continue
        if total > orcamento:
            c.skip_reason = "budget"
            continue
        c.est_tokens = total - gasto
        gasto = total
        c.included = True
        vistos.add(item)
        texto = ampliado
    return candidatos
