"""O modelo da triagem e da revisão do PR: JSON, temperatura baixa e sem raciocínio.

Usa o papel ``cognitive`` do painel (o modelo do Neo), resolvido a CADA triagem,
então trocar o modelo lá vale sem reiniciar. Raciocínio ligado come o teto e
devolve ``content`` vazio ([[deepseek-empty-response-reasoning]]); a resposta
aqui É o JSON.
"""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

from shared import Message, MessageRole

_PRAZO_DA_CHAMADA_S = 90


class ModeloDeTriagem:
    def __init__(self, provider: Any, model: str | None) -> None:
        self.provider = provider
        self.model = model

    async def complete(self, system: str, user: str, *, max_tokens: int) -> str:
        resp = await asyncio.wait_for(
            self.provider.complete(
                messages=[
                    Message(role=MessageRole.SYSTEM, content=system),
                    Message(role=MessageRole.USER, content=user),
                ],
                model=self.model,
                temperature=0.1,
                max_tokens=max_tokens,
                disable_thinking=True,
                response_format={"type": "json_object"},
            ),
            timeout=_PRAZO_DA_CHAMADA_S,
        )
        return resp.get_content() or ""


def fabrica(*, db: Any, llm_router: Any, papel: str = "cognitive") -> Callable[[], Awaitable[ModeloDeTriagem]]:
    """``papel`` é o slot do painel: a triagem usa o do Neo; a revisão, o ``revisao``."""

    async def criar() -> ModeloDeTriagem:
        from modules.model_config import get_model_config

        cfg = await get_model_config(db, papel)
        return ModeloDeTriagem(llm_router.get_provider(cfg["provider"]), cfg.get("model"))

    return criar
