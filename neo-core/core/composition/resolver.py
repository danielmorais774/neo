"""Nome → entidade do Wikidata e entidade → mídia, decididos em código.

docs/composicao-como-tool-do-cerebro-plan.md (F1) · medidas em docs/composicao-como-tool-do-cerebro-f0.md

O cérebro manda NOMES PRÓPRIOS. O servidor busca candidatos reais, escolhe pela
coerência de tipo da lista (o P31 que cobre mais itens, contando a superclasse
direta) e monta a cadeia de mídia presa ao QID. O QID gravado sempre é um
candidato que a própria busca devolveu: o modelo nunca escreve identidade.

Medido na F0: nome próprio + coerência com P279 acerta 40 de 41; o QID escrito de
memória pelo modelo, 3 de 10.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol
from urllib.parse import unquote, urlencode

import httpx

from shared.ajustes import Composicao

from .contract import Item, MediaRef, Source, entity_url
from .png import CompositionError

logger = logging.getLogger(__name__)

WIKIDATA_API = "https://www.wikidata.org/w/api.php"
SPARQL_URL = "https://query.wikidata.org/sparql"
WIKI_API = {"enwiki": "https://en.wikipedia.org/w/api.php", "ptwiki": "https://pt.wikipedia.org/w/api.php"}
WIKI_HOST = {"enwiki": "https://en.wikipedia.org/", "ptwiki": "https://pt.wikipedia.org/"}
#: ``coat`` é o brasão: P94 antes do logotipo. Em país e cidade o P154 é a marca do
#: governo ou da prefeitura ("Logótipo do Governo Portugal.svg"), e com ``logo`` ela
#: vinha primeiro para quem pediu o brasão (caso 89ff536d, 02/12).
MEDIA_PROPS: dict[str, tuple[str, ...]] = {
    "logo": ("P154", "P94"), "coat": ("P94", "P154"), "flag": ("P41",), "image": ("P18",),
}
FACT_PROPS = ("P31", "P154", "P94", "P41", "P18", "P17", "P30")
LANGS = ("pt", "en")
#: Só id de propriedade entra num caminho de SPARQL montado em texto.
_PROP = re.compile(r"^P\d+$")
_QID = re.compile(r"^Q\d+$")
#: Erros do MediaWiki que chegam com HTTP 200 e passam com espera (F0 §6: gravados
#: como resposta, viravam "busca sem resultado").
TRANSIENT = frozenset({
    "ratelimited", "maxlag", "readonly", "cirrussearch-too-busy-error", "internal_api_error_DBQueryError",
})
_RANKS = {
    "http://wikiba.se/ontology#PreferredRank": "preferred",
    "http://wikiba.se/ontology#NormalRank": "normal",
    "http://wikiba.se/ontology#DeprecatedRank": "deprecated",
}

State = Literal["resolvido", "ambiguo", "nao_encontrado"]


def user_agent(contact: str = "") -> str:
    """Formato da política de User-Agent da Wikimedia; o contato é do dono (D4)."""
    from modules.web_search.fetch import wikimedia_user_agent

    return wikimedia_user_agent(contact or None)


def commons_thumb(file: str, width: int) -> str:
    return "https://commons.wikimedia.org/w/thumb.php?" + urlencode({"f": file, "w": width})


def _qualifier(claim: tuple[str, ...], index: int) -> str:
    return claim[index].lstrip("+") if len(claim) > index and claim[index] else ""


def _file_key(name: str) -> str:
    return " ".join(name.replace("_", " ").split()).casefold()


def _uri_tail(value: str) -> str:
    # O SPARQL devolve a mídia como Special:FilePath JÁ codificada; codificar de
    # novo devolve HTML no lugar da imagem (F0 §6).
    return unquote(value.rsplit("/", 1)[-1])


def search_key(lang: str, name: str) -> str:
    return f"{lang}|{' '.join(name.split()).casefold()}"


@dataclass(frozen=True)
class Candidate:
    qid: str
    label: str = ""
    description: str = ""


@dataclass(frozen=True)
class Facts:
    qid: str
    labels: dict[str, str] = field(default_factory=dict)
    descriptions: dict[str, str] = field(default_factory=dict)
    #: prop → ((rank, valor, início, fim), ...). Valor é QID, nome de arquivo ou texto;
    #: início/fim são os qualificadores P580/P582 em ISO ("" quando não há).
    claims: dict[str, tuple[tuple[str, ...], ...]] = field(default_factory=dict)
    #: Superclasse direta (P279) de cada P31 não deprecado.
    supertypes: tuple[str, ...] = ()
    #: wiki → título do artigo.
    sitelinks: dict[str, str] = field(default_factory=dict)

    def values(self, prop: str, *, best: bool = False) -> list[str]:
        """Não deprecados. No tipo vale tudo: o 'preferred' do Python esconderia Q9143.

        ``best`` escolhe o valor vigente, porque mídia tem histórico: fica o rank mais
        alto (a bandeira medieval da França é 'normal'); entre esses, sai quem tem
        data de fim; e o início mais recente vem primeiro. Sem isso, a Petrobras —
        quatro logos 'normal', em ordem arbitrária no SPARQL — saía com o de 1958."""
        claims = [c for c in self.claims.get(prop, ()) if c[0] != "deprecated" and c[1]]
        if best:
            claims = [c for c in claims if c[0] == "preferred"] or claims
            claims = [c for c in claims if not _qualifier(c, 3)] or claims
            dated = sorted((c for c in claims if _qualifier(c, 2)), key=lambda c: _qualifier(c, 2), reverse=True)
            claims = dated + [c for c in claims if not _qualifier(c, 2)]
        return list(dict.fromkeys(c[1] for c in claims))

    def kinds(self) -> list[str]:
        return list(dict.fromkeys([*self.values("P31"), *self.supertypes]))

    def label(self) -> str:
        return next((self.labels[lang] for lang in LANGS if self.labels.get(lang)), self.qid)

    def description(self) -> str:
        return next((self.descriptions[lang] for lang in LANGS if self.descriptions.get(lang)), "")

    def to_json(self) -> dict[str, Any]:
        return {
            "labels": self.labels, "descriptions": self.descriptions,
            "claims": {prop: [list(claim) for claim in claims] for prop, claims in self.claims.items()},
            "supertypes": list(self.supertypes), "sitelinks": self.sitelinks,
        }

    @classmethod
    def from_json(cls, qid: str, data: dict[str, Any]) -> Facts:
        return cls(
            qid=qid, labels=dict(data.get("labels") or {}), descriptions=dict(data.get("descriptions") or {}),
            claims={
                prop: tuple(tuple(str(part or "") for part in claim) for claim in claims)
                for prop, claims in (data.get("claims") or {}).items()
            },
            supertypes=tuple(data.get("supertypes") or ()), sitelinks=dict(data.get("sitelinks") or {}),
        )


@dataclass(frozen=True)
class PageImage:
    """Imagem principal do artigo. ``any`` é a de qualquer licença (logos são não
    livres na enwiki); ``thumb`` é a miniatura de ``any``."""

    any: str | None = None
    free: str | None = None
    thumb: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {"any": self.any, "free": self.free, "thumb": self.thumb}


class WikimediaClient(Protocol):
    requests: int
    waits: int

    async def search(self, names: list[str], lang: str, limit: int) -> dict[str, list[Candidate]]: ...

    async def facts(self, qids: list[str]) -> dict[str, Facts]: ...

    async def page_images(self, wiki: str, titles: list[str], width: int) -> dict[str, PageImage]: ...

    async def page_links(self, wiki: str, title: str) -> list[str]: ...

    async def search_pages(self, wiki: str, text: str, limit: int) -> list[str]: ...

    async def links_to(
        self, qids: list[str], values: list[str], *, hop: bool = False,
    ) -> list[tuple[str, tuple[str, ...], str]]: ...

    async def members(
        self, qids: list[str], kinds: list[str], path: tuple[str, ...], values: list[str],
    ) -> dict[str, str]: ...


class ResolverCache(Protocol):
    async def get_many(self, kind: str, keys: list[str]) -> dict[str, Any]: ...

    async def put_many(self, kind: str, values: dict[str, Any]) -> None: ...


class MemoryCache:
    def __init__(self):
        self.data: dict[tuple[str, str], Any] = {}

    async def get_many(self, kind, keys):
        return {key: self.data[(kind, key)] for key in keys if (kind, key) in self.data}

    async def put_many(self, kind, values):
        self.data.update({(kind, key): value for key, value in values.items()})


class HttpWikimedia:
    """SPARQL primeiro (uma requisição por lista), API do MediaWiki de recurso."""

    #: host → instante (monotonic) até quando a origem pediu silêncio. Vale para o
    #: processo inteiro: insistir antes do Retry-After só prolonga o 429 (medido na F1,
    #: 30/11: depois de algumas centenas de consultas o IP da VPS levou 429 em série).
    blocked: dict[str, float] = {}

    def __init__(
        self, cfg: Composicao, *, contact: str = "", transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self.cfg = cfg
        self.client = httpx.AsyncClient(
            headers={"User-Agent": user_agent(contact), "Accept": "application/json"},
            timeout=httpx.Timeout(cfg.attempt_seconds), trust_env=False, transport=transport,
        )
        self.sleep = sleep
        self.requests = 0
        self.waits = 0
        self.fallbacks: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        await self.client.aclose()

    async def _get(
        self, url: str, params: dict[str, Any], *, timeout: float | None = None, post: bool = False,
    ) -> Any:
        last = "rate_limited"
        host = httpx.URL(url).host
        for attempt in range(self.cfg.wikimedia_tentativas):
            remaining = self.blocked.get(host, 0.0) - time.monotonic()
            if remaining > 0:
                if remaining > self.cfg.retry_after_max_s:
                    raise CompositionError("rate_limited", retry_after=round(remaining, 1))
                self.waits += 1
                await self.sleep(remaining)
            self.requests += 1
            try:
                if post:
                    response = await self.client.post(url, data=params, timeout=timeout or self.cfg.attempt_seconds)
                else:
                    response = await self.client.get(url, params=params, timeout=timeout or self.cfg.attempt_seconds)
            except httpx.TimeoutException as exc:
                raise CompositionError("wikimedia_timeout") from exc
            except httpx.HTTPError as exc:
                raise CompositionError("wikimedia_unavailable") from exc
            wait = None
            if response.status_code == 429 or response.status_code >= 500:
                last = "rate_limited" if response.status_code == 429 else "wikimedia_unavailable"
                if response.status_code == 429:
                    self._block(host, response)
                wait = self._retry_after(response, attempt)
            else:
                if response.status_code != 200:
                    raise CompositionError("wikimedia_unavailable")
                try:
                    body = response.json()
                except ValueError as exc:
                    raise CompositionError("wikimedia_invalid_response") from exc
                error = body.get("error") if isinstance(body, dict) else None
                if not error:
                    return body
                code = str(error.get("code") or "")
                if code not in TRANSIENT and "too-busy" not in code:
                    raise CompositionError("wikimedia_error")
                last = "rate_limited"
                wait = self._retry_after(response, attempt)
            self.waits += 1
            await self.sleep(wait)
        raise CompositionError(last)

    def _block(self, host: str, response: httpx.Response) -> None:
        header = response.headers.get("retry-after", "")
        if header.replace(".", "", 1).isdigit():
            self.blocked[host] = max(self.blocked.get(host, 0.0), time.monotonic() + float(header))

    def _retry_after(self, response: httpx.Response, attempt: int) -> float:
        header = response.headers.get("retry-after", "")
        wait = float(header) if header.replace(".", "", 1).isdigit() else float(2 ** attempt)
        if wait > self.cfg.retry_after_max_s:
            raise CompositionError("rate_limited", retry_after=wait)
        return wait

    async def _sparql(self, query: str) -> list[dict[str, Any]]:
        # POST: uma lista de 24 nomes passa do tamanho seguro de URL num GET.
        body = await self._get(
            SPARQL_URL, {"query": query, "format": "json"}, timeout=self.cfg.sparql_segundos, post=True,
        )
        try:
            return body["results"]["bindings"]
        except (KeyError, TypeError) as exc:
            raise CompositionError("wikimedia_invalid_response") from exc

    async def _hedged(self, stage: str, primary, fallback):
        """SPARQL primeiro; se ele falhar, ou não responder em ``sparql_recurso_s``, a
        API começa em paralelo e vale quem responder primeiro. Medido ao vivo na F1:
        esperar o prazo inteiro do SPARQL (12 s) antes do recurso, em duas etapas
        seguidas, estourava o prazo da lista."""
        first = asyncio.create_task(primary())
        tasks = [first]
        try:
            done, _ = await asyncio.wait({first}, timeout=self.cfg.sparql_recurso_s)
            if first in done:
                if first.exception() is None:
                    return first.result()
                self.fallbacks.append(f"{stage}:{getattr(first.exception(), 'code', 'erro')}")
                return await fallback()
            self.fallbacks.append(f"{stage}:lento")
            second = asyncio.create_task(fallback())
            tasks.append(second)
            pending = {first, second}
            while pending:
                done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    if task.exception() is None:
                        return task.result()
            raise second.exception()
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    # ── busca ───────────────────────────────────────────────────────────────
    async def search(self, names, lang, limit):
        names = list(dict.fromkeys(names))
        if not names:
            return {}
        return await self._hedged(
            "busca", lambda: self._search_sparql(names, lang, limit), lambda: self._search_api(names, lang, limit),
        )

    async def _search_sparql(self, names, lang, limit):
        blocks = [
            f"""{{ SERVICE wikibase:mwapi {{ bd:serviceParam wikibase:api "EntitySearch" ;
                wikibase:endpoint "www.wikidata.org" ; mwapi:search {json.dumps(name, ensure_ascii=False)} ;
                mwapi:language "{lang}" ; mwapi:limit "{int(limit)}" .
                ?i wikibase:apiOutputItem mwapi:item . ?ordem wikibase:apiOrdinal true . }} BIND({index} AS ?n) }}"""
            for index, name in enumerate(names)
        ]
        rows = await self._sparql(f"SELECT ?n ?ordem ?i WHERE {{ {' UNION '.join(blocks)} }}")
        found: dict[int, list[tuple[int, str]]] = {}
        for row in rows:
            found.setdefault(int(row["n"]["value"]), []).append((int(row["ordem"]["value"]), _uri_tail(row["i"]["value"])))
        return {
            name: [Candidate(qid) for _, qid in sorted(found.get(index, []))][:limit]
            for index, name in enumerate(names)
        }

    async def _search_api(self, names, lang, limit):
        semaphore = asyncio.Semaphore(self.cfg.wikimedia_concorrencia)

        async def one(name):
            async with semaphore:
                body = await self._get(WIKIDATA_API, {
                    "action": "wbsearchentities", "search": name, "language": lang, "uselang": lang,
                    "type": "item", "limit": limit, "format": "json",
                })
            return name, [
                Candidate(hit["id"], hit.get("label") or "", hit.get("description") or "")
                for hit in body.get("search", []) if hit.get("id")
            ]

        return dict(await asyncio.gather(*(one(name) for name in names)))

    # ── fatos ───────────────────────────────────────────────────────────────
    async def facts(self, qids):
        qids = list(dict.fromkeys(q for q in qids if q))
        out: dict[str, Facts] = {}
        for start in range(0, len(qids), self.cfg.wikimedia_lote):
            batch = qids[start:start + self.cfg.wikimedia_lote]
            out.update(await self._hedged(
                "fatos", lambda batch=batch: self._facts_sparql(batch), lambda batch=batch: self._facts_api(batch),
            ))
        return out

    async def _facts_sparql(self, qids):
        values = " ".join(f"wd:{qid}" for qid in qids)
        media_props = {prop for props in MEDIA_PROPS.values() for prop in props}
        claims = " UNION ".join(
            f"{{ ?i p:{prop} ?st . ?st ps:{prop} ?v ; wikibase:rank ?rank . BIND(\"{prop}\" AS ?p)"
            + (" OPTIONAL { ?st pq:P580 ?start } OPTIONAL { ?st pq:P582 ?end }" if prop in media_props else "")
            + " }"
            for prop in FACT_PROPS
        )
        sitelinks = " UNION ".join(
            f"{{ ?v schema:about ?i ; schema:isPartOf <{host}> . BIND(\"{wiki}\" AS ?p) }}"
            for wiki, host in WIKI_HOST.items()
        )
        langs = ", ".join(f'"{lang}"' for lang in LANGS)
        query = f"""SELECT ?i ?p ?v ?rank ?lang ?start ?end WHERE {{ VALUES ?i {{ {values} }}
          {{ {claims} }}
          UNION {{ ?i p:P31 ?ts . ?ts ps:P31 ?t . FILTER NOT EXISTS {{ ?ts wikibase:rank wikibase:DeprecatedRank }}
                   ?t wdt:P279 ?v . BIND("P279" AS ?p) }}
          UNION {sitelinks}
          UNION {{ ?i rdfs:label ?v . BIND(LANG(?v) AS ?lang) FILTER(?lang IN ({langs})) BIND("label" AS ?p) }}
          UNION {{ ?i schema:description ?v . BIND(LANG(?v) AS ?lang) FILTER(?lang IN ({langs})) BIND("description" AS ?p) }}
        }}"""
        rows = await self._sparql(query)
        acc: dict[str, dict[str, Any]] = {
            qid: {"labels": {}, "descriptions": {}, "claims": {}, "supertypes": [], "sitelinks": {}} for qid in qids
        }
        for row in rows:
            qid = _uri_tail(row["i"]["value"])
            prop, value = row["p"]["value"], row["v"]["value"]
            target = acc.setdefault(qid, {"labels": {}, "descriptions": {}, "claims": {}, "supertypes": [], "sitelinks": {}})
            if prop == "label":
                target["labels"][row["lang"]["value"]] = value
            elif prop == "description":
                target["descriptions"][row["lang"]["value"]] = value
            elif prop == "P279":
                target["supertypes"].append(_uri_tail(value))
            elif prop in WIKI_HOST:
                target["sitelinks"][prop] = _uri_tail(value).replace("_", " ")
            else:
                rank = _RANKS.get(row.get("rank", {}).get("value", ""), "normal")
                shown = _uri_tail(value) if row["v"].get("type") == "uri" else value
                target["claims"].setdefault(prop, []).append([
                    rank, shown, row.get("start", {}).get("value", ""), row.get("end", {}).get("value", ""),
                ])
        return {qid: Facts.from_json(qid, data) for qid, data in acc.items()}

    async def _facts_api(self, qids):
        body = await self._get(WIKIDATA_API, {
            "action": "wbgetentities", "ids": "|".join(qids), "props": "labels|descriptions|claims|sitelinks",
            "languages": "|".join(LANGS), "format": "json",
        })
        parsed = {qid: _entity_facts(qid, entity) for qid, entity in body.get("entities", {}).items() if "missing" not in entity}
        kinds = sorted({kind for facts in parsed.values() for kind in facts.values("P31")})
        supers: dict[str, list[str]] = {}
        for start in range(0, len(kinds), self.cfg.wikimedia_lote):
            types = await self._get(WIKIDATA_API, {
                "action": "wbgetentities", "ids": "|".join(kinds[start:start + self.cfg.wikimedia_lote]),
                "props": "claims", "format": "json",
            })
            for qid, entity in types.get("entities", {}).items():
                supers[qid] = _entity_facts(qid, entity).values("P279")
        return {
            qid: Facts(
                qid=qid, labels=facts.labels, descriptions=facts.descriptions, claims=facts.claims,
                supertypes=tuple(dict.fromkeys(s for kind in facts.values("P31") for s in supers.get(kind, ()))),
                sitelinks=facts.sitelinks,
            )
            for qid, facts in parsed.items()
        }

    # ── imagem principal dos artigos ─────────────────────────────────────────
    async def notoriedade(self, qids: list[str]) -> dict[str, int]:
        """QID → em quantos projetos da Wikimedia a entidade tem página (até 50 por chamada)."""
        body = await self._get(WIKIDATA_API, {
            "action": "wbgetentities", "format": "json", "props": "sitelinks", "ids": "|".join(qids[:50]),
        })
        return {qid: len(e.get("sitelinks") or {}) for qid, e in (body.get("entities") or {}).items()}

    async def page_images(self, wiki, titles, width):
        out: dict[str, PageImage] = {}
        unique = list(dict.fromkeys(t for t in titles if t))
        for start in range(0, len(unique), self.cfg.wikimedia_lote):
            batch = unique[start:start + self.cfg.wikimedia_lote]
            body = await self._get(WIKI_API[wiki], {
                "action": "query", "prop": "pageimages|pageprops", "titles": "|".join(batch),
                "piprop": "name|thumbnail", "pithumbsize": width, "pilicense": "any",
                "ppprop": "page_image_free|page_image", "redirects": 1, "format": "json",
            })
            query = body.get("query", {})
            rename = {r["from"]: r["to"] for r in query.get("normalized", []) + query.get("redirects", [])}
            pages = {page.get("title"): page for page in query.get("pages", {}).values()}
            for title in batch:
                final = rename.get(rename.get(title, title), rename.get(title, title))
                page = pages.get(final) or {}
                props = page.get("pageprops", {})
                any_image = props.get("page_image") or page.get("pageimage")
                if any_image or props.get("page_image_free"):
                    out[title] = PageImage(
                        any=any_image, free=props.get("page_image_free"),
                        thumb=(page.get("thumbnail") or {}).get("source"),
                    )
        return out


    # ── lista-fonte ─────────────────────────────────────────────────────────
    async def page_links(self, wiki: str, title: str) -> list[str]:
        """QIDs das páginas que o artigo liga (a lista do 'todos os X de Y')."""
        qids: list[str] = []
        cont: dict[str, Any] = {}
        for _ in range(20):
            body = await self._get(WIKI_API[wiki], {
                "action": "query", "generator": "links", "titles": title, "gpllimit": "max", "gplnamespace": 0,
                "prop": "pageprops", "ppprop": "wikibase_item", "redirects": 1, "format": "json", **cont,
            })
            for page in body.get("query", {}).get("pages", {}).values():
                qid = page.get("pageprops", {}).get("wikibase_item")
                if qid:
                    qids.append(qid)
            if "continue" not in body:
                break
            cont = {k: v for k, v in body["continue"].items() if k != "continue"}
        return list(dict.fromkeys(qids))

    async def search_pages(self, wiki: str, text: str, limit: int) -> list[str]:
        """Títulos da busca de texto da wiki, em ordem. Acha o artigo de uma frase que a
        busca de entidades (por prefixo do rótulo) não acha: "Mundial de Clubes da FIFA
        de 2025" → "Mundial de Clubes FIFA de 2025" (medido ao vivo em 30/11)."""
        body = await self._get(WIKI_API[wiki], {
            "action": "query", "list": "search", "srsearch": text, "srlimit": limit, "srnamespace": 0,
            "srprop": "", "format": "json",
        })
        return [hit["title"] for hit in body.get("query", {}).get("search", []) if hit.get("title")]

    async def links_to(
        self, qids: list[str], values: list[str], *, hop: bool = False,
    ) -> list[tuple[str, tuple[str, ...], str]]:
        """Por qual propriedade cada item de ``qids`` chega a um dos ``values``: direta
        (P17 do clube → Brasil) ou, com ``hop``, por uma entidade no meio (P17 da seleção
        → P30 do país → Ásia). Devolve (item, caminho, valor). Uma consulta só, na ordem
        escrita: começar pelo valor (Brasil) varreria milhões de triplas."""
        if not qids or not values:
            return []
        targets = " ".join(f"wd:{v}" for v in values)
        if hop:
            body = f"""?i ?w1 ?x . FILTER(STRSTARTS(STR(?x), "http://www.wikidata.org/entity/Q"))
          ?p1 wikibase:directClaim ?w1 .
          VALUES ?v {{ {targets} }}
          ?x ?w2 ?v . ?p2 wikibase:directClaim ?w2 ."""
        else:
            body = f"""VALUES ?v {{ {targets} }}
          ?i ?w1 ?v . ?p1 wikibase:directClaim ?w1 ."""
        query = f"""SELECT DISTINCT ?i ?p1 ?p2 ?v WHERE {{
          hint:Query hint:optimizer "None" .
          VALUES ?i {{ {' '.join(f"wd:{q}" for q in qids)} }}
          {body}
        }}"""
        out = []
        for row in await self._sparql(query):
            path = tuple(_uri_tail(row[k]["value"]) for k in ("p1", "p2") if k in row)
            out.append((_uri_tail(row["i"]["value"]), path, _uri_tail(row["v"]["value"])))
        return out

    async def members(
        self, qids: list[str], kinds: list[str], path: tuple[str, ...], values: list[str],
    ) -> dict[str, str]:
        """Dos ``qids``, os que têm um dos ``kinds`` como tipo direto (P31; ver ``list_kinds``)
        e chegam a um dos ``values`` pelo ``path`` (uma ou duas propriedades, de ``links_to``).
        Uma consulta só: carregar as ~1500 entidades ligadas por um artigo custava 10 MB na F0.

        Três coisas estouravam o prazo, todas medidas ao vivo em 30/11:
        - deixado ao otimizador, ele começava pelo valor (todo P17 = Brasil): vai na ordem
          escrita, a partir das ligadas;
        - em sintaxe de caminho (``wdt:P1532/wdt:P30``), o SPARQL resolve o caminho para o
          banco inteiro: vai em triplas explícitas;
        - a união com a superclasse (``?t wdt:P279 ?k``) tinha o mesmo efeito: a consulta
          devolve o P31 de cada entidade alcançada, e o tipo é conferido aqui.

        Sem ``path`` (o filtro é o próprio grupo, e os ``qids`` são as ligadas do artigo
        dele), vale só o tipo. O tipo direto entra na consulta, antes dos rótulos: sem ele,
        o artigo do Mundial 2025 pedia o tipo e o rótulo de cada ligada (jogadores,
        estádios, cidades) e estourou o prazo ao vivo em 30/11."""
        path = tuple(path)
        kinds = [k for k in kinds if _QID.match(k)]
        if not qids or not kinds or len(path) > 2 or not all(map(_PROP.match, path)) or (path and not values):
            return {}
        if not path:
            chain = ""
        else:
            chain = f"?i wdt:{path[0]} ?v ." if len(path) == 1 else f"?i wdt:{path[0]} ?meio . ?meio wdt:{path[1]} ?v ."
            chain += f"\n          VALUES ?v {{ {' '.join(f'wd:{v}' for v in values)} }}"
        query = f"""SELECT DISTINCT ?i ?k ?label WHERE {{
          hint:Query hint:optimizer "None" .
          VALUES ?i {{ {' '.join(f"wd:{q}" for q in qids)} }}
          {chain}
          ?i wdt:P31 ?k .
          VALUES ?k {{ {' '.join(f"wd:{k}" for k in kinds)} }}
          OPTIONAL {{ ?i rdfs:label ?pt . FILTER(LANG(?pt) = "pt") }}
          OPTIONAL {{ ?i rdfs:label ?en . FILTER(LANG(?en) = "en") }}
          BIND(COALESCE(?pt, ?en, "") AS ?label)
        }}"""
        wanted = set(kinds)
        out: dict[str, str] = {}
        for row in await self._sparql(query):
            if _uri_tail(row["k"]["value"]) in wanted:
                out[_uri_tail(row["i"]["value"])] = row.get("label", {}).get("value", "")
        return out


def _entity_facts(qid: str, entity: dict[str, Any]) -> Facts:
    claims = {}
    for prop, values in (entity.get("claims") or {}).items():
        if prop not in (*FACT_PROPS, "P279"):
            continue
        parsed = []
        for claim in values:
            value = (claim.get("mainsnak") or {}).get("datavalue", {}).get("value")
            value = value.get("id") if isinstance(value, dict) else value
            if value:
                dates = []
                for qualifier in ("P580", "P582"):
                    snak = ((claim.get("qualifiers") or {}).get(qualifier) or [{}])[0]
                    time_value = (snak.get("datavalue") or {}).get("value")
                    dates.append(time_value.get("time", "") if isinstance(time_value, dict) else "")
                parsed.append((claim.get("rank") or "normal", str(value), *dates))
        claims[prop] = tuple(parsed)
    return Facts(
        qid=qid,
        labels={k: v["value"] for k, v in (entity.get("labels") or {}).items() if k in LANGS},
        descriptions={k: v["value"] for k, v in (entity.get("descriptions") or {}).items() if k in LANGS},
        claims=claims,
        sitelinks={k: v["title"] for k, v in (entity.get("sitelinks") or {}).items() if k in WIKI_HOST},
    )


# ── decisão ─────────────────────────────────────────────────────────────────
def _dobrar(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().casefold()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def _nome_exato(name: str, facts: Facts | None) -> bool:
    """O nome pedido é um rótulo ou o título de um artigo da entidade (sem acento e caixa)?"""
    if facts is None or not _dobrar(name):
        return False
    return _dobrar(name) in {_dobrar(v) for v in [*facts.labels.values(), *facts.sitelinks.values()]}


def coherent(candidate_lists: list[list[str]], facts: dict[str, Facts]) -> tuple[str | None, list[str | None]]:
    """Tipo que cobre mais itens entre os candidatos de cada um; empate vai para o
    tipo dos candidatos mais bem colocados. Cada item fica com o melhor candidato
    desse tipo, ou None (ambíguo) se nenhum candidato dele tem o tipo."""
    cover, rank = Counter(), Counter()
    for candidates in candidate_lists:
        seen: set[str] = set()
        for position, qid in enumerate(candidates):
            for kind in facts[qid].kinds() if qid in facts else ():
                if kind not in seen:
                    seen.add(kind)
                    cover[kind] += 1
                    rank[kind] += position
    if not cover:
        return None, [None] * len(candidate_lists)
    kind = min(cover, key=lambda k: (-cover[k], rank[k], k))
    chosen = [
        next((qid for qid in candidates if qid in facts and kind in facts[qid].kinds()), None)
        for candidates in candidate_lists
    ]
    return kind, chosen


def media_chain(facts: Facts, media: str, images: dict[str, dict[str, PageImage]], width: int) -> list[MediaRef]:
    """Ordem medida na F0 §4. Logo: propriedade → não livre da enwiki → não livre da
    ptwiki → o resto 'a conferir' (nas empresas a imagem do artigo é a sede)."""
    refs: list[MediaRef] = []
    seen: set[str] = set()

    def add(file: str | None, origin: str, *, free: bool, url: str | None, check: bool):
        if not file or _file_key(file) in seen:
            return
        seen.add(_file_key(file))
        refs.append(MediaRef(
            url=url or commons_thumb(file, width), arquivo=file, origem=origin, livre=free, a_conferir=check,
        ))

    for prop in MEDIA_PROPS[media]:
        for file in facts.values(prop, best=True)[:1]:
            add(file, prop, free=True, url=None, check=False)
    pages = {wiki: images.get(wiki, {}).get(facts.sitelinks.get(wiki, "")) for wiki in WIKI_API}
    if media in ("logo", "coat"):
        for wiki in ("enwiki", "ptwiki"):
            page = pages[wiki]
            if page and page.any and page.any != page.free:
                add(page.any, f"{wiki}_nao_livre", free=False, url=page.thumb, check=False)
    order = ("enwiki", "ptwiki") if media in ("logo", "coat") else ("ptwiki", "enwiki")
    for wiki in order:
        page = pages[wiki]
        if not page:
            continue
        if page.free:
            add(page.free, wiki, free=True, url=page.thumb if page.any == page.free else None, check=True)
        if page.any and page.any != page.free:
            add(page.any, f"{wiki}_nao_livre", free=False, url=page.thumb, check=True)
    return refs


@dataclass
class Resolved:
    nome: str
    estado: State
    qid: str | None = None
    rotulo: str = ""
    descricao: str = ""
    alternativas: list[Candidate] = field(default_factory=list)
    fontes: list[MediaRef] = field(default_factory=list)

    def item(self, media: str) -> Item:
        if self.estado != "resolvido" or not self.qid:
            raise CompositionError("unresolved_item")
        return Item(
            id=self.qid, name=(self.rotulo or self.nome)[:160], media=media,
            sources=tuple(Source(record_url=entity_url(self.qid), media=ref) for ref in self.fontes),
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "nome": self.nome, "estado": self.estado, "qid": self.qid, "rotulo": self.rotulo,
            "descricao": self.descricao,
            "alternativas": [{"qid": c.qid, "rotulo": c.label, "descricao": c.description} for c in self.alternativas],
            "fontes": [ref.model_dump(mode="json") for ref in self.fontes],
        }


@dataclass
class Resolution:
    itens: list[Resolved]
    tipo: str | None
    requisicoes: int
    esperas: int
    recursos: list[str]
    cache: dict[str, int]
    ms: dict[str, float]


async def _cached(cache: ResolverCache | None, kind: str, keys: list[str], fetch, encode, decode, hits: Counter):
    found: dict[str, Any] = {}
    if cache is not None and keys:
        try:
            raw = await cache.get_many(kind, keys)
        except Exception:  # noqa: BLE001 — cache é otimização; nunca derruba a resolução
            logger.warning("[composition] cache %s indisponível", kind, exc_info=True)
            raw = {}
        found = {key: decode(key, value) for key, value in raw.items()}
        hits[kind] += len(found)
    missing = [key for key in keys if key not in found]
    if missing:
        fetched = await fetch(missing)
        found.update(fetched)
        if cache is not None and fetched:
            try:
                await cache.put_many(kind, {key: encode(value) for key, value in fetched.items()})
            except Exception:  # noqa: BLE001
                logger.warning("[composition] cache %s não gravou", kind, exc_info=True)
    return found


async def resolve(
    names: list[str], media: str, client: WikimediaClient, cfg: Composicao, cache: ResolverCache | None = None,
    *, kind_hint: str | None = None,
) -> Resolution:
    """``kind_hint``: tipo de uma lista que já existe. Item acrescentado depois fica
    com o candidato desse tipo quando houver (um nome só não tem coerência)."""
    if media not in MEDIA_PROPS:
        raise CompositionError("invalid_media")
    try:
        return await asyncio.wait_for(
            _resolve(names, media, client, cfg, cache, kind_hint=kind_hint), timeout=cfg.resolucao_segundos,
        )
    except asyncio.TimeoutError as exc:
        raise CompositionError("resolution_timeout") from exc


async def resolve_entities(
    choices: list[tuple[str, str]], media: str, client: WikimediaClient, cfg: Composicao,
    cache: ResolverCache | None = None,
) -> list[Resolved]:
    """(nome, QID) escolhidos entre os candidatos de um ambíguo → item com mídia."""
    if media not in MEDIA_PROPS:
        raise CompositionError("invalid_media")

    async def run():
        hits: Counter = Counter()
        qids = [qid for _, qid in choices]
        facts = await _cached(cache, "entidade", qids, client.facts, lambda f: f.to_json(), Facts.from_json, hits)
        images = await _page_images(facts, qids, client, cfg, cache, hits)
        out = []
        for name, qid in choices:
            f = facts.get(qid)
            if f is None:
                out.append(Resolved(name, "nao_encontrado"))
                continue
            out.append(Resolved(
                name, "resolvido", qid=qid, rotulo=f.label(), descricao=f.description(),
                fontes=media_chain(f, media, images, cfg.thumbnail_width),
            ))
        return out

    try:
        return await asyncio.wait_for(run(), timeout=cfg.resolucao_segundos)
    except asyncio.TimeoutError as exc:
        raise CompositionError("resolution_timeout") from exc


async def _page_images(facts, chosen, client, cfg, cache, hits):
    images: dict[str, dict[str, PageImage]] = {}
    for wiki in WIKI_API:
        titles = [facts[q].sitelinks.get(wiki) for q in chosen if q and q in facts and facts[q].sitelinks.get(wiki)]
        keys = {f"{wiki}|{title}": title for title in titles}

        async def fetch_pages(missing, wiki=wiki, keys=keys):
            got = await client.page_images(wiki, [keys[key] for key in missing], cfg.thumbnail_width)
            # Sem imagem também vale cache: o artigo existe e não tem imagem principal.
            return {f"{wiki}|{title}": got.get(title, PageImage()) for title in (keys[key] for key in missing)}

        found = await _cached(
            cache, "pagina", list(keys), fetch_pages, lambda p: p.to_json(),
            lambda _key, value: PageImage(value.get("any"), value.get("free"), value.get("thumb")), hits,
        )
        images[wiki] = {keys[key]: page for key, page in found.items() if key in keys}
    return images


async def _candidates(names, client, cfg, cache, hits) -> dict[str, list[Candidate]]:
    """Candidatos de cada nome, em cada idioma de ``busca_idiomas``; o seguinte só para
    o nome que o anterior não achou."""
    candidates: dict[str, list[Candidate]] = {}
    pending = list(names)
    for lang in cfg.busca_idiomas:
        if not pending:
            break
        keys = {search_key(lang, name): name for name in pending}

        async def fetch_search(missing, lang=lang, keys=keys):
            found = await client.search([keys[key] for key in missing], lang, cfg.candidatos_por_item)
            return {search_key(lang, name): hits_ for name, hits_ in found.items()}

        found = await _cached(
            cache, "busca", list(keys), fetch_search,
            lambda hits_: [{"qid": c.qid, "label": c.label, "description": c.description} for c in hits_],
            lambda _key, value: [Candidate(v["qid"], v.get("label", ""), v.get("description", "")) for v in value],
            hits,
        )
        for key, name in keys.items():
            if found.get(key):
                candidates[name] = found[key]
        pending = [name for name in pending if name not in candidates]
    return candidates


async def _resolve(names, media, client, cfg, cache, *, kind_hint=None):
    started = time.monotonic()
    marks: dict[str, float] = {}
    hits: Counter = Counter()
    names = [" ".join(str(name).split()) for name in names]
    unique = list(dict.fromkeys(name for name in names if name))
    candidates = await _candidates(unique, client, cfg, cache, hits)
    marks["busca"] = time.monotonic() - started

    qids = list(dict.fromkeys(c.qid for hits_ in candidates.values() for c in hits_))
    facts = await _cached(
        cache, "entidade", qids, client.facts, lambda f: f.to_json(), Facts.from_json, hits,
    )
    marks["fatos"] = time.monotonic() - started

    lists = [[c.qid for c in candidates.get(name, [])] for name in unique]
    kind, chosen = coherent(lists, facts)
    # Fora do tipo da lista, mas sem o que desempatar: UM candidato só, e o nome pedido é
    # o rótulo ou o título do artigo dele. A coerência existe para escolher entre vários
    # candidatos; sem esta regra, "Bandeira de Portugal" ao lado de "Brasão de armas de
    # Portugal" voltava ambígua com o próprio Q128812 como única alternativa (caso
    # 89ff536d: uma pergunta ao usuário para confirmar o óbvio).
    chosen = [
        qids_[0] if qid is None and len(qids_) == 1 and _nome_exato(name, facts.get(qids_[0])) else qid
        for name, qids_, qid in zip(unique, lists, chosen)
    ]
    if kind_hint:
        hinted = [next((q for q in qids_ if q in facts and kind_hint in facts[q].kinds()), None) for qids_ in lists]
        chosen = [h or c for h, c in zip(hinted, chosen)]
        kind = kind_hint if any(hinted) else kind

    images = await _page_images(facts, chosen, client, cfg, cache, hits)
    marks["paginas"] = time.monotonic() - started

    by_name: dict[str, Resolved] = {}
    for name, qid in zip(unique, chosen):
        hits_ = candidates.get(name, [])
        if not hits_:
            by_name[name] = Resolved(name, "nao_encontrado")
            continue

        def shown(c: Candidate) -> Candidate:
            f = facts.get(c.qid)
            return Candidate(c.qid, f.label() if f else c.label, f.description() if f else c.description)

        alternatives = [shown(c) for c in hits_ if c.qid != qid][:3]
        if qid is None or qid not in facts:
            by_name[name] = Resolved(name, "ambiguo", alternativas=[shown(c) for c in hits_][:4])
            continue
        f = facts[qid]
        by_name[name] = Resolved(
            name, "resolvido", qid=qid, rotulo=f.label(), descricao=f.description(), alternativas=alternatives,
            fontes=media_chain(f, media, images, cfg.thumbnail_width),
        )
    marks["total"] = time.monotonic() - started
    return Resolution(
        itens=[by_name[name] if name else Resolved(name, "nao_encontrado") for name in names],
        tipo=kind, requisicoes=getattr(client, "requests", 0), esperas=getattr(client, "waits", 0),
        recursos=list(getattr(client, "fallbacks", [])), cache=dict(hits),
        ms={key: round(value * 1000, 1) for key, value in marks.items()},
    )


# ── filtro da lista-fonte ───────────────────────────────────────────────────
@dataclass
class ListFilter:
    """Relação que liga a lista ao filtro do pedido ("clubes do Brasil", "países da Ásia")."""

    path: tuple[str, ...]
    #: nome do filtro → entidade escolhida entre os candidatos da busca.
    values: dict[str, Candidate]
    #: QIDs da lista que chegam a um dos valores por ``path``.
    covered: set[str]
    #: nomes do filtro que nenhum item da lista alcança.
    unresolved: list[str]


def choose_filter(
    rows: list[tuple[str, tuple[str, ...], str]], listed: list[str], candidates: dict[str, list[Candidate]],
    names: list[str],
) -> ListFilter | None:
    """A relação que liga mais itens da lista ao filtro; empate vai para o caminho mais
    curto. Cada nome do filtro fica com o candidato a que mais itens chegam por essa
    relação: o "Série A" dos clubes listados, não o italiano. Empate vai para o mais bem
    colocado na busca. A relação sai dos itens, nunca de uma tabela de propriedades."""
    listed_set = set(listed)
    reach: dict[tuple[str, ...], dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for item, path, value in rows:
        if item in listed_set and path:
            reach[path][value].add(item)

    def pick(path):
        chosen, covered, unresolved = {}, set(), []
        for name in names:
            best = max(
                ((len(reach[path].get(c.qid, ())), -pos, c) for pos, c in enumerate(candidates.get(name, []))),
                key=lambda t: t[:2], default=None,
            )
            if best is None or best[0] == 0:
                unresolved.append(name)
                continue
            chosen[name] = best[2]
            covered |= reach[path][best[2].qid]
        return ListFilter(path, chosen, covered, unresolved)

    options = [pick(path) for path in reach]
    options = [option for option in options if option.covered]
    if not options:
        return None
    return min(options, key=lambda o: (-len(o.covered), len(o.path), o.path))


async def list_kinds(
    listed: list[str], client: WikimediaClient, cfg: Composicao, cache: ResolverCache | None = None,
) -> list[str]:
    """Tipos diretos (P31) que cobrem ``lista_tipo_min_fracao`` dos itens da lista: é o
    que filtra as ligadas de uma página. A superclasse serve para escolher a identidade
    de cada item, mas aqui é larga demais: com "entidade territorial política", São Paulo
    e Curitiba entravam na lista de países que faltavam (medido ao vivo em 30/11)."""
    facts = await _cached(cache, "entidade", list(dict.fromkeys(listed)), client.facts, lambda f: f.to_json(),
                          Facts.from_json, Counter())
    counts = Counter(kind for qid in dict.fromkeys(listed) if qid in facts for kind in facts[qid].values("P31"))
    need = math.ceil(cfg.lista_tipo_min_fracao * len(set(listed)))
    return [kind for kind, n in counts.most_common() if n >= need]


async def group_articles(
    names: list[str], client: WikimediaClient, cfg: Composicao, cache: ResolverCache | None = None,
    *, qids: list[str] = (),
):
    """(wiki, título, rótulo) dos artigos candidatos do grupo do "todos de X", na ordem em
    que o servidor os testa: o da primeira entidade com artigo (os ``qids`` já escolhidos
    pelo filtro e o primeiro candidato de cada nome) e, depois, os da busca de texto da
    Wikipédia pelo nome. Gerador: a busca só acontece se o anterior não servir."""
    order = list(dict.fromkeys(qids))
    if names:
        found = await _candidates(names, client, cfg, cache, Counter())
        order += [found[name][0].qid for name in names if found.get(name)]
    order = list(dict.fromkeys(order))
    seen: set[tuple[str, str]] = set()
    if order:
        facts = await _cached(cache, "entidade", order, client.facts, lambda f: f.to_json(), Facts.from_json, Counter())
        for qid in order:
            entity = facts.get(qid)
            page = next((
                (f"{lang}wiki", entity.sitelinks[f"{lang}wiki"]) for lang in (cfg.busca_idiomas if entity else ())
                if f"{lang}wiki" in WIKI_API and entity.sitelinks.get(f"{lang}wiki")
            ), None)
            if page:
                seen.add(page)
                yield (*page, entity.label())
                break
    wiki = next((f"{lang}wiki" for lang in cfg.busca_idiomas if f"{lang}wiki" in WIKI_API), None)
    for name in names if wiki else ():
        for title in await client.search_pages(wiki, name, cfg.lista_artigos_max):
            if (wiki, title) not in seen:
                seen.add((wiki, title))
                yield wiki, title, name


async def resolve_filter(
    names: list[str], listed: list[str], client: WikimediaClient, cfg: Composicao,
    cache: ResolverCache | None = None,
) -> ListFilter | None:
    """Nomes do filtro → relação e valores, decididos pelo que os itens da lista têm.
    A relação direta vem primeiro; o salto por uma entidade no meio só entra quando a
    direta não cobre ``filtro_min_fracao`` da lista (seleção → país → continente)."""

    async def run():
        candidates = await _candidates(names, client, cfg, cache, Counter())
        values = list(dict.fromkeys(c.qid for hits in candidates.values() for c in hits))
        if not values or not listed:
            return None
        need = math.ceil(cfg.filtro_min_fracao * len(listed))
        best = choose_filter(await client.links_to(listed, values), listed, candidates, names)
        if best is None or len(best.covered) < need:
            hop = choose_filter(await client.links_to(listed, values, hop=True), listed, candidates, names)
            if hop is not None and (best is None or len(hop.covered) > len(best.covered)):
                best = hop
        if best is not None:
            # A busca por SPARQL só devolve o QID: o rótulo vem da entidade, como nos itens.
            chosen = [c.qid for c in best.values.values()]
            facts = await _cached(cache, "entidade", chosen, client.facts, lambda f: f.to_json(),
                                  Facts.from_json, Counter())
            best.values = {
                name: Candidate(c.qid, facts[c.qid].label() if c.qid in facts else c.label,
                                facts[c.qid].description() if c.qid in facts else c.description)
                for name, c in best.values.items()
            }
        return best

    try:
        return await asyncio.wait_for(run(), timeout=cfg.resolucao_segundos)
    except asyncio.TimeoutError as exc:
        raise CompositionError("resolution_timeout") from exc
