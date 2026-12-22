#!/usr/bin/env python3
"""Tabela (CSV, TSV, XLSX): perfil e agregação numa passada, com memória constante.

Por que existe (neo-core/docs/material-do-turno-e-tabelas-plan.md): o Neo escrevia
pandas na hora e errava o tipo de coisa que código acerta sempre. Na session-8dd37b6c
ele somou "por hora" pela hora do relógio (``dt.hour``), juntando as 22h de dias
diferentes e listando como zero horas que o arquivo nem cobria; supôs o fuso sem
conferir; e releu o arquivo inteiro a cada rodada, num sandbox de 1 GB.

Aqui essas decisões ficam no código:

- período é o INSTANTE truncado, com a data ("27/11/2026 22h"). Somar todos os dias
  na mesma hora existe, mas tem nome próprio (``hora_do_dia``) e diz isso no rótulo;
- o fuso sai de prova no próprio arquivo (número de horário Unix em outra coluna da
  linha que bate com a data) ou de ``--fuso-origem``. Sem nenhum dos dois, não converte
  e avisa;
- a saída diz de quando a quando vão os dados e quais horas/dias dentro dessa janela
  não têm linha. Fora dela o arquivo não diz nada;
- cada linha entra num grupo e no total, então a soma dos grupos sempre fecha com o
  total. Linha sem data legível ou sem valor numérico aparece contada, não some;
- lê em fluxo: a memória depende do número de grupos, não do tamanho do arquivo.

Uso:
    tabela.py perfil  ARQ [--fuso America/Fortaleza] [--tempo-max 20] [--max-chars 4000]
    tabela.py agrupar ARQ --por COL[:periodo] [--por COL2] [--tambem-por COL3[:periodo]]
                          [--soma COL] [--media COL]
                          [--min COL] [--max COL] [--filtro COL=VALOR] [--filtro COL~TRECHO]
                          [--fuso DESTINO] [--fuso-origem ORIGEM [--forcar]]
                          [--max-grupos 100] [--json]

Períodos: hora, dia, semana, mes, ano (com a data) · hora_do_dia, dia_da_semana
(somando todos os dias). ARQ pode ser URL http(s): o arquivo é baixado antes.

Só stdlib, mais openpyxl para .xlsx quando estiver instalado (está no sandbox).
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shlex
import sys
import tempfile
import time
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta, timezone, tzinfo
from decimal import Decimal, InvalidOperation
from typing import Any, Iterator

try:  # 3.9+: sempre presente; o try só protege um python sem tzdata
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]

#: Linhas lidas antes de decidir o tipo de cada coluna e procurar a prova do fuso.
LINHAS_DE_AMOSTRA = 2000
#: Linhas em que se procura o número de horário Unix que prova o fuso.
LINHAS_DA_PROVA = 500
#: Fração mínima dos valores preenchidos da amostra para a coluna ter um tipo.
FRACAO_DO_TIPO = 0.95
#: Valores distintos acompanhados por coluna de texto no perfil.
DISTINTOS_MAX = 1000
#: Teto de grupos na memória: acima disto, o agrupamento escolhido não é um resumo.
GRUPOS_NA_MEMORIA_MAX = 200_000
#: Teto do download quando ARQ é URL.
URL_MAX_MB = 500
#: Buracos (horas/dias sem linha) listados um a um; acima disto, só a contagem.
BURACOS_LISTADOS_MAX = 30

_VAZIOS = {"", "na", "n/a", "null", "none", "nan", "-", "—", "#n/a"}
_RE_NUM = re.compile(r"^[+-]?(?:\d+(?:[.,]\d+)*|[.,]\d+)(?:[eE][+-]?\d+)?$")
_RE_MOEDA = re.compile(r"^([+-]?)\s*(?:R\$|US\$|U\$|\$|€|£)\s*")
_RE_EPOCH = re.compile(r"(?<!\d)(1\d{9})(?:\d{3})?(?!\d)")
#: Começo de qualquer data que este leitor entende (barato: evita strptime em texto).
_RE_CARA_DE_DATA = re.compile(r"^\d{1,4}[-/]\d{1,2}[-/]\d{2,4}")
_FORMATOS = (
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%d/%m/%Y",
    "%d-%m-%Y %H:%M:%S",
    "%d-%m-%Y %H:%M",
    "%d-%m-%Y",
    "%Y/%m/%d %H:%M:%S",
    "%Y/%m/%d %H:%M",
    "%Y/%m/%d",
    "%d/%m/%y %H:%M:%S",
    "%d/%m/%y %H:%M",
    "%d/%m/%y",
)
_PERIODOS = {
    "hora": "hora", "hour": "hora", "horas": "hora",
    "dia": "dia", "day": "dia", "dias": "dia", "data": "dia", "date": "dia",
    "semana": "semana", "week": "semana",
    "mes": "mes", "mês": "mes", "month": "mes", "meses": "mes",
    "ano": "ano", "year": "ano",
    "hora_do_dia": "hora_do_dia", "hour_of_day": "hora_do_dia",
    "dia_da_semana": "dia_da_semana", "weekday": "dia_da_semana",
}
_DIAS_DA_SEMANA = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")
_ROTULO_PERIODO = {
    "hora": "por hora (data + hora)",
    "dia": "por dia",
    "semana": "por semana (começando na segunda)",
    "mes": "por mês",
    "ano": "por ano",
    "hora_do_dia": "por hora do dia, SOMANDO todos os dias",
    "dia_da_semana": "por dia da semana, SOMANDO todas as semanas",
}


class ErroDeUso(Exception):
    """Pedido que não dá para atender: a mensagem vai para quem chamou, sem traceback."""


# ── valores ────────────────────────────────────────────────────────────────────


def vazio(valor: Any) -> bool:
    return valor is None or (isinstance(valor, str) and valor.strip().lower() in _VAZIOS)


def numero(valor: Any) -> Decimal | None:
    """Número de texto em formato BR ("1.234,56", "R$ 3,50") ou US ("1,234.56")."""
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, (int, float, Decimal)):
        try:
            d = Decimal(str(valor))
        except InvalidOperation:
            return None
        return d if d.is_finite() else None
    if not isinstance(valor, str):
        return None
    s = valor.strip().replace(" ", "").replace(" ", "")
    m = _RE_MOEDA.match(s)
    if m:
        s = m.group(1) + s[m.end():]
    if s.endswith("%"):
        s = s[:-1]
    if not s or not _RE_NUM.match(s):
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".") if s.count(",") == 1 else s.replace(",", "")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def data_hora(valor: Any) -> datetime | None:
    """Data/hora de texto ISO ("2026-11-28 09:01:16.464", com ou sem fuso) ou BR."""
    if isinstance(valor, datetime):
        return valor
    if isinstance(valor, date):
        return datetime(valor.year, valor.month, valor.day)
    if not isinstance(valor, str):
        return None
    s = valor.strip()
    # Só dígitos é número (20261128 também passaria no fromisoformat).
    if len(s) < 8 or s.isdigit() or not _RE_CARA_DE_DATA.match(s):
        return None
    if len(s) >= 10 and s[4] == "-" and s[:4].isdigit():
        t = s[:-1] + "+00:00" if s.endswith(("Z", "z")) else s
        try:
            return datetime.fromisoformat(t)
        except ValueError:
            pass
    for formato in _FORMATOS:
        try:
            return datetime.strptime(s, formato)
        except ValueError:
            continue
    return None


def zona(nome: str) -> tzinfo:
    """``UTC``, ``-03:00``/``+0530`` ou um nome IANA (``America/Fortaleza``)."""
    n = (nome or "").strip()
    if n.upper() in ("UTC", "Z", "GMT"):
        return timezone.utc
    m = re.fullmatch(r"(?:UTC|GMT)?([+-])(\d{1,2}):?(\d{2})?", n, re.IGNORECASE)
    if m:
        minutos = int(m.group(2)) * 60 + int(m.group(3) or 0)
        return timezone(timedelta(minutes=minutos if m.group(1) == "+" else -minutos))
    if ZoneInfo is None:
        raise ErroDeUso(f"fuso '{n}': este python não tem a base de fusos (use -03:00)")
    try:
        return ZoneInfo(n)
    except Exception as exc:  # noqa: BLE001 — ZoneInfoNotFoundError, ValueError
        raise ErroDeUso(f"fuso desconhecido: '{n}' (use UTC, -03:00 ou America/Fortaleza)") from exc


def nome_do_deslocamento(minutos: int) -> str:
    if minutos == 0:
        return "UTC"
    sinal = "+" if minutos > 0 else "-"
    h, m = divmod(abs(minutos), 60)
    return f"UTC{sinal}{h:02d}:{m:02d}"


def fmt(valor: Decimal | None, casas: int = 6) -> str:
    if valor is None:
        return "—"
    q = valor
    if isinstance(valor.as_tuple().exponent, int) and valor.as_tuple().exponent < -casas:
        try:
            q = valor.quantize(Decimal(1).scaleb(-casas))
        except InvalidOperation:  # número grande demais para a precisão: mostra como veio
            q = valor
    texto = format(q, "f")
    if "." in texto:
        texto = texto.rstrip("0").rstrip(".")
    return "0" if texto in ("-0", "") else texto


def curto(valor: Any, n: int = 40) -> str:
    texto = str(valor).replace("\n", " ").strip()
    return texto if len(texto) <= n else texto[: n - 1] + "…"


# ── leitura em fluxo ─────────────────────────────────────────────────────────


class Tabela:
    """Cabeçalho + linhas em fluxo, com as primeiras linhas guardadas para inferir.

    ``tipos`` (data/numero/texto/vazia) é decidido na amostra; ``prova_do_fuso``
    procura, nas primeiras linhas, um número de horário Unix noutra coluna que bata
    com a coluna de data: é o que diz se "09:01" está em UTC ou no horário local.
    """

    def __init__(self, fonte: str, *, sep: str | None = None, aba: str | None = None) -> None:
        self.fonte = fonte
        self._temporario: str | None = None
        caminho = self._baixar(fonte) if fonte.startswith(("http://", "https://")) else fonte
        if not os.path.exists(caminho):
            raise ErroDeUso(f"arquivo não encontrado: {fonte}")
        self.caminho = caminho
        self.tamanho = os.path.getsize(caminho)
        self.sep: str | None = None
        self.aba: str | None = None
        self.abas: list[str] = []
        ext = os.path.splitext(caminho)[1].lower()
        if ext in (".xlsx", ".xlsm"):
            self._linhas = self._ler_xlsx(caminho, aba)
        else:
            self._linhas = self._ler_csv(caminho, sep)
        try:
            cabecalho = next(self._linhas)
        except StopIteration:
            raise ErroDeUso("tabela vazia (nem cabeçalho)") from None
        self.cabecalho = _nomes_unicos([str(c if c is not None else "").strip() for c in cabecalho])
        self.amostra: list[list[Any]] = []
        for linha in self._linhas:
            self.amostra.append(self._ajustar(linha))
            if len(self.amostra) >= LINHAS_DE_AMOSTRA:
                break
        self.tipos = self._inferir()
        self.prova_do_fuso = self._provar_fusos()

    # -- fontes ---------------------------------------------------------------

    def _baixar(self, url: str) -> str:
        teto = URL_MAX_MB * 1024 * 1024
        sufixo = os.path.splitext(url.split("?", 1)[0])[1] or ".csv"
        fd, destino = tempfile.mkstemp(prefix="tabela-", suffix=sufixo)
        self._temporario = destino
        with os.fdopen(fd, "wb") as saida, urllib.request.urlopen(url, timeout=60) as resp:  # noqa: S310 — o proxy do sandbox decide o que sai
            lidos = 0
            while True:
                bloco = resp.read(1 << 20)
                if not bloco:
                    break
                lidos += len(bloco)
                if lidos > teto:
                    raise ErroDeUso(f"o arquivo da URL passa de {URL_MAX_MB} MB")
                saida.write(bloco)
        return destino

    def _ler_csv(self, caminho: str, sep: str | None) -> Iterator[list[Any]]:
        arquivo = open(caminho, encoding="utf-8-sig", errors="replace", newline="")  # noqa: SIM115 — fecha no fim do gerador
        amostra = arquivo.read(65536)
        arquivo.seek(0)
        if sep:
            self.sep = "\t" if sep in ("\\t", "tab") else sep
        else:
            try:
                self.sep = csv.Sniffer().sniff(amostra, delimiters=",;\t|").delimiter
            except csv.Error:
                self.sep = "\t" if caminho.lower().endswith((".tsv", ".tab")) else ","
        csv.field_size_limit(sys.maxsize)

        def gerar() -> Iterator[list[Any]]:
            with arquivo:
                yield from csv.reader(arquivo, delimiter=self.sep)

        return gerar()

    def _ler_xlsx(self, caminho: str, aba: str | None) -> Iterator[list[Any]]:
        try:
            import openpyxl  # noqa: PLC0415 — só quando a tabela é planilha
        except ImportError:
            raise ErroDeUso("este python não lê .xlsx (falta openpyxl): exporte como CSV") from None
        livro = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
        self.abas = list(livro.sheetnames)
        if aba and aba not in self.abas:
            raise ErroDeUso(f"aba '{aba}' não existe; abas: {', '.join(self.abas)}")
        folha = livro[aba] if aba else livro[self.abas[0]]
        self.aba = folha.title

        def gerar() -> Iterator[list[Any]]:
            try:
                achou_cabecalho = False
                for linha in folha.iter_rows(values_only=True):
                    valores = list(linha)
                    if not achou_cabecalho:
                        if all(vazio(v) for v in valores):
                            continue  # linhas em branco antes do cabeçalho
                        achou_cabecalho = True
                    yield valores
            finally:
                livro.close()

        return gerar()

    def _ajustar(self, linha: list[Any]) -> list[Any]:
        n = len(self.cabecalho)
        if len(linha) < n:
            return list(linha) + [None] * (n - len(linha))
        return list(linha[:n])

    def linhas(self) -> Iterator[list[Any]]:
        """A amostra e o resto do arquivo, uma vez só."""
        yield from self.amostra
        for linha in self._linhas:
            yield self._ajustar(linha)

    def fechar(self) -> None:
        if self._temporario:
            try:
                os.unlink(self._temporario)
            except OSError:
                pass

    # -- inferência -------------------------------------------------------------

    def _inferir(self) -> list[str]:
        tipos: list[str] = []
        for i in range(len(self.cabecalho)):
            valores = [ln[i] for ln in self.amostra if not vazio(ln[i])]
            if not valores:
                tipos.append("vazia")
                continue
            if _quase_todos(valores, data_hora):
                tipos.append("data")
            elif _quase_todos(valores, numero):
                tipos.append("numero")
            else:
                tipos.append("texto")
        return tipos

    def colunas_de_data(self) -> list[int]:
        return [i for i, t in enumerate(self.tipos) if t == "data"]

    def _provar_fusos(self) -> dict[int, dict[str, Any]]:
        """Por coluna de data sem fuso no texto: o deslocamento que o arquivo prova."""
        provas: dict[int, dict[str, Any]] = {}
        for i in self.colunas_de_data():
            votos: Counter[int] = Counter()
            origem: Counter[str] = Counter()
            linhas_com_data = 0
            for linha in self.amostra[:LINHAS_DA_PROVA]:
                dt = data_hora(linha[i])
                if dt is None or dt.tzinfo is not None:
                    continue
                linhas_com_data += 1
                voto = _voto_do_epoch(linha, i, dt)
                if voto is not None:
                    votos[voto[0]] += 1
                    origem[self.cabecalho[voto[1]]] += 1
            if not votos:
                continue
            deslocamento, n = votos.most_common(1)[0]
            total = sum(votos.values())
            if n >= min(3, linhas_com_data) and n >= 0.9 * total:
                provas[i] = {
                    "deslocamento_min": deslocamento,
                    "fuso": nome_do_deslocamento(deslocamento),
                    "coluna": origem.most_common(1)[0][0],
                    "linhas": n,
                    "de": linhas_com_data,
                }
        return provas


def _quase_todos(valores: list[Any], conversor: Any) -> bool:
    """Pelo menos ``FRACAO_DO_TIPO`` dos valores convertem? Desiste cedo quando já não dá."""
    # Amostra pequena: uma célula ruim ("ontem" numa coluna de datas) não pode
    # rebaixar a coluna inteira para texto.
    falhas_max = max(int((1 - FRACAO_DO_TIPO) * len(valores)), 1 if len(valores) >= 4 else 0)
    falhas = 0
    for v in valores:
        if conversor(v) is None:
            falhas += 1
            if falhas > falhas_max:
                return False
    return True


def _voto_do_epoch(linha: list[Any], col_data: int, dt: datetime) -> tuple[int, int] | None:
    """(deslocamento em minutos, coluna) quando um horário Unix da linha bate com ``dt``."""
    for j, valor in enumerate(linha):
        if j == col_data or valor is None or isinstance(valor, (datetime, date)):
            continue
        texto = valor if isinstance(valor, str) else str(valor)
        for m in _RE_EPOCH.finditer(texto):
            utc = datetime.fromtimestamp(int(m.group(1)), timezone.utc).replace(tzinfo=None)
            delta = (dt - utc).total_seconds()
            if abs(delta) > 14 * 3600:
                continue
            quarto = round(delta / 900) * 900
            if abs(delta - quarto) <= 90:
                return int(quarto // 60), j
    return None


def _nomes_unicos(nomes: list[str]) -> list[str]:
    vistos: Counter[str] = Counter()
    saida = []
    for i, nome in enumerate(nomes):
        base = nome or f"coluna_{i + 1}"
        vistos[base] += 1
        saida.append(base if vistos[base] == 1 else f"{base}_{vistos[base]}")
    return saida


def _coluna(tabela: Tabela, nome: str) -> int:
    if nome in tabela.cabecalho:
        return tabela.cabecalho.index(nome)
    baixo = [c.lower() for c in tabela.cabecalho]
    if nome.lower() in baixo:
        return baixo.index(nome.lower())
    raise ErroDeUso(
        f"coluna '{nome}' não existe. Colunas: {', '.join(tabela.cabecalho[:60])}"
        + (" …" if len(tabela.cabecalho) > 60 else "")
    )


# ── fuso ───────────────────────────────────────────────────────────────────────


class Relogio:
    """Converte a data de uma coluna para o horário em que os grupos são contados."""

    def __init__(
        self,
        tabela: Tabela,
        col: int,
        *,
        destino: str | None,
        origem: str | None,
        forcar: bool,
    ) -> None:
        self.destino_nome = destino
        self.destino = zona(destino) if destino else None
        self.prova = tabela.prova_do_fuso.get(col)
        self.aviso = ""
        self.origem: tzinfo | None = None
        self.origem_texto = ""
        informada = zona(origem) if origem and origem.lower() != "local" else None
        if origem and origem.lower() == "local":
            if self.destino is None:
                raise ErroDeUso("--fuso-origem local precisa de --fuso (qual é o local?)")
            informada = self.destino
        if self.prova is not None:
            provada = timezone(timedelta(minutes=self.prova["deslocamento_min"]))
            texto_prova = (
                f"{self.prova['fuso']} (prova: o horário Unix na coluna "
                f"'{self.prova['coluna']}' bate com a data em {self.prova['linhas']} de "
                f"{self.prova['de']} linhas conferidas)"
            )
            if informada is not None and not _mesmo_deslocamento(informada, provada, tabela, col):
                if forcar:
                    self.origem, self.origem_texto = informada, f"{origem} (informado com --forcar)"
                    self.aviso = f"O arquivo indica {self.prova['fuso']}; usei {origem} porque veio --forcar."
                else:
                    self.origem, self.origem_texto = provada, texto_prova
                    self.aviso = (
                        f"Ignorei --fuso-origem {origem}: o arquivo prova {self.prova['fuso']}. "
                        "Se ainda assim quiser o seu, rode de novo com --forcar."
                    )
            else:
                self.origem, self.origem_texto = provada, texto_prova
        elif informada is not None:
            self.origem, self.origem_texto = informada, f"{origem} (informado, sem prova no arquivo)"
        self.converte = self.origem is not None and self.destino is not None
        if self.destino is not None and self.origem is None:
            self.aviso = (
                "NÃO converti: a data não traz fuso e o arquivo não prova qual é. Os grupos "
                "estão no horário como está escrito. Se souber o fuso, rode de novo com "
                "--fuso-origem (UTC, -03:00…) — e diga ao usuário qual foi assumido."
            )

    def __call__(self, dt: datetime) -> datetime:
        if dt.tzinfo is not None:
            alvo = self.destino or timezone.utc
            return dt.astimezone(alvo).replace(tzinfo=None)
        if self.converte:
            return dt.replace(tzinfo=self.origem).astimezone(self.destino).replace(tzinfo=None)
        return dt

    def descricao(self, tem_fuso_no_texto: bool) -> str:
        if tem_fuso_no_texto:
            onde = self.destino_nome or "UTC"
            return f"a data traz o fuso no texto · mostrado em {onde}"
        if self.converte:
            return f"o arquivo está em {self.origem_texto} · mostrado em {self.destino_nome}"
        if self.origem is not None:
            return (
                f"o arquivo está em {self.origem_texto} · sem conversão "
                "(passe --fuso para mostrar no horário do usuário)"
            )
        return "a data não traz fuso e o arquivo não prova qual é · horário como está escrito"


def _mesmo_deslocamento(a: tzinfo, b: tzinfo, tabela: Tabela, col: int) -> bool:
    for linha in tabela.amostra:
        dt = data_hora(linha[col])
        if dt is not None and dt.tzinfo is None:
            return dt.replace(tzinfo=a).utcoffset() == dt.replace(tzinfo=b).utcoffset()
    return True


# ── agrupar ─────────────────────────────────────────────────────────────────────


class Conta:
    __slots__ = ("linhas", "somas", "n", "minimos", "maximos")

    def __init__(self, medidas: list[int]) -> None:
        self.linhas = 0
        self.somas = {c: Decimal(0) for c in medidas}
        self.n = {c: 0 for c in medidas}
        self.minimos: dict[int, Decimal] = {}
        self.maximos: dict[int, Decimal] = {}

    def somar(self, valores: dict[int, Decimal | None]) -> None:
        self.linhas += 1
        for c, v in valores.items():
            if v is None:
                continue
            self.somas[c] += v
            self.n[c] += 1
            if c not in self.minimos or v < self.minimos[c]:
                self.minimos[c] = v
            if c not in self.maximos or v > self.maximos[c]:
                self.maximos[c] = v

    def juntar(self, outra: "Conta") -> None:
        self.linhas += outra.linhas
        for c in self.somas:
            self.somas[c] += outra.somas[c]
            self.n[c] += outra.n[c]
            for destino, origem, melhor in (
                (self.minimos, outra.minimos, min),
                (self.maximos, outra.maximos, max),
            ):
                if c in origem:
                    destino[c] = melhor(destino[c], origem[c]) if c in destino else origem[c]


def _balde(dt: datetime, periodo: str) -> tuple[Any, str]:
    if periodo == "hora":
        k = dt.replace(minute=0, second=0, microsecond=0)
        return k, k.strftime("%d/%m/%Y %Hh")
    if periodo == "dia":
        k = dt.date()
        return k, k.strftime("%d/%m/%Y")
    if periodo == "semana":
        k = dt.date() - timedelta(days=dt.weekday())
        return k, "semana de " + k.strftime("%d/%m/%Y")
    if periodo == "mes":
        return (dt.year, dt.month), f"{dt.month:02d}/{dt.year}"
    if periodo == "ano":
        return dt.year, str(dt.year)
    if periodo == "hora_do_dia":
        return dt.hour, f"{dt.hour:02d}h (todos os dias)"
    if periodo == "dia_da_semana":
        return dt.weekday(), f"{_DIAS_DA_SEMANA[dt.weekday()]} (todas as semanas)"
    raise ErroDeUso(f"período desconhecido: {periodo}")


_SEM_DATA = (1, None)  # ordena depois de qualquer data


def _parse_por(tabela: Tabela, especificacoes: list[str]) -> list[tuple[int, str | None]]:
    saida = []
    for espec in especificacoes:
        nome, _, periodo = espec.partition(":")
        col = _coluna(tabela, nome.strip())
        if periodo:
            p = _PERIODOS.get(periodo.strip().lower())
            if p is None:
                raise ErroDeUso(
                    f"período '{periodo}' desconhecido; use: hora, dia, semana, mes, ano, "
                    "hora_do_dia, dia_da_semana"
                )
            if tabela.tipos[col] != "data":
                raise ErroDeUso(f"'{nome}' não é coluna de data (é {tabela.tipos[col]})")
            saida.append((col, p))
        elif tabela.tipos[col] == "data":
            raise ErroDeUso(
                f"'{nome}' é data: diga o período (ex.: --por {nome}:hora, :dia, :mes). "
                "Agrupar pelo valor exato faria um grupo por instante."
            )
        else:
            saida.append((col, None))
    return saida


def _parse_filtros(tabela: Tabela, filtros: list[str]) -> list[tuple[int, str, str]]:
    saida = []
    for f in filtros:
        m = re.fullmatch(r"\s*([^=!~]+?)\s*(!=|=|~)\s*(.*)", f)
        if not m:
            raise ErroDeUso(f"filtro '{f}': use COLUNA=VALOR, COLUNA!=VALOR ou COLUNA~TRECHO")
        saida.append((_coluna(tabela, m.group(1)), m.group(2), m.group(3).strip().lower()))
    return saida


def _passa(linha: list[Any], filtros: list[tuple[int, str, str]]) -> bool:
    for col, op, alvo in filtros:
        valor = "" if vazio(linha[col]) else str(linha[col]).strip().lower()
        if op == "=" and valor != alvo:
            return False
        if op == "!=" and valor == alvo:
            return False
        if op == "~" and alvo not in valor:
            return False
    return True


def agrupar(args: argparse.Namespace) -> dict[str, Any]:
    tabela = Tabela(args.arquivo, sep=args.sep, aba=args.aba)
    try:
        return _agrupar(tabela, args)
    finally:
        tabela.fechar()


class _Visao:
    """Uma quebra do agrupar (a principal ou uma ``--tambem-por``): chave → conta."""

    def __init__(self, por: list[tuple[int, str | None]]) -> None:
        self.por = por
        self.grupos: dict[tuple, Conta] = {}
        self.rotulos: dict[tuple, tuple[str, ...]] = {}


def _agrupar(tabela: Tabela, args: argparse.Namespace) -> dict[str, Any]:
    if not args.por:
        raise ErroDeUso("diga por onde agrupar: --por COLUNA ou --por COLUNA_DE_DATA:hora")
    # A principal combina os --por; cada --tambem-por é outra tabela na MESMA leitura
    # ("por hora, por provedor e por app" numa chamada — na session-7ca3d2a6 foi a
    # falta disso que levou o Neo de volta ao pandas com dt.hour).
    visoes = [_Visao(_parse_por(tabela, args.por))]
    for espec in getattr(args, "tambem_por", None) or []:
        visoes.append(_Visao(_parse_por(tabela, [espec])))
    principal = visoes[0]
    filtros = _parse_filtros(tabela, args.filtro or [])
    pedidas: list[tuple[str, int]] = []
    for op, nomes in (("soma", args.soma), ("media", args.media), ("min", args.min), ("max", args.max)):
        for nome in nomes or []:
            pedidas.append((op, _coluna(tabela, nome)))
    medidas = sorted({c for _, c in pedidas})
    colunas_de_data = sorted({col for v in visoes for col, periodo in v.por if periodo})
    relogios = {
        col: Relogio(tabela, col, destino=args.fuso, origem=args.fuso_origem, forcar=args.forcar)
        for col in colunas_de_data
    }
    total = Conta(medidas)
    sem_numero: Counter[int] = Counter()
    sem_data = 0
    filtradas = 0
    lidas = 0
    fuso_no_texto: dict[int, bool] = {col: False for col in relogios}
    janela: dict[int, list[datetime]] = {}
    for linha in tabela.linhas():
        lidas += 1
        if filtros and not _passa(linha, filtros):
            filtradas += 1
            continue
        # Data de cada coluna de data, uma vez por linha, já no horário dos grupos.
        locais: dict[int, datetime | None] = {}
        for col in colunas_de_data:
            dt = data_hora(linha[col])
            if dt is None:
                locais[col] = None
                continue
            if dt.tzinfo is not None:
                fuso_no_texto[col] = True
            local = relogios[col](dt)
            locais[col] = local
            extremos = janela.setdefault(col, [local, local])
            if local < extremos[0]:
                extremos[0] = local
            if local > extremos[1]:
                extremos[1] = local
        valores: dict[int, Decimal | None] = {}
        for c in medidas:
            v = None if vazio(linha[c]) else numero(linha[c])
            if v is None:
                sem_numero[c] += 1
            valores[c] = v
        for visao in visoes:
            chave: list[Any] = []
            rotulo: list[str] = []
            faltou_data = False
            for col, periodo in visao.por:
                if periodo:
                    local = locais[col]
                    if local is None:
                        faltou_data = True
                        chave.append(_SEM_DATA)
                        rotulo.append("(sem data legível)")
                        continue
                    k, r = _balde(local, periodo)
                    chave.append((0, k))
                    rotulo.append(r)
                else:
                    valor = linha[col]
                    texto = "(vazio)" if vazio(valor) else str(valor).strip()
                    chave.append((0, texto))
                    rotulo.append(texto)
            if faltou_data and visao is principal:
                sem_data += 1
            k = tuple(chave)
            conta = visao.grupos.get(k)
            if conta is None:
                if len(visao.grupos) >= GRUPOS_NA_MEMORIA_MAX:
                    raise ErroDeUso(
                        f"mais de {GRUPOS_NA_MEMORIA_MAX} grupos: isso não é um resumo. Agrupe "
                        "por um período maior ou por uma coluna com menos valores diferentes."
                    )
                conta = visao.grupos[k] = Conta(medidas)
                visao.rotulos[k] = tuple(rotulo)
            conta.somar(valores)
        total.somar(valores)

    nomes = tabela.cabecalho
    colunas_saida = [f"{op}({nomes[c]})" for op, c in pedidas]

    def linha_saida(conta: Conta) -> list[str]:
        vals = []
        for op, c in pedidas:
            if op == "soma":
                vals.append(fmt(conta.somas[c]))
            elif op == "media":
                vals.append(fmt(conta.somas[c] / conta.n[c]) if conta.n[c] else "—")
            elif op == "min":
                vals.append(fmt(conta.minimos.get(c)))
            else:
                vals.append(fmt(conta.maximos.get(c)))
        return vals

    def montar(visao: _Visao) -> dict[str, Any]:
        grupos = visao.grupos
        # Com período: ordem do tempo (é uma série). Só categoria: os maiores primeiro,
        # pela 1ª medida pedida, que é o que se pergunta ("qual modelo gastou mais").
        tem_tempo = any(p for _, p in visao.por)
        ordenadas = sorted(grupos)
        if not tem_tempo:
            op0, c0 = pedidas[0] if pedidas else ("linhas", -1)
            ordenadas = sorted(
                grupos,
                key=lambda k: (grupos[k].somas[c0] if op0 in ("soma", "media") else grupos[k].linhas),
                reverse=True,
            )
        omitidos = None
        mostrar = ordenadas
        if len(ordenadas) > args.max_grupos:
            if tem_tempo:
                metade = max(1, args.max_grupos // 2)
                meio = ordenadas[metade:-metade]
                mostrar = ordenadas[:metade] + ordenadas[-metade:]
                corte_em = metade
            else:
                meio = ordenadas[args.max_grupos:]
                mostrar = ordenadas[: args.max_grupos]
                corte_em = len(mostrar)
            resto = Conta(medidas)
            for k in meio:
                resto.juntar(grupos[k])
            omitidos = {
                "grupos": len(meio),
                "depois_de": corte_em,
                "linhas": resto.linhas,
                "valores": linha_saida(resto),
            }
        return {
            "grupo": [f"{nomes[c]} {_ROTULO_PERIODO[p]}" if p else nomes[c] for c, p in visao.por],
            "colunas": [*(f"{nomes[c]}" for c, _ in visao.por), "linhas", *colunas_saida],
            "grupos": [[*visao.rotulos[k], grupos[k].linhas, *linha_saida(grupos[k])] for k in mostrar],
            "omitidos": omitidos,
        }

    meta: dict[str, Any] = {
        "arquivo": os.path.basename(tabela.fonte.split("?", 1)[0]),
        "linhas_lidas": lidas,
        "linhas_filtradas_fora": filtradas,
        "filtro": list(args.filtro or []),
        "separador": tabela.sep,
        "aba": tabela.aba,
        "grupo": montar(principal)["grupo"],
        "fuso": {nomes[c]: r.descricao(fuso_no_texto[c]) for c, r in relogios.items()},
        "avisos": [r.aviso for r in relogios.values() if r.aviso],
        "janela": {},
        "sem_data_legivel": sem_data,
        "sem_valor_numerico": {nomes[c]: n for c, n in sem_numero.items() if n},
    }
    buracos: dict[str, Any] = {}
    for col in colunas_de_data:
        if col not in janela:
            continue
        ini, fim = janela[col]
        dias = (fim.date() - ini.date()).days + 1
        meta["janela"][nomes[col]] = {
            "de": ini.strftime("%d/%m/%Y %H:%M"),
            "ate": fim.strftime("%d/%m/%Y %H:%M"),
            "dias_de_calendario": dias,
        }
    if len(principal.por) == 1 and principal.por[0][1] in ("hora", "dia") and principal.por[0][0] in janela:
        col, periodo = principal.por[0]
        ini, fim = janela[col]
        presentes = {k[0][1] for k in principal.grupos if k[0] != _SEM_DATA}
        buracos[nomes[col]] = _buracos(ini, fim, periodo, presentes)

    feita = montar(principal)
    resultado = {
        "meta": meta,
        "colunas": feita["colunas"],
        "grupos": feita["grupos"],
        "omitidos": feita["omitidos"],
        "total": [total.linhas, *linha_saida(total)],
        "buracos": buracos,
        "tambem": [montar(v) for v in visoes[1:]],
    }
    return resultado


def _buracos(ini: datetime, fim: datetime, periodo: str, presentes: set[Any]) -> dict[str, Any]:
    faltam: list[str] = []
    n = 0
    if periodo == "hora":
        atual = ini.replace(minute=0, second=0, microsecond=0)
        passo = timedelta(hours=1)
        formato = "%d/%m %Hh"
    else:
        atual = datetime(ini.year, ini.month, ini.day)
        passo = timedelta(days=1)
        formato = "%d/%m/%Y"
    while atual <= fim:
        chave = atual if periodo == "hora" else atual.date()
        if chave not in presentes:
            n += 1
            if len(faltam) < BURACOS_LISTADOS_MAX:
                faltam.append(atual.strftime(formato))
        atual += passo
    return {"quantos": n, "quais": faltam}


def texto_do_agrupar(r: dict[str, Any]) -> str:
    m = r["meta"]
    linhas = []
    cab = f"Tabela: {m['arquivo']}"
    if m.get("aba"):
        cab += f" (aba '{m['aba']}')"
    cab += f" · {m['linhas_lidas']} linhas lidas (o arquivo inteiro)"
    if m["linhas_filtradas_fora"]:
        cab += f" · {m['linhas_filtradas_fora']} fora do filtro"
    linhas.append(cab)
    linhas.append("Grupo: " + " × ".join(m["grupo"]))
    for col, texto in m["fuso"].items():
        linhas.append(f"Fuso de {col}: {texto}")
    for col, j in m["janela"].items():
        linhas.append(
            f"Dados de {j['de']} até {j['ate']} ({j['dias_de_calendario']} "
            f"dia{'s' if j['dias_de_calendario'] != 1 else ''} de calendário)"
        )
    for aviso in m["avisos"]:
        linhas.append("⚠️ " + aviso)
    linhas.append("")
    linhas += _tabela_em_texto(r["colunas"], r["grupos"], r["omitidos"], r["total"])
    linhas.append("")
    confere = "Conferência: a soma dos grupos fecha com o TOTAL (cada linha lida entra em um grupo)."
    if m["sem_data_legivel"]:
        confere += f" {m['sem_data_legivel']} linha(s) sem data legível estão no grupo '(sem data legível)'."
    for col, n in m["sem_valor_numerico"].items():
        confere += f" {n} linha(s) sem número em {col} (contadas em 'linhas', fora da soma)."
    linhas.append(confere)
    for col, b in r["buracos"].items():
        if b["quantos"]:
            quais = ", ".join(b["quais"]) + (" …" if b["quantos"] > len(b["quais"]) else "")
            linhas.append(
                f"Sem nenhuma linha dentro da janela ({b['quantos']}): {quais}. "
                "Fora da janela o arquivo não tem dado: não diga que o resto do dia foi zero."
            )
        else:
            linhas.append("Nenhum buraco dentro da janela. Fora dela o arquivo não tem dado.")
    for extra in r.get("tambem") or []:
        linhas.append("")
        linhas.append("Também por: " + " × ".join(extra["grupo"]) + " (mesmas linhas, mesmo filtro)")
        linhas += _tabela_em_texto(extra["colunas"], extra["grupos"], extra["omitidos"], r["total"])
    return "\n".join(linhas)


def _tabela_em_texto(
    colunas: list[str], grupos: list[list[Any]], omitidos: dict[str, Any] | None, total: list[Any]
) -> list[str]:
    tabela = [colunas, *[[str(x) for x in g] for g in grupos]]
    if omitidos:
        n_chave = len(colunas) - 1 - len(omitidos["valores"])
        tabela.insert(
            1 + omitidos["depois_de"],
            [f"… {omitidos['grupos']} grupos omitidos", *([""] * (n_chave - 1)),
             str(omitidos["linhas"]), *omitidos["valores"]],
        )
    n_chave = len(colunas) - len(total)
    tabela.append(["TOTAL", *([""] * (n_chave - 1)), *(str(x) for x in total)])
    larguras = [max(len(str(lin[i])) for lin in tabela) for i in range(len(colunas))]
    saida = []
    for i, lin in enumerate(tabela):
        saida.append(" | ".join(str(v).ljust(larguras[j]) for j, v in enumerate(lin)).rstrip())
        if i == 0:
            saida.append("-+-".join("-" * w for w in larguras))
    return saida


# ── perfil ──────────────────────────────────────────────────────────────────────


def perfil(args: argparse.Namespace) -> str:
    tabela = Tabela(args.arquivo, sep=args.sep, aba=args.aba)
    try:
        return _perfil(tabela, args)
    finally:
        tabela.fechar()


def _perfil(tabela: Tabela, args: argparse.Namespace) -> str:
    n_col = len(tabela.cabecalho)
    preenchidos = [0] * n_col
    fora_do_tipo = [0] * n_col
    somas = [Decimal(0)] * n_col
    minimos: list[Any] = [None] * n_col
    maximos: list[Any] = [None] * n_col
    distintos: list[Counter[str]] = [Counter() for _ in range(n_col)]
    estourou = [False] * n_col
    com_hora = [False] * n_col
    com_fuso = [False] * n_col
    lidas = 0
    inicio = time.monotonic()
    parcial = False
    for linha in tabela.linhas():
        lidas += 1
        if lidas % 5000 == 0 and time.monotonic() - inicio > args.tempo_max:
            parcial = True
            break
        for i, valor in enumerate(linha):
            if vazio(valor):
                continue
            preenchidos[i] += 1
            tipo = tabela.tipos[i]
            if tipo == "numero":
                v = numero(valor)
                if v is None:
                    fora_do_tipo[i] += 1
                    continue
                somas[i] += v
                if minimos[i] is None or v < minimos[i]:
                    minimos[i] = v
                if maximos[i] is None or v > maximos[i]:
                    maximos[i] = v
            elif tipo == "data":
                dt = data_hora(valor)
                if dt is None:
                    fora_do_tipo[i] += 1
                    continue
                if dt.tzinfo is not None:
                    com_fuso[i] = True
                    dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
                if dt.hour or dt.minute or dt.second:
                    com_hora[i] = True
                if minimos[i] is None or dt < minimos[i]:
                    minimos[i] = dt
                if maximos[i] is None or dt > maximos[i]:
                    maximos[i] = dt
            elif not estourou[i]:
                distintos[i][str(valor).strip()] += 1
                if len(distintos[i]) > DISTINTOS_MAX:
                    estourou[i] = True

    if tabela.tamanho < 1024:
        tamanho = f"{tabela.tamanho} bytes"
    elif tabela.tamanho < 1 << 20:
        tamanho = f"{tabela.tamanho / 1024:.0f} KB"
    else:
        tamanho = f"{tabela.tamanho / (1 << 20):.1f} MB"
    cab = f"Tabela: {os.path.basename(tabela.fonte.split('?', 1)[0])} · {tamanho}"
    if tabela.aba:
        cab += f" · aba '{tabela.aba}'" + (f" (abas: {', '.join(tabela.abas)})" if len(tabela.abas) > 1 else "")
    if parcial:
        cab += f" · PERFIL PARCIAL: li {lidas} linhas em {args.tempo_max:g} s (o agrupar lê o arquivo todo)"
    else:
        cab += f" · {lidas} linhas"
    cab += f" · {n_col} colunas"
    if tabela.sep:
        cab += f" · separador {tabela.sep!r}"
    saida = [cab, "Colunas:"]
    for i, nome in enumerate(tabela.cabecalho):
        tipo = tabela.tipos[i]
        if tipo == "vazia" or not preenchidos[i]:
            saida.append(f"- {nome}: vazia")
            continue
        cheio = "" if preenchidos[i] == lidas else f" · {preenchidos[i]}/{lidas} preenchidas"
        extra = f" · {fora_do_tipo[i]} fora do tipo" if fora_do_tipo[i] else ""
        if tipo == "numero":
            saida.append(
                f"- {nome}: número{cheio} · mín {fmt(minimos[i])} · máx {fmt(maximos[i])} · "
                f"soma {fmt(somas[i])}{extra}"
            )
        elif tipo == "data":
            formato = "%d/%m/%Y %H:%M:%S" if com_hora[i] else "%d/%m/%Y"
            de = minimos[i].strftime(formato) if minimos[i] else "?"
            ate = maximos[i].strftime(formato) if maximos[i] else "?"
            fuso = "fuso no texto (mostrado em UTC)" if com_fuso[i] else "sem fuso no texto"
            so_data = "" if com_hora[i] else " · só data, sem hora"
            saida.append(f"- {nome}: data{cheio} · {de} → {ate} ({fuso}){so_data}{extra}")
        else:
            d = distintos[i]
            if estourou[i]:
                saida.append(f"- {nome}: texto{cheio} · mais de {DISTINTOS_MAX} valores diferentes · ex.: {curto(next(iter(d)))}")
            elif len(d) == 1:
                saida.append(f"- {nome}: texto{cheio} · sempre {curto(next(iter(d)), 30)!r}")
            elif len(d) <= 12:
                top = ", ".join(f"{curto(v, 30)}×{c}" for v, c in d.most_common(4))
                saida.append(f"- {nome}: texto{cheio} · {len(d)} valores diferentes · {top}")
            else:
                saida.append(f"- {nome}: texto{cheio} · {len(d)} valores diferentes · ex.: {curto(d.most_common(1)[0][0])}")

    datas = [i for i in tabela.colunas_de_data() if minimos[i] is not None]
    for i in datas:
        nome = tabela.cabecalho[i]
        prova = tabela.prova_do_fuso.get(i)
        if com_fuso[i]:
            linha = f"Fuso de {nome}: está no próprio texto."
            origem = timezone.utc
        elif prova:
            linha = (
                f"Fuso de {nome}: {prova['fuso']} — prova: o horário Unix na coluna "
                f"'{prova['coluna']}' bate com a data em {prova['linhas']} de {prova['de']} linhas."
            )
            origem = timezone(timedelta(minutes=prova["deslocamento_min"]))
        else:
            linha = (
                f"Fuso de {nome}: o arquivo não diz nem prova. Não suponha calado: ou pergunte, "
                "ou diga ao usuário qual assumiu (e passe --fuso-origem no agrupar)."
            )
            origem = None
        if origem is not None and args.fuso and com_hora[i]:
            destino = zona(args.fuso)
            ini = minimos[i].replace(tzinfo=origem).astimezone(destino)
            fim = maximos[i].replace(tzinfo=origem).astimezone(destino)
            dias = (fim.date() - ini.date()).days + 1
            linha += (
                f" Em {args.fuso}: {ini:%d/%m/%Y %H:%M} → {fim:%d/%m/%Y %H:%M} "
                f"({dias} dia{'s' if dias != 1 else ''} de calendário)."
            )
        elif com_hora[i]:
            dias = (maximos[i].date() - minimos[i].date()).days + 1
            linha += f" A janela cobre {dias} dia{'s' if dias != 1 else ''} de calendário."
        saida.append(linha)

    caminho = shlex.quote(tabela.fonte)
    exemplo = f"python3 {os.path.abspath(__file__)} agrupar {caminho}"
    numericas = [tabela.cabecalho[i] for i, t in enumerate(tabela.tipos) if t == "numero" and preenchidos[i]]
    if datas:
        exemplo += f" --por {tabela.cabecalho[datas[0]]}:hora"
    else:
        exemplo += " --por <coluna>"
    exemplo += f" --soma {numericas[0] if len(numericas) == 1 else '<coluna numérica>'}"
    if datas and args.fuso:
        exemplo += f" --fuso {args.fuso}"
    saida.append(
        "Para somar/contar/tirar média por período ou por categoria (lê o arquivo inteiro "
        "numa passada; o período leva a data junto da hora):"
    )
    saida.append("  " + exemplo)
    saida.append(
        "  períodos: hora, dia, semana, mes, ano · hora_do_dia e dia_da_semana SOMAM todos os "
        "dias · --por <coluna> agrupa por categoria · --tambem-por <coluna> dá outra quebra na "
        "mesma leitura (repita) · --filtro COL=VALOR ou COL~TRECHO · --media/--min/--max COL"
    )
    texto = "\n".join(saida)
    if len(texto) > args.max_chars:
        # Corta COLUNAS do meio, nunca o cabeçalho, o fuso nem o comando.
        fixos_ini, fixos_fim = saida[:2], saida[2 + n_col:]
        colunas = saida[2: 2 + n_col]
        orcamento = args.max_chars - len("\n".join(fixos_ini + fixos_fim)) - 80
        cabem: list[str] = []
        for c in colunas:
            if sum(len(x) + 1 for x in cabem) + len(c) > orcamento:
                break
            cabem.append(c)
        cabem.append(f"- … e mais {n_col - len(cabem)} colunas (rode o perfil direto para ver todas)")
        texto = "\n".join(fixos_ini + cabem + fixos_fim)
    return texto


# ── CLI ─────────────────────────────────────────────────────────────────────────


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="tabela.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="comando", required=True)
    for nome in ("perfil", "agrupar"):
        p = sub.add_parser(nome)
        p.add_argument("arquivo")
        p.add_argument("--sep", default=None, help="separador (padrão: detecta)")
        p.add_argument("--aba", default=None, help="aba da planilha .xlsx (padrão: a primeira)")
        p.add_argument("--fuso", default=None, help="mostrar no horário deste fuso (ex.: America/Fortaleza)")
        if nome == "perfil":
            p.add_argument("--tempo-max", type=float, default=20.0)
            p.add_argument("--max-chars", type=int, default=4000)
        else:
            p.add_argument("--por", action="append", help="COLUNA ou COLUNA_DE_DATA:periodo (repita para combinar)")
            p.add_argument(
                "--tambem-por", action="append",
                help="outra quebra, em tabela à parte, na mesma leitura (repita: hora, provedor, app…)",
            )
            p.add_argument("--soma", action="append")
            p.add_argument("--media", action="append")
            p.add_argument("--min", action="append")
            p.add_argument("--max", action="append")
            p.add_argument("--filtro", action="append", help="COL=VALOR, COL!=VALOR ou COL~TRECHO")
            p.add_argument("--fuso-origem", default=None, help="fuso em que a data foi escrita (UTC, -03:00, local)")
            p.add_argument("--forcar", action="store_true", help="usar --fuso-origem mesmo contra a prova do arquivo")
            p.add_argument("--max-grupos", type=int, default=100)
            p.add_argument("--json", action="store_true")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.comando == "perfil":
            print(perfil(args))
        else:
            resultado = agrupar(args)
            if args.json:
                print(json.dumps(resultado, ensure_ascii=False, default=str))
            else:
                print(texto_do_agrupar(resultado))
    except ErroDeUso as exc:
        print(f"tabela.py: {exc}", file=sys.stderr)
        return 2
    except BrokenPipeError:  # `| head` fechou a saída
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
