"""create_presence_signal

F0 do presence (docs/presence-attention-plan.md §4.1): o log cru dos sinais que
o Mac manda (unlock, lock, ociosidade, tela, mic em uso). Só registra; nada lê
para decidir ainda. Gravada e podada por SQL cru em ``core/presence/signals.py``,
sem modelo SQLModel. Retenção de ``[presence].retention_days`` (14) dias.

Aditiva e idempotente. Rollback = dropar a tabela (perde só a medição).

Revision ID: k4l5m6n7o8p0
Revises: j3k4l5m6n7o9
Create Date: 2026-11-24 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "k4l5m6n7o8p0"
down_revision: Union[str, Sequence[str], None] = "j3k4l5m6n7o9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if not insp.has_table("presence_signal"):
        op.create_table(
            "presence_signal",
            sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
            sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("device_id", sa.String(length=256), nullable=False),
            sa.Column("event", sa.String(length=32), nullable=False),
            # Relógio do Mac (quando aconteceu) e do core (quando chegou): a
            # diferença é o que marca o sinal reenviado do buffer como `late`.
            sa.Column("device_ts", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "server_ts", sa.DateTime(timezone=True), nullable=False,
                server_default=sa.text("now()"),
            ),
            sa.Column("idle_s", sa.Float(), nullable=True),
            sa.Column(
                "context_json", postgresql.JSONB(), nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column("late", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        )
        op.create_index(
            "ix_presence_signal_user_ts", "presence_signal", ["user_id", "server_ts"]
        )


def downgrade() -> None:
    op.drop_index("ix_presence_signal_user_ts", table_name="presence_signal")
    op.drop_table("presence_signal")
