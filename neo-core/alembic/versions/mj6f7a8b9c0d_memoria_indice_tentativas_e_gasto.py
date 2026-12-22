"""Índice de contexto: tentativas por mensagem e livro de gasto (fai_20261205_sstb).

- `memoria_indice_trabalho` ganha `tentativas`, `proxima_em` e `erro`. Uma mensagem que o
  provedor recusa espera e tenta de novo, até `[indice] tentativas_max`, sem segurar as outras.
- `memoria_indice_gasto` soma o gasto por dia e origem. O teto do dia é conferido antes de cada
  chamada e vale entre reinícios.
- O gatilho zera as tentativas quando o texto da mensagem muda.

Aditiva: as colunas novas têm padrão, então o código anterior continua gravando na fila.
"""
import sqlalchemy as sa
from alembic import op

revision = "mj6f7a8b9c0d"
down_revision = "mi5e6f7a8b9c"
branch_labels = None
depends_on = None


def _funcao(reinicia: str) -> str:
    return f"""
        CREATE OR REPLACE FUNCTION memoria_indice_enfileirar() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                IF (OLD.content, OLD.role, OLD.tool_call_id, OLD.created_at)
                    IS NOT DISTINCT FROM
                   (NEW.content, NEW.role, NEW.tool_call_id, NEW.created_at) THEN
                    RETURN NEW;
                END IF;
                DELETE FROM memoria_indice WHERE mensagem_id = NEW.id;
            END IF;
            IF NEW.role IN ('user', 'assistant') AND NEW.tool_call_id IS NULL THEN
                INSERT INTO memoria_indice_trabalho (mensagem_id, data, historico)
                VALUES (NEW.id, NEW.created_at, false)
                ON CONFLICT (mensagem_id) DO UPDATE
                    SET versao = NULL, data = EXCLUDED.data{reinicia};
            ELSE
                DELETE FROM memoria_indice_trabalho WHERE mensagem_id = NEW.id;
            END IF;
            RETURN NEW;
        END;
        $$
    """


def upgrade() -> None:
    op.add_column(
        "memoria_indice_trabalho",
        sa.Column("tentativas", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("memoria_indice_trabalho", sa.Column("proxima_em", sa.DateTime(timezone=True)))
    op.add_column("memoria_indice_trabalho", sa.Column("erro", sa.Text()))
    op.create_table(
        "memoria_indice_gasto",
        sa.Column("dia", sa.Date(), primary_key=True),
        sa.Column("origem", sa.Text(), primary_key=True),
        sa.Column("custo_usd", sa.Numeric(14, 10), nullable=False, server_default="0"),
        sa.Column("tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("chamadas", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "atualizado_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now(),
        ),
    )
    op.execute(_funcao(", tentativas = 0, erro = NULL, proxima_em = NULL"))


def downgrade() -> None:
    op.execute(_funcao(""))
    op.drop_table("memoria_indice_gasto")
    op.drop_column("memoria_indice_trabalho", "erro")
    op.drop_column("memoria_indice_trabalho", "proxima_em")
    op.drop_column("memoria_indice_trabalho", "tentativas")
