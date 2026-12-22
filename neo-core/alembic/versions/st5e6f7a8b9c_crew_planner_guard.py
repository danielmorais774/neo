"""Planner P6: derived authorizations, root pendencies and the owner's answers.

All additive. Roots created before P6 keep working: a graph without accounts never opens a pendency, and a plan
recording asked by the owner gets a grant with origin `dono`.
"""

from alembic import op

revision = "st5e6f7a8b9c"
down_revision = "st4d5e6f7a8b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Derived authorization (§3 of the planner plan): one row per effect, bound to the exact dispatch or content.
    # `binding` is the idempotency key inside a root: the same effect on the same binding is never granted twice.
    op.execute("""
        CREATE TABLE crew_planner_grant (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            root_id uuid NOT NULL,
            agreement_version integer NOT NULL,
            agreement_hash text NOT NULL,
            action text NOT NULL,
            target text NOT NULL,
            binding text NOT NULL,
            scope jsonb NOT NULL,
            origin text NOT NULL CHECK (origin IN ('pedido', 'dono')),
            status text NOT NULL DEFAULT 'ativa' CHECK (status IN ('ativa', 'usada', 'revogada', 'expirada')),
            expires_at timestamptz NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            closed_at timestamptz,
            reason text,
            UNIQUE (user_id, root_id, action, target, binding),
            FOREIGN KEY (user_id, root_id) REFERENCES crew_task (user_id, id)
        )
    """)
    # Durable pendency of the root, valid before the first dispatch and after an attempt expires (§6 Intervenções).
    # One open pendency per root, cause and target; it can hold several nodes.
    op.execute("""
        CREATE TABLE crew_planner_pending (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            root_id uuid NOT NULL,
            cause text NOT NULL CHECK (cause IN ('credencial', 'pausa', 'acordo_expirado')),
            target text NOT NULL,
            status text NOT NULL DEFAULT 'aberta'
                CHECK (status IN ('aberta', 'resolvida', 'recusada', 'expirada', 'cancelada')),
            nodes jsonb NOT NULL DEFAULT '[]'::jsonb,
            payload jsonb NOT NULL,
            version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
            checks integer NOT NULL DEFAULT 0 CHECK (checks >= 0),
            checked_at timestamptz,
            recheck boolean NOT NULL DEFAULT false,
            deadline timestamptz NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            resolved_at timestamptz,
            resolution jsonb,
            FOREIGN KEY (user_id, root_id) REFERENCES crew_task (user_id, id)
        )
    """)
    op.execute("CREATE UNIQUE INDEX crew_planner_pending_open ON crew_planner_pending (user_id, root_id, cause, target) "
               "WHERE status = 'aberta'")
    # An answer is consumed once: the same submission returns the first result, never a second release.
    op.execute("""
        CREATE TABLE crew_planner_answer (
            user_id uuid NOT NULL,
            submission_id uuid NOT NULL,
            root_id uuid NOT NULL,
            pending_id uuid,
            decision text NOT NULL,
            result jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, submission_id),
            FOREIGN KEY (user_id, root_id) REFERENCES crew_task (user_id, id)
        )
    """)
    op.execute("ALTER TABLE crew_planner_node DROP CONSTRAINT crew_planner_node_status_check")
    op.execute("""
        ALTER TABLE crew_planner_node ADD CONSTRAINT crew_planner_node_status_check CHECK (status IN (
            'pendente', 'na_fila', 'gravado', 'recusado', 'falhou', 'descartado', 'aguardando', 'incompleto'))
    """)
    op.execute("ALTER TABLE crew_planner_record DROP CONSTRAINT crew_planner_record_status_check")
    op.execute("""
        ALTER TABLE crew_planner_record ADD CONSTRAINT crew_planner_record_status_check CHECK (status IN (
            'pendente', 'gravado', 'falhou', 'divergente', 'cancelado'))
    """)
    op.execute("ALTER TABLE crew_planner_record ADD COLUMN grant_id uuid REFERENCES crew_planner_grant (id)")


def downgrade() -> None:
    op.execute("ALTER TABLE crew_planner_record DROP COLUMN grant_id")
    op.execute("UPDATE crew_planner_record SET status = 'falhou' WHERE status = 'cancelado'")
    op.execute("ALTER TABLE crew_planner_record DROP CONSTRAINT crew_planner_record_status_check")
    op.execute("""
        ALTER TABLE crew_planner_record ADD CONSTRAINT crew_planner_record_status_check CHECK (status IN (
            'pendente', 'gravado', 'falhou', 'divergente'))
    """)
    op.execute("UPDATE crew_planner_node SET status = 'falhou' WHERE status IN ('aguardando', 'incompleto')")
    op.execute("ALTER TABLE crew_planner_node DROP CONSTRAINT crew_planner_node_status_check")
    op.execute("""
        ALTER TABLE crew_planner_node ADD CONSTRAINT crew_planner_node_status_check CHECK (status IN (
            'pendente', 'na_fila', 'gravado', 'recusado', 'falhou', 'descartado'))
    """)
    for table in ("crew_planner_answer", "crew_planner_pending", "crew_planner_grant"):
        op.drop_table(table)
