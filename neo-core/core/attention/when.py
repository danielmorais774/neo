"""Faixas de horário e prazos em português → estrutura (presence-attention §6.5).

"não me chama de 22h às 7h", "seg a sex das 12h às 14h", "fim de semana nada no
Discord", "fica quieto até as 15h", "daqui a 20 minutos". O que não parseia
levanta ``WhenError`` com uma dica, para o Neo perguntar de novo: **nunca grava
aproximado** — uma janela errada calaria o Neo na hora errada, em código, sem
ninguém perceber.

Puro (o "agora" vem de quem chama). A normalização e os números por extenso são
os do parser da agenda (``core/scheduler/nlp.py``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from core.scheduler.nlp import _NUM_PT, _norm

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_DAY_PT = {"mon": "seg", "tue": "ter", "wed": "qua", "thu": "qui", "fri": "sex", "sat": "sáb", "sun": "dom"}

#: Nome (sem acento) → índice em ``DAYS``. Abreviações valem.
_DAY_NAMES = {
    "segunda": 0, "segunda-feira": 0, "seg": 0,
    "terca": 1, "terca-feira": 1, "ter": 1,
    "quarta": 2, "quarta-feira": 2, "qua": 2,
    "quinta": 3, "quinta-feira": 3, "qui": 3,
    "sexta": 4, "sexta-feira": 4, "sex": 4,
    "sabado": 5, "sab": 5,
    "domingo": 6, "dom": 6,
}
_DAY_RE = "|".join(sorted((re.escape(k) for k in _DAY_NAMES), key=len, reverse=True))

SCOPES = ("all", "voice", "external")


class WhenError(ValueError):
    """A frase não foi entendida (a mensagem já diz como reescrever)."""


@dataclass(frozen=True)
class Window:
    id: str
    days: tuple[str, ...]
    start: str  # "HH:MM"
    end: str    # "HH:MM"; "24:00" = até o fim do dia
    scope: str = "all"
    label: str = ""
    source: str = "chat"

    def as_dict(self) -> dict:
        return {"id": self.id, "days": list(self.days), "start": self.start, "end": self.end,
                "scope": self.scope, "label": self.label, "source": self.source}

    @classmethod
    def from_dict(cls, d: dict) -> "Window":
        return cls(id=str(d["id"]), days=tuple(d["days"]), start=d["start"], end=d["end"],
                   scope=d.get("scope", "all"), label=d.get("label", ""), source=d.get("source", "chat"))


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _fmt(h: int, m: int) -> str:
    return f"{h:02d}:{m:02d}"


# ── dias ─────────────────────────────────────────────────────────────────────


def _parse_days(t: str) -> tuple[tuple[str, ...], bool]:
    """(dias, se a frase falou de dia). Sem dia nenhum = todos."""
    if re.search(r"\b(todo dia|todos os dias|diariamente|sempre)\b", t):
        return DAYS, True
    if re.search(r"\b(dias? ute?is|dia util)\b", t):
        return DAYS[:5], True
    if re.search(r"\b(fim de semana|fins de semana|finais de semana|final de semana)\b", t):
        return DAYS[5:], True
    rng = re.search(rf"\b({_DAY_RE})s?\s+(?:a|ate)\s+({_DAY_RE})s?\b", t)
    if rng:
        a, b = _DAY_NAMES[rng.group(1)], _DAY_NAMES[rng.group(2)]
        idx = [(a + i) % 7 for i in range(((b - a) % 7) + 1)]
        return tuple(DAYS[i] for i in sorted(idx)), True
    found = sorted({_DAY_NAMES[m] for m in re.findall(rf"\b({_DAY_RE})s?\b", t)})
    if found:
        return tuple(DAYS[i] for i in found), True
    return DAYS, False


# ── horas ────────────────────────────────────────────────────────────────────

_TIME_RE = re.compile(
    r"(?<![\d:])(\d{1,2})(?:\s*(?:h|hs|:)\s*(\d{2})?|\s*horas?)?"
    r"(?:\s+(da manha|da tarde|da noite|da madrugada))?"
)


def _times(t: str) -> list[tuple[int, int]]:
    t = re.sub(r"\bmeia[ -]noite\b", "0h", t)
    t = re.sub(r"\bmeio[ -]dia\b", "12h", t)
    out = []
    for m in _TIME_RE.finditer(t):
        h, mi = int(m.group(1)), int(m.group(2) or 0)
        if m.group(3) in ("da tarde", "da noite") and h < 12:
            h += 12
        if h > 24 or mi > 59 or (h == 24 and mi):
            raise WhenError(f"'{m.group(0).strip()}' não é uma hora válida.")
        out.append((h, mi))
    return out


def parse_window(text: str) -> dict:
    """Frase → ``{"days", "start", "end"}``. Levanta ``WhenError``."""
    t = _norm(text)
    days, said_day = _parse_days(t)
    times = _times(t)
    if not times:
        if not said_day:
            raise WhenError(
                "Não achei o horário. Diga a faixa, por exemplo: 'de 22h às 7h' ou "
                "'seg a sex das 12h às 14h'."
            )
        start, end = "00:00", "24:00"
    elif len(times) == 1:
        raise WhenError("Preciso do início e do fim, por exemplo: 'das 12h às 14h'.")
    else:
        (h1, m1), (h2, m2) = times[0], times[1]
        start, end = _fmt(h1 % 24, m1), _fmt(h2, m2) if (h2, m2) != (0, 0) else "24:00"
        if _minutes(start) == _minutes(end) % 1440 and not (start == "00:00" and end == "24:00"):
            raise WhenError("A faixa começa e termina na mesma hora: ficaria vazia.")
    return {"days": list(days), "start": start, "end": end}


def describe_days(days: tuple[str, ...] | list[str]) -> str:
    days = tuple(days)
    if days == DAYS:
        return "todo dia"
    if days == DAYS[:5]:
        return "seg a sex"
    if days == DAYS[5:]:
        return "fim de semana"
    return ", ".join(_DAY_PT[d] for d in days)


def describe_window(w: Window | dict) -> str:
    w = Window.from_dict(w) if isinstance(w, dict) else w
    hours = "o dia inteiro" if (w.start, w.end) == ("00:00", "24:00") else f"{w.start}–{w.end}"
    return f"{describe_days(w.days)}, {hours}"


def is_always(days, start: str, end: str) -> bool:
    """Janela que cobre a semana inteira (calaria o Neo para sempre)."""
    return tuple(days) == DAYS and (start, end) == ("00:00", "24:00")


# ── estar dentro, e quando acaba ─────────────────────────────────────────────


def in_window(w: Window, now_local: datetime) -> bool:
    lo, hi = _minutes(w.start), _minutes(w.end)
    t = now_local.hour * 60 + now_local.minute
    today = DAYS[now_local.weekday()]
    yesterday = DAYS[(now_local.weekday() - 1) % 7]
    if lo < hi:
        return today in w.days and lo <= t < hi
    # Atravessa a meia-noite: a noite pertence ao dia em que começou.
    return (today in w.days and t >= lo) or (yesterday in w.days and t < hi)


def window_end(w: Window, now_local: datetime) -> datetime | None:
    """Quando a ocorrência em curso acaba (``None`` se não está dentro)."""
    if not in_window(w, now_local):
        return None
    lo, hi = _minutes(w.start), _minutes(w.end)
    t = now_local.hour * 60 + now_local.minute
    base = now_local.replace(second=0, microsecond=0)
    if lo < hi:
        return base + timedelta(minutes=hi - t)
    return base + timedelta(minutes=(hi - t) if t < hi else (1440 - t + hi))


# ── prazo ("até as 15h", "daqui a 20 minutos") ──────────────────────────────


def _amount(raw: str) -> int | None:
    if raw.isdigit():
        return int(raw)
    return _NUM_PT.get(raw)


def parse_until(text: str, now_local: datetime, *, morning_h: int = 5) -> datetime:
    """Frase de prazo → instante (no fuso de ``now_local``). Levanta ``WhenError``."""
    t = _norm(text)
    rel = re.search(r"\b(?:daqui a|por|durante|nos proximos|nas proximas)\s+(\d+|\w+)\s+(minutos?|mins?|horas?)\b", t)
    if rel:
        n = _amount(rel.group(1))
        if n is None:
            raise WhenError(f"Não entendi '{rel.group(1)}' como quantidade.")
        unit = rel.group(2)
        if rel.group(1) == "meia" and unit.startswith("hora"):
            return now_local + timedelta(minutes=30)
        delta = timedelta(hours=n) if unit.startswith("hora") else timedelta(minutes=n)
        return now_local + delta
    if re.search(r"\b(?:por|durante) (?:uma )?hora\b", t):
        return now_local + timedelta(hours=1)
    if re.search(r"\b(?:por|durante) meia hora\b", t):
        return now_local + timedelta(minutes=30)
    if "ate" in t.split() or t.startswith("ate "):
        tomorrow = "amanha" in t
        times = _times(t)
        if times:
            h, m = times[0]
            target = now_local.replace(hour=h % 24, minute=m, second=0, microsecond=0)
            if h == 24:
                target += timedelta(days=1)
            if tomorrow:
                target = target + timedelta(days=1) if target.date() == now_local.date() else target
            elif target <= now_local:
                target += timedelta(days=1)
            return target
        if tomorrow:
            return (now_local + timedelta(days=1)).replace(hour=morning_h, minute=0, second=0, microsecond=0)
    raise WhenError(
        "Não entendi até quando. Diga, por exemplo: 'até as 15h', 'daqui a 20 minutos' "
        "ou 'por 2 horas'."
    )
