"""Texto do catálogo com localizadores, sem OCR nem execução de fórmulas."""

from __future__ import annotations

import csv
import io
import posixpath
import re
import zlib
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import NamedTuple
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from core.files.store import is_text_mime

_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_SHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_ODF = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
_ODF_TABELA = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
_TEXT_EXT = {".txt", ".md", ".markdown", ".log", ".json", ".xml", ".yaml", ".yml", ".toml"}
_MIME_FORMATO = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.oasis.opendocument.text": ".odt",
    "text/csv": ".csv",
    "text/tab-separated-values": ".tsv",
}
#: Linhas do começo da tabela em que o cabeçalho pode aparecer (depois de título ou branco).
_LINHAS_ATE_O_CABECALHO = 10
_NUMERO = re.compile(r"[\s.,:/%+()R$€-]*\d[\d\s.,:/%+()R$€-]*")


class ArquivoIgnorado(ValueError):
    """Formato sem texto indexável ou acima do limite."""


class Secao(NamedTuple):
    """Texto com o seu localizador.

    Seções do mesmo `bloco` (parágrafos, linhas da mesma tabela ou aba) se juntam num trecho
    até o tamanho dele, com o intervalo "<bloco> <primeiro>–<último>"; cada trecho leva o
    `contexto` na frente (a linha de colunas da tabela). Uma linha ou um parágrafo por trecho
    não dizia o que cada valor era, e a busca por vetor quase não achava (fai_20261207_xz6n).
    Sem `bloco`, a seção é dividida sozinha (página do PDF, texto corrido).
    """

    localizador: str
    texto: str
    bloco: str = ""
    numero: str = ""
    contexto: str = ""


def _xml(zip_: ZipFile, parte: str) -> ET.Element:
    with zip_.open(parte) as arquivo:
        return ET.parse(arquivo).getroot()


def _texto(raiz: ET.Element, tag: str) -> str:
    return "".join(no.text or "" for no in raiz.iter(tag))


def _parece_numero(valor: str) -> bool:
    return bool(_NUMERO.fullmatch(valor))


def _filhos(raiz: ET.Element, alvos: frozenset[str]) -> Iterator[ET.Element]:
    """Os elementos `alvos` na ordem do documento, sem descer dentro deles."""
    for no in raiz:
        if no.tag in alvos:
            yield no
        else:
            yield from _filhos(no, alvos)


def _tabela(
    linhas: Iterable[tuple[str, Iterable[tuple[int, str]]]], bloco: str, unidade: str,
) -> Iterator[Secao]:
    """Linhas `(número, [(coluna, valor)])`. O cabeçalho é a primeira linha, entre as primeiras,
    com duas células ou mais e nenhuma com cara de número. Depois dele, os valores saem
    alinhados às colunas do cabeçalho e cada trecho repete a linha de colunas."""
    colunas: list[int] = []
    contexto = ""
    for posicao, (numero, celulas) in enumerate(linhas):
        valores = {coluna: " ".join(valor.split()) for coluna, valor in celulas}
        valores = {coluna: valor for coluna, valor in valores.items() if valor}
        if not valores:
            continue
        if colunas:
            alinhados = [valores.get(coluna, "") for coluna in colunas]
            alinhados += [valores[c] for c in sorted(valores) if c not in colunas]
            while alinhados and not alinhados[-1]:
                alinhados.pop()
            yield Secao(f"{unidade} {numero}", " | ".join(alinhados), bloco, numero, contexto)
            continue
        texto = " | ".join(valores[c] for c in sorted(valores))
        yield Secao(f"{unidade} {numero}", texto, bloco, numero)
        if (
            posicao < _LINHAS_ATE_O_CABECALHO and len(valores) >= 2
            and not any(map(_parece_numero, valores.values()))
        ):
            colunas, contexto = sorted(valores), f"Colunas: {texto}"


def _docx(zip_: ZipFile) -> Iterator[Secao]:
    corpo = _xml(zip_, "word/document.xml").find(_WORD + "body")
    paragrafos = tabelas = 0
    for no in _filhos(corpo if corpo is not None else ET.Element("vazio"),
                      frozenset({_WORD + "p", _WORD + "tbl"})):
        if no.tag == _WORD + "p":
            paragrafos += 1
            yield Secao(f"parágrafo {paragrafos}", _texto(no, _WORD + "t"), "parágrafos", str(paragrafos))
            continue
        tabelas += 1
        linhas = (
            (str(n), ((i, _texto(celula, _WORD + "t")) for i, celula in enumerate(linha.findall(_WORD + "tc"))))
            for n, linha in enumerate(no.findall(_WORD + "tr"), 1)
        )
        yield from _tabela(linhas, f"tabela {tabelas}, linhas", f"tabela {tabelas}, linha")


def _linhas_odt(tabela: ET.Element) -> Iterator[ET.Element]:
    for no in tabela:
        if no.tag == _ODF_TABELA + "table-row":
            yield no
        elif no.tag in {_ODF_TABELA + g for g in ("table-header-rows", "table-rows", "table-row-group")}:
            yield from _linhas_odt(no)


def _celulas_odt(linha: ET.Element) -> Iterator[tuple[int, str]]:
    coluna = 0
    for celula in linha:
        if celula.tag not in {_ODF_TABELA + "table-cell", _ODF_TABELA + "covered-table-cell"}:
            continue
        yield coluna, " ".join("".join(p.itertext()) for p in celula.iter(_ODF + "p"))
        coluna += min(int(celula.get(_ODF_TABELA + "number-columns-repeated", "1")), 1024)


def _odt(zip_: ZipFile) -> Iterator[Secao]:
    paragrafos = tabelas = 0
    alvos = frozenset({_ODF + "p", _ODF + "h", _ODF_TABELA + "table"})
    for no in _filhos(_xml(zip_, "content.xml"), alvos):
        if no.tag != _ODF_TABELA + "table":
            paragrafos += 1
            yield Secao(f"parágrafo {paragrafos}", "".join(no.itertext()), "parágrafos", str(paragrafos))
            continue
        tabelas += 1
        linhas = ((str(n), _celulas_odt(linha)) for n, linha in enumerate(_linhas_odt(no), 1))
        yield from _tabela(linhas, f"tabela {tabelas}, linhas", f"tabela {tabelas}, linha")


def _celula(celula: ET.Element, compartilhadas: list[str]) -> str:
    tipo = celula.get("t")
    valor = celula.findtext(_SHEET + "v") or ""
    if tipo == "s":
        return compartilhadas[int(valor)]
    if tipo == "inlineStr":
        return _texto(celula, _SHEET + "t")
    if tipo == "b":
        return {"0": "FALSO", "1": "VERDADEIRO"}.get(valor, "")
    return valor


def _coluna(referencia: str | None, posicao: int) -> int:
    letras = re.match(r"[A-Z]+", referencia or "")
    if not letras:
        return posicao
    indice = 0
    for letra in letras.group():
        indice = indice * 26 + ord(letra) - ord("A") + 1
    return indice - 1


def _xlsx(zip_: ZipFile) -> Iterator[Secao]:
    compartilhadas = []
    if "xl/sharedStrings.xml" in zip_.namelist():
        compartilhadas = [
            _texto(item, _SHEET + "t") for item in _xml(zip_, "xl/sharedStrings.xml")
        ]
    alvos = {
        rel.get("Id"): rel.attrib["Target"]
        for rel in _xml(zip_, "xl/_rels/workbook.xml.rels")
        if rel.get("Type", "").endswith("/worksheet") and rel.get("TargetMode") != "External"
    }
    for aba in _xml(zip_, "xl/workbook.xml").iter(_SHEET + "sheet"):
        alvo = alvos.get(aba.get(_REL_ID))
        if alvo is None:
            continue
        parte = alvo.lstrip("/") if alvo.startswith("/") else posixpath.normpath(posixpath.join("xl", alvo))
        if not parte.startswith("xl/"):
            raise ArquivoIgnorado("estrutura_invalida")
        nome = aba.attrib["name"]
        linhas = (
            (linha.get("r", str(posicao)), (
                (_coluna(c.get("r"), i), _celula(c, compartilhadas))
                for i, c in enumerate(linha.findall(_SHEET + "c"))
            ))
            for posicao, linha in enumerate(_xml(zip_, parte).iter(_SHEET + "row"), 1)
        )
        yield from _tabela(linhas, f"aba {nome}, linhas", f"aba {nome}, linha")


_COMPACTADOS = {".docx": _docx, ".odt": _odt, ".xlsx": _xlsx}


def _pdf(caminho: Path, max_bytes: int) -> Iterator[Secao]:
    with caminho.open("rb") as arquivo:
        pdf = PdfReader(arquivo)
        if pdf.is_encrypted:
            raise ArquivoIgnorado("pdf_protegido")
        restante = max_bytes
        for numero, pagina in enumerate(pdf.pages, 1):
            fluxo = pagina.get_contents()
            if fluxo is not None:
                restante -= len(fluxo.get_data())
                if restante < 0:
                    raise ArquivoIgnorado("conteudo_expandido")
            yield Secao(f"página {numero}", pagina.extract_text() if fluxo is not None else "")


def _decodificar(caminho: Path, max_bytes: int) -> str:
    with caminho.open("rb") as arquivo:
        dados = arquivo.read(max_bytes + 1)
    if len(dados) > max_bytes:
        raise ArquivoIgnorado("tamanho")
    if dados.startswith((b"\xff\xfe", b"\xfe\xff")):
        return dados.decode("utf-16")
    if b"\0" in dados:
        raise ArquivoIgnorado("binario")
    return dados.decode("utf-8-sig")


def _csv(texto: str, formato: str) -> Iterator[Secao]:
    delimitador = "\t"
    if formato == ".csv":
        try:
            delimitador = csv.Sniffer().sniff(texto[:4096], delimiters=",;\t|").delimiter
        except csv.Error:
            delimitador = ","
    linhas = (
        (str(n), enumerate(campos))
        for n, campos in enumerate(csv.reader(io.StringIO(texto), delimiter=delimitador), 1)
    )
    yield from _tabela(linhas, "linhas", "linha")


def secoes(caminho: Path, nome: str, mime: str, max_bytes: int) -> Iterator[Secao]:
    """Emite texto visível por página, parágrafo ou linha da planilha."""
    mime = mime.split(";", 1)[0].strip().lower()
    if mime.startswith("image/"):
        raise ArquivoIgnorado("formato")
    formato = _MIME_FORMATO.get(mime, Path(nome).suffix.lower())
    try:
        if caminho.stat().st_size > max_bytes:
            raise ArquivoIgnorado("tamanho")
        if formato == ".pdf":
            yield from _pdf(caminho, max_bytes)
        elif formato in _COMPACTADOS:
            with ZipFile(caminho) as zip_:
                if sum(p.file_size for p in zip_.infolist()) > max_bytes:
                    raise ArquivoIgnorado("conteudo_expandido")
                yield from _COMPACTADOS[formato](zip_)
        elif formato in (".csv", ".tsv"):
            yield from _csv(_decodificar(caminho, max_bytes), formato)
        elif formato in _TEXT_EXT or is_text_mime(mime):
            yield Secao("texto", _decodificar(caminho, max_bytes))
        else:
            raise ArquivoIgnorado("formato")
    except ArquivoIgnorado:
        raise
    except (
        BadZipFile, ET.ParseError, PyPdfError, zlib.error, EOFError, LookupError, csv.Error,
        ValueError, TypeError, AttributeError, NotImplementedError, RecursionError, OverflowError,
    ):
        raise ArquivoIgnorado("estrutura_invalida") from None
