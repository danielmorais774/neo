"""create_channels

C1 dos canais (docs/canais-plan.md §3): o canal agrega as sessões que nascem do
Neo (#geral: bom dia, voltas do dia, rotina; #agenda: uma sessão por tarefa), e
cada sessão desse tipo é um bloco dele.

- ``channel``: os canais de cada usuário (``geral``, ``agenda``), semeados no
  primeiro uso por ``core/channels/store.py``.
- ``conversation_session.channel_id``: o canal da sessão. Uma coluna = um canal
  só, garantido pelo banco. ``ON DELETE SET NULL``: apagar um canal não apaga
  conversa.
- ``conversation_session.session_key``: a chave do assunto (``day:<dia>``,
  ``task:<id>``…), para o código achar o bloco sem LLM. Única por canal.

Lidas e escritas por SQL direto (``core/channels/store.py``), como a fila de
atenção: o model ``ConversationSession`` não muda, então nada do que já lê
sessão depende desta migration.

Aditiva e idempotente. Rollback = dropar o índice, as colunas e a tabela.

Revision ID: ub3c4d5e6f7a
Revises: sa1f2c3d4e5b
Create Date: 2026-11-25 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "ub3c4d5e6f7a"
down_revision: Union[str, Sequence[str], None] = "sa1f2c3d4e5b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns(table: str) -> set[str]:
    return {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def _indexes(table: str) -> set[str]:
    return {i["name"] for i in inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if not insp.has_table("channel"):
        op.create_table(
            "channel",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("slug", sa.String(length=40), nullable=False),
            sa.Column("name", sa.String(length=80), nullable=False),
            # general: abre bloco novo sozinho · schedule: blocos só nascem de tarefa
            sa.Column("kind", sa.String(length=16), nullable=False),
            sa.Column("live", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("user_id", "slug", name="uq_channel_user_slug"),
        )

    cols = _columns("conversation_session")
    if "channel_id" not in cols:
        op.add_column(
            "conversation_session",
            sa.Column(
                "channel_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("channel.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )
    if "session_key" not in cols:
        op.add_column("conversation_session", sa.Column("session_key", sa.String(length=200), nullable=True))

    idx = _indexes("conversation_session")
    if "ix_conversation_session_channel" not in idx:
        op.create_index(
            "ix_conversation_session_channel", "conversation_session", ["channel_id", "last_activity_at"],
        )
    if "uq_conversation_session_channel_key" not in idx:
        op.create_index(
            "uq_conversation_session_channel_key", "conversation_session", ["channel_id", "session_key"],
            unique=True, postgresql_where=sa.text("session_key IS NOT NULL"),
        )


def downgrade() -> None:
    idx = _indexes("conversation_session")
    for name in ("uq_conversation_session_channel_key", "ix_conversation_session_channel"):
        if name in idx:
            op.drop_index(name, table_name="conversation_session")
    cols = _columns("conversation_session")
    for name in ("session_key", "channel_id"):
        if name in cols:
            op.drop_column("conversation_session", name)
    if inspect(op.get_bind()).has_table("channel"):
        op.drop_table("channel")
