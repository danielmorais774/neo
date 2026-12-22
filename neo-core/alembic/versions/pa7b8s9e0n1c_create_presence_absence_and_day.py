"""create_presence_absence_and_day

V4 do presence (docs/presence-attention-plan.md §20.7): rotina observada.

- ``presence_absence``: as saídas ≥ ``[activity].absence_min_min`` tiradas da
  máquina de estados pelo rollup diário (``core/presence/observed_store.py``).
  O ``presence_signal`` só guarda 14 dias; esta guarda ``absence_retention_days``
  (120), que é o que o detector de padrão precisa.
- ``presence_day``: por dia lógico, minutos com estado conhecido e minutos fora,
  e a hora da última passada do rollup (uma por dia).

Só hora de saída e de volta: nada do que ele fazia. SQL cru no store, sem modelo
SQLModel. Aditiva e idempotente; sem ela o resto do presence segue igual (o
store engole a tabela ausente). Rollback = dropar as duas (o rollup refaz os
últimos 14 dias do log).

Revision ID: pa7b8s9e0n1c
Revises: wa1c2t3v4u5s
Create Date: 2026-11-26 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "pa7b8s9e0n1c"
down_revision: Union[str, Sequence[str], None] = "wa1c2t3v4u5s"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if not insp.has_table("presence_absence"):
        op.create_table(
            "presence_absence",
            sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("start_ts", sa.DateTime(timezone=True), nullable=False),
            sa.Column("end_ts", sa.DateTime(timezone=True), nullable=False),
            sa.Column("reason", sa.String(length=32), nullable=False, server_default=sa.text("''")),
            sa.PrimaryKeyConstraint("user_id", "start_ts"),
        )
    if not insp.has_table("presence_day"):
        op.create_table(
            "presence_day",
            sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("day", sa.Date(), nullable=False),
            sa.Column("known_min", sa.Float(), nullable=False),
            sa.Column("away_min", sa.Float(), nullable=False),
            sa.Column("rolled_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.PrimaryKeyConstraint("user_id", "day"),
        )


def downgrade() -> None:
    op.drop_table("presence_day")
    op.drop_table("presence_absence")
