"""Add the account workspace catalog and explicit room links."""

from alembic import op

revision = "wp1a2b3c4d5e"
down_revision = "dc1a2b3c4d5e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE crew_resource (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            kind text NOT NULL CHECK (kind IN ('git_repo', 'live_folder')),
            name text NOT NULL CHECK (char_length(btrim(name)) BETWEEN 1 AND 140),
            UNIQUE (user_id, id)
        )
    """)
    op.execute("""
        CREATE TABLE crew_room_resource (
            user_id uuid NOT NULL,
            room_id uuid NOT NULL,
            resource_id uuid NOT NULL,
            alias text NOT NULL CHECK ((alias COLLATE "C") ~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$'),
            pre_selecionado boolean NOT NULL DEFAULT false,
            revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
            PRIMARY KEY (user_id, room_id, resource_id),
            FOREIGN KEY (user_id, room_id) REFERENCES crew_room (user_id, id) ON DELETE CASCADE,
            FOREIGN KEY (user_id, resource_id) REFERENCES crew_resource (user_id, id)
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_crew_room_resource_alias
        ON crew_room_resource (user_id, room_id, lower(alias COLLATE "C"))
    """)


def downgrade() -> None:
    op.drop_table("crew_room_resource")
    op.drop_table("crew_resource")
