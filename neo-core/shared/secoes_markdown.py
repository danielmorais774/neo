"""Documento grande em markdown: o sumário (a forma) e uma seção (o pedaço).

Puro, sem I/O. É a C3 de docs/alcance-e-memoria-do-agente-plan.md: um documento
maior que o teto de um resultado de tool não pode chegar cortado no começo — o
modelo conclui sobre o corte. Ele recebe o SUMÁRIO (títulos com número e onde
ficam) e pede a seção pelo número ou pelo título.

Medido 28/11 (session-ff2477c3): o plano de 29 mil caracteres tinha o §4.2 na
linha ~100 e o §4.4 na ~130; um corte em 6000 caracteres não chegava em nenhum
dos dois. Primeiro uso: o corpo dos planos do Zion (``core/zion/tools.py``).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_TITULO = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_CERCA = re.compile(r"^\s*(```|~~~)")
#: "4.2 O que…", "§4.2 …", "4.2. …", "4) …", "F1 …", "S0. …", "D12 — …"
_NUMERO = re.compile(r"^(?:§\s*)?([A-Za-z]{0,2}\d+(?:\.\d+)*)[.)]?(?=\s|$|[:—–-])")


@dataclass(frozen=True)
class Secao:
    nivel: int
    titulo: str
    #: O número do título ("4.2", "F1"), ou "" quando ele não tem.
    numero: str
    #: Linhas (1-based) do título e da última linha da seção.
    linha_ini: int
    linha_fim: int
    chars: int


def _sem_acento(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    ).casefold()


def _normalizar_numero(bruto: str) -> str:
    return re.sub(r"[\s§.)]+$", "", re.sub(r"^\s*§\s*", "", bruto or "")).casefold()


def secoes(texto: str) -> list[Secao]:
    """Todas as seções do documento, na ordem. Título dentro de bloco de código não conta."""
    linhas = (texto or "").splitlines()
    achados: list[tuple[int, int, str]] = []  # (índice da linha, nível, título)
    dentro_de_cerca = False
    for i, linha in enumerate(linhas):
        if _CERCA.match(linha):
            dentro_de_cerca = not dentro_de_cerca
            continue
        if dentro_de_cerca:
            continue
        m = _TITULO.match(linha)
        if m:
            achados.append((i, len(m.group(1)), m.group(2).strip()))
    saida: list[Secao] = []
    for k, (i, nivel, titulo) in enumerate(achados):
        fim = len(linhas) - 1
        for j, nivel_j, _ in achados[k + 1:]:
            if nivel_j <= nivel:
                fim = j - 1
                break
        m = _NUMERO.match(titulo)
        numero = _normalizar_numero(m.group(1)) if m else ""
        chars = sum(len(x) + 1 for x in linhas[i:fim + 1])
        saida.append(Secao(nivel, titulo, numero, i + 1, fim + 1, chars))
    return saida


def sumario(texto: str, max_titulos: int = 60) -> list[str]:
    """Uma linha por título: recuo pelo nível, o título, onde fica e o tamanho."""
    todas = secoes(texto)
    if not todas:
        return []
    base = min(s.nivel for s in todas)
    linhas = [
        f"{'  ' * (s.nivel - base)}{s.titulo} (linhas {s.linha_ini}–{s.linha_fim}, {s.chars} caracteres)"
        for s in todas[:max_titulos]
    ]
    if len(todas) > max_titulos:
        linhas.append(f"… e mais {len(todas) - max_titulos} títulos")
    return linhas


def achar(texto: str, alvo: str) -> Secao | None:
    """A seção pedida: pelo NÚMERO exato ("4.2", "§4.2", "F1"), senão pelo título.

    O número ganha do título: "4" é a seção 4, não a primeira que cita "4" no nome.
    """
    todas = secoes(texto)
    numero = _normalizar_numero(alvo)
    if numero:
        for s in todas:
            if s.numero and s.numero == numero:
                return s
    pedaco = _sem_acento((alvo or "").strip().lstrip("§").strip())
    if not pedaco:
        return None
    for s in todas:
        if pedaco in _sem_acento(s.titulo):
            return s
    return None


def trecho(texto: str, secao: Secao) -> str:
    """O texto da seção, do título até antes do próximo título do mesmo nível."""
    linhas = (texto or "").splitlines()
    return "\n".join(linhas[secao.linha_ini - 1:secao.linha_fim]).strip("\n")
