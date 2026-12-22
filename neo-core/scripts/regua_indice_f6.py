"""Pontua replays do índice em sombra. Só recebe IDs dos trechos selecionados."""

import argparse
import json
from pathlib import Path
from typing import Any

VERSOES = ("original", "reescrita", "variantes", "palavra")


def pontuar_piloto(
    corpus: dict[str, Any], resultados: dict[str, dict[str, list[str]]], *, limite: int,
) -> dict[str, dict[str, int]]:
    casos = {c["id"]: set(c["esperados"]) for c in corpus["casos"]}
    documentos = {d["id"] for d in corpus["documentos"]}
    if set(resultados) != set(casos):
        raise ValueError("IDs de casos do replay diferentes da régua")
    if any(set(v) != set(VERSOES) for v in resultados.values()):
        raise ValueError("o replay precisa trazer as quatro versões de cada caso")
    for respostas in resultados.values():
        for ids in respostas.values():
            if not isinstance(ids, list) or any(not isinstance(i, str) or i not in documentos for i in ids):
                raise ValueError("o replay trouxe evidência de fora do corpus")
    relatorio = {}
    for versao in VERSOES:
        acertos = abstencoes = 0
        for caso, esperado in casos.items():
            achados = set(list(dict.fromkeys(resultados[caso][versao]))[:limite])
            if esperado:
                acertos += esperado <= achados
            else:
                abstencoes += not achados
        relatorio[versao] = {
            "acertos": acertos,
            "casos_com_resposta": sum(bool(e) for e in casos.values()),
            "abstencoes_corretas": abstencoes,
            "casos_sem_resposta": sum(not e for e in casos.values()),
        }
    return relatorio


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("piloto", type=Path, help="Corpus com documentos, casos e IDs de referência")
    parser.add_argument("replay", type=Path, help="JSON caso → versão → lista de IDs selecionados")
    parser.add_argument("--limite", type=int, required=True)
    args = parser.parse_args()
    if args.limite <= 0:
        parser.error("--limite deve ser positivo")
    relatorio = pontuar_piloto(
        json.loads(args.piloto.read_text()), json.loads(args.replay.read_text()), limite=args.limite,
    )
    print(json.dumps(relatorio, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
