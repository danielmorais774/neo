#!/usr/bin/env python3
"""Análise rápida de CSV — repassa para ``tabela.py perfil``.

Uso: analise_csv.py <caminho-ou-url> [--sep X] [--top N] [--max-rows N]

Fica para o comando antigo continuar valendo. A versão anterior lia no máximo
100 MB SEM avisar (a última linha podia sair cortada) e guardava todas as linhas na
memória; o ``tabela.py`` lê em fluxo, o arquivo inteiro, e diz o fuso e a janela das
datas. ``--top`` e ``--max-rows`` são aceitos e ignorados.
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import tabela  # noqa: E402 — depende do sys.path acima


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("--sep", default=None)
    ap.add_argument("--top", type=int, default=3)
    ap.add_argument("--max-rows", type=int, default=0)
    args = ap.parse_args()
    argv = ["perfil", args.source]
    if args.sep:
        argv += ["--sep", args.sep]
    return tabela.main(argv)


if __name__ == "__main__":
    sys.exit(main())
