"""Number task attempts within the approved revision."""

from alembic import op

revision = "wp3c4d5e6f7a"
down_revision = "wp2b3c4d5e6f"
branch_labels = None
depends_on = None

OLD_KEY = "crew_assignment_user_id_task_id_agent_id_attempt_key"


def upgrade() -> None:
    # uq_crew_assignment_attempt already enforces uniqueness within a revision.
    op.drop_constraint(OLD_KEY, "crew_assignment", type_="unique")


def downgrade() -> None:
    # The old constraint rejects histories with the same attempt in two revisions.
    # Let Postgres reject the downgrade atomically when it would break that history.
    op.create_unique_constraint(OLD_KEY, "crew_assignment", ["user_id", "task_id", "agent_id", "attempt"])
