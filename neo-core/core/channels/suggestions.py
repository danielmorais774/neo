"""Os chips do compositor do canal (docs/canais-contexto-plan.md §9, J3).

Até ``suggest_count`` mensagens que ele provavelmente mandaria agora, cada uma
presa ao bloco de onde saiu (o clique fixa esse bloco só para a próxima
mensagem). Uma chamada ao slot ``channel_router``, separada da rota e DEPOIS da
resposta do Neo: no J0, os chips feitos antes da resposta sugeriam o que a
resposta já ia dizer.

Gera na hora do pedido, quando a última mensagem do canal mudou (``based_on``),
uma geração por vez por canal. Enquanto o Neo ainda responde (a última
mensagem é dele), devolve vazio sem guardar: a resposta muda o que vale sugerir.
O cache fica na memória do processo; o ``--reload`` apaga e o próximo pedido gera
de novo.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from core.channels import judge as j

logger = logging.getLogger(__name__)

#: (usuário, canal) → (id da última mensagem, sugestões).
_cache: dict[tuple[UUID, str], tuple[str, list[dict[str, Any]]]] = {}
_locks: dict[tuple[UUID, str], asyncio.Lock] = {}


def clear() -> None:
    _cache.clear()
    _locks.clear()


async def generate(db: Any, llm: j.LLM, user_id: UUID, slug: str, s: j.JudgeSettings,
                   now: datetime | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """As sugestões do canal agora, e o que a chamada deu (ms, erro, recusas)."""
    from core.channels.store import block_messages, route_candidates

    now = now or datetime.now(timezone.utc)
    blocks = await route_candidates(db, user_id)
    cands = j.suggest_candidates(slug, blocks, s)
    msgs = await block_messages(db, [c.block.session_id for c in cands], per_block=s.msgs_per_block) if cands else {}
    cands = j.with_messages(cands, msgs)
    if not cands:
        return [], {"skipped": "sem bloco"}
    system, user = j.suggest_prompt(slug, j.pack(cands, msgs, now, s))
    out = await j.ask_suggestions(llm, system, user, s.suggest_timeout_s)
    if out.error:
        return [], {"ms": round(out.ms), "error": out.error}
    ok, recusas = j.parse_suggestions(out.raw, cands, msgs, s)
    return [x.as_dict() for x in ok], {"ms": round(out.ms), "refused": recusas}


async def suggestions_for(db: Any, llm: j.LLM | None, user_id: UUID, slug: str,
                          s: j.JudgeSettings | None = None) -> dict[str, Any]:
    """``{enabled, based_on, items}`` para o compositor do canal ``slug``."""
    from core.channels.store import last_message

    s = s or j.JudgeSettings.from_ajustes()
    if not s.suggest_enabled or llm is None:
        return {"enabled": False, "based_on": None, "items": []}
    last = await last_message(db, user_id, slug)
    if last is None:
        return {"enabled": True, "based_on": None, "items": []}
    based_on, role = str(last[0]), last[1]
    if role == "user":  # o Neo ainda está respondendo
        return {"enabled": True, "based_on": based_on, "items": [], "waiting": True}
    key = (user_id, slug)
    hit = _cache.get(key)
    if hit and hit[0] == based_on:
        return {"enabled": True, "based_on": based_on, "items": hit[1]}
    async with _locks.setdefault(key, asyncio.Lock()):
        hit = _cache.get(key)
        if hit and hit[0] == based_on:
            return {"enabled": True, "based_on": based_on, "items": hit[1]}
        try:
            items, info = await generate(db, llm, user_id, slug, s)
        except Exception as exc:  # noqa: BLE001 — sem chips, o compositor segue
            logger.warning("[channels] sugestões #%s falharam: %s", slug, exc)
            items, info = [], {"error": str(exc)[:200]}
        # Guarda também o vazio: sem isso, uma falha do modelo viraria uma chamada por pedido.
        _cache[key] = (based_on, items)
        logger.info("[channels] sugestões #%s: %d %s", slug, len(items), info)
        return {"enabled": True, "based_on": based_on, "items": items}
