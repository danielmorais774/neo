"""Resultado de busca sem NENHUM termo da consulta é lixo, e sai da lista.

E2E 50a4ec3b (01/12): "IPCA 2025 tabela oficial IBGE" voltou cinco sites
pornográficos indonésios. A cota do Google CSE tinha acabado, o SearXNG ficou
vazio, e o ``ddgs`` em modo ``auto`` caiu no Yahoo, que do IP da VPS responde
com lixo. A continuação por falha do job tentou se recuperar com essa busca e
desistiu.

O filtro DESCARTA; não rebaixa. Rebaixar e completar a cota deixa o lixo passar
justo quando a busca está ruim (``mem_20261201_prmr``). Se tudo for descartado,
o executor trata o backend como falho e tenta o próximo: "nada pertinente" não
é "nada existe".
"""

from __future__ import annotations

import re
import unicodedata

#: Palavras que não dizem o assunto (pt/en/es): não contam como "termo da consulta".
_VAZIAS = frozenset(
    """para pela pelo pelas pelos como qual quais quem onde quando porque sobre entre
    mais menos muito muita esta este esse essa isso aqui hoje ontem agora qual tabela
    with from that this what which when where does have will about como cual para
    oficial official resultado resultados noticia noticias news ultimas ultima latest
    janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro
    january february march april june july august september october november december""".split()
)


def _normalizar(texto: str) -> str:
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFD", str(texto or "").lower())
        if unicodedata.category(c) != "Mn"
    )
    return " ".join(re.findall(r"[a-z0-9]+", sem_acento))


def termos(consulta: str) -> list[str]:
    """Termos que dizem o assunto: 4+ letras (ou sigla/número de 3+), fora das vazias."""
    saida = []
    for t in _normalizar(consulta).split():
        if t in _VAZIAS:
            continue
        if t.isdigit():
            continue  # ano e número: o lixo também traz "2026"
        if len(t) >= 4 or (len(t) == 3 and not t.isalpha()):
            saida.append(t)
    return saida


def pertinente(consulta_termos: list[str], titulo: str, trecho: str, url: str) -> bool:
    """Ao menos um termo da consulta no título, no trecho ou na URL."""
    if not consulta_termos:
        return True
    alvo = _normalizar(f"{titulo} {trecho} {url}")
    alvo_junto = alvo.replace(" ", "")
    for t in consulta_termos:
        if t in alvo or (len(t) >= 5 and t in alvo_junto):
            return True
    return False
