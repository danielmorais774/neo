"""Persist room conversations and move the existing room history to Geral."""

from alembic import op

revision = "th1a2b3c4d5e"
down_revision = "st5e6f7a8b9c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Pause old Core writers for the migration and restart them on the new revision.
    # Take the locks before the backfill so there are no gaps between copying and enforcing the links.
    op.execute("LOCK TABLE crew_room, crew_task, crew_stage IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        CREATE TABLE crew_room_thread (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            room_id uuid NOT NULL,
            title text NOT NULL,
            is_default boolean NOT NULL DEFAULT false,
            chat_context jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(chat_context) = 'object'),
            last_seq bigint NOT NULL DEFAULT 0 CHECK (last_seq >= 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (user_id, id),
            UNIQUE (user_id, room_id, id),
            FOREIGN KEY (user_id, room_id) REFERENCES crew_room (user_id, id) ON DELETE CASCADE
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_crew_room_thread_default ON crew_room_thread (user_id, room_id) WHERE is_default
    """)
    op.execute("""
        CREATE TABLE crew_thread_session (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            thread_id uuid NOT NULL,
            agent_id uuid NOT NULL,
            provider text NOT NULL CHECK (provider IN ('claude', 'codex')),
            profile text NOT NULL,
            model text,
            provider_session_id text,
            zion_session_id text,
            workdir text,
            base_sha text,
            delivered_through bigint NOT NULL DEFAULT 0 CHECK (delivered_through >= 0),
            status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'ended', 'lost')),
            end_reason text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            ended_at timestamptz,
            FOREIGN KEY (user_id, thread_id) REFERENCES crew_room_thread (user_id, id) ON DELETE CASCADE,
            FOREIGN KEY (user_id, agent_id) REFERENCES crew_agent (user_id, id)
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_crew_thread_session_active
        ON crew_thread_session (user_id, thread_id, agent_id) WHERE status = 'active'
    """)
    op.execute("""
        ALTER TABLE crew_task
            ADD COLUMN thread_id uuid,
            ADD COLUMN thread_seq bigint,
            ADD COLUMN reply_to uuid,
            ADD COLUMN aside_of uuid,
            ADD COLUMN aside_promoted_at timestamptz
    """)
    op.execute("ALTER TABLE crew_stage ADD COLUMN thread_id uuid")
    op.execute("""
        INSERT INTO crew_room_thread (id, user_id, room_id, title, is_default, chat_context)
        SELECT gen_random_uuid(), user_id, id, 'Geral', true,
            CASE WHEN jsonb_typeof(settings->'chat_context') = 'object'
                 THEN settings->'chat_context' ELSE '{}'::jsonb END
        FROM crew_room WHERE zion_domain <> '~direct'
    """)
    op.execute("""
        WITH ordered AS (
            SELECT t.user_id, t.id, thread.id AS thread_id,
                row_number() OVER (PARTITION BY thread.id ORDER BY t.created_at, t.id) AS seq
            FROM crew_task t JOIN crew_room_thread thread
                ON (thread.user_id, thread.room_id) = (t.user_id, t.room_id)
            WHERE t.id = t.root_id AND t.approval->>'direct_bot' IS NULL
        )
        UPDATE crew_task t SET thread_id = ordered.thread_id, thread_seq = ordered.seq
        FROM ordered WHERE (t.user_id, t.id) = (ordered.user_id, ordered.id)
    """)
    op.execute("""
        UPDATE crew_room_thread thread SET last_seq = roots.max_seq
        FROM (SELECT thread_id, max(thread_seq) AS max_seq FROM crew_task GROUP BY thread_id) roots
        WHERE thread.id = roots.thread_id
    """)
    op.execute("""
        UPDATE crew_stage stage SET thread_id = thread.id
        FROM crew_room_thread thread WHERE (stage.user_id, stage.room_id) = (thread.user_id, thread.room_id)
    """)
    # Validate the transition as part of installing the constraints. Direct chats, including those
    # that refer to a project room, and children have no independent conversation or sequence.
    op.execute("""
        ALTER TABLE crew_task
            ADD CONSTRAINT crew_task_thread_shape CHECK (
                (thread_id IS NULL) = (thread_seq IS NULL)
                AND (thread_id IS NOT NULL) = (id = root_id AND approval->>'direct_bot' IS NULL)
                AND (thread_seq IS NULL OR thread_seq > 0)
                AND (thread_id IS NOT NULL OR (reply_to IS NULL AND aside_of IS NULL))
                AND (aside_promoted_at IS NULL OR aside_of IS NOT NULL)
            ),
            ADD CONSTRAINT crew_task_thread_fk FOREIGN KEY (user_id, room_id, thread_id)
                REFERENCES crew_room_thread (user_id, room_id, id),
            ADD CONSTRAINT crew_task_thread_root_key UNIQUE (user_id, room_id, thread_id, id)
    """)
    op.execute("""
        ALTER TABLE crew_stage
            ALTER COLUMN thread_id SET NOT NULL,
            ADD CONSTRAINT crew_stage_thread_fk FOREIGN KEY (user_id, room_id, thread_id)
                REFERENCES crew_room_thread (user_id, room_id, id),
            ADD CONSTRAINT crew_stage_root_thread_fk FOREIGN KEY (user_id, room_id, thread_id, root_id)
                REFERENCES crew_task (user_id, room_id, thread_id, id)
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_crew_task_thread_seq
        ON crew_task (user_id, room_id, thread_id, thread_seq) WHERE thread_id IS NOT NULL
    """)
    op.execute("""
        CREATE INDEX ix_crew_task_thread_created
        ON crew_task (user_id, room_id, thread_id, created_at DESC, id) WHERE thread_id IS NOT NULL
    """)
    op.execute("""
        CREATE INDEX ix_crew_stage_thread_created ON crew_stage (user_id, room_id, thread_id, created_at DESC)
    """)


def downgrade() -> None:
    op.execute("DROP INDEX ix_crew_stage_thread_created")
    op.execute("DROP INDEX ix_crew_task_thread_created")
    op.execute("DROP INDEX uq_crew_task_thread_seq")
    op.execute("ALTER TABLE crew_stage DROP COLUMN thread_id")
    op.execute("""
        ALTER TABLE crew_task DROP CONSTRAINT crew_task_thread_shape,
            DROP COLUMN thread_id, DROP COLUMN thread_seq, DROP COLUMN reply_to,
            DROP COLUMN aside_of, DROP COLUMN aside_promoted_at
    """)
    op.drop_table("crew_thread_session")
    op.drop_table("crew_room_thread")
