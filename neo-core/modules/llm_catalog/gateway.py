"""O que o OpenRouter diz de cada modelo: lê imagem? Fonte para a marca do catálogo.

A marca "visão" do catálogo era um checkbox digitado à mão no painel. Em 28/11,
8 dos 26 modelos do OpenRouter estavam marcados como cegos e liam imagem (o
hy4-flash, o DeepSeek do cérebro, o MiniMax, o Haiku 5.5), e os slots que exigem
visão (o navegador do servidor, o olho do local) nem os ofereciam. Aqui a lista
pública do gateway vira a referência, com cache.

Só CORRIGE para cima (cego → vê): o gateway dizer que não lê imagem num modelo
marcado como "vê" vira aviso no log, porque desmarcar cegaria em silêncio um
slot que já funciona.
"""

from __future__ import annotations

import logging
import time
from typing import Any

logger = logging.getLogger(__name__)

_URL = "https://openrouter.ai/api/v1/models"
#: id → entradas aceitas ("text", "image", …), e quando foi lido.
_cache: tuple[float, dict[str, list[str]]] | None = None


def _base(model_id: str) -> str:
    """'deepseek/deepseek-v4.1-flash@fireworks' → o id que o gateway lista."""
    return model_id.split("@", 1)[0]


async def modalidades(*, max_idade_s: float, timeout_s: float = 8.0) -> dict[str, list[str]]:
    """A lista do gateway (cacheada). Vazio quando não deu para ler — nunca levanta."""
    global _cache
    agora = time.monotonic()
    if _cache is not None and agora - _cache[0] < max_idade_s:
        return _cache[1]
    try:
        import httpx

        async with httpx.AsyncClient(timeout=timeout_s) as client:
            resp = await client.get(_URL)
            resp.raise_for_status()
            dados = resp.json().get("data") or []
        lido = {
            str(m.get("id")): list((m.get("architecture") or {}).get("input_modalities") or [])
            for m in dados
            if m.get("id")
        }
    except Exception as exc:  # noqa: BLE001 — sem o gateway, o catálogo fica como está
        logger.warning("[llm-catalog] lista do OpenRouter indisponível: %s", exc)
        return _cache[1] if _cache is not None else {}
    _cache = (agora, lido)
    return lido


def le_imagem(model_id: str, lista: dict[str, list[str]]) -> bool | None:
    """O gateway diz que o modelo lê imagem? ``None`` quando ele não lista o id."""
    entradas = lista.get(_base(model_id))
    if entradas is None:
        return None
    return "image" in entradas


def correcoes(linhas: list[Any], lista: dict[str, list[str]]) -> tuple[list[Any], list[str]]:
    """``(linhas a marcar com visão, avisos)`` — só cego→vê muda."""
    marcar: list[Any] = []
    avisos: list[str] = []
    for linha in linhas:
        real = le_imagem(str(linha.model_id), lista)
        if real is True and not linha.vision:
            marcar.append(linha)
        elif real is False and linha.vision:
            avisos.append(str(linha.model_id))
    return marcar, avisos
