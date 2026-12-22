"""A retomada do trabalho na volta longa: quais sessões de agente o contato cita (presence-attention §20.5, V3).

Quem compara a foto da saída com o agora é o Mac (``trabalho.retomada`` no
desktop): cada sessão volta com ``change`` = ``finished`` (rodava na saída e
parou), ``running`` (ainda roda) ou ``last_driven`` (onde a pessoa tinha parado).
Aqui o código escolhe o que entra no contato. Puro, sem modelo.

Só título, pasta, fonte e minutos chegam aqui; nada fica gravado (o texto do
contato é o único lugar onde o título aparece, e ele já é conversa).
"""

from __future__ import annotations

from typing import Any

#: Ordem de importância: terminou > ainda roda > onde parou.
PRIORITY = {"finished": 0, "running": 1, "last_driven": 2}
SOURCES = {"claude_code": "Claude Code", "antigravity": "Antigravity"}


def pick(sessions: list[dict[str, Any]] | None, *, max_n: int) -> list[dict[str, Any]]:
    """As sessões do contato: mais importantes primeiro, mais recentes no empate, no máximo ``max_n``."""
    if max_n <= 0:
        return []
    valid = [
        s for s in (sessions or [])
        if isinstance(s, dict) and s.get("change") in PRIORITY and str(s.get("titulo") or "").strip()
    ]
    valid.sort(key=lambda s: (PRIORITY[s["change"]], int(s.get("minutos") or 0)))
    out = []
    for s in valid[:max_n]:
        out.append({
            "source": SOURCES.get(str(s.get("fonte")), str(s.get("fonte") or "")),
            "title": " ".join(str(s["titulo"]).split())[:80],
            "project": str(s.get("projeto") or ""),
            "change": s["change"],
            "minutes": int(s.get("minutos") or 0),
        })
    return out


def note(work: list[dict[str, Any]]) -> str:
    """Para o ``decision_reason``: só a contagem, nunca o título."""
    counts: dict[str, int] = {}
    for w in work:
        counts[w["change"]] = counts.get(w["change"], 0) + 1
    return "work=" + ",".join(f"{k}:{v}" for k, v in sorted(counts.items()))
