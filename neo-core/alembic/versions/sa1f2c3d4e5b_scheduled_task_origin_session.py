"""scheduled_task_origin_session

F1 da agenda (docs/agenda-conversa-por-tarefa-plan.md §4.1): cada tarefa ganha a
conversa DELA, criada pelo código no primeiro disparo e guardada no
``session_id`` que já existia. Esta migration só acrescenta de onde a tarefa
veio: ``origin_session_id`` é a conversa em que ela foi criada (o modo ``ativa``,
que escrevia na conversa corrente, acabou; o vínculo com a origem fica aqui).

As colunas de memória (``memory``, ``memory_state*``) são da F2.

Aditiva e idempotente. Rollback = dropar a coluna.

Revision ID: sa1f2c3d4e5b
Revises: l5m6n7o8p9q1
Create Date: 2026-11-25 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "sa1f2c3d4e5b"
down_revision: Union[str, Sequence[str], None] = "l5m6n7o8p9q1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table: str, column: str) -> bool:
    insp = inspect(op.get_bind())
    return any(c["name"] == column for c in insp.get_columns(table))


def upgrade() -> None:
    if not _has_column("scheduled_task", "origin_session_id"):
        op.add_column(
            "scheduled_task",
            sa.Column("origin_session_id", postgresql.UUID(as_uuid=True), nullable=True),
        )


def downgrade() -> None:
    if _has_column("scheduled_task", "origin_session_id"):
        op.drop_column("scheduled_task", "origin_session_id")
