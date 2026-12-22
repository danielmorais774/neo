"""Tools de contato e da fila de atenção (docs/presence-attention-plan.md, F2)."""

from modules.attention.executor import AttentionToolExecutor
from modules.attention.tools import (
    ALL_ATTENTION_TOOLS,
    ATTENTION_TOOL_NAMES,
    ATTENTION_TOOLS,
    CONTACT_TOOLS,
)

__all__ = [
    "ALL_ATTENTION_TOOLS",
    "ATTENTION_TOOLS",
    "ATTENTION_TOOL_NAMES",
    "AttentionToolExecutor",
    "CONTACT_TOOLS",
]
