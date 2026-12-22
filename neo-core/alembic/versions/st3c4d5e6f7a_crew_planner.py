"""Link the read-only planner agreement and optional stage to the existing task root."""

from alembic import op

revision = "st3c4d5e6f7a"
down_revision = "st2b3c4d5e6f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE crew_planner_agreement (
            user_id uuid NOT NULL,
            root_id uuid NOT NULL,
            version integer NOT NULL CHECK (version >= 1),
            hash text NOT NULL,
            agreement jsonb NOT NULL,
            graph jsonb,
            graph_revision integer NOT NULL CHECK (graph_revision >= 0),
            next_return jsonb,
            consumed_microusd bigint NOT NULL DEFAULT 0 CHECK (consumed_microusd >= 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, root_id, version),
            FOREIGN KEY (user_id, root_id) REFERENCES crew_task (user_id, id)
        )
    """)
    op.execute("""
        ALTER TABLE crew_stage ADD COLUMN root_id uuid,
        ADD CONSTRAINT crew_stage_task_root FOREIGN KEY (user_id, root_id) REFERENCES crew_task (user_id, id)
    """)
    op.execute("CREATE UNIQUE INDEX crew_stage_task_root_idx ON crew_stage (user_id, root_id) WHERE root_id IS NOT NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE crew_stage DROP COLUMN root_id")
    op.drop_table("crew_planner_agreement")
