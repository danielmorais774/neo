"""Corpus e retrato da F0 da composição como tool do cérebro.

docs/composicao-como-tool-do-cerebro-f0.md. Os testes do resolvedor da F1 leem
estes dois arquivos; este teste garante que eles continuam coerentes entre si,
para um corpus editado à mão não virar teste que passa sem medir nada.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

F0 = Path(__file__).resolve().parents[1] / "replay" / "composition" / "f0"
CORPUS = json.loads((F0 / "corpus.json").read_text())
SNAPSHOT = json.loads((F0 / "wikimedia.json").read_text())
ITEMS = [(category, item) for category in CORPUS["categorias"] for item in category["itens"]]


@pytest.mark.parametrize(("category", "item"), ITEMS, ids=[f"{c['id']}-{i['curto']}" for c, i in ITEMS])
def test_cada_item_tem_ouro_busca_e_fatos(category, item):
    assert item["ouro"] in SNAPSHOT["fatos"], "ouro sem fatos no retrato"
    for form in ("curto", "proprio"):
        assert f"pt|{item[form]}" in SNAPSHOT["buscas"], f"busca '{item[form]}' não gravada"


def test_nome_proprio_traz_o_ouro_entre_os_candidatos():
    # A F1 escolhe entre candidatos reais; se o ouro não está entre eles, nenhuma
    # regra de escolha acerta. Só a holding da Natura fica de fora, de propósito.
    fora = [
        item["proprio"] for _, item in ITEMS
        if item["ouro"] not in {hit["id"] for hit in SNAPSHOT["buscas"][f"pt|{item['proprio']}"]}
    ]
    assert fora == ["Natura &Co"]


def test_selecoes_de_lista_tem_ligacoes_e_ouro():
    for selection in CORPUS["selecoes_de_lista"]:
        assert selection["ouro"], selection["id"]
        for wiki, title in selection["fontes"].items():
            linked = set(SNAPSHOT["ligacoes"][f"{wiki}|{title}"])
            assert set(selection["ouro"]) <= linked, (selection["id"], wiki)
