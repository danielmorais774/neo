"""Metadados da versão da composição usados pelas tools do cérebro.

docs/composicao-como-tool-do-cerebro-plan.md (F2): turno que criou a versão,
pedido de aprovação, resolução de cada nome (com os candidatos dos ambíguos) e a
conferência da lista-fonte. Tabela à parte, e não coluna em image_composition: o
Mutagen + --reload põem o modelo no ar antes da migração, e uma coluna nova num
modelo que já é consultado quebraria a retomada das composições aceitas.
"""
import sqlalchemy as sa
from alembic import op

revision = "kd5e6f7a8b9c"
down_revision = "jc4d5e6f7a8b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "image_composition_meta",
        sa.Column("id", sa.Uuid(), sa.ForeignKey("image_composition.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("meta", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("image_composition_meta")
