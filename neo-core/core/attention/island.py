"""A saudação curta na ilha da notch (docs/presence-attention-plan.md §22). Puro.

O contato que é só conversa (bom dia, volta longa, volta de uma rotina), sem item
guardado no texto, sai na ilha: ela cresce, mostra um ícone, o texto e um ×, fica
o tempo de ler e fecha. Quem desenha é o ``NeoNotchHost.swift``; daqui sai só a
decisão e os números (``payload.attention_island``). O resto continua no popup:
item guardado (tem link e botão), texto longo, modo ``voice`` (abre o Live).

Se a ilha não puder mostrar (Live aberto além do prazo, sem processo da ilha), o
desktop mostra o popup no lugar: a saudação nunca some por causa da ilha.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from core.attention import gatekeeper as gk

#: Nome do ícone por tipo de contato; o Swift traduz para o símbolo.
ICON_MORNING = "morning"
ICON_RETURN = "return"
ICON_ROUTINE = "routine"


def hold_s(text: str, cfg: Any) -> float:
    """Segundos na tela: base + tempo de leitura, entre o mínimo e o máximo."""
    raw = cfg.hold_base_s + len(text) * cfg.hold_ms_per_char / 1000.0
    return round(min(cfg.hold_max_s, max(cfg.hold_min_s, raw)), 1)


def icon(trigger: str, items: list[dict[str, Any]]) -> str:
    if any(i.get("source") == "routine" for i in items):
        return ICON_ROUTINE
    if trigger == gk.FIRST_OF_DAY:
        return ICON_MORNING
    return ICON_RETURN


#: Botão do cabeçalho da ilha: tocar as notícias do dia (a ação "Ouvir resumo" do popup).
ACTION_NEWS = "news"


def title(trigger: str, items: list[dict[str, Any]], now_local: datetime) -> str:
    """O nome no cabeçalho, ao lado do ícone: a rotina pelo nome que ELA deu, a
    saudação pela hora no bom dia, "De volta" na volta, "Neo" no resto."""
    for i in items:
        if i.get("source") == "routine":
            name = str((i.get("ref_json") or {}).get("activity") or i.get("title") or "").strip()
            if name:
                return (name[:1].upper() + name[1:])[:24]
    if trigger == gk.FIRST_OF_DAY:
        from core.attention.composer import _salute_word

        return _salute_word(now_local)
    if trigger in (gk.LONG_RETURN, gk.ARRIVAL):
        return "De volta"
    return "Neo"


def fit(text: str, *, trigger: str, items: list[dict[str, Any]], items_in_text: bool,
        mode: str, cfg: Any, now_local: datetime, news: bool = False) -> dict[str, Any] | None:
    """O ``attention_island`` do contato, ou ``None`` quando ele vai para o popup.

    ``items`` são os itens do contato (para o ícone e o nome); ``items_in_text`` diz
    se o texto cita algum item guardado (aí ele precisa do popup, com link e
    botões). ``news``: o bom dia ofereceu as notícias; a ilha ganha o "Ouvir".
    """
    text = (text or "").strip()
    if not cfg.enabled or not text or mode != "text" or items_in_text:
        return None
    if len(text) > cfg.max_chars or "\n" in text:
        return None
    out = {
        "text": text,
        "hold_s": hold_s(text, cfg),
        "icon": icon(trigger, items),
        "title": title(trigger, items, now_local),
        "busy_wait_s": cfg.busy_wait_s,
    }
    if news and trigger == gk.FIRST_OF_DAY:
        out["action"] = ACTION_NEWS
    return out
