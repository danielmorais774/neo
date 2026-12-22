"""Planning stage recipe (P2): roles per stage and the `parecer` item kind.

`papeis` maps each role of the stage (guardiao, proponente_a, …) to a bot of the room. `parecer` records what an
auditor checked, so a required review counts even when it finds nothing. Both changes are additive: the code
before P2 keeps working with them applied.
"""

from alembic import op

revision = "st2b3c4d5e6f"
down_revision = "st1a2b3c4d5e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE crew_stage ADD COLUMN IF NOT EXISTS papeis jsonb NOT NULL DEFAULT '{}'::jsonb")
    op.execute("ALTER TABLE crew_stage_item DROP CONSTRAINT IF EXISTS crew_stage_item_kind_check")
    op.execute("""
        ALTER TABLE crew_stage_item ADD CONSTRAINT crew_stage_item_kind_check
        CHECK (kind IN ('proposta', 'replica', 'achado', 'resposta', 'conferencia', 'parecer'))
    """)


def downgrade() -> None:
    op.execute("DELETE FROM crew_stage_item WHERE kind = 'parecer'")
    op.execute("ALTER TABLE crew_stage_item DROP CONSTRAINT IF EXISTS crew_stage_item_kind_check")
    op.execute("""
        ALTER TABLE crew_stage_item ADD CONSTRAINT crew_stage_item_kind_check
        CHECK (kind IN ('proposta', 'replica', 'achado', 'resposta', 'conferencia'))
    """)
    op.execute("ALTER TABLE crew_stage DROP COLUMN IF EXISTS papeis")
