"""Fila do catálogo e busca dos trechos por dono do arquivo."""

from sqlalchemy import text

DISPONIVEL = """
    f.status = 'available'
    AND (f.expires_at IS NULL OR f.expires_at > (clock_timestamp() AT TIME ZONE 'UTC'))
"""
CONSISTENTE = "f.user_id = a.dono_id AND f.sha256 = a.sha256"

ENFILEIRAR_HISTORICO = text(f"""
    INSERT INTO memoria_indice_arquivo (arquivo_id, dono_id, sha256, historico)
    SELECT f.id, f.user_id, f.sha256, true FROM stored_file AS f
    WHERE f.user_id = ANY(CAST(:contas AS uuid[])) AND {DISPONIVEL}
      AND NOT EXISTS (SELECT 1 FROM memoria_indice_arquivo AS a WHERE a.arquivo_id = f.id)
    ORDER BY f.created_at DESC, f.id
    LIMIT :lote
    FOR SHARE OF f SKIP LOCKED
    ON CONFLICT (arquivo_id) DO NOTHING
""")

PENDENTE = text(f"""
    SELECT f.id, f.name, f.mime, f.size_bytes, f.sha256, a.atualizado_em,
           CASE WHEN a.versao = :versao THEN a.tentativas ELSE 0 END AS tentativas
    FROM memoria_indice_arquivo AS a
    JOIN stored_file AS f ON f.id = a.arquivo_id
    WHERE a.dono_id = ANY(CAST(:contas AS uuid[])) AND {CONSISTENTE} AND {DISPONIVEL}
      AND (:historico OR NOT a.historico)
      AND (
          a.versao IS DISTINCT FROM :versao
          OR (a.estado = 'pendente' AND a.tentativas < :tentativas_max
              AND (a.proxima_em IS NULL OR a.proxima_em <= now()))
          OR (a.estado = 'ignorado' AND a.erro = ANY(CAST(:erros_de_limite AS text[]))
              AND a.limites IS DISTINCT FROM :limites)
      )
    ORDER BY a.historico, a.atualizado_em, f.id
    LIMIT 1
""")

# Antes da extração e do provedor: a tentativa já conta e a espera já vale. Se o processo
# cair ou travar no arquivo, a fila segue sem ele. `erro` diz o que ficou se ninguém concluir.
RESERVAR = text("""
    UPDATE memoria_indice_arquivo
    SET estado = 'pendente', versao = :versao, limites = :limites, tentativas = :tentativas,
        erro = 'interrompido', atualizado_em = clock_timestamp(),
        proxima_em = now() + make_interval(secs => CAST(:espera AS double precision))
    WHERE arquivo_id = :id AND atualizado_em = :atualizado_em
    RETURNING atualizado_em
""")
# Falha que não é do arquivo: a tentativa não conta e ele volta sem espera.
DEVOLVER = text("""
    UPDATE memoria_indice_arquivo
    SET tentativas = :tentativas, erro = NULL, proxima_em = NULL, atualizado_em = clock_timestamp()
    WHERE arquivo_id = :id AND atualizado_em = :atualizado_em
""")

# Trava primeiro o catálogo, na mesma ordem do gatilho de invalidação.
ATUAL = text(f"""
    SELECT id FROM stored_file AS f WHERE id = :id AND {DISPONIVEL} FOR SHARE
""")
ATUALIZAR = text("""
    UPDATE memoria_indice_arquivo
    SET estado = :estado, versao = :versao, tentativas = :tentativas, erro = :erro,
        proxima_em = CASE WHEN CAST(:espera AS double precision) > 0
                          THEN now() + make_interval(secs => CAST(:espera AS double precision)) END,
        atualizado_em = clock_timestamp()
    WHERE arquivo_id = :id AND atualizado_em = :atualizado_em
    RETURNING arquivo_id
""")
REMOVER_TRECHOS = text("DELETE FROM memoria_indice_arquivo_trecho WHERE arquivo_id = :id")
INSERIR_TRECHOS = text("""
    INSERT INTO memoria_indice_arquivo_trecho
        (arquivo_id, posicao, localizador, inicio, trecho, modelo, dimensoes, vetor)
    VALUES (:id, :posicao, :localizador, :inicio, :trecho, :modelo, :dimensoes, CAST(:vetor AS vector))
""")


def _busca(*, vetorial: bool):
    if vetorial:
        medida = "vetor <=> CAST(:vetor AS vector)"
        nome = "distancia"
        filtro = "distancia <= :distancia_maxima"
        ordem = "distancia ASC, data DESC, arquivo_id, posicao"
    else:
        medida = "(SELECT count(*) FROM unnest(CAST(:padroes AS text[])) AS p WHERE trecho ~* p)"
        nome = "correspondencias"
        filtro = "correspondencias > 0"
        ordem = "correspondencias DESC, data DESC, arquivo_id, posicao"
    return text(f"""
        WITH fontes AS MATERIALIZED (
            SELECT f.id AS arquivo_id, f.session_id, f.name AS arquivo_nome, f.created_at AS data,
                   t.localizador, t.trecho, t.posicao, t.inicio, t.vetor
            FROM memoria_indice_arquivo AS a
            JOIN stored_file AS f ON f.id = a.arquivo_id
            JOIN memoria_indice_arquivo_trecho AS t ON t.arquivo_id = a.arquivo_id
            WHERE a.dono_id = :dono AND {CONSISTENTE} AND {DISPONIVEL}
              AND a.estado = 'concluido' AND a.versao = :versao
              AND t.modelo = :modelo AND t.dimensoes = :dimensoes
              AND (CAST(:inicio AS timestamp) IS NULL OR f.created_at >= CAST(:inicio AS timestamp))
              AND (CAST(:fim AS timestamp) IS NULL OR f.created_at < CAST(:fim AS timestamp))
        ),
        candidatos AS (
            SELECT arquivo_id, session_id, arquivo_nome, data, localizador, trecho, posicao, inicio,
                   {medida} AS {nome}
            FROM fontes
        ),
        melhores AS (
            SELECT DISTINCT ON (arquivo_id) * FROM candidatos WHERE {filtro}
            ORDER BY arquivo_id, {ordem}
        )
        SELECT CAST(arquivo_id AS text) || ':' || posicao AS mensagem_id, 'conteudo_arquivo' AS origem,
               'tool' AS role, * FROM melhores ORDER BY {ordem} LIMIT :limite
    """)


BUSCA_VETOR = _busca(vetorial=True)
BUSCA_PALAVRA = _busca(vetorial=False)
