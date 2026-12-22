"""Gradual intake for the Claude tools while the previous jobs finish."""

from pathlib import PurePosixPath
from uuid import NAMESPACE_URL, UUID, uuid5

from core.authority import PRINCIPAL_ADMIN, current_authority
from core.crew import rooms
from core.crew.execution import ExecutionStore, configured_owner
from core.crew.store import TaskConflict
from core.zion.cliente import ClienteZion, ZionIndisponivel, ZionRecusou

CLAUDE_ORIGINS = ("claude_task", "claude_reply", "claude_enviar")


def _matches(repo, folder):
    path = PurePosixPath(repo["path"])
    if folder.startswith("~/") and path.parts[:2] == ("/", "Users") and len(path.parts) > 3:
        return PurePosixPath(folder[2:]) == PurePosixPath(*path.parts[3:])
    return folder == repo["name"] or PurePosixPath(folder) == path


def _request(args):
    question = args["objetivo"].strip() if isinstance(args.get("objetivo"), str) else ""
    context = args.get("contexto")
    items = args.get("entregaveis")
    if isinstance(context, str) and context.strip():
        question += f"\n\nContexto fornecido pelo dono\n{context.strip()}"
    if isinstance(items, list):
        output = [item.strip() for item in items[:20] if isinstance(item, str) and item.strip()]
        if output:
            question += "\n\nEntregáveis\n" + "\n".join(f"- {item}" for item in output)
    return question


def _result(task, created):
    proposed = task["status"] == "proposed"
    return {
        "ok": True, "crew_task_id": str(task["id"]), "status": task["status"], "reused": not created,
        "note": ("A proposta está na Oficina. Peça ao dono que confira a base e aprove no cartão."
                 if proposed else "A Oficina já tem este pedido. Consulte o estado e o resultado no cartão."),
    }


def _trusted(user_id):
    authority = current_authority()
    return (authority is not None and authority.principal == PRINCIPAL_ADMIN
            and not authority.tainted and authority.user_id == user_id)


def _submission(user_id, turn, operation, fallback):
    return uuid5(NAMESPACE_URL, f"neo:crew:{user_id}:{turn or fallback}:{operation}")


async def propose_task(db, cfg, user_id, turn, tool_call_id, args):
    if not cfg.crew.enabled or user_id is None or await configured_owner(db, cfg.crew) != user_id:
        return None
    store = ExecutionStore(db, user_id)
    submission = _submission(user_id, turn, "claude_task", tool_call_id)
    if _trusted(user_id):
        existing = await store._list("""
            SELECT id, status FROM crew_task WHERE user_id = :user_id
                AND submission_id = :submission AND origin = 'claude_task'
        """, submission=submission)
        if existing:
            return _result(existing[0], False)
    folder = args.get("pasta")
    if (not cfg.crew.claude_task_pilot_enabled or not isinstance(folder, str)
            or not folder.strip() or args.get("then") or args.get("modelo")
            or str(args.get("onde") or "auto").strip().lower() not in ("auto", "local")):
        return None
    if not _trusted(user_id):
        return {"ok": False, "error": "A proposta da Oficina exige um pedido do dono em turno limpo."}
    if not isinstance(args.get("objetivo"), str) or not args["objetivo"].strip():
        return {"ok": False, "error": "Informe o que o Claude deve entregar."}
    zion = ClienteZion(cfg.zion.url, timeout_s=cfg.zion.timeout_s)
    try:
        catalog = await rooms.domains(zion, cfg.crew.room_skip_domains)
        candidates = [(domain["slug"], repo) for domain in catalog for repo in domain["repos"]
                      if _matches(repo, folder.strip())]
        if not candidates:
            return None  # A pasta fora do piloto continua no caminho anterior.
        if len(candidates) != 1:
            raise ValueError("Mais de um repositório corresponde à pasta. Informe a raiz Git exata.")
        domain, repo = candidates[0]
        if cfg.crew.claude_task_pilot_domains and domain not in cfg.crew.claude_task_pilot_domains:
            return None
        room = next((room for room in await store.rooms() if room["zion_domain"] == domain), None)
        if room is None or room["settings"].get("read_only"):
            raise ValueError("Abra a Oficina no Mac para confirmar a sala e o repositório.")
        claude = next((agent for agent in await store.agents() if agent["provider"] == "claude"
                       and agent["enabled"]), None)
        if claude is None:
            raise ValueError("O Claude precisa estar habilitado na sala.")
        request = _request(args)
        if len(request) > 20_000:
            raise ValueError("O pedido da Oficina passa de 20.000 caracteres.")
        task, created = await store.propose(
            room, agent_id=claude["id"], submission_id=submission,
            request=request, trust="owner", max_tasks=cfg.crew.auto_assign_max_per_root,
            requested_repo=repo["name"], origin="claude_task",
        )
        return _result(task, created)
    except (ZionIndisponivel, ZionRecusou):
        return {"ok": False, "error": "O Zion está indisponível para conferir o repositório da proposta."}
    except (ValueError, TaskConflict) as exc:
        return {"ok": False, "error": str(exc)}


async def propose_continuation(db, cfg, user_id, turn, tool_call_id, args, *, via_session=False):
    if not cfg.crew.enabled or user_id is None:
        return None
    try:
        ref = UUID(str(args.get("sessao" if via_session else "job_id")).strip())
    except ValueError:
        return None
    if await configured_owner(db, cfg.crew) != user_id:
        return None
    store = ExecutionStore(db, user_id)
    if via_session:
        # Only sessions recorded by the pilot qualify. Existing personal
        # sessions and their workspaces stay on the interactive path.
        rows = await store._list("""
            SELECT t.id FROM crew_task t
            JOIN crew_assignment a ON (a.user_id, a.task_id, a.revision) = (t.user_id, t.id, t.revision)
            WHERE t.user_id = :user_id AND t.origin = ANY(CAST(:origins AS text[]))
                AND a.provider_session_id = :provider AND t.trust = 'owner'
            ORDER BY a.ended_at DESC NULLS LAST, a.id LIMIT 1
        """, origins=list(CLAUDE_ORIGINS), provider=str(ref))
        if not rows:
            return None
        ref = rows[0]["id"]
    source = await store.task(ref)
    if source is None or source["origin"] not in CLAUDE_ORIGINS or source["trust"] != "owner":
        return None
    body = args.get("pedido" if via_session else "mensagem")
    if not _trusted(user_id):
        return {"ok": False, "error": "A retomada exige um pedido do dono em turno limpo."}
    if not isinstance(body, str) or not body.strip() or len(body.strip()) > 20_000:
        return {"ok": False, "error": "Informe a mensagem para o Claude em até 20.000 caracteres."}
    if args.get("liberar") or args.get("interromper"):
        return {"ok": False, "error": "Use o cartão da Oficina para responder pedidos de permissão ou parar a corrida."}
    run = await store.assignment(ref, internal=True)
    if source["status"] != "delivered" or not run or not run["zion_session_id"] or not source["requested_repo"]:
        return {"ok": False, "error": "Retome pelo cartão após a entrega confirmada da sessão na Oficina."}
    zion = ClienteZion(cfg.zion.url, timeout_s=cfg.zion.timeout_s)
    try:
        target = await rooms.resumable(zion, source["zion_domain"], run["zion_session_id"], require_host=True)
        if target["provider"] != "claude":
            raise ValueError("O provider da sessão mudou.")
        if target["task"]:
            linked = await zion.chamar("record_get", {"id": target["task"]})
            if linked.get("domain") != source["zion_domain"]:
                raise ValueError("A tarefa da sessão não pertence à sala.")
            rooms.check_lease(linked, owner=target["id"])
        room = await store.room(source["room_id"])
        if room is None:
            raise ValueError("Sala da Oficina indisponível.")
        origin = "claude_enviar" if via_session else "claude_reply"
        task, created = await store.propose(
            room, agent_id=source["owner_agent_id"],
            submission_id=_submission(user_id, turn, origin, tool_call_id),
            request=body.strip(), trust="owner", max_tasks=cfg.crew.auto_assign_max_per_root,
            recipe="resume", zion_refs=[target["id"]], requested_repo=source["requested_repo"], origin=origin,
        )
        return _result(task, created)
    except (ZionIndisponivel, ZionRecusou):
        return {"ok": False, "error": "O Zion está indisponível para conferir a retomada."}
    except (ValueError, TaskConflict) as exc:
        return {"ok": False, "error": str(exc)}
