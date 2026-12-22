"""Bind selected bots to a live folder and keep its read receipts."""

from alembic import op

revision = "wp2b3c4d5e6f"
down_revision = "wp1a2b3c4d5e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE crew_room_resource ADD COLUMN reader_ids uuid[] NOT NULL DEFAULT '{}'
    """)
    op.execute("""
        CREATE TABLE crew_folder_read (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            assignment_id uuid NOT NULL,
            resource_id uuid NOT NULL,
            alias text NOT NULL,
            path text NOT NULL,
            sha256 text NOT NULL,
            mtime timestamptz NOT NULL,
            read_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (user_id, assignment_id) REFERENCES crew_assignment (user_id, id) ON DELETE CASCADE,
            FOREIGN KEY (user_id, resource_id) REFERENCES crew_resource (user_id, id)
        )
    """)
    op.execute("CREATE INDEX ix_crew_folder_read_assignment ON crew_folder_read (user_id, assignment_id, read_at)")


def downgrade() -> None:
    op.drop_table("crew_folder_read")
    op.drop_column("crew_room_resource", "reader_ids")
