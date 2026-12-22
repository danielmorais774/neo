"""Consultas de saídas de servidor fora do volume visível ao sandbox."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from bisect import bisect_right
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text

from shared.ajustes import ToolOutput, ajustes

logger = logging.getLogger(__name__)
_PREFIXO = "saida-servidor:"
# Cada entrada é uma leitura cujo resultado pode voltar ao mesmo dono.
# Atuações, credenciais, imagens e resultados de recall já têm outros contratos.
_GUARDADAS = {
    "email_buscar", "email_inbox", "email_message",
    "web_search", "web_fetch", "file_list", "file_info", "file_read", "data_list", "data_get",
}
_LINHAS = re.compile(r"([1-9][0-9]{0,8})(?:-([1-9][0-9]{0,8}))?")
_INSERIR = text("""
    INSERT INTO tool_output_snapshot (id, user_id, session_id, body, expires_at)
    SELECT :id, :dono, s.id, :body, now() + make_interval(hours => :horas)
    FROM conversation_session s
    WHERE s.id = :sessao_id AND s.user_id = :dono
      AND (s.session_metadata->>'deleted_at') IS NULL
""")
_LIMPAR = text("""
    DELETE FROM tool_output_snapshot WHERE id IN (
        SELECT id FROM tool_output_snapshot WHERE expires_at <= now()
        ORDER BY expires_at LIMIT 100
        FOR UPDATE SKIP LOCKED
    )
""")
_BUSCAR = text("""
    SELECT body FROM tool_output_snapshot
    WHERE id = :id AND user_id = :dono AND expires_at > now()
""")
_INDISPONIVEL = "Saída indisponível. Ela pode ter expirado."
_TEM_TABELA = text("SELECT to_regclass('tool_output_snapshot') IS NOT NULL")


def referencia_servidor(valor: object) -> bool:
    return isinstance(valor, str) and valor.startswith(_PREFIXO)


@dataclass(frozen=True)
class SaidaGuardada:
    referencia: str
    previa: str


class SaidasServidor:
    def __init__(self, db: Any) -> None:
        self._db = db

    async def guardar(
        self, *, dono: UUID, sessao_id: UUID | None, tool: str, resultado: Any, config: ToolOutput,
    ) -> SaidaGuardada | None:
        if sessao_id is None or not config.servidor or not config.habilitada(dono) or tool not in _GUARDADAS:
            return None
        if isinstance(resultado, dict) and (resultado.get("ok") is False or resultado.get("error")):
            return None
        try:
            if len(str(resultado)) <= config.inline_max_chars:
                return None
            corpo = json.dumps(resultado, ensure_ascii=False, indent=2, allow_nan=False)
            if len(corpo.encode("utf-8")) > config.servidor_max_bytes:
                return None
            identificador = uuid4()
            async with self._db.get_session() as sessao:
                await sessao.execute(_LIMPAR)
                gravado = await sessao.execute(_INSERIR, {
                    "id": identificador, "dono": dono, "sessao_id": sessao_id,
                    "body": corpo, "horas": config.servidor_retencao_h,
                })
                await sessao.commit()
                if gravado.rowcount != 1:
                    return None
        except Exception as exc:
            logger.warning("Falha ao guardar saída de tool %s (%s)", tool, type(exc).__name__)
            return None
        ref = _PREFIXO + str(identificador)
        aviso = (
            f"Resultado da ferramenta guardado em {ref!r}. Para obter os dados, use "
            f"output_query(output={ref!r}, lines='1-40') ou procure um termo literal com grep "
            "(devolve cada linha que casa, com o número).\n"
        )
        if isinstance(resultado, dict) and (resultado.get("truncated") or resultado.get("parcial")):
            aviso += "A ferramenta sinalizou que o resultado de origem é parcial.\n"
        aviso += "Prévia:\n"
        limite = min(config.preview_max_bytes, config.inline_max_chars)
        return SaidaGuardada(ref, aviso + corpo[:max(0, limite - len(aviso))])

    async def consultar(
        self, *, dono: UUID | None, argumentos: dict[str, Any], config: ToolOutput,
    ) -> dict[str, Any]:
        if dono is None or not referencia_servidor(argumentos.get("output")):
            return {"ok": False, "error": _INDISPONIVEL}
        try:
            identificador = UUID(argumentos["output"].removeprefix(_PREFIXO))
        except (AttributeError, KeyError, ValueError):
            return {"ok": False, "error": _INDISPONIVEL}
        try:
            async with self._db.get_session() as sessao:
                corpo = (await sessao.execute(_BUSCAR, {"id": identificador, "dono": dono})).scalar_one_or_none()
        except Exception as exc:
            logger.warning("Falha ao consultar saída de tool (%s)", type(exc).__name__)
            return {"ok": False, "error": _INDISPONIVEL}
        if corpo is None:
            return {"ok": False, "error": _INDISPONIVEL}
        try:
            return _recortar(corpo, argumentos, min(config.preview_max_bytes, config.inline_max_chars), config)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}


async def limpar_saidas_expiradas(db: Any) -> None:
    """A limpeza continua mesmo quando o piloto não aceitar gravações novas."""
    while True:
        await asyncio.sleep(ajustes().tool_output.servidor_limpeza_s)
        try:
            while True:
                async with db.get_session() as sessao:
                    tem_tabela = (await sessao.execute(_TEM_TABELA)).scalar_one()
                    if not tem_tabela:
                        break
                    res = await sessao.execute(_LIMPAR)
                    await sessao.commit()
                if res.rowcount < 100:
                    break
                await asyncio.sleep(0)
        except Exception as exc:
            logger.warning("Falha ao limpar saídas expiradas (%s)", type(exc).__name__)


def _termos_do_grep(termo: str) -> list[str]:
    """Os termos do ``grep`` numa saída do servidor: literais, separados por ``|``.

    É como o modelo escreve no sandbox, onde o grep é regex (``R\\$|preço|parcel``).
    Aqui o mesmo texto procurava o termo inteiro, barras incluídas, e voltava vazio:
    no P11 da régua de 10/12 foram 3 consultas vazias seguidas na mesma página.
    A barra invertida escapa o caractere seguinte. Regex de verdade não: o corpo pode
    ser grande e a busca roda no laço de eventos.
    """
    termos: list[str] = []
    atual: list[str] = []
    i = 0
    while i < len(termo):
        c = termo[i]
        if c == "\\" and i + 1 < len(termo):
            atual.append(termo[i + 1])
            i += 2
            continue
        if c == "|":
            termos.append("".join(atual))
            atual = []
        else:
            atual.append(c)
        i += 1
    termos.append("".join(atual))
    return [t for t in termos if t.strip()]


def _visao_em_linhas(corpo: str) -> list[str]:
    """As linhas da saída guardada, como o modelo as procura.

    O corpo é o resultado em ``json.dumps(indent=2)``: o texto de uma página vira UMA
    linha, com ``\\n`` escapado (fai_20261211_z3sj: a página da Amazon era a linha 3).
    Decodificado, cada campo vira ``caminho: valor`` (``results[2].snippet: …``) e um
    texto com quebras vira ``caminho:`` seguido das suas linhas reais. Corpo que não
    decodifica fica com as linhas que tem.
    """
    try:
        valor = json.loads(corpo)
    except (ValueError, RecursionError):
        return corpo.splitlines()
    linhas: list[str] = []
    try:
        _achatar(valor, "", linhas)
    except RecursionError:
        return corpo.splitlines()
    return linhas


def _achatar(valor: Any, caminho: str, linhas: list[str]) -> None:
    if isinstance(valor, dict) and valor:
        for chave, filho in valor.items():
            _achatar(filho, f"{caminho}.{chave}" if caminho else str(chave), linhas)
    elif isinstance(valor, list) and valor:
        for i, filho in enumerate(valor):
            _achatar(filho, f"{caminho}[{i}]", linhas)
    elif isinstance(valor, str):
        partes = valor.splitlines() or [""]
        if len(partes) == 1:
            linhas.append(f"{caminho}: {partes[0]}" if caminho else partes[0])
        else:
            if caminho:
                linhas.append(f"{caminho}:")
            linhas.extend(partes)
    else:
        texto = json.dumps(valor, ensure_ascii=False)
        linhas.append(f"{caminho}: {texto}" if caminho else texto)


def _recortar(
    corpo: str, argumentos: dict[str, Any], limite: int, config: ToolOutput | None = None,
) -> dict[str, Any]:
    """Uma consulta à saída guardada, sobre a visão em linhas (`_visao_em_linhas`).

    ``offset`` conta caracteres da visão: é o ``next_offset`` de uma resposta anterior.
    """
    intervalo = argumentos.get("lines")
    termo = argumentos.get("grep")
    offset = int(argumentos.get("offset") or 0)
    if argumentos.get("jq") or (intervalo and (termo or offset)):
        raise ValueError("Use lines sozinho ou grep (termos separados por |) com offset opcional; jq é do sandbox.")
    linhas = _visao_em_linhas(corpo)
    inicios: list[int] = []
    total = 0
    for linha in linhas:
        inicios.append(total)
        total += len(linha) + 1
    texto = "".join(f"{linha}\n" for linha in linhas)
    if not 0 <= offset <= len(texto):
        raise ValueError("Offset fora da saída guardada.")

    if intervalo:
        match = _LINHAS.fullmatch(str(intervalo))
        if not match:
            raise ValueError("Use lines='120-180' ou um número de linha positivo.")
        inicio, fim = int(match[1]), int(match[2] or match[1])
        if fim < inicio:
            raise ValueError("O fim deve ser igual ou posterior à primeira linha.")
        if inicio > len(linhas):
            raise ValueError(f"A saída tem {len(linhas)} linhas.")
        posicao = inicios[inicio - 1]
        fim_texto = inicios[fim] if fim < len(linhas) else len(texto)
    elif termo:
        return _grep(texto, linhas, inicios, str(termo), offset, limite, config or ToolOutput())
    else:
        posicao = offset
        fim_texto = len(texto)

    fim_enviado = min(posicao + limite, fim_texto)
    return {
        "ok": True, "text": texto[posicao:fim_enviado], "total_linhas": len(linhas),
        "offset": posicao, "next_offset": fim_enviado if fim_enviado < len(texto) else None,
    }


def _grep(
    texto: str, linhas: list[str], inicios: list[int], termo: str, offset: int, limite: int,
    config: ToolOutput,
) -> dict[str, Any]:
    """Um trecho por ocorrência, com o número da linha, como ``grep -n``.

    Linha curta vai inteira. Linha maior que ``grep_trecho_chars`` vira uma janela em
    volta de cada ocorrência, para que uma página sem quebra de linha não esconda a 2ª
    (era o defeito da 1ª ocorrência só, em outra forma). Ocorrências que caem na mesma
    janela saem juntas.
    """
    termos = _termos_do_grep(termo)
    if not termos:
        return {"ok": True, "text": "", "vazio": True, "note": f"Nenhum trecho contém {termo!r}."}
    padrao = re.compile("|".join(re.escape(t) for t in termos), re.IGNORECASE)
    largura = config.grep_trecho_chars
    trechos: list[str] = []
    usados = 0
    ultimo: tuple[int, int] | None = None  # (linha, fim da janela) do último trecho
    proximo: int | None = None
    for achado in padrao.finditer(texto, offset):
        i = bisect_right(inicios, achado.start()) - 1
        if i >= len(linhas):
            break
        linha = linhas[i]
        pos = achado.start() - inicios[i]
        if ultimo is not None and ultimo[0] == i and pos < ultimo[1]:
            continue
        if len(linha) <= largura:
            ini, fim = 0, len(linha)
        else:
            ini = max(0, pos - largura // 3)
            fim = min(len(linha), ini + largura)
            ini = max(0, fim - largura)
        trecho = f"{i + 1}: {'…' if ini else ''}{linha[ini:fim]}{'…' if fim < len(linha) else ''}"
        if len(trechos) >= config.grep_max_trechos or (trechos and usados + len(trecho) + 1 > limite):
            proximo = achado.start()
            break
        trechos.append(trecho)
        usados += len(trecho) + 1
        ultimo = (i, fim)
    if not trechos:
        return {
            "ok": True, "text": "", "vazio": True,
            "note": "Nenhum trecho contém " + " nem ".join(repr(t) for t in termos) + ".",
        }
    resposta: dict[str, Any] = {
        "ok": True, "text": "\n".join(trechos), "trechos": len(trechos), "total_linhas": len(linhas),
        "offset": offset, "next_offset": proximo,
    }
    if proximo is not None:
        sobram = len(padrao.findall(texto, proximo))
        resposta["note"] = (
            f"Mais {sobram} ocorrência(s) depois destas: chame de novo com offset={proximo} "
            "para continuar, ou use um termo mais específico. Para o contexto de um achado, "
            "lines='N-M' em volta do número da linha."
        )
    return resposta
