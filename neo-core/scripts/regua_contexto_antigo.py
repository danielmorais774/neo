"""Régua do contexto antigo: reaplica o v2 aos diários (docs/contexto-antigo-plan.md, F0).

Lê os ``session-*.md`` (seção "5. Recuperação de Contexto" de cada interação), passa os
trechos pelo mesmo ``core.agent.contexto_antigo.avaliar`` que roda no turno, com os
ajustes do ``neo.toml``, e imprime o que sai, por quê, e o que fica. Não grava nada.

    docker exec -w /app neo-core python scripts/regua_contexto_antigo.py --dias 14
    docker exec -w /app neo-core python scripts/regua_contexto_antigo.py --dias 14 --mostrar 20

Diário antigo não tem o papel de cada trecho: ele é tratado como do Neo, e um pedido do
usuário que comece por "vou buscar…" conta como aviso. Diário de 02/12 em diante tem a
seção "Contexto antigo: v2", que é a medida de verdade.
"""

from __future__ import annotations

import argparse
import collections
import glob
import os
import random
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.agent.contexto_antigo import Trecho, avaliar  # noqa: E402
from shared.ajustes import ajustes  # noqa: E402

_ITEM = re.compile(
    r"\*\*\[(\d+)\]\*\* \(source=`(\w+)`, score=([\d.]+), session=`(\w+)…`[^)]*\)\n```\n(.*?)\n```", re.S,
)
_PEDIDO = re.compile(r"### 1\. Input Recebido\s*\n+```\n(.*?)\n```", re.S)
_SECAO = re.compile(r"### 5\. Recuperação de Contexto \(\d+ resultados\)(.*?)### Context Selection", re.S)


def turnos(pasta: str, dias: float):
    agora = time.time()
    for caminho in sorted(glob.glob(os.path.join(pasta, "session-*.md"))):
        if agora - os.path.getmtime(caminho) > dias * 86400:
            continue
        sessao = os.path.basename(caminho)[8:16]
        texto = open(caminho, encoding="utf-8", errors="replace").read()
        for bloco in texto.split("\n## Interação ")[1:]:
            pedido, secao = _PEDIDO.search(bloco), _SECAO.search(bloco)
            if not (pedido and secao):
                continue
            itens = [
                Trecho(chave=f"{sessao}:{i}", texto=conteudo, nota=float(nota))
                for i, _fonte, nota, _ses, conteudo in _ITEM.findall(secao.group(1))
            ]
            if itens:
                yield sessao, pedido.group(1), itens


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pasta", default="/app/logs")
    ap.add_argument("--dias", type=float, default=14)
    ap.add_argument("--mostrar", type=int, default=10, help="turnos com referência ao passado a listar")
    args = ap.parse_args()
    aj = ajustes().contexto_antigo
    motivos: collections.Counter = collections.Counter()
    n_turnos = com_ref = turnos_com_fica = 0
    exemplos = []
    for sessao, pedido, itens in turnos(args.pasta, args.dias):
        n_turnos += 1
        av = avaliar(pedido, itens, aj)
        motivos.update(v.motivo for v in av.vereditos)
        if av.referencia:
            com_ref += 1
            textos = {t.chave: (t.nota, t.texto) for t in itens}
            exemplos.append((sessao, pedido, av.referencia, [(v.motivo, *textos[v.chave]) for v in av.vereditos]))
        if av.ficam:
            turnos_com_fica += 1
    total = sum(motivos.values())
    print(f"modo={aj.modo} | turnos com trechos: {n_turnos} | trechos: {total}")
    for motivo, n in motivos.most_common():
        print(f"  {motivo:15} {n:5} ({n / max(1, total):.0%})")
    print(f"turnos que apontam para o passado: {com_ref} | turnos em que algum trecho fica: {turnos_com_fica}")
    random.seed(7)
    for sessao, pedido, ref, vereditos in random.sample(exemplos, min(args.mostrar, len(exemplos))):
        print(f"\n== {sessao} [{ref}] {pedido[:140]!r}")
        for motivo, nota, texto in vereditos:
            print(f"   {motivo:14} {nota:.2f} {' '.join(texto.split())[:110]!r}")


if __name__ == "__main__":
    main()
