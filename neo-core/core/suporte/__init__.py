"""O chamado de suporte que chega por e-mail (docs/demo-suporte-ponta-a-ponta.md)."""

from core.suporte.runner import build_chamado_runner
from core.suporte.vigia import KIND_CHAMADO, build_vigia, chave_do_email

__all__ = ["KIND_CHAMADO", "build_chamado_runner", "build_vigia", "chave_do_email"]
