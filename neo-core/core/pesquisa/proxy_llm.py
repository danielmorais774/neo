"""Proxy de LLM, compatível com OpenAI, para o GPT Researcher.

docs/pesquisa-web-implementacao-plan.md §2.3. O contêiner ``neo-research`` usa o
provedor ``openai`` do SDK com ``OPENAI_BASE_URL`` apontando para o neo-core e
pede um de três apelidos. Aqui o código decide:

- **o modelo:** o apelido resolve um papel do painel (``pesquisa_*``). Nada de
  chave de provedor dentro do contêiner;
- **o teto de custo:** tokens somados no diário da pesquisa; passou de
  ``[pesquisa] tokens_max_por_pesquisa``, 429;
- **a resposta vazia:** o DeepSeek gasta o orçamento raciocinando e volta sem
  conteúdo em ~1 de 4 chamadas longas. Uma retentativa com o dobro do teto
  resolve.

O raciocínio da OpenRouter já sai desligado pelo próprio provedor.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

from core.pesquisa.diario import Diario

APELIDOS = {
    "neo-rapido": "pesquisa_rapido",
    "neo-redator": "pesquisa_redator",
    "neo-estrategico": "pesquisa_estrategico",
}
_PAPEIS_ACEITOS = {"system": "system", "developer": "system", "user": "user", "assistant": "assistant"}


class ErroDoProxy(Exception):
    def __init__(self, status: int, mensagem: str) -> None:
        super().__init__(mensagem)
        self.status = status
        self.mensagem = mensagem


async def resolver_modelo(db: Any, apelido: str) -> str:
    papel = APELIDOS.get(apelido or "")
    if papel is None:
        raise ErroDoProxy(400, f"modelo '{apelido}' não existe aqui; use um de {sorted(APELIDOS)}")
    from modules.model_config import get_model_config

    return str((await get_model_config(db, papel))["model"])


def _texto(conteudo: Any) -> str:
    """``content`` da OpenAI: texto ou lista de partes (só as de texto contam)."""
    if isinstance(conteudo, str):
        return conteudo
    if isinstance(conteudo, list):
        return "\n".join(str(p.get("text") or "") for p in conteudo if isinstance(p, dict) and p.get("type") == "text")
    return "" if conteudo is None else str(conteudo)


def mensagens(corpo: dict) -> list:
    from shared import Message, MessageRole

    saida = []
    for m in corpo.get("messages") or []:
        papel = _PAPEIS_ACEITOS.get(str(m.get("role") or ""))
        if papel is None:
            raise ErroDoProxy(400, f"papel de mensagem '{m.get('role')}' não é aceito por este proxy")
        saida.append(Message(role=MessageRole(papel), content=_texto(m.get("content"))))
    if not saida:
        raise ErroDoProxy(400, "messages vazio")
    return saida


def _uso(resp: Any) -> tuple[int, int] | None:
    uso = getattr(getattr(resp, "_response", None), "usage", None)
    if uso is None:
        return None
    return int(getattr(uso, "prompt_tokens", 0) or 0), int(getattr(uso, "completion_tokens", 0) or 0)


async def completar(*, corpo: dict, router: Any, db: Any, diario: Diario, aj: Any) -> dict:
    """Uma ``chat.completion`` no formato da OpenAI. Levanta ``ErroDoProxy``."""
    apelido = str(corpo.get("model") or "")
    modelo = await resolver_modelo(db, apelido)
    if corpo.get("tools") or corpo.get("functions"):
        raise ErroDoProxy(400, "tools não são aceitas por este proxy")
    usados = diario.tokens_usados()
    if usados >= aj.tokens_max_por_pesquisa:
        diario.trace(f"teto de {aj.tokens_max_por_pesquisa} tokens atingido ({usados}); chamada recusada")
        raise ErroDoProxy(429, f"teto de {aj.tokens_max_por_pesquisa} tokens desta pesquisa atingido ({usados})")

    msgs = mensagens(corpo)
    max_tokens = int(corpo.get("max_completion_tokens") or corpo.get("max_tokens") or 4096)
    temperatura = float(corpo["temperature"]) if corpo.get("temperature") is not None else 0.3
    extra: dict[str, Any] = {}
    if corpo.get("response_format"):
        extra["response_format"] = corpo["response_format"]

    provider = router.get_provider_for_model(modelo)
    t0 = time.monotonic()
    usos: list[tuple[int, int] | None] = []
    try:
        resp = await provider.complete(
            messages=msgs, model=modelo, temperature=temperatura, max_tokens=max_tokens, **extra
        )
        usos.append(_uso(resp))
        conteudo = resp.get_content() or ""
        retentou = False
        maior = min(max(max_tokens * 2, aj.retentativa_min_tokens), aj.retentativa_max_tokens)
        if not conteudo.strip() and maior > max_tokens:
            retentou = True
            resp = await provider.complete(
                messages=msgs, model=modelo, temperature=temperatura, max_tokens=maior, **extra
            )
            usos.append(_uso(resp))
            conteudo = resp.get_content() or ""
    except ErroDoProxy:
        raise
    except Exception as exc:  # noqa: BLE001 — o erro do provedor volta para o SDK, não derruba o neo-core
        diario.trace(f"`{apelido}` ({modelo}) falhou: {str(exc)[:200]}")
        raise ErroDoProxy(502, f"o provedor falhou: {str(exc)[:300]}") from exc

    estimado = any(u is None for u in usos)
    if estimado:
        # Provedor que não informa uso: estimativa de ~4 caracteres por token.
        entrada = sum(len(m.content) for m in msgs) // 4 * len(usos)
        saida = len(conteudo) // 4
    else:
        entrada = sum(u[0] for u in usos if u)
        saida = sum(u[1] for u in usos if u)
    fim = resp.finish_reason() or "stop"
    diario.registrar_llm({
        "apelido": apelido,
        "modelo": modelo,
        "entrada": entrada,
        "saida": saida,
        "estimado": estimado,
        "retentou_vazio": retentou,
        "fim": fim,
        "vazio": not conteudo.strip(),
        "segundos": round(time.monotonic() - t0, 2),
    })
    if not conteudo.strip():
        # Vazio entregue com 200 vira texto em branco no relatório, e ninguém
        # percebe (falha disfarçada de sucesso). Como erro, o SDK sabe que falhou.
        diario.trace(f"`{apelido}` ({modelo}) voltou sem texto mesmo depois da retentativa (fim={fim})")
        raise ErroDoProxy(502, f"o modelo voltou sem texto (fim={fim}), mesmo com a retentativa")
    return {
        "id": f"chatcmpl-neo-{uuid.uuid4().hex[:16]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": apelido,
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": conteudo},
            "finish_reason": "length" if fim == "length" else "stop",
        }],
        "usage": {"prompt_tokens": entrada, "completion_tokens": saida, "total_tokens": entrada + saida},
    }
