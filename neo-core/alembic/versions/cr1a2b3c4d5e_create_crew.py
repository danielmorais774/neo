"""Create the Oficina tables.

Revision ID: cr1a2b3c4d5e
Revises: ew1a2b3c4d5e
"""
from alembic import op

revision = "cr1a2b3c4d5e"
down_revision = "ew1a2b3c4d5e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE crew_account (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            provider text NOT NULL,
            host text NOT NULL DEFAULT 'mac',
            label text NOT NULL,
            profile_dir text,
            status text NOT NULL DEFAULT 'offline',
            quota jsonb,
            checked_at timestamptz,
            UNIQUE (user_id, id),
            UNIQUE (user_id, provider, host, label)
        )
    """)
    op.execute("""
        CREATE TABLE crew_agent (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            handle text NOT NULL,
            name text NOT NULL,
            provider text NOT NULL,
            enabled boolean NOT NULL DEFAULT true,
            spec jsonb NOT NULL,
            UNIQUE (user_id, id),
            UNIQUE (user_id, handle)
        )
    """)
    op.execute("""
        CREATE TABLE crew_mcp_server (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            name text NOT NULL,
            transport text NOT NULL,
            endpoint text,
            agents uuid[],
            enabled boolean NOT NULL DEFAULT false,
            UNIQUE (user_id, name)
        )
    """)
    op.execute("""
        CREATE TABLE crew_room (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            slug text NOT NULL,
            name text NOT NULL,
            zion_domain text NOT NULL CHECK (zion_domain <> ''),
            settings jsonb NOT NULL DEFAULT '{}',
            position integer NOT NULL DEFAULT 0,
            archived_at timestamptz,
            UNIQUE (user_id, id)
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_crew_room_active_domain ON crew_room (user_id, zion_domain)
        WHERE archived_at IS NULL
    """)
    op.execute("""
        CREATE TABLE crew_room_member (
            user_id uuid NOT NULL,
            room_id uuid NOT NULL,
            agent_id uuid NOT NULL,
            PRIMARY KEY (user_id, room_id, agent_id),
            FOREIGN KEY (user_id, room_id) REFERENCES crew_room (user_id, id),
            FOREIGN KEY (user_id, agent_id) REFERENCES crew_agent (user_id, id)
        )
    """)
    op.execute("""
        CREATE TABLE crew_task (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            room_id uuid NOT NULL,
            root_id uuid NOT NULL,
            parent_id uuid,
            submission_id uuid,
            recipe text NOT NULL,
            owner_agent_id uuid NOT NULL,
            title text NOT NULL,
            request text NOT NULL,
            origin text NOT NULL,
            trust text NOT NULL CHECK (trust IN ('owner', 'external')),
            depends_on uuid[] NOT NULL DEFAULT '{}',
            zion_refs jsonb NOT NULL DEFAULT '[]',
            revision integer NOT NULL DEFAULT 1,
            status text NOT NULL DEFAULT 'proposed',
            created_at timestamptz NOT NULL DEFAULT now(),
            approved_at timestamptz,
            finished_at timestamptz,
            UNIQUE (user_id, id),
            UNIQUE (user_id, submission_id),
            FOREIGN KEY (user_id, room_id, owner_agent_id)
                REFERENCES crew_room_member (user_id, room_id, agent_id),
            FOREIGN KEY (user_id, root_id) REFERENCES crew_task (user_id, id),
            FOREIGN KEY (user_id, parent_id) REFERENCES crew_task (user_id, id)
        )
    """)
    op.execute("CREATE INDEX ix_crew_task_room ON crew_task (user_id, room_id, created_at)")
    op.execute("""
        CREATE TABLE crew_assignment (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            task_id uuid NOT NULL,
            agent_id uuid NOT NULL,
            account_id uuid,
            attempt integer NOT NULL,
            repo text,
            worktree text,
            branch text,
            provider_session_id text,
            zion_session_id text,
            status text NOT NULL,
            exit jsonb,
            summary text,
            started_at timestamptz,
            ended_at timestamptz,
            UNIQUE (user_id, id),
            UNIQUE (user_id, task_id, agent_id, attempt),
            FOREIGN KEY (user_id, task_id) REFERENCES crew_task (user_id, id),
            FOREIGN KEY (user_id, agent_id) REFERENCES crew_agent (user_id, id),
            FOREIGN KEY (user_id, account_id) REFERENCES crew_account (user_id, id)
        )
    """)
    op.execute("""
        CREATE TABLE crew_event (
            user_id uuid NOT NULL,
            assignment_id uuid NOT NULL,
            seq integer NOT NULL,
            type text NOT NULL,
            payload jsonb NOT NULL DEFAULT '{}',
            at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, assignment_id, seq),
            FOREIGN KEY (user_id, assignment_id) REFERENCES crew_assignment (user_id, id)
        )
    """)
    op.execute("""
        CREATE TABLE crew_request (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            assignment_id uuid NOT NULL,
            kind text NOT NULL CHECK (kind IN ('permission', 'question', 'plan_approval')),
            payload jsonb NOT NULL,
            options jsonb NOT NULL,
            deadline timestamptz NOT NULL,
            status text NOT NULL,
            answer jsonb,
            answered_at timestamptz,
            FOREIGN KEY (user_id, assignment_id) REFERENCES crew_assignment (user_id, id)
        )
    """)
    op.execute("""
        CREATE TABLE crew_message (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            room_id uuid NOT NULL,
            task_id uuid,
            author text NOT NULL,
            text text NOT NULL,
            at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (user_id, room_id) REFERENCES crew_room (user_id, id),
            FOREIGN KEY (user_id, task_id) REFERENCES crew_task (user_id, id)
        )
    """)


def downgrade() -> None:
    for table in (
        "crew_message", "crew_request", "crew_event", "crew_assignment", "crew_task",
        "crew_room_member", "crew_room", "crew_mcp_server", "crew_agent", "crew_account",
    ):
        op.drop_table(table)
