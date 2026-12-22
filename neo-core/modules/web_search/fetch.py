"""``web_fetch`` — baixa uma URL pública e extrai texto legível (trafilatura/pypdf).

Guard SSRF in-code (o neo-core não está atrás do workbench-proxy): antes de CADA
GET (inclusive redirects) o host é resolvido e QUALQUER IP privado/loopback/
link-local/reservado é recusado com ``blocked_private``. Política "internet sim,
LAN não". Ver docs/web-search-deep-research-plan.md §3.3/§8.

PDF é cidadão de primeira classe (docs/deep-research-v2-plan.md §12.3): a fonte
primária brasileira mora em repositório institucional, que serve
``bitstream/*.pdf`` — sem isso, metade das fontes tier 1 de uma pesquisa
acadêmica morre em ``fetch_failed``.
"""

from __future__ import annotations

import asyncio
import html as html_lib
import ipaddress
import json
import logging
import re
import threading
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urldefrag, urljoin, urlparse

import httpx

from modules.web_search.blocking import classify

logger = logging.getLogger(__name__)

def _contato_wikimedia() -> str:
    try:
        from shared.config import get_settings

        return get_settings().neo_wikimedia_contact or ""
    except Exception:  # noqa: BLE001 — sem config: UA sem contato
        return ""


def wikimedia_user_agent(contact: str | None = None) -> str:
    """UA da política da Wikimedia (nome/versão + contato + lib), num lugar só.

    O contato é do dono (``NEO_WIKIMEDIA_CONTACT``, D4). Havia dois UAs: o da
    composição levava o contato e o do ``web_fetch``/conferência de formato não;
    sem contato o ``upload.wikimedia.org`` dá 429 ao IP da VPS (01/12, E2E
    365dd42c) e o arquivo do Commons sai "não conferido".
    """
    if contact is None:
        contact = _contato_wikimedia()
    return f"NeoAssistant/1.0 ({(contact or '').strip() or 'personal assistant'}) python-httpx"


USER_AGENT = wikimedia_user_agent("")

# ── Perfil de headers ────────────────────────────────────────────────────────
#
# O UA acima se identifica como robô, e era o ÚNICO que saía daqui. Isso não é
# neutro: WAF de CDN bloqueia na hora, e o custo não fica no fetch — ele
# cascateia, porque toda página recusada vira tentativa de navegador, que é o
# caminho caro (na sessão 8c449cb8 virou um job de 570s que terminou em nada).
#
# Medido em 2026-09-20, da VPS, contra a página de dados abertos do portal de dados:
#
#     UA de bot            → 403 (0 KB)
#     headers coerentes    → 200 (230 KB)
#
# O que destrava não é o User-Agent sozinho — é o CONJUNTO. Testei header a
# header contra o CDN do portal de dados e nenhum isolado passa; só o conjunto completo.
# WAF pontua coerência: um Chrome que não manda `Sec-Fetch-*` nem
# `Accept-Language` não é um Chrome.
_BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36"
)
_BROWSER_HEADERS = {
    "User-Agent": _BROWSER_UA,
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
}
_BOT_ACCEPT_LANGUAGE = "pt-BR,pt;q=0.9,en;q=0.6"

# Hosts cuja política de uso EXIGE identificação. Medido: os dois perfis dão 200
# na Wikipédia, então isto não é necessidade técnica — é cumprir a regra deles
# onde ela existe. Em todo o resto, o perfil de navegador.
_POLICY_UA_SUFFIXES = (
    "wikipedia.org", "wikimedia.org", "wikidata.org", "wiktionary.org",
    "wikisource.org", "wikibooks.org", "wikiquote.org", "wikinews.org",
    "wikiversity.org", "wikivoyage.org", "mediawiki.org",
)


def headers_for(host: str) -> dict[str, str]:
    """Perfil de headers do host: identificado onde a política pede, navegador no resto."""
    h = (host or "").lower().rstrip(".")
    if any(h == suf or h.endswith("." + suf) for suf in _POLICY_UA_SUFFIXES):
        return {"User-Agent": wikimedia_user_agent(), "Accept-Language": _BOT_ACCEPT_LANGUAGE}
    return dict(_BROWSER_HEADERS)
_MAX_REDIRECTS = 3
_MIN_EXTRACTED_CHARS = 200
_FETCH_TIMEOUT = 15.0
_MAX_BODY_BYTES = 3_000_000  # 3MB de HTML é mais que suficiente p/ extração
_MAX_PDF_BYTES = 15_000_000  # papers passam de 3MB; PDF gigante é digitalização
_MAX_PDF_PAGES = 40  # tese inteira não cabe no contexto — as primeiras bastam


@dataclass
class FetchedPage:
    title: str
    text: str
    truncated: bool
    url: str
    #: Endereços da página (mídia primeiro, depois o mesmo site, depois o resto),
    #: absolutos e sem repetição. O texto extraído não traz endereço nenhum, e
    #: sem eles o cérebro ia raspar o HTML no sandbox com curl + grep para
    #: achar a próxima página (session-a20f4722, 3 rodadas).
    links: list[str] = field(default_factory=list)
    #: Tabelas de DADOS da página em texto, uma string por tabela (ver
    #: `_tabelas_sync`). O trafilatura descarta tabela com muito link, e é assim
    #: que vêm as listas da Wikipédia: sem elas o cérebro raspava o wikitext com
    #: regex no sandbox (24 das 29 rodadas da session-607c5313).
    tabelas: list[str] = field(default_factory=list)
    #: O tamanho que a PRÓPRIA página declara para a matéria (``wordCount`` do
    #: JSON-LD, ou as palavras do ``articleBody``). É a régua do detector de
    #: completude (`modules/web_search/vias.py`): extraído bem abaixo disso é
    #: matéria cortada por paywall. ``None`` quando a página não declara.
    palavras_declaradas: int | None = None
    #: Por que esta página parece a CASCA de uma página que o JavaScript preenche
    #: (``sinal_de_casca``), ou ``None``. Quem decide subir para o render é o
    #: ``web_fetch`` (docs/leitura-de-pagina-render-plan.md G2).
    casca: str | None = None


@dataclass
class FetchError:
    """Falha de fetch, classificada pelo que ela PEDE como próximo passo.

    - ``blocked_origin``  o site recusou esta origem (anti-bot) → trocar de
                          origem (navegador do usuário) muda o resultado.
    - ``js_required``     veio HTML, mas o conteúdo depende de JS → navegador
                          resolve, a origem não é o problema.
    - ``not_found``       a URL está errada → NÃO escalar, procurar a certa.
    - ``transient``       5xx/timeout → retry, e só.
    - ``blocked_private`` guard de SSRF.
    - ``fetch_failed``    o resto.

    Só ``blocked_origin`` e ``js_required`` sobem a escada de navegador. Essa
    distinção é o ponto: escalar num 404 queima minutos por uma página que não
    existe.
    """

    error: str
    message: str


async def _host_addresses(host: str) -> tuple[str, ...]:
    """Endereços validados pelo guard de rede, também usados em downloads fixados por IP."""
    try:
        return (str(ipaddress.ip_address(host)),)
    except ValueError:
        pass
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None)
    except OSError:
        return ()
    return tuple(dict.fromkeys(str(info[4][0]).split("%", 1)[0] for info in infos))


def _address_is_private(addr: str) -> bool:
    ip = ipaddress.ip_address(addr)
    return not ip.is_global or ip.is_multicast


async def _host_is_private(host: str) -> bool:
    """Resolve o host e retorna True se QUALQUER IP for privado/local/etc."""
    return any(_address_is_private(addr) for addr in await _host_addresses(host))


# trafilatura/htmldate rodam sobre lxml (extensão C) e NÃO são seguros quando
# várias threads extraem ao mesmo tempo: com o pool de fetch em paralelo isso
# corrompeu o heap ("double free or corruption") e MATOU o processo do neo-core
# em produção — o container ficava de pé com o uvicorn morto. A extração custa
# milissegundos perto do I/O de rede, então serializar não pesa na latência.
_EXTRACT_LOCK = threading.Lock()


#: Metas que apontam a MÍDIA da página (o som de um botão, o vídeo de um post).
_MIDIA_META = ("og:audio", "og:audio:url", "og:audio:secure_url", "og:video",
               "og:video:url", "og:video:secure_url", "twitter:player:stream")


def _links_sync(html: str, base_url: str, limite: int) -> list[str]:
    """Os endereços da página, absolutos: mídia, conteúdo do mesmo site, conteúdo
    de fora e, por último, os menus.

    Os menus (``<nav>``, ``<header>``, ``<footer>``) vão para o fim porque se repetem
    em toda página do site e comiam o teto: na busca do myinstants eram os 23
    primeiros links, e os resultados vinham depois. Roda dentro do
    ``_EXTRACT_LOCK`` (lxml, ver acima). Fica de fora o que não é endereço
    navegável: âncora da própria página, ``javascript:``, ``mailto:``.
    """
    if limite <= 0:
        return []
    import lxml.html

    try:
        doc = lxml.html.fromstring(html)
    except Exception:  # noqa: BLE001 — HTML que o lxml não engole fica sem links
        return []
    proprio = urldefrag(base_url)[0]
    host = (urlparse(base_url).hostname or "").lower()
    midia: list[str] = []
    mesmo_site: list[str] = []
    outros: list[str] = []
    menus: list[str] = []
    vistos: set[str] = set()

    def _guardar(bruto: str | None, destino: list[str] | None) -> None:
        bruto = (bruto or "").strip()
        if not bruto or bruto.startswith(("#", "javascript:", "mailto:", "tel:", "data:")):
            return
        absoluto = urldefrag(urljoin(base_url, bruto))[0]
        if urlparse(absoluto).scheme not in ("http", "https") or absoluto == proprio:
            return
        if absoluto in vistos:
            return
        vistos.add(absoluto)
        if destino is None:
            destino = mesmo_site if (urlparse(absoluto).hostname or "").lower() == host else outros
        destino.append(absoluto)

    for meta in doc.iter("meta"):
        nome = (meta.get("property") or meta.get("name") or "").lower()
        if nome in _MIDIA_META:
            _guardar(meta.get("content"), midia)
    for tag in ("audio", "video", "source"):
        for el in doc.iter(tag):
            _guardar(el.get("src"), midia)
    for a in doc.iter("a"):
        no_menu = next(a.iterancestors("nav", "header", "footer"), None) is not None
        _guardar(a.get("href"), menus if no_menu else None)
    return (midia + mesmo_site + outros + menus)[:limite]


def _extract_sync(html: str, base_url: str = "", links_max: int = 0) -> tuple[str, str, list[str]]:
    """(title, text, links) via trafilatura + lxml — síncrono, roda em to_thread (serializado)."""
    import trafilatura

    with _EXTRACT_LOCK:
        text = trafilatura.extract(html, include_comments=False, include_tables=True) or ""
        title = ""
        try:
            meta = trafilatura.extract_metadata(html)
            if meta is not None:
                title = meta.title or ""
        except Exception:  # noqa: BLE001
            title = ""
        links = _links_sync(html, base_url, links_max) if base_url else []
    return title, text, links


# ── Texto visível (página renderizada) ───────────────────────────────────────
#
# O trafilatura procura a MATÉRIA e joga fora o resto. Numa página que precisou
# de render isso apaga justamente os dados: no PortWatch renderizado (26/11) ele
# manteve a prosa e perdeu "91.5", "What changed" e "Efforts tracked". Página
# renderizada é painel ou aplicação, então a leitura é o texto visível inteiro,
# na ordem, com quebra de linha nos blocos.

_SEM_TEXTO = frozenset({
    "script", "style", "noscript", "template", "svg", "head", "iframe", "object",
    "canvas", "math", "video", "audio", "picture", "map",
})
_BLOCOS = frozenset({
    "address", "article", "aside", "blockquote", "body", "br", "caption", "dd", "details",
    "dialog", "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1",
    "h2", "h3", "h4", "h5", "h6", "header", "hgroup", "hr", "li", "main", "nav", "ol", "p",
    "pre", "section", "summary", "table", "tbody", "tfoot", "thead", "tr", "ul", "html",
})
#: Elementos de frase: o texto continua colado ("<b>Leo</b>nida"). Os outros
#: (span, button, elemento próprio da página) ganham um espaço, senão o
#: "Playable" de um <span> grudava no "Furthest milestone" do vizinho.
_FRASE = frozenset({
    "a", "abbr", "b", "bdi", "bdo", "cite", "code", "data", "del", "dfn", "em", "i", "ins",
    "kbd", "mark", "q", "s", "samp", "small", "strong", "sub", "sup", "time", "u", "var", "wbr",
})
_CELULAS = frozenset({"td", "th"})
#: Fronteira de elemento de frase, resolvida depois de juntar o texto (`_colar`).
_FRONTEIRA = "\x00"
_RE_FRONTEIRA = re.compile(f"{_FRONTEIRA}+")


def _colar(texto: str) -> str:
    """Resolve as fronteiras de <b>/<small>/<a>: cola a palavra ("<b>Leo</b>nida"),
    mas separa rótulo e valor ("<b>Playable</b><small>Furthest…", "<b>3</b><small>dias")."""

    def troca(m: re.Match) -> str:
        antes = texto[m.start() - 1] if m.start() > 0 else ""
        depois = texto[m.end()] if m.end() < len(texto) else ""
        if not antes.strip() or not depois.strip():
            return ""
        separa = depois.isupper() or ((antes.isdigit() or antes in "%)]") and depois.isalpha())
        return " " if separa else ""

    return _RE_FRONTEIRA.sub(troca, texto)


def _escondido(el: Any) -> bool:
    if el.get("hidden") is not None or (el.get("aria-hidden") or "").lower() == "true":
        return True
    estilo = (el.get("style") or "").replace(" ", "").lower()
    return "display:none" in estilo or "visibility:hidden" in estilo


def _texto_visivel_sync(html: str) -> str:
    """O texto que aparece na página, na ordem do DOM. Sem trafilatura, sem LLM."""
    import lxml.html

    try:
        raiz = lxml.html.document_fromstring(html)
    except Exception:  # noqa: BLE001 — DOM ilegível: sem texto
        return ""
    return _texto_visivel_da_arvore(raiz)


def _texto_visivel_da_arvore(raiz: Any) -> str:
    partes: list[str] = []
    # Pilha em vez de recursão: DOM de aplicação passa fácil de mil níveis.
    pilha: list[tuple[Any, bool]] = [(raiz, False)]
    while pilha:
        el, fechando = pilha.pop()
        tag = el.tag.lower() if isinstance(el.tag, str) else ""
        if fechando:
            partes.append("\n" if tag in _BLOCOS else (_FRONTEIRA if tag in _FRASE else " "))
            if el.tail:
                partes.append(el.tail)
            continue
        if not tag or tag in _SEM_TEXTO or _escondido(el):
            # Comentário, script ou escondido: o texto dele não conta; o que vem
            # DEPOIS dele (o tail) é do pai e conta.
            if el.tail:
                partes.append(el.tail)
            continue
        partes.append("\n" if tag in _BLOCOS else (" | " if tag in _CELULAS else (_FRONTEIRA if tag in _FRASE else " ")))
        if el.text:
            partes.append(el.text)
        pilha.append((el, True))
        pilha.extend((filho, False) for filho in reversed(el))
    texto = _colar("".join(partes))
    linhas = []
    for linha in texto.splitlines():
        linha = re.sub(r"\s+", " ", linha).strip().strip("|").strip()
        if linha:
            linhas.append(linha)
    return "\n".join(linhas)


def _dom_sync(html: str, url: str, links_max: int) -> tuple[str, str, list[str]]:
    """(título, texto visível, links) do DOM, dentro do ``_EXTRACT_LOCK`` (lxml)."""
    import lxml.html

    with _EXTRACT_LOCK:
        texto = _texto_visivel_sync(html)
        try:
            titulo = lxml.html.document_fromstring(html).findtext(".//title") or ""
        except Exception:  # noqa: BLE001
            titulo = ""
        links = _links_sync(html, url, links_max) if url else []
    return re.sub(r"\s+", " ", titulo).strip(), texto, links


#: Elementos que ficam vazios por natureza (mídia, campo, ícone): não contam como lugar
#: que o JavaScript vai preencher.
_VAZIO_POR_NATUREZA = frozenset({
    "script", "style", "svg", "img", "input", "iframe", "canvas", "video", "audio", "source",
    "link", "meta", "br", "hr", "path", "use", "template", "textarea", "select", "option",
    "picture", "noscript", "object", "embed", "g", "button",
})
_MIDIA_DENTRO = frozenset({"img", "svg", "video", "canvas", "picture", "iframe", "input", "button"})


_RE_SCRIPT_PROPRIO = re.compile(r"<script\b[^>]*\b(src\s*=|type\s*=\s*[\"']?module)", re.I)


def _sinal_sync(html: str, max_texto: int) -> tuple[int, bool, int]:
    """(elementos com ``id`` sem texto nem mídia, script próprio, caracteres de texto visível).

    Texto visível acima de ``max_texto`` já decide (não é casca): os vazios nem são contados.
    """
    import lxml.html

    script = bool(_RE_SCRIPT_PROPRIO.search(html))
    with _EXTRACT_LOCK:
        try:
            raiz = lxml.html.document_fromstring(html)
        except Exception:  # noqa: BLE001
            return 0, script, 0
        visivel = len(_texto_visivel_da_arvore(raiz))
        if visivel > max_texto:
            return 0, script, visivel
        vazios = 0
        for el in raiz.iter():
            if not isinstance(el.tag, str) or el.get("id") is None:
                continue
            if el.tag.lower() in _VAZIO_POR_NATUREZA:
                continue
            if (el.text_content() or "").strip():
                continue
            if any(isinstance(f.tag, str) and f.tag.lower() in _MIDIA_DENTRO for f in el.iterdescendants()):
                continue
            vazios += 1
    return vazios, script, visivel


def sinal_de_casca(html: str, aj: Any) -> str | None:
    """Por que a página parece a CASCA de uma página que o JavaScript preenche, ou ``None``.

    Regra de código, sem LLM (docs/leitura-de-pagina-render-plan.md G2): pouco texto na
    página inteira, muitos lugares com ``id`` e nada dentro, e script próprio. A casca do
    PortWatch tinha 2.200 caracteres visíveis (passava do piso de 200 do ``js_required``),
    30 lugares vazios e nenhum número.

    Medido em 54 páginas que o Neo leu em produção (26/11): os vazios sozinhos não servem
    (UOL 136, Folha 26, G1 24, Wikipédia 36, todas servidas inteiras). O que separa é o
    texto visível: as notícias têm 5 a 18 mil caracteres. Com a regra, só o PortWatch.
    """
    if aj.casca_exige_script and not _RE_SCRIPT_PROPRIO.search(html):
        return None
    vazios, script, visivel = _sinal_sync(html, aj.casca_max_texto)
    if visivel > aj.casca_max_texto or vazios < aj.casca_min_vazios:
        return None
    return f"{visivel} caracteres visíveis e {vazios} lugares vazios que o JavaScript preenche"


async def _casca(html: str, url: str, texto_extraido: str) -> str | None:
    """``sinal_de_casca`` com o ajuste do neo.toml; desligado ou com erro, ``None``.

    A matéria extraída já passando do teto decide sem parse: o sinal custava 382 ms por
    página no corpus de 26/11, e quase toda página que o Neo lê é assim.
    """
    try:
        from shared.ajustes import ajustes

        aj = ajustes().web.render
        if not (aj.ligado and aj.casca_sobe) or len(texto_extraido or "") > aj.casca_max_texto:
            return None
        return await asyncio.to_thread(sinal_de_casca, html, aj)
    except Exception as e:  # noqa: BLE001 — sinal é otimização: sem ele, como era antes
        logger.warning("[web_fetch] sinal de casca falhou para %s: %s", url, e)
        return None


async def page_from_dom(html: str, url: str, *, max_chars: int) -> FetchedPage | FetchError:
    """A página a partir do DOM renderizado: texto visível + links + tabelas."""
    try:
        titulo, texto, links = await asyncio.to_thread(_dom_sync, html, url, _links_max())
    except Exception as e:  # noqa: BLE001
        logger.warning("[web_fetch] DOM renderizado ilegível para %s: %s", url, e)
        return FetchError("fetch_failed", f"DOM renderizado ilegível: {e}")
    if len(texto.strip()) < _MIN_EXTRACTED_CHARS:
        return FetchError(
            "js_required",
            "Nem depois do JavaScript a página mostrou texto (pode exigir login ou interação).",
        )
    tabelas: list[str] = []
    limite = _tabelas_max()
    if limite > 0:
        try:
            tabelas = await asyncio.to_thread(_extract_tables_sync, html, limite, texto)
        except Exception as e:  # noqa: BLE001
            logger.warning("[web_fetch] tabelas do DOM falharam para %s: %s", url, e)
    return FetchedPage(
        title=titulo or (urlparse(url).hostname or ""), text=texto[:max_chars],
        truncated=len(texto) > max_chars, url=url, links=links, tabelas=tabelas,
    )


def _links_max() -> int:
    """``[web] links_max`` do neo.toml."""
    try:
        from shared.ajustes import ajustes

        return ajustes().web.links_max
    except Exception:  # noqa: BLE001 — ajuste ilegível: sem links, como antes
        return 0


def _tabelas_max() -> int:
    """``[web] tabelas_max`` do neo.toml."""
    try:
        from shared.ajustes import ajustes

        return ajustes().web.tabelas_max
    except Exception:  # noqa: BLE001 — ajuste ilegível: sem tabelas, como antes
        return 0


#: Tabela que é navegação ou aviso, não dado: as caixas "veja também" da
#: Wikipédia (navbox, sidebar) e as de manutenção (ambox, mbox, metadata).
_TABELA_NAO_E_DADO = ("navbox", "sidebar", "metadata", "ambox", "mbox", "toc")

#: O que some de dentro da célula: nota de rodapé ("[1]"), CSS/JS embutido e a
#: chave de ordenação escondida que a Wikipédia põe antes do número.
_LIXO_DA_CELULA = (
    ".//sup[contains(@class,'reference')] | .//style | .//script"
    " | .//*[contains(translate(@style,' ',''),'display:none')]"
    " | .//*[contains(@class,'sortkey')]"
)


def _linhas_da_tabela(tabela) -> list[list[str]]:
    """As linhas da tabela como listas de células já limpas; sem as colunas vazias."""
    linhas: list[list[str]] = []
    for tr in tabela.xpath("./tr | ./thead/tr | ./tbody/tr | ./tfoot/tr"):
        celulas = []
        for cel in tr.xpath("./th | ./td"):
            for lixo in cel.xpath(_LIXO_DA_CELULA):
                lixo.drop_tree()
            celulas.append(" ".join(cel.text_content().split()).replace("|", "/"))
        if any(celulas):
            linhas.append(celulas)
    largura = max((len(l) for l in linhas), default=0)
    # Coluna vazia em toda linha (a da setinha de "subiu/desceu", que é imagem)
    # só ocupa espaço.
    vazias = {
        i for i in range(largura)
        if all(i >= len(l) or not l[i] for l in linhas)
    }
    return [[c for i, c in enumerate(l) if i not in vazias] for l in linhas]


def _linhas_com_dado(linhas: list[list[str]]) -> int:
    """Quantas linhas, fora o cabeçalho, têm letra ou número em alguma célula.

    O player do winhistory.de (os sons do Windows) é uma tabela por som com
    "Streaming | MP3 | Wave" em cima e só ícones embaixo: 19 delas, nenhum dado.
    """
    return sum(
        1 for l in linhas[1:] if any(any(ch.isalnum() for ch in c) for c in l)
    )


def _ja_esta_no_texto(linhas: list[list[str]], texto_normalizado: str) -> bool:
    """O trafilatura já pôs esta tabela no texto? Então ela não entra de novo.

    Ele guarda a tabela com pouco link (as da lista de área da Wikipédia) e
    descarta a com muito link (a de população). Só a descartada precisa vir
    aqui; a guardada aparece com um ``max_chars`` maior, e repetir gastaria
    contexto. A amostra são células curtas (nome, número) do começo e do fim da
    tabela: as longas mudam de formato entre os dois extratores (nota de
    rodapé, espaço), e o fim pega tabela guardada só pela metade.
    """
    corpo = linhas[1:]
    amostra = {
        c for l in corpo[:3] + corpo[-3:] for c in l if 3 <= len(c) <= 40
    }
    if not amostra:
        return False
    presentes = sum(1 for c in amostra if c in texto_normalizado)
    return presentes >= max(1, int(len(amostra) * 0.8))


def _tabelas_sync(html: str, limite: int, texto: str = "") -> list[str]:
    """As tabelas de DADOS da página em texto, até ``limite`` caracteres no total.

    Uma string por tabela: a legenda, quantas linhas tem, e cada linha com as
    células separadas por ``|``. Fica de fora a tabela que é navegação ou aviso
    (`_TABELA_NAO_E_DADO`), a de layout (tabela dentro de tabela), a de menos
    de 2 linhas × 2 colunas, a sem dado fora do cabeçalho (só ícone), a repetida
    e a que o trafilatura já pôs no ``texto`` (o texto
    INTEIRO, antes do corte do ``max_chars``). Tabela que não cabe inteira avisa
    quantas linhas ficaram de fora.

    Não toma o ``_EXTRACT_LOCK``: quem chama é que segura (ver
    `_extract_tables_sync`), como no `_links_sync`.
    """
    if limite <= 0 or "<table" not in html.lower():
        return []
    import lxml.html

    try:
        doc = lxml.html.fromstring(html)
    except Exception:  # noqa: BLE001 — HTML que o lxml não engole fica sem tabelas
        return []
    blocos: list[str] = []
    usado = 0
    sobraram = 0
    esgotou = False
    texto_normalizado = " ".join((texto or "").split())
    vistas: set[str] = set()
    for tabela in doc.iter("table"):
        classe = (tabela.get("class") or "").lower()
        if any(c in classe for c in _TABELA_NAO_E_DADO):
            continue
        if (tabela.get("role") or "").lower() in ("presentation", "navigation"):
            continue
        if tabela.xpath(".//table") or next(tabela.iterancestors("table"), None) is not None:
            continue
        if next(tabela.iterancestors("nav", "header", "footer"), None) is not None:
            continue
        legenda_el = tabela.find("caption")
        legenda = " ".join(legenda_el.text_content().split()) if legenda_el is not None else ""
        linhas = _linhas_da_tabela(tabela)
        if len(linhas) < 2 or max(len(l) for l in linhas) < 2:
            continue
        if not _linhas_com_dado(linhas):
            continue
        assinatura = "\n".join(" | ".join(l) for l in linhas)
        if assinatura in vistas:
            continue
        vistas.add(assinatura)
        if texto_normalizado and _ja_esta_no_texto(linhas, texto_normalizado):
            continue
        if esgotou:
            sobraram += 1
            continue
        cabeca = f"Tabela {len(blocos) + 1}" + (f" ({legenda})" if legenda else "")
        cabeca += f" — {len(linhas)} linhas:"
        partes = [cabeca]
        gasto = len(cabeca) + 1
        cabe = 0
        for linha in linhas:
            texto_linha = " | ".join(linha)
            if usado + gasto + len(texto_linha) + 1 > limite:
                break
            partes.append(texto_linha)
            gasto += len(texto_linha) + 1
            cabe += 1
        # Cabeçalho sem nenhuma linha de dado não diz nada: a tabela conta
        # como "não coube", e a partir da primeira cortada o teto acabou.
        if cabe < 2:
            esgotou = True
            sobraram += 1
            continue
        usado += gasto
        if cabe < len(linhas):
            esgotou = True
            partes.append(f"(… mais {len(linhas) - cabe} linhas desta tabela não couberam)")
        blocos.append("\n".join(partes))
    if sobraram and blocos:
        blocos[-1] += f"\n(+ {sobraram} tabela(s) da página não couberam)"
    return blocos


def _extract_tables_sync(html: str, limite: int, texto: str = "") -> list[str]:
    """`_tabelas_sync` dentro do ``_EXTRACT_LOCK`` (lxml, ver acima). Roda em to_thread."""
    with _EXTRACT_LOCK:
        return _tabelas_sync(html, limite, texto)


# ── Corpo estruturado (docs/noticias-plan.md §6) ────────────────────────────
#
# Site de notícia manda a matéria INTEIRA dentro de um JSON da página, para o
# Google indexar: ``articleBody`` no JSON-LD, ou o estado do Next.js no
# ``__NEXT_DATA__``. Quando o trafilatura não acha o corpo no HTML (a página
# monta o texto por JS), ele ainda está ali. Medido da VPS em 21/11: o JOTA dava
# 38 palavras pelo trafilatura e 1.129 no ``__NEXT_DATA__``.

_LD_JSON_RE = re.compile(
    r"<script[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.S | re.I
)
_NEXT_DATA_RE = re.compile(r"<script[^>]*id=[\"']__NEXT_DATA__[\"'][^>]*>(.*?)</script>", re.S | re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_TIPOS_DE_MATERIA = ("Article", "NewsArticle", "ReportageNewsArticle", "BlogPosting", "AnalysisNewsArticle")
#: String do ``__NEXT_DATA__`` com menos que isto não é corpo de matéria.
_NEXT_MIN_PALAVRAS = 300


def _percorrer(obj: Any):
    """Todo dict dentro de ``obj`` (JSON já carregado), em profundidade."""
    pilha = [obj]
    while pilha:
        atual = pilha.pop()
        if isinstance(atual, dict):
            yield atual
            pilha.extend(atual.values())
        elif isinstance(atual, list):
            pilha.extend(atual)


def _strings(obj: Any):
    pilha = [obj]
    while pilha:
        atual = pilha.pop()
        if isinstance(atual, str):
            yield atual
        elif isinstance(atual, dict):
            pilha.extend(atual.values())
        elif isinstance(atual, list):
            pilha.extend(atual)


def _sem_tags(texto: str) -> str:
    limpo = html_lib.unescape(_TAG_RE.sub(" ", texto))
    paragrafos = [" ".join(p.split()) for p in re.split(r"\n\s*\n", limpo)]
    return "\n\n".join(p for p in paragrafos if p)


def _corpo_estruturado(html: str, titulo: str) -> tuple[str, int | None]:
    """``(corpo, palavras_declaradas)`` lidos do JSON da página; ``("", None)`` se não houver.

    Pura e sem exceção: página estranha devolve vazio, e o ``fetch_readable``
    segue com o que o trafilatura achou.
    """
    try:
        candidatos: list[str] = []
        declaradas: int | None = None
        for bloco in _LD_JSON_RE.findall(html or ""):
            try:
                dado = json.loads(bloco.strip())
            except ValueError:
                continue
            for d in _percorrer(dado):
                tipo = d.get("@type")
                tipos = tipo if isinstance(tipo, list) else [tipo]
                if not any(str(t) in _TIPOS_DE_MATERIA for t in tipos):
                    continue
                corpo = d.get("articleBody")
                if isinstance(corpo, str) and corpo.strip():
                    candidatos.append(_sem_tags(corpo))
                    declaradas = declaradas or len(candidatos[-1].split())
                contagem = d.get("wordCount")
                if isinstance(contagem, int) or (isinstance(contagem, str) and contagem.strip().isdigit()):
                    declaradas = int(contagem)

        m = _NEXT_DATA_RE.search(html or "")
        if m:
            try:
                dado = json.loads(m.group(1))
            except ValueError:
                dado = None
            palavras_titulo = {
                p for p in re.findall(r"\w+", (titulo or "").lower()) if len(p) >= 5
            }
            melhor = ""
            for s in _strings(dado):
                if len(s) < 1500:  # ~300 palavras: barato descartar antes de limpar
                    continue
                limpo = _sem_tags(s)
                if len(limpo.split()) < _NEXT_MIN_PALAVRAS:
                    continue
                baixo = limpo.lower()
                if sum(1 for p in palavras_titulo if p in baixo) < 2:
                    continue
                if len(limpo) > len(melhor):
                    melhor = limpo
            if melhor:
                candidatos.append(melhor)

        if not candidatos:
            return "", declaradas
        return max(candidatos, key=len), declaradas
    except Exception:  # noqa: BLE001 — extra: nunca derruba a leitura
        return "", None


def _estruturado_ligado() -> bool:
    """``[web] extrator_estruturado`` do neo.toml."""
    try:
        from shared.ajustes import ajustes

        return ajustes().web.extrator_estruturado
    except Exception:  # noqa: BLE001 — ajuste ilegível: desligado, como antes
        return False


def _estruturado_min() -> int:
    """``[web] estruturado_min_palavras`` do neo.toml."""
    try:
        from shared.ajustes import ajustes

        return ajustes().web.estruturado_min_palavras
    except Exception:  # noqa: BLE001
        return 150


def _extract_pdf_sync(data: bytes) -> tuple[str, str]:
    """(title, text) de um PDF via pypdf — síncrono, roda em to_thread."""
    import io

    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    parts: list[str] = []
    for page in reader.pages[:_MAX_PDF_PAGES]:
        try:
            parts.append(page.extract_text() or "")
        except Exception:  # noqa: BLE001 — página quebrada não derruba o documento
            continue
    title = ""
    try:
        title = (reader.metadata or {}).get("/Title") or ""
    except Exception:  # noqa: BLE001
        title = ""
    return str(title).strip(), "\n".join(p.strip() for p in parts if p.strip())


def _looks_like_pdf(content_type: str, url: str, body: bytes) -> bool:
    if "application/pdf" in content_type or "application/x-pdf" in content_type:
        return True
    if body[:5] == b"%PDF-":  # servidor mentindo no content-type (comum em repositórios)
        return True
    return url.lower().split("?")[0].endswith(".pdf")


async def fetch_readable(url: str, *, max_chars: int = 8000) -> FetchedPage | FetchError:
    """GET com até 3 redirects manuais, SSRF guard por hop, extração de texto."""
    current = url
    for _hop in range(_MAX_REDIRECTS + 1):
        parsed = urlparse(current)
        if parsed.scheme not in ("http", "https"):
            return FetchError("fetch_failed", f"Esquema não suportado: {parsed.scheme or '(vazio)'}")
        host = parsed.hostname or ""
        if not host:
            return FetchError("fetch_failed", "URL sem host.")
        if await _host_is_private(host):
            return FetchError(
                "blocked_private",
                f"Host '{host}' resolve para IP privado/local — acesso bloqueado (SSRF guard).",
            )
        try:
            async with httpx.AsyncClient(
                follow_redirects=False,
                timeout=_FETCH_TIMEOUT,
                headers=headers_for(host),
            ) as client:
                resp = await client.get(current)
        except httpx.TimeoutException as e:
            # Timeout é transitório, não bloqueio: trocar de navegador não
            # acelera um servidor lento.
            return FetchError("transient", f"Tempo esgotado ao buscar {current}: {e}")
        except httpx.HTTPError as e:
            return FetchError("fetch_failed", f"Falha no GET: {e}")

        if resp.status_code in (301, 302, 303, 307, 308):
            location = resp.headers.get("location")
            if not location:
                return FetchError("fetch_failed", f"Redirect {resp.status_code} sem Location.")
            current = urljoin(current, location)
            continue

        content_type = (resp.headers.get("content-type") or "").lower()
        raw_body = resp.content

        # Classifica ANTES de tentar extrair: um 403 do WAF e um 200 com
        # interstitial do Cloudflare são a mesma coisa para quem decide o
        # próximo passo, e nenhum dos dois tem conteúdo para extrair.
        problema = classify(
            status=resp.status_code, headers=dict(resp.headers), body=raw_body
        )
        if problema is not None:
            codigo, mensagem = problema
            logger.info("[web_fetch] %s em %s — %s", codigo, current, mensagem[:120])
            return FetchError(codigo, f"{mensagem} (url: {current})")

        if _looks_like_pdf(content_type, current, raw_body):
            try:
                title, text = await asyncio.to_thread(
                    _extract_pdf_sync, raw_body[:_MAX_PDF_BYTES]
                )
            except Exception as e:  # noqa: BLE001
                logger.warning("[web_fetch] PDF ilegível em %s: %s", current, e)
                return FetchError("fetch_failed", f"PDF ilegível: {e}")
            if len(text.strip()) < _MIN_EXTRACTED_CHARS:
                # PDF de digitalização (imagem) — sem OCR não há texto a extrair.
                return FetchError(
                    "js_required",
                    "PDF sem camada de texto (provável digitalização). Tente outra fonte.",
                )
            return FetchedPage(
                title=title or (parsed.hostname or ""),
                text=text[:max_chars],
                truncated=len(text) > max_chars,
                url=current,
            )

        body = raw_body[:_MAX_BODY_BYTES]

        if "text/plain" in content_type:
            text = body.decode(resp.encoding or "utf-8", errors="replace")
            truncated = len(text) > max_chars
            return FetchedPage(
                title=parsed.hostname or "", text=text[:max_chars], truncated=truncated, url=current
            )
        if "html" not in content_type and "xml" not in content_type:
            # Não é página: é ARQUIVO. Distinguir importa porque a saída é
            # outra — o `web_fetch` extrai texto, e o que se faz com um .zip é
            # baixar. Enquanto isso era `fetch_failed`, o modelo lia "falhou" e
            # ia tentar navegador, que é o pior jeito de pegar um binário (cai
            # na pasta de downloads, sem bytes na mão, com nome imprevisível).
            tamanho = resp.headers.get("content-length")
            quanto = f" (~{int(tamanho) // 1024} KB)" if (tamanho or "").isdigit() else ""
            return FetchError(
                "download",
                f"Esta URL não é uma página: é um arquivo {content_type or '(tipo desconhecido)'}"
                f"{quanto}, e ele está ACESSÍVEL (HTTP {resp.status_code}) — não há bloqueio "
                "aqui. `web_fetch` só extrai texto de página. Para pegar o arquivo, baixe-o no "
                "sandbox com `neo_bash` (curl) e trate de lá; se o usuário quiser o arquivo no "
                "disco dele, publique com `file_save` e entregue com `save_generated_file`. "
                "NÃO use navegador para isto.",
            )

        html = body.decode(resp.encoding or "utf-8", errors="replace")
        try:
            title, text, links = await asyncio.to_thread(
                _extract_sync, html, current, _links_max()
            )
        except Exception as e:  # noqa: BLE001
            logger.warning("[web_fetch] extração falhou para %s: %s", current, e)
            return FetchError("fetch_failed", f"Falha na extração de texto: {e}")

        # Corpo estruturado: só troca o texto quando o trafilatura FALHOU (curto
        # demais) ou ficou bem abaixo do que a página declara. Página que hoje
        # funciona sai idêntica.
        declaradas: int | None = None
        if _estruturado_ligado():
            estruturado, declaradas = await asyncio.to_thread(
                _corpo_estruturado, html, title or ""
            )
            n_estr = len(estruturado.split())
            n_traf = len((text or "").split())
            minimo = _estruturado_min()
            # Três jeitos de o trafilatura ter perdido a matéria: nada (vira
            # js_required), menos que uma matéria (o JOTA: 38 palavras, 230
            # caracteres, acima do piso de 200) ou bem menos do que a página declara.
            curto = len((text or "").strip()) < _MIN_EXTRACTED_CHARS or n_traf < minimo
            aquem = declaradas is not None and n_traf < 0.8 * declaradas
            if n_estr >= minimo and n_estr > n_traf and (curto or aquem):
                logger.info(
                    "[web_fetch] corpo estruturado em %s: %d → %d palavras", current, n_traf, n_estr
                )
                text = estruturado

        if len((text or "").strip()) < _MIN_EXTRACTED_CHARS:
            return FetchError(
                "js_required",
                "Página sem texto extraível (provável render por JavaScript). Tente outra fonte.",
            )
        # Tabela é extra: falhar aqui devolve a página como antes, sem tabelas.
        tabelas: list[str] = []
        limite_tabelas = _tabelas_max()
        if limite_tabelas > 0:
            try:
                tabelas = await asyncio.to_thread(
                    _extract_tables_sync, html, limite_tabelas, text
                )
            except Exception as e:  # noqa: BLE001
                logger.warning("[web_fetch] tabelas falharam para %s: %s", current, e)
        truncated = len(text) > max_chars
        return FetchedPage(
            title=title, text=text[:max_chars], truncated=truncated, url=current, links=links,
            tabelas=tabelas, palavras_declaradas=declaradas, casca=await _casca(html, current, text),
        )

    return FetchError("fetch_failed", f"Redirects demais (>{_MAX_REDIRECTS}).")
