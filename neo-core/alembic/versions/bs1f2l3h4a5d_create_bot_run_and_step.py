"""create_bot_run_and_step

Sessão filha (docs/bots-sessao-filha-plan.md §6): o Neo delega o trabalho
pesado do bloco do canal a uma sessão dele mesmo. Os nomes já são os do repasse
entre bots (docs/bots-repasse-plan.md §3), com só as colunas que este degrau usa;
`plan`, `depends_on`, `condition`, `output_schema`, `scopes`, `tokens` entram na
O1–O5 sem renomear nada.

- ``bot_run``: um pedido dele (a mensagem no pai) → uma corrida.
- ``bot_step``: a etapa; ``session_id`` é a sessão filha, ``job_id`` o
  ``agent_job`` que a roda, ``resumes_step_id`` a etapa cuja sessão uma alteração
  reaproveita (S3), ``input`` o briefing e ``output`` o envelope ``neo_answer@1``.

SQL cru em ``core/bots/self/store.py``, sem modelo SQLModel. Aditiva e
idempotente; com ``[delegation] mode = "off"`` (padrão) nada lê as tabelas.
Rollback = dropar as duas.

Revision ID: bs1f2l3h4a5d
Revises: pa7b8s9e0n1c
Create Date: 2026-11-28 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "bs1f2l3h4a5d"
down_revision: Union[str, Sequence[str], None] = "pa7b8s9e0n1c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if not insp.has_table("bot_run"):
        op.create_table(
            "bot_run",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("origin_session_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("origin_message_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("text", sa.Text(), nullable=False, server_default=sa.text("''")),
            sa.Column("status", sa.String(length=16), nullable=False, server_default=sa.text("'running'")),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
            sa.Column("finished_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_bot_run_origin", "bot_run", ["origin_session_id", "created_at"])
    if not insp.has_table("bot_step"):
        op.create_table(
            "bot_step",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("bot_run.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("key", sa.String(length=32), nullable=False, server_default=sa.text("'main'")),
            sa.Column("bot", sa.String(length=32), nullable=False, server_default=sa.text("'neo'")),
            sa.Column("kind", sa.String(length=16), nullable=False, server_default=sa.text("'bot'")),
            sa.Column("title", sa.Text(), nullable=False, server_default=sa.text("''")),
            sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("resumes_step_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("input", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("output", postgresql.JSONB(), nullable=True),
            sa.Column("status", sa.String(length=16), nullable=False, server_default=sa.text("'ready'")),
            sa.Column("rounds", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("error", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
            sa.Column("finished_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_bot_step_run", "bot_step", ["run_id"])
        op.create_index("ix_bot_step_session", "bot_step", ["session_id"])


def downgrade() -> None:
    op.drop_table("bot_step")
    op.drop_table("bot_run")
