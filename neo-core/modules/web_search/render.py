"""Via ``render``: a página depois do JavaScript, pelo Chromium do ``neo-browser-agent``.

docs/leitura-de-pagina-render-plan.md (G1). Sem LLM e sem sessão: o serviço devolve o
DOM e este módulo extrai o texto visível (``fetch.page_from_dom``), no formato de
sempre do ``web_fetch``. A checagem de host privado roda AQUI, antes de pedir o render
(o serviço checa de novo).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from urllib.parse import urlparse

import httpx

from modules.web_search.fetch import FetchedPage, FetchError, _host_is_private, page_from_dom

logger = logging.getLogger(__name__)

_semaforo: asyncio.Semaphore | None = None
_semaforo_n = 0


def _aj() -> Any:
    from shared.ajustes import ajustes

    return ajustes().web.render


def _sem(n: int) -> asyncio.Semaphore:
    global _semaforo, _semaforo_n
    if _semaforo is None or _semaforo_n != n:
        _semaforo, _semaforo_n = asyncio.Semaphore(n), n
    return _semaforo


def _base_url() -> str:
    from shared.config import get_settings

    return get_settings().browser_agent_url.rstrip("/")


async def fetch_rendered(url: str, *, max_chars: int, aj: Any = None) -> FetchedPage | FetchError:
    """A página renderizada, ou o erro classificado como o ``fetch_readable`` classifica."""
    aj = aj or _aj()
    if not aj.ligado:
        return FetchError("fetch_failed", "A leitura renderizada está desligada ([web.render] ligado).")
    p = urlparse((url or "").strip())
    if p.scheme not in ("http", "https") or not p.hostname:
        return FetchError("fetch_failed", "URL sem http(s) ou sem host.")
    if await _host_is_private(p.hostname):
        return FetchError(
            "blocked_private",
            f"Host '{p.hostname}' resolve para IP privado/local — acesso bloqueado (SSRF guard).",
        )
    corpo = {
        "url": url, "wait_ms": aj.espera_ms, "timeout_s": aj.timeout_s,
        "max_bytes": aj.max_html_bytes, "lang": aj.idioma,
    }
    async with _sem(aj.max_simultaneos):
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(aj.timeout_s + 10, connect=5)) as c:
                r = await c.post(f"{_base_url()}/render", json=corpo)
        except httpx.ConnectError as e:
            return FetchError("fetch_failed", f"O serviço de render (neo-browser-agent) está fora do ar: {e}")
        except httpx.TimeoutException as e:
            return FetchError("transient", f"O render passou do prazo: {e}")
        except httpx.HTTPError as e:
            return FetchError("fetch_failed", f"Falha ao pedir o render: {e}")
    if r.status_code != 200:
        try:
            det = r.json().get("detail") or {}
        except ValueError:
            det = {}
        codigo = det.get("error") if isinstance(det, dict) else None
        msg = det.get("message") if isinstance(det, dict) else str(det)
        erro = {"timeout": "transient", "blocked_private": "blocked_private"}.get(codigo or "", "fetch_failed")
        return FetchError(erro, f"Render HTTP {r.status_code}: {(msg or r.text)[:200]}")
    try:
        dados = r.json()
    except ValueError:
        return FetchError("fetch_failed", "O serviço de render devolveu algo que não é JSON.")
    html = str(dados.get("html") or "")
    logger.info(
        "[web_fetch] render %s: %s bytes em %s ms", p.hostname, dados.get("bytes"), dados.get("elapsed_ms"),
    )
    return await page_from_dom(html, url, max_chars=max_chars)
