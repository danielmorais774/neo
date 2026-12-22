"""Backends de busca web — SearXNG (self-host) primário, ddgs (DuckDuckGo) fallback.

Cada backend implementa o protocolo :class:`SearchBackend`. A cadeia (ordem,
degradação, cache) fica no :class:`~modules.web_search.executor.WebSearchExecutor`.
Ver docs/web-search-deep-research-plan.md §3.2.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Protocol

import httpx

logger = logging.getLogger(__name__)

VALID_RECENCY = ("day", "week", "month", "any")
# 'science' cobre arxiv/scholar/semantic scholar/crossref/pubmed no SearXNG — é
# a matéria-prima do deep research acadêmico (docs/deep-research-v2-plan.md §6).
# 'images', 'videos' e 'music' (F9) trazem os campos de mídia (miniatura, duração,
# autor) só quando o motor os dá.
VALID_CATEGORY = ("news", "general", "science", "images", "videos", "music")


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str
    published_at: str | None = None
    source: str | None = None
    #: Mídia (F9): só preenchidos quando o motor dá.
    thumbnail: str | None = None
    duration: str | None = None
    author: str | None = None
    #: Arquivo direto (``img_src`` do SearXNG), distinto da página em ``url``.
    media_url: str | None = None
    #: Preenchido pelo executor depois da conferência (``audio/mpeg`` ou "não conferido").
    formato_conferido: str | None = None

    def to_dict(self) -> dict:
        d = {"title": self.title, "url": self.url, "snippet": self.snippet}
        if self.published_at:
            d["published_at"] = self.published_at
        if self.source:
            d["source"] = self.source
        for campo in ("thumbnail", "duration", "author", "media_url", "formato_conferido"):
            valor = getattr(self, campo)
            if valor:
                d[campo] = valor
        return d


def _duracao(valor) -> str | None:
    """``length`` do SearXNG: segundos (número) ou texto ``3:25``."""
    if valor in (None, ""):
        return None
    if isinstance(valor, (int, float)):
        total = int(valor)
        h, resto = divmod(total, 3600)
        m, s = divmod(resto, 60)
        return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
    return str(valor).strip() or None


class Resultados(list):
    """Lista de resultados que também diz quais motores do agregador ficaram fora."""

    def __init__(self, itens=(), fora: list[str] | None = None) -> None:
        super().__init__(itens)
        self.fora = fora or []


class SearchBackend(Protocol):
    name: str

    async def search(
        self, query: str, *, recency: str, category: str, n: int
    ) -> list[SearchResult]: ...


class BackendSemResultado(RuntimeError):
    """O backend respondeu, mas vazio porque as fontes DELE falharam: é falha.

    O SearXNG agrega motores e devolve HTTP 200 com ``results: []`` quando todos
    dão CAPTCHA ou estouram a cota (medido em 30/11: Google CSE, Brave,
    DuckDuckGo e Startpage fora). Tratado como "nada encontrado", o executor
    parava ali, guardava o vazio no cache e o cérebro ouvia "reformule a query"
    enquanto o ddgs respondia normalmente (fai_20261130_f89z). Lista vazia só
    significa "não existe" quando quem respondeu conseguiu procurar.
    """

    def __init__(self, backend: str, fontes_fora: list[str]) -> None:
        self.backend = backend
        self.fontes_fora = fontes_fora
        fora = ", ".join(fontes_fora) if fontes_fora else "sem detalhe"
        super().__init__(f"sem resultado com {len(fontes_fora)} motor(es) fora ({fora})")


def _motores_fora(data: dict) -> list[str]:
    """``unresponsive_engines`` do SearXNG (pares [motor, motivo]) em texto curto."""
    fora: list[str] = []
    for item in data.get("unresponsive_engines") or []:
        if isinstance(item, (list, tuple)) and item:
            nome = str(item[0])
            motivo = str(item[1]) if len(item) > 1 and item[1] else ""
            fora.append(f"{nome}: {motivo}" if motivo else nome)
        elif item:
            fora.append(str(item))
    return fora


def _idioma_busca() -> str:
    """``[web] idioma_busca`` do neo.toml."""
    try:
        from shared.ajustes import ajustes

        return ajustes().web.idioma_busca
    except Exception:  # noqa: BLE001 — ajuste ilegível: sem filtro de idioma
        return "all"


_CATEGORIAS_SEARXNG = ("news", "science", "images", "videos", "music")


class SearxngBackend:
    """SearXNG self-hosted (serviço ``searxng`` no compose, sem porta publicada).

    Gotcha: o settings.yml do SearXNG PRECISA de ``formats: [html, json]``,
    senão o ``format=json`` responde 403.
    """

    name = "searxng"

    def __init__(self, base_url: str, *, timeout: float = 8.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def search(
        self, query: str, *, recency: str = "any", category: str = "general", n: int = 5
    ) -> list[SearchResult]:
        params: dict = {
            "q": query,
            "format": "json",
            # `pt-BR` filtrava páginas em português no Google CSE (o único motor
            # que responde da VPS; Brave/DuckDuckGo/Startpage dão CAPTCHA): busca
            # em inglês voltava lixo ou nada (session-34d7f528). Ver [web] no neo.toml.
            "language": _idioma_busca(),
            "categories": category if category in _CATEGORIAS_SEARXNG else "general",
            "safesearch": 0,
        }
        if recency in ("day", "week", "month"):
            params["time_range"] = recency
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(f"{self.base_url}/search", params=params)
            resp.raise_for_status()
            data = resp.json()
        results: list[SearchResult] = []
        for item in data.get("results") or []:
            url = str(item.get("url") or "").strip()
            title = str(item.get("title") or "").strip()
            if not url or not title:
                continue
            results.append(
                SearchResult(
                    title=title,
                    url=url,
                    snippet=str(item.get("content") or "").strip(),
                    published_at=item.get("publishedDate") or None,
                    source=item.get("engine") or None,
                    **_midia_do_item(item, category),
                )
            )
            if len(results) >= n:
                break
        fora = _motores_fora(data)
        if not results and fora:
            raise BackendSemResultado(self.name, fora)
        if fora:
            logger.info(
                "[web_search] searxng respondeu %d resultado(s) com %d motor(es) fora: %s",
                len(results), len(fora), "; ".join(fora),
            )
        return Resultados(results, fora)


def _midia_do_item(item: dict, category: str) -> dict:
    """Campos de mídia do resultado do SearXNG; vazio fora das categorias de mídia."""
    if category not in ("images", "videos", "music"):
        return {}
    arquivo = str(item.get("img_src") or item.get("audio_src") or "").strip()
    return {
        "thumbnail": str(item.get("thumbnail_src") or item.get("thumbnail") or "").strip() or None,
        "duration": _duracao(item.get("length")),
        "author": str(item.get("author") or "").strip() or None,
        "media_url": arquivo if arquivo.startswith(("http://", "https://")) else None,
    }


#: ``qft`` do Bing News por recência (interval 7 = 24 h, 8 = semana, 9 = mês).
_BING_INTERVALO = {"day": 'interval="7"', "week": 'interval="8"', "month": 'interval="9"'}


def _url_real_do_bing(link: str) -> str:
    """O RSS aponta para ``bing.com/news/apiclick.aspx?...&url=<matéria>``."""
    from urllib.parse import parse_qs, urlparse

    parsed = urlparse(link)
    if (parsed.hostname or "").endswith("bing.com"):
        real = parse_qs(parsed.query).get("url", [""])[0]
        if real.startswith(("http://", "https://")):
            return real
    return link


def _data_iso(rfc822: str | None) -> str | None:
    if not rfc822:
        return None
    try:
        from email.utils import parsedate_to_datetime

        return parsedate_to_datetime(rfc822).isoformat()
    except (TypeError, ValueError):
        return None


class BingNoticiasBackend:
    """Notícias pelo RSS do Bing News. Só atende a categoria ``news``.

    Medido da VPS em 01/12: 6/6 consultas com 12 itens datados em ~0,3 s, e o
    link real da matéria vem no parâmetro ``url``. No mesmo momento o SearXNG
    ``news`` acertava 1 de 4 (o "bing news" dele lê HTML e dava erro de leitura;
    reuters dava erro HTTP) e o ddgs voltava vazio em "economia brasileira" e
    "previsão do tempo chuva". RSS é contrato estável; HTML de página de busca não.
    """

    name = "bing_noticias"
    categorias = ("news",)

    def __init__(self, *, timeout: float = 8.0) -> None:
        self.timeout = timeout

    async def search(
        self, query: str, *, recency: str = "any", category: str = "news", n: int = 5
    ) -> list[SearchResult]:
        import xml.etree.ElementTree as ET
        from urllib.parse import urlparse

        from modules.web_search.fetch import _BROWSER_HEADERS

        params = {"q": query, "format": "rss", "setlang": "pt-br", "cc": "BR"}
        if recency in _BING_INTERVALO:
            params["qft"] = _BING_INTERVALO[recency]
        async with httpx.AsyncClient(
            timeout=self.timeout, headers=_BROWSER_HEADERS, follow_redirects=True
        ) as client:
            resp = await client.get("https://www.bing.com/news/search", params=params)
            resp.raise_for_status()
        # Página de desafio no lugar do RSS não é XML: a exceção vira falha do
        # backend (fim da fila + próximo), nunca "nenhuma notícia".
        raiz = ET.fromstring(resp.content)
        results: list[SearchResult] = []
        for item in raiz.iter("item"):
            url = _url_real_do_bing((item.findtext("link") or "").strip())
            title = (item.findtext("title") or "").strip()
            if not url or not title:
                continue
            results.append(
                SearchResult(
                    title=title,
                    url=url,
                    snippet=(item.findtext("description") or "").strip(),
                    published_at=_data_iso(item.findtext("pubDate")),
                    source=(item.findtext("{*}Source") or urlparse(url).hostname or None),
                )
            )
            if len(results) >= n:
                break
        return results


def _motores_ddgs() -> tuple[str, str]:
    """``backend`` do ddgs (texto, notícias), do ``[web]``; ``auto`` se ilegível."""
    try:
        from shared.ajustes import ajustes

        w = ajustes().web
        return ",".join(w.ddgs_motores) or "auto", ",".join(w.ddgs_motores_noticias) or "auto"
    except Exception:  # noqa: BLE001
        return "auto", "auto"


def _ddgs_nao_achou(exc: Exception) -> bool:
    """A ``DDGSException`` que a lib levanta quando procurou e não achou nada.

    O ddgs 9.x levanta ``DDGSException(err or "No results found.")``: com erro de
    algum motor dele, a mensagem é o erro (falha de verdade); sem erro nenhum, é
    "No results found." — busca feita, vazio genuíno. Sem esta distinção o vazio
    genuíno degradava o ddgs por minutos e a busca seguinte não tinha a quem
    recorrer.
    """
    return type(exc).__name__ == "DDGSException" and str(exc).strip().rstrip(".").lower() == "no results found"


class DdgsBackend:
    """Fallback DuckDuckGo via lib ``ddgs`` (sem chave). Lib síncrona → to_thread.

    Não tem categoria científica: ``science`` cai no ``text()`` normal (busca web
    genérica) em vez de inventar operadores de query que o DDG trata mal.
    """

    name = "ddgs"
    #: Sem música: o DuckDuckGo não tem essa categoria.
    categorias = ("general", "news", "science", "images", "videos")

    def __init__(self, *, timeout: float = 10.0) -> None:
        self.timeout = timeout

    async def search(
        self, query: str, *, recency: str = "any", category: str = "general", n: int = 5
    ) -> list[SearchResult]:
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self._search_sync, query, recency, category, n),
                timeout=self.timeout,
            )
        except Exception as exc:  # noqa: BLE001 — só o vazio genuíno vira lista vazia
            if _ddgs_nao_achou(exc):
                return []
            raise

    def _search_sync(
        self, query: str, recency: str, category: str, n: int
    ) -> list[SearchResult]:
        from ddgs import DDGS

        timelimit = {"day": "d", "week": "w", "month": "m"}.get(recency)
        motores, motores_noticias = _motores_ddgs()
        results: list[SearchResult] = []
        with DDGS() as ddgs:
            if category == "news":
                raw = ddgs.news(
                    query, region="br-pt", timelimit=timelimit, max_results=n, backend=motores_noticias
                )
                for item in raw or []:
                    url = str(item.get("url") or "").strip()
                    title = str(item.get("title") or "").strip()
                    if not url or not title:
                        continue
                    results.append(
                        SearchResult(
                            title=title,
                            url=url,
                            snippet=str(item.get("body") or "").strip(),
                            published_at=item.get("date") or None,
                            source=item.get("source") or None,
                        )
                    )
            elif category == "images":
                raw = ddgs.images(query, region="br-pt", timelimit=timelimit, max_results=n)
                for item in raw or []:
                    pagina = str(item.get("url") or "").strip()
                    arquivo = str(item.get("image") or "").strip()
                    title = str(item.get("title") or "").strip()
                    if not (pagina or arquivo) or not title:
                        continue
                    results.append(
                        SearchResult(
                            title=title,
                            url=pagina or arquivo,
                            snippet="",
                            source=item.get("source") or None,
                            thumbnail=str(item.get("thumbnail") or "").strip() or None,
                            media_url=arquivo or None,
                        )
                    )
            elif category == "videos":
                raw = ddgs.videos(query, region="br-pt", timelimit=timelimit, max_results=n)
                for item in raw or []:
                    url = str(item.get("content") or "").strip()
                    title = str(item.get("title") or "").strip()
                    if not url or not title:
                        continue
                    imagens = item.get("images") or {}
                    results.append(
                        SearchResult(
                            title=title,
                            url=url,
                            snippet=str(item.get("description") or "").strip(),
                            published_at=item.get("published") or None,
                            source=item.get("provider") or None,
                            thumbnail=(imagens.get("medium") or imagens.get("large") or None)
                            if isinstance(imagens, dict) else None,
                            duration=_duracao(item.get("duration")),
                            author=item.get("uploader") or None,
                        )
                    )
            else:
                raw = ddgs.text(query, region="br-pt", timelimit=timelimit, max_results=n, backend=motores)
                for item in raw or []:
                    url = str(item.get("href") or item.get("url") or "").strip()
                    title = str(item.get("title") or "").strip()
                    if not url or not title:
                        continue
                    results.append(
                        SearchResult(
                            title=title,
                            url=url,
                            snippet=str(item.get("body") or "").strip(),
                        )
                    )
        return results[:n]
