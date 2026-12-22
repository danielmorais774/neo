"""Gravação durável e busca exata do índice novo, ainda em sombra.

Regras de toda chamada ao provedor (fai_20261205_sstb):

- só vai texto das contas de `[indice] contas`. A fila guarda as mensagens de todas as contas,
  mas a seleção, o preenchimento e a busca filtram por elas. Lista vazia: nada é enviado;
- `embeddings` é o único caminho pago. Antes de cada chamada ele reserva o custo pelo teto
  (do dia em `memoria_indice_gasto`, ou da execução do preenchimento) e fixa o provedor e o
  preço máximo. Depois, soma no livro o que a OpenRouter cobrou;
- falha do provedor (rede, chave, saldo, limite, modelo, resposta sem dados) não culpa
  mensagem nenhuma: o lote para, o que já foi gravado fica e o laço espera, dobrando a espera;
- recusa de entrada (HTTP 400/413/422 ou vetor inválido) é separada por mensagem. Uma sonda
  sintética confirma que o provedor está bom. Só a mensagem recusada ganha tentativa e espera,
  e as outras seguem. Nenhum lote que deu certo é cobrado de novo.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, Protocol
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
import tiktoken
from sqlalchemy import text

from core.documents.index_text import ArquivoIgnorado, Secao, secoes
from core.memory import arquivos_indice
from core.memory.leituras_indice import _JOB_CONCLUIDO, sql_busca_leituras
from shared.ajustes import IndiceDeContexto, ajustes

logger = logging.getLogger(__name__)
TipoEntrada = Literal["search_query", "search_document"]
Item = tuple[Mapping[str, Any], list["Trecho"]]

#: Status em que o provedor recusou o que foi enviado. Os outros erros são da conta ou do provedor.
_STATUS_DE_ENTRADA = frozenset({400, 413, 422})
#: Texto sintético da sonda: confirma que o provedor aceita uma entrada qualquer.
_SONDA = "teste de disponibilidade do índice"

#: Chaves do `msg_metadata` que decidem se a mensagem entra (`_ignorar_mensagem`). O gatilho do
#: banco (migração mk7a8b9c0d1e) põe a mensagem de volta na fila quando uma delas muda, e um teste
#: prende as duas listas juntas. Por isso a busca não precisa refiltrar o que já está no índice.
CHAVES_DE_ELEGIBILIDADE = ("silenced", "source")
_FONTES_AUTOMATICAS = ("schedule", "bot_step")

_DAS_CONTAS = "COALESCE(m.user_id, s.user_id) = ANY(CAST(:contas AS uuid[]))"
_ENFILEIRAR_HISTORICO = text(f"""
    INSERT INTO memoria_indice_trabalho (mensagem_id, data, historico)
    SELECT m.id, m.created_at, true
    FROM conversation_message AS m
    JOIN conversation_session AS s ON s.id = m.session_id
    WHERE m.role IN ('user', 'assistant') AND m.tool_call_id IS NULL
      AND {_DAS_CONTAS}
      AND NOT EXISTS (
          SELECT 1 FROM memoria_indice_trabalho AS fila WHERE fila.mensagem_id = m.id
      )
    ORDER BY m.created_at, m.id
    LIMIT :lote
    ON CONFLICT (mensagem_id) DO NOTHING
""")
_PENDENTES = text(f"""
    SELECT m.id, m.content, m.role, m.created_at, m.msg_metadata,
           COALESCE(m.user_id, s.user_id) AS user_id,
           (s.session_metadata->>'deleted_at') IS NOT NULL AS excluida
    FROM memoria_indice_trabalho AS fila
    JOIN conversation_message AS m ON m.id = fila.mensagem_id
    JOIN conversation_session AS s ON s.id = m.session_id
    WHERE fila.historico = :historico AND fila.versao IS DISTINCT FROM :versao
      AND fila.tentativas < :tentativas_max
      AND (fila.proxima_em IS NULL OR fila.proxima_em <= now())
      AND {_DAS_CONTAS}
    ORDER BY fila.data, fila.mensagem_id
    LIMIT :lote
""")
_PENDENCIAS = text(f"""
    SELECT count(*) FILTER (WHERE fila.tentativas >= :tentativas_max) AS recusadas,
           count(*) FILTER (
               WHERE fila.tentativas < :tentativas_max AND fila.proxima_em > now()
           ) AS em_espera,
           count(*) FILTER (
               WHERE fila.tentativas < :tentativas_max
                 AND (fila.proxima_em IS NULL OR fila.proxima_em <= now())
           ) AS prontas
    FROM memoria_indice_trabalho AS fila
    JOIN conversation_message AS m ON m.id = fila.mensagem_id
    JOIN conversation_session AS s ON s.id = m.session_id
    WHERE fila.versao IS DISTINCT FROM :versao AND {_DAS_CONTAS}
""")
_ADIAR = text("""
    UPDATE memoria_indice_trabalho
    SET tentativas = tentativas + 1, erro = :erro,
        proxima_em = now() + make_interval(secs => LEAST(
            CAST(:espera_max AS double precision),
            CAST(:espera_base AS double precision) * power(2, tentativas)
        ))
    WHERE mensagem_id = :id
""")
_PENDENTES_LEITURAS = text(f"""
    SELECT l.id, l.revisao, l.conteudo
    FROM memoria_indice_leitura AS l
    JOIN conversation_session AS s ON s.id = l.sessao_id
    LEFT JOIN stored_file AS f ON f.id = l.arquivo_id
    WHERE l.dono_id = ANY(CAST(:contas AS uuid[]))
      AND s.user_id = l.dono_id AND s.session_metadata->>'deleted_at' IS NULL
      AND (l.arquivo_id IS NULL OR (
          f.user_id = l.dono_id AND f.status = 'available'
          AND (f.expires_at IS NULL OR f.expires_at > timezone('UTC', now()))
      ))
      AND ({_JOB_CONCLUIDO}) AND l.versao IS DISTINCT FROM :versao AND l.tentativas < :tentativas_max
      AND (l.proxima_em IS NULL OR l.proxima_em <= now())
    ORDER BY l.data, l.id
    LIMIT :lote
""")
_ADIAR_LEITURA = text("""
    UPDATE memoria_indice_leitura
    SET tentativas = tentativas + 1, erro = :erro,
        proxima_em = now() + make_interval(secs => LEAST(
            CAST(:espera_max AS double precision),
            CAST(:espera_base AS double precision) * power(2, tentativas)
        ))
    WHERE id = :id AND revisao = :revisao
""")
_GASTO = text("""
    SELECT custo_usd FROM memoria_indice_gasto WHERE dia = :dia AND origem = :origem
""")
_SOMAR_GASTO = text("""
    INSERT INTO memoria_indice_gasto (dia, origem, custo_usd, tokens, chamadas)
    VALUES (:dia, :origem, :custo, :tokens, 1)
    ON CONFLICT (dia, origem) DO UPDATE SET
        custo_usd = memoria_indice_gasto.custo_usd + EXCLUDED.custo_usd,
        tokens = memoria_indice_gasto.tokens + EXCLUDED.tokens,
        chamadas = memoria_indice_gasto.chamadas + 1,
        atualizado_em = now()
""")
_FILTROS_DE_BUSCA = """
    i.versao = :versao AND i.modelo = :modelo AND i.dimensoes = :dimensoes
    AND COALESCE(m.user_id, s.user_id) = :user_id
    AND (CAST(:sessao AS uuid) IS NULL OR m.session_id = CAST(:sessao AS uuid))
    AND (CAST(:exceto_sessao AS uuid) IS NULL OR m.session_id <> CAST(:exceto_sessao AS uuid))
    AND (CAST(:exceto_mensagem AS uuid) IS NULL OR i.mensagem_id <> CAST(:exceto_mensagem AS uuid))
    AND i.mensagem_id <> ALL(CAST(:mensagens_excluidas AS uuid[]))
    AND (CAST(:inicio AS timestamp) IS NULL OR i.data >= CAST(:inicio AS timestamp))
    AND (CAST(:fim AS timestamp) IS NULL OR i.data < CAST(:fim AS timestamp))
    AND (s.session_metadata->>'deleted_at') IS NULL
"""
_BUSCAR_BASE = f"""
    WITH consulta AS (SELECT CAST(:vetor AS vector) AS vetor),
    por_mensagem AS (
        SELECT DISTINCT ON (i.mensagem_id)
               i.mensagem_id, m.session_id, m.role, i.trecho, i.posicao, i.inicio, i.data,
               i.vetor <=> consulta.vetor AS distancia, s.service
        FROM memoria_indice AS i
        JOIN conversation_message AS m ON m.id = i.mensagem_id
        JOIN conversation_session AS s ON s.id = m.session_id
        CROSS JOIN consulta
        WHERE {_FILTROS_DE_BUSCA}
          AND m.session_id <> ALL(CAST(:sessoes_ja_exibidas AS uuid[]))
          AND btrim(regexp_replace(lower(m.content), '[^[:alnum:]_]+', ' ', 'g')) <> :consulta_normalizada
        ORDER BY i.mensagem_id, distancia, i.posicao
    ),
    distintos AS (
        SELECT DISTINCT ON (lower(trecho)) *
        FROM por_mensagem
        ORDER BY lower(trecho), distancia, mensagem_id
    )
"""

_BUSCAR_TERMOS_BASE = f"""
    WITH candidatos AS (
        SELECT i.mensagem_id, m.session_id, m.role, i.trecho, i.posicao, i.inicio, i.data,
               encontrados.total AS correspondencias, s.service
        FROM memoria_indice AS i
        JOIN conversation_message AS m ON m.id = i.mensagem_id
        JOIN conversation_session AS s ON s.id = m.session_id
        CROSS JOIN LATERAL (
            SELECT count(*) AS total
            FROM unnest(CAST(:padroes AS text[])) AS padrao
            WHERE i.trecho ~* padrao
        ) AS encontrados
        WHERE {_FILTROS_DE_BUSCA} AND encontrados.total > 0
    ),
    por_mensagem AS (
        SELECT DISTINCT ON (mensagem_id) *
        FROM candidatos
        ORDER BY mensagem_id, correspondencias DESC, posicao
    ),
    distintos AS (
        SELECT DISTINCT ON (lower(trecho)) *
        FROM por_mensagem
        ORDER BY lower(trecho), correspondencias DESC, data DESC, mensagem_id
    )
"""

def _com_cota_de_recall(base: str, ordem: str, *, vetorial: bool = False) -> Any:
    origem = "qualificados" if vetorial else "distintos"
    filtro = """,
        qualificados AS (
            SELECT * FROM distintos WHERE distancia <= :distancia_maxima
        )""" if vetorial else ""
    ordem_interna = ordem if vetorial else f"data DESC, {ordem}"
    return text(f"""{base.rstrip()}{filtro},
        cota AS (
            SELECT *, row_number() OVER (PARTITION BY session_id ORDER BY {ordem_interna}) AS posicao_na_sessao,
                   count(*) OVER (PARTITION BY session_id) AS total_na_sessao,
                   min(data) OVER (PARTITION BY session_id) AS primeiro_na_sessao,
                   max(data) OVER (PARTITION BY session_id) AS ultimo_na_sessao
            FROM {origem}
        )
        SELECT * FROM cota WHERE posicao_na_sessao <= :limite_por_sessao
        ORDER BY posicao_na_sessao, {ordem_interna} LIMIT :limite
    """)


_ORDEM_VETOR = "distancia, mensagem_id"
_ORDEM_TERMOS = "correspondencias DESC, data DESC, mensagem_id"
_BUSCAR = text(f"{_BUSCAR_BASE} SELECT * FROM distintos ORDER BY {_ORDEM_VETOR} LIMIT :limite")
_BUSCAR_TERMOS = text(f"{_BUSCAR_TERMOS_BASE} SELECT * FROM distintos ORDER BY {_ORDEM_TERMOS} LIMIT :limite")
_BUSCAR_RECALL = _com_cota_de_recall(_BUSCAR_BASE, "distancia, data DESC, mensagem_id", vetorial=True)
_BUSCAR_TERMOS_RECALL = _com_cota_de_recall(_BUSCAR_TERMOS_BASE, _ORDEM_TERMOS)


def _filtros(
    user_id: UUID, config: IndiceDeContexto, limite: int,
    sessao: UUID | None, exceto_sessao: UUID | None,
    inicio: datetime | None, fim: datetime | None, exceto_mensagem: UUID | None,
) -> dict[str, Any]:
    return {
        "user_id": user_id, "sessao": sessao, "exceto_sessao": exceto_sessao,
        "inicio": inicio, "fim": fim, "exceto_mensagem": exceto_mensagem, "mensagens_excluidas": [],
        "limite": limite, "versao": _versao(config),
        "modelo": config.modelo, "dimensoes": config.dimensoes,
    }


def _padroes_exatos(termos: Iterable[str]) -> list[str]:
    distintos = dict.fromkeys(termo.strip().lower() for termo in termos if termo.strip())
    return [r"(?<![[:alnum:]_])" + re.escape(termo) + r"(?![[:alnum:]_])" for termo in distintos]


class FalhaDoProvedor(RuntimeError):
    """Rede, chave, saldo, limite, modelo ou resposta sem dados: nenhuma mensagem tem culpa."""


class EntradaRecusada(ValueError):
    """O provedor recusou o que foi enviado, ou devolveu vetor inválido para isso."""


class TetoDeCusto(RuntimeError):
    """A próxima chamada passaria do teto, ou a cobrança veio acima da reserva."""


class LivroDeGasto(Protocol):
    async def gasto(self, dia: date, origem: str) -> Decimal: ...

    async def somar(self, dia: date, origem: str, custo: Decimal, tokens: int) -> None: ...


class GastoNoBanco:
    """`memoria_indice_gasto`: o teto do dia vale entre reinícios e entre processos."""

    def __init__(self, db: Any) -> None:
        self.db = db

    async def gasto(self, dia: date, origem: str) -> Decimal:
        async with self.db.get_session() as sessao:
            valor = await sessao.scalar(_GASTO, {"dia": dia, "origem": origem})
        return Decimal(valor or 0)

    async def somar(self, dia: date, origem: str, custo: Decimal, tokens: int) -> None:
        async with self.db.get_session() as sessao:
            await sessao.execute(_SOMAR_GASTO, {
                "dia": dia, "origem": origem, "custo": custo, "tokens": tokens,
            })
            await sessao.commit()


def janela_preenchimento(config: IndiceDeContexto) -> bool:
    agora = datetime.now(ZoneInfo(config.fuso_preenchimento))
    return config.inicio_preenchimento <= agora.hour * 100 + agora.minute < config.fim_preenchimento


def _hoje(config: IndiceDeContexto) -> date:
    return datetime.now(ZoneInfo(config.fuso_preenchimento)).date()


@dataclass(frozen=True)
class Trecho:
    inicio: int
    texto: str


def trechos(texto: str, config: IndiceDeContexto, *, limitar: bool = True) -> Iterator[Trecho]:
    encoding = tiktoken.get_encoding("cl100k_base")
    inicio = len(texto) - len(texto.lstrip())
    tamanho = len(texto.rstrip())
    restantes = config.max_trechos if limitar else tamanho
    while inicio < tamanho and restantes:
        restantes -= 1
        fim = min(inicio + config.trecho_chars, tamanho)
        while len(encoding.encode_ordinary(texto[inicio:fim])) > config.trecho_tokens:
            fim = inicio + max(1, (fim - inicio) * 3 // 4)
        trecho = texto[inicio:fim]
        if trecho.strip():
            yield Trecho(inicio + len(trecho) - len(trecho.lstrip()), trecho.strip())
        if fim == tamanho:
            break
        sobreposicao = (fim - inicio) * config.sobreposicao_chars // config.trecho_chars
        inicio = fim - sobreposicao


#: O que muda os trechos e os vetores de qualquer fonte.
_RECEITA_DO_TRECHO = (
    "provedor", "modelo", "dimensoes", "trecho_chars", "sobreposicao_chars", "trecho_tokens",
)
#: O que só as mensagens usam: leituras e arquivos não têm teto de trechos nem mínimo de texto.
_RECEITA_DA_MENSAGEM = ("max_trechos", "user_min_chars", "assistant_min_chars")
#: Sobe quando core/documents/index_text.py muda o texto que extrai de algum formato.
_EXTRATOR_ARQUIVO = 2
#: Motivos de `ignorado` que dependem dos limites do arquivo: voltam à fila quando eles mudam.
_ERROS_DE_LIMITE = ("tamanho", "texto_extenso", "conteudo_expandido", "teto_por_arquivo", "extracao:prazo")


def _receita(config: IndiceDeContexto, campos: tuple[str, ...]) -> str:
    receita = config.model_dump(include=set(campos))
    return hashlib.sha256(repr(sorted(receita.items())).encode()).hexdigest()


def _versao(config: IndiceDeContexto) -> str:
    """Versão das mensagens. Linha com outra versão sai da busca e é gravada de novo, então só
    entra aqui o que muda o que fica gravado (fai_20261207_fqkg)."""
    return _receita(config, _RECEITA_DO_TRECHO + _RECEITA_DA_MENSAGEM)


def _versao_leitura(config: IndiceDeContexto) -> str:
    return _receita(config, _RECEITA_DO_TRECHO)


def _versao_arquivo(config: IndiceDeContexto) -> str:
    """Limites e teto decidem se o arquivo entra, não o que fica gravado: vão em `limites`, e
    mudar um deles reabre só os arquivos que ficaram de fora por limite."""
    return f"{_EXTRATOR_ARQUIVO}:{_versao_leitura(config)}"


def _limites_arquivo(config: IndiceDeContexto) -> str:
    return (
        f"mb={config.arquivo_max_mb};chars={config.arquivo_max_chars};"
        f"teto={config.arquivo_teto_usd_dia};tarifa={config.tarifa_max_usd_por_milhao};"
        f"prazo={config.arquivo_extracao_prazo_s}"
    )


def _espera(config: IndiceDeContexto, tentativas: int) -> float:
    return min(config.espera_max_s, config.espera_base_s * 2 ** (tentativas - 1))


#: Cada uso do provedor tem a sua origem no livro e o seu teto do dia, e um não espera pelo
#: outro: o trabalho de fundo não esgota nem atrasa a busca do turno (fai_20261207_v9x5).
ORIGEM_BUSCA = "busca"
#: Gravação das conversas (mensagens novas e leituras). Mantém o nome de antes da separação,
#: quando a busca também gastava daqui, para o gasto já anotado no dia continuar valendo.
ORIGEM_CONVERSAS = "diario"
ORIGEM_ARQUIVOS = "arquivos"
#: Execução do script de preenchimento, com o teto dela no lugar dos tetos do dia.
ORIGEM_PREENCHIMENTO = "preenchimento"


def _teto_do_dia(origem: str, config: IndiceDeContexto) -> Decimal:
    return Decimal(str({
        ORIGEM_BUSCA: config.teto_busca_usd_dia,
        ORIGEM_CONVERSAS: config.teto_usd_dia,
        ORIGEM_ARQUIVOS: config.arquivo_teto_usd_dia,
    }[origem]))


def _trechos_do_arquivo(
    caminho: Path, arquivo: Mapping[str, Any], config: IndiceDeContexto,
) -> list[tuple[str, Trecho]]:
    max_bytes = config.arquivo_max_mb * 1024 * 1024
    if arquivo["size_bytes"] > max_bytes:
        raise ArquivoIgnorado("tamanho")
    partes: list[tuple[str, Trecho]] = []
    grupo: list[Secao] = []
    encoding = tiktoken.get_encoding("cl100k_base")
    tamanho = [0, 0]  # caracteres e tokens do grupo, com o contexto

    def medir(texto: str) -> tuple[int, int]:
        return len(texto) + 1, len(encoding.encode_ordinary(texto)) + 1

    def dividir(localizador: str, texto: str) -> None:
        partes.extend((localizador, parte) for parte in trechos(texto, config, limitar=False))

    def fechar() -> None:
        if grupo:
            primeira, ultima = grupo[0], grupo[-1]
            corpo = "\n".join(secao.texto for secao in grupo)
            local = primeira.localizador if len(grupo) == 1 else f"{primeira.bloco} {primeira.numero}–{ultima.numero}"
            dividir(local, f"{primeira.contexto}\n{corpo}" if primeira.contexto else corpo)
            grupo.clear()

    chars = 0
    for secao in secoes(caminho, arquivo["name"], arquivo["mime"], max_bytes):
        texto = secao.texto.replace("\0", "")
        chars += len(texto)
        if chars > config.arquivo_max_chars:
            raise ArquivoIgnorado("texto_extenso")
        if not texto.strip():
            continue
        if not secao.bloco:
            fechar()
            dividir(secao.localizador, texto)  # a posição do trecho vale no texto original
            continue
        texto = texto.strip()
        secao = secao._replace(texto=texto)
        chars_secao, tokens_secao = medir(texto)
        if grupo and (
            grupo[0].bloco != secao.bloco or tamanho[0] + chars_secao > config.trecho_chars
            or tamanho[1] + tokens_secao > config.trecho_tokens
        ):
            fechar()
        if not grupo:
            tamanho[:] = medir(secao.contexto) if secao.contexto else (0, 0)
        grupo.append(secao)
        tamanho[0] += chars_secao
        tamanho[1] += tokens_secao
    fechar()
    return partes


def _reserva(entradas: list[str], config: IndiceDeContexto) -> Decimal:
    # Cada byte vale no máximo um token. A folga cobre os tokens especiais de cada entrada.
    return sum(len(item.encode("utf-8")) + 16 for item in entradas) * Decimal(
        str(config.tarifa_max_usd_por_milhao)
    ) / 1_000_000


def _ignorar_mensagem(mensagem: Mapping[str, Any]) -> bool:
    """Aviso calado, ou entrada que a agenda ou um bot gravou como fala do usuário.

    Decide só pelos campos de origem, nunca pelo texto: toda continuação automática já nasce
    com `source=schedule` (`scheduler/runners.py`)."""
    meta = mensagem["msg_metadata"]
    if not isinstance(meta, dict):
        meta = {}
    calada = meta.get("silenced")
    if calada is True or (isinstance(calada, str) and calada.strip()):
        return True
    return mensagem["role"] == "user" and meta.get("source") in _FONTES_AUTOMATICAS


def trechos_da_mensagem(mensagem: Mapping[str, Any], config: IndiceDeContexto) -> list[Trecho]:
    if mensagem["user_id"] is None or mensagem["excluida"] or _ignorar_mensagem(mensagem):
        return []
    texto = mensagem["content"]
    minimo = config.user_min_chars if mensagem["role"] == "user" else config.assistant_min_chars
    if len(texto.strip()) < minimo:
        return []
    return list(trechos(texto, config))


def grupos(itens: Iterable[Item], maximo: int) -> Iterator[list[Item]]:
    """Mensagens em sequência cujos trechos cabem numa chamada. Mensagem maior vai sozinha."""
    grupo: list[Item] = []
    tamanho = 0
    for item in itens:
        if grupo and tamanho + len(item[1]) > maximo:
            yield grupo
            grupo, tamanho = [], 0
        grupo.append(item)
        tamanho += len(item[1])
    if grupo:
        yield grupo


def _custo(uso: Mapping[str, Any], reserva: Decimal, tarifa: Decimal) -> tuple[Decimal, int]:
    """Custo informado pela OpenRouter; sem ele, tokens × tarifa; sem tokens, a reserva."""
    if not isinstance(uso, Mapping):
        uso = {}
    try:
        tokens = max(0, int(uso.get("total_tokens") or uso.get("prompt_tokens") or 0))
    except (TypeError, ValueError):
        tokens = 0
    try:
        custo = Decimal(str(uso["cost"]))
        if custo.is_finite() and custo >= 0:
            return custo, tokens
    except (KeyError, TypeError, ValueError, ArithmeticError):
        pass
    if tokens:
        return tokens * tarifa / 1_000_000, tokens
    return reserva, tokens


def _contas(config: IndiceDeContexto) -> list[UUID]:
    return list(dict.fromkeys(config.contas))


class IndiceDeContextoService:
    """Sem `teto_execucao_usd`, cada chamada gasta do teto do dia da sua origem (busca, conversas
    ou arquivos). Com ele, tudo gasta só do teto da execução (origem `preenchimento`); o gasto
    também fica no livro, para conferência."""

    def __init__(
        self, db: Any, api_key: str, base_url: str, *,
        teto_execucao_usd: Decimal | str | None = None, livro: LivroDeGasto | None = None,
        caminho_blob: Callable[[str], Path] | None = None,
    ) -> None:
        self.db = db
        self.client = httpx.AsyncClient(
            base_url=base_url.rstrip("/") + "/", headers={"Authorization": f"Bearer {api_key}"},
        )
        self.livro: LivroDeGasto = livro if livro is not None else GastoNoBanco(db)
        self.teto_execucao = None if teto_execucao_usd is None else Decimal(str(teto_execucao_usd))
        self.gasto_execucao = Decimal(0)
        self.caminho_blob = caminho_blob
        self._chamadas: dict[str, asyncio.Lock] = {}

    async def __aenter__(self) -> IndiceDeContextoService:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self.client.aclose()

    async def embeddings(
        self, entradas: list[str], tipo: TipoEntrada, config: IndiceDeContexto, *, origem: str,
    ) -> list[list[float]]:
        vetores: list[list[float]] = []
        for inicio in range(0, len(entradas), config.lote_trechos):
            vetores += await self._chamar(
                entradas[inicio:inicio + config.lote_trechos], tipo, config, self._conta(origem),
            )
        return vetores

    async def embeddings_de_busca(
        self, entradas: list[str], user_id: UUID, config: IndiceDeContexto,
    ) -> list[list[float]]:
        if UUID(str(user_id)) not in config.contas:
            return []
        return await self.embeddings(entradas, "search_query", config, origem=ORIGEM_BUSCA)

    def _conta(self, origem: str) -> str:
        return ORIGEM_PREENCHIMENTO if self.teto_execucao is not None else origem

    async def _chamar(
        self, lote: list[str], tipo: TipoEntrada, config: IndiceDeContexto, conta: str,
    ) -> list[list[float]]:
        # Uma chamada por vez em cada conta, para a conferência do teto e o registro do gasto
        # não se cruzarem. Contas diferentes não esperam uma pela outra.
        async with self._chamadas.setdefault(conta, asyncio.Lock()):
            return await self._chamar_com_reserva(lote, tipo, config, conta)

    async def _chamar_com_reserva(
        self, lote: list[str], tipo: TipoEntrada, config: IndiceDeContexto, conta: str,
    ) -> list[list[float]]:
        tarifa = Decimal(str(config.tarifa_max_usd_por_milhao))
        reserva = _reserva(lote, config)
        dia = _hoje(config)
        await self._conferir_teto(dia, reserva, config, conta)
        try:
            resposta = await self.client.post("embeddings", timeout=config.timeout_s, json={
                "input": lote, "input_type": tipo, "model": config.modelo,
                "dimensions": config.dimensoes, "encoding_format": "float",
                "provider": {
                    "only": list(config.provedores_openrouter),
                    "max_price": {"prompt": config.tarifa_max_usd_por_milhao},
                },
            })
        except asyncio.CancelledError:
            await self._registrar(dia, reserva, 0, conta)
            raise
        except httpx.TransportError as exc:
            # Sem resposta não dá para saber se cobrou: conta a reserva.
            await self._registrar(dia, reserva, 0, conta)
            raise FalhaDoProvedor(f"{type(exc).__name__} na OpenRouter") from exc
        if resposta.is_error:
            await self._registrar(dia, Decimal(0), 0, conta)
            if resposta.status_code in _STATUS_DE_ENTRADA:
                raise EntradaRecusada(f"OpenRouter HTTP {resposta.status_code}")
            raise FalhaDoProvedor(f"OpenRouter HTTP {resposta.status_code}")
        try:
            corpo = resposta.json()
            dados = sorted(corpo["data"], key=lambda item: item["index"])
            uso = corpo.get("usage") or {}
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            await self._registrar(dia, reserva, 0, conta)
            raise FalhaDoProvedor("OpenRouter respondeu sem os vetores") from exc
        custo, tokens = _custo(uso, reserva, tarifa)
        await self._registrar(dia, custo, tokens, conta)
        if custo > reserva:
            raise TetoDeCusto(f"cobrança de US$ {custo} acima da reserva de US$ {reserva}")
        if [item["index"] for item in dados] != list(range(len(lote))):
            raise EntradaRecusada("OpenRouter devolveu índices inválidos no lote de embeddings")
        vetores = []
        for item in dados:
            try:
                vetor = [float(valor) for valor in item["embedding"]]
            except (KeyError, TypeError, ValueError) as exc:
                raise EntradaRecusada("OpenRouter devolveu vetor inválido") from exc
            if len(vetor) != config.dimensoes or not all(map(math.isfinite, vetor)) or not any(vetor):
                raise EntradaRecusada("OpenRouter devolveu vetor inválido")
            vetores.append(vetor)
        return vetores

    async def _conferir_teto(
        self, dia: date, reserva: Decimal, config: IndiceDeContexto, conta: str,
    ) -> None:
        if self.teto_execucao is not None:
            gasto, teto = self.gasto_execucao, self.teto_execucao
        else:
            gasto, teto = await self.livro.gasto(dia, conta), _teto_do_dia(conta, config)
        if gasto + reserva > teto:
            raise TetoDeCusto(
                f"{conta}: gasto de US$ {gasto} mais a reserva de US$ {reserva} passaria do teto de US$ {teto}"
            )

    async def _registrar(self, dia: date, custo: Decimal, tokens: int, conta: str) -> None:
        self.gasto_execucao += custo
        await self.livro.somar(dia, conta, custo, tokens)

    async def _sondar(self, config: IndiceDeContexto, origem: str = ORIGEM_CONVERSAS) -> None:
        try:
            await self.embeddings([_SONDA], "search_document", config, origem=origem)
        except EntradaRecusada as exc:
            raise FalhaDoProvedor(f"o provedor recusa até a sonda ({exc})") from exc

    async def _embutir(
        self, grupo: list[Item], config: IndiceDeContexto,
    ) -> tuple[list[tuple[Mapping[str, Any], list[Trecho], list[list[float]]]],
               list[tuple[Mapping[str, Any], EntradaRecusada]]]:
        textos = [trecho.texto for _, parte in grupo for trecho in parte]
        try:
            vetores = iter(
                await self.embeddings(textos, "search_document", config, origem=ORIGEM_CONVERSAS)
                if textos else []
            )
        except EntradaRecusada as exc:
            if len(grupo) == 1:
                await self._sondar(config)
                return [], [(grupo[0][0], exc)]
            prontos, recusados = [], []
            for item in grupo:
                p, r = await self._embutir([item], config)
                prontos += p
                recusados += r
            return prontos, recusados
        return [(mensagem, parte, [next(vetores) for _ in parte]) for mensagem, parte in grupo], []

    async def processar_lote(
        self, config: IndiceDeContexto, *, historico: bool = False,
    ) -> tuple[int, int] | None:
        """Grava o próximo lote da fila. Devolve (mensagens resolvidas, trechos gravados), ou
        None se outro processo está com a fila. Falha do provedor e teto sobem como exceção,
        depois de gravar o que já tinha dado certo."""
        contas = _contas(config)
        if not contas:
            return 0, 0
        versao, versao_leitura = _versao(config), _versao_leitura(config)
        filtro = {"contas": contas, "lote": config.lote_mensagens}
        async with self.db.get_session() as db:
            if historico:
                await db.execute(_ENFILEIRAR_HISTORICO, filtro)
                await db.commit()  # libera FKs antes de chamar a API
            bloqueio = await db.scalar(
                text("SELECT pg_try_advisory_xact_lock(hashtext(:chave))"),
                {"chave": f"memoria_indice_{historico}"},
            )
            if not bloqueio:
                return None
            mensagens = (await db.execute(_PENDENTES, {
                **filtro, "historico": historico, "versao": versao,
                "tentativas_max": config.tentativas_max,
            })).mappings().all()
            itens = [(mensagem, trechos_da_mensagem(mensagem, config)) for mensagem in mensagens]
            if config.leituras and not historico:
                leituras = (await db.execute(_PENDENTES_LEITURAS, {
                    **filtro, "versao": versao_leitura, "tentativas_max": config.tentativas_max,
                })).mappings().all()
                itens.extend(
                    (leitura, list(trechos(leitura["conteudo"], config, limitar=False))) for leitura in leituras
                )
            resolvidas = gravados = 0
            falha: Exception | None = None
            for grupo in grupos(itens, config.lote_trechos):
                try:
                    prontos, recusados = await self._embutir(grupo, config)
                except (FalhaDoProvedor, TetoDeCusto) as exc:
                    falha = exc
                    break
                for mensagem, parte, vetores in prontos:
                    if "revisao" in mensagem:
                        gravados += await self._gravar_leitura(db, mensagem, parte, vetores, versao_leitura, config)
                    else:
                        gravados += await self._gravar(db, mensagem, parte, vetores, versao, config)
                for mensagem, erro in recusados:
                    adiar = _ADIAR_LEITURA if "revisao" in mensagem else _ADIAR
                    await db.execute(adiar, {
                        "id": mensagem["id"], "revisao": mensagem.get("revisao"), "erro": str(erro)[:300],
                        "espera_base": config.espera_base_s, "espera_max": config.espera_max_s,
                    })
                    logger.warning("[indice] mensagem %s recusada: %s", mensagem["id"], erro)
                resolvidas += len(prontos) + len(recusados)
            await db.commit()
        if falha is not None:
            raise falha
        return resolvidas, gravados

    async def _gravar(
        self, db: Any, mensagem: Mapping[str, Any], parte: list[Trecho],
        vetores: list[list[float]], versao: str, config: IndiceDeContexto,
    ) -> int:
        params = {"id": mensagem["id"], "versao": versao}
        atual = (await db.execute(text("""
            SELECT content, role, created_at, tool_call_id, msg_metadata FROM conversation_message
            WHERE id = :id FOR SHARE
        """), params)).mappings().first()
        if atual is None or atual["tool_call_id"] is not None or any(
            atual[campo] != mensagem[campo] for campo in ("content", "role", "created_at")
        ):
            return 0  # mudou depois da leitura: o gatilho já a pôs de volta na fila
        if _ignorar_mensagem(atual) != _ignorar_mensagem(mensagem):
            return 0  # calada ou origem mudou depois da leitura: o gatilho já a pôs de volta na fila
        linhas = [
            {**params, "pos": pos, "inicio": trecho.inicio, "trecho": trecho.texto,
             "data": mensagem["created_at"], "modelo": config.modelo,
             "dimensoes": config.dimensoes, "vetor": str(vetor)}
            for pos, (trecho, vetor) in enumerate(zip(parte, vetores, strict=True))
        ]
        await db.execute(text("DELETE FROM memoria_indice WHERE mensagem_id = :id"), params)
        if linhas:
            await db.execute(text("""
                INSERT INTO memoria_indice
                    (mensagem_id, posicao, inicio, trecho, data, versao, modelo, dimensoes, vetor)
                VALUES (:id, :pos, :inicio, :trecho, :data, :versao, :modelo, :dimensoes, CAST(:vetor AS vector))
            """), linhas)
        await db.execute(text("""
            UPDATE memoria_indice_trabalho
            SET versao = :versao, tentativas = 0, erro = NULL, proxima_em = NULL
            WHERE mensagem_id = :id
        """), params)
        return len(linhas)

    async def _gravar_leitura(
        self, db: Any, leitura: Mapping[str, Any], parte: list[Trecho],
        vetores: list[list[float]], versao: str, config: IndiceDeContexto,
    ) -> int:
        id_ = await db.scalar(text("""
            UPDATE memoria_indice_leitura
            SET versao = :versao, tentativas = 0, erro = NULL, proxima_em = NULL
            WHERE id = :id AND revisao = :revisao
            RETURNING id
        """), {"id": leitura["id"], "revisao": leitura["revisao"], "versao": versao})
        if id_ is None:
            return 0  # leitura corrigida ou removida enquanto aguardava o provedor
        await db.execute(text("DELETE FROM memoria_indice_leitura_trecho WHERE leitura_id = :id"), {"id": id_})
        if parte:
            await db.execute(text("""
                INSERT INTO memoria_indice_leitura_trecho
                    (leitura_id, posicao, inicio, trecho, modelo, dimensoes, vetor)
                VALUES (:id, :pos, :inicio, :trecho, :modelo, :dimensoes, CAST(:vetor AS vector))
            """), [
                {"id": id_, "pos": pos, "inicio": trecho.inicio, "trecho": trecho.texto,
                 "modelo": config.modelo, "dimensoes": config.dimensoes, "vetor": str(vetor)}
                for pos, (trecho, vetor) in enumerate(zip(parte, vetores, strict=True))
            ])
        return len(parte)

    async def processar_arquivo(self, config: IndiceDeContexto) -> tuple[int, int] | None:
        """Indexa um arquivo novo ou, na janela, um arquivo do acervo anterior.

        O arquivo é reservado numa transação curta antes da extração e do provedor: a tentativa
        já conta e a espera já vale. Se a extração quebra, trava ou derruba o processo, a fila
        segue para o próximo, e ele só volta depois da espera, até `tentativas_max`
        (fai_20261207_rier). Provedor, teto, banco e desligamento não são culpa do arquivo: a
        reserva é desfeita e a exceção sobe para a espera do laço."""
        if not config.arquivos or config.modo == "desligado" or not config.contas or self.caminho_blob is None:
            return 0, 0
        historico = janela_preenchimento(config)
        versao, limites = _versao_arquivo(config), _limites_arquivo(config)
        filtro = {
            "contas": _contas(config), "historico": historico, "versao": versao,
            "tentativas_max": config.tentativas_max, "lote": config.lote_mensagens,
            "limites": limites, "erros_de_limite": list(_ERROS_DE_LIMITE),
        }
        async with self.db.get_session() as db:
            bloqueio = await db.scalar(text("SELECT pg_try_advisory_xact_lock(hashtext('memoria_indice_arquivos'))"))
            if not bloqueio:
                return None
            arquivo = (await db.execute(arquivos_indice.PENDENTE, filtro)).mappings().first()
            if arquivo is None and historico:
                await db.execute(arquivos_indice.ENFILEIRAR_HISTORICO, filtro)
                await db.commit()
                return 0, 0
            if arquivo is None or await db.scalar(arquivos_indice.ATUAL, {"id": arquivo["id"]}) is None:
                return 0, 0
            tentativas = arquivo["tentativas"] + 1
            espera = _espera(config, tentativas)
            reservado = await db.scalar(arquivos_indice.RESERVAR, {
                "id": arquivo["id"], "atualizado_em": arquivo["atualizado_em"], "versao": versao,
                "limites": limites, "tentativas": tentativas, "espera": espera,
            })
            await db.commit()  # sai da transação antes de ler o blob ou chamar o provedor
        if reservado is None:
            return 0, 0
        try:
            estado, erro, partes, vetores = await self._indexar_arquivo(arquivo, config)
        except BaseException:
            await self._devolver_arquivo(arquivo["id"], reservado, arquivo["tentativas"])
            raise
        if estado != "pendente":
            tentativas, espera = 0, 0.0

        id_ = arquivo["id"]
        async with self.db.get_session() as db:
            if await db.scalar(arquivos_indice.ATUAL, {"id": id_}) is None:
                return 0, 0
            atual = await db.scalar(arquivos_indice.ATUALIZAR, {
                "id": id_, "atualizado_em": reservado, "estado": estado,
                "versao": versao, "tentativas": tentativas, "erro": erro, "espera": espera,
            })
            if atual is None:
                return 0, 0  # o arquivo mudou durante o trabalho: o gatilho já o pôs de volta na fila
            await db.execute(arquivos_indice.REMOVER_TRECHOS, {"id": id_})
            if vetores:
                await db.execute(arquivos_indice.INSERIR_TRECHOS, [
                    {"id": id_, "posicao": pos, "localizador": local, "inicio": parte.inicio,
                     "trecho": parte.texto, "modelo": config.modelo, "dimensoes": config.dimensoes,
                     "vetor": str(vetor)}
                    for pos, ((local, parte), vetor) in enumerate(zip(partes, vetores, strict=True))
                ])
            await db.commit()
        return 1, len(vetores)

    async def _indexar_arquivo(
        self, arquivo: Mapping[str, Any], config: IndiceDeContexto,
    ) -> tuple[str, str | None, list[tuple[str, Trecho]], list[list[float]]]:
        """Estado final do arquivo reservado. Só o que é defeito do arquivo vira estado."""
        assert self.caminho_blob is not None
        try:
            partes = await asyncio.wait_for(asyncio.to_thread(
                _trechos_do_arquivo, self.caminho_blob(arquivo["sha256"]), arquivo, config,
            ), config.arquivo_extracao_prazo_s)
        except ArquivoIgnorado as exc:
            return "ignorado", str(exc), [], []
        except asyncio.TimeoutError:  # antes de OSError, que o inclui desde o Python 3.11
            # A thread não para, mas a fila segue; o arquivo volta se o prazo mudar.
            logger.warning("[indice] extração do arquivo %s passou de %.0f s", arquivo["id"],
                           config.arquivo_extracao_prazo_s)
            return "ignorado", "extracao:prazo", [], []
        except OSError as exc:  # blob ausente ou ilegível agora: volta depois da espera
            return "pendente", type(exc).__name__, [], []
        except Exception as exc:  # defeito do arquivo que o extrator não previu
            logger.warning("[indice] extração do arquivo %s falhou: %s", arquivo["id"], type(exc).__name__)
            return "ignorado", f"extracao:{type(exc).__name__}", [], []
        entradas = [parte.texto for _, parte in partes]
        if not entradas:
            return "ignorado", "sem_texto", [], []
        reserva = _reserva(entradas, config)
        teto = _teto_do_dia(ORIGEM_ARQUIVOS, config)
        if teto > 0 and reserva > teto:
            return "ignorado", "teto_por_arquivo", [], []
        # Confere o arquivo inteiro antes do primeiro lote, para não pagar metade dele.
        await self._conferir_teto(_hoje(config), reserva, config, self._conta(ORIGEM_ARQUIVOS))
        try:
            vetores = await self.embeddings(entradas, "search_document", config, origem=ORIGEM_ARQUIVOS)
        except EntradaRecusada as exc:
            await self._sondar(config, ORIGEM_ARQUIVOS)
            return "pendente", type(exc).__name__, [], []
        return "concluido", None, partes, vetores

    async def _devolver_arquivo(self, id_: UUID, reservado: datetime, tentativas: int) -> None:
        try:
            async with self.db.get_session() as db:
                await db.execute(arquivos_indice.DEVOLVER, {
                    "id": id_, "atualizado_em": reservado, "tentativas": tentativas,
                })
                await db.commit()
        except Exception as exc:  # a reserva fica: o arquivo volta depois da espera
            logger.warning("[indice] reserva do arquivo %s não foi desfeita: %s", id_, type(exc).__name__)

    async def buscar_arquivos(
        self, user_id: UUID, config: IndiceDeContexto, *, limite: int,
        inicio: datetime | None, fim: datetime | None, vetor: list[float] | None = None,
        termos: tuple[str, ...] = (),
    ) -> list[dict[str, Any]]:
        if not config.arquivos or config.modo == "desligado" or user_id not in config.contas or limite <= 0:
            return []
        padroes = _padroes_exatos(termos)
        if vetor is None and not padroes:
            return []
        if vetor is not None and len(vetor) != config.dimensoes:
            raise ValueError("dimensão da consulta difere do índice")
        sql = arquivos_indice.BUSCA_PALAVRA if vetor is None else arquivos_indice.BUSCA_VETOR
        async with self.db.get_session() as db:
            linhas = (await db.execute(sql, {
                "dono": user_id, "inicio": inicio, "fim": fim, "limite": limite,
                "versao": _versao_arquivo(config), "modelo": config.modelo, "dimensoes": config.dimensoes,
                "vetor": str(vetor), "padroes": padroes, "distancia_maxima": config.recall_distancia_maxima,
            })).mappings().all()
        return [dict(linha) for linha in linhas]

    async def buscar_leituras(
        self, user_id: UUID, sessao: UUID, config: IndiceDeContexto, *, limite: int,
        inicio: datetime | None, fim: datetime | None, vetor: list[float] | None = None,
        termos: tuple[str, ...] = (),
    ) -> list[dict[str, Any]]:
        if not config.leituras or user_id not in config.contas or limite <= 0:
            return []
        padroes = _padroes_exatos(termos)
        if vetor is None and not padroes:
            return []
        params = dict(
            dono=user_id, sessao=sessao, inicio=inicio, fim=fim, limite=limite,
            versao=_versao_leitura(config), modelo=config.modelo, dimensoes=config.dimensoes,
            vetor=str(vetor), padroes=padroes, distancia_maxima=config.recall_distancia_maxima,
        )
        async with self.db.get_session() as db:
            linhas = (await db.execute(sql_busca_leituras(vetorial=vetor is not None), params)).mappings().all()
        return [dict(linha) for linha in linhas]

    async def pendencias(self, config: IndiceDeContexto) -> dict[str, int]:
        """Mensagens das contas ainda fora do índice: prontas, em espera e recusadas de vez."""
        async with self.db.get_session() as db:
            linha = (await db.execute(_PENDENCIAS, {
                "contas": _contas(config), "versao": _versao(config),
                "tentativas_max": config.tentativas_max,
            })).mappings().one()
        return {chave: int(valor or 0) for chave, valor in linha.items()}

    async def buscar(
        self, consulta: str, user_id: UUID, config: IndiceDeContexto, *, limite: int,
        sessao: UUID | None = None, exceto_sessao: UUID | None = None,
        inicio: datetime | None = None, fim: datetime | None = None,
        exceto_mensagem: UUID | None = None,
    ) -> list[dict[str, Any]]:
        if not consulta.strip() or limite <= 0:
            return []
        vetores = await self.embeddings_de_busca([consulta], user_id, config)
        if not vetores:
            return []
        vetor, = vetores
        return await self.buscar_vetor(
            consulta, vetor, user_id, config, limite=limite, sessao=sessao,
            exceto_sessao=exceto_sessao, inicio=inicio, fim=fim, exceto_mensagem=exceto_mensagem,
        )

    async def buscar_vetor(
        self, consulta: str, vetor: list[float], user_id: UUID, config: IndiceDeContexto,
        *, limite: int, sessao: UUID | None = None, exceto_sessao: UUID | None = None,
        inicio: datetime | None = None, fim: datetime | None = None,
        exceto_mensagem: UUID | None = None,
        limite_por_sessao: int | None = None,
        sessoes_ja_exibidas: tuple[UUID, ...] = (),
        mensagens_excluidas: tuple[UUID, ...] = (),
    ) -> list[dict[str, Any]]:
        if not consulta.strip() or limite <= 0 or UUID(str(user_id)) not in config.contas:
            return []
        if len(vetor) != config.dimensoes:
            raise ValueError("dimensão da consulta difere do índice")
        params = _filtros(user_id, config, limite, sessao, exceto_sessao, inicio, fim, exceto_mensagem)
        params["mensagens_excluidas"] = list(mensagens_excluidas)
        params["vetor"] = str(vetor)
        params["consulta_normalizada"] = re.sub(r"\W+", " ", consulta.lower()).strip()
        params["sessoes_ja_exibidas"] = list(sessoes_ja_exibidas)
        sql = _BUSCAR
        if limite_por_sessao is not None:
            sql = _BUSCAR_RECALL
            params["limite_por_sessao"] = limite_por_sessao
            params["distancia_maxima"] = config.recall_distancia_maxima
        async with self.db.get_session() as db:
            linhas = (await db.execute(sql, params)).mappings().all()
        return [dict(linha) for linha in linhas]

    async def buscar_por_palavra(
        self, termos: Iterable[str], user_id: UUID, config: IndiceDeContexto,
        *, limite: int, sessao: UUID | None = None, exceto_sessao: UUID | None = None,
        inicio: datetime | None = None, fim: datetime | None = None,
        exceto_mensagem: UUID | None = None,
        limite_por_sessao: int | None = None,
        mensagens_excluidas: tuple[UUID, ...] = (),
    ) -> list[dict[str, Any]]:
        if limite <= 0 or UUID(str(user_id)) not in config.contas:
            return []
        padroes = _padroes_exatos(termos)
        if not padroes:
            return []
        params = _filtros(user_id, config, limite, sessao, exceto_sessao, inicio, fim, exceto_mensagem)
        params["mensagens_excluidas"] = list(mensagens_excluidas)
        params["padroes"] = padroes
        sql = _BUSCAR_TERMOS
        if limite_por_sessao is not None:
            sql = _BUSCAR_TERMOS_RECALL
            params["limite_por_sessao"] = limite_por_sessao
        async with self.db.get_session() as db:
            linhas = (await db.execute(sql, params)).mappings().all()
        return [dict(linha) for linha in linhas]


async def gravar_em_sombra(indice: IndiceDeContextoService, *, arquivos: bool = False) -> None:
    processar = indice.processar_arquivo if arquivos else indice.processar_lote
    origem = "arquivos" if arquivos else "mensagens"
    espera_falha = 0.0
    while True:
        config = ajustes().indice
        espera = config.intervalo_s
        if config.modo in ("sombra", "ligado"):
            try:
                lote = await processar(config)
            except TetoDeCusto as exc:
                logger.warning("[indice] %s; confere de novo em %.0f s", exc, config.espera_max_s)
                espera = config.espera_max_s
            except Exception as exc:  # provedor ou banco: espera dobrando, sem culpar mensagem
                espera_falha = min(config.espera_max_s, max(config.intervalo_s, espera_falha * 2))
                logger.warning(
                    "[indice] %s; lote permanece pendente, nova tentativa em %.0f s",
                    exc if isinstance(exc, FalhaDoProvedor) else type(exc).__name__, espera_falha,
                )
                espera = espera_falha
            else:
                espera_falha = 0.0
                if lote is not None and lote[0]:
                    logger.info("[indice] %s=%d trechos=%d", origem, *lote)
                    espera = config.pausa_lote_s
        await asyncio.sleep(espera)
