"""Fontes de leitura e conclusão no índice de contexto."""
import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision = "mm9b0c1d2e3f"
down_revision = "ml8a9b0c1d2e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memoria_indice_leitura",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("sessao_id", sa.Uuid(), sa.ForeignKey("conversation_session.id", ondelete="CASCADE"), nullable=False),
        sa.Column("dono_id", sa.Uuid(), nullable=False),
        sa.Column("chave", sa.Uuid(), nullable=False),
        sa.Column("arquivo_id", sa.Uuid(), sa.ForeignKey("stored_file.id", ondelete="CASCADE")),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("agent_job.id", ondelete="CASCADE")),
        sa.Column("origem", sa.Text(), nullable=False),
        sa.Column("localizador", sa.Text(), nullable=False),
        sa.Column("conteudo", sa.Text(), nullable=False),
        sa.Column("data", sa.DateTime(), nullable=False),
        sa.Column("registrada_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("revisao", sa.Uuid(), nullable=False),
        sa.Column("versao", sa.Text()),
        sa.Column("tentativas", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("proxima_em", sa.DateTime(timezone=True)),
        sa.Column("erro", sa.Text()),
        sa.CheckConstraint("arquivo_id IS NOT NULL OR job_id IS NOT NULL", name="ck_memoria_leitura_vinculo"),
    )
    op.create_index("ix_memoria_leitura_dono_data", "memoria_indice_leitura", ["dono_id", "data"])
    op.create_index("ix_memoria_leitura_sessao_arquivo", "memoria_indice_leitura", ["sessao_id", "arquivo_id"])
    op.create_index("ix_memoria_leitura_arquivo", "memoria_indice_leitura", ["arquivo_id"])
    op.create_index("ix_memoria_leitura_job", "memoria_indice_leitura", ["job_id"])
    op.create_table(
        "memoria_indice_leitura_trecho",
        sa.Column("leitura_id", sa.Uuid(), sa.ForeignKey("memoria_indice_leitura.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("posicao", sa.Integer(), primary_key=True),
        sa.Column("inicio", sa.Integer(), nullable=False),
        sa.Column("trecho", sa.Text(), nullable=False),
        sa.Column("modelo", sa.Text(), nullable=False),
        sa.Column("dimensoes", sa.Integer(), nullable=False),
        sa.Column("vetor", Vector(), nullable=False),
        sa.CheckConstraint("vector_dims(vetor) = dimensoes", name="ck_memoria_leitura_dimensoes"),
    )
    op.execute("""
        CREATE FUNCTION memoria_indice_invalidar_leitura_de_arquivo() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            DELETE FROM memoria_indice_leitura WHERE arquivo_id = NEW.id;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER memoria_indice_invalidar_leitura_de_arquivo
        AFTER UPDATE OF status, sha256, user_id ON stored_file
        FOR EACH ROW WHEN (
            OLD.sha256 IS DISTINCT FROM NEW.sha256 OR OLD.user_id IS DISTINCT FROM NEW.user_id
            OR (OLD.status = 'available' AND NEW.status <> 'available')
        )
        EXECUTE FUNCTION memoria_indice_invalidar_leitura_de_arquivo()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER memoria_indice_invalidar_leitura_de_arquivo ON stored_file")
    op.execute("DROP FUNCTION memoria_indice_invalidar_leitura_de_arquivo()")
    op.drop_table("memoria_indice_leitura_trecho")
    op.drop_table("memoria_indice_leitura")
