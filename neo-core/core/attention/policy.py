"""ContactPolicy: como e quando o Neo pode procurar o Daniel (presence-attention §6).

**Mora no PKS**, numa entidade ``preference`` chamada "Preferências de contato do
Neo" (pedido do Daniel: configurar conversando, e o Neo saber disso pela memória
normal). Dois campos ``json``:

- ``contact_mode``: ``{"mode", "until", "previous_mode", "set_by", "set_at"}``;
- ``contact_windows``: ``{"windows": [Window, ...]}`` (as janelas de exclusão).

**Escrita só por aqui** (tools tipadas, tela, endpoint), que valida em código. Os
campos são RESERVADOS: ``core/pks/reserved_guard.py`` impede o planner de
memória (LLM) de gravar ou sobrescrever qualquer um deles numa conversa que só
*menciona* horário de dormir.

Leitura com cache curto (``_CACHE_S``), invalidado em toda escrita: o portão
consulta a política a cada notificação.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from core.attention.when import Window, in_window, window_end

ENTITY_NAME = "Preferências de contato do Neo"
ENTITY_TYPE = "preference"
FIELD_MODE = "contact_mode"
FIELD_WINDOWS = "contact_windows"
FIELD_EXTERNAL = "contact_external"
RESERVED_KEYS = frozenset({FIELD_MODE, FIELD_WINDOWS, FIELD_EXTERNAL})
MODES = ("stealth", "text", "voice")
#: Quem grava pelos caminhos tipados (fica no ``source`` do campo).
SOURCE = "attention_policy"

_CACHE_S = 30.0
_cache: dict[UUID, tuple[float, "ContactPolicy"]] = {}


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _dt(raw: Any) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


@dataclass
class ContactPolicy:
    mode: str = "text"
    until: datetime | None = None
    previous_mode: str | None = None
    set_by: str = "default"
    set_at: datetime | None = None
    windows: list[Window] = field(default_factory=list)

    def effective_mode(self, now: datetime) -> str:
        """O modo valendo agora (o ``stealth`` com prazo volta sozinho)."""
        if self.mode == "stealth" and self.until is not None and now >= self.until:
            return self.previous_mode or "text"
        return self.mode

    def stealth_expired(self, now: datetime) -> bool:
        return self.mode == "stealth" and self.until is not None and now >= self.until

    def active_window(self, now_local: datetime, scope: str = "all") -> Window | None:
        for w in self.windows:
            if w.scope == scope and in_window(w, now_local):
                return w
        return None

    def window_end(self, now_local: datetime, scope: str = "all") -> datetime | None:
        ends = [window_end(w, now_local) for w in self.windows if w.scope == scope]
        ends = [e for e in ends if e is not None]
        return max(ends) if ends else None

    def mode_json(self) -> dict[str, Any]:
        return {"mode": self.mode, "until": _iso(self.until), "previous_mode": self.previous_mode,
                "set_by": self.set_by, "set_at": _iso(self.set_at)}


def default_policy() -> ContactPolicy:
    from shared.ajustes import ajustes

    return ContactPolicy(mode=ajustes().attention.default_mode)


def policy_from_fields(fields: dict[str, Any]) -> ContactPolicy:
    """Os valores dos campos do PKS → política. Campo ausente ou estragado = padrão."""
    p = default_policy()
    m = fields.get(FIELD_MODE)
    if isinstance(m, dict) and m.get("mode") in MODES:
        p.mode = m["mode"]
        p.until = _dt(m.get("until"))
        p.previous_mode = m.get("previous_mode") if m.get("previous_mode") in MODES else None
        p.set_by = str(m.get("set_by") or "chat")
        p.set_at = _dt(m.get("set_at"))
    w = fields.get(FIELD_WINDOWS)
    if isinstance(w, dict):
        for raw in w.get("windows") or []:
            try:
                p.windows.append(Window.from_dict(raw))
            except (KeyError, TypeError):
                continue
    return p


def forget(user_id: UUID | None = None) -> None:
    if user_id is None:
        _cache.clear()
    else:
        _cache.pop(user_id, None)


class PolicyStore:
    """Lê e grava a política no PKS do usuário."""

    def __init__(self, db: Any) -> None:
        from core.pks.repository import PKSRepository

        self.db = db
        self.repo = PKSRepository(db.session_factory)

    async def _entity(self, session: Any, user_id: UUID, *, create: bool) -> Any:
        ws = await self.repo.get_personal_workspace(session, user_id)
        if ws is None:
            if not create:
                return None
            ws_id = await self.repo.ensure_workspace(session, user_id, "Pessoal")
        else:
            ws_id = ws.id
        ent = await self.repo.find_entity_by_name(session, ws_id, ENTITY_NAME, ENTITY_TYPE)
        if ent is None and create:
            from core.pks.schemas import UpsertEntityInput

            ent, _ = await self.repo.upsert_entity(session, UpsertEntityInput(
                workspace_id=ws_id, name=ENTITY_NAME, type=ENTITY_TYPE,
                aliases=["preferências de contato", "regras de contato"],
                source=SOURCE, confidence=1.0,
            ))
        return ent

    async def load(self, user_id: UUID, *, fresh: bool = False) -> ContactPolicy:
        hit = _cache.get(user_id)
        if hit and not fresh and time.monotonic() - hit[0] < _CACHE_S:
            return hit[1]
        async with self.db.get_session() as session:
            ent = await self._entity(session, user_id, create=False)
            fields = {}
            if ent is not None:
                fields = {f.key: f.value for f in await self.repo.get_entity_fields(session, ent.id)}
        p = policy_from_fields(fields)
        # Rotina "sleep" (F3b) vira janela "all" derivada: aparece nas regras como
        # "da rotina" e nunca é regravada em contact_windows (save_windows filtra).
        try:
            from core.presence.routine_store import sleep_windows

            p.windows.extend(await sleep_windows(self.db, user_id))
        except Exception:  # noqa: BLE001 — sem rotina, valem as janelas declaradas
            pass
        _cache[user_id] = (time.monotonic(), p)
        return p

    async def _write(self, user_id: UUID, key: str, value: dict[str, Any]) -> None:
        from core.pks.schemas import UpsertFieldInput

        async with self.db.get_session() as session:
            ent = await self._entity(session, user_id, create=True)
            await self.repo.upsert_field(session, UpsertFieldInput(
                entity_id=ent.id, key=key, value_type="json", value=value,
                source=SOURCE, actor="tool", confidence=1.0,
            ))
            await session.commit()
        forget(user_id)

    async def set_mode(self, user_id: UUID, mode: str, *, until: datetime | None, set_by: str,
                       now: datetime) -> ContactPolicy:
        if mode not in MODES:
            raise ValueError(f"modo inválido: {mode} (use stealth, text ou voice)")
        if until is not None and mode != "stealth":
            raise ValueError("prazo só vale para o modo silencioso (stealth)")
        current = await self.load(user_id, fresh=True)
        live = current.effective_mode(now)
        previous = live if live != "stealth" else (current.previous_mode or "text")
        p = ContactPolicy(mode=mode, until=until, previous_mode=previous if mode == "stealth" else None,
                          set_by=set_by, set_at=now, windows=current.windows)
        await self._write(user_id, FIELD_MODE, p.mode_json())
        return p

    async def save_windows(self, user_id: UUID, windows: list[Window]) -> None:
        own = [w for w in windows if w.source != "routine"]
        await self._write(user_id, FIELD_WINDOWS, {"windows": [w.as_dict() for w in own]})

    async def add_window(self, user_id: UUID, *, days: list[str], start: str, end: str,
                         scope: str, label: str, source: str = "chat") -> Window:
        current = await self.load(user_id, fresh=True)
        w = Window(id=uuid.uuid4().hex[:8], days=tuple(days), start=start, end=end,
                   scope=scope, label=label.strip()[:60], source=source)
        await self.save_windows(user_id, [*current.windows, w])
        return w

    async def remove_window(self, user_id: UUID, ref: str) -> Window | None:
        current = await self.load(user_id, fresh=True)
        ref_n = (ref or "").strip().lower()
        hit = next((w for w in current.windows if w.source != "routine"
                    and (w.id == ref_n or (w.label and w.label.strip().lower() == ref_n))), None)
        if hit is None:
            return None
        await self.save_windows(user_id, [w for w in current.windows if w.id != hit.id])
        return hit
