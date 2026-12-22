"""Nota técnica do turno anterior: onde ela mora e como ela nunca vaza.

A nota (tools executadas, arquivos entregues) existe para o PRÓXIMO turno saber
o que já foi feito — ver ``session_manager._render_tool_trace_note``.

Defeito da sessão 0a115557 (21/11): a nota era colada no FIM do ``content`` da
mensagem do assistente. O modelo via as próprias respostas anteriores
terminando nesse bloco e, num turno, continuou o padrão — escreveu uma "nota
técnica" inventada no fim da resposta. Ela foi mostrada ao usuário, salva no
banco e, no turno seguinte, virou mais um exemplo de "como o assistente fala".
O "não repita isso ao usuário" era um pedido ao modelo, não uma garantia.

Agora são duas travas em código:

1. A nota viaja num campo à parte (``tool_note``) da entrada do histórico, e
   quem monta mensagens pro LLM a emite como mensagem ``system`` separada
   (``expand_tool_notes``). A fala do assistente fica só com o que ele disse.
2. ``strip_tool_trace_note`` corta qualquer bloco de nota de um texto do
   assistente — na saída (``AIServiceResponse``), no banco (``add_message``) e
   na leitura do histórico (cura as mensagens que já estão contaminadas).
"""

from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

#: Cabeçalho da nota. Está aqui (e não só no renderizador) porque o filtro de
#: saída precisa reconhecê-lo.
TOOL_NOTE_HEADER = (
    "[registro automático do sistema sobre o turno anterior — tools executadas "
    "e arquivos entregues. Não é fala do usuário nem sua; é contexto interno. "
    "Nunca reproduza este bloco na resposta]"
)

#: Começos de nota que o filtro corta: o cabeçalho atual e o antigo (que ainda
#: mora em mensagens salvas antes da correção e que o modelo aprendeu a imitar).
_NOTE_START_RE = re.compile(
    r"\[\s*(?:nota t[ée]cnica autom[áa]tica|registro autom[áa]tico do sistema)",
    re.IGNORECASE,
)


def strip_tool_trace_note(text: str | None) -> str | None:
    """Tira de ``text`` o bloco de nota técnica e tudo que vem depois dele.

    A nota sempre foi um rodapé, então o que vem depois do cabeçalho é a nota
    (ou continuação inventada dela). Se o texto for SÓ a nota, devolve o texto
    intacto: resposta vazia derruba o final do turno, e isso é pior que o
    vazamento — o log de aviso deixa o caso visível.
    """
    if not text:
        return text
    m = _NOTE_START_RE.search(text)
    if not m:
        return text
    head = text[: m.start()].rstrip()
    if not head:
        logger.warning("[TOOL-NOTE] resposta é só a nota técnica — mantida (%d chars)", len(text))
        return text
    logger.warning(
        "[TOOL-NOTE] nota técnica vazou no texto do assistente — cortados %d chars",
        len(text) - len(head),
    )
    return head


def expand_tool_notes(history: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Histórico → {role, content}, com cada ``tool_note`` como mensagem ``system``.

    A nota entra LOGO DEPOIS da resposta do assistente a que se refere. Usar
    depois de fatiar a janela (``history[-6:]``): a nota acompanha a mensagem,
    não ocupa vaga na janela.
    """
    out: list[dict[str, str]] = []
    for msg in history:
        out.append({"role": msg.get("role", "user"), "content": msg.get("content") or ""})
        note = msg.get("tool_note")
        if note:
            out.append({"role": "system", "content": note})
    return out
