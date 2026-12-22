"""Rotina observada: as saídas que se repetem (presence-attention §20.7, V4). Puro.

Duas partes, as duas sem banco e sem relógio do sistema:

1. **Rollup.** As faixas da máquina de estados (``state.segments``, uma lista por
   aparelho) viram ``Absence``: os trechos em que NENHUM aparelho mostra a
   pessoa presente e pelo menos um diz que ela saiu. Uma volta curta no meio
   (desbloqueou 2 min para ver algo) não parte a saída em duas
   (``merge_gap_min``). Saída ainda em curso não entra: o fim não é sabido.
   ``known_minutes`` diz quanto de cada dia teve estado conhecido: um dia sem o
   Mac ligado não conta contra o padrão.

2. **Detector.** Para cada classe de dia (todos os dias, dias de semana, cada
   dia da semana), agrupa as saídas que começam perto umas das outras
   (``cluster_min``) e vira candidato o grupo que aparece em ``min_occurrences``
   dias **e** em ``min_ratio`` dos dias observados da classe. A janela vai da
   mediana dos inícios à mediana dos fins. Saída que atravessa o começo do dia
   seguinte (``day_starts_h``) é ``sleep``.

"Dia" aqui é o dia lógico: das ``day_starts_h`` de um dia às do seguinte. A
saída da 0h30 é da noite anterior, não do dia novo.

O detector não pergunta nada: em sombra, a tela Presença mostra os candidatos.
Quem decide perguntar (e quando) é o porteiro, e só depois de dados bastantes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from statistics import median
from typing import Any, Iterable

from core.attention.when import DAYS
from core.presence import state as st

AWAY_KIND = "away"
SLEEP_KIND = "sleep"

CANDIDATE = "candidate"
FORMING = "forming"
COVERED = "covered"
DISMISSED = "dismissed"

#: Classe → (rótulo, dias da semana). A ordem vai da mais larga para a mais estreita.
CLASSES: dict[str, tuple[str, tuple[str, ...]]] = {
    "daily": ("todos os dias", DAYS),
    "weekdays": ("dias de semana", DAYS[:5]),
    "mon": ("segundas", ("mon",)),
    "tue": ("terças", ("tue",)),
    "wed": ("quartas", ("wed",)),
    "thu": ("quintas", ("thu",)),
    "fri": ("sextas", ("fri",)),
    "sat": ("sábados", ("sat",)),
    "sun": ("domingos", ("sun",)),
}
_BREADTH = {c: len(days) for c, (_, days) in CLASSES.items()}
_RANK = {CANDIDATE: 3, COVERED: 2, DISMISSED: 2, FORMING: 1}


@dataclass(frozen=True)
class Absence:
    start: datetime
    end: datetime
    #: O que abriu a saída (``locked``, ``idle``, ``system_sleep``…).
    reason: str

    @property
    def minutes(self) -> float:
        return (self.end - self.start).total_seconds() / 60


@dataclass(frozen=True)
class Settings:
    cluster_min: float = 30.0
    min_occurrences: int = 6
    min_ratio: float = 0.6
    lookback_weeks: int = 4
    #: Dia com menos minutos de estado conhecido que isto não conta como observado.
    day_min_known_min: float = 120.0
    #: Grupo com menos dias que isto nem aparece (nem como "formando").
    forming_min: int = 2

    @classmethod
    def from_ajustes(cls) -> "Settings":
        from shared.ajustes import ajustes

        a = ajustes().activity
        return cls(cluster_min=a.cluster_min, min_occurrences=a.min_occurrences, min_ratio=a.min_ratio,
                   lookback_weeks=a.lookback_weeks, day_min_known_min=a.day_min_known_min)


# ── dia lógico ───────────────────────────────────────────────────────────


def logical_day(ts: datetime, tz: Any, day_starts_h: int) -> date:
    """O dia a que o instante pertence: a 0h30 de quarta ainda é terça."""
    return (ts.astimezone(tz) - timedelta(hours=day_starts_h)).date()


def day_start(d: date, tz: Any, day_starts_h: int) -> datetime:
    return datetime(d.year, d.month, d.day, day_starts_h, tzinfo=tz)


def minute_of(ts: datetime, d: date, tz: Any) -> float:
    """Minutos desde a 0h (local) do dia lógico ``d``: a 1h da madrugada seguinte é 1500."""
    local = ts.astimezone(tz)
    base = datetime(d.year, d.month, d.day, tzinfo=tz)
    return (local.replace(tzinfo=None) - base.replace(tzinfo=None)).total_seconds() / 60


def hhmm(minute: float) -> str:
    m = int(round(minute)) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


# ── rollup: faixas → saídas ──────────────────────────────────────────────


def _combined_runs(devices: list[list[dict[str, Any]]]) -> list[tuple[datetime, datetime, str, str]]:
    """``(início, fim, estado, motivo)`` do estado combinado dos aparelhos (§4.2: vale o mais presente)."""
    cuts = sorted({s[k] for segs in devices for s in segs for k in ("start", "end")})
    if len(cuts) < 2:
        return []
    out: list[tuple[datetime, datetime, str, str]] = []
    pos = [0] * len(devices)
    for a, b in zip(cuts, cuts[1:]):
        states: list[str] = []
        reason = ""
        for i, segs in enumerate(devices):
            while pos[i] < len(segs) and segs[pos[i]]["end"] <= a:
                pos[i] += 1
            seg = segs[pos[i]] if pos[i] < len(segs) and segs[pos[i]]["start"] <= a else None
            states.append(seg["state"] if seg else st.UNKNOWN)
            if seg and seg["state"] == st.AWAY and not reason:
                reason = seg.get("reason") or ""
        state = st.combine(states)
        if out and out[-1][2] == state and out[-1][1] == a:
            out[-1] = (out[-1][0], b, state, out[-1][3])
        else:
            out.append((a, b, state, reason))
    return out


def absences(devices: list[list[dict[str, Any]]], *, until: datetime, min_min: float,
             merge_gap_min: float) -> list[Absence]:
    """As saídas ≥ ``min_min`` que já acabaram antes de ``until``.

    Duas saídas separadas por menos de ``merge_gap_min`` (presente ou sem sinal)
    viram uma. A saída que vai até ``until`` está em curso e fica de fora.
    """
    runs = _combined_runs(devices)
    spans: list[list[Any]] = []
    for a, b, state, reason in runs:
        if state != st.AWAY:
            continue
        if spans and (a - spans[-1][1]).total_seconds() < merge_gap_min * 60:
            spans[-1][1] = b
        else:
            spans.append([a, b, reason])
    out = []
    for a, b, reason in spans:
        if b >= until:
            continue  # em curso
        if (b - a).total_seconds() >= min_min * 60:
            out.append(Absence(start=a, end=b, reason=reason))
    return out


def known_minutes(devices: list[list[dict[str, Any]]], *, tz: Any, day_starts_h: int) -> dict[date, dict[str, float]]:
    """Por dia lógico: minutos com estado conhecido e minutos fora (``{"known", "away"}``)."""
    out: dict[date, dict[str, float]] = {}
    for a, b, state, _ in _combined_runs(devices):
        if state == st.UNKNOWN:
            continue
        cursor = a
        while cursor < b:
            d = logical_day(cursor, tz, day_starts_h)
            nxt = min(b, day_start(d + timedelta(days=1), tz, day_starts_h))
            mins = (nxt - cursor).total_seconds() / 60
            row = out.setdefault(d, {"known": 0.0, "away": 0.0})
            row["known"] += mins
            if state == st.AWAY:
                row["away"] += mins
            cursor = nxt
    return out


# ── detector ─────────────────────────────────────────────────────────────


@dataclass
class Pattern:
    id: str
    day_class: str
    label: str
    kind: str
    start_min: float
    end_min: float
    occurrences: int
    class_days: int
    status: str
    days: list[date] = field(default_factory=list)
    covered_by: str = ""

    @property
    def ratio(self) -> float:
        return self.occurrences / self.class_days if self.class_days else 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "day_class": self.day_class, "label": self.label, "kind": self.kind,
            "start": hhmm(self.start_min), "end": hhmm(self.end_min),
            "minutes": round(self.end_min - self.start_min),
            "occurrences": self.occurrences, "class_days": self.class_days, "ratio": round(self.ratio, 2),
            "status": self.status, "covered_by": self.covered_by or None,
            "days": [d.isoformat() for d in self.days],
        }


def pattern_id(day_class: str, kind: str, start_min: float) -> str:
    """Estável o bastante para uma recusa valer: início arredondado à meia hora."""
    m = int(round(start_min / 30) * 30)
    return f"{day_class}:{kind}:{m // 60:02d}{m % 60:02d}"


def _dismissed(pid: str, dismissed: Iterable[str], cluster_min: float) -> bool:
    cls, kind, _ = pid.split(":")
    mine = int(pid[-4:-2]) * 60 + int(pid[-2:])
    for other in dismissed:
        try:
            c, k, t = other.split(":")
            theirs = int(t[:2]) * 60 + int(t[2:])
        except ValueError:
            continue
        # Vale para as classes que se contêm: recusar "dias de semana ao meio-dia"
        # não pode deixar o mesmo padrão voltar como "todos os dias".
        if c in CLASSES and _related(c, cls) and k == kind and abs(theirs - mine) <= cluster_min:
            return True
    return False


def _related(a: str, b: str) -> bool:
    """Uma classe contém a outra (todos os dias ⊃ dias de semana ⊃ segunda)."""
    da, db_ = set(CLASSES[a][1]), set(CLASSES[b][1])
    return da <= db_ or db_ <= da


def _overlap(p: Pattern, q: Pattern) -> bool:
    return min(p.end_min, q.end_min) > max(p.start_min, q.start_min)


def detect(items: list[Absence], observed_days: Iterable[date], *, today: date, tz: Any, day_starts_h: int,
           settings: Settings, windows_by_day: dict[date, list[Any]] | None = None,
           dismissed: Iterable[str] = ()) -> list[Pattern]:
    """Os padrões de saída das últimas ``lookback_weeks`` semanas (dias completos, antes de ``today``).

    Devolve candidatos, cobertos por rotina, recusados e os que estão se formando
    (≥ ``forming_min`` dias), sem repetição entre classes: o de classe mais larga
    ganha quando os dois dizem a mesma coisa.
    """
    since = today - timedelta(weeks=settings.lookback_weeks)
    days = sorted(d for d in set(observed_days) if since <= d < today)
    if not days:
        return []
    dismissed = tuple(dismissed)
    windows_by_day = windows_by_day or {}
    next_day_min = 1440 + day_starts_h * 60

    day_set = set(days)
    by_day: dict[date, list[tuple[float, float, Absence]]] = {}
    for ab in items:
        d = logical_day(ab.start, tz, day_starts_h)
        if d in day_set:
            by_day.setdefault(d, []).append((minute_of(ab.start, d, tz), minute_of(ab.end, d, tz), ab))

    found: list[Pattern] = []
    for cls, (label, codes) in CLASSES.items():
        cls_days = [d for d in days if DAYS[d.weekday()] in codes]
        if not cls_days:
            continue
        points = sorted((s, e, d) for d in cls_days for s, e, _ in by_day.get(d, []))
        groups: list[list[tuple[float, float, date]]] = []
        for p in points:
            if groups and p[0] - groups[-1][-1][0] <= settings.cluster_min:
                groups[-1].append(p)
            else:
                groups.append([p])
        for g in groups:
            per_day: dict[date, tuple[float, float]] = {}
            for s, e, d in g:  # um por dia: o mais longo
                if d not in per_day or e - s > per_day[d][1] - per_day[d][0]:
                    per_day[d] = (s, e)
            if len(per_day) < settings.forming_min:
                continue
            starts = [v[0] for v in per_day.values()]
            ends = [v[1] for v in per_day.values()]
            s_med, e_med = median(starts), median(ends)
            crosses = sum(1 for s, e in per_day.values() if s < next_day_min < e)
            kind = SLEEP_KIND if crosses * 2 > len(per_day) else AWAY_KIND
            pid = pattern_id(cls, kind, s_med)
            ok = len(per_day) >= settings.min_occurrences and len(per_day) / len(cls_days) >= settings.min_ratio
            pat = Pattern(id=pid, day_class=cls, label=label, kind=kind, start_min=s_med, end_min=e_med,
                          occurrences=len(per_day), class_days=len(cls_days),
                          status=CANDIDATE if ok else FORMING, days=sorted(per_day))
            cover = _covering(pat, cls_days, windows_by_day, tz)
            if cover:
                pat.status, pat.covered_by = COVERED, cover
            elif _dismissed(pid, dismissed, settings.cluster_min):
                pat.status = DISMISSED
            found.append(pat)

    # Sem repetição entre classes que se contêm. Fica o mais forte; empatado, o de
    # maior fração; depois o que tem mais dias de prova; e, com a MESMA prova
    # (o fim de semana não foi observado), o de classe mais estreita: sem ver o
    # sábado, "dias de semana" é o que os dados dizem, não "todos os dias".
    found.sort(key=lambda p: (-_RANK[p.status], -round(p.ratio, 2), -p.class_days,
                              _BREADTH[p.day_class], p.start_min))
    kept: list[Pattern] = []
    for p in found:
        if any(_related(p.day_class, k.day_class) and _overlap(p, k) for k in kept):
            continue
        kept.append(p)
    return sorted(kept, key=lambda p: (-_RANK[p.status], p.start_min))


def _covering(p: Pattern, cls_days: list[date], windows_by_day: dict[date, list[Any]], tz: Any) -> str:
    """O nome da rotina com hora que já cobre a janela em algum dia da classe ("" se nenhuma)."""
    for d in cls_days:
        base = datetime(d.year, d.month, d.day, tzinfo=tz)
        a, b = base + timedelta(minutes=p.start_min), base + timedelta(minutes=p.end_min)
        for w in windows_by_day.get(d, []):
            if min(b, w.end) > max(a, w.start):
                return w.activity
    return ""
