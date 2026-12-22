"""Canais: as sessões que nascem do Neo, agrupadas em blocos (docs/canais-plan.md)."""

from core.channels.keys import AGENDA, GERAL, Block, chamado_block, contact_block, task_block
from core.channels.store import CHANNEL_SERVICE, DEFAULT_CHANNELS, ChannelStore

__all__ = [
    "AGENDA", "Block", "CHANNEL_SERVICE", "ChannelStore", "DEFAULT_CHANNELS", "GERAL", "chamado_block", "contact_block",
    "task_block",
]
