"""Persist the planning stage of the Oficina: revisions, items, idempotent writes and approvals by hash."""

from alembic import op

revision = "st1a2b3c4d5e"
down_revision = "cr4a5b6c7d8e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE crew_stage (
            id uuid NOT NULL,
            user_id uuid NOT NULL,
            room_id uuid NOT NULL,
            domain text NOT NULL,
            title text NOT NULL,
            plan_path text,
            plan_record text,
            status text NOT NULL DEFAULT 'carta' CHECK (status IN (
                'carta', 'em_curso', 'bloqueada', 'aguardando_aprovacao', 'aprovada', 'cancelada')),
            blocked_reason text,
            revision integer NOT NULL DEFAULT 1 CHECK (revision >= 1),
            revision_hash text NOT NULL,
            carta_hash text,
            required_steps jsonb NOT NULL DEFAULT '[]'::jsonb,
            version integer NOT NULL DEFAULT 1,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, id),
            FOREIGN KEY (user_id, room_id) REFERENCES crew_room (user_id, id)
        )
    """)
    op.execute("CREATE INDEX crew_stage_room ON crew_stage (user_id, room_id, created_at DESC)")
    op.execute("""
        CREATE TABLE crew_stage_revision (
            user_id uuid NOT NULL,
            stage_id uuid NOT NULL,
            revision integer NOT NULL,
            hash text NOT NULL,
            carta jsonb NOT NULL,
            proposta text NOT NULL DEFAULT '',
            created_by text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, stage_id, revision),
            FOREIGN KEY (user_id, stage_id) REFERENCES crew_stage (user_id, id)
        )
    """)
    op.execute("""
        CREATE TABLE crew_stage_write (
            user_id uuid NOT NULL,
            stage_id uuid NOT NULL,
            write_key text NOT NULL,
            content_hash text NOT NULL,
            item_ids uuid[] NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, stage_id, write_key),
            FOREIGN KEY (user_id, stage_id) REFERENCES crew_stage (user_id, id)
        )
    """)
    op.execute("""
        CREATE TABLE crew_stage_item (
            id uuid NOT NULL,
            user_id uuid NOT NULL,
            stage_id uuid NOT NULL,
            kind text NOT NULL CHECK (kind IN ('proposta', 'replica', 'achado', 'resposta', 'conferencia')),
            author_bot_id uuid,
            step text NOT NULL,
            born_in_revision integer NOT NULL,
            write_key text NOT NULL,
            position integer NOT NULL,
            body text NOT NULL DEFAULT '',
            padrao text,
            alvo text,
            gravidade text CHECK (gravidade IN ('bloqueante', 'alta', 'media', 'baixa')),
            evidencia text,
            criterio text,
            responde_a uuid,
            status text NOT NULL DEFAULT 'aberto' CHECK (status IN ('aberto', 'respondido', 'aceito', 'recusado')),
            motivo_recusa text CHECK (motivo_recusa IN ('falso_positivo', 'risco_aceito', 'duplicata', 'fora_do_escopo')),
            resolved_in_revision integer,
            prova jsonb,
            version integer NOT NULL DEFAULT 1,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, id),
            UNIQUE (user_id, stage_id, write_key, position),
            FOREIGN KEY (user_id, stage_id) REFERENCES crew_stage (user_id, id),
            FOREIGN KEY (user_id, stage_id, write_key) REFERENCES crew_stage_write (user_id, stage_id, write_key),
            FOREIGN KEY (user_id, author_bot_id) REFERENCES crew_agent (user_id, id),
            FOREIGN KEY (user_id, responde_a) REFERENCES crew_stage_item (user_id, id),
            CHECK (kind <> 'achado' OR (alvo IS NOT NULL AND evidencia IS NOT NULL AND gravidade IS NOT NULL)),
            CHECK ((status = 'recusado') = (motivo_recusa IS NOT NULL)),
            CHECK (kind <> 'resposta' OR responde_a IS NOT NULL)
        )
    """)
    op.execute("CREATE INDEX crew_stage_item_stage ON crew_stage_item (user_id, stage_id, kind, status)")
    op.execute("""
        CREATE TABLE crew_stage_approval (
            id uuid NOT NULL,
            user_id uuid NOT NULL,
            stage_id uuid NOT NULL,
            kind text NOT NULL CHECK (kind IN ('carta', 'final')),
            revision integer NOT NULL,
            revision_hash text NOT NULL,
            approved_by text NOT NULL,
            decisoes jsonb NOT NULL DEFAULT '{}'::jsonb,
            approved_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, id),
            UNIQUE (user_id, stage_id, kind, revision_hash),
            FOREIGN KEY (user_id, stage_id, revision) REFERENCES crew_stage_revision (user_id, stage_id, revision)
        )
    """)


def downgrade() -> None:
    for table in ("crew_stage_approval", "crew_stage_item", "crew_stage_write", "crew_stage_revision", "crew_stage"):
        op.drop_table(table)
