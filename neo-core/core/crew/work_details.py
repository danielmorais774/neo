"""Projeção para o painel Detalhes. O payload de despacho permanece interno."""

import re

from core.gateway.redact import redact_text

RECORD_ID = re.compile(r"(?:tsk|fai|ses|pln)_[0-9]{8}_[a-z0-9]{4,12}")
SHA = re.compile(r"[a-f0-9]{40}")
TERMINAL = {"delivered", "merged", "failed", "cancelled", "partial", "lost", "expired"}

BUILD_STEPS = {
    "build": "Implementação", "verify": "Verificação", "review": "Revisão independente", "correct": "Ajustes",
}
OPERATIONS = {
    "ler": "Leitura", "comparar": "Comparação", "propor": "Proposta", "replicar": "Réplica",
    "conferir": "Conferência", "consolidar": "Consolidação",
}


def safe(value, limit=4000):
    return redact_text(value)[:limit] if isinstance(value, str) else None


def prompt(template, revision, inputs):
    """Recebe apenas campos públicos escolhidos pelo ponto de despacho."""
    return {"template": template, "version": revision,
            "inputs": {label: safe(value) for label, value in inputs.items() if value is not None}}


def _evidence(result):
    head = result.get("head_sha")
    verdict = (result.get("review") or {}).get("verdict")
    return {
        "head": head if isinstance(head, str) and SHA.fullmatch(head) else None,
        # O host conhece o resultado de cada comando cadastrado, sem contar os casos do runner.
        "tests_passed": result.get("passed") if type(result.get("passed")) is int else None,
        "test_failed": result.get("failed_command") if type(result.get("failed_command")) is int else None,
        "verdict": verdict if verdict in ("approve", "changes_requested") else None,
    }


def _ref(record, label, *, checkpoint=None, required=False):
    return {"id": record if isinstance(record, str) and RECORD_ID.fullmatch(record) else None,
            "label": label, "checkpoint": safe(checkpoint, 50), "required": required}


def _step(key, label, state, *, actor=None, attempt=None, repeat=False, evidence=None, reason=None, trace=None):
    return {"id": key, "title": label, "status": state, "bot_id": actor, "attempt": attempt,
            "repeated": repeat, "evidence": evidence, "reason": safe(reason, 600), "prompt": trace}


async def get(store, task, work=None, overview=None):
    rows = await store._list("""
        SELECT a.id, a.agent_id, a.attempt, a.status, a.result,
               a.payload->'details_prompt' AS prompt,
               COALESCE(a.payload#>>'{step,kind}', t.recipe) AS step,
               a.payload#>>'{planner,graph_revision}' AS graph_revision,
               a.payload#>>'{step,provider}' AS provider, t.recipe, t.title, t.id AS child_id
        FROM crew_task t
        JOIN crew_assignment a ON (a.user_id, a.task_id) = (t.user_id, t.id)
        WHERE t.user_id = :user_id AND t.root_id = :root AND t.room_id = :room
            AND t.recipe <> 'planejador'
        ORDER BY t.created_at, a.attempt, a.id
    """, root=task["id"], room=task["room_id"])
    agreement = (work or {}).get("agreement") or {}
    correction = agreement.get("correcao") or {}
    progress = overview or {}
    build = progress.get("implementacao") or {}
    next_return = (work or {}).get("next_return") or {}
    status = (work or task)["status"]
    block = next_return.get("mensagem") if next_return.get("pergunta") or next_return.get("estado") in (
        "pendencia", "espera", "aguardando_aprovacao",
    ) else None
    role_ids = correction.get("roles") or {}
    writer = (role_ids.get("writer") or {}).get("id")
    reviewer = (role_ids.get("reviewer") or {}).get("id")

    steps = []
    if work:
        steps.append(_step("intake", "Acordo do pedido", "awaiting" if next_return.get("pergunta") else "delivered",
                           actor=task["owner_agent_id"], reason=block if next_return.get("pergunta") else None,
                           trace=agreement.get("details_prompt")))
    refs = []
    if correction:
        ticket_needed = next_return.get("pergunta") in {
            "referencia", "referencia_indisponivel", "referencia_ambigua", "criterios",
        }
        refs.append(_ref(correction.get("ticket"), "Ticket", required=ticket_needed))
    else:
        for value in task.get("zion_refs") or []:
            ref = _ref(value, "Referência do pedido")
            if ref["id"]:
                refs.append(ref)

    graphs = (work or {}).get("graph") or {}
    nodes = {node["key"]: node for node in graphs.get("nodes", [])}
    tracked = {node["key"]: node for node in progress.get("nodes", [])}
    seen = set()
    counts = {}
    for row in rows:
        kind, result = row["step"], row["result"] or {}
        if kind == "planner_build":
            kind = "build"
        key = row["title"].rsplit(" · ", 1)[-1] if row["recipe"] == "panel_answer" and work else None
        node = nodes.get(key)
        label = BUILD_STEPS.get(kind) or (OPERATIONS.get(node["operation"]) if node else None) or row["title"]
        if node:
            label = f"{label} · {node['output']}"
            seen.add(key)
        if row["status"] != "cancelled":
            counts[kind] = counts.get(kind, 0) + 1
        repeat = kind == "verify" and counts.get(kind, 0) > 1
        reason = (result.get("reason") or result.get("diagnostic") or result.get("stderr")
                  or (tracked.get(key) or {}).get("motivo"))
        if row["status"] == "queued" and build.get("quota") and kind == build.get("step"):
            reason = f"Aguardando a cota até {build['quota']['ate']}."
        steps.append(_step(str(row["id"]), label, row["status"], actor=row["agent_id"],
                           attempt=row["attempt"], repeat=repeat, reason=reason,
                           evidence=_evidence(result), trace=row["prompt"]))
        if kind in ("build", "correct"):
            if correction or result.get("zion_session_id"):
                refs.append(_ref(result.get("zion_session_id"), f"{label} · tentativa {row['attempt']}",
                                 checkpoint=result.get("checkpoint_at")))
        if kind == "review":
            review_result = result.get("review") or {}
            if correction or review_result.get("zion_session_id"):
                refs.append(_ref(review_result.get("zion_session_id"), f"Revisão · tentativa {row['attempt']}",
                                 checkpoint=review_result.get("checkpoint_at")))
    for key, node in nodes.items():
        if key not in seen:
            state = tracked.get(key) or {}
            steps.append(_step(f"node:{key}", node["output"], state.get("status", "pending"),
                               actor=node["executor"], reason=state.get("motivo")))
    if correction and agreement.get("pergunta") == "nenhuma":
        expected = [("build", writer), ("verify", None)] + ([("review", reviewer)] if correction["review"] else [])
        for kind, actor in expected:
            if kind not in counts:
                skipped = kind == "verify" and (build.get("tests") or {}).get("estado") == "sem_suite"
                steps.append(_step(kind, BUILD_STEPS[kind], "skipped" if skipped else
                                   "cancelled" if status == "cancelled" else "pending", actor=actor,
                                   reason="Sem suíte configurada." if skipped else None))
        steps.append(_step("delivery", "Entrega", status if status in TERMINAL else "pending",
                           actor=task["owner_agent_id"], reason=block))
    if not steps:
        steps.append(_step("request", "Pedido", status, actor=task["owner_agent_id"]))
    return {
        "id": task["id"], "title": task["title"], "status": status, "owner_id": task["owner_agent_id"],
        "stage_id": (work or {}).get("stage_id"), "objective": safe((agreement.get("carta") or {})
            .get("valor", {}).get("objetivo") or task["request"]),
        "ticket": safe(correction.get("ticket"), 80), "domain": task["zion_domain"], "block": safe(block, 1000),
        "steps": steps, "references": refs,
    }
