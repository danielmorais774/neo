"""Track cleanup of closed conversation workspaces on the paired Mac."""

from alembic import op

revision = "th3c4d5e6f7a"
down_revision = "th2b3c4d5e6f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE crew_thread_session
            ADD COLUMN host_close_attempted_at timestamptz,
            ADD COLUMN host_closed_at timestamptz
    """)
    op.execute("""
        CREATE INDEX ix_crew_thread_session_cleanup ON crew_thread_session (
            user_id, COALESCE(host_close_attempted_at, ended_at), id
        ) WHERE status <> 'active' AND host_closed_at IS NULL AND device_id IS NOT NULL
    """)


def downgrade() -> None:
    op.drop_index("ix_crew_thread_session_cleanup", table_name="crew_thread_session")
    op.execute("""
        ALTER TABLE crew_thread_session DROP COLUMN host_close_attempted_at, DROP COLUMN host_closed_at
    """)
