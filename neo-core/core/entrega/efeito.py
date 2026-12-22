"""A identidade de um envio: a trava do efeito DENTRO de um job.

A idempotência entre jobs é o `operation_id` (índice único em `agent_job`, cf.
fai_20261128_acu2). Dentro do job, a trava era "um clique de envio e mais
nenhum", e no job 542b36dc ela barrou o "Responder" da Q2 depois do da Q1. O
job morreu em loop de recusas com 1 de 10 questões salva
(docs/browser-envio-por-item-e-recusas-plan.md).

O mesmo envio é o mesmo botão, no mesmo item, com o mesmo conteúdo na área do
formulário:
- a Q2 de um questionário é outro item e outro texto;
- o "Confirmar" do modal aberto pelo "Enviar" é outro rótulo;
- reenviar o mesmo formulário, com os mesmos campos e na mesma tela, é o mesmo
  efeito, e é isso que o portão barra.

Usado pelo navegador local (`core/browser_local/driver.py`) e pelo do servidor
(`server.py`), que monta só este pacote.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

#: Dígitos fora da chave: o relógio da página ("Data e Hora Atual 17:25:12" num
#: portal) mudava o texto da área a cada segundo, e o mesmo envio pareceria outro.
_DIGITOS = re.compile(r"\d+")


def chave_do_efeito(acao: str, rotulo: str, snapshot: dict | None, item: Any = None) -> str:
    """Chave do envio. ``item`` é o lugar no contador da página (série, número), se houver."""
    region = (snapshot or {}).get("effect_region") or {}
    texto = " ".join(_DIGITOS.sub("#", str(region.get("text") or "")).split()).casefold()
    campos = sorted(str(f) for f in region.get("fields") or [])
    base = json.dumps(
        [
            "click" if acao in ("click", "click_text", "dblclick") else acao,
            " ".join(str(rotulo or "").split()).casefold(),
            list(item) if isinstance(item, (tuple, list)) else item,
            campos,
            hashlib.sha1(texto.encode("utf-8")).hexdigest()[:16],
            str((snapshot or {}).get("url") or ""),
        ],
        ensure_ascii=False,
    )
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:20]
