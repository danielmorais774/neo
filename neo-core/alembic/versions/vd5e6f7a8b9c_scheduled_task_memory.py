"""scheduled_task_memory

F2 da agenda (docs/agenda-conversa-por-tarefa-plan.md §3.2–§3.5, §4.1): a
memória de uma tarefa é guardada pelo CÓDIGO, não pelo caderno do modelo.

- ``memory``: a escolha do Daniel; a efetiva sai da regra do §3.3
  (``core/scheduler/memory.py: effective_memory``).
- ``memory_state``: o último ``[[STATE]]`` (foto completa do que a execução viu).
- ``memory_state_at`` / ``memory_state_job_id``: quando e de qual disparo.

Backfill: ``memory = only_if_changed`` (o Portwatch liga).

Lidas e escritas por SQL direto (``MemoryStore``): o model ``ScheduledTask``
não muda, então a agenda não quebra se esta migration ainda não rodou (a
memória só fica desligada).

Aditiva e idempotente. Rollback = dropar as colunas.

Revision ID: vd5e6f7a8b9c
Revises: ub3c4d5e6f7a
Create Date: 2026-11-25 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "vd5e6f7a8b9c"
down_revision: Union[str, Sequence[str], None] = "ub3c4d5e6f7a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns() -> set[str]:
    return {c["name"] for c in inspect(op.get_bind()).get_columns("scheduled_task")}


def upgrade() -> None:
    cols = _columns()
    if "memory" not in cols:
        op.add_column("scheduled_task", sa.Column("memory", sa.Boolean(), nullable=False, server_default=sa.false()))
        op.execute("UPDATE scheduled_task SET memory = only_if_changed")
    if "memory_state" not in cols:
        op.add_column("scheduled_task", sa.Column("memory_state", sa.Text(), nullable=False, server_default=""))
    if "memory_state_at" not in cols:
        op.add_column("scheduled_task", sa.Column("memory_state_at", sa.DateTime(), nullable=True))
    if "memory_state_job_id" not in cols:
        op.add_column(
            "scheduled_task", sa.Column("memory_state_job_id", postgresql.UUID(as_uuid=True), nullable=True)
        )


def downgrade() -> None:
    cols = _columns()
    for name in ("memory_state_job_id", "memory_state_at", "memory_state", "memory"):
        if name in cols:
            op.drop_column("scheduled_task", name)
