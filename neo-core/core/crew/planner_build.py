"""Execução da implementação da Oficina a partir de um plano pronto.

Cada objetivo tem um único filho e um worktree. Cada tentativa (escrever, testar, revisar ou
corrigir) tem sua própria autorização. O agendador só avança com o recibo da tentativa anterior.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid5

import asyncpg
from sqlalchemy import text

from core.crew import bot_access, coordinator_work, planner_guard as guard, planner_migration as migration, planner_run as run, work_details, workspace
from core.crew.execution import HASH, PROTOCOL, SHA, IN_PROGRESS, TaskConflict, approval_hash, valid_external_checks
from core.crew.stage import StageStore
from core.notifications.device_control import DeviceOffline, DeviceTimeout
from shared.ajustes import ajustes

RECIPE = "planner_build"
PHASE = "implementacao"
LABELS = {
    "build": "Implementação no worktree isolado",
    "verify": "Testes do commit",
    "review": "Revisão independente",
    "correct": "Correção no worktree isolado",
}
BUILD_REQUEST = ("Pedido do dono:\n{pedido}\n\nRevisão do objetivo:\n{objetivo_revisado}\n\n"
                 "{acordo_e_plano}")
REVIEW_TESTS = ("\n\nEvidências registradas pelo Core para o commit {sha}: "
                "a suíte isolada do Mac confirmou {testes} comandos de teste com saída 0.")
EXTERNAL_EFFECTS = {
    migration.EFFECT: "aplicar a migração",
    "git.integrate": "integrar na árvore principal",
    "publish": "publicar",
    "deploy": "fazer deploy",
}


async def _attempts(session, params, child):
    result = await session.execute(text("""
        SELECT id, agent_id, attempt, payload, status, result, stop_requested, started_at, deadline
        FROM crew_assignment WHERE user_id = :user_id AND task_id = :child ORDER BY attempt
    """), {**params, "child": child})
    return [dict(row) for row in result.mappings()]


def _kind(row):
    return row["payload"].get("step", {}).get("kind", "build")


def _phase(work):
    return (work.get("next_return") or {}).get("fase") == PHASE


async def _show(session, params, work, state, message, **extra):
    await run._next(session, params, work, {
        "fase": PHASE, "estado": state, "mensagem": message,
        "hash": work["next_return"]["hash"], **extra,
    })


async def _status(session, params, status, *, finished=False):
    await session.execute(text("""
        UPDATE crew_task SET status = :status, revision = revision + 1,
            finished_at = CASE WHEN :finished THEN now() ELSE finished_at END
        WHERE user_id = :user_id AND id = :root AND status IS DISTINCT FROM :status
    """), {**params, "status": status, "finished": finished})


async def _attention(session, store, work, cause, message, *, technical=False, **extra):
    await run._pending(store, work, cause, message, session=session, technical=technical, extra={
        "fase": PHASE, "hash": work["next_return"]["hash"], **extra,
    })


async def _hold(session, params, work, cause, target, message, *, migration_scope=None):
    now = datetime.now(timezone.utc)
    previous = [row for row in await guard.pendings(session, params)
                if (row["cause"], row["target"]) == (cause, target)]
    last = previous[-1] if previous else None
    if last and last["status"] in ("recusada", "expirada"):
        await _show(session, params, work, "pendencia", f"{message} A pendência foi recusada ou venceu.",
                    causa="implementacao_incompleta")
        await _status(session, params, "awaiting")
        return
    deadline = now + timedelta(hours=ajustes().crew_stage.pendencia_prazo_h)
    payload = {"mensagem": message, "acao": {"tipo": "renovar" if cause == "acordo_expirado" else "liberar"}}
    if migration_scope:
        payload["migration"] = migration_scope
    pending, created = await guard.open_pending(
        session, params, cause=cause, target=target, nodes=[PHASE], deadline=deadline,
        payload=payload,
    )
    if cause != "acordo_expirado" and pending["deadline"] <= now:
        await guard.finish(session, params, pending["id"], "expirada", {"motivo": "O prazo da pendência venceu."})
        message += " A pendência venceu."
    elif created:
        await run._event(session, params, "pendencia", str(pending["id"]), {"mensagem": message, "alvo": target})
        await run._message(session, params, work["room_id"], message)
    await _show(session, params, work, "pendencia", message, causa=cause,
                **({"migration_binding": target} if migration_scope else {}))
    await _status(session, params, "awaiting")


async def _point(session, params, work, trigger, timing, key, label) -> str | None:
    """Retornos ficam vinculados ao efeito estável ou à revisão que os atingiu."""
    for point in work["agreement"].get("retornos", []):
        if point["trigger"] != trigger or point["momento"] != timing:
            continue
        target = f"{trigger['id']}:{timing}:{key}" if key else trigger["id"]
        if point["efeito"] == "aguardar" and not await guard.released(session, params, target):
            await _hold(session, params, work, "pausa", target, f"Pausa combinada. {label}")
            return "aguardar"
        if point["efeito"] == "avisar" and await run._event(
            session, params, "aviso", target, {"ponto": point, "mensagem": label, "hash": work["next_return"]["hash"]}
        ):
            await run._message(session, params, work["room_id"], f"Aviso combinado. {label}")
        if point["efeito"] == "encerrar":
            return "encerrar"
    return None


async def _inspect(work, repo):
    from core.crew.planner_run import host_request

    approval = work["approval"]
    correction = work["agreement"].get("correcao")
    options = coordinator_work.inspect_options(work["agreement"])
    review = options["review"]
    if composition := approval.get("task_workspace"):
        selection = workspace.unpin_task(composition)
        if not composition.get("edit_more"):
            selection["read"] = []
        result = await host_request(approval["device_id"], "crew.workspace.inspect_task", {
            "selection": selection, **options,
        })
        latest = workspace.confirmed_task(result, selection)
        if not workspace.current_edit_scope(latest, composition):
            raise TaskConflict("Base desatualizada. Revise o escopo e o objetivo antes de autorizar a edição.")
        preview = result.get("approval")
    else:
        preview = await host_request(approval["device_id"], "crew.inspect", {**repo, **options})
    if (not isinstance(preview, dict) or not SHA.fullmatch(str(preview.get("base_sha", "")))
            or not HASH.fullmatch(str(preview.get("profile", "")))
            or review and (not HASH.fullmatch(str(preview.get("reviewer", ""))) or not isinstance(preview.get("target"), str))
            or not review and preview.get("reviewer") is not None
            or (not valid_external_checks(preview.get("external_checks"))
                and not (correction and correction["tests_optional"] and preview.get("external_checks") is None))):
        raise TaskConflict("O Mac não confirmou base, perfis e suíte de testes do repositório.")
    planned_base = (work["approval"].get("scope") or {}).get("base_sha")
    if planned_base and preview["base_sha"] != planned_base:
        raise TaskConflict("A base do repositório mudou desde a leitura. Corrija o objetivo para refazer o plano.")
    return preview


async def _queue(store, session, params, work, child, repo, preview, members, attempts, step, test_source, stage):
    cfg = ajustes().crew_stage
    kind = step["kind"] if step else "build"
    correction = work["agreement"].get("correcao")
    writer = members["writer"]
    agent = members["reviewer"] if kind == "review" or (kind == "verify" and not correction) else writer
    attempt = len(attempts) + 1
    root = work["id"]
    criteria = [item["id"] for item in stage["current"]["carta"]["criterios"]]
    objective_revision = (work["agreement"].get("objetivo_revisado") or {}).get("valor", "")
    request = BUILD_REQUEST.format(pedido=work["request"], objetivo_revisado=objective_revision,
                                   acordo_e_plano=run.plan_document(work, stage))
    trace_template = BUILD_REQUEST
    commands_passed = None
    if kind == "review" and test_source is not None:
        test = next(row["result"] for row in attempts if str(row["id"]) == test_source)
        head = test["head_sha"]
        notice = (await session.execute(text("""
            SELECT 1 FROM crew_planner_event WHERE user_id = :user_id AND root_id = :root
                AND kind = 'aviso' AND key = :key
        """), {**params, "key": f"tests.finished:depois:{head}"})).first()
        commands_passed = str(test["passed"])
        request += REVIEW_TESTS.format(sha=head, testes=commands_passed)
        trace_template += REVIEW_TESTS
        if notice:
            request += " O Core registrou o aviso combinado de fim dos testes no cartão da Oficina."
        if held := _held_external_effect(work):
            _, label = held
            request += (f" O acordo manda parar antes de {label}. A aplicação deste efeito permanece "
                        "bloqueada no agendador e este despacho só revisa o arquivo preparado. "
                        "Valide o arquivo, os testes isolados e o retorno previsto no acordo.")
    if correction:
        ref = correction["ticket"]
        last_ref = (attempts[-1].get("result") or {}).get("review", {}) if kind == "correct" and attempts else {}
        candidate = (step or {}).get("candidate", {})
        request += (f"\n\nReferência do ticket: {ref}. "
                    f"Sessão da implementação: {candidate.get('zion_session_id') or 'indisponível'}. "
                    f"Checkpoint da implementação: {candidate.get('checkpoint_at') or 'indisponível'}. "
                    f"Sessão da revisão anterior: {last_ref.get('zion_session_id') or 'indisponível'}. "
                    f"Checkpoint da revisão anterior: {last_ref.get('checkpoint_at') or 'indisponível'}.")
        if kind == "review" and test_source is None:
            request += " Sem suíte configurada, conforme o acordo."
    if len(request.encode()) > cfg.prompt_max_bytes:
        await _attention(session, store, work, "implementacao_contexto",
                         "O pedido e o plano excedem o limite para o Mac. Reduza o objetivo pelo chat.")
        return
    scope = {"child_id": str(child), "attempt": attempt, "graph_revision": work["graph_revision"],
             "plan_hash": stage["revision_hash"], "base_sha": preview["base_sha"], "step": kind}
    if correction:
        scope["correction"] = correction
        scope["agent_id"] = str(agent.id)
    if composition := work["approval"].get("task_workspace"):
        scope["task_workspace"] = composition
        if composition.get("edit_more"):
            ids = {item["resource_id"] for item in workspace.edits(composition)}
            links = await workspace.room_links(store, work["room_id"], session=session)
            scope["destinos"] = [link["name"] for link in links if str(link["resource_id"]) in ids]
            if len(scope["destinos"]) != len(ids):
                raise TaskConflict("Um repositório editável saiu do Workspace.")
    grant = await guard.derive(
        session, params, work, action="escrever", target=repo["name"], binding=f"implementacao:{child}:{attempt}",
        scope=scope, origin="pedido", ttl_min=cfg.autorizacao_prazo_min,
    )
    await session.execute(text("""
        INSERT INTO crew_task (id, user_id, room_id, root_id, parent_id, recipe, owner_agent_id,
            title, request, origin, trust, status, approved_at, requested_repo)
        VALUES (:child, :user_id, :room, :root, :root, :recipe, :writer,
            'Implementação do Planejador', :request, 'crew', 'owner', 'queued', now(), :repo)
        ON CONFLICT (user_id, id) DO NOTHING
    """), {**params, "child": child, "room": work["room_id"], "recipe": RECIPE,
           "writer": writer.id, "request": work["title"], "repo": repo["name"]})
    await session.execute(text("""
        UPDATE crew_task SET status = 'queued', finished_at = NULL WHERE user_id = :user_id AND id = :child
    """), {**params, "child": child})
    payload = {"protocol": PROTOCOL, "task_id": str(child), "revision": 1, "repo": repo,
               "approval": preview, "request": request, "planner": {
                   "root": str(root), "graph_revision": work["graph_revision"], "plan_hash": stage["revision_hash"],
                   "agreement_hash": work["agreement_hash"], "grant": str(grant["id"]),
                   "expires_at": grant["expires_at"].isoformat(), "test_source": test_source, "criteria": criteria,
               }}
    if step:
        payload["step"] = step
    if correction:
        payload["planner"]["correction"] = correction
    if composition:
        payload["repo"] = {"name": repo["name"], "domain": repo["domain"]}
        payload["task_workspace"] = payload["planner"]["task_workspace"] = composition
        payload["room_domain"] = work["agreement"]["dominio"]
    candidate = (step or {}).get("candidate") or {}
    payload["details_prompt"] = work_details.prompt(
        trace_template if kind != "verify" else "Verificar {commit} com a suíte registrada para {repositorio}.",
        f"oficina.{kind}.1",
        {"Pedido": work["request"] if kind != "verify" else None, "Revisão do objetivo": objective_revision or None,
         "Repositório": repo["name"], "Ticket": correction["ticket"] if correction else None,
         "Critérios de aceite": "\n".join(
             f"{item['id']} · {item['texto']}" for item in stage["current"]["carta"]["criterios"]
         ) if kind != "verify" else None,
         "Base": preview["base_sha"], "Commit": candidate.get("head_sha"),
         "Comandos de teste com saída 0": commands_passed,
         "Sessão de implementação": candidate.get("zion_session_id")},
    )
    await store.queue(session, agent, attempt, payload, work["approval"]["device_id"], grant["expires_at"])
    await _show(session, params, work, "executando", f"Próxima tarefa: {LABELS[kind].lower()}.", tarefa=kind)
    await _status(session, params, "running")


def _source(step):
    return {key: step[key] for key in ("candidate", "source")}


async def _milestone(session, params, work, trigger, head, evidence, message):
    await run._event(session, params, "marco", f"{trigger}:{head}",
                     {"marco": trigger, "head_sha": head, "hash": work["next_return"]["hash"], **evidence})
    return await _point(session, params, work, {"kind": "marco", "id": trigger}, "depois", head, message)


async def _finish(session, params, work, result, tests, migration_receipt=None):
    head = result["head_sha"]
    event_data = {"hash": work["next_return"]["hash"], "head_sha": head, "base_sha": result["base_sha"],
                  "branch": result["branch"], "worktree": result["worktree"], "review": result.get("review"),
                  "tests": tests}
    if work["agreement"].get("correcao"):
        event_data["zion"] = {"ticket": work["agreement"]["correcao"]["ticket"],
                              "implementacao": result.get("zion_session_id"), "checkpoint": result.get("checkpoint_at")}
    if migration_receipt:
        event_data["migration"] = migration_receipt
    point = await _point(session, params, work, {"kind": "marco", "id": "work.delivered"},
                         "antes", head, "A alteração está pronta para entrega.")
    if point == "aguardar":
        return
    if point == "encerrar":
        await _show(session, params, work, "pendencia", "Parada combinada antes da entrega.", causa="marco")
        await _status(session, params, "awaiting")
        return
    if await run._event(session, params, "entrega", f"implementacao:{work['graph_revision']}:{head}", event_data):
        verified = "testada" if "passed" in tests else "sem suíte configurada"
        reviewed = "revisada e " if result.get("review") else ""
        await run._message(session, params, work["room_id"],
                           f"Implementação {reviewed}{verified} em `{head[:12]}`. Deixei a entrega em Detalhes.")
    if await _milestone(session, params, work, "work.delivered", head, {}, "Implementação entregue.") == "aguardar":
        return
    message = f"Implementação entregue no branch {result['branch']}."
    if migration_receipt:
        message += f" Migração {migration_receipt['path']} aplicada em {migration_receipt['target']}."
    await _show(session, params, work, "entregue", message)
    await _status(session, params, "delivered", finished=True)


def _held_external_effect(work, *, skip=None):
    for effect, label in EXTERNAL_EFFECTS.items():
        if effect == skip:
            continue
        trigger = {"kind": "efeito", "id": effect}
        if any(p["trigger"] == trigger and p["momento"] == "antes" and p["efeito"] != "avisar"
               for p in work["agreement"].get("retornos", [])):
            return effect, label
    return None


async def _apply_migration(session, params, store, work, review):
    """Só o Core retoma o efeito, depois de o dono aprovar este SQL e destino."""
    repo = review["payload"]["repo"]["name"]
    target = _migration_target(work, repo)
    requested = any(item[0] == "migrar" for item in work["agreement"].get("autorizacoes", []))
    paused = guard.pause_point(work["agreement"], "migrar")
    if not target or not (paused or requested):
        return None
    if any(point["trigger"] == {"kind": "efeito", "id": migration.EFFECT}
           and point["momento"] == "antes" and point["efeito"] == "encerrar" for point in work["agreement"]["retornos"]):
        return None

    async def blocked(message, *, technical=False):
        await _attention(session, store, work, "migracao", message, technical=technical)
        return False

    room = await store.room(work["room_id"])
    if not room or room["settings"].get("read_only"):
        return await blocked("A sala precisa permitir escrita para aplicar a migração.")
    if any(item[0] == "migrar" and item[1] == target.name
           for entry in work["agreement"].get("revogacoes", []) for item in entry["itens"]):
        return await blocked(f"A autorização para migrar em {target.name} foi revogada.")
    if requested and not guard.authorized(work["agreement"], "migrar", target.name):
        return await blocked("O destino cadastrado difere do destino de migração do acordo.")
    try:
        dsn, identity = migration.destination(target)
    except TaskConflict as exc:
        return await blocked(str(exc))
    scope = {"root": str(work["id"]), "graph_revision": work["graph_revision"],
             "plan_hash": work["next_return"]["hash"], "review": str(review["id"]), "repo": repo,
             "head_sha": review["result"]["head_sha"], "path": target.path, "target": target.name,
             "destination": identity}
    binding = f"{migration.EFFECT}:{approval_hash(scope)}"
    previous = [row for row in await guard.pendings(session, params) if row["payload"].get("migration")]
    pending = next((row for row in reversed(previous) if row["target"] == binding), None)
    for row in previous:
        if row["target"] != binding and row["status"] == "aberta":
            await guard.finish(session, params, row["id"], "cancelada", {"motivo": "O SQL ou o destino mudou."})
    receipt = (await session.execute(text("""
        SELECT payload FROM crew_planner_event WHERE user_id = :user_id AND root_id = :root
            AND kind = 'marco' AND key = :key
    """), {**params, "key": binding})).scalar_one_or_none()
    if receipt:
        return receipt

    message = (f"Parada antes de aplicar a migração {target.path} em {target.name}. "
               f"Testes e revisão concluídos no commit {scope['head_sha'][:12]}. "
               'Responda "pode seguir" para aplicar o SQL desse commit.')
    if pending and pending["status"] != "resolvida":
        await _hold(session, params, work, "pausa", binding, message, migration_scope=pending["payload"]["migration"])
        return False
    if work["next_return"].get("migration_failed") == binding:
        return False
    try:
        sql, digest = await migration.source(work, review, target)
    except (DeviceOffline, DeviceTimeout):
        return await blocked("Aguardando o Mac confirmar o SQL revisado.", technical=True)
    except TaskConflict as exc:
        return await blocked(str(exc))
    scope["sql_sha"] = digest
    if not pending:
        await _hold(session, params, work, "pausa", binding, message, migration_scope=scope)
        return False
    if scope != pending["payload"]["migration"]:
        return await blocked("O SQL confirmado pelo Mac divergiu do SQL aprovado.")
    if guard.expired(work["agreement"], datetime.now(timezone.utc)):
        return False
    try:
        grant = await guard.derive(
            session, params, work, action="migrar", target=target.name, binding=binding,
            scope=scope, origin="dono", ttl_min=ajustes().crew_stage.autorizacao_prazo_min)
        await guard.check(session, params, grant["id"])
        receipt = await migration.apply(dsn, scope, sql)
    except (OSError, TimeoutError, asyncpg.PostgresConnectionError, asyncpg.CannotConnectNowError,
            asyncpg.TooManyConnectionsError, asyncpg.LockNotAvailableError):
        return await blocked("Aguardando o PostgreSQL descartável confirmar a migração.", technical=True)
    except guard.Negada as exc:
        return await blocked(exc.reason)
    except (TaskConflict, asyncpg.PostgresError) as exc:
        reason = str(exc) if isinstance(exc, TaskConflict) else f"PostgreSQL SQLSTATE {exc.sqlstate}"
        await guard.close(session, params, grant["id"], "revogada", reason)
        await _attention(session, store, work, "migracao_falhou", f"A migração foi recusada. {reason}.",
                         migration_failed=binding)
        return False
    await guard.close(session, params, grant["id"])
    receipt = {**scope, **receipt, "hash": scope["plan_hash"]}
    await run._event(session, params, "marco", binding, receipt)
    return receipt


def _migration_target(work, repo):
    return ajustes().crew_stage.migration_targets.get(f"{work['agreement']['dominio']}/{repo}")


async def _next_step(session, params, store, work, attempts):
    """A saída de escrita é um candidato. Só os testes e a revisão do mesmo SHA permitem a entrega."""
    last = attempts[-1]
    kind, result = _kind(last), last["result"] or {}
    step = last["payload"].get("step")
    if last["status"] != "delivered":
        reason = result.get("reason") or "O Mac não comprovou o desfecho desta tentativa."
        if result.get("failure_kind") == "authentication_required":
            if work["status"] == "proposed" and work["next_return"].get("causa") == "autenticacao_bot":
                return step, last["payload"]["planner"].get("test_source")
            await _attention(session, store, work, "autenticacao_bot", f"{reason} Depois, responda “retome” no chat.")
            return None
        await _attention(session, store, work, "implementacao_incompleta",
                         f"{LABELS[kind]} incompleta. {reason} Confira o worktree ou corrija o objetivo.")
        return None
    correction = work["agreement"].get("correcao")
    review_required = not correction or correction["review"]
    if kind in ("build", "correct"):
        head = result["head_sha"]
        if await run._event(session, params, "marco", f"escrita:{last['id']}", {
            "marco": "worktree.write", "head_sha": head, "hash": work["next_return"]["hash"],
        }):
            summary = work_details.safe(result.get("answer"), 850)
            message = f"{'Fiz os ajustes' if kind == 'correct' else 'Terminei a implementação'} no commit `{head[:12]}`."
            await run._message(session, params, work["room_id"],
                               f"{message}\n\n{summary}" if summary else message, author=last["agent_id"],
                               conversation_only=True)
        point = await _point(session, params, work, {"kind": "efeito", "id": "worktree.write"}, "depois",
                             result["head_sha"], "A alteração foi gravada no worktree.")
        if point == "aguardar":
            return None
        if point == "encerrar":
            await _attention(session, store, work, "efeito_protegido", "Parada combinada após a escrita no worktree.")
            return None
        if correction and last["payload"]["approval"].get("external_checks") is None:
            checks = {"estado": "sem_suite"}
            await run._event(session, params, "marco", f"tests.unconfigured:{result['head_sha']}",
                             {"marco": "tests.unconfigured", "head_sha": result["head_sha"], "tests": checks})
            if review_required:
                return {"kind": "review", "candidate": result, "source": str(last["id"])}, None
            await _finish(session, params, work, result, checks)
            return None
        return {"kind": "verify", "candidate": result, "source": str(last["id"])}, None
    head = step["candidate"]["head_sha"]
    if kind == "verify":
        point = await _point(session, params, work, {"kind": "efeito", "id": "host.command"}, "depois",
                             head, "A suíte de testes isolada terminou.")
        if point == "aguardar":
            return None
        if point == "encerrar":
            await _attention(session, store, work, "efeito_protegido", "Parada combinada após os testes.")
            return None
        if "passed" in result:
            if await run._event(session, params, "marco", f"prova:{last['id']}", {
                "marco": "tests.receipt", "head_sha": head, "hash": work["next_return"]["hash"],
            }):
                await run._message(session, params, work["room_id"],
                                   f"Testes aprovados em `{head[:12]}`."
                                   + (" O mesmo commit segue para revisão." if review_required else ""),
                                   conversation_only=True)
            returned = await _milestone(session, params, work, "tests.finished", head, {"tests": result},
                                       f"Testes aprovados no commit {head[:12]}.")
            if returned == "aguardar":
                return None
            if returned == "encerrar":
                await _attention(session, store, work, "marco", "Parada combinada após os testes.")
                return None
            if not review_required:
                await _finish(session, params, work, step["candidate"], result)
                return None
            return {"kind": "review", **_source(step)}, str(last["id"])
        if await run._event(session, params, "marco", f"tests.failed:{last['id']}", {
            "marco": "tests.failed", "hash": work["next_return"]["hash"], "head_sha": head, "tests": result,
        }):
            await run._message(session, params, work["room_id"],
                               f"A verificação falhou em `{head[:12]}`."
                               + (" O executor do Mac precisa de ajuste." if result.get("diagnostic") else
                                  " Vou devolver ao implementador com o resultado."),
                               conversation_only=True)
        if diagnostic := result.get("diagnostic"):
            await _attention(session, store, work, "ambiente_testes", diagnostic)
            return None
        changes = [f"O teste {result['failed_command']} falhou (saída {result['exit_code']}): {result['command']}"]
    else:
        review = result["review"]
        if await run._event(session, params, "marco", f"parecer:{last['id']}", {
            "marco": "review.receipt", "head_sha": head, "hash": work["next_return"]["hash"],
        }):
            if review["verdict"] == "approve":
                message = f"Revisei o commit `{head[:12]}` e aprovo a entrega."
            else:
                change = work_details.safe(next(iter(review["changes"]), ""), 850)
                message = f"Pedi ajustes no commit `{head[:12]}`." + (f"\n\n{change}" if change else "")
            await run._message(session, params, work["room_id"], message, author=last["agent_id"],
                               conversation_only=True)
        if review["verdict"] == "approve":
            tested = next((row for row in attempts if str(row["id"]) == last["payload"]["planner"]["test_source"]), None)
            returned = await _milestone(session, params, work, "review.finished", head, {"review": review},
                                       "O commit passou pela revisão independente.")
            if returned == "aguardar":
                return None
            if returned == "encerrar":
                await _attention(session, store, work, "marco", "Parada combinada após a revisão.")
                return None
            receipt = None if correction else await _apply_migration(session, params, store, work, last)
            if receipt is False:
                return None
            if held := _held_external_effect(work, skip=migration.EFFECT if receipt else None):
                effect, label = held
                message = f"Testes e revisão concluídos em {head[:12]}. Parada antes de {label}."
                if effect == migration.EFFECT and not _migration_target(work, last["payload"]["repo"]["name"]):
                    message += " O repositório precisa de um destino de migração descartável cadastrado no Core."
                await _attention(session, store, work, "efeito_protegido", message)
                return None
            effects = {item[0] for item in work["agreement"].get("autorizacoes", [])}
            if effects & {"integrar", "publicar", "deploy"} or ("migrar" in effects and not receipt):
                await _attention(session, store, work, "efeito_protegido",
                                 f"O commit {head[:12]} foi testado e revisado. Falta o efeito externo do acordo.")
                return None
            await _finish(session, params, work, result, tested["result"] if tested else {"estado": "sem_suite"}, receipt)
            return None
        changes = review["changes"]
    if sum(_kind(row) == "correct" for row in attempts) >= ajustes().crew.review_max_loops:
        await _attention(session, store, work, "limite_implementacao",
                         "Limite de correções atingido. Confira o último resultado antes de mudar o objetivo.")
        return None
    return {"kind": "correct", **_source(step), "changes": changes}, None


async def advance(store, snapshot):
    params = {**store.user, "root": snapshot["id"]}
    child = uuid5(snapshot["id"], f"implementacao:{snapshot['graph_revision']}:{snapshot['next_return']['hash']}")
    repo = snapshot["approval"].get("repo")
    preview, scope_error, offline = None, None, False
    async with store.db.get_session() as session:
        existing = await _attempts(session, params, child)
    if not existing and snapshot["status"] != "paused" and repo and snapshot["approval"].get("device_id"):
        if guard.authorized(snapshot["agreement"], "escrever", repo["name"]):
            try:
                preview = await _inspect(snapshot, repo)
            except (DeviceOffline, DeviceTimeout):
                offline = True
            except TaskConflict as exc:
                scope_error = str(exc)
    async with store.db.get_session() as session:
        await run._lock_root(session, snapshot["id"])
        work = await run._work(session, params, lock=True)
        if (not work or work["finished_at"] or work["status"] == "cancelled" or not _phase(work)
                or work["graph_revision"] != snapshot["graph_revision"]
                or work["agreement_version"] != snapshot["agreement_version"]
                or work["next_return"]["hash"] != snapshot["next_return"]["hash"]):
            return
        await _advance_locked(store, session, params, work, child, repo, preview, scope_error, offline)
        await session.commit()


async def _advance_locked(store, session, params, work, child, repo, preview, scope_error, offline):
    stages = StageStore(store.db, store.user["user_id"])
    stage = await stages._stage(session, work["stage_id"], lock=True)
    attempts = await _attempts(session, params, child)
    last = attempts[-1] if attempts else None
    now = datetime.now(timezone.utc)
    if stage["revision_hash"] != work["next_return"]["hash"]:
        if last and last["status"] in IN_PROGRESS:
            await run._stop(session, params, child, "A revisão do plano mudou.")
        await _attention(session, store, work, "plano_alterado", "O plano mudou. Corrija o objetivo para replanejar.")
        return
    if last and last["status"] in IN_PROGRESS:
        if (work["status"] == "running" and not last["stop_requested"] and last["started_at"]
                and _kind(last) == "build"
                and await run._event(session, params, "marco", f"implementacao.iniciada:{last['id']}", {
                    "marco": "build.started", "hash": work["next_return"]["hash"],
                })):
            await run._message(session, params, work["room_id"],
                               "Peguei o plano. Vou implementar e passar o commit para os testes.",
                               author=last["agent_id"], conversation_only=True)
        if now >= last["deadline"] and last["status"] != "queued" and not last["stop_requested"]:
            await run._stop(session, params, child, "A autorização da tentativa venceu.")
        return
    if work["status"] == "paused":
        return
    if await run.active_attempts(session, params):
        await _show(session, params, work, "espera", "Aguardando o Mac confirmar a parada da revisão anterior.")
        return
    if not repo or not guard.authorized(work["agreement"], "escrever", repo["name"]):
        await _attention(session, store, work, "escopo_implementacao",
                         "O acordo atual precisa autorizar a escrita neste repositório.")
        return
    short_ready = work["agreement"].get("correcao") and not attempts
    if short_ready:
        await run._event(session, params, "marco", work["next_return"]["hash"], {
            "marco": "plan.ready", "revision": stage["revision"],
        })
    if not work["approval"].get("task_workspace") and any(
        link["kind"] == "git_repo" for link in await workspace.room_links(store, work["room_id"], session=session)
    ):
        await _attention(session, store, work, "workspace",
                         "Confirme os recursos da tarefa para liberar a edição.")
        return
    if guard.expired(work["agreement"], now):
        await _hold(session, params, work, "acordo_expirado", "acordo",
                    "O acordo venceu. Renove o mesmo escopo para seguir.")
        return
    if short_ready:
        point = await _point(session, params, work, run.PLAN_READY, "depois", work["next_return"]["hash"],
                             "O acordo curto ficou pronto.")
        if point == "aguardar":
            return
        if point == "encerrar":
            await _attention(session, store, work, "marco", "Parada combinada após preparar o acordo.")
            return
    if last:
        next_step = await _next_step(session, params, store, work, attempts)
        if next_step is None:
            return
        step, test_source = next_step
        preview = last["payload"]["approval"]
    else:
        step, test_source = None, None
        if offline:
            await _show(session, params, work, "espera", "Aguardando o Mac para preparar o worktree.")
            return
        if preview is None:
            await _attention(session, store, work, "mac_implementacao",
                             scope_error or "O Mac não confirmou os perfis e os testes para a implementação.")
            return
    kind = step["kind"] if step else "build"
    triggers = [("worktree.write", "A próxima tarefa escreve no worktree.")] if kind in ("build", "correct") else []
    if kind == "verify":
        triggers.append(("host.command", "A próxima tarefa executa a suíte de testes isolada."))
    for effect, label in triggers:
        point = await _point(session, params, work, {"kind": "efeito", "id": effect}, "antes", None, label)
        if point == "aguardar":
            return
        if point == "encerrar":
            await _attention(session, store, work, "efeito_protegido", f"Parada combinada. {label}")
            return
    cfg = ajustes().crew_stage
    writes = (await session.execute(text("""
        SELECT count(*) FROM crew_assignment a JOIN crew_task t ON (t.user_id, t.id) = (a.user_id, a.task_id)
        WHERE a.user_id = :user_id AND t.root_id = :root AND t.recipe = :recipe
            AND COALESCE(a.payload->'step'->>'kind', 'build') IN ('build', 'correct')
    """), {**params, "recipe": RECIPE})).scalar_one()
    if kind in ("build", "correct") and writes >= cfg.planner_build_max_writes:
        await _attention(session, store, work, "limite_implementacao", "Limite de escritas deste trabalho atingido.")
        return
    room = await store.room(work["room_id"], session=session)
    members = {}
    if correction := work["agreement"].get("correcao"):
        roster = await store.room_agents(room, session=session) if room else []
        eligible = coordinator_work.participantes(roster, read_only=not room or room["settings"].get("read_only"))
        for role, ref in correction["roles"].items():
            if ref is None:
                continue
            bot = eligible.get(ref["id"])
            if not coordinator_work.elegivel(bot, ref, writer=role == "writer"):
                await _attention(session, store, work, "executores",
                                 "O perfil ou o acesso de um bot do acordo mudou. Confira o elenco da sala.")
                return
            members[role] = bot
        if members.get("reviewer") is not None and members["writer"].id == members["reviewer"].id:
            await _attention(session, store, work, "executores", "A revisão precisa de outro bot.")
            return
    elif room and not room["settings"].get("read_only"):
        roster = {bot["id"]: bot for bot in await store.room_agents(room, session=session)}
        profiles = {"claude": ("writer",), "codex": ("readonly", "reviewer")}
        for agent in await store.members(session, work["room_id"]):
            if (agent.permission_profile in profiles.get(agent.provider, ())
                    and agent.id in roster and bot_access.BotAccess.from_spec(roster[agent.id]["spec"]).allow_repo):
                members.setdefault("writer" if agent.provider == "claude" else "reviewer", agent)
    if "writer" not in members or not correction and "reviewer" not in members:
        await _attention(session, store, work, "executores", "Habilite na sala a escrita isolada do Claude e a revisão do Codex.")
        return
    try:
        for agent in members.values():
            await store.account(session, agent.provider)
    except TaskConflict as exc:
        await _attention(session, store, work, "executores", str(exc))
        return
    details = await stages.get(work["stage_id"])
    await _queue(store, session, params, work, child, repo, preview, members, attempts, step, test_source, details)


async def overview(session, params, snapshot, plan_hash):
    """Resumo da versão atual. Uma prova de um commit anterior fica no histórico da raiz."""
    if not plan_hash:
        return None
    child = uuid5(snapshot["id"], f"implementacao:{snapshot['graph_revision']}:{plan_hash}")
    attempts = await _attempts(session, params, child)
    if not attempts:
        return None
    last = attempts[-1]
    source = next((row for row in reversed(attempts)
                   if _kind(row) in ("build", "correct") and (row["result"] or {}).get("head_sha")), None)
    written = source and source["result"]
    head = written and written["head_sha"]
    def same_delivery(row):
        result = row["result"] or {}
        return (head is not None and result.get("head_sha") == head
                and result.get("deliveries") == written.get("deliveries"))

    tests = next((row["result"] for row in reversed(attempts)
                  if _kind(row) == "verify" and same_delivery(row)), None)
    if tests is None and written and snapshot["agreement"].get("correcao") and not last["payload"]["approval"].get("external_checks"):
        tests = {"estado": "sem_suite"}
    review = next((row["result"]["review"] for row in reversed(attempts)
                   if _kind(row) == "review" and same_delivery(row)), None)
    waits = await run._quota_waits(session, params, [child]) if _kind(last) != "verify" else {}
    return {"step": _kind(last), "status": last["status"], "quota": waits.get(child),
            "reason": (last["result"] or {}).get("reason"),
            "task_id": str(child), "revision": last["payload"]["revision"],
            "source_assignment": str(source["id"]) if source else None,
            "deliveries": written and written.get("deliveries"),
            "integration": (last["result"] or {}).get("integration"),
            "repo": last["payload"]["repo"]["name"], "head_sha": head, "base_sha": last["payload"]["approval"]["base_sha"],
            "branch": written and written["branch"], "worktree": written and written["worktree"],
            "tests": tests, "review": review,
            "zion": ({"ticket": snapshot["agreement"]["correcao"]["ticket"],
                      "implementacao": written.get("zion_session_id"), "checkpoint": written.get("checkpoint_at")}
                     if written and snapshot["agreement"].get("correcao") else None)}
