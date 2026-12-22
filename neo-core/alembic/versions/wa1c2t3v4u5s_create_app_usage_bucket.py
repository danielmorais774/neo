"""create_app_usage_bucket

V2 do presence (docs/presence-attention-plan.md §20.8): o uso de apps do Mac em
baldes de ~5 min — segundos por app (bundle id + nome do app; nunca título de
janela nem URL). Gravada e podada por SQL cru em ``core/presence/activity_store.py``,
sem modelo SQLModel. Retenção de ``[activity].retention_days`` (35) dias.

Aditiva e idempotente. Sem ela o resto do presence segue igual (o store engole a
tabela ausente). Rollback = dropar a tabela (perde só o histórico de uso).

Revision ID: wa1c2t3v4u5s
Revises: vd5e6f7a8b9c
Create Date: 2026-11-26 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "wa1c2t3v4u5s"
down_revision: Union[str, Sequence[str], None] = "vd5e6f7a8b9c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if not insp.has_table("app_usage_bucket"):
        op.create_table(
            "app_usage_bucket",
            sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("device_id", sa.String(length=256), nullable=False),
            # Relógio do Mac: o balde vai de bucket_start a bucket_end (≤ usage_flush_s).
            sa.Column("bucket_start", sa.DateTime(timezone=True), nullable=False),
            sa.Column("bucket_end", sa.DateTime(timezone=True), nullable=False),
            sa.Column("app", sa.String(length=200), nullable=False),
            sa.Column("name", sa.String(length=200), nullable=False, server_default=sa.text("''")),
            sa.Column("seconds", sa.Float(), nullable=False),
            sa.PrimaryKeyConstraint("user_id", "device_id", "bucket_start", "app"),
        )
        op.create_index("ix_app_usage_bucket_user_start", "app_usage_bucket", ["user_id", "bucket_start"])


def downgrade() -> None:
    op.drop_index("ix_app_usage_bucket_user_start", table_name="app_usage_bucket")
    op.drop_table("app_usage_bucket")
