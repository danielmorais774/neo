"""create_web_via_host

Memória por host da escada de vias de acesso (docs/noticias-plan.md §7.2): qual
via deu a matéria completa em cada site, quando o acesso direto foi testado por
último e as últimas tentativas. Lida e escrita por SQL cru em
``modules/web_search/vias.py:MemoriaDeVias`` — sem modelo SQLModel.

Aditiva e idempotente. Rollback = dropar a tabela (o Neo só esquece as vias).

Revision ID: j3k4l5m6n7o9
Revises: i2j3k4l5m6n8
Create Date: 2026-11-22 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "j3k4l5m6n7o9"
down_revision: Union[str, Sequence[str], None] = "i2j3k4l5m6n8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if not insp.has_table("web_via_host"):
        op.create_table(
            "web_via_host",
            sa.Column("host", sa.String(length=255), primary_key=True),
            sa.Column("via", sa.String(length=20), nullable=False),
            sa.Column("veredito", sa.String(length=10), nullable=False),
            sa.Column("palavras", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("verificado_em", sa.DateTime(), nullable=False),
            sa.Column("direto_testado_em", sa.DateTime(), nullable=True),
            sa.Column("falhas_seguidas", sa.Integer(), nullable=False, server_default="0"),
            sa.Column(
                "tentativas", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
            ),
        )


def downgrade() -> None:
    op.drop_table("web_via_host")
