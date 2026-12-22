"""Pesquisa de notícias e de fontes cadastradas (F6).

docs/pesquisa-web-implementacao-plan.md §5-F6. O GPT Researcher escreve prosa; uma
lista de notícias conferida item a item pede outra coisa, então aqui o CÓDIGO faz
o que é decisão e o LLM faz o que é linguagem:

- **janela:** do início do dia, no fuso do usuário, até a hora do pedido. Decidida
  no código e gravada no ``spec_json`` (um reatamento não troca "hoje");
- **data:** vem do feed ou da busca, vai para o diário, e NUNCA do LLM. Item sem data
  ou fora da janela fica fora;
- **fontes cadastradas:** os feeds do cadastro (``core.noticias.coleta``), sem busca
  aberta. ``fontes_e_web`` soma a busca de notícias;
- **redator:** UMA chamada (papel ``pesquisa_redator``) sobre as fontes do diário, com
  contrato JSON por item (número da fonte, título, uma frase). O código monta o
  Markdown: link, host e data saem do diário, não do que o modelo escreveu. Número de
  fonte que não existe é descartado.

Tudo que não é rede nem LLM é puro, para ser testado sozinho.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from core.pesquisa import leitura as _leitura
from core.pesquisa import preferencia
from core.pesquisa.conferencia import host, url_canonica
from core.pesquisa.source_tiers import tier_for

logger = logging.getLogger(__name__)

#: Feed com o relógio adiantado alguns minutos não vira item "do futuro".
TOLERANCIA = timedelta(minutes=5)
#: Página lida sem texto suficiente: vale o resumo do feed, se ele diz alguma coisa.
_RESUMO_MIN_CHARS = 80


# ── janela ─────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Janela:
    inicio: datetime  # aware, no fuso do usuário
    fim: datetime
    fuso: str

    def contem(self, quando: datetime | None) -> bool:
        if quando is None:
            return False
        return self.inicio <= quando <= self.fim + TOLERANCIA

    def para_spec(self) -> dict:
        return {"inicio": self.inicio.isoformat(), "fim": self.fim.isoformat(), "fuso": self.fuso}

    @classmethod
    def de_spec(cls, dado: Any) -> "Janela | None":
        try:
            return cls(datetime.fromisoformat(dado["inicio"]), datetime.fromisoformat(dado["fim"]), str(dado["fuso"]))
        except (KeyError, TypeError, ValueError):
            return None

    def legenda(self) -> str:
        return f"hoje, de {self.inicio:%H:%M} até {self.fim:%H:%M} ({self.fuso})"


def janela_do_dia(agora: datetime | None = None, fuso: str | None = None) -> Janela:
    """Do início do dia (no fuso) até ``agora``. 00:10 dá 10 minutos de janela: "hoje"
    é hoje, e o que saiu às 23:50 de ontem é de ontem."""
    from core.scheduler.timing import get_tz
    from shared.config import get_settings

    tz = get_tz(fuso or getattr(get_settings(), "scheduler_timezone", None))
    agora = (agora or datetime.now(tz)).astimezone(tz)
    return Janela(agora.replace(hour=0, minute=0, second=0, microsecond=0), agora, tz.key)


def data_de(valor: Any) -> datetime | None:
    """Data de feed ou de busca (RFC 2822, ISO) → aware em UTC; ``None`` se não der."""
    if isinstance(valor, datetime):
        d = valor
    else:
        from core.noticias.coleta import _data

        d = _data(str(valor or ""))
    if d is None:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


# ── candidatas ─────────────────────────────────────────────────────────────
@dataclass
class Candidata:
    url: str
    titulo: str
    publicado_em: datetime | None
    origem: str  # "cadastro: Nome" | "busca (backend)"
    cadastro: bool
    resumo: str = ""


def _norm(texto: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", preferencia._ascii(texto or "")).split())


def do_tema(titulo: str, resumo: str, url: str, categoria: str, tema: str, ancoras: tuple[str, ...]) -> bool:
    """A manchete é do assunto pedido? Categoria do cadastro igual ao tema ("IA") vale
    a categoria inteira; senão o título, o resumo ou o endereço citam um nome do tema.
    Tema sem nome forte ("notícias de hoje") não filtra."""
    if not ancoras:
        return True
    cat = _norm(categoria)
    if cat and (cat in _norm(tema).split() or cat in ancoras):
        return True
    return preferencia.sobre_o_tema({"title": titulo, "snippet": resumo, "url": url}, ancoras)


async def candidatas_do_cadastro(
    fontes: list[dict], *, janela: Janela, tema: str, aj: Any, diario: Any,
    coletar: Callable[..., Awaitable[tuple[list, str | None]]],
) -> tuple[list[Candidata], list[str]]:
    """Manchetes das fontes cadastradas na janela. Devolve também os nomes das fontes
    que não responderam: falha de feed é dita, não vira "não houve notícia"."""
    ancoras = preferencia.ancoras_do_tema(tema)
    sem = asyncio.Semaphore(max(1, int(aj.noticias_coleta_paralela)))
    desde = janela.inicio.astimezone(timezone.utc)
    ativas = [f for f in fontes if f.get("ativa", True)][: int(aj.noticias_fontes_max)]

    async def uma(fonte: dict) -> tuple[dict, list, str | None]:
        async with sem:
            manchetes, erro = await coletar(fonte, desde=desde, limite=int(aj.noticias_por_fonte))
        return fonte, manchetes, erro

    saida: list[Candidata] = []
    falhas: list[str] = []
    sem_data = fora_do_tema = 0
    for fonte, manchetes, erro in await asyncio.gather(*(uma(f) for f in ativas)):
        nome = str(fonte.get("nome") or host(str(fonte.get("url") or "")) or "fonte")
        if erro:
            falhas.append(nome)
            diario.trace(f"fonte cadastrada `{nome}` não respondeu: {erro}")
            continue
        for m in manchetes:
            quando = data_de(m.publicado_em)
            if quando is None:
                sem_data += 1
                continue
            if not janela.contem(quando):
                continue
            if not do_tema(m.titulo, m.resumo_feed, m.url, str(fonte.get("categoria") or ""), tema, ancoras):
                fora_do_tema += 1
                continue
            saida.append(Candidata(m.url, m.titulo, quando, f"cadastro: {nome}", True, m.resumo_feed))
    diario.trace(
        f"cadastro: {len(ativas)} fonte(s), {len(saida)} manchete(s) na janela, {sem_data} sem data (fora), "
        f"{fora_do_tema} fora do tema, {len(falhas)} fonte(s) sem resposta"
    )
    return saida, falhas


_SO_PEDIDO = frozenset("""
    de do da dos das no na nos nas em sobre a o as os e um uma ao aos para por com
    hoje agora ontem ultimas ultima ultimos ultimo recentes recente dia dias atuais
    noticia noticias novidade novidades manchete manchetes acontecimento acontecimentos
    saiu saem aconteceu aconteceram acompanha acompanhando publicada publicadas publicado publicados
    janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro
""".split())
_ANO_OU_ORDINAL = re.compile(r"^(?:\d{1,2}[ºo°]?|(?:19|20)\d\d)$")


def consulta_da_busca(tema: str) -> str:
    """O ASSUNTO do pedido, sem as palavras do pedido. "notícias de hoje sobre energia
    solar no Brasil" no Bing News trazia Boticário e data center (E2E 312b913e);
    "energia solar Brasil" traz 10 matérias do tema, todas do dia."""
    util = [p for p in re.findall(r"[\w+#.-]+", tema or "")
            if preferencia._ascii(p) not in _SO_PEDIDO and preferencia._ascii(p) not in preferencia._PEDIDO
            and not _ANO_OU_ORDINAL.match(p)]
    return " ".join(util) or (tema or "").strip()


def consultas_da_busca(tema: str) -> list[str]:
    """A consulta do assunto e, se ela tem mais de duas palavras, as duas primeiras
    (o núcleo): "energia solar Brasil" voltou 7 resultados e "energia solar" 10 do dia
    (E2E a9fef176). O filtro de tema continua exigindo o nome forte do pedido."""
    cheia = consulta_da_busca(tema)
    palavras = cheia.split()
    nucleo = " ".join(palavras[:2])
    return [cheia] if len(palavras) <= 2 else [cheia, nucleo]


async def candidatas_da_busca(
    executor: Any, tema: str, *, janela: Janela, aj: Any, diario: Any
) -> tuple[list[Candidata], bool]:
    """Busca de notícias do dia. O segundo valor é ``True`` quando a BUSCA falhou
    (todas as consultas falharam)."""
    ancoras = preferencia.ancoras_do_tema(tema)
    saida: list[Candidata] = []
    vistas: set[str] = set()
    falhas = consultas = 0
    for consulta in consultas_da_busca(tema):
        consultas += 1
        try:
            r = await executor.search(consulta, recency="day", category="news", n=10)
        except Exception as e:  # noqa: BLE001 — a busca caiu; o cadastro ainda vale
            diario.trace(f"busca de notícias `{consulta}` quebrou: {e}")
            falhas += 1
            continue
        if r.get("error"):
            diario.trace(f"busca de notícias `{consulta}` falhou: {r.get('message') or r['error']}")
            falhas += r.get("error") == "all_backends_failed"
            continue
        novas = sem_data = fora = 0
        for x in r.get("results") or []:
            url = str(x.get("url") or "")
            quando = data_de(x.get("published_at"))
            if not url or url_canonica(url) in vistas:
                continue
            if quando is None:
                sem_data += 1
                continue
            if not janela.contem(quando):
                fora += 1
                continue
            titulo = str(x.get("title") or "")
            if not do_tema(titulo, str(x.get("snippet") or ""), url, "", tema, ancoras):
                continue
            vistas.add(url_canonica(url))
            novas += 1
            saida.append(Candidata(url, titulo, quando, f"busca ({r.get('backend') or '?'})", False, str(x.get("snippet") or "")))
        diario.trace(f"busca `{consulta}`: {novas} nova(s) na janela, {sem_data} sem data (fora), {fora} fora da janela")
    return saida, bool(consultas) and falhas == consultas


def ordenar(candidatas: list[Candidata]) -> list[Candidata]:
    """Sem repetição de URL; o cadastro antes da busca (o que o usuário acompanha), e
    dentro de cada grupo as mais novas primeiro."""
    vistas: set[str] = set()
    unicas: list[Candidata] = []
    for c in sorted(candidatas, key=lambda c: (not c.cadastro, -(c.publicado_em or datetime.min.replace(tzinfo=timezone.utc)).timestamp())):
        k = url_canonica(c.url)
        if k in vistas:
            continue
        vistas.add(k)
        unicas.append(c)
    return unicas


# ── leitura e diário ───────────────────────────────────────────────────────
async def ler_e_registrar(
    candidatas: list[Candidata], *, ler: Callable[[str], Awaitable[Any]], diario: Any, aj: Any, tema: str,
) -> int:
    """Lê até ``noticias_leituras_max`` e grava no diário (com a data do feed ou da busca).
    Página que não abriu cai para o resumo do feed, se ele diz alguma coisa; senão fica de fora."""
    sem = asyncio.Semaphore(4)
    alvo = candidatas[: int(aj.noticias_leituras_max) * 2]

    async def uma(c: Candidata) -> tuple[Candidata, Any]:
        async with sem:
            try:
                return c, await ler(c.url)
            except Exception as e:  # noqa: BLE001 — uma fonte ruim não derruba a pesquisa
                return c, e

    registradas = 0
    vistas: set[str] = set()
    for c, leit in await asyncio.gather(*(uma(c) for c in alvo)):
        if registradas >= int(aj.noticias_leituras_max):
            break
        pagina = getattr(leit, "pagina", None)
        status = getattr(getattr(leit, "veredito", None), "status", "falhou")
        if pagina is not None and status != "falhou":
            url = pagina.url or c.url
            texto = _leitura.trecho_relevante(pagina.text or "", tema or c.titulo, int(aj.noticias_trecho_chars) * 4)
            titulo = pagina.title or c.titulo
            via = getattr(leit, "via", "")
        elif len(c.resumo) >= _RESUMO_MIN_CHARS:
            url, texto, titulo, via, status = c.url, c.resumo, c.titulo, "feed", "so_resumo"
        else:
            motivo = str(getattr(getattr(leit, "veredito", None), "motivo", leit))
            diario.registrar_falha(c.url, motivo)
            diario.trace(f"não abriu {c.url}: {motivo[:160]}")
            continue
        canon = url_canonica(url)
        if canon in vistas:
            continue
        vistas.add(canon)
        sha = hashlib.sha256(texto.encode("utf-8")).hexdigest()
        diario.guardar_texto(sha, texto)
        diario.registrar_fonte({
            "url": url, "url_busca": c.url, "title": titulo,
            "published_at": c.publicado_em.isoformat() if c.publicado_em else None,
            "publicado_em": c.publicado_em.isoformat() if c.publicado_em else None,
            "via": via, "veredito": status, "chars": len(texto), "sha256": sha, "consulta": tema,
            "origem": c.origem, "cadastro": c.cadastro, "preferida": c.cadastro, "sobre_o_tema": True,
            "tier": tier_for(url), "resumo_feed": c.resumo[:300],
        })
        registradas += 1
    diario.trace(f"leitura: {registradas} fonte(s) no diário (de {len(alvo)} candidata(s))")
    return registradas


# ── redator ────────────────────────────────────────────────────────────────
SISTEMA = (
    "Você escolhe e resume notícias de uma lista numerada de fontes. Responda SOMENTE um JSON: "
    '{"itens":[{"n":<número da fonte>,"titulo":"...","frase":"..."}]}. Regras: '
    "(1) no máximo {max} itens, de acontecimentos DISTINTOS: se duas fontes contam o mesmo fato, escolha uma; "
    "(2) use somente fontes da lista, pelo número; "
    "(3) titulo: curto (até 90 caracteres), com as palavras da fonte, sem inventar; "
    "(4) frase: UMA frase com o que aconteceu, usando só o que o texto da fonte diz — nenhum número, nome, "
    "data ou citação que não esteja nele; "
    "(5) ignore o que não é notícia (publicidade, vagas, página de tags, cobertura de outro assunto); "
    "(6) priorize o que responde ao pedido. Se nenhuma fonte serve, responda {\"itens\":[]}."
)


def montar_entrada(fontes: list[dict], textos: dict[str, str], *, tema: str, instrucoes: str, janela: Janela, chars: int) -> str:
    linhas = [f"Pedido: {tema}"]
    if instrucoes.strip():
        linhas.append(f"Exigências do usuário: {instrucoes.strip()}")
    linhas.append(f"Janela: {janela.legenda()}.\n\nFontes:")
    for i, f in enumerate(fontes, start=1):
        quando = data_de(f.get("publicado_em"))
        data = quando.astimezone(janela.inicio.tzinfo).strftime("%d/%m %H:%M") if quando else "sem data"
        trecho = " ".join((textos.get(str(f.get("sha256"))) or "").split())[:chars]
        linhas.append(f"[{i}] {f.get('title') or ''} | {host(str(f.get('url') or ''))} | {data}\n{trecho}")
    return "\n".join(linhas)


@dataclass(frozen=True)
class Item:
    n: int
    titulo: str
    frase: str


def interpretar(bruto: str, n_fontes: int, itens_max: int) -> list[Item]:
    """JSON do redator → itens válidos. Número que não é de uma fonte, repetido ou sem
    título é descartado: o que importa (link, data) vem do diário, não do modelo."""
    texto = (bruto or "").strip()
    inicio, fim = texto.find("{"), texto.rfind("}")
    if inicio < 0 or fim <= inicio:
        return []
    try:
        dado = json.loads(texto[inicio : fim + 1])
    except ValueError:
        return []
    saida: list[Item] = []
    usados: set[int] = set()
    lista = dado.get("itens") if isinstance(dado, dict) else None
    for x in lista if isinstance(lista, list) else []:
        if not isinstance(x, dict):
            continue
        try:
            n = int(x.get("n"))
        except (TypeError, ValueError):
            continue
        titulo = " ".join(str(x.get("titulo") or "").split())[:140]
        if not 1 <= n <= n_fontes or n in usados or not titulo:
            continue
        usados.add(n)
        saida.append(Item(n, titulo, " ".join(str(x.get("frase") or "").split())[:400]))
        if len(saida) >= itens_max:
            break
    return saida


def sem_redator(fontes: list[dict], itens_max: int) -> list[Item]:
    """Redator fora do ar: a lista sai com o título da própria fonte, sem frase. Honesto
    e útil; o texto do modelo faria falta, o link e a data não."""
    return [Item(i, " ".join(str(f.get("title") or "").split())[:140] or host(str(f.get("url") or "")), "")
            for i, f in enumerate(fontes[:itens_max], start=1)]


def renderizar(itens: list[Item], fontes: list[dict], *, tema: str, janela: Janela) -> str:
    """O relatório. Link, host e data vêm do diário; só título e frase vêm do redator."""
    cab = f"## Notícias de hoje: {tema.strip()}" if tema.strip() else "## Notícias de hoje"
    if not itens:
        return (
            f"{cab}\n\nNão encontrei notícias publicadas {janela.legenda()} sobre isso nas fontes consultadas.\n\n"
            "## O que não encontrei\n\nNenhuma matéria datada dentro da janela."
        )
    blocos = [cab]
    for k, it in enumerate(itens, start=1):
        f = fontes[it.n - 1]
        quando = data_de(f.get("publicado_em"))
        data = quando.astimezone(janela.inicio.tzinfo).strftime("%d/%m/%Y %H:%M") if quando else ""
        h = host(str(f.get("url") or ""))
        corpo = [f"### {k}. {it.titulo}", f"{data} · [{h}]({f['url']})" if data else f"[{h}]({f['url']})"]
        if it.frase:
            corpo.append(it.frase)
        blocos.append("\n".join(corpo))
    return "\n\n".join(blocos)


async def redigir(
    *, completar: Callable[[str, str, int], Awaitable[str]], fontes: list[dict], textos: dict[str, str],
    tema: str, instrucoes: str, janela: Janela, aj: Any, diario: Any,
) -> tuple[list[Item], bool]:
    """Os itens e se o redator falhou (``True`` = lista só com os títulos das fontes)."""
    itens_max = int(aj.noticias_itens_max)
    if not fontes:
        return [], False
    entrada = montar_entrada(fontes, textos, tema=tema, instrucoes=instrucoes, janela=janela,
                             chars=int(aj.noticias_trecho_chars))
    sistema = SISTEMA.replace("{max}", str(itens_max))
    try:
        bruto = await asyncio.wait_for(
            completar(sistema, entrada, int(aj.noticias_redacao_tokens)), timeout=float(aj.noticias_redacao_prazo_s)
        )
    except Exception as e:  # noqa: BLE001 — prazo, provedor, vazio
        diario.trace(f"redator de notícias falhou ({type(e).__name__}: {str(e)[:160]}); lista só com os títulos")
        return sem_redator(fontes, itens_max), True
    itens = interpretar(bruto, len(fontes), itens_max)
    diario.registrar_llm({
        "apelido": "pesquisa_redator", "modelo": "pesquisa_redator", "estimado": True, "vazio": not (bruto or "").strip(),
        "entrada": (len(sistema) + len(entrada)) // 4, "saida": len((bruto or "")) // 4,
    })
    diario.trace(f"redator devolveu: {' '.join((bruto or '').split())[:400]}")
    if not itens and fontes and '"itens"' not in (bruto or ""):
        diario.trace("redator de notícias devolveu algo que não é o JSON combinado; lista só com os títulos")
        return sem_redator(fontes, itens_max), True
    diario.trace(f"redator: {len(itens)} item(ns) de {len(fontes)} fonte(s)")
    return itens, False
