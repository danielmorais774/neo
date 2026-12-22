"""Validação determinística antes de persistir tarefas da Oficina."""
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from uuid import UUID


@dataclass(frozen=True)
class TaskNode:
    agent_id: UUID
    depends_on: tuple[UUID, ...] = ()
    parent_id: UUID | None = None


def validate_graph(
    nodes: dict[UUID, TaskNode],
    *,
    members: set[UUID],
    trust: str,
    max_tasks: int,
    max_depth: int | None = None,
    allow_external: bool = False,
) -> None:
    if trust != "owner" and not (trust == "external" and allow_external):
        raise ValueError("A Oficina só aceita tarefas do dono nesta fase.")
    if not 1 <= len(nodes) <= max_tasks:
        raise ValueError("Quantidade de etapas fora do limite da Oficina.")
    for node in nodes.values():
        if node.agent_id not in members:
            raise ValueError("O agente precisa estar habilitado na sala.")
        if any(dependency not in nodes for dependency in node.depends_on):
            raise ValueError("A dependência precisa pertencer à mesma tarefa raiz.")
        if node.parent_id is not None and node.parent_id not in nodes:
            raise ValueError("A delegação precisa pertencer à mesma tarefa raiz.")
    try:
        order = tuple(TopologicalSorter({
            key: (*node.depends_on, node.parent_id) if node.parent_id is not None else node.depends_on
            for key, node in nodes.items()
        }).static_order())
    except CycleError as exc:
        raise ValueError("As etapas da tarefa têm uma dependência circular.") from exc

    if max_depth is not None:
        depths = {}
        for key in order:
            parent = nodes[key].parent_id
            depths[key] = 0 if parent is None else depths[parent] + 1
            if depths[key] > max_depth:
                raise ValueError("Profundidade máxima de delegação atingida.")
