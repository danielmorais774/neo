"""Record quota measurements and pin the repository of pilot requests."""

from alembic import op

revision = "cr4a5b6c7d8e"
down_revision = "cr3a4b5c6d7e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE crew_task ADD COLUMN requested_repo text")
    op.execute("""
        CREATE TABLE crew_quota_hour (
            user_id uuid NOT NULL,
            account_id uuid NOT NULL,
            hour timestamptz NOT NULL,
            peak_pct double precision NOT NULL CHECK (peak_pct BETWEEN 0 AND 100),
            observed_at timestamptz NOT NULL,
            PRIMARY KEY (user_id, account_id, hour),
            FOREIGN KEY (user_id, account_id) REFERENCES crew_account (user_id, id)
        )
    """)


def downgrade() -> None:
    op.drop_table("crew_quota_hour")
    op.drop_column("crew_task", "requested_repo")
