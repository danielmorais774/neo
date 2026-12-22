"""Índice de contexto em sombra e fila durável de mensagens."""
import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision = "mi5e6f7a8b9c"
down_revision = "kd5e6f7a8b9c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memoria_indice_trabalho",
        sa.Column("mensagem_id", sa.Uuid(), sa.ForeignKey("conversation_message.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("data", sa.DateTime(), nullable=False),
        sa.Column("historico", sa.Boolean(), nullable=False),
        sa.Column("versao", sa.Text()),
    )
    op.create_index("ix_memoria_indice_trabalho_ordem", "memoria_indice_trabalho", ["historico", "data", "mensagem_id"])
    op.create_table(
        "memoria_indice",
        sa.Column("mensagem_id", sa.Uuid(), sa.ForeignKey("conversation_message.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("posicao", sa.Integer(), primary_key=True),
        sa.Column("inicio", sa.Integer(), nullable=False),
        sa.Column("trecho", sa.Text(), nullable=False),
        sa.Column("data", sa.DateTime(), nullable=False),
        sa.Column("versao", sa.Text(), nullable=False),
        sa.Column("modelo", sa.Text(), nullable=False),
        sa.Column("dimensoes", sa.Integer(), nullable=False),
        sa.Column("vetor", Vector(), nullable=False),
        sa.CheckConstraint("vector_dims(vetor) = dimensoes", name="ck_memoria_indice_dimensoes"),
    )
    op.execute("""
        CREATE FUNCTION memoria_indice_enfileirar() RETURNS trigger LANGUAGE plpgsql AS $$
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
                    SET versao = NULL, data = EXCLUDED.data;
            ELSE
                DELETE FROM memoria_indice_trabalho WHERE mensagem_id = NEW.id;
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER memoria_indice_enfileirar
        AFTER INSERT OR UPDATE OF content, role, tool_call_id, created_at ON conversation_message
        FOR EACH ROW EXECUTE FUNCTION memoria_indice_enfileirar()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER memoria_indice_enfileirar ON conversation_message")
    op.execute("DROP FUNCTION memoria_indice_enfileirar()")
    op.drop_table("memoria_indice")
    op.drop_table("memoria_indice_trabalho")
