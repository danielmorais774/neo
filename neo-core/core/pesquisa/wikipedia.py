"""Busca na própria Wikipédia: a fonte de referência de um tema sem site oficial.

docs/pesquisa-web-implementacao-plan.md (F5, P2.c5). A busca comum (ddgs) não serve
para isto: "Revolução Industrial wikipedia" trouxe ``Indústria`` e a versão em inglês,
"… Wikipédia, a enciclopédia livre" trouxe o kernel do Linux, e os nomes sem acento,
pornografia (medido na VPS, 01/12). A versão em inglês, quando vinha, era lida e
descartada pelo filtro BM25 do GPT Researcher, que mede contra subconsultas em
português (diário 7cb3a704). A API de busca da wiki responde em ~0,4 s e devolve o
artigo do assunto em primeiro ("Revolução Industrial", "Ludismo", "Memcached").

O IP da VPS divide a cota da Wikimedia com o motor ``wikipedia`` do próprio ddgs
(``action=opensearch`` a cada busca comum: 167 de 348 chamadas com 429 no log de
01/12). No E2E 054d0f32 as 8 chamadas desta busca voltaram vazias em 1 s: a 1ª levou
429 e o bloqueio de 60 s derrubou as outras. Por isso:
- a mesma consulta é respondida do cache (o artigo do TEMA é igual em todas as
  subconsultas: 1 chamada por pesquisa, não 1 por subconsulta);
- uma chamada por vez no processo;
- 429 espera um pouco e tenta de novo uma vez; o bloqueio vale só o Retry-After;
- a falha tem motivo (``Falhou``), que vai para o diário.

Devolve resultados no formato da busca do Neo (``url``, ``title``, ``snippet``), para
passarem pelo mesmo filtro de tema e pela mesma preferência que os outros.
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
import time
from urllib.parse import quote

import httpx

from core.composition.resolver import HttpWikimedia, user_agent

logger = logging.getLogger(__name__)

_TAG = re.compile(r"<[^>]+>")
#: (wiki, texto, n) → (instante, resultados). Só resposta boa entra.
_CACHE: dict[tuple[str, str, int], tuple[float, list[dict]]] = {}
_CACHE_S = 3600.0
_CACHE_MAX = 500
_FILA: asyncio.Semaphore | None = None
#: Espera antes de repetir um 429 sem Retry-After, e o teto de espera aceitável.
_ESPERA_429_S = 2.0
_ESPERA_MAX_S = 5.0


class Falhou(Exception):
    """A API não respondeu (diferente de "não achou")."""


def _api(wiki: str) -> str:
    return f"https://{wiki}.wikipedia.org/w/api.php"


def url_do_artigo(wiki: str, titulo: str) -> str:
    return f"https://{wiki}.wikipedia.org/wiki/{quote(titulo.replace(' ', '_'), safe='_()-,.')}"


def _fila() -> asyncio.Semaphore:
    global _FILA
    if _FILA is None:
        _FILA = asyncio.Semaphore(1)
    return _FILA


def _retry_after(resp: httpx.Response) -> float | None:
    try:
        return float(resp.headers["retry-after"])
    except (KeyError, ValueError):
        return None


async def buscar(texto: str, *, wiki: str = "pt", n: int = 3, timeout: float = 8.0) -> list[dict]:
    """Artigos da busca de texto da wiki, em ordem. Levanta ``Falhou`` (com o motivo)
    quando a API não respondeu."""
    texto = (texto or "").strip()
    if not texto:
        return []
    chave = (wiki, texto.casefold(), n)
    guardado = _CACHE.get(chave)
    if guardado and time.monotonic() - guardado[0] < _CACHE_S:
        return guardado[1]
    api = _api(wiki)
    host = httpx.URL(api).host
    async with _fila():
        guardado = _CACHE.get(chave)  # outra subconsulta pode ter buscado enquanto esperava
        if guardado and time.monotonic() - guardado[0] < _CACHE_S:
            return guardado[1]
        resp = None
        for tentativa in range(2):
            resta = HttpWikimedia.blocked.get(host, 0.0) - time.monotonic()
            if resta > 0:
                if resta > _ESPERA_MAX_S:
                    raise Falhou(f"Wikimedia pediu silêncio por mais {resta:.0f} s (429)")
                await asyncio.sleep(resta)
            try:
                async with httpx.AsyncClient(
                    headers={"User-Agent": user_agent(), "Accept": "application/json"}, timeout=timeout,
                    trust_env=False,
                ) as cliente:
                    resp = await cliente.get(api, params={
                        "action": "query", "list": "search", "srsearch": texto, "srlimit": n, "srnamespace": 0,
                        "srprop": "snippet", "format": "json",
                    })
            except httpx.TimeoutException as e:
                raise Falhou(f"tempo esgotado ({timeout:g} s)") from e
            except httpx.HTTPError as e:
                raise Falhou(f"{type(e).__name__}: {e}") from e
            if resp.status_code != 429:
                break
            pedido = _retry_after(resp)
            if pedido is not None:
                HttpWikimedia.blocked[host] = time.monotonic() + pedido
            if tentativa == 0 and (pedido or _ESPERA_429_S) <= _ESPERA_MAX_S:
                await asyncio.sleep(pedido or _ESPERA_429_S)
                continue
            raise Falhou(f"429 da Wikimedia (Retry-After: {pedido if pedido is not None else 'sem'})")
        if resp is None or resp.status_code != 200:
            raise Falhou(f"HTTP {getattr(resp, 'status_code', '?')}")
        try:
            achados = resp.json()["query"]["search"]
        except (ValueError, KeyError, TypeError) as e:
            raise Falhou(f"resposta inesperada: {resp.text[:120]}") from e
        saida = [
            {
                "url": url_do_artigo(wiki, a["title"]),
                "title": f"{a['title']} – Wikipédia",
                "snippet": html.unescape(_TAG.sub("", str(a.get("snippet") or ""))),
                "source": "wikipedia",
            }
            for a in achados if a.get("title")
        ]
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.clear()
        _CACHE[chave] = (time.monotonic(), saida)
        return saida
