"""Resumo por categoria: o LLM escreve, o código decide (docs/noticias-plan.md §9.3)."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from core.noticias.coleta import Manchete
from core.noticias.resumo import Item, interpretar, montar_entrada, renderizar, resumir_categoria
from shared.ajustes import Noticias

AGORA = datetime(2026, 11, 22, 9, 0, tzinfo=timezone.utc)


def _item(n: int, fonte: str, leitura="completo", linha="") -> Item:
    m = Manchete(f"id{n}", fonte, "politica", linha, f"Título {n}", f"https://{fonte.lower()}.example/{n}", AGORA)
    return Item(m, corpo=f"Corpo da matéria {n}. " * 10 if leitura != "so_manchete" else "", leitura=leitura)


ITENS = [_item(1, "Folha", linha="centro"), _item(2, "Gazeta", linha="direita"), _item(3, "Nexo", "so_manchete")]


def test_url_vem_da_manchete_e_indice_inventado_cai():
    bruto = json.dumps({"topicos": [
        {"titulo": "A", "texto": "Fato A.", "falado": "Fato A.", "itens": [1, 2], "completude": "completo"},
        {"titulo": "B", "texto": "Fato B.", "falado": "Fato B.", "itens": [99]},
        {"titulo": "C", "texto": "Fato C.", "falado": "Fato C.", "itens": [3], "completude": "completo"},
    ]})
    ts = interpretar(bruto, ITENS, topicos_max=6, falado_max=90)
    assert [t.titulo for t in ts] == ["A", "C"]
    assert ts[0].fontes == [("Folha", "https://folha.example/1"), ("Gazeta", "https://gazeta.example/2")]
    # C só tem item "só manchete": o código marca parcial mesmo o modelo dizendo completo.
    assert ts[1].completude == "parcial"


def test_falado_cortado_no_fim_da_frase():
    longo = "Primeira frase curta. " + "palavra " * 200
    bruto = json.dumps({"topicos": [{"titulo": "A", "texto": "x", "falado": longo, "itens": [1]}]})
    t = interpretar(bruto, ITENS, topicos_max=6, falado_max=90)[0]
    assert t.falado == "Primeira frase curta."


def test_teto_de_topicos():
    bruto = json.dumps({"topicos": [
        {"titulo": str(i), "texto": "x", "falado": "x", "itens": [1]} for i in range(10)]})
    assert len(interpretar(bruto, ITENS, topicos_max=3, falado_max=90)) == 3


def test_entrada_marca_dado_linha_e_leitura():
    e = montar_entrada("politica", ITENS, AGORA, 1200)
    assert "DADOS copiados de sites" in e
    assert "[2] fonte=Gazeta | linha=direita | leitura=completo" in e
    assert "leitura=so_manchete" in e and "(só manchete)" in e
    assert "HOJE: 2026-11-22 (domingo)" in e


def test_render_com_links_e_aviso_de_so_manchete():
    bruto = json.dumps({"topicos": [{"titulo": "C", "texto": "Fato C.", "falado": "x", "itens": [3]}]})
    texto = renderizar("politica", interpretar(bruto, ITENS, topicos_max=6, falado_max=90), AGORA)
    assert texto.startswith("## Política — 22/11, 06:00")
    assert "[Nexo](https://nexo.example/3) · só manchete" in texto


@pytest.mark.asyncio
async def test_json_quebrado_tenta_de_novo_e_depois_desiste():
    respostas = ["isto não é json", json.dumps({"topicos": [{"titulo": "A", "texto": "x", "falado": "x", "itens": [1]}]})]

    async def completar(sistema, usuario, max_tokens):
        return respostas.pop(0)

    ts = await resumir_categoria(completar, "politica", ITENS, AGORA, Noticias())
    assert [t.titulo for t in ts] == ["A"]

    async def sempre_ruim(sistema, usuario, max_tokens):
        return "```json\n{quebrado"

    with pytest.raises(RuntimeError):
        await resumir_categoria(sempre_ruim, "politica", ITENS, AGORA, Noticias())
