"""O portão das notificações do desktop (presence-attention §5.2, F2). Puro.

Decide, para UMA notificação, se ela sai agora (push) ou fica na fila de atenção
para sair na volta, num contato só. A ordem das guardas (a primeira que decide
ganha, e o ``reason`` diz qual):

1. ``realtime`` (fila de música, teste) → sai sempre. Atrasar quebraria o player.
   ``liberacao`` (o card de liberação, F2/D2) também: é a única classe que fura janela,
   silêncio e ausência além dela — o pedido parado só anda com a decisão dele.
2. Janela de exclusão ``all`` ativa → segura (só ``window_bypass_classes`` fura).
3. Modo ``stealth`` → segura. Calado é calado (§13.2).
4. Presença ``unknown`` (app fechado, sem sinal) → sai, como sempre (fail-open).
5. ``away`` → segura. ``busy`` → segura, menos o que ele está ESPERANDO
   (``awaited``: a conversa da notificação tem mensagem dele de poucos minutos;
   quem mede é ``delivery._awaited``). O resultado do que ele acabou de pedir
   não é interrupção — é a resposta.
6. turno do Neo em andamento (F3, ``core/presence/turns.py``) → segura, menos o
   ``awaits_owner`` (o card de liberação nasce dentro do turno e é ele que o
   destrava) e o ``awaited`` (o resultado da conversa do turno É a resposta: o
   "entrega do guardado" das notícias, 27/11, voltava depois do turno como
   contato no bloco "Enquanto você estava fora", com popup). O fim do turno é o
   gatilho ``break`` da fila.
7. ``active`` → sai.

2 e 3 vêm ANTES do 4 de propósito (o §5.2 original tinha o fail-open primeiro):
com o app fechado, a notificação "entregue" ficaria no replay e sairia ao reabrir
— furando o silêncio que ele pediu. Janela e silêncio são vontade dele; presença
é medição. Pelo mesmo motivo o ``awaited`` não fura janela nem silêncio.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from core.attention.policy import ContactPolicy
from core.presence.state import ACTIVE, AWAY, BUSY, UNKNOWN

#: Classes de notificação (§5.2).
AWAITS_OWNER = "awaits_owner"
MESSAGE = "message"
RESULT = "result"
REALTIME = "realtime"
#: O card de Solicitação de Liberação (docs/arquivos-do-pedido-e-liberacoes-plan.md, F2,
#: D2). Fura janela, silêncio e ausência como o ``realtime``: é o que destrava um
#: turno parado e vale um aviso de qualquer jeito. Separada do ``awaits_owner`` de
#: propósito — essa é de jobs e WhatsApp e continua retida pelas guardas.
LIBERACAO = "liberacao"
CLASSES = (AWAITS_OWNER, MESSAGE, RESULT, REALTIME, LIBERACAO)


@dataclass(frozen=True)
class GateDecision:
    push: bool
    reason: str

    @property
    def hold(self) -> bool:
        return not self.push


def decide(
    notification_class: str,
    presence: str,
    policy: ContactPolicy,
    now: datetime,
    now_local: datetime,
    *,
    bypass_classes: frozenset[str] = frozenset(),
    in_turn: bool = False,
    awaited: bool = False,
) -> GateDecision:
    if notification_class == REALTIME:
        return GateDecision(True, "realtime")
    if notification_class == LIBERACAO:
        return GateDecision(True, "liberacao")
    window = policy.active_window(now_local, "all")
    if window is not None and notification_class not in bypass_classes:
        return GateDecision(False, f"window:{window.label or window.id}")
    if policy.effective_mode(now) == "stealth":
        return GateDecision(False, "stealth")
    if presence == UNKNOWN:
        return GateDecision(True, "presence:unknown")
    if presence == AWAY or (presence == BUSY and not awaited):
        return GateDecision(False, f"presence:{presence}")
    if in_turn and notification_class != AWAITS_OWNER and not awaited:
        return GateDecision(False, "neo_turn")
    if presence == BUSY or (in_turn and awaited):
        return GateDecision(True, "awaited")
    return GateDecision(True, f"presence:{ACTIVE}")


def urgency_for(notification_class: str, *, failed: bool = False) -> int:
    from shared.ajustes import ajustes

    a = ajustes().attention
    if notification_class in (AWAITS_OWNER, LIBERACAO):
        return a.urgency_awaits_owner
    if notification_class == MESSAGE:
        return a.urgency_message
    if notification_class == RESULT:
        return a.urgency_result_fail if failed else a.urgency_result_ok
    return 50
