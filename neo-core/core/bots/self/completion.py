"""Quando a filha terminou: o fim é um estado, não uma mensagem (§4.5).

A última fala ``is_final`` do Neo não é confiável: pode ser andamento da cascata,
o terminador forçado ("Parei este turno aqui…"), "comecei, te aviso" com um job
rodando, a falha do turno ou nada (pediu o Mac sem ninguém na frente). A etapa só
fecha quando o CÓDIGO vê: turno normal ∧ nada aberto na filha ∧ envelope. Puro.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.entrega.turno import SEM_CONCLUSAO_PREFIXO, sem_conteudo

#: Começos que marcam resposta que não é conclusão, mesmo sem a lista do runner:
#: a falha do turno (`TURN_FAILED_*`, de que o botão "Tentar de novo" do desktop
#: depende) e o terminador padrão do orquestrador. O runner soma as frases reais
#: de `_CYCLE_CLOSING_MESSAGE` (`not_conclusion`), para não copiar texto daqui.
NOT_A_CONCLUSION_PREFIXES = (
    "Parei este turno aqui",
    "Não consegui responder agora —",
    # A resposta de recurso de quando o modelo parou sem texto depois de ferramenta.
    SEM_CONCLUSAO_PREFIXO,
)

DELIVER = "deliver"   # o envelope veio e nada está aberto
WAIT = "wait"         # há job da filha rodando: esperar o resultado cair nela
NUDGE = "nudge"       # acabou sem envelope: um turno de cobrança
PARTIAL = "partial"   # sem envelope depois da cobrança: o código monta a entrega parcial
FAILED = "failed"     # o turno não acabou (prazo, pediu o Mac) e não há nada a entregar


@dataclass(frozen=True)
class TurnEnd:
    """Como o último turno da filha acabou, medido pelo runner."""

    final_text: str | None
    timed_out: bool = False
    pending_client: str | None = None
    #: Frases inteiras que não são conclusão (os terminadores do orquestrador).
    not_conclusion: tuple[str, ...] = ()

    @property
    def normal(self) -> bool:
        texto = (self.final_text or "").strip()
        if self.timed_out or self.pending_client or sem_conteudo(texto):
            return False
        if texto.startswith(NOT_A_CONCLUSION_PREFIXES):
            return False
        return texto not in {t.strip() for t in self.not_conclusion}


def decide(*, end: TurnEnd, open_jobs: int, delivered: bool, nudges: int, nudge_max: int,
           has_partial: bool) -> str:
    """O próximo passo da etapa.

    `has_partial`: existe alguma coisa para entregar parcialmente (uma resposta
    normal da filha ou um arquivo que ela gravou).
    """
    if open_jobs > 0:
        return WAIT
    if delivered:
        return DELIVER
    if end.timed_out:
        return PARTIAL if has_partial else FAILED
    if nudges < nudge_max:
        return NUDGE
    return PARTIAL if has_partial else FAILED


NUDGE_TEXT = (
    "[Cobrança automática — não é mensagem do usuário.] Você terminou sem entregar. "
    "Chame `step_deliver` com `conclusion` (uma ou duas frases: o que foi feito), `text` "
    "(a resposta formatada que o usuário vai ler) e `files` (os file_id que o file_save "
    "devolveu). Se não deu para fazer, chame com `status = \"failed\"` e diga o motivo em "
    "`conclusion`. Não refaça o trabalho que já está pronto."
)
