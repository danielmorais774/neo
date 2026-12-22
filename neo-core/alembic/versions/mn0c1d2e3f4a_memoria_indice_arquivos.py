"""Fila e trechos do conteúdo de arquivos no índice de contexto."""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision = "mn0c1d2e3f4a"
down_revision = "mm9b0c1d2e3f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memoria_indice_arquivo",
        sa.Column("arquivo_id", sa.Uuid(), sa.ForeignKey("stored_file.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("dono_id", sa.Uuid(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("historico", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("estado", sa.Text(), nullable=False, server_default="pendente"),
        sa.Column("versao", sa.Text()),
        # Limites e teto da última tentativa: arquivo ignorado por limite volta quando mudam.
        sa.Column("limites", sa.Text()),
        sa.Column("tentativas", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("proxima_em", sa.DateTime(timezone=True)),
        sa.Column("erro", sa.Text()),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("estado IN ('pendente', 'concluido', 'ignorado')", name="ck_indice_arquivo_estado"),
    )
    op.create_index("ix_indice_arquivo_dono_estado", "memoria_indice_arquivo", ["dono_id", "estado"])
    op.create_table(
        "memoria_indice_arquivo_trecho",
        sa.Column("arquivo_id", sa.Uuid(), sa.ForeignKey("memoria_indice_arquivo.arquivo_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("posicao", sa.Integer(), primary_key=True),
        sa.Column("localizador", sa.Text(), nullable=False),
        sa.Column("inicio", sa.Integer(), nullable=False),
        sa.Column("trecho", sa.Text(), nullable=False),
        sa.Column("modelo", sa.Text(), nullable=False),
        sa.Column("dimensoes", sa.Integer(), nullable=False),
        sa.Column("vetor", Vector(), nullable=False),
        sa.CheckConstraint("vector_dims(vetor) = dimensoes", name="ck_indice_arquivo_dimensoes"),
    )
    op.execute("""
        CREATE FUNCTION memoria_indice_arquivo_invalidar() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                IF (OLD.status, OLD.user_id, OLD.sha256, OLD.name, OLD.mime, OLD.size_bytes)
                   IS NOT DISTINCT FROM
                   (NEW.status, NEW.user_id, NEW.sha256, NEW.name, NEW.mime, NEW.size_bytes)
                THEN
                    RETURN NEW;
                END IF;
                DELETE FROM memoria_indice_arquivo WHERE arquivo_id = NEW.id;
            END IF;
            IF NEW.status = 'available' AND NEW.user_id IS NOT NULL THEN
                INSERT INTO memoria_indice_arquivo (arquivo_id, dono_id, sha256, atualizado_em)
                VALUES (NEW.id, NEW.user_id, NEW.sha256, clock_timestamp());
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER memoria_indice_arquivo_invalidar
        AFTER INSERT OR UPDATE OF status, sha256, user_id, name, mime, size_bytes ON stored_file
        FOR EACH ROW EXECUTE FUNCTION memoria_indice_arquivo_invalidar()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER memoria_indice_arquivo_invalidar ON stored_file")
    op.execute("DROP FUNCTION memoria_indice_arquivo_invalidar()")
    op.drop_table("memoria_indice_arquivo_trecho")
    op.drop_table("memoria_indice_arquivo")
