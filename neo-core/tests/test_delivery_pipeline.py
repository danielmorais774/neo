"""Regressões da esteira: o texto do agente não substitui prova do leitor."""
from decimal import Decimal

import pytest

from core.entrega.adapter import DeliverySession
from core.entrega.contrato import parse_contract
from core.entrega.evidencia import Reading, normalize, price, prove
from core.entrega.livro import Ledger, product_id
from core.entrega.redacao import check_draft, fallback, render_draft
from core.entrega.termino import Gate, confirm_effect, outcome


BASE = "https://store.test"


def contract(**over):
    return parse_contract({"tipo": "ranqueada", "quantidade": 3, "campos": ["nome", "preco", "link"], **over})


def reading(text, key="/a", step=1, **over):
    return Reading(BASE + key, text, step, linked=True, **over)


def item(key, name, value):
    return {"chave": key, "campos": {"nome": {"valor": name, "trecho": name},
            "preco": {"valor": value, "rotulo": "no PIX", "trecho": value + " no PIX"}}}


def observe(book, key, name, value, step=2):
    return book.observe(reading(name + "\n" + value + " no PIX", key, step), item(key, name, value))


@pytest.mark.parametrize("raw", [
    {"tipo": "x"}, {"quantidade": 0}, {"quantidade": True}, {"tipo": "ranqueada"},
    {"tipo": "coleta"}, {"onde": ["store.test/other"]}, {"campos": ["senha"]},
])
def test_contract_fails_at_tool_boundary(raw):
    with pytest.raises(ValueError):
        parse_contract(raw)


def test_domain_scope_and_defaults():
    c = contract()
    assert c.unidade == "produto" and c.criterio.preco_tipo == "a_vista"
    with pytest.raises(ValueError):
        parse_contract({"onde": ["current.test"]}, start_url="https://abandoned.test/")


def test_related_price_on_product_page_is_rejected():
    r = reading("WD Green R$ 1.054,24 no PIX ⟦→/sn570⟧ WD Blue R$ 1.253,25 no PIX ⟦/→⟧")
    with pytest.raises(ValueError, match="outro item"):
        prove(r, "/a", "preco", {"valor": "R$ 1.253,25", "trecho": "R$ 1.253,25 no PIX"})
    assert price(prove(r, "/sn570", "preco", {"valor": "R$ 1.253,25", "trecho": "R$ 1.253,25 no PIX"}).value) == Decimal("1253.25")


def test_link_boundary_cannot_be_crossed_or_truncated_into_page_text():
    for text in ["R$ ⟦→/other⟧ 100,00 no PIX ⟦/→⟧", "⟦→/other⟧ R$ 100,00 no PIX", "⟦→/oth"]:
        with pytest.raises(ValueError):
            prove(reading(text), "/a", "preco", {"valor": "R$ 100,00", "trecho": "R$ 100,00 no PIX"})


def test_old_flattened_reader_cannot_prove_a_value():
    with pytest.raises(ValueError, match="fronteiras"):
        prove(Reading(BASE + "/a", "Nome", 1), "/a", "nome", {"valor": "Nome", "trecho": "Nome"})


@pytest.mark.parametrize("text,value,excerpt", [
    ("de R$ 200,00 no PIX", "R$ 200,00", "R$ 200,00 no PIX"),
    ("R$ 1.100,00 no PIX", "100,00", "100,00 no PIX"),
])
def test_quote_cannot_remove_old_price_context_or_cut_number(text, value, excerpt):
    with pytest.raises(ValueError):
        prove(reading(text), "/a", "preco", {"valor": value, "trecho": excerpt})


def test_same_url_different_verified_sellers_are_separate_offers():
    b = Ledger(contract(quantidade=1, unidade="oferta", campos=["nome", "preco", "link", "vendedor"]))
    for seller, value, step in [("Loja A", "R$ 100,00", 1), ("Loja B", "R$ 200,00", 2)]:
        raw = item("/a", "Alpha", value)
        raw["campos"]["vendedor"] = {"valor": seller, "trecho": seller}
        b.observe(reading(f"Alpha {value} no PIX {seller}", step=step), raw)
    assert len(b.candidates) == 2
    assert not any(c.conflict() for c in b.candidates.values())
    assert b.ranked()[0].current("vendedor").value == "Loja A"


def test_listing_without_seller_is_resolved_by_newer_bound_product_page():
    b = Ledger(contract(quantidade=1))
    b.list_read(reading("⟦→/a⟧ Alpha R$ 100,00 no PIX ⟦/→⟧", "/list"))
    raw = item("/a", "Alpha", "R$ 100,00")
    raw["campos"]["nome"]["rotulo"] = "nome do produto"
    raw["campos"]["vendedor"] = {"valor": "Loja A", "trecho": "Vendido por Loja A", "rotulo": "vendedor"}
    assert not b.observe(reading("Alpha R$ 100,00 no PIX Vendido por Loja A", step=2), raw)
    assert len(b.candidates) == 1 and not b.missing(next(iter(b.candidates.values())))


def test_fabricated_item_key_does_not_create_a_phantom_candidate():
    b = Ledger(contract())
    with pytest.raises(ValueError, match="chave"):
        b.observe(reading("Alpha R$ 100,00 no PIX"), item("/invented", "Alpha", "R$ 100,00"))
    assert not b.candidates


def test_spaced_digits_and_nbsp_are_price_not_arithmetic():
    assert price("R$ 1 . 2 5 3 , 2 5") == Decimal("1253.25")
    r = reading("R$\u00a01 . 2 5 3 , 2 5 à vista no PIX")
    e = prove(r, "/a", "preco", {"valor": "R$ 1.253,25", "trecho": "R$ 1.253,25 à vista no PIX"})
    assert e.source == "pagina_do_item"
    assert Decimal("1129.55") < Decimal("1156.00")


@pytest.mark.parametrize("excerpt,value", [
    ("R$ 1.099", "R$ 1.099"), ("R$ 100,00", "R$ 100,00"),
    ("de R$ 200,00 por R$ 100,00 no PIX", "R$ 200,00"),
    ("10x de R$ 100,00 no PIX", "R$ 100,00"),
    ("R$ 100,00 no PIX ou R$ 120,00", "R$ 120,00"),
])
def test_filters_crossed_prices_and_installments_are_not_cash(excerpt, value):
    with pytest.raises(ValueError):
        prove(reading(excerpt), "/a", "preco", {"valor": value, "trecho": excerpt})


def test_page_wins_list_and_newer_conflict_needs_new_page():
    b = Ledger(contract(quantidade=1))
    assert not observe(b, "/a", "WD Blue", "R$ 1.253,25", step=2)
    listing = reading("⟦→/a⟧ WD Blue R$ 1.073,25 no PIX ⟦/→⟧", "/list", step=3)
    assert not b.observe(listing, item("/a", "WD Blue", "R$ 1.073,25"))
    c = b.candidates[BASE + "/a"]
    assert c.current("preco").value == "R$ 1.253,25" and c.conflict()
    assert not b.ranked()
    observe(b, "/a", "WD Blue", "R$ 1.253,25", step=4)
    assert not c.conflict() and len(b.ranked()) == 1
    same = reading("⟦→/a⟧ WD Blue R$ 1.073,25 no PIX ⟦/→⟧", "/list", step=5)
    b.observe(same, item("/a", "WD Blue", "R$ 1.073,25"))
    assert not c.conflict()
    changed = reading("⟦→/a⟧ WD Blue R$ 1.074,25 no PIX ⟦/→⟧", "/list", step=6)
    b.observe(changed, item("/a", "WD Blue", "R$ 1.074,25"))
    assert c.conflict()


def test_identity_merges_products_but_preserves_different_offers():
    b = Ledger(contract())
    for key, value in [("/633107", "R$ 1.156,00"), ("/1021928", "R$ 1.259,00"), ("/621162", "R$ 1.199,99")]:
        observe(b, key, "Kingston NV3 SNV3S/1000G", value)
    assert len(b.candidates) == 3
    assert len(b.ranked()) == 1
    assert b.ranked()[0].key.endswith("/633107")
    assert product_id("Kingston NV3 SNV3S/1000G") != product_id("Kingston NV3 SNV3S/2000G")


def test_discard_requires_bound_reason_and_cannot_claim_duplicate():
    b = Ledger(contract(restricoes=["NVMe"]))
    r = reading("Esgotado ⟦→/other⟧ SATA ⟦/→⟧")
    with pytest.raises(ValueError):
        b.discard(r, "/a", "duplicado", "Esgotado")
    with pytest.raises(ValueError):
        b.discard(r, "/a", "fora_do_criterio:NVMe", "SATA")
    b.discard(r, "/a", "esgotado", "Esgotado")
    assert b.candidates[BASE + "/a"].discarded == "esgotado"


def test_coverage_counts_all_priced_links_even_if_agent_does_not_note_them():
    b = Ledger(contract(quantidade=1), order_min=2)
    r = reading("⟦→/a⟧ Alpha R$ 100,00 no PIX ⟦/→⟧\n⟦→/b⟧ Beta R$ 200,00 no PIX ⟦/→⟧", "/list", from_start=True)
    b.list_read(r)
    assert b.coverage["read"] == 2
    observe(b, "/a", "Alpha", "R$ 100,00")
    b.refresh_coverage()
    assert b.coverage["ordered"] and b.coverage["catalog"]
    assert b.result(termination="done")["outcome"] == "complete"
    # Não confiar no texto "ordenado", nem no parâmetro da URL.
    b.list_read(reading("ordenado por preço ⟦→/a⟧ Alpha R$ 200,00 no PIX ⟦/→⟧\n⟦→/b⟧ Beta R$ 100,00 no PIX ⟦/→⟧", "/list", step=4, from_start=True))
    assert not b.coverage["ordered"]


def test_missing_dale_and_unchecked_cheaper_nv3_block_done():
    b = Ledger(contract(), order_min=2)
    listing = reading("⟦→/621162⟧ NV3 R$ 999,99 no PIX ⟦/→⟧\n⟦→/533112⟧ Dale7 R$ 1.118,89 no PIX ⟦/→⟧", "/list", from_start=True)
    b.list_read(listing)
    for key, name, value in [("/sn350", "WD Green", "R$ 1.054,24"), ("/nv3", "Kingston", "R$ 1.156,00"), ("/sn570", "WD Blue", "R$ 1.253,25")]:
        observe(b, key, name, value)
    result = b.result(termination="done")
    assert result["outcome"] == "partial"
    assert any("/621162" in x for x in result["gaps"])
    assert any("/533112" in x for x in result["gaps"])
    gate = Gate(max_refusals=3, extra_steps=8)
    assert all(gate.check(b, step) for step in (1, 2, 3))
    assert gate.check(b, 4) == []
    assert b.result(termination="done")["outcome"] == "partial"


@pytest.mark.parametrize("termination", ["give_up", "timeout", "stopped", "error", "needs_answer", "needs_release"])
def test_every_termination_has_outcome_independent_from_queue(termination):
    b = Ledger(contract())
    assert b.result(termination=termination)["outcome"] == "partial"
    b.blocker = "login necessário"
    assert b.result(termination=termination)["outcome"] == "blocked"
    observe(b, "/a", "Alpha", "R$ 100,00")
    assert b.result(termination=termination)["outcome"] == "partial"


def test_multitab_origin_is_code_stamped_and_failure_is_bounded():
    d = DeliverySession(contract().model_dump())
    d.read({"url": BASE + "/a", "evidence_text": "Alpha R$ 100,00 no PIX", "evidence_links": True}, tab="C", step=23)
    assert not d.observe(item("/a", "Alpha", "R$ 100,00"), tab="C")
    e = d.ledger.candidates[BASE + "/a"].current("preco")
    assert (e.tab, e.step) == ("C", 23)
    wrong = item("/a", "Alpha", "R$ 999,99")
    assert d.observe(wrong, tab="C") and d.observe(wrong, tab="C")
    with pytest.raises(ValueError, match="EVIDENCE_EXHAUSTED"):
        d.observe(wrong, tab="C")


def test_action_requires_new_text_and_operation_and_fields():
    args = dict(before="Enviar", after="Enviado com sucesso", excerpt="Enviado com sucesso", clicked=True,
                operation_id="authorization-1", fields=["Nome: Teste"])
    b = Ledger(contract(tipo="acao"))
    b.effect = confirm_effect(**args)
    assert outcome(b, termination="done")[0] == "complete"
    for over in [{"before": "Enviado com sucesso"}, {"clicked": False}, {"after": "Outra página"}, {"operation_id": ""}, {"fields": []},
                 {"after": "Não enviado com sucesso"}, {"after": "Erro: enviado com sucesso"}]:
        b.effect = confirm_effect(**(args | over))
        assert outcome(b, termination="done")[0] == "partial"


def test_image_requires_item_bound_attributes_not_a_text_url():
    source = "https://cdn.test/a.jpg"
    r = reading("Produto", images=({"url": source, "owner": BASE + "/a", "label": "og:image"},))
    assert prove(r, "/a", "imagem", {"valor": source}).value == source
    with pytest.raises(ValueError):
        prove(r, "/other", "imagem", {"valor": source})
    with pytest.raises(ValueError):
        prove(reading("imagem: " + source), "/a", "imagem", {"valor": source})


def test_download_requires_nonempty_file_and_coherent_registered_type():
    from core.entrega.arquivo import verified_downloads
    valid = {"name": "report.pdf", "bytes": 100, "mime": "application/pdf"}
    assert verified_downloads([valid]) == [valid]
    for over in [{"bytes": 0}, {"incomplete": True}, {"mime": "image/png"}, {"bytes": "invalid"}, {"mime": ""},
                 {"exists": False}, {"error": "NETWORK_FAILED"}, {"state": "interrupted"}]:
        assert verified_downloads([valid | over]) == []


def test_redaction_rejects_field_tokens_swaps_raw_values_and_uncovered_superlative():
    b = Ledger(contract(quantidade=1))
    observe(b, "/a", "Alpha", "R$ 100,00")
    result = b.result(termination="done")
    for draft in ["{{1.nome}} por {{2.preco}} {{lacunas}}", "O menor preço é {{1}}. {{lacunas}}", "{{1}} por R$ 1,00. {{lacunas}}", "Enviei. {{lacunas}}", "{{1}}"]:
        assert check_draft(draft, result)
    assert "R$ 100,00" in render_draft("Entre os itens lidos: {{1}}. {{lacunas}}", result)
    conclusion, report = fallback(result)
    assert "Não consegui concluir" in conclusion and "100,00" in report
