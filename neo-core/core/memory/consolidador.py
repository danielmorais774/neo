"""Seleção de evidências do turno, sem busca, escrita ou chamada ao modelo."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import datetime

from core.pks.ranking import tokenize
from shared.ajustes import CompactacaoDeEvidencias

_PALAVRA = re.compile(r"\w+")
#: Radical mínimo para casar formas da mesma palavra ("comprei" e "compra"). A busca
#: textual usa o stemmer do Postgres; aqui basta aproximar, porque o radical só
#: escolhe onde a janela começa.
_RADICAL_MIN = 5


@dataclass(frozen=True, slots=True)
class Evidencia:
    origem: str
    id: str
    trecho: str
    data: datetime | None = None
    consulta: str = ""
    itens: frozenset[int] = frozenset()
    mensagem_id: str | None = None
    # Identidade e valor fornecidos por fontes estruturadas. Texto livre pode
    # conter negações, números ou datas: similaridade não prova o mesmo fato.
    fato: tuple[str, str] | None = None
    escopo: str = ""
    # Itens que o trecho cobria antes de a compactação deixar só parte das frases.
    parcial: frozenset[int] = frozenset()
    # Bloco nativo com orçamento próprio, já aplicado antes do consolidador
    # (caderno, preferências e PKS). Entra inteiro, sem moldura de citação, e
    # não disputa o orçamento das citações.
    preservar: bool = False
    # Texto de terceiro que o índice trouxe de volta (leitura de arquivo, conclusão
    # de tarefa, conteúdo do catálogo). No prompt, contamina o turno como contaminou
    # quando a tool que o trouxe rodou. Ver ``indice_prompt.de_fora``.
    de_fora: bool = False


def _protegida(e: Evidencia) -> bool:
    return e.preservar or e.origem == "preferencias"


def _casa(palavra: str, termos: frozenset[str]) -> str | None:
    if palavra in termos:
        return palavra
    for termo in termos:
        minimo = max(_RADICAL_MIN, min(len(termo), len(palavra)) - 3)
        if len(termo) >= minimo and len(palavra) >= minimo and termo[:minimo] == palavra[:minimo]:
            return termo
    return None


def janela_do_acerto(texto: str, consulta: str, max_chars: int) -> str:
    """O pedaço de ``texto`` em volta das palavras da consulta, com até ``max_chars``.

    O começo da mensagem só vale quando nada casa (acerto só por vetor). Cortar
    sempre o começo perdia o trecho que fez a mensagem ser achada quando ele
    estava depois do limite. Marca com reticências o lado cortado.
    """
    texto = texto.strip()
    if len(texto) <= max_chars:
        return texto
    termos = frozenset(tokenize(consulta))
    acertos: list[tuple[int, int, str]] = []
    if termos:
        for m in _PALAVRA.finditer(texto):
            for palavra in tokenize(m.group()):
                termo = _casa(palavra, termos)
                if termo:
                    acertos.append((m.start(), m.end(), termo))
                    break
    if not acertos:
        return f"{texto[:max_chars]}…"

    # A janela que reúne mais termos distintos do pedido; no empate, a primeira.
    melhor: tuple[int, int, int] = (0, 0, 0)  # (distintos, primeiro, último)
    for i, (inicio, _, _) in enumerate(acertos):
        dentro = [a for a in acertos[i:] if a[1] <= inicio + max_chars]
        distintos = len({a[2] for a in dentro})
        if distintos > melhor[0]:
            melhor = (distintos, i, i + len(dentro) - 1)
    a, b = acertos[melhor[1]][0], acertos[melhor[2]][1]
    folga = max_chars - (b - a)
    inicio = max(0, a - folga // 2)
    fim = min(len(texto), inicio + max_chars)
    inicio = max(0, fim - max_chars)
    # Não começa nem termina no meio de uma palavra.
    if inicio > 0:
        espaco = texto.find(" ", inicio, a)
        inicio = espaco + 1 if espaco >= 0 else inicio
    if fim < len(texto):
        espaco = texto.rfind(" ", b, fim)
        fim = espaco if espaco >= 0 else fim
    trecho = texto[inicio:fim].strip()
    return f"{'…' if inicio > 0 else ''}{trecho}{'…' if fim < len(texto) else ''}"


def citar(e: Evidencia) -> str:
    data = e.data.date().isoformat() if e.data else "sem data"
    return f"[{e.origem} · {data}]\n{e.trecho}"


@dataclass(frozen=True, slots=True)
class SelecaoDeEvidencias:
    evidencias: tuple[Evidencia, ...]
    diario: dict


def preparar_evidencias(
    candidatos: Iterable[Evidencia],
) -> tuple[list[tuple[Evidencia, ...]], list[dict]]:
    """Deduplica e agrupa versões de um fato na ordem de seleção."""
    ordenados = sorted(candidatos, key=lambda e: (not _protegida(e), not e.itens))
    unicos: list[Evidencia] = []
    vistos: dict[tuple[str, ...], list[int]] = {}
    descartes: list[dict] = []
    for e in ordenados:
        if not e.trecho.strip():
            descartes.append(_registro(e, "vazio"))
            continue
        # Mantém maiúsculas, pontuação e quebras internas: podem ser parte de
        # códigos, caminhos, tabelas ou trechos formatados.
        chaves = [("mesmo_trecho", e.trecho.strip())]
        if e.mensagem_id:
            chaves.append(("mesma_mensagem", e.mensagem_id))
        if e.fato:
            chaves.append(("mesmo_fato", *e.fato))
        repeticao = next(
            ((chave[0], i) for chave in chaves for i in vistos.get(chave, ())
             if not (e.fato and unicos[i].fato and e.fato != unicos[i].fato)),
            None,
        )
        if repeticao is not None:
            motivo, anterior = repeticao
            mantida = unicos[anterior]
            # Só transfere cobertura quando o conteúdo coincide. Um outro
            # recorte da mesma mensagem pode conter um item ausente no trecho.
            if motivo != "mesma_mensagem" and mantida.origem != "preferencias":
                unicos[anterior] = replace(mantida, itens=mantida.itens | e.itens)
            if e.de_fora and not unicos[anterior].de_fora:
                # O mesmo texto também veio de fora: a cópia que fica herda a marca.
                unicos[anterior] = replace(unicos[anterior], de_fora=True)
            descartes.append({**_registro(e, motivo), "mantida": _registro(mantida)})
            continue
        for chave in chaves:
            vistos.setdefault(chave, []).append(len(unicos))
        unicos.append(e)

    por_fato: dict[str, list[Evidencia]] = {}
    for e in unicos:
        if e.fato:
            por_fato.setdefault(e.fato[0], []).append(e)

    grupos: list[tuple[Evidencia, ...]] = []
    tratados: set[str] = set()
    for e in unicos:
        if not e.fato:
            grupos.append((e,))
        elif e.fato[0] not in tratados:
            tratados.add(e.fato[0])
            grupos.append(tuple(por_fato[e.fato[0]]))
    return grupos, descartes


def selecionar_evidencias(
    candidatos: Iterable[Evidencia],
    *,
    itens_pedidos: tuple[int, ...],
    orcamento: int,
    contar_tokens: Callable[[str], int],
    compactacao: CompactacaoDeEvidencias | None = None,
    renderizar: Callable[[tuple[Evidencia, ...]], str] | None = None,
) -> SelecaoDeEvidencias:
    """Seleciona após deduplicar e mantém o conteúdo separado do diário.

    Os blocos protegidos (caderno, preferências e PKS) chegam já cortados pelo
    orçamento da própria camada e entram inteiros. ``orcamento`` vale para o que
    vem por cima deles: citações e avisos de lacuna. Num orçamento único, um
    bloco protegido grande expulsava as conversas, e um bloco tratado como
    citação era o primeiro a sair.
    """
    grupos, descartes = preparar_evidencias(candidatos)

    def montar(evidencias: list[Evidencia]) -> str:
        if renderizar:
            return renderizar(tuple(evidencias))
        return "\n\n".join(citar(e) for e in evidencias)

    incluidos: list[dict] = []
    cobertos: set[int] = set()
    selecionadas: list[Evidencia] = []
    for grupo in grupos:
        if any(_protegida(g) for g in grupo):
            selecionadas.extend(grupo)
            incluidos.extend(_registro(g, "preservado") for g in grupo)
            cobertos.update(i for g in grupo if g.origem != "preferencias" for i in g.itens)
    preservados = contar_tokens(montar(selecionadas)) if selecionadas or renderizar else 0
    limite = preservados + orcamento
    gasto = preservados
    for grupo in grupos:
        if any(_protegida(g) for g in grupo):
            continue
        total = contar_tokens(montar([*selecionadas, *grupo]))
        if total > limite:
            descartes.extend(_registro(g, "orcamento") for g in grupo)
            continue
        selecionadas.extend(grupo)
        gasto = total
        for g in grupo:
            incluidos.append(_registro(g, "divergencia" if len(grupo) > 1 else "selecionado"))
            cobertos.update(g.itens)

    parciais = {i for e in selecionadas for i in e.parcial}
    diario = {
        "modo": "sombra",
        "tokens": gasto,
        "tokens_preservados": preservados,
        "orcamento": orcamento,
        "limite": limite,
        "incluidos": incluidos,
        "descartados": descartes,
        "avisos": [
            {"item": item, "motivo": "evidencia_parcial" if item in parciais else "sem_evidencia_selecionada"}
            for item in itens_pedidos if item not in cobertos
        ],
    }
    if compactacao is not None and compactacao.modo != "desligado":
        antigas = [citar(e) for grupo in grupos for e in grupo if not _protegida(e)]
        bruto = contar_tokens("\n\n".join(antigas)) if antigas else 0
        diario["compactacao"] = {
            "modo": compactacao.modo,
            "candidatos": len(antigas),
            "tokens_antes_do_orcamento": bruto,
            "disparo_tokens": compactacao.disparo_tokens,
            "excesso_tokens": max(0, bruto - compactacao.disparo_tokens),
            "alvo_tokens": compactacao.alvo_tokens,
            "provedor_chamado": False,
        }
    return SelecaoDeEvidencias(tuple(selecionadas), diario)


def consolidar(
    candidatos: Iterable[Evidencia],
    *,
    itens_pedidos: tuple[int, ...],
    orcamento: int,
    contar_tokens: Callable[[str], int],
    compactacao: CompactacaoDeEvidencias | None = None,
) -> dict:
    """Mantém a interface de diagnóstico que não carrega conteúdo."""
    return selecionar_evidencias(
        candidatos, itens_pedidos=itens_pedidos, orcamento=orcamento,
        contar_tokens=contar_tokens, compactacao=compactacao,
    ).diario


def _registro(e: Evidencia, motivo: str = "") -> dict:
    return {
        "origem": e.origem,
        "id": e.id,
        "data": e.data.isoformat() if e.data else None,
        "itens": sorted(e.itens),
        **({"motivo": motivo} if motivo else {}),
    }
