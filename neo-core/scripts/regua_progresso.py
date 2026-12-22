"""Régua do livro de progresso: reaplica `Progresso` aos diários do navegador local.

Reconstrói, de cada `## Passo` do `trace.md`, o snapshot que o modelo viu (o
texto de ">>> NA TELA AGORA" e a lista de elementos com [marcado], [desmarcado]
e [desabilitado]) e os cliques que deram certo, e imprime o placar que o livro
monta. Serve para medir o código velho e o novo sobre a mesma cena (E12,
docs/browser-envio-por-item-e-recusas-plan.md).

Limite: o diário não traz a confirmação do device ("→ SELECIONADO") no formato
que `marcou()` recebe, então marcações desta tarefa não entram; o
`nada_marcado_nesta_tarefa` sai verdadeiro mesmo quando ela marcou.

Uso (cópia do código em PYTHONPATH, diários copiados para o Mac):
    PYTHONPATH=<neo-core> python scripts/regua_progresso.py <trace.md> [<trace.md> ...]
"""
from __future__ import annotations

import json
import re
import sys

from core.browser_local.progresso import Progresso


def reaplicar(trace: str) -> Progresso:
    p = Progresso()
    for bloco in re.split(r"\n## Passo ", trace)[1:]:
        m = re.search(r">>> NA TELA AGORA[^\n]*\n(.*?)\n\nElementos \(\d+\):\n(.*?)\n```", bloco, re.S)
        if not m:
            continue
        tela, linhas = m.group(1), m.group(2)
        elementos = []
        for linha in linhas.splitlines():
            e = re.match(r'\s*\[(\d+)\] (\w+)(?:\([^)]*\))? "([^"]*)"(.*)', linha)
            if not e:
                continue
            el = {"ref": int(e.group(1)), "tag": e.group(2), "text": e.group(3)}
            resto = e.group(4)
            if "[marcado]" in resto:
                el["checked"] = True
            if "[desmarcado]" in resto:
                el["checked"] = False
            if "[desabilitado]" in resto:
                el["disabled"] = True
            elementos.append(el)
        url = re.search(r"- URL: `([^`]+)`", bloco)
        p.ver({"url": url.group(1) if url else "", "tela": tela, "elements": elementos,
               "text": tela, "main": None})
        for c in re.finditer(r"▶ `click` \{[^}]*\} → ok · \d+ms — ([^\n]*)", bloco):
            p.clicou(c.group(1).strip())
    return p


def main(caminhos: list[str]) -> None:
    for caminho in caminhos:
        with open(caminho, encoding="utf-8") as f:
            p = reaplicar(f.read())
        d = p.placar_detalhado() or {}
        print(f"=== {caminho}\nplacar: {p.placar()}")
        for linha in p.linhas():
            print("  " + linha[:150])
        print(json.dumps({k: d.get(k) for k in ("respondidas", "total", "nao_vistas", "pendentes_faixas", "pagina")},
                         ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])
