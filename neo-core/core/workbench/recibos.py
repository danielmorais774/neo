"""Recibos de saídas do sandbox que o modelo pode consultar de novo."""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from core.workbench.outputs import OUTPUTS_DIR
from core.workbench.saidas_servidor import referencia_servidor
from shared.types import Message


def recibo_da_saida_salva(tool: str, resultado: Any, referencia: str | None = None) -> str | None:
    """Só substitui a prévia se a saída inteira já tem uma referência consultável."""
    if referencia_servidor(referencia):
        return f"Tool: {tool}\nResult: consulte o resultado da ferramenta em output_query(output={referencia!r})."
    if tool not in {"neo_bash", "neo_read_file", "output_query"} or not isinstance(resultado, dict):
        return None
    ref = resultado.get("output")
    caminho = resultado.get("saved_to")
    if not resultado.get("ok") or not resultado.get("truncated") or not isinstance(ref, str):
        return None
    if (
        not re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{6}\.(json|ndjson|csv|tsv|txt)", ref)
        or caminho != f"{OUTPUTS_DIR}/{ref}"
    ):
        return None
    return (
        f"Tool: {tool}\n"
        f"Result: saída completa guardada em {ref!r}. "
        f"Use output_query(output={ref!r}) para consultar a parte necessária."
    )


@dataclass(frozen=True)
class RodadaDeSaidas:
    posicao: int
    tokens: int
    com_recibos: str | None


def registrar_rodada(
    posicao: int,
    linhas: Sequence[str],
    recibos: dict[int, str],
    contar_tokens: Callable[[str], int],
) -> RodadaDeSaidas:
    texto = "\n\n".join(linhas)
    try:
        tokens = contar_tokens(texto)
    except ValueError:
        # Uma saída externa pode conter tokens reservados do provedor.
        return RodadaDeSaidas(posicao, len(texto), None)
    if not recibos:
        return RodadaDeSaidas(posicao, tokens, None)
    compacto = "\n\n".join(recibos.get(i, linha) for i, linha in enumerate(linhas))
    return RodadaDeSaidas(posicao, tokens, compacto if contar_tokens(compacto) < tokens else None)


def podar_rodadas(
    mensagens: list[Message],
    rodadas: Sequence[RodadaDeSaidas],
    *,
    teto_tokens: int,
    rodadas_inteiras: int,
) -> tuple[list[Message], int]:
    """Troca em bloco as prévias antigas e mantém intactas as mensagens de trabalho."""
    if len(rodadas) <= rodadas_inteiras or sum(r.tokens for r in rodadas) <= teto_tokens:
        return mensagens, 0
    antigas = rodadas[:len(rodadas) - rodadas_inteiras]
    trocas = {r.posicao: r.com_recibos for r in antigas if r.com_recibos is not None}
    if not trocas:
        return mensagens, 0
    envio = mensagens.copy()
    for posicao, texto in trocas.items():
        envio[posicao] = envio[posicao].model_copy(update={"content": texto})
    return envio, len(trocas)
