"""Pedido curto que só faz sentido como continuação do resumo de notícias.

session-ccb47f10 (22/11): numa conversa NOVA, "me conta o resumo de novo" e
"fala para mim" não têm a palavra "notícia" — a skill não carregou, o modelo
reescreveu de cabeça um resumo velho achado no `conversation_recall` (só de
política, de um teste anterior) e depois rodou 7 rodadas de ferramentas de voz.

A decisão é do código, com âncora e afordância (regra da casa para guardas):
- afordância: a mensagem é curta e pede "o resumo" (artigo definido — um resumo
  que já existe; "faz um resumo do pdf" não casa) ou "fala/lê/toca pra mim";
- âncora: houve uma entrega de notícias para este usuário nas últimas
  `[noticias] contexto_horas`, em qualquer conversa.
Medido no corpus (90 dias, 1386 mensagens do Daniel): 12 casam, todas sobre
notícias.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from typing import Any

logger = logging.getLogger(__name__)

#: "o resumo d(o|a|e) X" só conta com estes X; "o resumo do pdf" é outro assunto.
_OBJETOS_DE_NOTICIA = {"noticia", "noticias", "dia", "hoje", "manha", "jornal"}
_RESUMO = re.compile(r"\bo\s+resumo\b(?:\s+(de\s+novo|(?:de|do|da|dos|das)\s+(\w+)))?")
_OUVIR = re.compile(
    r"\b(fala|fale|le|leia|conta|toca|toque|repete)\s+(pra|para)\s+mim\b"
    r"|\bquero\s+ouvir\b|\b(toca|tocar|ouvir)\s+(o\s+)?audio\b"
)
_MAX_PALAVRAS = 10


def _norm(texto: str) -> str:
    t = unicodedata.normalize("NFKD", (texto or "").lower())
    return " ".join("".join(c for c in t if not unicodedata.combining(c)).split())


def pede_continuacao(mensagem: str | None) -> bool:
    """A mensagem é um pedido curto de "o resumo" / "fala pra mim"?"""
    m = _norm(mensagem or "")
    if not m or len(m.split()) > _MAX_PALAVRAS:
        return False
    r = _RESUMO.search(m)
    if r and (r.group(2) is None or r.group(2) in _OBJETOS_DE_NOTICIA):
        return True
    return bool(_OUVIR.search(m))


async def entrega_recente(db: Any, user_id: Any, horas: float) -> bool:
    """Houve entrega de resumo de notícias para este usuário nas últimas `horas`?"""
    if db is None or user_id is None or horas <= 0 or not hasattr(db, "get_session"):
        return False
    from sqlalchemy import text

    try:
        async with db.get_session() as s:
            n = (await s.execute(
                text(
                    # spec_json é `json` (não jsonb): sem o operador `?`.
                    "SELECT count(*) FROM agent_job WHERE kind = 'noticias' AND user_id = :uid "
                    "AND spec_json->'entrega' IS NOT NULL "
                    "AND created_at > (now() AT TIME ZONE 'utc') - make_interval(mins => :m)"
                ),
                {"uid": str(user_id), "m": int(horas * 60)},
            )).scalar()
    except Exception as exc:  # noqa: BLE001 — sem a consulta, nada muda no turno
        logger.warning("[noticias] consulta de entrega recente falhou: %s", exc)
        return False
    return bool(n)
