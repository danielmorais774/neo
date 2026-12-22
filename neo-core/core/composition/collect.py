"""Aquisição por entidade com evidência de origem e tentativas limitadas."""
from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import urlencode, urljoin, urlsplit

import httpx
from lxml import html

from modules.web_search.fetch import _MAX_REDIRECTS, _address_is_private, _host_addresses, headers_for
from shared.ajustes import Composicao

from .contract import Contract, Item, Source
from .png import Asset, CompositionError, decode_asset


@dataclass(frozen=True)
class Download:
    body: bytes
    url: str


class PublicSources:
    def __init__(self, settings: Composicao):
        self.settings = settings
        self._requests: dict[str, asyncio.Task[Download]] = {}
        self._rate_limited: set[str] = set()
        self.requests = 0

    async def __aenter__(self):
        self.client = httpx.AsyncClient(
            follow_redirects=False, trust_env=False, limits=httpx.Limits(max_keepalive_connections=0),
        )
        return self

    async def __aexit__(self, *_):
        for task in self._requests.values():
            if not task.done():
                task.cancel()
        await asyncio.gather(*self._requests.values(), return_exceptions=True)
        await self.client.aclose()

    async def get(self, url: str) -> Download:
        try:
            normalized = str(httpx.URL(url).copy_with(fragment=None))
        except (httpx.InvalidURL, ValueError) as exc:
            raise CompositionError("invalid_source_url") from exc
        if normalized not in self._requests:
            self._requests[normalized] = asyncio.create_task(self._get(normalized))
        return await asyncio.shield(self._requests[normalized])

    async def _get(self, url: str) -> Download:
        try:
            return await asyncio.wait_for(self._get_redirects(url), timeout=self.settings.attempt_seconds)
        except (httpx.TimeoutException, asyncio.TimeoutError) as exc:
            raise CompositionError("source_timeout") from exc
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
            if isinstance(exc, CompositionError):
                raise
            raise CompositionError("source_unavailable") from exc

    async def _get_redirects(self, url: str) -> Download:
        for _ in range(_MAX_REDIRECTS + 1):
            target = urlsplit(url)
            if (
                target.scheme not in {"http", "https"} or not target.hostname
                or target.username is not None or target.password is not None
                or target.port not in (None, 80 if target.scheme == "http" else 443)
            ):
                raise CompositionError("invalid_source_url")
            if target.hostname in self._rate_limited:
                raise CompositionError("rate_limited")
            addresses = await _host_addresses(target.hostname)
            if not addresses or any(_address_is_private(address) for address in addresses):
                raise CompositionError("invalid_source_url")
            # A conexão usa o IP que acabou de passar pelo guard. Host e SNI
            # preservam o domínio para roteamento e validação do certificado.
            headers = headers_for(target.hostname)
            headers = {**headers, "Host": target.netloc, "Accept-Encoding": "identity"}
            pinned = httpx.URL(url).copy_with(host=addresses[0])
            self.requests += 1
            async with self.client.stream(
                "GET", pinned, headers=headers, extensions={"sni_hostname": target.hostname},
            ) as response:
                if response.is_redirect:
                    location = response.headers.get("location")
                    if not location:
                        raise CompositionError("invalid_redirect")
                    url = urljoin(url, location)
                    continue
                if response.status_code == 429:
                    # Durante esta operação só outra origem pode servir de alternativa.
                    self._rate_limited.add(target.hostname)
                    raise CompositionError("rate_limited")
                if response.status_code != 200:
                    raise CompositionError("source_unavailable")
                size = response.headers.get("content-length", "")
                if size.isdecimal() and int(size) > self.settings.max_media_bytes:
                    raise CompositionError("media_too_large")
                body = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=65536):
                    if len(body) + len(chunk) > self.settings.max_media_bytes:
                        raise CompositionError("media_too_large")
                    body.extend(chunk)
                return Download(bytes(body), url)
        raise CompositionError("redirect_limit")

    async def asset(self, item: Item, source: Source) -> Asset:
        if source.media is not None:
            # Mídia escolhida pelo resolvedor (core/composition/resolver.py): a prova
            # QID → propriedade/artigo → arquivo já está no contrato aprovado, e o
            # recibo grava o hash dos bytes que chegaram desta URL.
            download = await self.get(source.media.url)
            return await asyncio.to_thread(
                decode_asset, download.body, source=source.record_url, url=download.url,
                max_bytes=self.settings.max_media_bytes, max_pixels=self.settings.max_pixels,
            )
        record = await self.get(source.record_url)
        if urlsplit(record.url).hostname in {"wikidata.org", "www.wikidata.org"}:
            image = await asyncio.to_thread(wikidata_image, record, item, self.settings.thumbnail_width)
        else:
            image = await asyncio.to_thread(associated_image, record, item.id, item.media)
        download = await self.get(urljoin(record.url, image))
        return await asyncio.to_thread(
            decode_asset, download.body, source=record.url, url=download.url,
            max_bytes=self.settings.max_media_bytes, max_pixels=self.settings.max_pixels,
        )


def wikidata_image(record: Download, item: Item, thumbnail_width: int) -> str:
    """Segue a propriedade de mídia do QID, com a identidade conferida no Wikibase."""
    qid = item.id.removeprefix("https://www.wikidata.org/entity/").removeprefix("http://www.wikidata.org/entity/")
    if not re.fullmatch(r"Q[1-9][0-9]*", qid):
        raise CompositionError("identity_mismatch")
    try:
        entity = json.loads(record.body)["entities"][qid]
        aliases = [alias["value"] for values in entity.get("aliases", {}).values() for alias in values]
        labels = [label["value"] for label in entity.get("labels", {}).values()]
        if entity["id"] != qid or item.name.casefold() not in {name.casefold() for name in labels + aliases}:
            raise CompositionError("identity_mismatch")
        prop = {"logo": "P154", "coat": "P94", "flag": "P41", "image": "P18"}[item.media]
        properties = entity.get("claims", {})
        claims = properties.get(prop, [])
        if item.media == "logo" and properties.get("P94"):
            claims = properties["P94"]
        if item.media == "coat" and not claims:
            claims = properties.get("P154", [])
        preferred = [claim for claim in claims if claim.get("rank") == "preferred"]
        names = {
            claim.get("mainsnak", {}).get("datavalue", {}).get("value")
            for claim in preferred or claims if claim.get("rank") != "deprecated"
        } - {None}
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        if isinstance(exc, CompositionError):
            raise
        raise CompositionError("invalid_entity_record") from exc
    if not names:
        raise CompositionError("missing_thumbnail")
    if len(names) != 1:
        raise CompositionError("ambiguous_image")
    name = names.pop()
    if not isinstance(name, str) or not name.strip():
        raise CompositionError("missing_thumbnail")
    return "https://commons.wikimedia.org/w/thumb.php?" + urlencode({"f": name, "w": thumbnail_width})


def _nodes(root):
    pending = [root]
    while pending:
        node = pending.pop()
        if isinstance(node, dict):
            yield node
            pending.extend(node.values())
        elif isinstance(node, list):
            pending.extend(node)


def associated_image(record: Download, expected_id: str, media: str = "image") -> str:
    """Exige associação no próprio registro JSON-LD, incluindo SKU de variantes."""
    try:
        if record.body.lstrip().startswith((b"{", b"[")):
            roots = [json.loads(record.body)]
        else:
            tree = html.fromstring(record.body)
            roots = []
            for script in tree.xpath('//script[@type="application/ld+json"]/text()'):
                try:
                    roots.append(json.loads(script))
                except (ValueError, RecursionError):
                    continue
    except (ValueError, RecursionError, html.etree.ParserError) as exc:
        raise CompositionError("invalid_entity_record") from exc

    found = False
    images = set()
    for root in roots:
        for node in _nodes(root):
            identifier = node.get("@id")
            if expected_id != node.get("sku") and (
                not isinstance(identifier, str) or urljoin(record.url, identifier) != expected_id
            ):
                continue
            found = True
            choices = node.get(media) or []
            for choice in choices if isinstance(choices, list) else [choices]:
                value = (choice.get("contentUrl") or choice.get("url")) if isinstance(choice, dict) else choice
                if isinstance(value, str) and value.strip():
                    if isinstance(choice, dict) and choice.get("placeholder") is True:
                        raise CompositionError("placeholder_image")
                    images.add(urljoin(record.url, value))
    if not found:
        raise CompositionError("identity_mismatch")
    if not images:
        raise CompositionError("missing_thumbnail")
    if len(images) != 1:
        raise CompositionError("ambiguous_image")
    return images.pop()


async def load_catalog_asset(store, user_id, item: Item, source: Source, cfg: Composicao, *, allowed_files) -> Asset:
    entry = await store.get(source.file_id)
    if (
        entry is None or entry.status != "available" or entry.user_id != user_id
        or entry.id not in allowed_files
    ):
        raise CompositionError("unbound_catalog_asset")

    def read():
        with store.blob_path(entry.sha256).open("rb") as stream:
            data = stream.read(cfg.arquivo_max_bytes + 1)
        if sha256(data).hexdigest() != entry.sha256:
            raise CompositionError("asset_hash_mismatch")
        return decode_asset(
            data, source="catalog", url=f"file:{entry.id}",
            max_bytes=cfg.arquivo_max_bytes, max_pixels=cfg.arquivo_max_pixels,
            working_dimension=cfg.arquivo_lado_max,
        )

    try:
        return await asyncio.to_thread(read)
    except OSError as exc:
        raise CompositionError("source_unavailable") from exc


async def collect(
    contract: Contract, cfg: Composicao, acquire: Callable[[Item, Source], Awaitable[Asset]],
    visible: Callable[[str, Asset], None],
):
    """Em cada rodada mantém o que passou e avança só a fila dos itens faltantes."""
    accepted: dict[str, Asset] = {}
    failures: dict[str, list[str]] = {item.id: [] for item in contract.items}
    fingerprints = set()
    semaphore = asyncio.Semaphore(cfg.concurrency)
    queues = {item.id: iter(dict.fromkeys(item.sources)) for item in contract.items}

    async def run(item: Item, source: Source):
        async with semaphore:
            try:
                return await asyncio.wait_for(acquire(item, source), timeout=cfg.attempt_seconds)
            except asyncio.TimeoutError:
                return CompositionError("source_timeout")
            except CompositionError as exc:
                return exc

    deadline = asyncio.get_running_loop().time() + cfg.collection_seconds
    for _ in range(cfg.sources_per_item):
        candidates = []
        for item in contract.items:
            if item.id not in accepted and (source := next(queues[item.id], None)):
                candidates.append((item, source))
        if not candidates:
            break
        tasks = [asyncio.create_task(run(item, source)) for item, source in candidates]
        try:
            remaining = max(0.0, deadline - asyncio.get_running_loop().time())
            done, pending = await asyncio.wait(tasks, timeout=remaining)
            # Consome na ordem do contrato para atribuir duplicatas de forma estável.
            for (item, _), task in zip(candidates, tasks):
                if task not in done:
                    failures[item.id].append("collection_timeout")
                    continue
                asset = task.result()
                if isinstance(asset, CompositionError):
                    failures[item.id].append(asset.code)
                    continue
                if asset.pixel_sha256 in fingerprints and not contract.allow_duplicate_images:
                    failures[item.id].append("duplicate_image")
                    continue
                try:
                    await asyncio.to_thread(visible, item.id, asset)
                except CompositionError as exc:
                    failures[item.id].append(exc.code)
                    continue
                accepted[item.id] = asset
                fingerprints.add(asset.pixel_sha256)
            if pending or asyncio.get_running_loop().time() >= deadline:
                break
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    for item in contract.items:
        if item.id not in accepted and not failures[item.id]:
            failures[item.id].append("no_source")
    return accepted, failures
