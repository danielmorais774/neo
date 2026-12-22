"""Régua da continuação: o passo `self` herdou o que o classificador disse?

docs/busca-por-item-plan.md, F0/F1. Lê os ``session-*.md`` e, em cada passo de origem
``self``, confere dois rótulos contra os do pedido:

- ``needs_memory=false`` no pedido e recuperação de contexto no passo;
- pedido que é tarefa (``onde`` sandbox, maquina ou navegador) e 1ª rodada do passo na
  temperatura de conversa.

Não grava nada e não imprime texto de conversa, só ids e contagens.

    docker exec -w /app neo-core python scripts/regua_continuacao.py --dias 30
    docker exec -w /app neo-core python scripts/regua_continuacao.py --desde 2026-12-02T18:00
"""

from __future__ import annotations

import argparse
import glob
import os
import re
import sys
from collections import Counter
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from shared.ajustes import ajustes  # noqa: E402

_TAREFA = {"sandbox", "maquina", "navegador"}
_HORA = re.compile(r"Request recebida:\*\*\s+`([\d:]+)[^`]*`\s+\((\d{4}-\d\d-\d\d)\)")
_PASSO = re.compile(r"(?m)^### 🔗 Pipeline — Step (\d+) \(`([a-z_]+)`, origem `([a-z]+)`\)")


def _campo(texto: str, nome: str) -> str | None:
    achado = re.search(rf'"{nome}": "?([a-z_]+)"?', texto)
    return achado.group(1) if achado else None


def medir(texto: str, sessao: str, desde: datetime, conversa: float) -> tuple[Counter, list[str]]:
    """Contagens e casos ruins de um diário."""
    conta: Counter = Counter()
    ruins: list[str] = []
    for interacao in re.split(r"(?m)^## Interação \d+", texto)[1:]:
        hora = _HORA.search(interacao)
        if not hora or datetime.fromisoformat(f"{hora.group(2)}T{hora.group(1)}") < desde:
            continue
        conta["interacoes"] += 1
        partes = _PASSO.split(interacao)
        memoria, onde = _campo(partes[0], "needs_memory"), _campo(partes[0], "onde")
        for i in range(1, len(partes), 4):
            numero, _, origem, corpo = partes[i:i + 4]
            if origem != "self":
                continue
            conta["passos"] += 1
            if memoria == "false":
                conta["sem_memoria"] += 1
                recuperou = re.search(r"### 5\. Recuperação de Contexto \((\d+) resultados\)", corpo)
                if recuperou and int(recuperou.group(1)):
                    conta["sem_memoria_recuperou"] += 1
                    ruins.append(f"{sessao} passo {numero}: recuperou {recuperou.group(1)} trechos")
            temperatura = re.search(r"\*\*Temperature:\*\* ([\d.]+)", corpo)
            if onde in _TAREFA and temperatura:
                conta["tarefa"] += 1
                if float(temperatura.group(1)) >= conversa:
                    conta["tarefa_a_quente"] += 1
                    ruins.append(f"{sessao} passo {numero}: 1ª rodada a {temperatura.group(1)}")
    return conta, ruins


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pasta", default="/app/logs")
    ap.add_argument("--dias", type=float, default=30)
    ap.add_argument("--desde", help="ISO em UTC; vence --dias")
    ap.add_argument("--casos", type=int, default=10)
    args = ap.parse_args()
    desde = datetime.fromisoformat(args.desde) if args.desde else datetime.utcnow() - timedelta(days=args.dias)
    conversa = ajustes().cerebro.temperatura
    total: Counter = Counter()
    ruins: list[str] = []
    for caminho in sorted(glob.glob(os.path.join(args.pasta, "session-*.md"))):
        if datetime.utcfromtimestamp(os.path.getmtime(caminho)) < desde:
            continue
        with open(caminho, encoding="utf-8", errors="replace") as f:
            conta, casos = medir(f.read(), os.path.basename(caminho)[8:16], desde, conversa)
        total += conta
        ruins += casos
    print(f"desde {desde:%Y-%m-%d %H:%M} UTC: {total['interacoes']} interações, {total['passos']} passos de continuação")
    print(f"recuperou com needs_memory=false: {total['sem_memoria_recuperou']} de {total['sem_memoria']}")
    print(f"tarefa com 1ª rodada a {conversa}: {total['tarefa_a_quente']} de {total['tarefa']}")
    for caso in ruins[:args.casos]:
        print("  -", caso)


if __name__ == "__main__":
    main()
