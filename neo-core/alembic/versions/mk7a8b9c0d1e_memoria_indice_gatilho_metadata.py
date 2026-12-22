"""Índice de contexto: o gatilho reage à marca de calado e à origem (fai_20261205_qp7f).

- A marca `silenced` chega DEPOIS da mensagem: a agenda marca a resposta já gravada. O gatilho só
  olhava texto, papel, tool e data, então um aviso calado depois de indexado ficava no índice para
  sempre. Agora a mudança de uma das `CHAVES_DE_ELEGIBILIDADE` no `msg_metadata` apaga os trechos e
  põe a mensagem de volta na fila. Quem decide se ela volta é `_ignorar_mensagem`, no laço.
  Mudança em outra chave do `msg_metadata` não mexe na fila e não gera custo.
- Limpeza única: apaga os trechos das mensagens que a regra de hoje não grava (entrada automática
  e aviso calado). São dados de teste (mem_20261205_ega4). A fila continua com a mensagem
  resolvida, e nada é reenviado ao provedor. O downgrade volta o gatilho e não devolve os trechos.
"""
from alembic import op

revision = "mk7a8b9c0d1e"
down_revision = "mj6f7a8b9c0d"
branch_labels = None
depends_on = None

#: Chaves do `msg_metadata` que `core.memory.indice._ignorar_mensagem` lê. Um teste prende as duas
#: listas juntas: chave nova lá exige migração nova aqui.
CHAVES_DE_ELEGIBILIDADE = ("silenced", "source")

_REINICIA = ", tentativas = 0, erro = NULL, proxima_em = NULL"
_COLUNAS = ("content", "role", "tool_call_id", "created_at")


def _funcao(chaves: tuple[str, ...]) -> str:
    def linha(lado: str) -> str:
        campos = [f"{lado}.{coluna}" for coluna in _COLUNAS]
        campos += [f"CAST({lado}.msg_metadata AS jsonb)->'{chave}'" for chave in chaves]
        return ", ".join(campos)

    return f"""
        CREATE OR REPLACE FUNCTION memoria_indice_enfileirar() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                IF ({linha("OLD")}) IS NOT DISTINCT FROM ({linha("NEW")}) THEN
                    RETURN NEW;
                END IF;
                DELETE FROM memoria_indice WHERE mensagem_id = NEW.id;
            END IF;
            IF NEW.role IN ('user', 'assistant') AND NEW.tool_call_id IS NULL THEN
                INSERT INTO memoria_indice_trabalho (mensagem_id, data, historico)
                VALUES (NEW.id, NEW.created_at, false)
                ON CONFLICT (mensagem_id) DO UPDATE
                    SET versao = NULL, data = EXCLUDED.data{_REINICIA};
            ELSE
                DELETE FROM memoria_indice_trabalho WHERE mensagem_id = NEW.id;
            END IF;
            RETURN NEW;
        END;
        $$
    """


def _gatilho(colunas: tuple[str, ...]) -> str:
    return f"""
        CREATE TRIGGER memoria_indice_enfileirar
        AFTER INSERT OR UPDATE OF {", ".join(colunas)} ON conversation_message
        FOR EACH ROW EXECUTE FUNCTION memoria_indice_enfileirar()
    """


#: Retrato da regra de `_ignorar_mensagem` em 05/12, só para a limpeza desta migração.
_LIMPAR_LEGADO = """
    DELETE FROM memoria_indice AS i
    USING conversation_message AS m
    WHERE m.id = i.mensagem_id AND (
        (m.role = 'user' AND CAST(m.msg_metadata AS jsonb)->>'source' IN ('schedule', 'bot_step'))
        OR CASE jsonb_typeof(CAST(m.msg_metadata AS jsonb)->'silenced')
            WHEN 'boolean' THEN CAST(m.msg_metadata AS jsonb)->>'silenced' = 'true'
            WHEN 'string' THEN CAST(m.msg_metadata AS jsonb)->>'silenced' ~ '[^[:space:]]'
            ELSE false
        END
    )
"""


def upgrade() -> None:
    op.execute(_funcao(CHAVES_DE_ELEGIBILIDADE))
    op.execute("DROP TRIGGER memoria_indice_enfileirar ON conversation_message")
    op.execute(_gatilho(_COLUNAS + ("msg_metadata",)))
    op.execute(_LIMPAR_LEGADO)


def downgrade() -> None:
    op.execute(_funcao(()))
    op.execute("DROP TRIGGER memoria_indice_enfileirar ON conversation_message")
    op.execute(_gatilho(_COLUNAS))
