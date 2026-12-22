"""Uso de apps: o que a pessoa fazia no Mac, pelo tempo em cada app (presence-attention §20.8, V2). Puro.

O Mac (``PresenceMonitor`` no Swift) soma, por app em frente, os segundos de uso
de verdade (desbloqueado E com input recente, ou ocupado: vídeo em tela cheia,
reunião) e manda um ``app_usage`` a cada ``usage_flush_s`` e em toda saída. Cada
envio vira um balde (``Bucket``): início, fim e segundos por app.

Daqui sai só fato calculado, sem modelo:

- ``block_before``: o bloco de uso contínuo que terminou na saída ("1h10 no
  Figma antes de sair") — o lembrete da volta longa;
- ``day_totals``: minutos por categoria e por app num dia ("ontem: 5h de
  código") — a linha de ontem do bom dia e a tool ``activity_summary``.

O catálogo (``[activity.categories]`` no neo.toml) só dá nome à categoria. App
fora dele conta pelo próprio nome, como ``other``: o Neo cita o app de maior
tempo, seja qual for. Nunca título de janela nem URL: só o bundle id e o nome do
app.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

OTHER = "other"
IGNORE = "ignore"


@dataclass(frozen=True)
class Bucket:
    start: datetime
    end: datetime
    #: ``{bundle_id: segundos}``
    seconds: dict[str, float]
    #: ``{bundle_id: nome do app}`` (o ``localizedName`` do Mac)
    names: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Catalog:
    """``{categoria: [bundle id ou prefixo com *]}``; ``ignore`` não conta como uso."""

    categories: dict[str, tuple[str, ...]]
    #: Categorias que não dizem o que a pessoa fazia (navegador, chat, reunião).
    neutral: frozenset[str] = frozenset({"browser", "chat", "meeting"})
    #: Como a categoria aparece numa frase ("5h de código").
    labels: dict[str, str] = field(default_factory=dict)
    #: Nome de exibição por bundle id (ganha do nome que o Mac mandou).
    names: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_settings(cls, cats: dict[str, list[str]], neutral: list[str], labels: dict[str, str],
                      names: dict[str, str] | None = None) -> "Catalog":
        return cls(categories={k: tuple(v) for k, v in (cats or {}).items()},
                   neutral=frozenset(neutral or ()), labels=dict(labels or {}), names=dict(names or {}))

    def name(self, app: str, names: dict[str, str]) -> str:
        """Nome de exibição: o do catálogo, senão o do Mac, senão o fim do bundle id."""
        return self.names.get(app) or _name(app, names)

    def category(self, app: str) -> str:
        best: tuple[int, str] | None = None
        for cat, patterns in self.categories.items():
            for p in patterns:
                if p.endswith("*"):
                    hit = app.startswith(p[:-1])
                    rank = len(p) - 1
                else:
                    hit = app == p
                    rank = 10_000  # nome exato ganha de prefixo
                if hit and (best is None or rank > best[0]):
                    best = (rank, cat)
        return best[1] if best else OTHER

    def counts(self, app: str) -> bool:
        return bool(app) and self.category(app) != IGNORE


def _name(app: str, names: dict[str, str]) -> str:
    """O nome do app; sem ele, o último pedaço do bundle id ("com.figma.Desktop" → "Desktop")."""
    n = (names.get(app) or "").strip()
    if n:
        return n
    tail = app.rsplit(".", 1)[-1]
    return tail or app


def _used(b: Bucket, cat: Catalog) -> float:
    return sum(s for a, s in b.seconds.items() if cat.counts(a))


def block_before(buckets: list[Bucket], departure: datetime, cat: Catalog, *,
                 gap_min: float, share: float, app_min_min: float) -> dict[str, Any] | None:
    """O bloco de uso contínuo que acabou na saída. ``None`` sem uso perto dela.

    Anda para trás a partir da saída: um balde com uso entra, e um buraco maior
    que ``gap_min`` entre baldes com uso encerra o bloco. Entram no resumo os apps
    com ≥ ``share`` do bloco ou ≥ ``app_min_min`` minutos, mais usado primeiro.
    """
    usable = sorted((b for b in buckets if b.start <= departure and _used(b, cat) > 0),
                    key=lambda b: b.end, reverse=True)
    picked: list[Bucket] = []
    cursor = departure
    for b in usable:
        gap = (cursor - b.end).total_seconds()
        if gap > gap_min * 60:
            break
        picked.append(b)
        cursor = min(cursor, b.start)
    if not picked:
        return None
    per_app: dict[str, float] = {}
    names: dict[str, str] = {}
    for b in picked:
        names.update(b.names)
        for a, s in b.seconds.items():
            if cat.counts(a):
                per_app[a] = per_app.get(a, 0.0) + s
    total = sum(per_app.values())
    if total <= 0:
        return None
    apps = [
        {"app": a, "name": cat.name(a, names), "category": cat.category(a), "minutes": round(s / 60)}
        for a, s in sorted(per_app.items(), key=lambda kv: -kv[1])
        if s / total >= share or s >= app_min_min * 60
    ]
    return {
        "start": min(b.start for b in picked),
        "end": max(b.end for b in picked),
        "minutes": round(total / 60),
        "apps": apps,
    }


def work_apps(block: dict[str, Any] | None, cat: Catalog, *, min_minutes: float) -> list[dict[str, Any]]:
    """Os apps do bloco que dizem o que a pessoa fazia (fora navegador, chat, reunião)."""
    if not block:
        return []
    return [a for a in block["apps"] if a["category"] not in cat.neutral and a["minutes"] >= min_minutes]


def day_totals(buckets: list[Bucket], day: date, tz: Any, cat: Catalog) -> dict[str, Any]:
    """Minutos por categoria e por app dos baldes que COMEÇAM nesse dia (no fuso ``tz``)."""
    return totals([b for b in buckets if b.start.astimezone(tz).date() == day], cat)


def totals(buckets: list[Bucket], cat: Catalog) -> dict[str, Any]:
    """Minutos por categoria e por app de todos os baldes dados."""
    per_app: dict[str, float] = {}
    names: dict[str, str] = {}
    for b in buckets:
        names.update(b.names)
        for a, s in b.seconds.items():
            if cat.counts(a):
                per_app[a] = per_app.get(a, 0.0) + s
    per_cat: dict[str, float] = {}
    for a, s in per_app.items():
        c = cat.category(a)
        per_cat[c] = per_cat.get(c, 0.0) + s
    return {
        "minutes": round(sum(per_app.values()) / 60),
        "categories": [{"category": c, "label": cat.labels.get(c, c), "minutes": round(s / 60)}
                       for c, s in sorted(per_cat.items(), key=lambda kv: -kv[1])],
        "apps": [{"app": a, "name": cat.name(a, names), "category": cat.category(a), "minutes": round(s / 60)}
                 for a, s in sorted(per_app.items(), key=lambda kv: -kv[1])],
    }


def hourly(buckets: list[Bucket], day: date, tz: Any, cat: Catalog) -> list[dict[str, Any]]:
    """Minutos de uso por hora do dia (local) e o app de maior tempo em cada hora: a faixa da tela Presença.

    O balde entra na hora em que COMEÇA (≤ 5 min de largura: o erro é de minutos).
    """
    per_hour: list[dict[str, float]] = [{} for _ in range(24)]
    names: dict[str, str] = {}
    for b in buckets:
        local = b.start.astimezone(tz)
        if local.date() != day:
            continue
        names.update(b.names)
        slot = per_hour[local.hour]
        for a, s in b.seconds.items():
            if cat.counts(a):
                slot[a] = slot.get(a, 0.0) + s
    out = []
    for h, slot in enumerate(per_hour):
        total = sum(slot.values())
        top = max(slot.items(), key=lambda kv: kv[1])[0] if slot else None
        out.append({"hour": h, "minutes": round(min(total, 3600) / 60),
                    "top": cat.name(top, names) if top else None,
                    "category": cat.category(top) if top else None})
    return out


def yesterday_line(totals: dict[str, Any], cat: Catalog, *, min_minutes: float, limit: int = 2) -> list[dict[str, Any]]:
    """As categorias de ontem que dizem algo (fora as neutras e ``other``), para o bom dia."""
    out = []
    for c in totals.get("categories") or []:
        if c["category"] in cat.neutral or c["category"] == OTHER or c["minutes"] < min_minutes:
            continue
        out.append({"label": c["label"], "minutes": c["minutes"]})
        if len(out) >= limit:
            break
    return out


def fmt_minutes(minutes: int) -> str:
    """70 → "1h10"; 45 → "45 min"; 120 → "2h". Puro."""
    m = max(0, int(minutes))
    if m < 60:
        return f"{m} min"
    h, r = divmod(m, 60)
    return f"{h}h{r:02d}" if r else f"{h}h"


def bucket_from_signal(ts: datetime, context: dict[str, Any]) -> Bucket | None:
    """O ``app_usage`` do Mac → ``Bucket``. ``ts`` é o FIM do balde; ``span_s`` a largura."""
    usage = context.get("usage") or []
    span = float(context.get("span_s") or 0)
    if not usage or span <= 0:
        return None
    seconds: dict[str, float] = {}
    names: dict[str, str] = {}
    for u in usage:
        app = str(u.get("app") or "").strip()
        s = float(u.get("s") or 0)
        if not app or s <= 0:
            continue
        seconds[app] = min(seconds.get(app, 0.0) + s, span)
        if u.get("name"):
            names[app] = str(u["name"])
    if not seconds:
        return None
    return Bucket(start=ts - timedelta(seconds=span), end=ts, seconds=seconds, names=names)
