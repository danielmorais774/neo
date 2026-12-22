"""Persiste contratos e recibos de composições de imagens."""
import sqlalchemy as sa
from alembic import op

revision = "ic3d4e5f6a7b"
down_revision = "gm2d3e4f5a6b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "image_composition",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("session_id", sa.Uuid(), sa.ForeignKey("conversation_session.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("contract", sa.JSON(), nullable=False),
        sa.Column("attachment_ids", sa.JSON(), nullable=False),
        sa.Column("approved_by", sa.Uuid()),
        sa.Column("lease_id", sa.Uuid()),
        sa.Column("lease_until", sa.DateTime()),
        sa.Column("result", sa.JSON()),
        sa.Column("file_id", sa.Uuid(), unique=True),
        sa.UniqueConstraint("session_id", "version", name="uq_image_composition_version"),
    )
    op.create_index("ix_image_composition_session_owner", "image_composition", ["session_id", "user_id"])


def downgrade() -> None:
    op.drop_table("image_composition")
