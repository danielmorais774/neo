"""Cache do resolvedor da composição de imagens (busca, entidade e imagem do artigo)."""
import sqlalchemy as sa
from alembic import op

revision = "jc4d5e6f7a8b"
down_revision = "ic3d4e5f6a7b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "composition_cache",
        sa.Column("kind", sa.String(16), primary_key=True),
        sa.Column("key", sa.Text(), primary_key=True),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("composition_cache")
