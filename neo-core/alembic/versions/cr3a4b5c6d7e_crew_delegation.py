"""Persist assignment credentials and consultation replies for the Oficina."""

from alembic import op

revision = "cr3a4b5c6d7e"
down_revision = "cr2a3b4c5d6e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        UPDATE crew_mcp_server SET enabled = true, endpoint = '/api/v1/crew/mcp'
        WHERE name = 'neo-crew' AND endpoint IS NULL
    """)
    op.execute("ALTER TABLE crew_assignment ADD COLUMN mcp_token_hash text")
    op.execute("""
        CREATE UNIQUE INDEX uq_crew_mcp_token ON crew_assignment (user_id, mcp_token_hash)
        WHERE mcp_token_hash IS NOT NULL
    """)
    op.execute("""
        ALTER TABLE crew_task
            ADD COLUMN delegated_by uuid,
            ADD COLUMN delegation_key uuid,
            ADD COLUMN delegation_reply text,
            ADD CONSTRAINT fk_crew_delegator FOREIGN KEY (user_id, delegated_by)
                REFERENCES crew_assignment (user_id, id),
            ADD CONSTRAINT uq_crew_delegation UNIQUE (user_id, delegated_by, delegation_key),
            ADD CONSTRAINT ck_crew_delegation CHECK (
                (delegated_by IS NULL AND delegation_key IS NULL AND delegation_reply IS NULL)
                OR (delegated_by IS NOT NULL AND delegation_key IS NOT NULL AND parent_id IS NOT NULL)
            )
    """)
    op.execute("""
        CREATE INDEX ix_crew_delegation_root ON crew_task (user_id, root_id)
        WHERE delegated_by IS NOT NULL
    """)


def downgrade() -> None:
    op.execute("""
        UPDATE crew_mcp_server SET enabled = false, endpoint = NULL
        WHERE name = 'neo-crew' AND endpoint = '/api/v1/crew/mcp'
    """)
    op.drop_index("ix_crew_delegation_root", table_name="crew_task")
    for name, kind in (("ck_crew_delegation", "check"), ("uq_crew_delegation", "unique"),
                       ("fk_crew_delegator", "foreignkey")):
        op.drop_constraint(name, "crew_task", type_=kind)
    for name in ("delegation_reply", "delegation_key", "delegated_by"):
        op.drop_column("crew_task", name)
    op.drop_index("uq_crew_mcp_token", table_name="crew_assignment")
    op.drop_column("crew_assignment", "mcp_token_hash")
