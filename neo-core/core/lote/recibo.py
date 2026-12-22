"""O que o usuário lê de um lote, escrito a partir do livro.

Vale para o turno (``desfecho``, core/entrega/turno.py) e para o segundo plano (``entrega``
do job): a contagem, os faltantes com o motivo e a foto com o nome na legenda nunca passam
pela redação do modelo.
"""
from __future__ import annotations

from typing import Any

from core.composition.reply import plain
from core.lote.livro import ENTREGUE, PENDENTE, ItemLote, Lote

#: tipo → (um, vários, artigo do plural)
_NOMES = {"imagem": ("imagem", "imagens", "as")}

_NAO_PROVEI = "não achei {um} que prove ser desse item"
#: Código do motivo → o que o usuário lê. Fora daqui, é falha da busca.
MOTIVOS = {
    "sem_candidato": _NAO_PROVEI, "nao_encontrado": _NAO_PROVEI, "sem_fonte": _NAO_PROVEI,
    "arquivo_repetido": "só achei {um} que já é de outro item",
    "imagem_pequena": "só achei em tamanho de miniatura",
    "ambiguo": "o nome serve para mais de uma coisa",
    "rate_limited": "a fonte pediu para esperar", "cota": "a fonte pediu para esperar",
    "prazo": "o tempo acabou antes", "cancelado": "a busca foi cancelada",
}


def _numero(n: int, tipo: str) -> str:
    um, varios, _ = _NOMES[tipo]
    return f"{n} {um if n == 1 else varios}"


def motivo(item: ItemLote, tipo: str) -> str:
    texto = MOTIVOS.get(item.motivo, "a busca falhou").format(um="foto" if tipo == "imagem" else _NOMES[tipo][0])
    return f"{texto}: {plain(item.detalhe)}" if item.motivo == "ambiguo" and item.detalhe else texto


def marcador(item: ItemLote) -> str:
    # `plain` escapa colchete e barra; na legenda o cliente mostra o texto cru.
    legenda = " ".join(item.nome.replace("[", "(").replace("]", ")").replace("|", " ").split())
    return f"[[IMAGE:file:{item.resultado['file_id']}|{legenda}]]"


def partes(
    lote: Lote, *, itens: list[ItemLote] | None = None, segue: bool = False, com_imagens: bool = True,
) -> list[tuple[str, tuple[str, ...]]]:
    """``[(trecho, fatos)]``. ``itens``: só estes (o resto já foi mostrado). ``segue``: ainda rodando."""
    alvo = lote.itens if itens is None else itens
    prontos = [i for i in alvo if i.estado == ENTREGUE]
    faltam = [i for i in alvo if i in lote.faltantes]
    correndo = [i for i in lote.itens if i.estado == PENDENTE]
    total, entregues = len(lote.itens), len(lote.com(ENTREGUE))
    saida: list[tuple[str, tuple[str, ...]]] = []
    if entregues == total:
        saida.append((f"Achei {_NOMES[lote.tipo][2]} **{_numero(total, lote.tipo)}**, uma busca por item.", (str(total),)))
    elif entregues:
        saida.append((f"Achei **{entregues} de {total}** {_NOMES[lote.tipo][1]}.", (str(entregues), str(total))))
    elif not segue:
        saida.append((f"Não achei nenhuma das {_numero(total, lote.tipo)}.", ("nenhuma|nenhum",)))
    if faltam:
        linhas = "; ".join(f"**{plain(i.nome)}** ({motivo(i, lote.tipo)})" for i in faltam)
        saida.append((f"Ficou faltando: {linhas}.", tuple(i.nome for i in faltam)))
        if not segue:
            saida.append(("Se quiser, tento de novo só o que faltou.", ("tento de novo|tentar de novo",)))
    sem_licenca = [i for i in prontos if not (i.resultado or {}).get("licenca_conferida", True)]
    if sem_licenca:
        nomes = ", ".join(plain(i.nome) for i in sem_licenca)
        saida.append((f"Licença não conferida: {nomes}. Confira antes de publicar.", ("licença", *(i.nome for i in sem_licenca))))
    if segue and correndo:
        saida.append((
            f"Continuo buscando {'o que falta' if entregues else 'os itens'} ({len(correndo)}) em Tarefas "
            "e aviso aqui quando terminar.", ("tarefas|segundo plano",),
        ))
    if com_imagens:
        saida += [(marcador(i), ()) for i in prontos]
    return saida


def desfecho(lote: Lote, chave: str, **opcoes: Any) -> dict[str, Any]:
    """O ``desfecho`` do resultado da tool (contrato em core/entrega/turno.py)."""
    trechos = partes(lote, **opcoes)
    return {
        "chave": f"lote:{chave}", "texto": "\n\n".join(t for t, _ in trechos),
        "partes": [{"texto": t, "fatos": list(f)} for t, f in trechos],
    }


def entrega_do_job(lote: Lote) -> dict[str, Any]:
    """As camadas do balão quando o lote termina em segundo plano: só o que ainda não apareceu."""
    trechos = [t for t, _ in partes(lote, itens=[i for i in lote.itens if not i.mostrado])]
    return {"conclusao": trechos[0], "fatos": trechos[1:]}


def arquivos(itens: list[ItemLote]) -> list[dict[str, Any]]:
    """No formato de ``metadata.files`` da mensagem."""
    return [
        {k: i.resultado.get(k) for k in ("file_id", "name", "size_bytes")}
        for i in itens if i.estado == ENTREGUE and i.resultado
    ]
