"""Executor das tools de contato e da fila (presence-attention F2).

User-scoped por request (``set_context``), no molde do caderno: o global, sem
usuário, recusa. Toda validação é em código (``core/attention/when.py``,
``policy.py``); o modelo só passa a frase como o Daniel falou.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from modules.attention.tools import ATTENTION_TOOL_NAMES


def _fmt_dt(dt: datetime | None, tz: Any) -> str | None:
    if dt is None:
        return None
    local = dt.astimezone(tz)
    today = datetime.now(tz).date()
    if local.date() == today:
        return f"hoje às {local:%H:%M}"
    return f"{local:%d/%m} às {local:%H:%M}"


class AttentionToolExecutor:
    def __init__(self, db: Any) -> None:
        self.db = db
        self._user_id: UUID | None = None
        self._session_id: Any = None

    def set_context(self, user_id: UUID | None, session_id: Any = None) -> None:
        self._user_id = user_id
        self._session_id = session_id

    async def execute(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool_name not in ATTENTION_TOOL_NAMES:
            raise ValueError(f"tool desconhecida: {tool_name}")
        if self._user_id is None:
            raise ValueError(f"{tool_name} requer um usuário identificado.")
        handler = getattr(self, f"_{tool_name}")
        return await handler(arguments or {})

    # ── contexto ─────────────────────────────────────────────────────────

    def _clock(self) -> tuple[datetime, datetime, Any]:
        from core.presence.state import rules_from_settings

        tz = rules_from_settings().tz
        now = datetime.now(timezone.utc)
        return now, now.astimezone(tz), tz

    def _store(self) -> Any:
        from core.attention.policy import PolicyStore

        return PolicyStore(self.db)

    def _release_soon(self, cause: str) -> None:
        """Saiu do silêncio / tirou uma janela: o guardado pode sair agora."""
        from core.attention.release import spawn

        spawn(self.db, self._user_id, cause=cause)

    # ── política ─────────────────────────────────────────────────────────

    async def _contact_mode_set(self, args: dict[str, Any]) -> dict[str, Any]:
        from core.attention.when import WhenError, parse_until
        from core.presence.state import rules_from_settings

        mode = str(args.get("mode") or "").strip().lower()
        until_txt = str(args.get("until") or "").strip()
        now, now_local, tz = self._clock()
        until = None
        if until_txt:
            if mode != "stealth":
                return {"ok": False, "erro": "Prazo só vale para o modo silencioso (stealth)."}
            try:
                until = parse_until(until_txt, now_local, morning_h=rules_from_settings().day_starts_h)
            except WhenError as exc:
                return {"ok": False, "erro": str(exc)}
            if until <= now_local:
                return {"ok": False, "erro": "Esse horário já passou."}
        try:
            p = await self._store().set_mode(self._user_id, mode, until=until, set_by="chat", now=now)
        except ValueError as exc:
            return {"ok": False, "erro": str(exc)}
        if mode != "stealth":
            self._release_soon("mode_exit")
        out: dict[str, Any] = {"ok": True, "modo": p.mode, "ate": _fmt_dt(p.until, tz)}
        if mode == "stealth":
            out["volta_para"] = p.previous_mode or "text"
            out["nota"] = ("Calado: nada sai, nem urgente. O que chegar fica guardado e sai num "
                           "resumo quando o modo acabar.")
        if mode == "voice":
            out["nota"] = ("Na chegada ao Mac e no bom dia o Neo abre o Modo Live falando; nos outros "
                           "avisos, e com ele ocupado ou em reunião, sai em texto.")
        return out

    async def _contact_window_add(self, args: dict[str, Any]) -> dict[str, Any]:
        from core.attention.when import SCOPES, WhenError, describe_window, is_always, parse_window

        scope = str(args.get("scope") or "all").strip().lower()
        if scope not in SCOPES:
            return {"ok": False, "erro": f"scope inválido: {scope} (all, voice ou external)."}
        try:
            parsed = parse_window(str(args.get("when") or ""))
        except WhenError as exc:
            return {"ok": False, "erro": str(exc)}
        if is_always(parsed["days"], parsed["start"], parsed["end"]) and not args.get("confirm_always"):
            return {"ok": False, "erro": ("Essa janela cobre a semana inteira e calaria o Neo para "
                                          "sempre. Confirme com ele; se for isso mesmo, use o modo "
                                          "silencioso (contact_mode_set stealth).")}
        w = await self._store().add_window(
            self._user_id, days=parsed["days"], start=parsed["start"], end=parsed["end"],
            scope=scope, label=str(args.get("label") or ""),
        )
        return {"ok": True, "id": w.id, "janela": describe_window(w), "escopo": scope,
                "nome": w.label or None}

    async def _contact_window_remove(self, args: dict[str, Any]) -> dict[str, Any]:
        from core.attention.when import describe_window

        ref = str(args.get("window") or "")
        hit = await self._store().remove_window(self._user_id, ref)
        if hit is None:
            current = await self._store().load(self._user_id)
            ref_n = ref.strip().lower()
            if any(w.source == "routine" and (w.id == ref_n or w.label.strip().lower() == ref_n)
                   for w in current.windows):
                return {"ok": False, "erro": ("Essa janela vem da rotina de sono. Para mudar, use "
                                              "routine_set (novo horário) ou routine_clear.")}
            return {"ok": False, "erro": "Não achei essa janela. Veja os ids em contact_policy_get."}
        self._release_soon("window_removed")
        return {"ok": True, "removida": describe_window(hit), "nome": hit.label or None}

    async def _contact_policy_get(self, args: dict[str, Any]) -> dict[str, Any]:
        from core.attention import queue
        from core.attention.when import describe_window
        from core.notifications.delivery import attention_mode

        now, now_local, tz = self._clock()
        p = await self._store().load(self._user_id, fresh=True)
        pending = await queue.pending_items(self.db, self._user_id, triggers=("any", "arrival"), now=now)
        ativa = p.active_window(now_local, "all")
        return {
            "ok": True,
            "portao": attention_mode(),
            "modo": p.effective_mode(now),
            "ate": _fmt_dt(p.until, tz) if p.mode == "stealth" and not p.stealth_expired(now) else None,
            "janelas": [{"id": w.id, "faixa": describe_window(w), "escopo": w.scope, "nome": w.label or None,
                         "origem": "rotina" if w.source == "routine" else "regra"}
                        for w in p.windows],
            "rotinas": await self._routines_out(),
            "janela_ativa_agora": describe_window(ativa) if ativa else None,
            "guardados": len(pending),
        }

    async def _routines_out(self) -> list[dict[str, Any]]:
        from core.attention.when import describe_window
        from core.presence.routine_store import routines

        out = []
        for r in await routines(self.db, self._user_id, fresh=True):
            s = r.schedule
            out.append({"rotina": r.name, "atividade": s.activity, "tipo": s.kind,
                        "faixa": describe_window({"id": "-", "days": list(s.days), "start": s.start,
                                                  "end": s.end}),
                        "lugar": s.place or None})
        return out

    # ── rotina ───────────────────────────────────────────────────────────

    async def _routine_set(self, args: dict[str, Any]) -> dict[str, Any]:
        from core.attention.when import WhenError, describe_window, is_always, parse_window
        from core.presence.routine import KINDS
        from core.presence.routine_store import set_schedule

        kind = str(args.get("kind") or "out").strip().lower()
        if kind not in KINDS:
            return {"ok": False, "erro": f"kind inválido: {kind} (out, focus ou sleep)."}
        try:
            parsed = parse_window(str(args.get("when") or ""))
        except WhenError as exc:
            return {"ok": False, "erro": str(exc)}
        if (parsed["start"], parsed["end"]) == ("00:00", "24:00"):
            return {"ok": False, "erro": "Preciso do horário de início e de fim (ex.: 'das 12h às 14h')."}
        if is_always(parsed["days"], parsed["start"], parsed["end"]):
            return {"ok": False, "erro": "Essa faixa cobre a semana inteira; confirme o horário com ele."}
        try:
            name, sched, created = await set_schedule(
                self.db, self._user_id, activity=str(args.get("activity") or ""), days=parsed["days"],
                start=parsed["start"], end=parsed["end"], kind=kind, place=str(args.get("place") or ""),
                phrase=str(args.get("phrase") or ""),
                routine_hint=(str(args.get("routine") or "").strip() or None),
            )
        except ValueError as exc:
            return {"ok": False, "erro": str(exc)}
        nota = {
            "out": "Quando a pessoa voltar perto do fim, o Neo pergunta como foi.",
            "focus": "Nesse horário o Neo segura os avisos (só o urgente passa, sem som).",
            "sleep": "Nesse horário o Neo não chama de jeito nenhum (vira regra de contato).",
        }[kind]
        if kind == "out" and not sched.phrase:
            nota += (" Sem 'phrase' com artigo ('o almoço', 'a aula'), o Neo não nomeia a rotina na "
                     "volta: chame de novo com ela.")
        return {"ok": True, "rotina": name, "criada": created, "atividade": sched.activity, "tipo": kind,
                "frase": sched.phrase or None,
                "faixa": describe_window({"id": "-", "days": list(sched.days), "start": sched.start,
                                          "end": sched.end}),
                "lugar": sched.place or None, "nota": nota}

    async def _routine_clear(self, args: dict[str, Any]) -> dict[str, Any]:
        from core.presence.routine_store import clear_schedule

        name = await clear_schedule(self.db, self._user_id, str(args.get("activity") or ""))
        if name is None:
            return {"ok": False, "erro": "Não achei rotina com horário com esse nome. Veja em contact_policy_get."}
        return {"ok": True, "rotina": name, "horario": "removido"}

    # ── fila ─────────────────────────────────────────────────────────────

    async def _attention_add(self, args: dict[str, Any]) -> dict[str, Any]:
        from core.attention import queue
        from shared.ajustes import ajustes

        text = " ".join(str(args.get("text") or "").split())
        if not text:
            return {"ok": False, "erro": "Lembrete vazio."}
        item_id = await queue.add_item(
            self.db, self._user_id, source="reminder", title="Lembrete", line=text[:600],
            urgency=ajustes().attention.urgency_reminder, trigger="arrival",
            ref={"session_id": str(self._session_id) if self._session_id else ""},
        )
        return {"ok": True, "id": str(item_id), "quando": "na próxima vez que você chegar ao Mac"}

    async def _attention_list(self, args: dict[str, Any]) -> dict[str, Any]:
        from core.attention import queue

        now = datetime.now(timezone.utc)
        items = await queue.pending_items(self.db, self._user_id, triggers=("any", "arrival"), now=now)
        if items:
            await queue.mark_delivered(self.db, [i["id"] for i in items], contact_id=None,
                                       channel="chat", now=now)
        return {"ok": True, "itens": [
            {"id": str(i["id"]), "origem": i["source"], "titulo": i["title"], "linha": i["line"],
             "urgencia": i["urgency"]}
            for i in items
        ]}

    async def _attention_dismiss(self, args: dict[str, Any]) -> dict[str, Any]:
        from core.attention import queue

        item_id = args.get("item_id")
        source = args.get("source")
        if not item_id and not source:
            return {"ok": False, "erro": "Diga qual item (item_id) ou de que origem (source)."}
        try:
            iid = UUID(str(item_id)) if item_id else None
        except ValueError:
            return {"ok": False, "erro": "item_id inválido."}
        n = await queue.dismiss(self.db, self._user_id, item_id=iid, source=source)
        return {"ok": True, "descartados": n}

    # ── uso de apps (§20.8, V2) ──────────────────────────────────────────

    async def _activity_summary(self, args: dict[str, Any]) -> dict[str, Any]:
        from datetime import timedelta

        from core.presence import activity as act
        from core.presence.activity_store import catalog, load

        now, now_local, tz = self._clock()
        period = str(args.get("period") or "hoje").strip().lower()
        today = datetime(now_local.year, now_local.month, now_local.day, tzinfo=tz)
        if period == "ontem":
            start, end = today - timedelta(days=1), today
        elif period == "7d":
            start, end = today - timedelta(days=6), now
        else:
            period, start, end = "hoje", today, now
        cat = catalog()
        t = act.totals(await load(self.db, self._user_id, since=start, until=end), cat)
        want = str(args.get("app") or "").strip().lower()
        apps = [a for a in t["apps"] if not want or want in a["name"].lower() or want in a["app"].lower()]
        if not t["apps"]:
            return {"ok": True, "periodo": period, "total": "0 min",
                    "nota": "Sem uso registrado nesse período (o Mac só mede com o app do Neo aberto)."}
        return {
            "ok": True, "periodo": period, "total": act.fmt_minutes(t["minutes"]),
            "categorias": [{"categoria": c["label"], "tempo": act.fmt_minutes(c["minutes"])}
                           for c in t["categories"] if c["minutes"] >= 1][:8],
            "apps": [{"app": a["name"], "categoria": cat.labels.get(a["category"], a["category"]),
                      "tempo": act.fmt_minutes(a["minutes"])} for a in apps if a["minutes"] >= 1][:10],
            "nota": "Tempo com o app em frente e a pessoa mexendo; não diz o que foi feito dentro dele.",
        }
