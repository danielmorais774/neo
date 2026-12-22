"""A página que ele citou vem antes do arquivo do mesmo site (docs/leitura-de-pagina-render-plan.md §11).

Sessão 7f84641b (26/11): o Daniel pediu "como está o andamento … no PortWatch
(portwatch-vi.xyz)". O modelo não leu a página: abriu uma nota velha do caderno que
ensinava o método e foi direto ao `curl` do arquivo de dados do site, cujo resumo pronto
estava atrasado. Respondeu o líder errado; a página mostrava outro.

Regra de código, sem nome de site: se ele citou um site (na mensagem ou no texto da
tarefa agendada) e o comando baixa algo DESSE site antes de o turno ter pedido a página
ao `web_fetch`, o comando volta recusado UMA vez, pedindo a página primeiro. Depois da
página (ou do aviso), o download fica livre: baixar um arquivo que a página linka é
legítimo. O arquivo exato que ele escreveu passa sempre.
"""

from __future__ import annotations

import re
from typing import Any

from core.authority.turn import _URL_RE, canonical_url, current_authority, host_of, same_site

#: O comando busca algo na rede (curl, wget, requests, urllib, httpx).
_BAIXA_RE = re.compile(r"\b(curl|wget|requests\.get|urlopen|urllib|httpx)\b", re.IGNORECASE)


def page_first(command: str) -> dict[str, Any] | None:
    """A recusa (o resultado da tool) quando o comando pula a página citada, ou ``None``."""
    autoridade = current_authority()
    if autoridade is None or not autoridade.cited_hosts or not _BAIXA_RE.search(command or ""):
        return None
    escritas = {canonical_url(u) for u in _URL_RE.findall(autoridade.user_text)}
    for url in _URL_RE.findall(command):
        host = host_of(url)
        alvo = next((c for c in sorted(autoridade.cited_hosts) if same_site(host, c)), None)
        if alvo is None or canonical_url(url) in escritas:
            continue
        if any(same_site(lida, alvo) or same_site(alvo, lida) for lida in autoridade.pages_read):
            continue
        if alvo in autoridade.page_first_warned:
            continue
        autoridade.page_first_warned.add(alvo)
        pagina = next(
            (u for u in _URL_RE.findall(autoridade.user_text) if same_site(host_of(u), alvo)),
            f"https://{alvo}/",
        )
        return {
            "ok": False,
            "error": "leia_a_pagina_primeiro",
            "message": (
                f"Ele citou o site {alvo}. Leia primeiro a PÁGINA que ele citou: "
                f"web_fetch(url={pagina!r}). O que a página mostra é a resposta; um arquivo de "
                "dados do site pode não ter os números que a página calcula, nem estar em dia "
                "(e uma nota antiga do caderno não é a fonte). Depois da página, se ainda "
                "precisar de um arquivo, este comando passa."
            ),
            "command": command,
        }
    return None
