"""Contrato da rota de busca em sombra. O roteador fornece os rótulos."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from shared.types import RotuloIndice

Fonte = Literal["conversas", "arquivos", "PKS"]
Anel = Literal["atual", "outras"]


@dataclass(frozen=True)
class RotaIndice:
    consultas: tuple[str, ...]
    termos_exatos: tuple[str, ...]
    anel_inicial: Anel
    pode_ampliar: bool
    inicio_utc: datetime | None
    fim_utc: datetime | None
    mais_recente: bool
    fontes: tuple[Fonte, ...]
    #: O que o código mudou no rótulo para os campos não se contradizerem, para o diário.
    correcoes: tuple[str, ...] = ()


def _unicos(valores: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(v.strip() for v in valores if v.strip()))


def _meia_noite_utc(dia: date, zona: ZoneInfo) -> datetime:
    # conversation_message.created_at é UTC sem timezone.
    return datetime.combine(dia, time.min, zona).astimezone(timezone.utc).replace(tzinfo=None)


def rota_indice(
    original: str,
    dados: Mapping[str, object] | RotuloIndice,
    *,
    fuso: str,
    n3_habilitado: bool,
    max_variantes: int,
    chat_vazio: bool = False,
    aplicar_recorte_no_n1: bool = False,
) -> RotaIndice | None:
    """Traduz classificações em trabalho. Rótulo ausente ou inválido falha fechado.

    ``passado`` decide se há o que procurar e onde; ``nivel``, quanto trabalho a busca faz.
    Quando os dois se contradizem, vale ``passado``, e o código anota a correção:

    - ``N0`` com ``atual`` ou ``outra`` vira ``N1``, a busca mínima. Como o prompt manda
      listas vazias no ``N0``, a fonte vazia vira ``conversas``, onde fica o passado.
    - ``atual`` com ``chat_vazio`` (a sessão não tem mensagem anterior nem anexo) procura nas
      outras conversas: se o pedido depende de algo anterior e este chat não tem nada, a
      informação só pode estar em outra conversa.
    """
    try:
        rotulo = RotuloIndice.model_validate(dados)
    except ValidationError:
        return None
    if not original.strip() or rotulo.passado == "nenhuma":
        return None
    correcoes: list[str] = []
    if rotulo.nivel == "N0":
        correcoes.append("n0_com_passado")
        rotulo = rotulo.model_copy(update={"nivel": "N1", "fontes": rotulo.fontes or ("conversas",)})
    if not rotulo.fontes:
        return None
    pode_ampliar = rotulo.passado == "outra"
    if rotulo.passado == "atual" and chat_vazio and "conversas" in rotulo.fontes:
        correcoes.append("atual_em_chat_vazio")
        pode_ampliar = True

    consultas = [original]
    if rotulo.nivel in ("N2", "N3"):
        consultas.append(rotulo.consulta)
    if rotulo.nivel == "N3" and n3_habilitado:
        consultas.extend(_unicos(rotulo.variantes)[:max_variantes])
    inicio = fim = None
    aplicar_recorte = aplicar_recorte_no_n1 or rotulo.nivel in ("N2", "N3")
    if aplicar_recorte and rotulo.recorte == "periodo":
        if not rotulo.inicio or not rotulo.fim or rotulo.fim < rotulo.inicio or rotulo.fim == date.max:
            return None
        zona = ZoneInfo(fuso)
        inicio = _meia_noite_utc(rotulo.inicio, zona)
        fim = _meia_noite_utc(rotulo.fim + timedelta(days=1), zona)
    return RotaIndice(
        _unicos(consultas), _unicos(rotulo.termos_exatos),
        anel_inicial="atual", pode_ampliar=pode_ampliar,
        inicio_utc=inicio, fim_utc=fim,
        mais_recente=rotulo.recorte == "ultimo" and aplicar_recorte,
        fontes=tuple(dict.fromkeys(rotulo.fontes)),
        correcoes=tuple(correcoes),
    )


def proximo_anel(rota: RotaIndice, *, tem_evidencia: bool, faltam_termos: bool) -> Anel | None:
    if rota.pode_ampliar and (not tem_evidencia or faltam_termos):
        return "outras"
    return None


def fundir_por_mensagem(
    rankings: Iterable[Iterable[Mapping[str, object]]], *, k: int,
) -> list[Mapping[str, object]]:
    """Fusão RRF. Posições duplicadas na mesma lista dão um único voto."""
    pontos: dict[object, float] = {}
    decisoes: dict[object, tuple[int, Mapping[str, object]]] = {}
    for ranking in rankings:
        vistos = set()
        for item in ranking:
            id_ = item["mensagem_id"]
            if id_ in vistos:
                continue
            vistos.add(id_)
            rank = len(vistos)
            pontos[id_] = pontos.get(id_, 0.0) + 1 / (k + rank)
            if id_ not in decisoes or rank < decisoes[id_][0]:
                decisoes[id_] = (rank, item)
    return [decisoes[id_][1] for id_ in sorted(pontos, key=pontos.__getitem__, reverse=True)]
