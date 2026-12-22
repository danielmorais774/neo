"""Casos F5 pelas fronteiras de contrato, evidência e livro."""
from decimal import Decimal

import pytest

from core.entrega.adapter import DeliverySession
from core.entrega.contrato import normalize_contract, parse_contract, preserve_task_instructions
from core.entrega.evidencia import Reading, normalize, price, prove
from core.entrega.redacao import fallback
from tests.test_delivery_pipeline import BASE, contract, item, reading


def test_legacy_contract_and_pix_aliases_preserve_mixed_restrictions():
    mixed = ["somente leitura de 7000 MB/s", "verificar compatibilidade com AM5", "não comprar SSD SATA"]
    data = {"tipo": "ranqueada", "onde": ["https://www.exemplo.com.br"], "campos": ["nome", "preco", "link", "estoque"],
            "restricoes": ["não comprar", "Disponível em estoque", "Exemplo Brasil", *mixed]}
    legacy = parse_contract(data)
    assert legacy.restricoes == mixed
    assert legacy.campos == ["nome", "preco", "link"] and legacy.criterio.preco_tipo == "a_vista"
    assert parse_contract(data, limpar_restricoes=False).restricoes == data["restricoes"]
    new, notes = normalize_contract({**data, "campos": ["preço Pix", "disponibilidade"]})
    assert new.criterio.preco_tipo == "pix" and new.restricoes == mixed
    assert any("esgotado sai por descarte" in note for note in notes)
    assert data["campos"][-1] == "estoque"
    task = preserve_task_instructions("Consulte os SSDs.", data)
    assert "não comprar" in task and "Disponível em estoque" not in task


@pytest.mark.parametrize("text, expected", [
    ("R$ 1 . 1 1 8 , 8 9 no Pix", Decimal("1118.89")),
    ("R$ 949,90 5% off à vista no Pix", Decimal("949.90")),
])
def test_currency_normalization_separates_cents_from_percentage(text, expected):
    assert price(text) == expected
    assert "949,905" not in normalize(text)


@pytest.mark.parametrize("text", [
    "R$ 949,90 5% off à vista no Pix",
    "R$ 949,90 com 5% de desconto no Pix",
    "R$ 949,90 no boleto",
    "R$ 949,90 em 10x no Pix",
    "Vendedor A\nR$ 949,90 no cartão\nVendedor B\nR$ 949,90 no Pix",
])
def test_pix_rejects_other_payment_methods_discounts_or_seller(text):
    r = reading(text)
    assert price(text.splitlines()[-1]) == Decimal("949.90")
    with pytest.raises(ValueError, match="Pix"):
        prove(r, "/a", "preco", {"valor":"R$ 949,90", "trecho":text.splitlines()[-1]}, price_type="pix")


@pytest.mark.parametrize("text", [
    "por R$ 90,00, com 10% de desconto já aplicado, no Pix",
    "por R$ 90,00\nno Pix (10% de desconto)",
    "À vista no Pix: R$ 90,00",
])
def test_price_is_explicitly_attributed_to_pix(text):
    assert prove(reading(text), "/a", "preco", {"valor": "R$ 90,00", "trecho": text}, price_type="pix").value == "R$ 90,00"


@pytest.mark.parametrize("reason", [
    "fora_do_criterio:SSD NVMe 1 TB",
    "fora_do_criterio:não é SSD NVMe de 1 TB (acessório)",
    "fora_do_criterio:produto sem 1TB",
])
def test_discard_uses_original_proof_when_current_list_changed(reason):
    session = DeliverySession(contract(restricoes=["SSD NVMe", "1 TB"]).model_dump())
    listed = "⟦→/a⟧ Adaptador SATA R$ 10,00 no Pix ⟦/→⟧"
    session.ledger.list_read(reading(listed, "/list", step=2, tab="B"))
    done, errors = session.ledger.discard_many(reading("Outra página", "/other", step=7, tab="A"), ["/a"], reason)
    candidate = session.ledger.candidates[BASE + "/a"]
    assert not errors and done == [BASE + "/a"]
    proof = candidate.discard_evidence
    assert (proof["url"], proof["step"], proof["tab"], proof["source"]) == (BASE + "/list", 2, "B", "lista")
    with pytest.raises(ValueError, match="SSD NVMe"):
        session.ledger.discard(reading(listed, "/list"), "/a", "fora_do_criterio:barato demais", "Adaptador SATA")


def test_stock_is_an_owned_discard_and_pix_gap_is_visible_after_partial_note():
    session = DeliverySession({"tipo": "coleta", "campos": ["nome", "preco", "link"], "criterio": {"preco_tipo": "pix"}})
    session.read({"url": BASE + "/a", "evidence_links": True,
                  "evidence_text": "Alpha\nR$ 949,90\n5% off à vista no Pix\n⟦→/b⟧ Relacionado: Esgotado ⟦/→⟧"},
                 tab="A", step=1)
    assert not session.observe({"chave": "/a", "campos": {"nome": {"valor": "Alpha", "trecho": "Alpha"}}}, tab="A")
    candidate = session.ledger.candidates[BASE + "/a"]
    assert not candidate.discarded
    result = session.finish("done")
    assert result["outcome"] == "partial"
    assert "A página anuncia 5% off no Pix sem mostrar o valor" in fallback(result)[1]
    session.read({"url": BASE + "/a", "evidence_links": True, "evidence_text": "Alpha\nNão está esgotado"}, tab="A", step=2)
    assert not candidate.discarded
    session.read({"url": BASE + "/a", "evidence_links": True, "evidence_text": "Alpha\nEsgotado\nAvise-me"}, tab="A", step=3)
    assert candidate.discarded == "esgotado"
    assert candidate.discard_evidence["step"] == 3
    assert "Descartei o item" in session.observation_receipt(item("/a", "Alpha", "R$ 949,90"), tab="A")


def test_c7ea_two_items_with_verified_pix_do_not_require_stock_field():
    raw = {
        "tipo": "ranqueada", "quantidade": 2, "campos": ["nome", "preco", "link", "estoque"],
        "criterio": {"preco_tipo": "pix"},
    }
    session = DeliverySession(raw)
    session.ledger.order_min = 2
    session.ledger.list_read(reading(
        "⟦→/kingston⟧ Kingston R$ 999,99 no PIX ⟦/→⟧\n"
        "⟦→/wd⟧ WD R$ 1.054,24 no PIX ⟦/→⟧\n"
        "⟦→/outro⟧ Outro R$ 1.199,90 no PIX ⟦/→⟧",
        "/list", from_start=True,
    ))
    for key, name, value in [("/kingston", "Kingston", "R$ 999,99"), ("/wd", "WD", "R$ 1.054,24")]:
        rid = session.read({"url": BASE + key, "evidence_links": True, "evidence_text": f"{name}\n{value} no PIX"},
                           tab="B", step=2)
        assert not session.observe({**item(key, name, value), "reading_id": rid}, tab="B")
    assert session.finish("done")["outcome"] == "complete"
