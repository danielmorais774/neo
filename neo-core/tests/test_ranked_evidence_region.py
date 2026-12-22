"""Regressão do transporte de comprovantes da busca no navegador local."""
import pytest

from core.entrega.evidencia import Reading, prove
from core.entrega.adapter import DeliverySession
from tests.browser_local.test_driver import _driver
from tests.test_delivery_pipeline import BASE, contract, item, reading


@pytest.mark.asyncio
async def test_batch_keeps_term_reading_and_exposes_its_id():
    from core.browser_local.driver import Aba

    driver = _driver([], delivery_contract=contract().model_dump())
    url = BASE + "/alpha?offer=1"
    driver._abas = {"B": Aba(rotulo="B", tab_ref=52, url=url, origem="auxiliar")}
    snapshot = {
        "url": url, "evidence_text": "R$ 949,90\n5% off no Pix",
        "evidence_links": True, "evidence_region": "busca:pix", "evidence_title": "Alpha",
        "evidence_truncated": True, "achados": 1,
    }
    calls = []

    async def call(action, args):
        calls.append(action)
        if action == "browser.extract":
            return snapshot
        return {"ok": True}

    driver._call = call
    receipt = await driver._acao_ler_abas(["B"], "Pix")
    reading = driver.delivery.readings["B"]
    assert reading.region == "busca:pix" and reading.title == "Alpha"
    assert reading.url == url and reading.truncated
    assert f"reading_id={reading.reading_id}" in receipt
    assert "região: busca:pix (truncada)" in receipt
    assert "browser.snapshot" not in calls


def test_boundaries_keep_prices_on_separate_blocks():
    value = "R$ 99,00"
    proof = Reading(BASE + "/alpha", value + " ⟦regiao⟧ no Pix", 1, linked=True)
    with pytest.raises(ValueError):
        prove(proof, "/alpha", "preco", {"valor": value, "trecho": value + " no Pix"}, price_type="pix")
    proof = Reading(BASE + "/alpha", "⟦→/other⟧ Outro R$ 99,00 no Pix ⟦/→⟧", 1, linked=True)
    with pytest.raises(ValueError, match="outro item"):
        prove(proof, "/alpha", "preco", {"valor": value, "trecho": value + " no Pix"}, price_type="pix")


def test_reading_binds_short_and_omitted_keys_to_exact_offer_and_ranks_three():
    session = DeliverySession(contract(criterio={"preco_tipo": "pix"}).model_dump())
    paths = ["/ssd-a?offer=one", "/ssd-b?offer=two", "/ssd-c?offer=three"]
    prices = ["R$ 100,00", "R$ 200,00", "R$ 300,00"]
    listing = "\n".join(f"⟦→{path}⟧ SSD {i} {value} no Pix ⟦/→⟧"
                        for i, (path, value) in enumerate(zip(paths, prices)))
    listing += "\n⟦→/ssd-d⟧ SSD mais caro R$ 400,00 no Pix ⟦/→⟧"
    session.ledger.order_min = len(paths)
    session.ledger.list_read(reading(listing, "/lista", from_start=True))
    for i in reversed(range(len(paths))):
        path, value = paths[i], prices[i]
        name = f"SSD {i}"
        rid = session.read({"url": BASE + path, "evidence_links": True, "evidence_item_page": True,
                            "evidence_text": f"{name}\n{value} no Pix"}, tab=str(i), step=i + 2)
        note = {**item(path.split("?")[0], name, value), "reading_id": rid}
        with pytest.raises(ValueError, match="chave"):
            session.observe({**note, "chave": path.split("?")[0] + "?offer=wrong"}, tab="lista")
        if i == 1:
            del note["chave"]
        assert not session.observe(note, tab="lista")
        assert session.observation_receipt(note, tab="lista")
    session.ledger.refresh_coverage()
    assert [candidate.key for candidate in session.ledger.ranked()] == [BASE + path for path in paths]
    assert session.finish("done")["outcome"] == "complete"


def test_listing_and_unidentified_page_require_explicit_observed_key():
    session = DeliverySession(contract().model_dump())
    note = item("/a", "Alpha", "R$ 100,00")
    del note["chave"]
    for url, evidence in [("/lista", "⟦→/a⟧ Alpha R$ 100,00 no Pix ⟦/→⟧"),
                          ("/unknown", "Alpha R$ 100,00 no Pix")]:
        rid = session.read({"url": BASE + url, "evidence_links": True, "evidence_title": "Alpha",
                            "evidence_text": evidence}, tab="A", step=1)
        with pytest.raises(ValueError, match="exige chave"):
            session.observe({**note, "reading_id": rid}, tab="A")
        if url == "/lista":
            with pytest.raises(ValueError, match="link lido do candidato"):
                session.observe({**note, "reading_id": rid, "chave": url}, tab="A")


def test_amazon_detail_without_reader_flag_reuses_observed_offer_and_keeps_pix_gap():
    session = DeliverySession(contract(criterio={"preco_tipo": "pix"}).model_dump())
    base = "https://www.amazon.com.br"
    path = "/SSD-Sandisk/dp/B0CN3N3591"
    url = base + path + "?smid=STORE"
    linked = base + path + "/ref=sr_1_6?smid=STORE"
    name = "SSD SanDisk Plus 1 TB"
    session.read({"url": base + "/s?k=ssd", "evidence_links": True,
                  "evidence_text": f"⟦→{linked}⟧ {name} R$ 949,90 no Pix ⟦/→⟧"}, tab="A", step=1)
    rid = session.read({"url": url, "evidence_links": True, "evidence_truncated": True,
                        "evidence_catalog": {"certain": True, "text": ""},
                        "evidence_text": f"R$94990\n5% off à vista no Pix\nAdicionar ao carrinho\n{name}"},
                       tab="B", step=2)
    note = {**item(linked, name, "R$ 949,90"), "reading_id": rid}
    with pytest.raises(ValueError, match="chave"):
        session.observe({**note, "chave": url.replace("STORE", "OTHER")}, tab="A")
    del note["chave"]
    errors = session.observe(note, tab="A")
    assert errors and session.last_progress
    assert "5% off no Pix sem mostrar o valor" in session.receipt(note, errors, tab="A")
    assert list(session.ledger.candidates) == [url]
    candidate = session.ledger.candidates[url]
    assert candidate.current("nome").source == "pagina_do_item"
    assert not session.ledger.proven(candidate, "preco")


def test_amazon_detail_route_with_only_related_purchase_control_is_not_identified():
    session = DeliverySession(contract().model_dump())
    url = "https://www.amazon.com.br/SSD-Sandisk/dp/B0CN3N3591"
    rid = session.read({"url": url, "evidence_links": True,
                        "evidence_text": "Página temporariamente indisponível ⟦→/related⟧ Adicionar ao carrinho ⟦/→⟧"},
                       tab="B", step=1)
    assert not session.ledger.identifies_item(session.history[rid])
