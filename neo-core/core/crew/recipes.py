"""Grafo e contrato do ciclo de revisão da Oficina."""
import json
from uuid import UUID

from core.crew.graph import TaskNode, validate_graph


def validate_steps(
    agents: list[UUID], members: set[UUID], trust: str, max_tasks: int, *, allow_external: bool = False,
) -> None:
    # Os IDs das etapas são locais ao grafo. A tentativa persistida tem seu próprio UUID.
    ids = [UUID(int=i + 1) for i in range(len(agents))]
    validate_graph({
        ids[i]: TaskNode(agent, (ids[i - 1],) if i else ())
        for i, agent in enumerate(agents)
    }, members=members, trust=trust, max_tasks=max_tasks, allow_external=allow_external)


def verdict(raw: object, expected_head: str, *, criteria: list[str] | None = None) -> dict | None:
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Chave de revisão duplicada.")
        return result

    if not isinstance(raw, str) or len(raw) > 16_000:
        return None
    try:
        value = json.loads(raw, object_pairs_hook=unique)
    except (ValueError, RecursionError):
        return None
    keys = {"verdict", "head_sha", "changes"}
    if criteria is not None:
        keys.add("criteria")
    if not isinstance(value, dict) or set(value) != keys:
        return None
    if criteria is not None:
        proof = value["criteria"]
        if not isinstance(proof, dict) or any(
            not isinstance(evidence, str) or not evidence.strip() or len(evidence) > 500
            for evidence in proof.values()
        ):
            return None
        if value["verdict"] == "approve" and set(proof) != set(criteria) or set(proof) - set(criteria):
            return None
    changes = value["changes"]
    if (value["head_sha"] != expected_head or not isinstance(changes, list) or len(changes) > 20
            or any(not isinstance(change, str) or not change.strip() or len(change) > 500 for change in changes)):
        return None
    if (value["verdict"] == "approve" and not changes
            or value["verdict"] == "changes_requested" and changes):
        return value
    return None
