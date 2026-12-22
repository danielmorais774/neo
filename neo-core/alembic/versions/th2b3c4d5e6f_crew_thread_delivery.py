"""Record conversation events in delivery order, including late answers and promoted asides."""

from alembic import op

revision = "th2b3c4d5e6f"
down_revision = "th1a2b3c4d5e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE crew_thread_event (
            user_id uuid NOT NULL,
            room_id uuid NOT NULL,
            thread_id uuid NOT NULL,
            seq bigint NOT NULL CHECK (seq > 0),
            root_id uuid NOT NULL,
            source_id uuid NOT NULL,
            author_id uuid,
            kind text NOT NULL CHECK (kind IN ('answer', 'summary', 'aside', 'notice')),
            body text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            PRIMARY KEY (user_id, thread_id, seq),
            FOREIGN KEY (user_id, room_id, thread_id, root_id)
                REFERENCES crew_task (user_id, room_id, thread_id, id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX ix_crew_thread_event_root ON crew_thread_event (user_id, root_id)")
    op.execute("CREATE INDEX ix_crew_thread_event_source ON crew_thread_event (user_id, thread_id, source_id)")
    op.execute("""
        CREATE INDEX ix_crew_task_asides ON crew_task (user_id, room_id, thread_id, aside_of)
        WHERE aside_of IS NOT NULL
    """)
    op.execute("""
        ALTER TABLE crew_thread_session ADD COLUMN pending_assignment_id uuid,
            ADD COLUMN device_id text, ADD COLUMN repo text, ADD COLUMN origin_assignment_id uuid,
            ADD COLUMN delivered_user_through bigint NOT NULL DEFAULT 0,
            ADD COLUMN opened_through bigint NOT NULL DEFAULT 0,
            ADD COLUMN quoted_refs uuid[] NOT NULL DEFAULT '{}'
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE crew_thread_session DROP COLUMN pending_assignment_id,
            DROP COLUMN device_id, DROP COLUMN repo, DROP COLUMN origin_assignment_id,
            DROP COLUMN delivered_user_through, DROP COLUMN opened_through, DROP COLUMN quoted_refs
    """)
    op.execute("DROP INDEX ix_crew_task_asides")
    op.drop_table("crew_thread_event")
