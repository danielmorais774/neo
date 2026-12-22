"""A porta: este pedido vai para uma sessão filha? (docs/bots-sessao-filha-plan.md §5.1)

Decisão em código, sem LLM: o classificador dá a afordância (`intent`, `onde`) e
o texto dá a âncora (um artefato, ou um verbo de produção numa mensagem que não
é curta). Medido na S0 (28/11, 630 interações): precisão 78%, cobertura 37%. O
que a porta deixa passar roda no pai como hoje: perder é não ganhar, não quebrar.

`tipo_tarefa` NÃO entra: na S0 o classificador chamou "baixa o vídeo do YouTube
… e me manda aqui" de ``simples``.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Iterable

#: Intents do cérebro (o `DIRECT_RESPONSE` é alias do `cognitive`) e do servidor.
_INTENTS = frozenset({"cognitive", "direct_response", "server_tool"})
#: Tools que agem fora ou marcam horário: o pedido fica no pai, que tem o usuário na frente.
_TOOL_DO_PAI = re.compile(r"^(schedule_|email_send|run_command|browser|device_control|claude_)")

PICK_FORCE = "force"
PICK_NEVER = "never"


@dataclass(frozen=True)
class Gate:
    delegate: bool
    why: str
    kit: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"delegate": self.delegate, "why": self.why, "kit": self.kit}


def normalize(texto: str) -> str:
    """Minúsculas, sem acento: a forma em que o léxico do `neo.toml` está escrito."""
    sem = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in sem if not unicodedata.combining(c)).lower()


def _palavras(texto: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", normalize(texto))


def anchor(texto: str, *, artifact_terms: Iterable[str], produce_verbs: Iterable[str],
           min_words_for_verb: int) -> str | None:
    """A âncora do pedido (`"artefato:pdf"`, `"verbo:monta"`) ou ``None``."""
    palavras = _palavras(texto)
    conjunto = set(palavras)
    for termo in artifact_terms:
        if normalize(termo) in conjunto:
            return f"artefato:{termo}"
    if len(palavras) >= max(1, int(min_words_for_verb)):
        for verbo in produce_verbs:
            if normalize(verbo) in conjunto:
                return f"verbo:{verbo}"
    return None


def should_delegate(
    *,
    intent: str | None,
    onde: str | None,
    tool_name: str | None,
    skill_hint: str | None,
    text: str,
    pick: str | None,
    cfg: Any,
) -> Gate:
    """`cfg` é a seção `[delegation]` dos ajustes (`ajustes().delegation`)."""
    kit = "document" if "document" in (cfg.kits or {}) else next(iter(cfg.kits or {}), None)
    if pick == PICK_NEVER:
        return Gate(False, "você pediu para fazer aqui")
    if pick == PICK_FORCE:
        return Gate(kit is not None, "você pediu à parte" if kit else "sem kit configurado", kit)
    intent = str(intent or "").lower()
    if intent not in _INTENTS:
        return Gate(False, f"intent {intent or '?'}")
    if (skill_hint or "") == "music":
        return Gate(False, "música")
    if tool_name and _TOOL_DO_PAI.match(str(tool_name)):
        return Gate(False, f"tool do pai ({tool_name})")
    if onde != "sandbox":
        return Gate(False, f"onde={onde}")
    a = anchor(text, artifact_terms=cfg.artifact_terms, produce_verbs=cfg.produce_verbs,
               min_words_for_verb=cfg.min_words_for_verb)
    if a is None:
        return Gate(False, "sem âncora")
    if kit is None:
        return Gate(False, "sem kit configurado")
    return Gate(True, a, kit)
