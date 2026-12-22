"""O runner da etapa: roda a filha até um estado em que dá para entregar (§4.5).

O job (`kind = "bot_step"`) é do PAI: quando ele termina, o dispatcher grava a
entrega em camadas no bloco e publica o `chat_message`. O trabalho roda na
sessão filha, com `metadata.source = "bot_step"` (o modo de turno do §4.3).

Roda FORA do semáforo do JobManager: a etapa espera os jobs da própria filha
(um `neo_bash` adotado, um `deep_read`), e segurar uma das 3 vagas enquanto
espera podia travar tudo com três filhas esperando.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from typing import Any
from uuid import UUID

from core.bots.self import BOT, SERVICE, SOURCE, completion, relay, store
from core.bots.self.envelope import Answer

logger = logging.getLogger(__name__)


def _not_conclusion() -> tuple[str, ...]:
    """As frases do orquestrador que fecham turno sem ser conclusão."""
    try:
        from modules.desktop.ai_service import (
            _CYCLE_CLOSING_MESSAGE,
            TURN_FAILED_NO_CREDIT,
            TURN_FAILED_REPLY,
        )

        return (*_CYCLE_CLOSING_MESSAGE.values(), TURN_FAILED_REPLY, TURN_FAILED_NO_CREDIT)
    except Exception:  # noqa: BLE001 — os começos do `completion` ainda cobrem o comum
        return ()


async def _turn(ai_service: Any, job: Any, child: UUID, text: str, spec: dict[str, Any],
                deadline: float) -> completion.TurnEnd:
    """Um turno inteiro na filha. Mede como ele acabou; não decide nada."""
    metadata: dict[str, Any] = {
        "source": SOURCE,
        "unattended": True,
        "client": SERVICE,
        "force_intent": "DIRECT_RESPONSE",
        "bot": BOT,
        "bot_run_id": spec.get("run_id"),
        "bot_step_id": spec.get("step_id"),
        "bot_job_id": str(job.id),
        "bot_kit": spec.get("kit") or "document",
    }
    if spec.get("model"):
        metadata["model"] = spec["model"]
    final: str | None = None
    pendente: str | None = None

    async def consumir() -> None:
        nonlocal final, pendente
        async for resp in ai_service.process_user_input(
            user_message=text, session_id=child, user_id=job.user_id, service=SERVICE, metadata=metadata,
        ):
            pedido = getattr(resp, "tool_request", None) or getattr(resp, "command_request", None)
            if pedido and not getattr(resp, "is_final", False):
                pendente = str((pedido or {}).get("name") if isinstance(pedido, dict) else pedido)[:120]
            if getattr(resp, "is_final", False):
                final = resp.message

    restante = max(5.0, deadline - time.monotonic())
    try:
        await asyncio.wait_for(consumir(), timeout=restante)
    except asyncio.TimeoutError:
        return completion.TurnEnd(final_text=final, timed_out=True, not_conclusion=_not_conclusion())
    return completion.TurnEnd(final_text=final, pending_client=pendente if not final else None,
                              not_conclusion=_not_conclusion())


async def _progress(db: Any, job: Any, note: str) -> None:
    try:
        await db.update_agent_job(job.id, progress_note=note[:500], heartbeat_at=datetime.utcnow())
    except Exception:  # noqa: BLE001
        pass


async def _files_meta(db: Any, user_id: Any, files: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Os arquivos do envelope no formato do `msg_metadata.files` do turno (botão de download)."""
    if not files:
        return []
    donos = await store.owned_files(db, user_id, [f["file_id"] for f in files])
    saida = []
    for f in files:
        info = donos.get(f["file_id"])
        if info is None:
            continue
        saida.append({"file_id": f["file_id"], "name": f.get("name") or info["name"],
                      "size_bytes": info["size_bytes"]})
    return saida


async def _ledger_parent(ai_service: Any, user_id: Any, parent: UUID, files: list[dict[str, Any]],
                         child: UUID) -> None:
    """O arquivo da filha entra em "ARQUIVOS DESTA CONVERSA" do pai (é o que ele vai pedir depois)."""
    ledger = getattr(ai_service, "_file_ledger", None)
    if ledger is None:
        return
    for f in files:
        try:
            await ledger.record(user_id=user_id, session_id=parent, action="saved", name=f.get("name") or "",
                                file_id=f["file_id"], size_bytes=f.get("size_bytes"),
                                note=f"feito à parte (sessão {child})")
        except Exception as exc:  # noqa: BLE001
            logger.warning("[delegation] ledger do pai não registrou %s: %s", f.get("file_id"), exc)


async def _learn(ai_service: Any, *, user_id: Any, literal: str, resposta: str) -> None:
    """A extração de preferência roda UMA vez, com o que ele disse e o que voltou.

    O turno da filha não aprende (o texto dela é o briefing, não ele falando), e o
    pai não chegou a rodar o cérebro. Sem isto, o pedido delegado não ensinava nada.
    """
    prefs = getattr(ai_service, "preferences", None)
    if prefs is None or not literal.strip() or not resposta.strip():
        return
    try:
        await prefs.extract_and_save(user_message=literal, assistant_response=resposta, user_id=user_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[delegation] extração de preferência do pedido delegado falhou: %s", exc)


def build_bot_step_runner(*, db: Any, ai_service: Any) -> Any:
    """`async (job) -> terminal`, no contrato dos outros runners do JobManager."""

    async def run(job: Any) -> dict[str, Any]:
        from shared.ajustes import ajustes

        cfg = ajustes().delegation
        dcfg = ajustes().delivery
        spec = job.spec_json or {}
        step_id = str(spec.get("step_id") or "")
        title = str(spec.get("title") or job.title or "tarefa à parte")
        try:
            child = UUID(str(spec.get("child_session_id")))
        except ValueError:
            return {"status": "failed", "result_summary": "Etapa sem sessão filha."}
        step = await store.get_step(db, step_id) if step_id else None
        if step is None:
            return {"status": "failed", "result_summary": "Etapa não encontrada."}
        parent = step["origin_session_id"]
        inicio = datetime.utcnow()
        deadline = time.monotonic() + cfg.step_timeout_s
        await store.set_status(db, step_id, "running")
        await _progress(db, job, f"à parte: {title}")

        texto = str(spec.get("child_message") or "")
        nudges = rodadas = 0
        acao = completion.FAILED
        motivo = ""
        while True:
            end = await _turn(ai_service, job, child, texto, spec, deadline)
            rodadas += 1
            if end.pending_client:
                motivo = f"a tarefa pediu uma ação na máquina do usuário ({end.pending_client})"
            while True:
                abertos = await store.open_child_jobs(db, child, exclude=job.id)
                atual = await store.get_step(db, step_id) or {}
                entregue = Answer.from_dict(atual.get("output")) is not None
                arquivos = await store.child_files_since(db, child, inicio)
                acao = completion.decide(end=end, open_jobs=len(abertos), delivered=entregue, nudges=nudges,
                                         nudge_max=cfg.nudge_max, has_partial=end.normal or bool(arquivos))
                if acao != completion.WAIT:
                    break
                if time.monotonic() > deadline:
                    acao = completion.PARTIAL if (end.normal or arquivos) else completion.FAILED
                    motivo = motivo or "passou do prazo esperando o trabalho em segundo plano"
                    break
                await store.set_status(db, step_id, "waiting")
                await _progress(db, job, "esperando: " + ", ".join(j["title"] or j["kind"] for j in abertos[:2]))
                await asyncio.sleep(cfg.quiet_poll_s)
            if acao == completion.NUDGE and time.monotonic() < deadline:
                nudges += 1
                texto = completion.NUDGE_TEXT
                await store.set_status(db, step_id, "running")
                await _progress(db, job, "cobrando a entrega")
                logger.info("[delegation] etapa %s sem step_deliver: cobrança %d", step_id[:8], nudges)
                continue
            if acao == completion.NUDGE:
                acao = completion.PARTIAL
            break

        inferida = False
        if acao == completion.DELIVER:
            answer = Answer.from_dict((await store.get_step(db, step_id) or {}).get("output"))
        else:
            answer = None
        if answer is None and acao in (completion.PARTIAL, completion.DELIVER):
            inferida = True
            ultima = await store.last_child_reply(db, child, inicio) or ""
            arquivos = await store.child_files_since(db, child, inicio)
            answer = Answer(conclusion=f"Entrega parcial: {title}.", text=ultima, files=arquivos[-10:],
                            status="partial")
        if answer is None:
            answer = Answer(conclusion=f"Não consegui terminar à parte: {title}.",
                            text=(motivo or "a tarefa à parte terminou sem resultado") + ".", status="failed")

        files_meta = await _files_meta(db, job.user_id, answer.files)
        catalog = getattr(ai_service, "file_store", None)
        if catalog is not None:
            from core.composition.publication import screen_catalog_delivery

            text, files_meta, _ = await screen_catalog_delivery(catalog, job.user_id, answer.text, files_meta)
            allowed = {item["file_id"] for item in files_meta}
            answer = Answer(
                conclusion=answer.conclusion, text=text,
                files=[item for item in answer.files if item["file_id"] in allowed], status=answer.status,
            )
        entrega = relay.entrega(answer, title=title, child_session_id=str(child), step_id=step_id,
                                conclusion_max_chars=dcfg.conclusion_max_chars,
                                text_max_chars=cfg.relay_max_chars, inferred=inferida)
        falhou = answer.status == "failed"
        await store.set_status(db, step_id, "failed" if falhou else "delivered", rounds=rodadas,
                               output=answer.as_dict(), error=motivo or None)
        await _ledger_parent(ai_service, job.user_id, parent, files_meta, child)
        if not falhou:
            await _learn(ai_service, user_id=job.user_id, literal=str(step.get("input", {}).get("text") or ""),
                         resposta="\n\n".join(p for p in (answer.conclusion, answer.text) if p))
        logger.info("[delegation] etapa %s → %s (%d turno(s), %d cobrança(s), %d arquivo(s)%s)", step_id[:8],
                    answer.status, rodadas, nudges, len(files_meta), ", inferida" if inferida else "")

        meta = dict(job.extra_metadata or {})
        meta["entrega"] = entrega
        if files_meta:
            meta["files"] = files_meta
        meta["bot_step"] = {"run_id": spec.get("run_id"), "step_id": step_id, "child_session_id": str(child),
                            "title": title, "status": answer.status, "inferred": inferida}
        return {
            "status": "failed" if falhou else "completed",
            "result_summary": entrega["conclusao"],
            "extra_metadata": meta,
        }

    return run
