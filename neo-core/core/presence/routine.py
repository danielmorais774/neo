"""Rotina: o PKS diz o que a pessoa faz, a presença diz quando ela voltou (presence-attention §7.2, §20). Puro.

A rotina ganha hora no campo ``schedule`` (json) da entidade ``routine`` do PKS:

    {"activity": "aula de inglês", "phrase": "a aula de inglês", "days": ["mon", "wed"],
     "start": "19:00", "end": "20:30", "kind": "out", "place": ""}

- ``kind``: ``out`` (sai do Mac: almoço, aula, buscar alguém), ``focus`` (está no
  Mac e não quer ser interrompido: vira ocupado) ou ``sleep`` (vira janela de
  exclusão ``all``).
- ``phrase``: a atividade COM artigo, como se diz numa frase ("o almoço", "a
  aula"). Quem preenche é o cérebro ao chamar a ``routine_set``; o código nunca
  adivinha gênero (§20.4). Vazia, o template não cita a rotina pelo nome.
- O ``detail`` do dia vem do que o PKS liga à rotina NAQUELE dia da semana
  (relação ``has_member`` com ``weekday`` e ``label``), de qualquer tipo.

Quem decide de qual rotina a pessoa voltou é o código (``returned_from``). O
modelo recebe o fato pronto. Nada aqui supõe uma atividade específica.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from core.attention.when import DAYS

KINDS = ("out", "focus", "sleep")
_WEEKDAY = {"monday": "mon", "tuesday": "tue", "wednesday": "wed", "thursday": "thu", "friday": "fri",
            "saturday": "sat", "sunday": "sun",
            "segunda": "mon", "segunda-feira": "mon", "terca": "tue", "terça": "tue", "terca-feira": "tue",
            "terça-feira": "tue", "quarta": "wed", "quarta-feira": "wed", "quinta": "thu",
            "quinta-feira": "thu", "sexta": "fri", "sexta-feira": "fri", "sabado": "sat", "sábado": "sat",
            "domingo": "sun"}


@dataclass(frozen=True)
class Schedule:
    activity: str
    days: tuple[str, ...]
    start: str  # "HH:MM"
    end: str    # "HH:MM" ("24:00" = fim do dia); menor que start = vira a meia-noite
    kind: str = "out"
    place: str = ""
    #: A atividade com artigo ("o almoço"); vazia = o template não a nomeia.
    phrase: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"activity": self.activity, "days": list(self.days), "start": self.start, "end": self.end,
                "kind": self.kind, "place": self.place, "phrase": self.phrase}

    @classmethod
    def from_value(cls, raw: Any, *, fallback_activity: str = "") -> "Schedule | None":
        if not isinstance(raw, dict):
            return None
        try:
            days = tuple(d for d in raw["days"] if d in DAYS)
            start, end = str(raw["start"]), str(raw["end"])
            _minutes(start), _minutes(end)
        except (KeyError, TypeError, ValueError):
            return None
        kind = raw.get("kind") if raw.get("kind") in KINDS else "out"
        if not days:
            return None
        return cls(activity=str(raw.get("activity") or fallback_activity or "rotina"), days=days,
                   start=start, end=end, kind=kind, place=str(raw.get("place") or ""),
                   phrase=str(raw.get("phrase") or ""))


@dataclass(frozen=True)
class Member:
    """Algo ligado à rotina num dia da semana (o assunto da aula de segunda)."""

    weekday: str  # "mon" …
    label: str


@dataclass(frozen=True)
class Routine:
    entity_id: str
    name: str
    schedule: Schedule
    members: tuple[Member, ...] = ()


@dataclass(frozen=True)
class Window:
    entity_id: str
    activity: str
    start: datetime
    end: datetime
    kind: str
    place: str = ""
    detail: str = ""
    phrase: str = ""

    def as_fact(self) -> dict[str, Any]:
        end = f"{self.end:%H:%M}"
        return {"activity": self.activity, "phrase": self.phrase or None, "start": f"{self.start:%H:%M}",
                "end": "24:00" if end == "00:00" else end,
                "detail": self.detail or None, "kind": self.kind, "place": self.place or None}


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    h_i, m_i = int(h), int(m)
    if not (0 <= h_i <= 24 and 0 <= m_i < 60) or (h_i == 24 and m_i):
        raise ValueError(hhmm)
    return h_i * 60 + m_i


def weekday_code(raw: Any) -> str | None:
    t = str(raw or "").strip().lower()
    if t in DAYS:
        return t
    return _WEEKDAY.get(t)


def windows_for_day(routines: list[Routine], day: date, tz: Any) -> list[Window]:
    """As ocorrências que COMEÇAM neste dia (a de ``sleep`` 23h–7h termina no seguinte)."""
    code = DAYS[day.weekday()]
    out: list[Window] = []
    for r in routines:
        s = r.schedule
        if code not in s.days:
            continue
        lo, hi = _minutes(s.start), _minutes(s.end)
        base = datetime(day.year, day.month, day.day, tzinfo=tz)
        start = base + timedelta(minutes=lo)
        end = base + timedelta(minutes=hi if hi > lo else hi + 1440)
        todays = [m for m in r.members if m.weekday == code]
        detail = " + ".join(dict.fromkeys(m.label for m in todays if m.label))
        out.append(Window(entity_id=r.entity_id, activity=s.activity, start=start, end=end, kind=s.kind,
                          place=s.place, detail=detail, phrase=s.phrase))
    return sorted(out, key=lambda w: w.start)


def windows_around(routines: list[Routine], moment: datetime, tz: Any) -> list[Window]:
    """As de ontem e de hoje (a noite de ontem pode estar em curso agora)."""
    local = moment.astimezone(tz).date()
    return windows_for_day(routines, local - timedelta(days=1), tz) + windows_for_day(routines, local, tz)


def active(windows: list[Window], now: datetime, kind: str) -> Window | None:
    return next((w for w in windows if w.kind == kind and w.start <= now < w.end), None)


def returned_from(away_start: datetime, away_end: datetime, windows: list[Window], *,
                  slack_min: float, min_cover: float) -> Window | None:
    """A rotina ``out`` de que ele está voltando, ou ``None``.

    Casa se a ausência cobre ≥ ``min_cover`` da janela E a volta cai a até
    ``slack_min`` do fim dela (voltar 40 min antes ou depois ainda é "da rotina").
    """
    best: tuple[float, Window] | None = None
    for w in windows:
        if w.kind != "out":
            continue
        span = (w.end - w.start).total_seconds()
        overlap = (min(away_end, w.end) - max(away_start, w.start)).total_seconds()
        if span <= 0 or overlap <= 0 or overlap / span < min_cover:
            continue
        if abs((away_end - w.end).total_seconds()) > slack_min * 60:
            continue
        score = overlap / span
        if best is None or score > best[0]:
            best = (score, w)
    return best[1] if best else None
