"""Identity of a browser operation, independent of the model's wording.

Revision ID: op1d2e3m4a5n
Revises: bs1f2l3h4a5d
"""
from alembic import op

revision = "op1d2e3m4a5n"
down_revision = "bs1f2l3h4a5d"
branch_labels = None
depends_on = None


def upgrade():
    # NULL preserves jobs created before operation tracking and other job kinds.
    op.execute("ALTER TABLE agent_job ADD COLUMN IF NOT EXISTS operation_id UUID")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_agent_job_operation_id ON agent_job (operation_id)")


def downgrade():
    op.execute("DROP INDEX IF EXISTS ux_agent_job_operation_id")
    op.execute("ALTER TABLE agent_job DROP COLUMN IF EXISTS operation_id")
