"""Depósito de saídas de tools no Core, separado pelo dono.

Revision ID: ml8a9b0c1d2e
Revises: mk7a8b9c0d1e
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "ml8a9b0c1d2e"
down_revision = "mk7a8b9c0d1e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tool_output_snapshot",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "session_id", UUID(as_uuid=True), sa.ForeignKey("conversation_session.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_tool_output_snapshot_expiry", "tool_output_snapshot", ["expires_at"])
    op.create_index("ix_tool_output_snapshot_session", "tool_output_snapshot", ["session_id"])


def downgrade() -> None:
    op.drop_table("tool_output_snapshot")
