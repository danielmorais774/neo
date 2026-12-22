"""Dados oficiais da economia brasileira: série, período, valor, unidade e fonte.

F10 do plano de pesquisa (docs/pesquisa-web-implementacao-plan.md). O número de um
índice (IPCA, Selic) NUNCA sai de um snippet de busca nem da memória do modelo
(``fai_20261202_ptxj``: planilha com IPCA "digitado de cabeça"). Sai daqui, da API
oficial, com a série e o período dizendo de onde veio.

Duas fontes, as duas oficiais e sem chave:

- **BCB SGS** (``api.bcb.gov.br/dados/serie/bcdata.sgs.N``): todas as séries.
- **IBGE SIDRA** (``apisidra.ibge.gov.br``): o IPCA e o INPC. Quando a série tem as
  duas, o código consulta as DUAS e compara período a período: ``conferido`` só
  quando os valores batem; divergência sai com os dois números, nunca escolhida
  calada.

Tudo aqui é função pura ou HTTP simples: nada de LLM decidindo a série (o modelo
só escolhe a CHAVE do catálogo; o código monta a consulta).
"""

from __future__ import annotations

import asyncio
import calendar
import logging
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

logger = logging.getLogger(__name__)

SGS_URL = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados"
SIDRA_URL = "https://apisidra.ibge.gov.br/values/t/{tabela}/n1/all/v/{variavel}/p/{periodo}"


@dataclass(frozen=True)
class Serie:
    chave: str
    nome: str
    unidade: str
    periodicidade: str  # "mensal" | "diaria"
    sgs: int
    #: (tabela, variável) do SIDRA, quando o IBGE publica a mesma série.
    sidra: tuple[int, int] | None = None
    #: O que o número é, em uma frase: o modelo repete, não interpreta.
    descricao: str = ""
    aliases: tuple[str, ...] = ()


CATALOGO: tuple[Serie, ...] = (
    Serie(
        "ipca", "IPCA — variação mensal", "% no mês", "mensal", 433, (1737, 63),
        "Índice Nacional de Preços ao Consumidor Amplo, variação em relação ao mês anterior (IBGE).",
        ("ipca mensal", "inflação", "inflacao"),
    ),
    Serie(
        "ipca_12m", "IPCA — acumulado em 12 meses", "% em 12 meses", "mensal", 13522, (1737, 2265),
        "IPCA acumulado nos 12 meses que terminam no mês indicado (IBGE).",
        ("ipca acumulado", "inflacao 12 meses", "inflação 12 meses"),
    ),
    Serie(
        "inpc", "INPC — variação mensal", "% no mês", "mensal", 188, (1736, 44),
        "Índice Nacional de Preços ao Consumidor, variação mensal (IBGE).",
    ),
    Serie(
        "igpm", "IGP-M — variação mensal", "% no mês", "mensal", 189, None,
        "Índice Geral de Preços do Mercado, variação mensal (FGV, divulgado pelo BCB).",
        ("igp-m", "igp m"),
    ),
    Serie(
        "selic_meta", "Meta da taxa Selic", "% ao ano", "diaria", 432, None,
        "Meta da taxa Selic definida pelo Copom, vigente em cada data (BCB).",
        ("selic",),
    ),
    Serie(
        "dolar_ptax", "Dólar comercial — venda", "R$ por US$", "diaria", 1, None,
        "Taxa de câmbio livre do dólar americano, venda, fechamento do dia (BCB).",
        ("dólar", "dolar", "ptax", "usd"),
    ),
    # As outras moedas da PTAX (fai_20261211_bjyx: sem o euro, "dólar e euro" repetia o
    # dólar e caía na web). Códigos conferidos em 11/12, valor a valor, contra a API PTAX
    # (Olinda, CotacaoMoedaPeriodo) nos fechamentos de 08 e 09/12. Todos de venda; o
    # código seguinte de cada um é o de compra.
    *(
        Serie(
            chave, f"{nome} — venda (PTAX)", f"R$ por {unidade}", "diaria", sgs, None,
            f"Taxa de câmbio PTAX {de} {nome.lower()}, venda, fechamento do dia (BCB).",
            apelidos,
        )
        for chave, nome, unidade, de, sgs, apelidos in (
            ("euro_ptax", "Euro", "euro", "do", 21619, ("euro", "eur", "€")),
            ("iene_ptax", "Iene", "iene", "do", 21621, ("iene", "yen", "jpy")),
            ("libra_ptax", "Libra esterlina", "libra", "da", 21623, ("libra", "libra esterlina", "gbp")),
            ("franco_suico_ptax", "Franco suíço", "franco suíço", "do", 21625,
             ("franco suíço", "franco suico", "chf")),
            ("coroa_dinamarquesa_ptax", "Coroa dinamarquesa", "coroa dinamarquesa", "da", 21627, ("dkk",)),
            ("coroa_norueguesa_ptax", "Coroa norueguesa", "coroa norueguesa", "da", 21629, ("nok",)),
            ("coroa_sueca_ptax", "Coroa sueca", "coroa sueca", "da", 21631, ("sek",)),
            ("dolar_australiano_ptax", "Dólar australiano", "dólar australiano", "do", 21633,
             ("dólar australiano", "dolar australiano", "aud")),
            ("dolar_canadense_ptax", "Dólar canadense", "dólar canadense", "do", 21635,
             ("dólar canadense", "dolar canadense", "cad")),
        )
    ),
)

_POR_CHAVE = {s.chave: s for s in CATALOGO}
CHAVES = tuple(_POR_CHAVE)


def serie_por_nome(nome: str) -> Serie | None:
    """A série pela chave ou por um apelido (``"selic"``, ``"inflação"``)."""
    n = re.sub(r"\s+", " ", (nome or "").strip().lower()).replace("-", "_")
    if n in _POR_CHAVE:
        return _POR_CHAVE[n]
    for s in CATALOGO:
        if n == s.chave.replace("_", " ") or n in s.aliases or n.replace("_", " ") in s.aliases:
            return s
    return None


# ── período ───────────────────────────────────────────────────────────────────

_RE_PERIODO = re.compile(r"^\s*(\d{4})-(\d{2})(?:-(\d{2}))?\s*$")


class PeriodoInvalido(ValueError):
    pass


def _ponta(txt: str, fim: bool) -> date:
    m = _RE_PERIODO.match(txt or "")
    if not m:
        raise PeriodoInvalido(f"período '{txt}' não é AAAA-MM nem AAAA-MM-DD")
    ano, mes = int(m.group(1)), int(m.group(2))
    if not 1 <= mes <= 12:
        raise PeriodoInvalido(f"mês {mes} não existe em '{txt}'")
    if m.group(3):
        try:
            return date(ano, mes, int(m.group(3)))
        except ValueError as e:
            raise PeriodoInvalido(f"data '{txt}' não existe") from e
    return date(ano, mes, calendar.monthrange(ano, mes)[1] if fim else 1)


def intervalo(periodo: str) -> tuple[date, date]:
    """``"2025-10"`` → o mês inteiro; ``"2025-01..2025-10"`` → do 1º ao último."""
    partes = [p for p in re.split(r"\.\.|\s+a\s+|/", (periodo or "").strip()) if p.strip()]
    if len(partes) == 1:
        return _ponta(partes[0], False), _ponta(partes[0], True)
    if len(partes) == 2:
        ini, fim = _ponta(partes[0], False), _ponta(partes[1], True)
        if ini > fim:
            raise PeriodoInvalido("o período começa depois de terminar")
        return ini, fim
    raise PeriodoInvalido("use AAAA-MM, AAAA-MM-DD ou AAAA-MM..AAAA-MM")


# ── consultas ─────────────────────────────────────────────────────────────────


@dataclass
class Ponto:
    #: ``AAAA-MM`` (mensal) ou ``AAAA-MM-DD`` (diária)
    quando: str
    valor: Decimal


@dataclass
class Leitura:
    fonte: str
    link: str
    pontos: list[Ponto] = field(default_factory=list)
    erro: str = ""


def _decimal(v: Any) -> Decimal | None:
    try:
        return Decimal(str(v).strip())
    except (InvalidOperation, ValueError):
        return None


def _quando_sgs(data_br: str, periodicidade: str) -> str:
    d, m, a = data_br.split("/")
    return f"{a}-{m}" if periodicidade == "mensal" else f"{a}-{m}-{d}"


def link_sgs(serie: Serie) -> str:
    return f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{serie.sgs}/dados?formato=json"


def link_sidra(tabela: int, variavel: int) -> str:
    return f"https://sidra.ibge.gov.br/tabela/{tabela}"


async def _get_json(cli: httpx.AsyncClient, url: str, params: dict | None = None) -> Any:
    r = await cli.get(url, params=params)
    if r.status_code == 404:
        return []  # SGS responde 404 a uma janela sem nenhum dado
    r.raise_for_status()
    return r.json()


async def ler_sgs(cli: httpx.AsyncClient, serie: Serie, ini: date | None, fim: date | None) -> Leitura:
    """Pontos da série no SGS; sem período, o último valor publicado."""
    leitura = Leitura(f"Banco Central do Brasil (SGS, série {serie.sgs})", link_sgs(serie))
    try:
        if ini is None or fim is None:
            url = SGS_URL.format(codigo=serie.sgs) + "/ultimos/1"
            dados = await _get_json(cli, url, {"formato": "json"})
        else:
            url = SGS_URL.format(codigo=serie.sgs)
            dados = await _get_json(cli, url, {
                "formato": "json",
                "dataInicial": ini.strftime("%d/%m/%Y"),
                "dataFinal": fim.strftime("%d/%m/%Y"),
            })
        for d in dados or []:
            v = _decimal(d.get("valor"))
            if v is not None and d.get("data"):
                leitura.pontos.append(Ponto(_quando_sgs(d["data"], serie.periodicidade), v))
    except (httpx.HTTPError, ValueError, KeyError) as e:
        leitura.erro = f"{type(e).__name__}: {str(e)[:120]}"
    return leitura


async def ler_sidra(cli: httpx.AsyncClient, serie: Serie, ini: date | None, fim: date | None) -> Leitura | None:
    """Mesma série no SIDRA (só mensais do IBGE). ``None`` = a série não tem."""
    if serie.sidra is None:
        return None
    tabela, variavel = serie.sidra
    leitura = Leitura(f"IBGE (SIDRA, tabela {tabela}, variável {variavel})", link_sidra(tabela, variavel))
    if ini is None or fim is None:
        periodo = "last"
    elif (ini.year, ini.month) == (fim.year, fim.month):
        periodo = f"{ini.year}{ini.month:02d}"
    else:
        periodo = f"{ini.year}{ini.month:02d}-{fim.year}{fim.month:02d}"
    try:
        dados = await _get_json(
            cli, SIDRA_URL.format(tabela=tabela, variavel=variavel, periodo=periodo), {"formato": "json"}
        )
        for d in (dados or [])[1:]:  # a 1ª linha é o cabeçalho
            v = _decimal(d.get("V"))
            mes = str(d.get("D3C") or "")
            if v is not None and len(mes) == 6:
                leitura.pontos.append(Ponto(f"{mes[:4]}-{mes[4:]}", v))
    except (httpx.HTTPError, ValueError, KeyError) as e:
        leitura.erro = f"{type(e).__name__}: {str(e)[:120]}"
    return leitura


# ── a resposta ────────────────────────────────────────────────────────────────


def texto_valor(v: Decimal, unidade: str) -> str:
    """``0,09% no mês``: vírgula decimal, a unidade junto do número."""
    n = format(v.normalize(), "f")
    if "." not in n:
        n += ".00"
    elif len(n.split(".")[1]) < 2:
        n += "0"
    n = n.replace(".", ",")
    if unidade.startswith("% "):
        return f"{n}% {unidade[2:]}"
    if unidade.startswith("R$ por "):
        return f"R$ {n} {unidade[3:]}"
    return f"{n} {unidade}"


def comparar(sgs: Leitura, sidra: Leitura | None) -> tuple[str, list[dict[str, str]]]:
    """``("conferido"|"divergente"|"uma_fonte", divergências)`` período a período."""
    if sidra is None or sidra.erro or not sidra.pontos or not sgs.pontos:
        return "uma_fonte", []
    a = {p.quando: p.valor for p in sgs.pontos}
    b = {p.quando: p.valor for p in sidra.pontos}
    comuns = sorted(set(a) & set(b))
    if not comuns:
        return "uma_fonte", []
    div = [
        {"periodo": q, "bcb": str(a[q]), "ibge": str(b[q])}
        for q in comuns
        if abs(a[q] - b[q]) > Decimal("0.005")
    ]
    return ("divergente" if div else "conferido"), div


async def consultar(
    serie: Serie, periodo: str | None, *, prazo_s: float, pontos_max: int, user_agent: str
) -> dict[str, Any]:
    """Resposta da tool: pontos com valor, unidade e fonte; ``ok=False`` diz por quê."""
    ini = fim = None
    if periodo and periodo.strip():
        ini, fim = intervalo(periodo)
    async with httpx.AsyncClient(
        timeout=prazo_s, headers={"User-Agent": user_agent, "Accept": "application/json"}, follow_redirects=True
    ) as cli:
        sgs, sidra = await asyncio.gather(ler_sgs(cli, serie, ini, fim), ler_sidra(cli, serie, ini, fim))
        if not sgs.pontos and not (sidra and sidra.pontos):
            ultimo = await ler_sgs(cli, serie, None, None) if not sgs.erro else None
            return _vazio(serie, periodo, sgs, sidra, ultimo)
    base = sgs if sgs.pontos else sidra
    estado, divergencias = comparar(sgs, sidra)
    pontos = sorted(base.pontos, key=lambda p: p.quando)
    cortado = len(pontos) > pontos_max
    pontos = pontos[-pontos_max:]
    fontes = [{"nome": leitura.fonte, "link": leitura.link} for leitura in (sgs, sidra) if leitura and leitura.pontos]
    resposta: dict[str, Any] = {
        "ok": True,
        "serie": serie.nome,
        "chave": serie.chave,
        "o_que_e": serie.descricao,
        "unidade": serie.unidade,
        "periodicidade": serie.periodicidade,
        "valores": [
            {"periodo": p.quando, "valor": str(p.valor), "texto": texto_valor(p.valor, serie.unidade)}
            for p in pontos
        ],
        "fontes": fontes,
        "conferencia": {
            "conferido": "os dois órgãos publicam o mesmo valor em todos os períodos",
            "divergente": "BCB e IBGE publicam valores DIFERENTES: diga os dois, não escolha",
            "uma_fonte": "só uma fonte respondeu ou a série só existe numa",
        }[estado],
        "estado_conferencia": estado,
    }
    if divergencias:
        resposta["divergencias"] = divergencias
    falhas = [f"{leitura.fonte}: {leitura.erro}" for leitura in (sgs, sidra) if leitura and leitura.erro]
    if falhas:
        resposta["fontes_que_falharam"] = falhas
    if cortado:
        resposta["aviso"] = f"o período tem mais de {pontos_max} valores: saíram os {pontos_max} mais recentes."
    resposta["proximo_passo"] = (
        "Use o valor, a unidade e a fonte exatamente como vieram, com o período. Não arredonde nem "
        "recalcule. Se pedirem mais séries, chame de novo com outra `serie`."
    )
    return resposta


def _vazio(serie: Serie, periodo: str | None, sgs: Leitura, sidra: Leitura | None, ultimo: Leitura | None) -> dict[str, Any]:
    erros = [f"{leitura.fonte}: {leitura.erro}" for leitura in (sgs, sidra) if leitura and leitura.erro]
    if erros:
        return {
            "ok": False,
            "erro": "as fontes oficiais não responderam",
            "fontes_que_falharam": erros,
            "proximo_passo": (
                "Não invente o número. Diga ao Daniel que a API oficial não respondeu agora e, se ele "
                "quiser, tente de novo mais tarde."
            ),
        }
    out: dict[str, Any] = {
        "ok": False,
        "erro": f"a série {serie.nome} não tem valor publicado em '{periodo}'",
    }
    if ultimo and ultimo.pontos:
        u = ultimo.pontos[-1]
        out["ultimo_publicado"] = {"periodo": u.quando, "texto": texto_valor(u.valor, serie.unidade)}
    out["proximo_passo"] = (
        "Esse período ainda não saiu ou está fora da série. Diga isso e, se houver, o último valor "
        "publicado; não estime."
    )
    return out
