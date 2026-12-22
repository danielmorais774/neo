"""Conferência de uma resposta contra as fontes. Puro: sem rede, sem LLM.

docs/pesquisa-web-implementacao-plan.md §2.6. A régua da F1
(``scripts/regua_pesquisa.py``) usa estas funções para medir qualquer motor
do mesmo jeito; a F5 as usa para corrigir a entrega.

- **Links:** todo link citado precisa ter sido visto pelo motor (resultado de
  busca ou página lida). Comparação por URL canônica.
- **Números:** número numa linha que cita fonte precisa aparecer no texto de
  alguma fonte citada naquela linha. `1.000`, `1,000` e `1000` são o mesmo número;
  `0,8%` e `0.8` também.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

#: A URL pode ter um par de parênteses dentro ("/wiki/Kafka_(escritor)"): parar no
#: primeiro ")" cortava o endereço, e a conferência da entrega tiraria link bom.
_LINK_MD = re.compile(r"\[([^\]]*)\]\((https?://(?:[^()\s]|\([^()\s]*\))+)\)")
_URL_SOLTA = re.compile(r"https?://(?:[^\s()\]>\"'<]|\([^\s()\]>\"'<]*\))+")
_NUMERO = re.compile(r"(?<![\w])\d+(?:[.,]\d+)*")
_MARCADOR_DE_LISTA = re.compile(r"^\s*\d+[.)]\s")
_MESES = "janeiro|fevereiro|março|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro"
#: Data e hora de publicação ("30/11/2026 17:45", "22h54", "1º de dezembro de 2026",
#: "2026-11-30"). É metadado da página e quase nunca está no texto extraído: na
#: régua da F3 eram TODOS os números "não conferidos" das notícias. A data de cada
#: item se confere contra o ``published_at`` do diário (F5/F6), não aqui.
_DATA_OU_HORA = re.compile(
    r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?\b"
    r"|\b\d{4}/\d{1,2}/\d{1,2}\b"  # "2026/12/01", a data que vem na URL (régua F5)
    r"|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b"
    r"|\b\d{1,2}(?::\d{2}|h\d{2}|h\b)"
    rf"|\b\d{{1,2}}º?\s+de\s+(?:{_MESES})(?:\s+de\s+\d{{4}})?",
    re.I,
)
_PARAMS_DE_RASTREIO = ("utm_", "fbclid", "gclid", "mc_cid", "mc_eid", "ref_src")


def url_canonica(url: str) -> str:
    """Esquema e host minúsculos, sem ``www.``, sem fragmento, sem parâmetro de
    rastreio e sem barra final: o mesmo endereço escrito de dois jeitos é um só."""
    try:
        p = urlsplit(url.strip())
    except ValueError:
        return url.strip()
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if p.port and p.port not in (80, 443):
        host = f"{host}:{p.port}"
    query = urlencode(sorted(
        (k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
        if not k.lower().startswith(_PARAMS_DE_RASTREIO)
    ))
    caminho = unquote(p.path).rstrip("/")  # "%C3%A7" e "ç" são o mesmo endereço
    return urlunsplit(("https" if p.scheme in ("http", "https") else p.scheme, host, caminho, query, ""))


def host(url: str) -> str:
    h = (urlsplit(url).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def links_citados(texto: str) -> list[str]:
    """Links do texto, na ordem, sem repetir: os de Markdown e os soltos."""
    vistos: list[str] = []
    canon: set[str] = set()
    sem_markdown = _LINK_MD.sub(" ", texto or "")
    candidatos = [m.group(2) for m in _LINK_MD.finditer(texto or "")]
    candidatos += _URL_SOLTA.findall(sem_markdown)
    for url in candidatos:
        url = url.rstrip(".,;:")
        c = url_canonica(url)
        if c not in canon:
            canon.add(c)
            vistos.append(url)
    return vistos


@dataclass
class ConferenciaLinks:
    citados: int
    no_diario: int
    fora: list[str] = field(default_factory=list)


def conferir_links(citados: list[str], vistos: list[str]) -> ConferenciaLinks:
    """Quantos links citados o motor de fato viu (busca ou leitura)."""
    conhecidos = {url_canonica(u) for u in vistos}
    fora = [u for u in citados if url_canonica(u) not in conhecidos]
    return ConferenciaLinks(citados=len(citados), no_diario=len(citados) - len(fora), fora=fora)


def _valores(token: str) -> set[float]:
    """As leituras possíveis de um número escrito: vírgula decimal (pt) ou ponto (en)."""
    leituras: set[float] = set()
    for decimal, milhar in ((",", "."), (".", ",")):
        t = token.replace(milhar, "")
        if t.count(decimal) > 1:
            continue
        try:
            leituras.add(round(float(t.replace(decimal, ".")), 6))
        except ValueError:
            continue
    return leituras


def numeros_do_texto(texto: str) -> set[float]:
    valores: set[float] = set()
    for token in _NUMERO.findall(texto or ""):
        valores |= _valores(token)
    return valores


@dataclass
class Afirmacao:
    trecho: str
    numeros: list[str]
    urls: list[str]


def _sem_links(linha: str) -> str:
    """Tira o link inteiro, rótulo incluído: "([DataCamp, 2025](url))" é a citação
    em APA do GPT Researcher, e o ano do rótulo não é afirmação a conferir."""
    linha = _LINK_MD.sub(" ", linha)
    return _URL_SOLTA.sub(" ", linha)


_INICIO_DE_ITEM = re.compile(r"^\s{0,3}(?:[-*•]|\d+[.)])\s")
_CABECALHO = re.compile(r"^\s{0,3}#{1,6}\s")


def _blocos(texto: str) -> list[str]:
    """Itens de lista (com as linhas de continuação) e parágrafos.

    O redator nem sempre põe o link na linha da afirmação: a edição de notícias
    escreve o item numa linha e "Fontes: [..](..)" na de baixo. O bloco junta os
    dois; linha em branco, título ou item novo fecham o bloco.
    """
    blocos: list[list[str]] = []
    atual: list[str] | None = None
    for linha in (texto or "").splitlines():
        if not linha.strip() or _CABECALHO.match(linha):
            atual = None
            continue
        if _INICIO_DE_ITEM.match(linha) or atual is None:
            atual = [linha]
            blocos.append(atual)
        else:
            atual.append(linha)
    return ["\n".join(b) for b in blocos]


_SECAO_FONTES = re.compile(
    r"^\s{0,3}#{1,6}\s*(?:fontes|refer[eê]ncias|references|sources|bibliografia)\b.*$", re.I | re.M
)
_CITACAO_NUMERADA = re.compile(r"\[(\d{1,3})\](?!\()")
_ITEM_DE_FONTE = re.compile(r"^\s*(?:[-*]\s*)?(?:\[(\d{1,3})\]|(\d{1,3})[.)])\s.*?(https?://[^\s)\]>]+)", re.M)


def separar_fontes(texto: str) -> tuple[str, dict[int, str]]:
    """(corpo, {n: url}) de um relatório com citação numerada.

    O Deep Research v2 escreve "... crises [5]." no corpo e "[5] Título — URL"
    em "## Fontes". Sem resolver o [n], nenhum número do corpo teria fonte.
    """
    m = _SECAO_FONTES.search(texto or "")
    if not m:
        return texto or "", {}
    mapa: dict[int, str] = {}
    for item in _ITEM_DE_FONTE.finditer(texto[m.end():]):
        mapa.setdefault(int(item.group(1) or item.group(2)), item.group(3).rstrip(".,;"))
    return texto[: m.start()], mapa


def afirmacoes_numericas(texto: str) -> list[Afirmacao]:
    """Blocos (item de lista ou parágrafo) que citam fonte e trazem número.

    Fonte é link no bloco ou citação ``[n]`` resolvida pela seção de fontes (que
    não entra como afirmação). Fica de fora o marcador de lista ("1."), a própria
    citação ``[n]``, o número de um algarismo só (contagens, "5 itens") e o que
    está dentro de URL.
    """
    corpo, numeradas = separar_fontes(texto)
    afirmacoes: list[Afirmacao] = []
    for bloco in _blocos(corpo):
        urls = links_citados(bloco)
        for n in _CITACAO_NUMERADA.findall(bloco):
            url = numeradas.get(int(n))
            if url and url not in urls:
                urls.append(url)
        if not urls:
            continue
        limpa = _MARCADOR_DE_LISTA.sub("", _CITACAO_NUMERADA.sub(" ", _sem_links(bloco)))
        limpa = _DATA_OU_HORA.sub(" ", limpa)
        numeros = [
            n for n in _NUMERO.findall(limpa)
            if not (len(n) == 1 and n.isdigit())
        ]
        if numeros:
            trecho = " ".join(bloco.split())
            afirmacoes.append(Afirmacao(trecho=trecho[:300], numeros=numeros, urls=urls))
    return afirmacoes


@dataclass
class ConferenciaNumeros:
    total: int = 0
    conferidos: int = 0
    nao_conferidos: list[tuple[str, str]] = field(default_factory=list)
    sem_texto: int = 0

    @property
    def taxa(self) -> float | None:
        julgados = self.conferidos + len(self.nao_conferidos)
        return round(self.conferidos / julgados, 3) if julgados else None


def conferir_numeros(afirmacoes: list[Afirmacao], textos: dict[str, str]) -> ConferenciaNumeros:
    """Cada número tem de aparecer no texto de alguma fonte citada na mesma linha.

    ``textos`` é indexado por URL canônica. Linha cujas fontes não têm texto
    (página não abriu) conta em ``sem_texto``: não dá para julgar.
    """
    resultado = ConferenciaNumeros()
    por_url = {url_canonica(u): numeros_do_texto(t) for u, t in textos.items() if t}
    for afirmacao in afirmacoes:
        disponiveis = [por_url[c] for c in (url_canonica(u) for u in afirmacao.urls) if c in por_url]
        for numero in afirmacao.numeros:
            resultado.total += 1
            if not disponiveis:
                resultado.sem_texto += 1
                continue
            leituras = _valores(numero)
            if any(leituras & fonte for fonte in disponiveis):
                resultado.conferidos += 1
            else:
                resultado.nao_conferidos.append((numero, afirmacao.trecho))
    return resultado


def normalizar(texto: str) -> str:
    """Minúsculas sem acento, para comparar termos."""
    t = unicodedata.normalize("NFKD", (texto or "").lower())
    return "".join(c for c in t if not unicodedata.combining(c))


# ── a entrega (F5) ───────────────────────────────────────────────────────────
_TITULO = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_TITULOS_DE_FONTES = ("fontes", "referencias", "references", "sources", "bibliografia", "fontes consultadas")
TITULO_LACUNAS = "O que não encontrei"


def _secao(linhas: list[str], nomes: tuple[str, ...]) -> tuple[int, int] | None:
    """[início, fim) da seção cujo título é um dos ``nomes``. Ela acaba no próximo
    título de nível igual ou acima: o que vem depois não vai junto."""
    for i, linha in enumerate(linhas):
        m = _TITULO.match(linha)
        if not m or normalizar(m.group(2)).strip(" :") not in nomes:
            continue
        nivel = len(m.group(1))
        for j in range(i + 1, len(linhas)):
            outro = _TITULO.match(linhas[j])
            if outro and len(outro.group(1)) <= nivel:
                return i, j
        return i, len(linhas)
    return None


def sem_secao_de_fontes(texto: str) -> str:
    """Tira a lista de fontes escrita pelo modelo: quem lista fontes é o código."""
    linhas = (texto or "").splitlines()
    while (trecho := _secao(linhas, _TITULOS_DE_FONTES)) is not None:
        del linhas[trecho[0]:trecho[1]]
    return "\n".join(linhas).strip()


def sem_lacunas(texto: str) -> str:
    """O texto sem a seção "O que não encontrei" (lacuna não é conteúdo nem item)."""
    linhas = (texto or "").splitlines()
    trecho = _secao(linhas, (normalizar(TITULO_LACUNAS),))
    if trecho:
        del linhas[trecho[0]:trecho[1]]
    return "\n".join(linhas)


def remover_links_fora(texto: str, vistos: list[str]) -> tuple[str, list[str]]:
    """Link que não está entre as páginas lidas sai: o rótulo fica, o endereço não.

    Devolve (texto, URLs removidas, sem repetir).
    """
    conhecidos = {url_canonica(u) for u in vistos}
    removidas: dict[str, str] = {}

    def _fora(url: str) -> bool:
        c = url_canonica(url)
        if c in conhecidos:
            return False
        removidas.setdefault(c, url)
        return True

    def _markdown(m: re.Match) -> str:
        return m.group(1) if _fora(m.group(2)) else m.group(0)

    texto = _LINK_MD.sub(_markdown, texto or "")

    def _solta(m: re.Match) -> str:
        # Endereço dentro de um link que ficou ("](url)") já foi julgado acima.
        url = m.group(0).rstrip(".,;:")
        return m.group(0)[len(url):] if _fora(url) else m.group(0)

    texto = _URL_SOLTA.sub(_solta, texto)
    if removidas:
        # Restos da citação que ficou vazia: "( )", "()", espaço antes da pontuação.
        texto = re.sub(r"[ \t]*\(\s*\)", "", texto)
        texto = re.sub(r"[ \t]+([.,;:])", r"\1", texto)
    return texto, list(removidas.values())


def palavras_do_corpo(texto: str) -> int:
    """Palavras de conteúdo: sem títulos, sem endereços e sem a seção de lacunas."""
    linhas = sem_lacunas(texto).splitlines()
    corpo = "\n".join(l for l in linhas if not _TITULO.match(l))
    corpo = _URL_SOLTA.sub(" ", _LINK_MD.sub(r"\1", corpo))
    return len(re.findall(r"\w+", corpo))


def anexar_lacunas(texto: str, consultas: list[str], falharam: list[str] | tuple[str, ...] = ()) -> str:
    """Subconsultas sem nenhuma fonte entram em "O que não encontrei" (a existente
    ou uma nova no fim). A que ficou sem fonte porque a busca caiu é dita assim:
    "não achei" seria afirmar que não existe."""
    if not consultas and not falharam:
        return texto
    itens = [f"- Nenhuma fonte aproveitável para a busca “{c}”." for c in consultas]
    itens += [f"- A busca “{c}” não respondeu a tempo (busca fora do ar ou lenta); esta parte ficou sem fonte." for c in falharam]
    linhas = (texto or "").rstrip().splitlines()
    trecho = _secao(linhas, (normalizar(TITULO_LACUNAS),))
    if trecho is None:
        linhas += ["", f"## {TITULO_LACUNAS}", "", *itens]
    else:
        fim = trecho[1]
        while fim > trecho[0] + 1 and not linhas[fim - 1].strip():
            fim -= 1
        linhas[fim:fim] = itens
    return "\n".join(linhas)


@dataclass
class Entrega:
    """O relatório como ele vai ao usuário e o que a conferência mediu."""

    relatorio: str
    links_citados: int
    links_removidos: list[str]
    fontes_citadas: list[str]
    numeros: ConferenciaNumeros
    sem_corpo: bool
    lacunas: list[str]
    min_fontes: int | None = None
    buscas_falhas: list[str] = field(default_factory=list)

    @property
    def faltam_fontes(self) -> bool:
        return bool(self.min_fontes) and len(self.fontes_citadas) < int(self.min_fontes or 0)

    @property
    def parcial(self) -> bool:
        return self.sem_corpo or self.faltam_fontes

    def fatos(self) -> list[str]:
        """O que o usuário precisa saber, dito pelo código, fora do texto do modelo."""
        ditos: list[str] = []
        if self.faltam_fontes:
            ditos.append(
                f"Parcial: você pediu pelo menos {self.min_fontes} fontes e o relatório cita "
                f"{len(self.fontes_citadas)}."
            )
        if self.sem_corpo:
            ditos.append("Parcial: a redação saiu quase sem conteúdo.")
        if self.buscas_falhas:
            ditos.append(
                f"{len(self.buscas_falhas)} busca(s) da pesquisa não responderam a tempo (busca fora do ar ou lenta): "
                "parte do tema pode ter ficado sem fonte."
            )
        if self.links_removidos:
            n = len(self.links_removidos)
            ditos.append(f"Tirei {n} link(s) do relatório que não estavam entre as páginas lidas.")
        return ditos

    def para_registro(self) -> dict:
        """``research_task.quality_json["conferencia"]``. Números em sombra (D9)."""
        return {
            "parcial": self.parcial,
            "links": {
                "citados": self.links_citados,
                "removidos": self.links_removidos[:20],
            },
            "fontes_citadas": len(self.fontes_citadas),
            "min_fontes": self.min_fontes,
            "sem_corpo": self.sem_corpo,
            "lacunas": self.lacunas,
            "buscas_falhas": self.buscas_falhas,
            "numeros": {
                "total": self.numeros.total,
                "conferidos": self.numeros.conferidos,
                "sem_texto": self.numeros.sem_texto,
                "taxa": self.numeros.taxa,
                "nao_conferidos": [
                    {"numero": n, "trecho": t} for n, t in self.numeros.nao_conferidos[:20]
                ],
            },
        }


def conferir_entrega(
    relatorio: str,
    *,
    vistos: list[str],
    textos: dict[str, str],
    lacunas: list[str] | None = None,
    min_fontes: int | None = None,
    corpo_min_palavras: int = 0,
    buscas_falhas: list[str] | None = None,
) -> Entrega:
    """``vistos`` = URLs que o diário registrou (a da busca e a final); ``textos`` =
    texto entregue de cada fonte, por URL."""
    texto = sem_secao_de_fontes(relatorio)
    citados = links_citados(texto)
    texto, removidos = remover_links_fora(texto, vistos)
    fontes = links_citados(texto)
    numeros = conferir_numeros(afirmacoes_numericas(texto), textos)
    sem_corpo = palavras_do_corpo(texto) < corpo_min_palavras
    lacunas = list(lacunas or [])
    buscas_falhas = list(buscas_falhas or [])
    return Entrega(
        relatorio=anexar_lacunas(texto, lacunas, buscas_falhas),
        links_citados=len(citados),
        links_removidos=removidos,
        fontes_citadas=fontes,
        numeros=numeros,
        sem_corpo=sem_corpo,
        lacunas=lacunas,
        min_fontes=int(min_fontes) if min_fontes else None,
        buscas_falhas=buscas_falhas,
    )
