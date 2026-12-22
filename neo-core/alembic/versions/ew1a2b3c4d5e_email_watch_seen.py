"""Diário de decisões e estado da INBOX para o vigia de e-mail."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "ew1a2b3c4d5e"
down_revision = "mn0c1d2e3f4a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "email_watch_state",
        sa.Column("mailbox", sa.Text(), primary_key=True),
        sa.Column("uidvalidity", sa.Text(), nullable=False),
        sa.Column("read_scope", sa.Text(), nullable=False),
    )
    op.create_table(
        "email_watch_seen",
        sa.Column("mailbox", sa.Text(), primary_key=True),
        sa.Column("uidvalidity", sa.Text(), primary_key=True),
        sa.Column("uid", sa.Text(), primary_key=True),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("actions", JSONB(), nullable=False),
        sa.Column("lines", JSONB(), nullable=False),
        sa.Column("rules_hash", sa.String(64), nullable=False),
        sa.Column("model", sa.Text()),
        sa.Column("job_id", sa.Uuid()),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
    )
    op.create_index("ix_email_watch_seen_at", "email_watch_seen", ["seen_at"])
    op.create_index("ix_email_watch_seen_mailbox_at", "email_watch_seen", ["mailbox", "seen_at"])
    op.execute("""
        INSERT INTO email_watch_seen (mailbox, uidvalidity, uid, decision, actions, lines, rules_hash, job_id, note)
        SELECT lower(split_part(spec_json->>'chave', ':', 1)), 'legacy',
               split_part(spec_json->>'chave', ':', 2), 'baseline',
               '[]'::jsonb, '[]'::jsonb, '', id, 'chamado do vigia anterior'
        FROM agent_job
        WHERE kind = 'chamado' AND spec_json->>'chave' ~ '^[^:]+:[0-9]+$'
        ON CONFLICT DO NOTHING
    """)


def downgrade() -> None:
    op.drop_table("email_watch_seen")
    op.drop_table("email_watch_state")
