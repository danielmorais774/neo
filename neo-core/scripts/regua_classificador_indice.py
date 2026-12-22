"""Compara duas rodadas da rota atual e duas do candidato do índice.

Desvio de rota (o que decide): caso em que o candidato deu uma rota que a base não deu em
nenhuma das duas rodadas. Comparar rodada 1 com rodada 1 e 2 com 2 punia o candidato pela
oscilação da própria base; esse número continua no placar como ``desvio_pareado``.
Pedido de outra conversa que passa a usar uma busca de memória é o efeito esperado do
rótulo, não regressão: fica à parte em ``para_memoria`` e não conta no desvio.
"""

import argparse
import hashlib
import json
from pathlib import Path
from statistics import median

_CAMPOS_DA_ROTA = ("intent", "tool_name", "tipo_tarefa", "needs_plan", "onde", "pede_arquivo")
_BUSCAS_DE_MEMORIA = ("conversation_recall", "search_pks", "zion_search")


def _hash(valor):
    # A régua real grava os campos da rota assim, para não sair texto de conversa.
    return hashlib.sha256(json.dumps(valor, sort_keys=True).encode()).hexdigest()[:24]


_MEMORIA = set(_BUSCAS_DE_MEMORIA) | {_hash(nome) for nome in _BUSCAS_DE_MEMORIA}


def _roda(esperados, rodada):
    por_id = {item["id"]: item for item in rodada}
    if set(por_id) != set(esperados) or len(por_id) != len(rodada):
        raise ValueError("a rodada precisa trazer todos os casos, sem repetição")
    return por_id


def _rota(item):
    return tuple(item.get(campo) for campo in _CAMPOS_DA_ROTA)


def _diferentes(a, b):
    return sorted(c for c in a if _rota(a[c]) != _rota(b[c]))


def _fora_da_base(base, rodada, esperados):
    fora, memoria = [], []
    for c in sorted(rodada):
        if _rota(rodada[c]) in {_rota(b[c]) for b in base}:
            continue
        if esperados[c] == "outra" and rodada[c].get("tool_name") in _MEMORIA:
            memoria.append(c)
        else:
            fora.append(c)
    return fora, memoria


def _tempos(rodadas):
    return {
        "mediana_ms": round(median(item["latencia_ms"] for r in rodadas for item in r.values()), 1),
        "mediana_bytes": median(item["bytes_saida"] for r in rodadas for item in r.values()),
    }


def comparar(regua, atual, candidato):
    casos = regua["reais"] + regua["soltas"]
    esperados = {c["id"]: c["passado"] for c in casos}
    if len(esperados) != len(casos) or len(atual) != 2 or len(candidato) != 2:
        raise ValueError("casos únicos e duas rodadas de cada versão são obrigatórios")
    original, novo = ([_roda(esperados, r) for r in versao] for versao in (atual, candidato))
    oscilacao = _diferentes(original[0], original[1])
    pareado = [len(_diferentes(a, b)) for a, b in zip(original, novo, strict=True)]
    fora, memoria = zip(*(_fora_da_base(original, rodada, esperados) for rodada in novo))
    desvio = [len(ids) for ids in fora]
    acertos = [
        sum(resposta[c].get("passado") == esperado for c, esperado in esperados.items())
        for resposta in novo
    ]
    caso_atual = {c["id"] for c in regua["reais"]
                  if c["sessao_prefixo"] == "a59331a5" and c["passado"] == "atual"}
    if not caso_atual:
        raise ValueError("a régua precisa conter o caso de fotos da conversa atual")
    fotos_certos = all(n[c].get("passado") == "atual" for n in novo for c in caso_atual)
    return {
        "casos": len(casos), "acertos_passado_por_rodada": acertos,
        "caso_das_fotos_ok": fotos_certos,
        "oscilacao_rota_atual": len(oscilacao), "oscilacao_ids": oscilacao,
        "desvio_rota_candidato_por_rodada": desvio, "desvio_ids_por_rodada": list(fora),
        "para_memoria_por_rodada": [len(ids) for ids in memoria], "para_memoria_ids_por_rodada": list(memoria),
        "desvio_pareado_por_rodada": pareado,
        "medidas_atual": _tempos(original), "medidas_candidato": _tempos(novo),
        "passou": fotos_certos and min(acertos) * 10 >= 9 * len(casos) and max(desvio) <= len(oscilacao),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("regua", type=Path)
    parser.add_argument("atual", type=Path, help="Duas listas JSON de decisões medidas")
    parser.add_argument("candidato", type=Path, help="Duas listas JSON de decisões medidas")
    args = parser.parse_args()
    resultado = comparar(*(json.loads(p.read_text()) for p in (args.regua, args.atual, args.candidato)))
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    raise SystemExit(0 if resultado["passou"] else 1)


if __name__ == "__main__":
    main()
