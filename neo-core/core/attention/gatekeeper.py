"""O porteiro: o Neo fala agora? com o quê? em que modo? (presence-attention §8 e §18.1, F3). Puro.

O portão (``gate.py``) decide uma notificação de cada vez: sai ou fica na fila.
O porteiro decide o CONTATO — a mensagem que o Neo manda por conta própria com o
que a fila juntou: o bom dia, a volta, a volta longa (§20), o fim de um turno, o
fim do silêncio.

Regra da casa ([[feedback-decisao-em-codigo-nao-no-llm]]): o código decide SE,
QUANDO, POR ONDE e EM QUE MODO; o modelo (``composer.py``) só escreve COMO.

Ordem das guardas (a primeira que barra decide, e o ``reason`` diz qual):

1. janela de exclusão ``all`` → segura;
2. modo ``stealth`` → segura (calado é calado, §13.2);
3. ausente → segura (o canal externo é da F5);
4. ocupado (inclusive turno do Neo em andamento) → só o urgente, em texto e mudo;
5. elegíveis pelo gatilho do item: ``morning`` só no bom dia, ``arrival`` só se
   ele chegou depois do último contato, ``any`` sempre;
6. fala? bom dia sempre; volta longa (``long_return``) se tiver ASSUNTO (algum
   item elegível, de qualquer nota, ou ``topics`` > 0); senão, algum item com
   nota ≥ ``arrival_threshold``;
7. orçamento (fora o bom dia): intervalo e teto por hora (o urgente fura) e teto
   do dia. Item DEVIDO fura o orçamento: notificação segurada é um push adiado
   (com ele presente teria saído na hora, como na F2) e lembrete foi ele que
   pediu. O orçamento vale para o que é proativo puro (rotina, notícias, e-mail);
8. modo: ``voice`` rebaixa para ``text`` fora de ``voice_triggers``, com
   presença ``unknown`` ou numa janela ``voice``.

Item barrado continua na fila: o laço (``tick``) pergunta de novo.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from core.attention.policy import ContactPolicy
from core.presence.state import AWAY, BUSY, UNKNOWN

FIRST_OF_DAY = "first_of_day"
ARRIVAL = "arrival"
#: Volta depois de muito tempo fora (``[attention] long_return_min``, §20.3): cumprimenta.
LONG_RETURN = "long_return"
BREAK = "break"
TICK = "tick"
MODE_EXIT = "mode_exit"
WINDOW_END = "window_end"
TRIGGERS = (FIRST_OF_DAY, ARRIVAL, LONG_RETURN, BREAK, TICK, MODE_EXIT, WINDOW_END)

#: Itens que o Neo DEVE entregar (não furam janela, silêncio nem ausência, mas
#: furam o orçamento de contatos).
OWED_SOURCES = frozenset({"notification", "reminder"})

#: Gatilho do ITEM (coluna ``attention_item.trigger``).
ITEM_ANY = "any"
ITEM_ARRIVAL = "arrival"
ITEM_MORNING = "morning"


@dataclass(frozen=True)
class Settings:
    """Os números do porteiro (``[attention]`` no neo.toml)."""

    arrival_threshold: float = 40
    urgent_threshold: float = 95
    min_gap_min: float = 30
    max_per_hour: int = 2
    max_per_day: int = 8
    voice_triggers: frozenset[str] = frozenset({FIRST_OF_DAY, ARRIVAL, LONG_RETURN})

    @classmethod
    def from_ajustes(cls) -> "Settings":
        from shared.ajustes import ajustes

        a = ajustes().attention
        return cls(
            arrival_threshold=a.arrival_threshold,
            urgent_threshold=a.urgent_threshold,
            min_gap_min=a.min_gap_min,
            max_per_hour=a.max_per_hour,
            max_per_day=a.max_per_day,
            voice_triggers=frozenset(a.voice_triggers),
        )


@dataclass(frozen=True)
class Item:
    id: Any
    source: str
    urgency: int
    trigger: str = ITEM_ANY
    notification_class: str | None = None
    #: Peso aprendido por origem/classe (F6). Até lá, 1.
    weight: float = 1.0

    @property
    def score(self) -> float:
        return self.urgency * self.weight

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "Item":
        return cls(id=row["id"], source=str(row.get("source") or ""), urgency=int(row.get("urgency") or 0),
                   trigger=str(row.get("trigger") or ITEM_ANY),
                   notification_class=row.get("notification_class"))


@dataclass(frozen=True)
class Situation:
    trigger: str
    presence: str
    now: datetime
    now_local: datetime
    policy: ContactPolicy
    items: tuple[Item, ...] = ()
    #: Quando o Neo já falou sozinho (ao menos as últimas 24 h).
    contacts: tuple[datetime, ...] = ()
    busy: tuple[str, ...] = ()
    #: Um turno do desktop/notch em andamento (ele está esperando a resposta).
    in_turn: bool = False
    #: O ``first_of_day`` saiu e o bom dia ainda não foi dado.
    greeting_due: bool = False
    #: Houve chegada (``arrival``/``first_of_day``) depois do último contato.
    arrived_since_contact: bool = False
    #: Voltou depois de ``long_return_min`` e ainda não houve contato desde então.
    long_return_due: bool = False
    #: Assuntos da volta longa que não são itens da fila (trabalho, uso de app; V2/V3).
    topics: int = 0


@dataclass(frozen=True)
class Decision:
    speak: bool
    reason: str
    trigger: str
    item_ids: tuple[Any, ...] = ()
    mode: str = "text"
    #: Sai sem som (ocupado e urgente).
    muted: bool = False
    #: Por que o ``voice`` virou ``text`` (``None`` = não rebaixou).
    downgrade: str | None = None


def _hold(reason: str, trigger: str) -> Decision:
    return Decision(speak=False, reason=reason, trigger=trigger)


def eligible(item: Item, trigger: str, *, arrived_since_contact: bool) -> bool:
    if item.trigger == ITEM_MORNING:
        return trigger == FIRST_OF_DAY
    if item.trigger == ITEM_ARRIVAL:
        return trigger in (FIRST_OF_DAY, ARRIVAL, LONG_RETURN) or arrived_since_contact
    return True


def decide(sit: Situation, cfg: Settings = Settings()) -> Decision:
    trigger = FIRST_OF_DAY if sit.greeting_due else (LONG_RETURN if sit.long_return_due else sit.trigger)
    policy = sit.policy

    window = policy.active_window(sit.now_local, "all")
    if window is not None:
        return _hold(f"window:{window.label or window.id}", trigger)
    mode = policy.effective_mode(sit.now)
    if mode == "stealth":
        return _hold("stealth", trigger)
    if sit.presence == AWAY:
        return _hold("presence:away", trigger)

    ordered = sorted(
        (i for i in sit.items if eligible(i, trigger, arrived_since_contact=sit.arrived_since_contact)),
        key=lambda i: -i.score,
    )
    urgent = [i for i in ordered if i.score >= cfg.urgent_threshold]

    if sit.presence == BUSY or sit.in_turn:
        why = ",".join(sit.busy) if sit.presence == BUSY and sit.busy else ("neo_turn" if sit.in_turn else "busy")
        if not urgent:
            return _hold(f"busy:{why}", trigger)
        return Decision(speak=True, reason=f"busy_urgent:{why}", trigger=trigger,
                        item_ids=tuple(i.id for i in urgent), mode="text", muted=True,
                        downgrade="busy" if mode == "voice" else None)

    if trigger == LONG_RETURN:
        # A saudação sozinha é ruído: precisa de assunto, mas qualquer nota serve.
        if not ordered and sit.topics <= 0:
            return _hold("long_return:no_subject", trigger)
    elif trigger != FIRST_OF_DAY and not any(i.score >= cfg.arrival_threshold for i in ordered):
        return _hold("nothing_to_say" if not ordered else "below_threshold", trigger)

    owed = any(i.source in OWED_SOURCES and i.score >= cfg.arrival_threshold for i in ordered)
    if trigger != FIRST_OF_DAY and not owed:
        today = [c for c in sit.contacts if c.astimezone(sit.now_local.tzinfo).date() == sit.now_local.date()]
        if len(today) >= cfg.max_per_day:
            return _hold("budget:day", trigger)
        if not urgent:
            last = max(sit.contacts, default=None)
            if last is not None and sit.now - last < timedelta(minutes=cfg.min_gap_min):
                return _hold("budget:gap", trigger)
            hour = [c for c in sit.contacts if sit.now - c < timedelta(hours=1)]
            if len(hour) >= cfg.max_per_hour:
                return _hold("budget:hour", trigger)

    downgrade = None
    if mode == "voice":
        voice_window = policy.active_window(sit.now_local, "voice")
        if trigger not in cfg.voice_triggers:
            downgrade = f"trigger:{trigger}"
        elif sit.presence == UNKNOWN:
            downgrade = "presence:unknown"
        elif voice_window is not None:
            downgrade = f"window_voice:{voice_window.label or voice_window.id}"
    return Decision(
        speak=True, reason=trigger, trigger=trigger, item_ids=tuple(i.id for i in ordered),
        mode="text" if downgrade else mode, downgrade=downgrade,
    )


@dataclass(frozen=True)
class FirstOfDay:
    """O gatilho ``first_of_day`` mais recente (do tracker)."""

    ts: datetime
    late: bool = False


@dataclass(frozen=True)
class PastContact:
    ts: datetime
    trigger: str
    simulated: bool = False


def greeting_due(first: FirstOfDay | None, contacts: list[PastContact], now: datetime, *,
                 tz: Any, max_delay_min: float) -> bool:
    """O bom dia de hoje saiu do sensor e ainda não foi dado (nem passou do prazo)."""
    if first is None or first.late:
        return False
    if first.ts.astimezone(tz).date() != now.astimezone(tz).date():
        return False
    if now - first.ts > timedelta(minutes=max_delay_min):
        return False
    return not any(
        c.trigger == FIRST_OF_DAY and not c.simulated and c.ts.astimezone(tz).date() == first.ts.astimezone(tz).date()
        for c in contacts
    )


def long_return_due(arrival_ts: datetime | None, away_for_s: float | None, contacts: list[PastContact],
                    now: datetime, *, min_away_min: float, max_delay_min: float) -> bool:
    """Voltou depois de ``min_away_min`` fora, há no máximo ``max_delay_min``, e o Neo
    ainda não falou desde a volta. Passou do prazo, a saudação perde o sentido."""
    if arrival_ts is None or away_for_s is None or away_for_s < min_away_min * 60:
        return False
    if now - arrival_ts > timedelta(minutes=max_delay_min):
        return False
    return not any(c.ts >= arrival_ts for c in contacts)


def arrived_since(last_arrival: datetime | None, contacts: list[PastContact]) -> bool:
    if last_arrival is None:
        return False
    last = max((c.ts for c in contacts), default=None)
    return last is None or last_arrival > last


__all__ = [
    "ARRIVAL", "BREAK", "Decision", "FIRST_OF_DAY", "FirstOfDay", "Item", "LONG_RETURN", "MODE_EXIT",
    "PastContact", "Settings", "Situation", "TICK", "TRIGGERS", "WINDOW_END", "arrived_since", "decide",
    "eligible", "greeting_due", "long_return_due",
]
