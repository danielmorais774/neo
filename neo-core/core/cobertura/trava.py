"""Trava de cobertura: o que fazer quando a resposta sai sem cobrir o conjunto.

docs/cobertura-do-conjunto-plan.md §4.3. Roda no fim do laço do cérebro, depois das
outras guardas, e na saída por orçamento esgotado. Decide em código; o modelo só lê o
aviso e escolhe a ferramenta de leitura.

1. Conjunto não listado: reabre pedindo a listagem.
2. Itens sem leitura, com orçamento do Mac e avanço: reabre com a lista do que falta.
3. Sem avanço, sem orçamento ou sem rodada: o código escreve o desfecho ("Li 2 de 3…").

Não há número máximo de itens nem de reaberturas (D1). Avanço é a reabertura anterior
ter levado a um item novo resolvido (lido ou com falha) ou à listagem.
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass

from core.cobertura.livro import (
    COPIA,
    FALHOU,
    LIDO,
    LIDO_EM_PARTE,
    LISTADO,
    NAO_COUBE,
    ORCAMENTO,
    PROMPT,
    RODADAS,
    SEM_AVANCO,
    Livro,
)

NADA, LISTAR, LER, DESFECHO = "nada", "listar", "ler", "desfecho"

#: Mesa da rodada reaberta: só o que lista ou lê.
MESA_LISTAR = frozenset({"buscar_arquivos", "run_command"})
MESA_LER_PASTA = frozenset({"read_user_file", "request_user_file", "run_command", "file_read", "deep_read"})
MESA_LER_ANEXOS = frozenset({"file_read", "file_olhar", "deep_read"})


@dataclass(frozen=True)
class Decisao:
    acao: str
    motivo: str = ""
    aviso: str = ""
    mesa: frozenset[str] = frozenset()
    #: Desfecho escrito pelo código: (texto, fatos). Com os fatos, a paráfrase do
    #: modelo também conta (`core.entrega.turno.Desfecho`).
    desfecho: tuple[str, tuple[str, ...]] | None = None


def _curto(caminho: str, home: str) -> str:
    if home and (caminho == home or caminho.startswith(home.rstrip("/") + "/")):
        return "~" + caminho[len(home.rstrip("/")):]
    return caminho


def _nomes(nomes: list[str]) -> str:
    nomes = [f"`{n}`" for n in nomes]
    if len(nomes) <= 1:
        return "".join(nomes)
    return ", ".join(nomes[:-1]) + " e " + nomes[-1]


def _descricao(livro: Livro, home: str) -> str:
    """"arquivos .txt de ~/x" / "anexos desta mensagem"."""
    if livro.rotulo == "anexos":
        return "anexos desta mensagem"
    filtro = " " + "/".join(livro.filtro) if livro.filtro and len(livro.filtro) <= 3 else ""
    alvo = _curto(livro.alvo, home) if livro.alvo else "a pasta citada"
    return f"arquivos{filtro} de {alvo}"


def _sem_avanco(livro: Livro, marca: tuple[bool, int] | None) -> bool:
    if marca is None:
        return False
    listou_agora = livro.listado and not marca[0]
    return not listou_agora and livro.resolvidos() <= marca[1]


def decidir(
    livro: Livro | None,
    *,
    marca: tuple[bool, int] | None,
    pode_reabrir: bool,
    orcamento_do_mac: bool,
    home: str = "",
) -> Decisao:
    """O que a trava faz com este livro.

    ``marca``: `Livro.marca()` da última reabertura deste pedido (None = nenhuma).
    ``pode_reabrir``: há rodada com ferramentas e o turno não espera o usuário.
    ``orcamento_do_mac``: ainda cabe uma leitura no Mac neste pedido (pasta).
    """
    if livro is None:
        return Decisao(NADA, "sem conjunto")
    sem_avanco = _sem_avanco(livro, marca)
    pasta = livro.rotulo == "pasta"
    pode_ler_mais = pode_reabrir and not sem_avanco and (orcamento_do_mac or not pasta)
    descricao = _descricao(livro, home)

    if pasta and not livro.listado and not livro.itens:
        if livro.falha_da_listagem:
            return Decisao(NADA, "a listagem falhou; quem explica é a resposta")
        if pode_ler_mais:
            alvo = f"`{_curto(livro.alvo, home)}`" if livro.alvo else "a pasta citada no pedido"
            filtro = f" ({', '.join(livro.filtro)})" if livro.filtro else ""
            return Decisao(
                LISTAR, "conjunto não listado",
                aviso=(
                    f"(aviso do sistema) O pedido cobre os arquivos{filtro} de {alvo}, e essa pasta "
                    "ainda não foi listada neste pedido. Liste a pasta antes de responder: "
                    "`buscar_arquivos` com `pasta` (e `tipo`, se houver filtro) ou `ls`. Depois leia "
                    "cada arquivo que o pedido cobre."
                ),
                mesa=MESA_LISTAR,
            )
        return Decisao(
            DESFECHO, "conjunto não listado e sem como listar",
            desfecho=(
                f"Não cheguei a listar {descricao.split(' de ', 1)[-1]}, então não sei se li todos "
                "os arquivos que você pediu.",
                ("listar|listei|listagem",),
            ),
        )

    pendentes = livro.pendentes()
    if pendentes and pode_ler_mais:
        lidos = len(livro.lidos())
        partes = []
        nao_lidos = [i for i in pendentes if i.estado == LISTADO]
        em_parte = [i for i in pendentes if i.estado == LIDO_EM_PARTE]
        copias = [i for i in pendentes if i.estado == COPIA]
        if pasta:
            if nao_lidos:
                partes.append("Ainda não leu: " + "; ".join(f"`{i.caminho}`" for i in nao_lidos) + ".")
            if em_parte:
                partes.append(
                    "Leu só uma parte de: " + "; ".join(f"`{i.caminho}`" for i in em_parte)
                    + " (a saída veio cortada ou a leitura parou antes do fim)."
                )
            if copias:
                partes.append(
                    "Leu a cópia guardada no catálogo, não o arquivo atual da pasta: "
                    + "; ".join(f"`{i.caminho}`" for i in copias) + "."
                )
            como = (
                "Leia cada um antes de responder: `read_user_file` com o caminho completo (o texto "
                "volta inteiro), ou `request_user_file` para PDF e planilha."
            )
        else:
            faltam = [*nao_lidos, *em_parte, *copias]
            partes.append("Faltam: " + "; ".join(f"«{i.nome}» (file_id={i.chave})" for i in faltam) + ".")
            como = (
                "Leia cada um antes de responder: `file_read` para texto e PDF, `file_olhar` para "
                "imagem."
            )
        return Decisao(
            LER, f"{len(pendentes)} item(ns) sem leitura completa",
            aviso=(
                f"(aviso do sistema) O pedido cobre os {len(livro.itens)} {descricao}, e chegaram até "
                f"você {lidos}. " + " ".join(partes) + f" {como} Se algum não puder ser lido, diga "
                "qual e por quê."
            ),
            mesa=MESA_LER_PASTA if pasta else MESA_LER_ANEXOS,
        )

    if pendentes:
        motivo = SEM_AVANCO if sem_avanco else (ORCAMENTO if pasta and not orcamento_do_mac else RODADAS)
        for item in pendentes:
            item.estado, item.motivo = NAO_COUBE, motivo

    texto = texto_do_desfecho(livro, home)
    if texto is None:
        return Decisao(NADA, "conjunto completo")
    return Decisao(DESFECHO, "cobertura incompleta", desfecho=texto)


_MOTIVOS = {
    ORCAMENTO: "acabou o limite de leituras no seu Mac para este pedido",
    PROMPT: "não couberam no espaço da resposta junto com os outros",
}


#: Erro do sistema → frase. O cliente e o shell devolvem o erro cru do sistema operacional.
_ERROS_CONHECIDOS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"permission denied|operation not permitted|os error (?:1|13)\b|acesso negado|sem permiss", re.I),
     "sem permissão de leitura"),
    (re.compile(r"no such file|not found|os error 2\b|não existe|nao existe", re.I), "o arquivo não existe mais"),
    (re.compile(r"is a directory|os error 21\b", re.I), "é uma pasta, não um arquivo"),
    (re.compile(r"too large|grande demais|excede", re.I), "o arquivo é grande demais para trazer"),
    (re.compile(r"timed? ?out|tempo esgotado|prazo", re.I), "a leitura demorou demais"),
)
_PREFIXO_DO_ERRO = re.compile(r"^(?:n[ãa]o consegui (?:ler|trazer) o arquivo|erro|error)\s*:\s*", re.I)


def motivo_legivel(motivo: str | None) -> str:
    """O motivo de uma falha numa frase curta: "sem permissão de leitura" em vez de "os error 13"."""
    texto = _PREFIXO_DO_ERRO.sub("", (motivo or "").strip()).strip()
    for padrao, frase in _ERROS_CONHECIDOS:
        if padrao.search(texto):
            return frase
    return texto[:160] or "erro sem motivo"


def texto_do_desfecho(livro: Livro, home: str = "") -> tuple[str, tuple[str, ...]] | None:
    """(texto, fatos) do que faltou; None se o conjunto está completo.

    Os fatos são os nomes do que não foi lido: a resposta que já cita cada um deles
    contou a lacuna com as próprias palavras, e o código não repete.
    """
    fora = [i for i in livro.itens.values() if i.estado != LIDO]
    if not fora and not livro.parcial:
        return None
    total, lidos = len(livro.itens), len(livro.lidos())
    frases = []
    if fora:
        frases.append(f"Li {lidos} de {total} {_descricao(livro, home)}.")
    for item in [i for i in fora if i.estado == FALHOU]:
        frases.append(f"Não consegui ler `{item.nome}`: {motivo_legivel(item.motivo)}.")
    for motivo in (ORCAMENTO, PROMPT):
        grupo = [i.nome for i in fora if i.estado == NAO_COUBE and i.motivo == motivo]
        if grupo:
            frases.append(f"Não li {_nomes(grupo)}: {_MOTIVOS[motivo]}.")
    grupo = [i.nome for i in fora if i.estado == NAO_COUBE and i.motivo in (SEM_AVANCO, RODADAS)]
    grupo += [i.nome for i in fora if i.estado == LISTADO]
    if grupo:
        frases.append(f"Não li {_nomes(grupo)}.")
    grupo = [i.nome for i in fora if i.estado == LIDO_EM_PARTE]
    if grupo:
        frases.append(f"Li só uma parte de {_nomes(grupo)}.")
    grupo = [i.nome for i in fora if i.estado == COPIA]
    if grupo:
        frases.append(f"De {_nomes(grupo)} li a cópia guardada, não o arquivo atual da pasta.")
    if livro.parcial:
        alvo = _curto(livro.alvo, home) if livro.alvo else "a pasta"
        frases.append(f"A listagem de {alvo} veio cortada, então pode haver mais arquivos além desses.")
    fatos = tuple(posixpath.basename(i.nome) for i in fora) or ("cortad|incomplet|parcial|pode haver mais",)
    return " ".join(frases), fatos
