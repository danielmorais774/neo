"""Add durable solo dispatch and approval evidence to the Oficina."""

from alembic import op

revision = "cr2a3b4c5d6e"
down_revision = "cr1a2b3c4d5e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE crew_task ADD COLUMN approval jsonb")
    op.execute("""
        ALTER TABLE crew_assignment
            ADD COLUMN revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
            ADD COLUMN device_id text,
            ADD COLUMN payload jsonb,
            ADD COLUMN last_seq integer NOT NULL DEFAULT 0 CHECK (last_seq >= 0),
            ADD COLUMN deadline timestamptz,
            ADD COLUMN stop_requested boolean NOT NULL DEFAULT false,
            ADD COLUMN base_sha text,
            ADD COLUMN head_sha text,
            ADD COLUMN result jsonb,
            ADD CONSTRAINT uq_crew_assignment_attempt UNIQUE (user_id, task_id, revision, attempt)
    """)
    op.execute("CREATE INDEX ix_crew_assignment_queue ON crew_assignment (user_id, status, deadline)")


def downgrade() -> None:
    op.drop_index("ix_crew_assignment_queue", table_name="crew_assignment")
    op.drop_constraint("uq_crew_assignment_attempt", "crew_assignment", type_="unique")
    for name in ("revision", "device_id", "payload", "last_seq", "deadline", "stop_requested",
                 "base_sha", "head_sha", "result"):
        op.drop_column("crew_assignment", name)
    op.drop_column("crew_task", "approval")
