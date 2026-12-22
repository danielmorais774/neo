"""Persist installed Agent Skills by Oficina bot."""

from alembic import op

revision = "sk1a2b3c4d5e"
down_revision = "th3c4d5e6f7a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE crew_bot_skill (
            user_id uuid NOT NULL,
            bot_id uuid NOT NULL,
            id text NOT NULL,
            name text NOT NULL,
            description text NOT NULL,
            body text NOT NULL,
            source_url text NOT NULL,
            PRIMARY KEY (user_id, bot_id, id),
            UNIQUE (user_id, bot_id, name),
            FOREIGN KEY (user_id, bot_id) REFERENCES crew_agent (user_id, id) ON DELETE CASCADE
        )
    """)


def downgrade() -> None:
    op.drop_table("crew_bot_skill")
