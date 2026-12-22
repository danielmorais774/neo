"""Banco da sessão filha: `bot_run`, `bot_step`, a sessão `neo-bot-step` e o job.

SQL cru (como `core/channels/store.py`): o model `ConversationSession` não precisa
saber de nada disto. Tudo recebe o `db` (`AsyncPostgresClient`).
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from core.bots.self import BOT, JOB_KIND, SERVICE
from core.bots.self.brief import ParentMessage

logger = logging.getLogger(__name__)

#: Etapa viva: a porta não abre outra acima de `max_running_per_user`.
LIVE_STATUSES = ("ready", "running", "waiting")


def _t(sql: str) -> Any:
    from sqlalchemy import text

    return text(sql)


@dataclass(frozen=True)
class Created:
    run_id: UUID
    step_id: UUID
    child_session_id: UUID
    job_id: UUID


async def running_count(db: Any, user_id: UUID | None) -> int:
    async with db.get_session() as s:
        row = (await s.execute(
            _t("SELECT count(*) FROM bot_step st JOIN bot_run r ON r.id = st.run_id "
               "WHERE r.user_id IS NOT DISTINCT FROM :u AND st.status = ANY(:live)"),
            {"u": user_id, "live": list(LIVE_STATUSES)},
        )).first()
    return int(row[0] or 0) if row else 0


async def create(
    db: Any,
    *,
    user_id: UUID | None,
    parent_session_id: UUID,
    origin_message_id: UUID | None,
    text: str,
    title: str,
    brief_input: dict[str, Any],
    child_message: str,
    kit: str,
    model: str | None,
    channel: str | None,
) -> Created:
    """A corrida, a etapa, a sessão filha e o job, nesta ordem (o job é o último: é ele que roda)."""
    from db.models.agent_job import AgentJob

    run_id, step_id, child_id = uuid4(), uuid4(), uuid4()
    meta = {"run_id": str(run_id), "step_id": str(step_id), "parent_session_id": str(parent_session_id),
            "bot": BOT, "title": title, "bot_step": True}
    async with db.get_session() as s:
        await s.execute(
            _t("INSERT INTO bot_run (id, user_id, origin_session_id, origin_message_id, text, status) "
               "VALUES (:id, :u, :p, :m, :t, 'running')"),
            {"id": run_id, "u": user_id, "p": parent_session_id, "m": origin_message_id, "t": text},
        )
        await s.execute(
            _t("INSERT INTO conversation_session (id, user_id, service, status, message_count, started_at, "
               "last_activity_at, session_metadata, topic_summary) "
               "VALUES (:id, :u, :svc, 'active', 0, now(), now(), CAST(:m AS jsonb), :title)"),
            {"id": child_id, "u": user_id, "svc": SERVICE, "m": json.dumps(meta, ensure_ascii=False),
             "title": f"À parte: {title}"[:500]},
        )
        await s.execute(
            _t("INSERT INTO bot_step (id, run_id, key, bot, kind, title, session_id, input, status) "
               "VALUES (:id, :r, 'main', :bot, 'bot', :title, :sid, CAST(:inp AS jsonb), 'ready')"),
            {"id": step_id, "r": run_id, "bot": BOT, "title": title, "sid": child_id,
             "inp": json.dumps(brief_input, ensure_ascii=False, default=str)},
        )
        await s.commit()
    job = await db.create_agent_job(
        AgentJob(
            user_id=user_id,
            # O job é do PAI: o dispatcher entrega na sessão de origem (o bloco).
            session_id=parent_session_id,
            kind=JOB_KIND,
            title=f"À parte: {title}"[:256],
            spec_json={
                "run_id": str(run_id), "step_id": str(step_id), "child_session_id": str(child_id),
                "child_message": child_message, "title": title, "kit": kit, "model": model,
                "channel": channel,
            },
            status="queued",
            notify_policy="chat",
        )
    )
    async with db.get_session() as s:
        await s.execute(_t("UPDATE bot_step SET job_id = :j WHERE id = :id"), {"j": job.id, "id": step_id})
        await s.commit()
    return Created(run_id=run_id, step_id=step_id, child_session_id=child_id, job_id=job.id)


async def get_step(db: Any, step_id: UUID | str) -> dict[str, Any] | None:
    async with db.get_session() as s:
        row = (await s.execute(
            _t("SELECT st.*, r.user_id, r.origin_session_id FROM bot_step st JOIN bot_run r ON r.id = st.run_id "
               "WHERE st.id = :id"),
            {"id": UUID(str(step_id))},
        )).mappings().first()
    if not row:
        return None
    out = dict(row)
    # JSONB por SQL cru pode chegar como texto, conforme o driver.
    for chave in ("input", "output"):
        if isinstance(out.get(chave), str):
            try:
                out[chave] = json.loads(out[chave])
            except ValueError:
                out[chave] = None
    return out


async def set_status(db: Any, step_id: UUID | str, status: str, *, error: str | None = None,
                     rounds: int | None = None, output: dict[str, Any] | None = None) -> bool:
    """Troca o estado. Terminal (`delivered`, `failed`, `cancelled`) só sai de um estado vivo: uma vez."""
    terminal = status in ("delivered", "failed", "cancelled")
    sets = ["status = :st"]
    params: dict[str, Any] = {"id": UUID(str(step_id)), "st": status, "live": list(LIVE_STATUSES)}
    if error is not None:
        sets.append("error = :err")
        params["err"] = error[:2000]
    if rounds is not None:
        sets.append("rounds = :rounds")
        params["rounds"] = rounds
    if output is not None:
        sets.append("output = CAST(:out AS jsonb)")
        params["out"] = json.dumps(output, ensure_ascii=False)
    if terminal:
        sets.append("finished_at = now()")
    async with db.get_session() as s:
        res = await s.execute(
            _t(f"UPDATE bot_step SET {', '.join(sets)} WHERE id = :id AND status = ANY(:live)"), params,
        )
        if terminal and res.rowcount:
            await s.execute(
                _t("UPDATE bot_run SET status = :rs, finished_at = now() WHERE id = "
                   "(SELECT run_id FROM bot_step WHERE id = :id)"),
                {"id": params["id"], "rs": "answered" if status == "delivered" else status},
            )
        await s.commit()
    return bool(res.rowcount)


async def record_answer(db: Any, step_id: UUID | str, answer: dict[str, Any]) -> bool:
    """O `step_deliver` grava o envelope. A etapa só fecha pelo runner (§4.5)."""
    async with db.get_session() as s:
        res = await s.execute(
            _t("UPDATE bot_step SET output = CAST(:o AS jsonb) WHERE id = :id AND status = ANY(:live)"),
            {"id": UUID(str(step_id)), "o": json.dumps(answer, ensure_ascii=False), "live": list(LIVE_STATUSES)},
        )
        await s.commit()
    return bool(res.rowcount)


async def open_child_jobs(db: Any, child_session_id: UUID, *, exclude: UUID | None = None) -> list[dict[str, str]]:
    """Jobs da filha fora de estado terminal (o resultado deles cai na filha)."""
    from db.models.agent_job import TERMINAL_STATUSES

    async with db.get_session() as s:
        rows = (await s.execute(
            _t("SELECT id, title, kind FROM agent_job WHERE session_id = :sid AND NOT (status = ANY(:term)) "
               "AND (CAST(:ex AS uuid) IS NULL OR id <> CAST(:ex AS uuid)) ORDER BY created_at"),
            {"sid": child_session_id, "term": list(TERMINAL_STATUSES), "ex": exclude},
        )).mappings().all()
    return [{"id": str(r["id"]), "title": str(r["title"] or ""), "kind": str(r["kind"] or "")} for r in rows]


async def child_files_since(db: Any, child_session_id: UUID, since: datetime) -> list[dict[str, str]]:
    async with db.get_session() as s:
        rows = (await s.execute(
            _t("SELECT id, name FROM stored_file WHERE session_id = :sid AND created_at >= :since "
               "ORDER BY created_at"),
            {"sid": child_session_id, "since": since},
        )).mappings().all()
    return [{"file_id": str(r["id"]), "name": str(r["name"] or "")} for r in rows]


async def owned_files(db: Any, user_id: UUID | None, file_ids: list[str]) -> dict[str, dict[str, Any]]:
    """`file_id → {name, size_bytes, sha256}` dos que existem e são dele (ou sem dono)."""
    ids = []
    for f in file_ids:
        try:
            ids.append(UUID(str(f)))
        except ValueError:
            continue
    if not ids:
        return {}
    async with db.get_session() as s:
        rows = (await s.execute(
            _t("SELECT id, name, size_bytes, sha256 FROM stored_file WHERE id = ANY(:ids) "
               "AND (user_id IS NULL OR user_id IS NOT DISTINCT FROM :u)"),
            {"ids": ids, "u": user_id},
        )).mappings().all()
    return {str(r["id"]): {"name": r["name"], "size_bytes": r["size_bytes"], "sha256": r["sha256"]} for r in rows}


async def last_child_reply(db: Any, child_session_id: UUID, since: datetime) -> str | None:
    async with db.get_session() as s:
        row = (await s.execute(
            _t("SELECT content FROM conversation_message WHERE session_id = :sid AND role = 'assistant' "
               "AND created_at >= :since ORDER BY created_at DESC LIMIT 1"),
            {"sid": child_session_id, "since": since},
        )).first()
    return str(row[0]) if row and row[0] else None


# ── o que o planejador do briefing lê do pai ───────────────────────────


def _pm(r: Any) -> ParentMessage:
    return ParentMessage(id=str(r["id"]), role=str(r["role"]), text=str(r["content"] or ""),
                         created_at=r["created_at"])


async def parent_window(db: Any, parent_session_id: UUID, *, limit: int, exclude_id: UUID | None) -> list[ParentMessage]:
    if limit <= 0:
        return []
    async with db.get_session() as s:
        rows = (await s.execute(
            _t("SELECT id, role, content, created_at FROM conversation_message WHERE session_id = :sid "
               "AND role IN ('user', 'assistant') AND content <> '' "
               "AND (CAST(:ex AS uuid) IS NULL OR id <> CAST(:ex AS uuid)) "
               "ORDER BY created_at DESC LIMIT :n"),
            {"sid": parent_session_id, "ex": exclude_id, "n": limit},
        )).mappings().all()
    return [_pm(r) for r in reversed(rows)]


_PALAVRA = re.compile(r"[A-Za-zÀ-ÿ]{5,}")


async def parent_search(db: Any, parent_session_id: UUID, text: str, *, limit: int,
                        exclude_ids: set[str]) -> list[ParentMessage]:
    """Mensagens mais antigas do pai que citam as palavras do pedido (o "antes" fora da janela)."""
    palavras = list(dict.fromkeys(w.lower() for w in _PALAVRA.findall(text or "")))[:8]
    if limit <= 0 or not palavras:
        return []
    consulta = " | ".join(palavras)
    try:
        async with db.get_session() as s:
            rows = (await s.execute(
                _t("SELECT id, role, content, created_at, ts_rank(content_tsv, q) AS rank "
                   "FROM conversation_message, to_tsquery('portuguese', :q) q "
                   "WHERE session_id = :sid AND role IN ('user', 'assistant') AND content_tsv @@ q "
                   "ORDER BY rank DESC, created_at DESC LIMIT :n"),
                {"sid": parent_session_id, "q": consulta, "n": limit + len(exclude_ids)},
            )).mappings().all()
    except Exception as exc:  # noqa: BLE001 — sem a busca, a janela basta
        logger.warning("[delegation] busca no pai falhou: %s", exc)
        return []
    return [_pm(r) for r in rows if str(r["id"]) not in exclude_ids][:limit]


async def messages_by_ids(db: Any, ids: list[str]) -> list[ParentMessage]:
    uuids = []
    for i in ids:
        try:
            uuids.append(UUID(str(i)))
        except ValueError:
            continue
    if not uuids:
        return []
    async with db.get_session() as s:
        rows = (await s.execute(
            _t("SELECT id, role, content, created_at FROM conversation_message WHERE id = ANY(:ids) "
               "ORDER BY created_at"),
            {"ids": uuids},
        )).mappings().all()
    return [_pm(r) for r in rows]


async def parent_files(db: Any, parent_session_id: UUID, *, limit: int = 20) -> list[dict[str, str]]:
    async with db.get_session() as s:
        rows = (await s.execute(
            _t("SELECT DISTINCT ON (fl.file_id) fl.file_id, fl.name FROM file_link fl "
               "WHERE fl.session_id = :sid AND fl.file_id IS NOT NULL "
               "ORDER BY fl.file_id, fl.created_at DESC LIMIT :n"),
            {"sid": parent_session_id, "n": limit},
        )).mappings().all()
    return [{"file_id": str(r["file_id"]), "name": str(r["name"] or "")} for r in rows]


async def mark_user_message(db: Any, message_id: UUID | None, key: str, value: dict[str, Any]) -> None:
    """Grava a decisão da porta na mensagem dele (`msg_metadata.delegate`), a medida da S4."""
    if message_id is None:
        return
    try:
        async with db.get_session() as s:
            await s.execute(
                _t("UPDATE conversation_message SET msg_metadata = "
                   "COALESCE(msg_metadata, '{}'::jsonb) || jsonb_build_object(CAST(:k AS text), CAST(:v AS jsonb)) "
                   "WHERE id = :id"),
                {"id": message_id, "k": key, "v": json.dumps(value, ensure_ascii=False, default=str)},
            )
            await s.commit()
    except Exception as exc:  # noqa: BLE001 — medida, nunca derruba o turno
        logger.warning("[delegation] decisão não gravada na mensagem %s: %s", message_id, exc)
