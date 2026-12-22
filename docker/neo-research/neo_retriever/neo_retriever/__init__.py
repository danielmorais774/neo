"""Retriever do Neo para o GPT Researcher (plugin, grupo ``gpt_researcher.retrievers``).

docs/pesquisa-web-implementacao-plan.md §2.2. Cada subconsulta vira um POST em
``/internal/pesquisa/buscar`` do neo-core, que busca, lê e devolve o texto
pronto. Com ``requires_scraping = False`` o SDK usa o ``raw_content`` e não
raspa nada; o contêiner nem tem internet.

Por que plugin e não ``RETRIEVER=custom``: o custom faz GET com timeout fixo de
20 s, e ler as páginas leva até ~20 s. Aqui o prazo é nosso, e o reinício do
neo-core (o ``--reload`` dele) ganha algumas tentativas em vez de virar
"nenhuma fonte".

O endereço e a credencial vêm do ambiente do PROCESSO desta pesquisa
(``executar.py`` recebe um ambiente por pesquisa): ``NEO_RETRIEVER_URL``,
``NEO_RETRIEVER_TOKEN`` (= ``<segredo>.<job_id>``), ``NEO_MODO``, ``NEO_RECORTE``.
"""

from __future__ import annotations

import os
import time

import requests

_PRAZO_S = float(os.environ.get("NEO_RETRIEVER_PRAZO_S", "90"))
_TENTATIVAS = 4


class NeoRetriever:
    requires_scraping = False

    def __init__(self, query: str, query_domains=None) -> None:
        self.query = query

    def search(self, max_results: int = 5) -> list[dict]:
        url = os.environ["NEO_RETRIEVER_URL"]
        cabecalho = {"Authorization": f"Bearer {os.environ['NEO_RETRIEVER_TOKEN']}"}
        corpo = {
            "consulta": self.query,
            "max_resultados": max_results,
            "modo": os.environ.get("NEO_MODO", "web"),
            "recorte": os.environ.get("NEO_RECORTE", "geral"),
        }
        for tentativa in range(_TENTATIVAS):
            try:
                r = requests.post(url, json=corpo, headers=cabecalho, timeout=_PRAZO_S)
            except requests.RequestException:
                # neo-core reiniciando (salvar é deploy): espera e tenta de novo.
                time.sleep(2 * (tentativa + 1))
                continue
            if r.status_code >= 500:
                time.sleep(2 * (tentativa + 1))
                continue
            if r.status_code != 200:
                # 401/404/409: credencial ou pesquisa encerrada. Não adianta insistir.
                return []
            return [
                {"url": x["url"], "raw_content": x["raw_content"], "title": x.get("title") or ""}
                for x in (r.json().get("resultados") or [])
                if x.get("raw_content")
            ]
        return []
