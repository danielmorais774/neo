"""Vincula uma busca à caixa verificada no último turno da conversa."""

from __future__ import annotations

import re
from typing import Any

from core.authority import com_portao


LEITURAS_EMAIL = frozenset({"email_inbox", "email_buscar", "email_message", "email_anexo"})

_CONTINUA_BUSCA = re.compile(
    r"^\s*(?:e\s+(?:a|o|as|os)\s|(?:chegou|recebi|recebeu|tem|t[eê]m|"
    r"acha|encontra|procura|busca|v[êe]|veja|olha|confere|confira)\b)", re.IGNORECASE,
)
_MUDA_ESCOPO = re.compile(
    r"@|\b(?:outr[oa]|suporte|neo|trabalho|corporativ[oa]|c[oó]digo|verifica[cç][aã]o|"
    r"(?:seu|teu) e-?mail|cadastro|login|confirma[cç][aã]o)\b", re.IGNORECASE,
)


def caixa_do_turno(extra_metadata: dict[str, Any] | None) -> str | None:
    caixas = {
        passo["credencial"]
        for passo in (extra_metadata or {}).get("tool_trace") or ()
        if isinstance(passo, dict) and passo.get("tool") in LEITURAS_EMAIL
        and passo.get("ok") and isinstance(passo.get("credencial"), str) and passo["credencial"]
    }
    return next(iter(caixas)) if len(caixas) == 1 else None


class BuscaComContexto:
    def __init__(self, executor: Any, credencial: str) -> None:
        self._executor = com_portao(executor, rotulo="contexto de e-mail")
        self._credencial = credencial

    async def execute_tool_call(self, call: Any) -> Any:
        if call.name == "email_buscar" and not (call.arguments or {}).get("credential"):
            argumentos = {**(call.arguments or {}), "credential": self._credencial}
            call = call.model_copy(update={"arguments": argumentos})
            resultado = await self._executor.execute_tool_call(call)
            if isinstance(resultado.result, dict) and resultado.result.get("ok"):
                resultado.result["origem_caixa"] = "turno_anterior"
            return resultado
        return await self._executor.execute_tool_call(call)


def com_contexto(executor: Any, history: list[dict[str, str]], pedido: str) -> Any:
    if not _CONTINUA_BUSCA.search(pedido) or _MUDA_ESCOPO.search(pedido):
        return executor
    ultimo = next((m for m in reversed(history) if m.get("role") == "assistant"), {})
    credencial = ultimo.get("email_credencial")
    return BuscaComContexto(executor, credencial) if credencial else executor
