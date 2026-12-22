"""create_attention_tables

F2 do presence-attention-plan (§5.1): a fila do que o Neo segurou ou tem para
falar (``attention_item``), cada fala proativa dele (``attention_contact``) e, em
``user_notification``, o ``held_by``: a notificação que o portão segurou aponta
para o item da fila, e o replay do desktop a pula (senão reabrir o app soltaria
tudo de uma vez, um popup por item).

Aditiva e idempotente. Rollback = dropar as tabelas e a coluna.

Revision ID: l5m6n7o8p9q1
Revises: k4l5m6n7o8p0
Create Date: 2026-11-24 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "l5m6n7o8p9q1"
down_revision: Union[str, Sequence[str], None] = "k4l5m6n7o8p0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if not insp.has_table("attention_item"):
        op.create_table(
            "attention_item",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
            # notification | email | news | reminder | routine | system
            sa.Column("source", sa.String(length=32), nullable=False),
            sa.Column("notification_class", sa.String(length=32), nullable=True),
            sa.Column("dedup_key", sa.String(length=200), nullable=True),
            sa.Column("title", sa.Text(), nullable=False),
            sa.Column("line", sa.Text(), nullable=False, server_default=""),
            sa.Column("ref_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("urgency", sa.Integer(), nullable=False, server_default="50"),
            # any (sai na primeira oportunidade) | arrival (só numa chegada) | morning
            sa.Column("trigger", sa.String(length=16), nullable=False, server_default="any"),
            sa.Column("not_before", sa.DateTime(timezone=True), nullable=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            # pending → delivered → accepted/ignored | dismissed | expired | shadow
            sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
            # Por que foi segurado (presence:away, stealth, window:<rótulo>, …).
            sa.Column("hold_reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("channel", sa.String(length=16), nullable=True),
            sa.Column("contact_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.create_index("ix_attention_item_user_status", "attention_item", ["user_id", "status"])
        # Mesma chave pendente → atualiza em vez de duplicar (§5.1).
        op.create_index(
            "ux_attention_item_pending_dedup", "attention_item", ["user_id", "dedup_key"],
            unique=True,
            postgresql_where=sa.text("status = 'pending' AND dedup_key IS NOT NULL"),
        )
    if not insp.has_table("attention_contact"):
        op.create_table(
            "attention_contact",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("trigger", sa.String(length=32), nullable=False),
            sa.Column("item_ids", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
            sa.Column("channel", sa.String(length=16), nullable=False),
            sa.Column("mode", sa.String(length=16), nullable=False),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("reaction", sa.String(length=16), nullable=True),
            sa.Column("reaction_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("decision_reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        )
        op.create_index("ix_attention_contact_user_ts", "attention_contact", ["user_id", "created_at"])
    cols = {c["name"] for c in insp.get_columns("user_notification")}
    if "held_by" not in cols:
        op.add_column("user_notification", sa.Column("held_by", postgresql.UUID(as_uuid=True), nullable=True))


def downgrade() -> None:
    op.drop_column("user_notification", "held_by")
    op.drop_index("ix_attention_contact_user_ts", table_name="attention_contact")
    op.drop_table("attention_contact")
    op.drop_index("ux_attention_item_pending_dedup", table_name="attention_item")
    op.drop_index("ix_attention_item_user_status", table_name="attention_item")
    op.drop_table("attention_item")
