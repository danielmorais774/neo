"""O contato: quando o Neo fala sozinho com o que a fila juntou (presence-attention §5.2, §8, §9).

F2 entregava tudo na volta, por template. F3 (§18) põe o PORTEIRO na frente
(``gatekeeper.decide``: fala? com o quê? em que modo?) e o REDATOR atrás
(``composer.compose``: modelo barato com template de reserva). O resto é o mesmo
da F2:

1. **um contato** gravado na conversa aberta do desktop com
   ``metadata.source = "attention"`` — se ele responder "e o segundo?" ou "sim",
   o cérebro vê no histórico do que se trata;
2. **cada notificação segurada** entra no chat **em silêncio**
   (``payload.attention_quiet``) — o resultado inteiro de um job não some;
3. **exceção:** o que espera decisão dele (``awaits_owner``) volta COM popup,
   porque o card com os botões é o jeito de agir — UM popup por item, o da
   mensagem mais nova, e só se ainda espera: pergunta de job que ele já
   respondeu (mensagem dele na conversa depois dela) entra em silêncio
   (``_popup_rows``). Medido 26/11: a pergunta da Q5, respondida pelo painel da
   aba às 20:12, voltou com popup às 22:19, por cima do contato.

Novo na F3: o bom dia (``first_of_day``: saudação + oferta das notícias das 6h +
rotina do dia), o "como foi?" na volta de uma rotina, o orçamento de
contatos, o turno do Neo como "ocupado", os botões ("Ouvir resumo", "Depois"), o
contato mudo (ocupado e urgente) e o modo ``voice`` (``payload.attention_voice``:
o desktop abre o Live falando a saudação).

Novo no §20 (V1): a volta longa (``long_return``, fora ≥ ``long_return_min``)
cumprimenta, desde que haja assunto; a rotina de que ele voltou entra no MESMO
contato, como a pergunta dele; a abertura e o tom vêm do código.

Quem chama: a rota de presença a cada lote (``arrived`` quando a máquina disparou
chegada), o fim de um turno do desktop (``break``), as tools que tiram o silêncio
ou uma janela, a simulação e o laço ``attention_loop``.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from core.attention import gatekeeper as gk

logger = logging.getLogger(__name__)

_locks: dict[UUID, asyncio.Lock] = {}
_ctx: dict[str, Any] = {"db": None, "broker": None, "llm_router": None}

_CAUSE_TRIGGER = {"mode_exit": gk.MODE_EXIT, "window_removed": gk.WINDOW_END, "break": gk.BREAK}


def set_context(db: Any, broker: Any, llm_router: Any = None) -> None:
    _ctx["db"], _ctx["broker"], _ctx["llm_router"] = db, broker, llm_router


def _short(text: str, n: int = 140) -> str:
    from core.attention.composer import _short as short  # sem markdown, cortada entre palavras

    return short(text, n)


def compose(items: list[dict[str, Any]], *, items_per_contact: int) -> tuple[str, str]:
    """(texto, gatilho) por template — o contato da F2, mantido para o rótulo do gatilho. Puro."""
    reasons = [str(i.get("hold_reason") or "") for i in items]
    sources = {i.get("source") for i in items}
    if any(r == "stealth" for r in reasons):
        header, trigger = "Enquanto você estava no modo silencioso:", "mode_exit"
    elif any(r.startswith("window:") for r in reasons):
        header, trigger = "Acabou o horário sem contato. Enquanto isso:", "window_end"
    elif sources == {"reminder"}:
        header, trigger = "Você pediu pra eu lembrar:", "arrival"
    else:
        header, trigger = "Enquanto você estava fora:", "arrival"
    lines = []
    for it in items[:items_per_contact]:
        if it.get("source") == "reminder":
            lines.append(f"• {_short(it.get('line') or it.get('title'))}")
        else:
            line = _short(it.get("line") or "")
            lines.append(f"• {_short(it.get('title') or 'Neo', 80)}" + (f": {line}" if line else ""))
    rest = len(items) - items_per_contact
    if rest > 0:
        lines.append(f"• e mais {rest} coisa{'s' if rest > 1 else ''}.")
    return header + "\n" + "\n".join(lines), trigger


async def _held_notifications(db: Any, item_ids: list[UUID]) -> list[Any]:
    from sqlalchemy import text

    if not item_ids:
        return []
    async with db.get_session() as session:
        return (await session.execute(
            text(
                "SELECT id, user_id, mission_id, kind, title, body, payload, created_at, held_by "
                "FROM user_notification WHERE held_by = ANY(:ids) AND delivered_at IS NULL "
                "ORDER BY created_at"
            ),
            {"ids": list(item_ids)},
        )).mappings().all()


async def _answered_after(db: Any, session_id: str, ts: Any) -> bool:
    """Tem mensagem dele nesta conversa depois de ``ts``? (``created_at`` é UTC sem fuso.)"""
    from sqlalchemy import text

    try:
        sid = UUID(str(session_id))
    except ValueError:
        return False
    if ts is not None and getattr(ts, "tzinfo", None) is not None:
        ts = ts.astimezone(timezone.utc).replace(tzinfo=None)
    try:
        async with db.get_session() as session:
            row = (await session.execute(
                text(
                    "SELECT 1 FROM conversation_message WHERE session_id = :s AND role = 'user' "
                    "AND created_at > :ts LIMIT 1"
                ),
                {"s": sid, "ts": ts},
            )).first()
    except Exception as exc:  # noqa: BLE001 — sem a leitura, fica como antes (popup)
        logger.warning("[attention] resposta à pergunta não verificada: %s", exc)
        return False
    return row is not None


async def _popup_rows(db: Any, held: list[Any], cls_by_item: dict[Any, Any]) -> set[str]:
    """Quais notificações seguradas voltam COM popup (o resto entra no chat em silêncio).

    Só a mais nova de cada item ``awaits_owner`` (um job é um item: o aviso e a
    pergunta antigos não repetem o popup). Se ela é pergunta de um job e ele já
    escreveu na conversa depois dela, já respondeu: silêncio também.
    """
    latest: dict[Any, Any] = {}
    for row in held:  # ``_held_notifications`` vem em ordem de criação
        latest[row["held_by"]] = row
    out: set[str] = set()
    for item_id, row in latest.items():
        if cls_by_item.get(item_id) != "awaits_owner":
            continue
        payload = dict(row["payload"] or {})
        if payload.get("job_id") and payload.get("session_id") and await _answered_after(
            db, str(payload["session_id"]), row["created_at"],
        ):
            logger.info("[attention] pergunta do job %s já respondida: volta em silêncio", payload["job_id"])
            continue
        out.add(str(row["id"]))
    return out


def _own_popups(held: list[Any], limit: int) -> set[str]:
    """As notificações seguradas que voltam com o próprio popup quando o texto do
    contato não as cita (§22): a mais nova de cada item, nos ``limit`` primeiros
    itens (o resto entra no chat em silêncio, como antes)."""
    latest: dict[Any, Any] = {}
    for row in held:  # em ordem de criação
        latest[row["held_by"]] = row
    return {str(row["id"]) for row in list(latest.values())[:limit]}


def _as_message(row: Any, *, quiet: bool) -> dict[str, Any]:
    payload = dict(row["payload"] or {})
    if quiet:
        payload["attention_quiet"] = True
    msg = {
        "id": str(row["id"]), "user_id": str(row["user_id"]),
        "mission_id": str(row["mission_id"]) if row["mission_id"] else "",
        "kind": row["kind"], "title": row["title"], "body": row["body"], "description": row["body"],
        "payload": payload,
        "created_at_unix": int(row["created_at"].replace(tzinfo=timezone.utc).timestamp()) if row["created_at"] else 0,
    }
    # Cards com botão (liberação, aprovar mensagem) levam actions/config no payload.
    for key in ("actions", "config"):
        if payload.get(key):
            msg[key] = payload[key]
    return msg


def _dt(raw: Any) -> datetime | None:
    if not raw:
        return None
    dt = datetime.fromisoformat(raw) if isinstance(raw, str) else raw
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _past(rows: list[dict[str, Any]]) -> list[gk.PastContact]:
    out = []
    for r in rows:
        ts = r["created_at"]
        ts = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
        out.append(gk.PastContact(ts=ts, trigger=str(r["trigger"]),
                                  simulated=str(r.get("decision_reason") or "").startswith("simulated")))
    return out


def _recent_openers(rows: list[dict[str, Any]]) -> list[str]:
    """As aberturas de template usadas nos contatos recentes (``opener=…`` no motivo), em ordem."""
    out = []
    for r in rows:
        for part in str(r.get("decision_reason") or "").split(";"):
            part = part.strip()
            if part.startswith("opener="):
                out.append(part[len("opener="):])
    return out


def _greeting(trigger: str, away_s: float | None, cfg: Any) -> str:
    """Como abrir o contato (§20.4): decidido aqui, o redator só segue."""
    if trigger == gk.FIRST_OF_DAY:
        return "day"
    if trigger == gk.LONG_RETURN:
        return "warm" if (away_s or 0) >= cfg.long_return_warm_min * 60 else "light"
    return "none"


def _arrival_device(snap: dict[str, Any]) -> str | None:
    """O aparelho que está presente agora (é dele que vêm as sessões de agente)."""
    devices = snap.get("devices") or {}
    for state in ("active", "busy"):
        for device_id, st in devices.items():
            if st == state:
                return str(device_id)
    return None


async def _work_since(snap: dict[str, Any], departure: datetime, cfg: Any) -> list[dict[str, Any]]:
    """V3 (§20.5): pergunta ao Mac o que mudou nas sessões de agente desde a saída.

    A foto foi tirada lá, na saída; aqui chega só título, pasta, fonte e minutos.
    Mac fora do ar, atrasado ou sem a ação → lista vazia (o contato sai sem isso).
    """
    from core.attention.work import pick

    if cfg.work_max <= 0:
        return []
    device_id = _arrival_device(snap)
    if not device_id:
        return []
    try:
        from core.notifications.device_control import get_device_control_broadcaster

        r = await get_device_control_broadcaster().request(
            device_id, "trabalho.retomada", {"since_ms": int(departure.timestamp() * 1000)},
            timeout=cfg.work_timeout_s,
        )
    except Exception as exc:  # noqa: BLE001 — DeviceOffline/DeviceTimeout/desktop antigo
        logger.info("[attention] retomada do trabalho indisponível: %s", exc)
        return []
    if not r.get("ok"):
        logger.info("[attention] retomada do trabalho recusada pelo Mac: %s", r.get("error"))
        return []
    result = r.get("result") or {}
    return pick(result.get("sessoes"), max_n=cfg.work_max)


async def _routine_item(db: Any, user_id: UUID, snap: dict[str, Any], tz: Any) -> None:
    """Na chegada: voltou de uma rotina ``out``? Vira o item do "como foi?" (1 por rotina por dia)."""
    from core.attention import queue
    from core.presence.routine_store import check_return
    from shared.ajustes import ajustes

    arrival = snap.get("last_arrival") or {}
    at = _dt(arrival.get("ts"))
    if at is None:
        return
    win = await check_return(db, user_id, arrived_at=at, away_for_s=arrival.get("away_for_s"))
    if win is None:
        return
    key = f"routine:{win.entity_id}:{win.start.astimezone(tz).date().isoformat()}"
    if await queue.dedup_seen(db, user_id, key):
        return
    await queue.add_item(
        db, user_id, source="routine", title=win.activity, line=win.detail or "",
        urgency=ajustes().attention.urgency_routine, trigger=gk.ITEM_ARRIVAL, dedup_key=key,
        ref={"activity": win.activity, "phrase": win.phrase or None, "detail": win.detail or None,
             "entity_id": win.entity_id, "place": win.place or None},
    )
    logger.info("[attention] voltou da rotina %s (%s) — item do 'como foi?'", win.activity, win.detail or "-")


#: Turnos em que a skill oferecida no contato fica ativa na conversa.
OFFERED_SKILL_TURNS = 2


async def _arm_skill(db: Any, session: Any, name: str) -> None:
    """Ofereceu as notícias? A skill fica ATIVA na conversa por alguns turnos.

    Um "sim" não casa palavra-chave nenhuma: sem isto, a resposta à oferta chegaria
    a um turno sem ``noticias_resumo``/``player_noticias`` na mesa. É o mesmo
    mecanismo da skill grudenta do ``AIService`` (``extra_metadata.active_skill``).
    """
    try:
        sess = await db.get_conversation_session(session.id)
        if sess is None:
            return
        meta = dict(getattr(sess, "extra_metadata", None) or {})
        meta["active_skill"] = {"name": name, "turns_left": OFFERED_SKILL_TURNS}
        sess.extra_metadata = meta
        await db.update_session(sess)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[attention] skill %s não ficou ativa na conversa: %s", name, exc)


async def _open_question_hold(db: Any, user_id: UUID, items: list[dict[str, Any]], now: datetime, cfg: Any) -> str | None:
    """D1 (docs/canais-plan.md §13): uma pergunta do Neo em aberto por canal.

    Com o contato indo para o #geral, um "sim" só é inequívoco se houver UMA
    pergunta esperando. Enquanto a última pergunta de um bloco do #geral está sem
    resposta e dentro de ``open_question_min``, o porteiro segura o próximo contato
    (os itens ficam na fila). Urgente fura. Devolve o título do bloco que segura.
    """
    if not _channels_on():
        return None
    if any(int(i.get("urgency") or 0) >= cfg.urgent_threshold for i in items):
        return None
    try:
        from core.channels import GERAL
        from core.channels.router import Settings, open_question
        from core.channels.store import route_candidates

        blocks = await route_candidates(db, user_id, days=1)
        aberta = open_question(blocks, GERAL, now, Settings.from_ajustes())
    except Exception as exc:  # noqa: BLE001 — sem a leitura, não segura
        logger.warning("[attention] pergunta em aberto não avaliada: %s", exc)
        return None
    return aberta.title if aberta is not None else None


def _channels_on() -> bool:
    from shared.ajustes import ajustes

    return bool(ajustes().channels.attention_blocks)


async def _contact_session(db: Any, user_id: UUID, trigger: str, items: list[dict[str, Any]], day: Any) -> Any:
    """A sessão onde a fala do contato fica guardada.

    Com ``[channels] attention_blocks`` ligado: o bloco do #geral da chave do
    contato (``day:<dia>``, ``routine:…``, ``reminder:…``, ``arrival:<dia>``;
    docs/canais-plan.md §3.3, §4). Desligado (até o desktop mostrar os canais,
    C3): a conversa desktop mais recente, como na F3.
    """
    if _channels_on():
        from core.channels import ChannelStore, contact_block

        block = contact_block(trigger, items, day)
        sid = await ChannelStore(db).session_for(user_id, block)
        return await db.get_conversation_session(sid)
    from core.suporte.painel import sessao_do_desktop

    return await sessao_do_desktop(db, user_id)


def _links(held: list[Any]) -> list[dict[str, str]]:
    """As conversas donas do que foi segurado (uma por sessão), na ordem em que chegaram."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in held:
        payload = dict(row["payload"] or {})
        sid = str(payload.get("session_id") or "")
        if not sid or sid in seen:
            continue
        seen.add(sid)
        out.append({"session_id": sid, "title": str(payload.get("task_name") or row["title"] or "")[:120]})
    return out


def _contact_trigger(decision: gk.Decision, items: list[dict[str, Any]]) -> str:
    """O rótulo do contato: no laço, o fim do silêncio/da janela tem nome próprio."""
    if decision.trigger != gk.TICK:
        return decision.trigger
    reasons = [str(i.get("hold_reason") or "") for i in items]
    if any(r == "stealth" for r in reasons):
        return gk.MODE_EXIT
    if any(r.startswith("window:") for r in reasons):
        return gk.WINDOW_END
    return gk.TICK


async def release_if_due(db: Any, user_id: UUID, *, arrived: bool = False, cause: str = "",
                         force_trigger: str | None = None) -> UUID | None:
    """Pergunta ao porteiro e, se for para falar, manda UM contato. Devolve o id do contato."""
    from core.attention import composer as cp
    from core.attention import queue
    from core.attention.policy import PolicyStore
    from core.email_watch.island import digest_of, digest_text, is_mail_notice, presentation
    from core.notifications.delivery import MODE_ON, attention_mode, push_now
    from core.presence import turns
    from core.presence.routine_store import focus_now, today
    from core.presence.state import ACTIVE, BUSY, rules_from_settings
    from core.presence.tracker import get_tracker
    from shared.ajustes import ajustes

    if attention_mode() != MODE_ON or db is None:
        return None
    simulated = cause == "simulate"
    lock = _locks.setdefault(user_id, asyncio.Lock())
    async with lock:
        cfg = ajustes().attention
        rules = rules_from_settings()
        now = datetime.now(timezone.utc)
        now_local = now.astimezone(rules.tz)
        policy = await PolicyStore(db).load(user_id)
        snap = await get_tracker().snapshot(db, user_id, now)
        presence, busy = snap["state"], tuple(snap.get("busy") or ())
        if presence == ACTIVE:
            focus = await focus_now(db, user_id, now)
            if focus is not None:
                presence, busy = BUSY, (f"routine_focus:{focus.activity}",)

        if arrived:
            try:
                await _routine_item(db, user_id, snap, rules.tz)
            except Exception as exc:  # noqa: BLE001 — sem rotina, o contato sai igual
                logger.warning("[attention] rotina na chegada falhou: %s", exc)

        recent_rows = await queue.recent_contacts(db, user_id, since=now - timedelta(hours=24))
        past = _past(recent_rows)
        first = snap.get("first_of_day")
        greeting = gk.greeting_due(
            gk.FirstOfDay(ts=_dt(first["ts"]), late=bool(first.get("late"))) if first else None,
            past, now, tz=rules.tz, max_delay_min=cfg.greeting_max_delay_min,
        )
        arrival = snap.get("last_arrival") or {}
        last_arrival = _dt(arrival.get("ts"))
        away_s = arrival.get("away_for_s")
        long_due = arrival.get("kind") != gk.FIRST_OF_DAY and gk.long_return_due(
            last_arrival, away_s, past, now,
            min_away_min=cfg.long_return_min, max_delay_min=cfg.long_return_max_delay_min,
        )
        trigger = force_trigger or (gk.ARRIVAL if arrived else _CAUSE_TRIGGER.get(cause, gk.TICK))
        # V2 (§20.8): o que ele fazia no Mac antes de sair é assunto da volta longa.
        before = None
        work: list[dict[str, Any]] = []
        if long_due and last_arrival is not None and away_s:
            departure = last_arrival - timedelta(seconds=float(away_s))
            try:
                from core.presence.activity_store import before_leave

                before = await before_leave(db, user_id, departure)
            except Exception as exc:  # noqa: BLE001 — sem uso de app, a volta sai igual
                logger.warning("[attention] uso de apps antes da saída não lido: %s", exc)
            # V3 (§20.5): o que mudou nas sessões de agente desde a saída (pergunta ao Mac).
            work = await _work_since(snap, departure, cfg)
        rows = await queue.pending_items(db, user_id, triggers=("any", "arrival", "morning"), now=now)
        decision = gk.decide(gk.Situation(
            trigger=trigger, presence=presence, now=now, now_local=now_local, policy=policy,
            items=tuple(gk.Item.from_row(r) for r in rows), contacts=tuple(c.ts for c in past),
            busy=busy, in_turn=turns.in_turn(user_id),
            greeting_due=greeting or force_trigger == gk.FIRST_OF_DAY,
            arrived_since_contact=gk.arrived_since(last_arrival, past),
            long_return_due=long_due and force_trigger is None,
            topics=int(bool(before)) + int(bool(work)),
        ), gk.Settings.from_ajustes())
        if not decision.speak:
            log = logger.info if (arrived or simulated or decision.trigger == gk.FIRST_OF_DAY) else logger.debug
            log("[attention] sem contato (%s, gatilho %s, %d na fila)", decision.reason, decision.trigger, len(rows))
            return None

        by_id = {r["id"]: r for r in rows}
        items = [by_id[i] for i in decision.item_ids if i in by_id]
        item_ids = [i["id"] for i in items]
        contact_trigger = _contact_trigger(decision, items)

        # O botão "Simular" é teste: a pergunta em aberto (D1) não o segura, senão o
        # primeiro "Quer ouvir?" travava os testes seguintes por open_question_min (27/11).
        held_by = None if simulated else await _open_question_hold(db, user_id, items, now, cfg)
        if held_by:
            logger.info("[attention] sem contato: pergunta em aberto no #geral (\"%s\"), %d na fila", held_by, len(rows))
            return None

        held = await _held_notifications(db, item_ids)
        mail_rows = [row for row in held if is_mail_notice(row["payload"] or {})]
        mail_ids = {row["held_by"] for row in mail_rows}
        other_items = [i for i in items if i["id"] not in mail_ids]
        mail_digest = digest_of(row["payload"] for row in reversed(mail_rows)) if mail_rows else None
        mail_text = digest_text(mail_digest) if mail_digest else ""
        mail_on_contact = bool(mail_digest and not other_items)
        mode = "text" if mail_on_contact else decision.mode

        greeting = _greeting(decision.trigger, away_s, cfg)
        facts = cp.Facts(trigger=decision.trigger, now_local=now_local, mode=mode, items=other_items,
                         items_per_contact=cfg.items_per_contact, greeting=greeting,
                         opener=cp.pick_opener(greeting, _recent_openers(recent_rows), now_local),
                         recent=[str(r["text"]) for r in recent_rows[-cfg.composer_recent:] if r.get("text")]
                         if cfg.composer_recent else [])
        notes: list[str] = []
        if decision.trigger == gk.LONG_RETURN:
            facts.away_min = int((away_s or 0) // 60)
            notes.append(f"away={facts.away_min}min")
            if before:
                facts.before_leave = before
                notes.append("before_leave=" + "+".join(str(a.get("app")) for a in before.get("apps") or []))
            if work:
                from core.attention.work import note as work_note

                facts.work = work
                notes.append(work_note(work))
        if decision.trigger == gk.FIRST_OF_DAY:
            from core.attention.facts import first_name, news_today

            facts.news = await news_today(db, user_id, now, tz=rules.tz, day_starts_h=rules.day_starts_h)
            # 27/11: às 8h, a rotina do dia inteiro (cada janela, com o detalhe) e as
            # horas de ontem eram ruído. Ficam atrás de chave.
            if cfg.greeting_routine:
                facts.routine = [w.as_fact() for w in await today(db, user_id, now)]
            facts.name = await first_name(db, user_id)
            if cfg.greeting_yesterday:
                try:
                    from core.presence.activity_store import yesterday

                    facts.yesterday = await yesterday(db, user_id, now, rules.tz)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("[attention] uso de ontem não lido: %s", exc)
            # O que ficou guardado sai no popup de cada um, não no texto do bom dia
            # (§22). Em 27/11 a trava ``mentions_items`` recusou o bom dia que não
            # citava o resultado do Portwatch, e o template despejou tudo.
            facts.items = [i for i in other_items if i.get("source") == "routine"]
            notes += ["news"] * bool(facts.news) + ["yesterday"] * bool(facts.yesterday)

        llm = None
        if cfg.composer == "llm" and _ctx.get("llm_router") is not None:
            llm = cp.llm_from_router(db, _ctx["llm_router"])
        if mail_on_contact and decision.trigger != gk.FIRST_OF_DAY and not (before or work):
            text_, spoken, how = mail_text, "", "email_digest"
        else:
            text_, spoken, how = await cp.compose(facts, llm=llm, timeout_s=cfg.composer_timeout_s,
                                                  max_chars=cfg.composer_max_chars,
                                                  banned=tuple(cfg.composer_banned))
            if mail_on_contact:
                text_ = f"{text_}\n\n{mail_text}"
        # O texto cita algum item guardado? Sem item, é só conversa: cabe na ilha,
        # e o que estava guardado volta no popup de cada um.
        items_in_text = any(i.get("source") != "routine" for i in facts.items)
        from core.attention import island

        on_island = island.fit(text_, trigger=contact_trigger, items=other_items, items_in_text=items_in_text,
                               mode=mode, cfg=cfg.island, now_local=now_local, news=bool(facts.news))
        if mail_digest and not mail_on_contact and on_island:
            # Se o contato também iria à ilha (por exemplo o bom dia), reaproveita
            # a mesma apresentação, com a saudação e os links preservados no chat.
            mail_on_contact = True
            text_ = f"{text_}\n\n{mail_text}"
        if mail_on_contact:
            on_island = presentation(mail_text, digest=True)
            if on_island and facts.news:
                on_island["action"] = island.ACTION_NEWS
        if how.startswith("template") and facts.opener and decision.trigger == gk.LONG_RETURN:
            notes.append(f"opener={facts.opener}")

        reason = "; ".join(
            [("simulated; " if simulated else "") + decision.reason, f"presence={presence}", f"composer={how}"]
            + ([f"downgrade={decision.downgrade}"] if decision.downgrade else [])
            + ([f"cause={cause}"] if cause else [])
            + notes
        )
        contact_id = await queue.record_contact(
            db, user_id, trigger=contact_trigger, item_ids=item_ids, channel="text", mode=mode,
            text_=text_, decision_reason=reason,
        )

        # 1. o contato: no bloco do #geral (canais) ou na conversa aberta do desktop
        sid = ""
        try:
            atual = await _contact_session(db, user_id, contact_trigger, items, now_local.date())
            if atual is not None:
                sid = str(atual.id)
                await db.save_message(
                    session_id=atual.id, role="assistant", content=text_, user_id=user_id,
                    metadata={"source": "attention", "attention_contact_id": str(contact_id),
                              "attention_trigger": contact_trigger, "attention_mode": mode,
                              "attention_item_ids": [str(i) for i in item_ids],
                              # D5: de onde veio cada coisa, para o bloco levar até lá (C3).
                              "attention_links": _links(held)},
                )
                if facts.news:
                    await _arm_skill(db, atual, "noticias")
        except Exception as exc:  # noqa: BLE001
            logger.warning("[attention] contato fora da conversa (sessão): %s", exc)

        actions: list[dict[str, Any]] = []
        if facts.news:
            actions.append({"action_type": "attention_news", "label": "Ouvir resumo",
                            "payload": {"contact_id": str(contact_id)}, "button_style": "primary"})
        if item_ids and items_in_text:
            actions.append({"action_type": "attention_later", "label": "Depois",
                            "payload": {"contact_id": str(contact_id)}})
        payload: dict[str, Any] = {"session_id": sid, "text": text_, "kind_detail": "attention",
                                   "attention_contact_id": str(contact_id), "attention_trigger": contact_trigger}
        if mail_on_contact:
            payload["email_island_digest"] = mail_digest
        if sid and _channels_on():
            # O contato mora num bloco do #geral: o aviso leva até ele (canais-plan §9).
            payload["channel"] = "geral"
            if len(actions) < 2:  # o popup mostra dois botões
                actions.append({"action_type": "open_channel", "label": "Abrir no canal",
                                "payload": {"channel": "geral", "session_id": sid}})
        if actions:
            payload["actions"] = actions
        config = None
        if decision.muted:
            config = {"duration_ms": 12000, "position": "bottom_right", "persistent": False, "play_sound": False}
            payload["config"] = config
        if mode == "voice":
            payload["attention_voice"] = {"text": spoken, "contact_id": str(contact_id)}
        if on_island:
            payload["attention_island"] = {**on_island, "contact_id": str(contact_id)}
        notif_row = await db.create_notification(
            user_id=user_id, mission_id=None, kind="chat_message", title="Neo", body=text_, payload=payload,
        )
        msg: dict[str, Any] = {
            "id": str(notif_row.id), "user_id": str(user_id), "mission_id": "", "kind": "chat_message",
            "title": "Neo", "body": text_, "description": text_, "payload": payload,
            "created_at_unix": int(notif_row.created_at.timestamp()) if notif_row.created_at else 0,
        }
        if actions:
            msg["actions"] = actions
        if config:
            msg["config"] = config
        sent = await push_now(db, user_id, msg, broker=_ctx.get("broker"), devices=True)

        if mail_digest and not mail_on_contact:
            # Outros itens ainda podem ter botões próprios. O e-mail tem uma só
            # entrada visível e leva ao bloco do contato, com links para as caixas.
            mail_payload = {
                "session_id": sid, "text": mail_text, "kind_detail": "email_watch_digest",
                "email_island_digest": mail_digest,
                "attention_island": presentation(mail_text, digest=True),
            }
            if sid and payload.get("channel"):
                mail_payload["channel"] = payload["channel"]
                mail_payload["actions"] = [
                    {"action_type": "open_channel", "label": "Abrir no canal",
                     "payload": {"channel": payload["channel"], "session_id": sid}},
                ]
            mail_row = await db.create_notification(
                user_id=user_id, mission_id=None, kind="job_update",
                title="Resumo de e-mails", body=mail_text, payload=mail_payload,
            )
            await push_now(db, user_id, _as_message({
                "id": mail_row.id, "user_id": user_id, "mission_id": None,
                "kind": "job_update", "title": "Resumo de e-mails", "body": mail_text,
                "payload": mail_payload, "created_at": mail_row.created_at,
            }, quiet=False), devices=True)

        # 2 e 3. o que foi segurado: em silêncio, salvo o que ainda espera decisão
        cls_by_item = {i["id"]: i.get("notification_class") for i in items}
        non_mail = [row for row in held if row["held_by"] not in mail_ids]
        popup = await _popup_rows(db, non_mail, cls_by_item)
        if not items_in_text:
            # O contato não citou os itens: cada um volta com o próprio popup.
            popup |= _own_popups(non_mail, cfg.items_per_contact)
        for row in held:
            await push_now(db, user_id, _as_message(row, quiet=str(row["id"]) not in popup),
                           broker=None, devices=True)

        await queue.mark_delivered(db, item_ids, contact_id=contact_id, channel="text", now=now)
        logger.info(
            "[attention] contato %s (%s, %s%s, %s): %d item(ns), %d notificação(ões) segurada(s), %d aparelho(s)",
            contact_id, contact_trigger, mode, ", mudo" if decision.muted else "", how,
            len(items), len(held), sent,
        )
        return contact_id


async def tick(db: Any) -> None:
    """Uma passada do laço: expira itens e pergunta ao porteiro por quem pode ter algo a dizer."""
    from core.attention import queue

    expired = await queue.expire(db)
    if expired:
        logger.info("[attention] %d item(ns) expirado(s)", expired)
    for user_id in await queue.users_to_attend(db):
        try:
            await release_if_due(db, user_id, cause="tick")
        except Exception as exc:  # noqa: BLE001
            logger.warning("[attention] entrega de %s falhou: %s", user_id, exc)


def spawn(db: Any, user_id: UUID | None, *, arrived: bool = False, cause: str = "") -> None:
    """``release_if_due`` em segundo plano (quem chama não espera a entrega)."""
    from core.notifications.delivery import MODE_ON, attention_mode

    if user_id is None or db is None or attention_mode() != MODE_ON:
        return

    async def _run() -> None:
        try:
            await release_if_due(db, user_id, arrived=arrived, cause=cause)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[attention] contato (%s) falhou: %s", cause or "?", exc)

    try:
        asyncio.get_running_loop().create_task(_run())
    except RuntimeError:
        pass


async def attention_loop(db: Any) -> None:
    """Laço da fila: a cada ``[attention].tick_s``. Cancelado no shutdown."""
    from core.notifications.delivery import MODE_OFF, attention_mode
    from shared.ajustes import ajustes

    logger.info("[attention] laço da fila ligado")
    while True:
        try:
            if attention_mode() != MODE_OFF:
                await tick(db)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("[attention] passada do laço falhou: %s", exc)
        await asyncio.sleep(ajustes().attention.tick_s)
