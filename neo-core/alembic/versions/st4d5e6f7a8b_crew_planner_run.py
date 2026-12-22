"""Run the planner graph (P4): node state, milestone events, plan recordings and proof events.

All four tables are additive. The planner root keeps living in `crew_task`; legacy stages and P2 runs ignore them.
"""

from alembic import op

revision = "st4d5e6f7a8b"
down_revision = "st3c4d5e6f7a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # One row per node of each graph revision. `volta` counts reopenings of the consolidation; every attempt is a new
    # child task, because the Mac accepts each read-only dispatch once.
    op.execute("""
        CREATE TABLE crew_planner_node (
            user_id uuid NOT NULL,
            root_id uuid NOT NULL,
            graph_revision integer NOT NULL CHECK (graph_revision >= 1),
            node_key text NOT NULL,
            status text NOT NULL DEFAULT 'pendente' CHECK (status IN (
                'pendente', 'na_fila', 'gravado', 'recusado', 'falhou', 'descartado')),
            attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            volta integer NOT NULL DEFAULT 0 CHECK (volta >= 0),
            child_id uuid,
            context jsonb,
            outcome jsonb,
            history jsonb NOT NULL DEFAULT '[]'::jsonb,
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, root_id, graph_revision, node_key),
            FOREIGN KEY (user_id, root_id) REFERENCES crew_task (user_id, id)
        )
    """)
    # Milestones, notices and pending decisions. The unique key deduplicates a notification per milestone and version.
    op.execute("""
        CREATE TABLE crew_planner_event (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            root_id uuid NOT NULL,
            kind text NOT NULL CHECK (kind IN ('marco', 'aviso', 'pendencia', 'entrega')),
            key text NOT NULL,
            payload jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (user_id, root_id, kind, key),
            FOREIGN KEY (user_id, root_id) REFERENCES crew_task (user_id, id)
        )
    """)
    # Recording of the plan in the room repository and in Zion. Until P6, only the owner's action creates a row (D10).
    op.execute("""
        CREATE TABLE crew_planner_record (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            root_id uuid NOT NULL,
            stage_id uuid NOT NULL,
            revision integer NOT NULL,
            content_hash text NOT NULL,
            content text NOT NULL,
            destinos jsonb NOT NULL,
            status text NOT NULL DEFAULT 'pendente' CHECK (status IN ('pendente', 'gravado', 'falhou', 'divergente')),
            attempts integer NOT NULL DEFAULT 0,
            result jsonb,
            requested_by text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (user_id, root_id, content_hash),
            FOREIGN KEY (user_id, root_id) REFERENCES crew_task (user_id, id),
            FOREIGN KEY (user_id, stage_id) REFERENCES crew_stage (user_id, id)
        )
    """)
    # `achado_comprovado` outbox (§6 of the planner plan, D11 of the bots memory). One event per finding and proof.
    op.execute("""
        CREATE TABLE crew_stage_proof_event (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            stage_id uuid NOT NULL,
            achado_id uuid NOT NULL,
            prova_hash text NOT NULL,
            author_bot_id uuid,
            payload jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            consumed_at timestamptz,
            UNIQUE (user_id, achado_id, prova_hash),
            FOREIGN KEY (user_id, stage_id) REFERENCES crew_stage (user_id, id)
        )
    """)
    op.execute("CREATE INDEX crew_stage_proof_event_pending ON crew_stage_proof_event (user_id, created_at) "
               "WHERE consumed_at IS NULL")


def downgrade() -> None:
    for table in ("crew_stage_proof_event", "crew_planner_record", "crew_planner_event", "crew_planner_node"):
        op.drop_table(table)
