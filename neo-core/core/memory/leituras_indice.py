"""Origens duráveis da F9. O produtor grava a leitura; o worker gera os vetores."""
from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from sqlalchemy import Uuid, bindparam, text

from shared.ajustes import ajustes

logger = logging.getLogger(__name__)

_ARQUIVO_DISPONIVEL = """
    f.user_id = :dono AND f.status = 'available'
    AND (f.expires_at IS NULL OR f.expires_at > timezone('UTC', now()))
"""
_SESSAO_DISPONIVEL = "s.user_id = :dono AND s.session_metadata->>'deleted_at' IS NULL"
_JOB_CONCLUIDO = """l.job_id IS NULL OR EXISTS (
    SELECT 1 FROM agent_job AS j WHERE j.id = l.job_id AND j.status = 'completed'
      AND j.user_id = l.dono_id AND j.session_id = l.sessao_id
)"""

_REGISTRAR = text(f"""
    INSERT INTO memoria_indice_leitura
        (id, sessao_id, dono_id, chave, arquivo_id, job_id, origem, localizador, conteudo, data, revisao)
    SELECT :id, s.id, s.user_id, :chave, :arquivo, :job, :origem, :localizador, :conteudo, :data, :revisao
    FROM conversation_session AS s
    WHERE s.id = :sessao AND {_SESSAO_DISPONIVEL}
      AND (:arquivo IS NULL OR EXISTS (
          SELECT 1 FROM stored_file AS f WHERE f.id = :arquivo AND {_ARQUIVO_DISPONIVEL}
          FOR SHARE
      ))
      AND (:job IS NULL OR EXISTS (
          SELECT 1 FROM agent_job AS j WHERE j.id = :job
            AND j.session_id = s.id AND j.user_id = :dono
      ))
    ON CONFLICT (id) DO NOTHING
""").bindparams(
    # asyncpg precisa do tipo mesmo quando o primeiro uso do parâmetro é IS NULL.
    bindparam("arquivo", type_=Uuid()), bindparam("job", type_=Uuid()),
)

_RESUMOS = text(f"""
    SELECT DISTINCT ON (l.arquivo_id)
           l.arquivo_id, l.origem, l.localizador, left(l.conteudo, :limite) AS trecho,
           length(l.conteudo) > :limite AS cortado
    FROM memoria_indice_leitura AS l
    JOIN conversation_session AS s ON s.id = l.sessao_id
    JOIN stored_file AS f ON f.id = l.arquivo_id
    WHERE s.id = :sessao AND {_SESSAO_DISPONIVEL} AND l.dono_id = :dono
      AND l.arquivo_id = ANY(CAST(:arquivos AS uuid[])) AND {_ARQUIVO_DISPONIVEL}
      AND ({_JOB_CONCLUIDO}) AND l.origem IN ('file_olhar', 'file_read', 'deep_read')
    ORDER BY l.arquivo_id, l.data DESC, l.registrada_em DESC, (l.localizador = 'resumo') DESC, l.id
""")


@dataclass(frozen=True, slots=True)
class Leitura:
    origem: Literal["file_olhar", "file_read", "deep_read", "conclusao"]
    conteudo: str
    localizador: str = ""
    arquivo_id: UUID | str | None = None
    job_id: UUID | str | None = None
    data: datetime | None = None


def cobertura(origem: str, localizador: str | None) -> str:
    """O que a leitura cobriu do arquivo. Sem isso, a fatia lida ou um achado passava pelo
    arquivo inteiro na prévia do manifesto e na citação do índice (fai_20261207_8c8c)."""
    local = " ".join((localizador or "").split())
    if origem == "file_read":
        return f"só as linhas {local}" if local else "só uma fatia"
    if origem == "file_olhar":
        return "o que se viu ao abrir o arquivo"
    if origem == "deep_read":
        if local == "resumo":
            return "resumo do documento"
        if local.startswith("achado:"):
            return "um achado da leitura completa"
        if local.startswith("resposta:"):
            return "resposta a uma pergunta da leitura completa"
    return ""


@dataclass(frozen=True, slots=True)
class Resumo:
    """Começo da leitura mais recente de um anexo, para o manifesto."""

    origem: str
    localizador: str
    trecho: str
    cortado: bool

    def linha(self, file_id: str) -> str:
        fonte = ", ".join(filter(None, (self.origem, cobertura(self.origem, self.localizador))))
        texto = " ".join(self.trecho.split()) + ("…" if self.cortado else "")
        return f"- file_id {file_id} ({fonte}): {json.dumps(texto, ensure_ascii=False)}"


def habilitada(dono: UUID | str | None) -> bool:
    config = ajustes().indice
    return config.leituras and config.modo != "desligado" and any(str(conta) == str(dono) for conta in config.contas)


def ativa(dono: UUID | str | None) -> bool:
    config = ajustes().indice
    return (
        config.leituras and config.modo == "ligado" and config.busca_sombra_dono == str(dono)
        and any(str(conta) == str(dono) for conta in config.contas)
    )


async def registrar(db: Any, dono: Any, sessao: Any, *leituras: Leitura) -> None:
    """Persiste apenas o resultado lido, deduplicado por fonte e posição, sob o dono real."""
    if db is None or not sessao or not leituras or not habilitada(dono):
        return
    try:
        usuario, sessao_id = UUID(str(dono)), UUID(str(sessao))
        agora = datetime.now(timezone.utc).replace(tzinfo=None)
        linhas = []
        for leitura in leituras:
            conteudo = leitura.conteudo.strip()
            if not conteudo or not (leitura.arquivo_id or leitura.job_id):
                continue
            arquivo = UUID(str(leitura.arquivo_id)) if leitura.arquivo_id else None
            job = UUID(str(leitura.job_id)) if leitura.job_id else None
            localizador = leitura.localizador
            digest = hashlib.sha256(conteudo.encode()).hexdigest()
            if leitura.origem == "file_olhar":
                # Reabrir para outra pergunta pode produzir evidência diferente do mesmo arquivo.
                localizador = digest
            identidade = f"neo:indice:{sessao_id}:{leitura.origem}:{arquivo}:{job}:{localizador}"
            data = leitura.data or agora
            if data.tzinfo is not None:
                data = data.astimezone(timezone.utc).replace(tzinfo=None)
            # Uma conclusão confirmada novamente pode voltar a um conteúdo anterior.
            # O fim do job identifica a confirmação e permanece estável durante a reentrega.
            confirmacao = data.isoformat() if leitura.data is not None else ""
            linhas.append(dict(
                id=uuid5(NAMESPACE_URL, f"{identidade}:{digest}:{confirmacao}"),
                chave=uuid5(NAMESPACE_URL, identidade), sessao=sessao_id, dono=usuario,
                arquivo=arquivo, job=job, origem=leitura.origem, localizador=localizador,
                conteudo=conteudo, data=data, revisao=uuid4(),
            ))
        if linhas:
            async with db.get_session() as transacao:
                await transacao.execute(_REGISTRAR, linhas)
                await transacao.commit()
    except Exception as exc:
        # Uma leitura bem-sucedida continua disponível no turno mesmo sem gravação.
        logger.warning("[indice] registro de leitura indisponível: %s", type(exc).__name__)


async def resumos(db: Any, dono: Any, sessao: Any, ids: list[str]) -> dict[str, Resumo]:
    if db is None or not sessao or not ids or not ativa(dono):
        return {}
    try:
        async with db.get_session() as transacao:
            linhas = (await transacao.execute(_RESUMOS, {
                "dono": UUID(str(dono)), "sessao": UUID(str(sessao)),
                "arquivos": [UUID(str(id_)) for id_ in ids],
                "limite": ajustes().indice.leitura_resumo_chars,
            })).all()
        return {
            str(arquivo): Resumo(origem, localizador or "", trecho, bool(cortado))
            for arquivo, origem, localizador, trecho, cortado in linhas
        }
    except Exception as exc:
        logger.warning("[indice] resumos de leitura indisponíveis: %s", type(exc).__name__)
        return {}


def _busca(*, vetorial: bool):
    if vetorial:
        medida = "t.vetor <=> CAST(:vetor AS vector)"
        filtro = f"{medida} <= :distancia_maxima"
        ordem = "distancia ASC, data DESC, mensagem_id, posicao"
        nome = "distancia"
    else:
        medida = """(
            SELECT count(*) FROM unnest(CAST(:padroes AS text[])) AS padrao WHERE t.trecho ~* padrao
        )"""
        filtro = f"{medida} > 0"
        ordem = "correspondencias DESC, data DESC, mensagem_id, posicao"
        nome = "correspondencias"
    return text(f"""
        WITH fontes AS (
            SELECT DISTINCT ON (l.chave) l.*, f.name AS arquivo_nome
            FROM memoria_indice_leitura AS l
            JOIN conversation_session AS s ON s.id = l.sessao_id
            LEFT JOIN stored_file AS f ON f.id = l.arquivo_id
            WHERE s.id = :sessao AND {_SESSAO_DISPONIVEL} AND l.dono_id = :dono
              AND ({_JOB_CONCLUIDO}) AND (l.arquivo_id IS NULL OR ({_ARQUIVO_DISPONIVEL}))
              AND (CAST(:inicio AS timestamp) IS NULL OR l.data >= CAST(:inicio AS timestamp))
              AND (CAST(:fim AS timestamp) IS NULL OR l.data < CAST(:fim AS timestamp))
            ORDER BY l.chave, l.data DESC, l.registrada_em DESC, l.id
        ),
        candidatos AS (
            SELECT l.id AS mensagem_id, l.sessao_id AS session_id, l.origem, l.arquivo_id,
                   l.job_id, l.arquivo_nome, l.localizador, l.data,
                   CASE WHEN l.origem = 'conclusao' THEN 'assistant' ELSE 'tool' END AS role,
                   t.trecho, t.posicao, t.inicio, {medida} AS {nome}
            FROM fontes AS l
            JOIN memoria_indice_leitura_trecho AS t ON t.leitura_id = l.id
            WHERE l.versao = :versao AND t.modelo = :modelo AND t.dimensoes = :dimensoes
              AND {filtro}
        ),
        melhores AS (
            SELECT DISTINCT ON (mensagem_id) *
            FROM candidatos ORDER BY mensagem_id, {ordem}
        )
        SELECT * FROM melhores ORDER BY {ordem} LIMIT :limite
    """)


_BUSCA_VETOR = _busca(vetorial=True)
_BUSCA_PALAVRA = _busca(vetorial=False)


def sql_busca_leituras(*, vetorial: bool):
    return _BUSCA_VETOR if vetorial else _BUSCA_PALAVRA
