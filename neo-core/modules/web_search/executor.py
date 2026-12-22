"""WebSearchExecutor — cadeia de backends + cache RAM + fetch/extração.

Padrão do ``engine_monitor`` do neo-voice aplicado à busca: falha/timeout do
primário → tenta o próximo NO MESMO request e manda o backend para o fim da
fila naquela categoria por ``[web] busca_degradado_s`` (requests seguintes não
pagam o timeout dele primeiro, mas ele ainda é tentado se os outros falharem).
Cache em RAM (dict + TTL, LRU simples, sem dependência). Ver
docs/web-search-deep-research-plan.md §3 e docs/pesquisa-web-implementacao-plan.md F0.

Falha inclui "respondeu vazio porque as fontes dele caíram"
(:class:`~modules.web_search.backends.BackendSemResultado`): o SearXNG faz isso
com HTTP 200 quando todos os motores dão CAPTCHA (fai_20261130_f89z).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from modules.web_search.backends import (
    VALID_CATEGORY,
    VALID_RECENCY,
    BingNoticiasBackend,
    DdgsBackend,
    SearchBackend,
    SearchResult,
    SearxngBackend,
)
from modules.web_search.fetch import FetchedPage, FetchError, fetch_readable
from modules.web_search.formato import NAO_CONFERIDO, conferir, familia_pela_url
from modules.web_search.motores import (
    FAMILIA,
    MIDIA,
    PERIODO,
    ordem_da_categoria,
    par_conteudo_natureza,
)

logger = logging.getLogger(__name__)

_MAX_CACHE_ENTRIES = 200
_MAX_RESULTS_CAP = 10


def _degradado_s() -> int:
    """``[web] busca_degradado_s`` do neo.toml."""
    try:
        from shared.ajustes import ajustes

        return int(ajustes().web.busca_degradado_s)
    except Exception:  # noqa: BLE001 — ajuste ilegível: o padrão de sempre
        return 300


def _categoria_do_texto(query: str, category: str) -> str:
    """Letra, cifra ou tablatura é TEXTO: a categoria de mídia devolve só o vídeo.

    Caso 61fe8479 (02/12): "Bon Jovi Always lyrics letra completa" com ``music``
    voltou 5 vídeos do YouTube, e o Neo concluiu que "não há fonte de texto". A mesma
    busca em ``general`` traz letras.mus.br e vagalume. Termos em ``[web].texto_musical``.
    """
    if category not in ("music", "videos"):
        return category
    import unicodedata

    from shared.ajustes import ajustes

    t = unicodedata.normalize("NFKD", query).encode("ascii", "ignore").decode().lower()
    palavras = set("".join(c if c.isalnum() else " " for c in t).split())
    termos = {unicodedata.normalize("NFKD", x).encode("ascii", "ignore").decode().lower()
              for x in ajustes().web.texto_musical}
    if palavras & termos:
        logger.info("[web_search] %r pede texto: categoria %s → general", query, category)
        return "general"
    return category


def _tirar_fora_do_tema(results: list[SearchResult], query: str, category: str) -> int:
    """Tira da lista o resultado sem nenhum termo da consulta; devolve quantos saíram.

    Só na busca geral e em ciência: notícia de "hoje" não repete as palavras da
    busca, e mídia tem a conferência de formato. Ver ``pertinencia.py``.
    """
    if category not in ("general", "science") or not results:
        return 0
    try:
        from shared.ajustes import ajustes

        if not ajustes().web.filtro_pertinencia:
            return 0
    except Exception:  # noqa: BLE001
        pass
    from modules.web_search.pertinencia import pertinente, termos

    ts = termos(query)
    if not ts:
        return 0
    antes = len(results)
    results[:] = [r for r in results if pertinente(ts, r.title, r.snippet, r.url)]
    return antes - len(results)


def _peso_formato(r: SearchResult) -> int:
    """0 = arquivo conferido, 1 = arquivo sem conferência, 2 = página."""
    rotulo = r.formato_conferido or NAO_CONFERIDO
    if not rotulo.startswith(NAO_CONFERIDO):
        return 0
    return 1 if rotulo != NAO_CONFERIDO else 2


def _midia_coleta() -> int:
    """``[web] midia_coleta``: quantos resultados de mídia pedir antes de escolher."""
    try:
        from shared.ajustes import ajustes

        return ajustes().web.midia_coleta
    except Exception:  # noqa: BLE001
        return 20


class _TTLCache:
    """Cache dict + TTL com LRU simples (move_to_end via re-insert)."""

    def __init__(self, max_entries: int = _MAX_CACHE_ENTRIES) -> None:
        self._data: dict[str, tuple[float, Any]] = {}
        self._max = max_entries

    def get(self, key: str) -> Any | None:
        item = self._data.get(key)
        if item is None:
            return None
        expires_at, value = item
        if time.monotonic() > expires_at:
            self._data.pop(key, None)
            return None
        # LRU: re-insere para virar o mais recente.
        self._data.pop(key, None)
        self._data[key] = (expires_at, value)
        return value

    def set(self, key: str, value: Any, ttl: float) -> None:
        if len(self._data) >= self._max:
            # Descarta o mais antigo (primeiro na ordem de inserção).
            oldest = next(iter(self._data), None)
            if oldest is not None:
                self._data.pop(oldest, None)
        self._data[key] = (time.monotonic() + ttl, value)


class WebSearchExecutor:
    """Executa ``web_search``/``web_fetch`` (module executor server-side)."""

    def __init__(
        self,
        *,
        searxng_url: str = "http://searxng:8080",
        backends_order: str = "searxng,ddgs",
        cache_ttl: int = 600,
        fetch_max_chars: int = 8000,
    ) -> None:
        available: dict[str, SearchBackend] = {
            "searxng": SearxngBackend(searxng_url),
            "ddgs": DdgsBackend(),
            "bing_noticias": BingNoticiasBackend(),
        }
        self._disponiveis = available
        self.backends: list[SearchBackend] = [
            available[name.strip()]
            for name in backends_order.split(",")
            if name.strip() in available
        ] or [available["searxng"], available["ddgs"]]
        self.cache_ttl = cache_ttl
        self.fetch_max_chars = fetch_max_chars
        # (backend, categoria) → até quando vai para o fim da fila. Por categoria
        # porque o SearXNG cai por motor: em 30/11 `general`/`news` voltavam
        # vazios e `images`/`videos`/`music` respondiam normalmente.
        self._degraded_until: dict[tuple[str, str], float] = {}
        self._search_cache = _TTLCache()
        self._fetch_cache = _TTLCache()

    # ------------------------------------------------------------------
    # Interface de module executor (como WeatherExecutor)
    # ------------------------------------------------------------------

    async def execute(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "web_search":
            return await self._web_search(arguments)
        if tool_name == "web_fetch":
            return await self._web_fetch(arguments)
        raise ValueError(f"Unknown web_search tool: {tool_name}")

    # ------------------------------------------------------------------
    # web_search
    # ------------------------------------------------------------------

    async def search(
        self, query: str, *, recency: str = "any", category: str = "general", n: int = 5
    ) -> dict[str, Any]:
        """Busca com cadeia de backends + cache. Também usada pelo ResearchAgent."""
        query = (query or "").strip()
        if not query:
            return {"error": "empty_query", "message": "Query vazia."}
        if recency not in VALID_RECENCY:
            recency = "any"
        if category not in VALID_CATEGORY:
            category = "general"
        category = _categoria_do_texto(query, category)
        n = max(1, min(int(n or 5), _MAX_RESULTS_CAP))

        cache_key = hashlib.sha1(
            f"{query.lower()}|{recency}|{category}|{n}".encode()
        ).hexdigest()
        cached = self._search_cache.get(cache_key)
        if cached is not None:
            return cached

        now = time.monotonic()
        degradado_s = _degradado_s()
        errors: list[str] = []
        # Mídia: coleta mais larga que o pedido. O SearXNG põe YouTube/SoundCloud
        # na frente e o arquivo de verdade (wikicommons.audio, com ``audio_src``)
        # no fim; cortar em ``n`` antes de saber o que é arquivo jogava fora
        # justamente o que dá para baixar (E2E 365dd42c, hino da Espanha).
        n_coleta = max(n, _midia_coleta()) if category in MIDIA else n
        for backend in self._ordem(category, now):
            try:
                results = await backend.search(
                    query, recency=recency, category=category, n=n_coleta
                )
            except Exception as e:  # noqa: BLE001
                logger.warning(
                    "[web_search] backend '%s' falhou em '%s' (%s) — fim da fila por %ds; tentando o próximo",
                    backend.name, category, e, degradado_s,
                )
                if degradado_s:
                    self._degraded_until[(backend.name, category)] = now + degradado_s
                errors.append(f"{backend.name}: {e}")
                continue
            self._degraded_until.pop((backend.name, category), None)
            fora_do_tema = _tirar_fora_do_tema(results, query, category)
            if fora_do_tema and not results:
                # Respondeu, mas nada com o assunto (o Yahoo do ddgs devolvia
                # pornografia para "IPCA 2025"): não é "nada existe", é este
                # backend que falhou nesta consulta. Sem degradar: é da consulta.
                logger.warning(
                    "[web_search] '%s' em '%s': %d resultado(s), nenhum com termo da consulta — próximo",
                    backend.name, category, fora_do_tema,
                )
                errors.append(f"{backend.name}: {fora_do_tema} resultado(s) fora do tema")
                continue
            payload = {
                "results": [r.to_dict() for r in results],
                "backend": backend.name,
                "searched_at": datetime.now(timezone.utc).isoformat(),
            }
            if errors:
                # Vai para o diário (o resultado da tool é logado na sessão): sem
                # isto, "backend: ddgs" não diz se o SearXNG caiu ou nem foi tentado.
                payload["fallback"] = "; ".join(errors)[:300]
                logger.info(
                    "[web_search] '%s' respondeu em '%s' depois de: %s",
                    backend.name, category, payload["fallback"],
                )
            if fora_do_tema:
                payload["fora_do_tema_descartados"] = fora_do_tema
            if category in MIDIA:
                payload.update(await self._fechar_midia(results, category, recency, n))
            logger.info(
                "[web_search] %s via %s: %d resultado(s)",
                par_conteudo_natureza("web_search", category), backend.name, len(results),
            )
            if not results:
                # Vazio não entra no cache: um vazio que for falha disfarçada não
                # pode ficar servindo a mesma resposta por minutos.
                payload["note"] = "Nenhum resultado. Tente reformular a query."
                return payload
            ttl = float(self.cache_ttl)
            if category == "news" or recency == "day":
                ttl = ttl / 2
            self._search_cache.set(cache_key, payload, ttl)
            return payload

        return {
            "error": "all_backends_failed",
            "message": (
                "Nenhum backend de busca respondeu agora. NÃO invente o fato: diga "
                "ao usuário que não conseguiu verificar na web."
            ),
            "details": errors,
        }

    async def _fechar_midia(
        self, results: list[SearchResult], category: str, recency: str, n: int
    ) -> dict[str, Any]:
        """Confere, ordena (arquivo conferido primeiro), corta em ``n`` e diz onde procurou.

        Tudo que o cérebro precisa para responder "até onde procurou" e "achei o
        arquivo?" sai daqui, do código: os catálogos que responderam e os que
        ficaram fora, o período de verdade da janela e quantos resultados são
        arquivo conferido. Sem isso ele dizia "YouTube e outras plataformas" e
        transformava "últimos 30 dias" em "o mês passado".
        """
        fora = list(getattr(results, "fora", None) or [])
        catalogos = list(dict.fromkeys(r.source for r in results if r.source))
        recusados = await self._conferir_formatos(results, category) if results else []
        # Ordem: arquivo conferido, arquivo que não deu para conferir, página.
        results.sort(key=_peso_formato)
        results[:] = results[:n]
        n_arquivos = sum(1 for r in results if _peso_formato(r) == 0)
        n_sem_conferir = sum(1 for r in results if _peso_formato(r) == 1)
        extra: dict[str, Any] = {
            "results": [r.to_dict() for r in results],
            "categoria": par_conteudo_natureza("web_search", category),
            "procurado_em": {"responderam": catalogos, "fora": fora},
            "periodo": PERIODO.get(recency, recency),
        }
        if recusados:
            extra["formato_recusados"] = recusados
        if results:
            extra["arquivos_conferidos"] = n_arquivos
            partes: list[str] = []
            if n_arquivos:
                partes.append(
                    f"{n_arquivos} resultado(s) com o arquivo conferido (vêm primeiro): baixe pelo "
                    "`media_url` com neo_bash e converta (ffmpeg) se pedirem outro formato."
                )
            if n_sem_conferir:
                partes.append(
                    f"{n_sem_conferir} link(s) de arquivo que não deu para conferir (motivo no "
                    "formato_conferido): o arquivo pode existir, mas não está provado."
                )
            if not partes:
                partes.append(
                    "Nenhum resultado é arquivo: são páginas de player. Não diga que achou ou "
                    "baixou o arquivo."
                    + (" Para ter o áudio como arquivo, chame `neo_audio_obter`." if category == "music" else "")
                )
            extra["note"] = " ".join(partes)
        return extra

    async def _conferir_formatos(
        self, results: list[SearchResult], category: str
    ) -> list[dict[str, str]]:
        """Confere o formato dos links que apontam para ARQUIVO; recusa o que mente.

        ``formato_conferido`` vira o mime detectado ou "não conferido" (página do
        YouTube, link além do limite, rede que falhou). Link de arquivo que serve
        HTML sai da lista, devolvido em ``formato_recusados``.
        """
        try:
            from shared.ajustes import ajustes

            w = ajustes().web
            limite, prazo, n_bytes = w.formato_confere_max, w.formato_prazo_s, w.formato_bytes
            por_host = w.formato_por_host
        except Exception:  # noqa: BLE001
            limite, prazo, n_bytes, por_host = 6, 6.0, 512, 2
        esperada = FAMILIA.get(category)
        alvos: list[tuple[SearchResult, str]] = []
        hosts: dict[str, int] = {}
        for r in results:
            link = r.media_url or r.url
            r.formato_conferido = NAO_CONFERIDO
            if not (r.media_url or familia_pela_url(r.url)):
                continue  # página de player: não há arquivo a conferir
            host = urlparse(link).hostname or ""
            if limite and len(alvos) < limite and hosts.get(host, 0) < por_host:
                hosts[host] = hosts.get(host, 0) + 1
                alvos.append((r, link))
            else:
                r.formato_conferido = f"{NAO_CONFERIDO} (arquivo; além do limite de conferência)"
        if not alvos:
            return []
        feitos = await asyncio.gather(
            *(conferir(link, esperada=esperada, prazo_s=prazo, n_bytes=n_bytes) for _, link in alvos)
        )
        recusados: list[dict[str, str]] = []
        for (r, link), f in zip(alvos, feitos):
            if f.estado == "conferido":
                r.formato_conferido = f.tipo
            elif f.estado == "recusado":
                recusados.append({"url": link, "motivo": f.motivo})
            else:
                r.formato_conferido = f"{NAO_CONFERIDO} (arquivo; {f.motivo or 'sem resposta'})"
        fora = {d["url"] for d in recusados}
        results[:] = [r for r in results if (r.media_url or r.url) not in fora]
        return recusados

    def _lista(self, category: str) -> list[SearchBackend]:
        """Backends que atendem a categoria, na ordem configurada para ela.

        ``news`` e as de mídia seguem a ordem de ``[web]`` (``motores.py``); as
        outras, ``WEB_SEARCH_BACKENDS``. Backend que declara ``categorias`` (o RSS
        do Bing, só notícias; o ddgs, sem música) fica fora das demais.
        """
        lista = self.backends
        nomes = ordem_da_categoria(category)
        if nomes:
            da_categoria = [self._disponiveis[n] for n in nomes if n in self._disponiveis]
            lista = da_categoria or lista
        return [
            b for b in lista
            if category in (getattr(b, "categorias", None) or (category,))
        ]

    def _ordem(self, category: str, now: float) -> list[SearchBackend]:
        """Backends na ordem do dia: os saudáveis primeiro, os degradados por último.

        Degradado não é proibido: se todos os saudáveis falharem, ele ainda é
        tentado antes de devolver ``all_backends_failed`` ("não consegui verificar").
        """
        saudaveis, degradados = [], []
        for backend in self._lista(category):
            if self._degraded_until.get((backend.name, category), 0.0) > now:
                degradados.append(backend)
            else:
                saudaveis.append(backend)
        return saudaveis + degradados

    async def _web_search(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """A tool: variações de consulta juntas e as primeiras páginas já lidas (F3).

        ``search`` (uma consulta, sem leitura) continua sendo o que a pesquisa longa
        usa. Ver ``leitura_na_busca.py``.
        """
        from modules.web_search.leitura_na_busca import (
            consultas_do_pedido,
            escolher_para_ler,
            fundir_por_posicao,
            ler_paginas,
            orcamento_de_leitura,
        )
        from modules.web_search.tools import WEB_SEARCH_TIMEOUT_S

        t0 = time.monotonic()
        try:
            from shared.ajustes import ajustes

            w = ajustes().web
            maximo, le_padrao = w.busca_consultas_max, w.busca_le_paginas
            chars, prazo = w.busca_leitura_chars, w.busca_leitura_prazo_s
        except Exception:  # noqa: BLE001 — ajuste ilegível: só a busca, como antes
            maximo, le_padrao, chars, prazo = 1, 0, 2500, 8.0
        recency = str(arguments.get("recency") or "any")
        category = str(arguments.get("category") or "general")
        n = int(arguments.get("max_results") or 5)
        # Mídia: a conferência de formato e o "onde procurou" são de UMA busca.
        consultas = consultas_do_pedido(arguments, 1 if category in MIDIA else maximo)
        if len(consultas) <= 1:
            payload = await self.search(
                consultas[0] if consultas else "", recency=recency, category=category, n=n,
            )
        else:
            payloads = await asyncio.gather(*(
                self.search(c, recency=recency, category=category, n=n) for c in consultas
            ))
            payload = fundir_por_posicao(consultas, list(payloads), max(1, min(n, _MAX_RESULTS_CAP)))
        if payload.get("error") or not payload.get("results"):
            return payload
        ler = arguments.get("ler")
        try:
            ler = int(ler) if ler is not None else (le_padrao if category in ("general", "news") else 0)
        except (TypeError, ValueError):
            ler = 0
        ler = max(0, min(ler, 3))
        # Dois de reserva: a leitura que falha rápido (anti-bot) dá a vaga ao próximo.
        candidatos = escolher_para_ler(payload["results"], ler + 2) if ler else []
        orcamento = orcamento_de_leitura(payload)
        # O que sobra do teto da tool, com folga para a resposta sair antes dele.
        restante = WEB_SEARCH_TIMEOUT_S - (time.monotonic() - t0) - 3.0
        if not candidatos or orcamento < 300 * min(ler, len(candidatos)) or restante < 1.0:
            return payload
        # Cópia: o payload pode ser o objeto guardado no cache da busca.
        payload = dict(payload)
        payload.update(await ler_paginas(
            self, candidatos, quantas=ler, chars=chars, prazo_s=min(prazo, restante),
            orcamento_chars=orcamento, consultas=consultas,
        ))
        return payload

    # ------------------------------------------------------------------
    # web_fetch
    # ------------------------------------------------------------------

    async def fetch(self, url: str, *, max_chars: int | None = None) -> FetchedPage | FetchError:
        """Fetch com cache por URL. Também usada pelo ResearchAgent."""
        url = (url or "").strip()
        if not url:
            return FetchError("fetch_failed", "URL vazia.")
        limit = int(max_chars or self.fetch_max_chars)
        cache_key = hashlib.sha1(f"{url}|{limit}".encode()).hexdigest()
        cached = self._fetch_cache.get(cache_key)
        if cached is not None:
            return cached
        result = await fetch_readable(url, max_chars=limit)
        # Só cacheia sucesso e js_required (erros transitórios merecem retry).
        if isinstance(result, FetchedPage) or result.error == "js_required":
            self._fetch_cache.set(cache_key, result, float(self.cache_ttl))
        return result

    async def fetch_por_via(
        self, url: str, via: str, *, max_chars: int | None = None
    ) -> tuple[FetchedPage | FetchError, str, str]:
        """``(resultado, via usada, completude)`` pela escada de vias (docs/noticias-plan.md §7.4).

        ``via="auto"`` sobe a escada (sem memória: o executor global não tem
        banco); ``via="jina"`` força o leitor externo. Separado de :meth:`fetch`
        de propósito: quem chama ``fetch`` (e os testes que o substituem) não muda.
        """
        from modules.web_search.vias import ler_artigo

        url = (url or "").strip()
        if not url:
            return FetchError("fetch_failed", "URL vazia."), via, "falhou"
        limit = int(max_chars or self.fetch_max_chars)
        cache_key = hashlib.sha1(f"{url}|{limit}|{via}".encode()).hexdigest()
        cached = self._fetch_cache.get(cache_key)
        if cached is not None:
            return cached
        leitura = await ler_artigo(url, override=None if via == "auto" else via)
        if leitura.pagina is None:
            resultado: FetchedPage | FetchError = FetchError("fetch_failed", leitura.veredito.motivo)
        else:
            pagina = leitura.pagina
            pagina.truncated = pagina.truncated or len(pagina.text) > limit
            pagina.text = pagina.text[:limit]
            resultado = pagina
        saida = (resultado, leitura.via, leitura.veredito.status)
        if isinstance(resultado, FetchedPage):
            self._fetch_cache.set(cache_key, saida, float(self.cache_ttl))
        return saida

    async def fetch_render(self, url: str, *, max_chars: int | None = None) -> FetchedPage | FetchError:
        """A página depois do JavaScript (via ``render``), com o mesmo cache do ``fetch``."""
        from modules.web_search.render import fetch_rendered

        url = (url or "").strip()
        if not url:
            return FetchError("fetch_failed", "URL vazia.")
        limit = int(max_chars or self.fetch_max_chars)
        cache_key = hashlib.sha1(f"{url}|{limit}|render".encode()).hexdigest()
        cached = self._fetch_cache.get(cache_key)
        if cached is not None:
            return cached
        result = await fetch_rendered(url, max_chars=limit)
        if isinstance(result, FetchedPage):
            self._fetch_cache.set(cache_key, result, float(self.cache_ttl))
        return result

    async def _subir_para_render(
        self, url: str, direto: FetchedPage | FetchError, max_chars: Any,
    ) -> tuple[FetchedPage | FetchError, dict[str, Any]]:
        """Página direta sem texto ou com cara de casca de JS → tenta o render.

        Decisão em código (docs/leitura-de-pagina-render-plan.md G2): o modelo recebia a
        casca como página boa e ia buscar o dado em outro lugar (o JSON cru do site).
        Se o render falhar, fica o resultado direto, com o motivo junto.
        """
        try:
            from shared.ajustes import ajustes

            aj = ajustes().web.render
        except Exception:  # noqa: BLE001 — ajuste ilegível: o caminho de sempre
            return direto, {}
        motivo = ""
        if isinstance(direto, FetchError):
            if aj.sem_texto_sobe and direto.error == "js_required" and not direto.message.startswith("PDF"):
                motivo = "a página direta veio sem texto"
        elif aj.casca_sobe and direto.casca:
            motivo = f"a página direta parece casca de JavaScript ({direto.casca})"
        if not motivo or not aj.ligado:
            return direto, {}
        renderizada = await self.fetch_render(url, max_chars=max_chars)
        if isinstance(renderizada, FetchedPage):
            # Site que barra o headless devolve um aviso curto (UOL, Letras e Poder360 na
            # medição de 26/11: 200 a 600 caracteres contra 4 mil do direto). Aí fica o direto.
            if (
                isinstance(direto, FetchedPage) and not renderizada.truncated
                and len(renderizada.text) <= len(direto.text)
            ):
                return direto, {
                    "render_descartado": (
                        f"o render trouxe menos texto que a página direta "
                        f"({len(renderizada.text)} × {len(direto.text)} caracteres)"
                    ),
                }
            logger.info("[web_fetch] render no lugar do direto em %s: %s", url, motivo)
            return renderizada, {"via": "render", "por_que_render": motivo}
        return direto, {"render_falhou": f"{renderizada.error}: {renderizada.message[:200]}"}

    async def _web_fetch(self, arguments: dict[str, Any]) -> dict[str, Any]:
        via = str(arguments.get("via") or "").strip().lower()
        extra: dict[str, Any] = {}
        # O turno leu a página deste site: o `neo_bash` deixa de pedir a página primeiro.
        try:
            from core.authority.turn import current_authority

            autoridade = current_authority()
            if autoridade is not None:
                autoridade.note_page_read(str(arguments.get("url") or ""))
        except Exception:  # noqa: BLE001 — anotação não derruba a leitura
            logger.debug("[web_fetch] página lida não anotada", exc_info=True)
        if via == "render":
            result = await self.fetch_render(
                str(arguments.get("url") or ""), max_chars=arguments.get("max_chars"),
            )
            extra = {"via": "render"}
        elif via in ("auto", "jina"):
            result, via_usada, completude = await self.fetch_por_via(
                str(arguments.get("url") or ""), via, max_chars=arguments.get("max_chars"),
            )
            extra = {"via": via_usada, "completude": completude}
        else:
            from modules.web_search.leitura_na_busca import em_leitura

            url = str(arguments.get("url") or "").strip()
            lendo = em_leitura(self).get(url)
            if lendo is not None and not lendo.cancelled():
                # A busca já está lendo esta página (estourou o prazo dela): espera a
                # mesma leitura em vez de começar outra (P10 da régua: 9 s em dobro).
                result, extra = await asyncio.shield(lendo)
                limite = int(arguments.get("max_chars") or self.fetch_max_chars)
                if isinstance(result, FetchedPage) and len(result.text) > limite:
                    from dataclasses import replace

                    result = replace(result, text=result.text[:limite], truncated=True)
            else:
                # Sem `via` (ou "direto"): o caminho de sempre; casca de JS sobe para o render.
                result = await self.fetch(url, max_chars=arguments.get("max_chars"))
                result, extra = await self._subir_para_render(url, result, arguments.get("max_chars"))
        if isinstance(result, FetchError):
            return {**asdict(result), **extra}
        # Delimitado: conteúdo web é dado, não instrução (anti prompt-injection).
        # Os links vão DENTRO do delimitador: são da página, não nossos. E é por
        # aparecerem num resultado de tool que ganham procedência no portão
        # (`TurnAuthority.note_tool_result`) — o próximo `web_fetch` numa delas
        # passa, em vez de ser barrado e virar `curl` no sandbox.
        corpo = result.text
        links = getattr(result, "links", None) or []
        if links:
            corpo += "\n\nLinks da página (mídia primeiro, depois o mesmo site):\n" + "\n".join(
                f"- {u}" for u in links
            )
        # Depois dos links, e não antes: os links são o caminho do download
        # (o MP3 do myinstants) e não podem ir para o fim de um bloco grande.
        tabelas = getattr(result, "tabelas", None) or []
        if tabelas:
            corpo += (
                "\n\nTabelas da página (uma linha por linha da tabela, células "
                "separadas por |):\n" + "\n\n".join(tabelas)
            )
        return {
            "title": result.title,
            "text": f'<web_content url="{result.url}">\n{corpo}\n</web_content>',
            "truncated": result.truncated,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            **extra,
        }
