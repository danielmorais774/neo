"""Give each direct conversation its own identity and migrate the existing turns."""

from alembic import op

revision = "dc1a2b3c4d5e"
down_revision = "sk1a2b3c4d5e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Switch all Core writers with this migration. The lock covers the backfill and validation.
    op.execute("LOCK TABLE crew_task IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        CREATE TABLE crew_direct_conversation (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            room_id uuid NOT NULL,
            bot_id uuid NOT NULL,
            title text NOT NULL CHECK (char_length(btrim(title)) BETWEEN 1 AND 120),
            is_default boolean NOT NULL DEFAULT false,
            auto_title boolean NOT NULL DEFAULT false,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (user_id, room_id, id),
            FOREIGN KEY (user_id, room_id) REFERENCES crew_room (user_id, id),
            FOREIGN KEY (user_id, bot_id) REFERENCES crew_agent (user_id, id)
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_crew_direct_default
        ON crew_direct_conversation (user_id, room_id, bot_id) WHERE is_default
    """)
    op.execute("""
        INSERT INTO crew_direct_conversation (id, user_id, room_id, bot_id, title, is_default, created_at)
        SELECT gen_random_uuid(), user_id, room_id, CAST(approval->>'direct_bot' AS uuid),
               'Conversa anterior', true, min(created_at)
        FROM crew_task WHERE id = root_id AND approval->>'direct_bot' IS NOT NULL
        GROUP BY user_id, room_id, CAST(approval->>'direct_bot' AS uuid)
    """)
    op.execute("ALTER TABLE crew_task ADD COLUMN direct_conversation_id uuid")
    op.execute("""
        UPDATE crew_task task SET direct_conversation_id = conversation.id
        FROM crew_direct_conversation conversation
        WHERE (task.user_id, task.room_id) = (conversation.user_id, conversation.room_id)
            AND task.id = task.root_id AND task.approval->>'direct_bot' = CAST(conversation.bot_id AS text)
    """)
    op.execute("""
        ALTER TABLE crew_task
            ADD CONSTRAINT crew_task_direct_conversation_shape CHECK (
                (direct_conversation_id IS NOT NULL) = (id = root_id AND approval->>'direct_bot' IS NOT NULL)
                AND (direct_conversation_id IS NULL OR thread_id IS NULL)
            ),
            ADD CONSTRAINT crew_task_direct_conversation_fk FOREIGN KEY (user_id, room_id, direct_conversation_id)
                REFERENCES crew_direct_conversation (user_id, room_id, id)
    """)
    op.execute("""
        CREATE INDEX ix_crew_task_direct_conversation
        ON crew_task (user_id, room_id, direct_conversation_id, created_at DESC, id)
        WHERE direct_conversation_id IS NOT NULL
    """)
    op.execute("CREATE INDEX ix_crew_direct_user ON crew_direct_conversation (user_id, created_at DESC)")


def downgrade() -> None:
    op.execute("ALTER TABLE crew_task DROP COLUMN direct_conversation_id")
    op.drop_table("crew_direct_conversation")
