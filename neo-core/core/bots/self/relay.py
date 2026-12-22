"""O repasse: envelope da filha → entrega em camadas no job do pai (§4.1, passo 7).

Não há redator aqui: o dispatcher usa a ``conclusao`` declarada como está
(docs/resposta-final-e-bastidores-plan.md) e monta o ``msg_metadata.delivery``, a
notificação e a linha da fila de atenção. O texto da filha vai íntegro no
``relatorio`` (o cartão de resultado, aberto). Puro.
"""

from __future__ import annotations

from typing import Any

from core.bots.self.envelope import Answer
from core.jobs.camadas import problemas_da_conclusao


def safe_conclusion(answer: Answer, *, title: str, max_chars: int) -> tuple[str, list[str]]:
    """A conclusão que vai ao balão e à voz, e os problemas que a guarda achou.

    A guarda é a mesma do redator (uuid, URL, caminho, palavra de bastidor, teto).
    Falhou: texto fixo, sem chamar modelo de novo.
    """
    problemas = problemas_da_conclusao(answer.conclusion, max_chars)
    if not problemas:
        return answer.conclusion.strip(), []
    if answer.status == "failed":
        return f"Não consegui terminar à parte: {title}.", problemas
    return f"Pronto: {title}.", problemas


def entrega(
    answer: Answer,
    *,
    title: str,
    child_session_id: str,
    step_id: str,
    conclusion_max_chars: int,
    text_max_chars: int,
    inferred: bool = False,
) -> dict[str, Any]:
    """`extra_metadata["entrega"]` do job da etapa, nas camadas que o dispatcher conhece."""
    conclusao, _ = safe_conclusion(answer, title=title, max_chars=conclusion_max_chars)
    fatos: list[str] = []
    if answer.status == "partial" or inferred:
        fatos.append("Entrega parcial: a tarefa à parte não fechou do jeito combinado; "
                     "abaixo vai o que ela deixou pronto.")
    texto = answer.text.strip()
    if len(texto) > text_max_chars:
        texto = texto[:text_max_chars].rstrip() + "\n\n[…] (o resto está na sessão à parte)"
    return {
        "conclusao": conclusao,
        "fatos": fatos,
        "relatorio": texto,
        "relatorio_aberto": True,
        "bastidores": [
            f"feito à parte, na sessão {child_session_id}",
            f"etapa {step_id} ({'inferida pelo código' if inferred else answer.status})",
        ],
        "cerebro": [
            f"Esta tarefa foi feita numa sessão à parte (session_id={child_session_id}, "
            f"step_id={step_id}). O trabalho, os caminhos no /workspace e as tentativas estão lá. "
            "Pedido de alteração desta tarefa vai para lá pelo código; não refaça aqui.",
        ],
    }
