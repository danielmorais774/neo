"""A prévia de JSON diz em que ordem está cada lista datada (docs/leitura-de-pagina-render-plan.md G4).

Sessão 764c3932 (26/11): `history: [6 × {date, …}]` não dizia que o mais novo é o último.
O modelo leu `.history[0]` (21/11) como o estado de hoje, e o exemplo de consulta
sugeria justamente `[0]`.
"""

from __future__ import annotations

from core.workbench.outputs import jq_examples, json_shape, list_order

_TRACKER = {
    "updated": "2026-11-26T10:23:53Z",
    "efforts": [
        {"id": "b", "assessedAt": "2026-11-25", "gta": {"fps": 3}},
        {"id": "a", "assessedAt": "2026-11-26", "gta": {"fps": 25}},
        {"id": "c", "assessedAt": "2026-11-24", "gta": {"fps": 8}},
    ],
    "changes": [
        {"date": "2026-11-25", "kind": "new", "text": "x"},
        {"date": "2026-11-25", "kind": "up", "text": "y"},
        {"date": "2026-11-26", "kind": "up", "text": "NotNozy takes the lead"},
    ],
    "history": [
        {"date": "2026-11-21", "leader": 6.3},
        {"date": "2026-11-26", "leader": 87.8},
    ],
    "headlines": [
        {"title": "b", "date": "2026-11-26T09:20:00"},
        {"title": "a", "date": "2026-11-25T16:57:00"},
    ],
    "tags": [{"name": "a"}, {"name": "b"}],
}


def test_ordem_contada_item_por_item():
    assert list_order(_TRACKER["changes"]) == ("date", "crescente")
    assert list_order(_TRACKER["headlines"]) == ("date", "decrescente")
    assert list_order(_TRACKER["efforts"]) == ("assessedAt", "fora de ordem")
    assert list_order(_TRACKER["tags"]) is None
    assert list_order([{"date": "2026-11-25"}, {"date": "2026-11-25"}]) is None


def test_forma_mostra_a_faixa_e_onde_esta_o_mais_novo():
    forma = json_shape(_TRACKER)
    linha = next(ln for ln in forma.splitlines() if ln.strip().startswith("history:"))
    assert "date 2026-11-21 → 2026-11-26" in linha and "o mais novo é o ÚLTIMO, [-1]" in linha
    linha = next(ln for ln in forma.splitlines() if ln.strip().startswith("headlines:"))
    assert "o mais novo é o primeiro, [0]" in linha


def test_lista_fora_de_ordem_ou_sem_data_fica_como_era():
    forma = json_shape(_TRACKER)
    for chave in ("efforts:", "tags:"):
        linha = next(ln for ln in forma.splitlines() if ln.strip().startswith(chave))
        assert "mais novo" not in linha


def test_exemplos_apontam_o_item_mais_novo():
    exemplos = " ".join(jq_examples(_TRACKER, "/workspace/t.json"))
    assert ".changes[-1]" in exemplos
    assert ".changes[0]" not in exemplos and ".history[0]" not in exemplos


def test_lista_no_topo_crescente():
    dados = [{"date": "2026-11-01", "v": 1}, {"date": "2026-11-02", "v": 2}]
    assert "jq='.[-1]'" in jq_examples(dados, "/workspace/l.json")[0]
