"""Manchetes de uma fonte: feed RSS/Atom, API do Hacker News, Google News ou links da página.

docs/noticias-plan.md §8. Medido da VPS em 21/11: 19 fontes têm feed que abre,
o HN só pela API (o RSS dá 419), Tecnoblog/Pleno.News/r/LocalLLaMA recusam o IP
da VPS e entram pelo Google News (só manchete), e 3 fontes não têm feed (links da
página). Nunca levanta: erro vira o segundo valor do retorno.
"""

from __future__ import annotations

import asyncio
import difflib
import email.utils
import html as html_lib
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse, urlunparse

import httpx

from modules.web_search.fetch import _host_is_private, fetch_readable, headers_for

logger = logging.getLogger(__name__)

HN_API = "hacker-news.firebaseio.com"
#: Papers do dia do Hugging Face (a página lista `/papers/<id>`, sem data: o
#: heurístico de links não pega). Medido 22/11: título, abstract e upvotes.
HF_API = "https://huggingface.co/api/daily_papers?limit=50"
_HN_TOP = 60
_FEED_TIMEOUT = 20.0
_RESUMO_MAX = 600
_ATOM = "{http://www.w3.org/2005/Atom}"
_TAG_RE = re.compile(r"<[^>]+>")
_PARECE_MATERIA = re.compile(r"/20\d\d/")


@dataclass
class Manchete:
    fonte_id: str
    fonte_nome: str
    categoria: str
    linha_editorial: str
    titulo: str
    url: str
    publicado_em: datetime | None
    resumo_feed: str = ""
    tambem_em: list[str] = field(default_factory=list)


def _limpo(texto: str | None, limite: int | None = None) -> str:
    t = " ".join(html_lib.unescape(_TAG_RE.sub(" ", texto or "")).split())
    return t[:limite] if limite else t


def _data(texto: str | None) -> datetime | None:
    texto = (texto or "").strip()
    if not texto:
        return None
    try:
        d = email.utils.parsedate_to_datetime(texto)
    except (TypeError, ValueError, IndexError):
        try:
            d = datetime.fromisoformat(texto.replace("Z", "+00:00"))
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _url_real(url: str) -> str:
    """O RSS da Folha entrega `https://redir.folha.com.br/redir/online/poder/rss091/*https://www1…`:
    o endereço da matéria é o que vem depois do `*` (session-713feffe, 22/11)."""
    i = url.find("*http")
    return url[i + 1:] if i > 0 else url


def _nova(fonte: dict, titulo: str, url: str, publicado: datetime | None, resumo: str = "") -> Manchete:
    return Manchete(
        fonte_id=str(fonte.get("id") or ""),
        fonte_nome=str(fonte.get("nome") or ""),
        categoria=str(fonte.get("categoria") or ""),
        linha_editorial=str(fonte.get("linha_editorial") or ""),
        titulo=titulo,
        url=_url_real(url),
        publicado_em=publicado,
        resumo_feed=_limpo(resumo, _RESUMO_MAX),
    )


def parse_feed(corpo: bytes, fonte: dict) -> list[Manchete]:
    """RSS 2.0 ou Atom → manchetes (sem filtro de data nem corte)."""
    from lxml import etree

    raiz = etree.fromstring(corpo, parser=etree.XMLParser(recover=True, resolve_entities=False))
    if raiz is None:
        return []
    google = "news.google.com" in str(fonte.get("feed_url") or "")
    saida: list[Manchete] = []
    for item in raiz.iter("item"):
        titulo = _limpo(item.findtext("title"))
        link = (item.findtext("link") or "").strip()
        if google and " - " in titulo:
            titulo = titulo.rsplit(" - ", 1)[0].strip()
        if titulo and link:
            saida.append(_nova(fonte, titulo, link, _data(item.findtext("pubDate")), item.findtext("description") or ""))
    for entry in raiz.iter(f"{_ATOM}entry"):
        titulo = _limpo(entry.findtext(f"{_ATOM}title"))
        link = ""
        for el in entry.iter(f"{_ATOM}link"):
            if el.get("rel") in (None, "alternate") and el.get("href"):
                link = el.get("href")
                break
        publicado = _data(entry.findtext(f"{_ATOM}published") or entry.findtext(f"{_ATOM}updated"))
        resumo = entry.findtext(f"{_ATOM}summary") or entry.findtext(f"{_ATOM}content") or ""
        if titulo and link:
            saida.append(_nova(fonte, titulo, link, publicado, resumo))
    return saida


def _filtro_de_secao(manchetes: list[Manchete], fonte: dict) -> list[Manchete]:
    """Feed geral (o do Valor) para uma fonte de seção (`…/politica`): só a seção."""
    origem = urlparse(str(fonte.get("url") or ""))
    secao = origem.path.rstrip("/")
    if not secao:
        return manchetes
    feed_host = (urlparse(str(fonte.get("feed_url") or "")).hostname or "").lower()
    if feed_host != (origem.hostname or "").lower():
        return manchetes
    da_secao = [m for m in manchetes if urlparse(m.url).path.startswith(secao + "/")]
    return da_secao or manchetes


async def _hn(fonte: dict, desde: datetime, limite: int, pontos_min: int) -> list[Manchete]:
    async with httpx.AsyncClient(timeout=_FEED_TIMEOUT) as c:
        ids = (await c.get(f"https://{HN_API}/v0/topstories.json")).json()[:_HN_TOP]
        sem = asyncio.Semaphore(10)

        async def item(i: int) -> dict | None:
            async with sem:
                try:
                    return (await c.get(f"https://{HN_API}/v0/item/{i}.json")).json()
                except Exception:  # noqa: BLE001 — um item ruim não derruba a lista
                    return None

        itens = await asyncio.gather(*(item(i) for i in ids))
    saida: list[Manchete] = []
    for it in itens:
        if not it or it.get("type") != "story" or int(it.get("score") or 0) < pontos_min:
            continue
        quando = datetime.fromtimestamp(int(it.get("time") or 0), tz=timezone.utc)
        if quando < desde:
            continue
        url = it.get("url") or f"https://news.ycombinator.com/item?id={it.get('id')}"
        saida.append(_nova(fonte, _limpo(it.get("title")), url, quando, f"{it.get('score')} pontos no HN"))
    return saida[:limite]


async def _hf(fonte: dict, desde: datetime, limite: int) -> list[Manchete]:
    async with httpx.AsyncClient(timeout=_FEED_TIMEOUT) as c:
        dados = (await c.get(HF_API)).json()
    lista = dados if isinstance(dados, list) else []
    # A API devolve o ÚLTIMO dia que teve papers (no domingo 22/11, o mais novo era
    # de 18/11): a janela é esse dia, não "as últimas 24 h" — senão vem vazio todo
    # fim de semana. `desde` só serve para não repetir um dia já lido.
    datas = [
        _data(d.get("publishedAt") or (d.get("paper") or {}).get("publishedAt")) for d in lista
    ]
    ultimo_dia = max((x.date() for x in datas if x is not None), default=None)
    if ultimo_dia is not None and ultimo_dia < desde.date() - timedelta(days=7):
        return []
    saida: list[Manchete] = []
    for d, quando in zip(lista, datas):
        paper = d.get("paper") or {}
        if quando is not None and ultimo_dia is not None and quando.date() != ultimo_dia:
            continue
        pid = paper.get("id") or ""
        titulo = _limpo(d.get("title") or paper.get("title"))
        if not (pid and titulo):
            continue
        m = _nova(fonte, titulo, f"https://huggingface.co/papers/{pid}", quando, paper.get("summary") or "")
        m.resumo_feed = f"{int(paper.get('upvotes') or 0)} votos. {m.resumo_feed}"[:_RESUMO_MAX]
        saida.append((int(paper.get("upvotes") or 0), m))
    saida.sort(key=lambda x: -x[0])
    return [m for _, m in saida[:limite]]


async def _baixar_feed(url: str) -> bytes:
    host = (urlparse(url).hostname or "").lower()
    if not host or await _host_is_private(host):
        raise ValueError(f"feed com host inválido ou privado: {host!r}")
    async with httpx.AsyncClient(timeout=_FEED_TIMEOUT, follow_redirects=True, headers=headers_for(host)) as c:
        r = await c.get(url)
    if r.status_code != 200:
        raise ValueError(f"feed HTTP {r.status_code}")
    return r.content


def _titulo_do_link(url: str) -> str:
    slug = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
    slug = re.sub(r"\.(s?html?|ghtml|php)$", "", slug)
    texto = slug.replace("-", " ").strip()
    return texto[:1].upper() + texto[1:]


async def _da_pagina(fonte: dict, limite: int) -> list[Manchete]:
    pagina = await fetch_readable(str(fonte.get("url") or ""), max_chars=2000)
    links = getattr(pagina, "links", None) or []
    host = (urlparse(str(fonte.get("url") or "")).hostname or "").lower()
    saida: list[Manchete] = []
    for link in links:
        p = urlparse(link)
        if (p.hostname or "").lower() != host:
            continue
        ultimo = p.path.rstrip("/").rsplit("/", 1)[-1]
        if not (
            _PARECE_MATERIA.search(p.path)
            or ultimo.count("-") >= 4
            or re.search(r"-\d{2,}$", ultimo)  # edição numerada: /the-batch/issue-327/
        ):
            continue
        saida.append(_nova(fonte, _titulo_do_link(link), link, None))
        if len(saida) >= limite:
            break
    return saida


async def coletar_fonte(
    fonte: dict, *, desde: datetime, limite: int, hn_pontos_min: int = 100,
) -> tuple[list[Manchete], str | None]:
    """Manchetes da fonte desde `desde`, as mais novas primeiro, no máximo `limite`."""
    try:
        feed = str(fonte.get("feed_url") or "").strip()
        if feed == "hn:api":
            return await _hn(fonte, desde, limite, hn_pontos_min), None
        if feed == "hf:api":
            return await _hf(fonte, desde, limite), None
        manchetes: list[Manchete] = []
        if feed.startswith("http"):
            manchetes = _filtro_de_secao(parse_feed(await _baixar_feed(feed), fonte), fonte)
        if not manchetes:
            manchetes = await _da_pagina(fonte, limite)
        recentes = [m for m in manchetes if m.publicado_em is None or m.publicado_em >= desde]
        recentes.sort(key=lambda m: (m.publicado_em is None, -(m.publicado_em or desde).timestamp()))
        return recentes[:limite], None
    except Exception as exc:  # noqa: BLE001 — a fonte ruim vira erro, não derruba o job
        logger.info("[noticias] coleta de %s falhou: %s", fonte.get("nome"), exc)
        return [], f"{type(exc).__name__}: {str(exc)[:160]}"


def _url_canonica(url: str) -> str:
    p = urlparse(url)
    return urlunparse((p.scheme, (p.hostname or "").lower(), p.path.rstrip("/"), "", "", ""))


def _titulo_normal(titulo: str) -> str:
    t = unicodedata.normalize("NFKD", titulo.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w\s]", " ", t).split())


def deduplicar(manchetes: list[Manchete], *, limiar: float = 0.85) -> list[Manchete]:
    """Mesma notícia em mais de uma fonte vira uma manchete com `tambem_em`."""
    saida: list[Manchete] = []
    normais: list[str] = []
    canonicas: list[str] = []
    for m in manchetes:
        canon, normal = _url_canonica(m.url), _titulo_normal(m.titulo)
        igual = None
        for i, s in enumerate(saida):
            if canon == canonicas[i] or (
                normal and difflib.SequenceMatcher(None, normal, normais[i]).ratio() >= limiar
            ):
                igual = s
                break
        if igual is None:
            saida.append(m)
            normais.append(normal)
            canonicas.append(canon)
        elif m.fonte_nome != igual.fonte_nome and m.fonte_nome not in igual.tambem_em:
            igual.tambem_em.append(m.fonte_nome)
    return saida
