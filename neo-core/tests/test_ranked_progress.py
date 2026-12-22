"""Regressões F1 no livro e na entrada normal do driver."""
import pytest

from core.entrega.adapter import DeliverySession
from tests.browser_local.test_driver import _driver, _snapshot
from tests.test_delivery_pipeline import BASE, contract, item, observe, reading


LIST = "⟦→/a⟧ Alpha R$ 100,00 no PIX ⟦/→⟧\n⟦→/b⟧ Beta R$ 200,00 no PIX ⟦/→⟧"
DELIVERY = contract(quantidade=1).model_dump()
ALPHA = item("/a", "Alpha", "R$ 100,00")
SNAP = _snapshot(url=BASE + "/a", evidence_links=True, evidence_text="Alpha R$ 100,00 no PIX")


def test_coverage_can_shrink_and_return_without_buying_another_round():
    delivery = DeliverySession(DELIVERY)
    book = delivery.ledger
    book.order_min = 2
    book.list_read(reading(LIST, "/list", from_start=True))
    assert delivery.take_ranked_gains()
    observe(book, "/a", "Alpha", "R$ 100,00")
    book.refresh_coverage()
    assert delivery.take_ranked_gains()
    assert book.coverage["catalog"]

    book.list_read(reading(LIST, "/list", step=3, from_start=False))
    assert not book.coverage["catalog"]
    assert not delivery.take_ranked_gains()
    book.list_read(reading(LIST, "/list", step=4, from_start=True))
    observe(book, "/a", "Alpha", "R$ 100,00", step=5)
    book.refresh_coverage()
    assert book.coverage["catalog"]
    assert not delivery.take_ranked_gains()


@pytest.mark.asyncio
async def test_last_note_ends_ranking_without_model_done():
    driver = _driver([{"action": "note", "args": {"texto": "Alpha", "item": ALPHA}}],
                     snapshot=SNAP, delivery_contract=DELIVERY)
    driver.delivery.ledger.order_min = 2
    driver.delivery.ledger.list_read(reading(LIST, "/list", from_start=True))
    result = await driver.run("Confira o menor preço.")
    assert [(step.action, step.ok) for step in result.steps] == [("note", True), ("done", True)]
    assert result.delivery_result["outcome"] == "complete"
    assert driver._ganhos == 1


@pytest.mark.asyncio
async def test_caderno_no_longer_resets_threshold_or_buys_actions():
    decisions = [{"action": "note", "args": {"texto": f"Nota de navegação {i}"}} for i in range(12)]
    driver = _driver(decisions, snapshot=SNAP, delivery_contract=DELIVERY)
    driver.delivery.config.rodadas_sem_avanco_max = 9
    result = await driver.run("Confira o menor preço.")
    assert result.failure["code"] == "sem_avanco"
    assert result.delivery_result["outcome"] == "partial"
    assert len(result.steps) == 9
    assert driver._ganhos == 0


def test_expired_or_evicted_id_still_counts_as_a_reread():
    delivery = DeliverySession(DELIVERY)
    first, new = delivery.read(SNAP, tab="A", step=1, with_novelty=True)
    assert new
    delivery.read({**SNAP, "evidence_text": "Outra versão"}, tab="A", step=2)
    assert first not in delivery.history
    second, new = delivery.read(SNAP, tab="A", step=3, with_novelty=True)
    assert second == first and not new


@pytest.mark.asyncio
@pytest.mark.parametrize("limit, expected", [(6, "partial"), (9, "complete")])
async def test_long_valid_prefix_reaches_proof_before_guard(limit, expected):
    decisions = [{"action": "note", "args": {"texto": f"Observação {i}"}} for i in range(8)]
    decisions.append({"action": "note", "args": {"texto": "Alpha", "item": ALPHA}})
    driver = _driver(decisions, snapshot=SNAP, delivery_contract=DELIVERY)
    driver.delivery.config.rodadas_sem_avanco_max = limit
    driver.delivery.ledger.order_min = 2
    driver.delivery.ledger.list_read(reading(LIST, "/list", from_start=True))
    result = await driver.run("Confira o menor preço.")
    assert result.delivery_result["outcome"] == expected
    if expected == "complete":
        assert len(result.steps) == 10 and driver._ganhos == 1
    else:
        assert len(result.steps) == limit and result.failure["code"] == "sem_avanco"


@pytest.mark.asyncio
async def test_batch_reports_same_ids_and_still_returns_a_new_region():
    from core.browser_local.driver import Aba

    driver = _driver([], delivery_contract=DELIVERY)
    driver._abas = {"B": Aba(rotulo="B", tab_ref=52, url=SNAP["url"], origem="auxiliar")}
    evidence = {**SNAP, "evidence_region": "document", "achados": 1}

    async def call(action, args):
        if action == "browser.extract":
            return evidence
        return {"ok": True}

    driver._call = call
    assert "reading_id=" in await driver._acao_ler_abas(["B"], None)
    assert "mesma leitura de antes" in await driver._acao_ler_abas(["B"], None)
    evidence["evidence_region"] = "busca:Pix"
    assert "reading_id=" in await driver._acao_ler_abas(["B"], "Pix")


@pytest.mark.asyncio
@pytest.mark.parametrize("exhausted", [True, False], ids=["esgotamento", "tela-repetida"])
async def test_stalled_price_moves_to_read_candidate_and_keeps_pix_gap(exhausted):
    from core.browser_local.driver import Aba

    alpha_url = BASE + "/a?offer=first"
    beta_url = "https://www.amazon.com.br/Beta/dp/B0DBR3DZWG?offer=second"
    alpha = _snapshot(url=alpha_url, evidence_links=True, evidence_item_page=True,
                      evidence_text="Alpha\nR$ 100,00\n5% off à vista no Pix")
    beta = _snapshot(url=beta_url, evidence_links=True, evidence_truncated=True,
                     evidence_text="Beta\nR$ 200,00 no Pix\nAdicionar ao carrinho")
    alpha_note = item("/a", "Alpha", "R$ 100,00")
    beta_note = item("/b", "Beta", "R$ 200,00")
    del beta_note["chave"]
    stalled = ([{"action": "note", "args": {"item": alpha_note, "texto": "Alpha"}}] if exhausted
               else [{"action": "note", "args": {"texto": "Alpha sem total Pix"}}] * 2)
    driver = _driver([{"action": "note", "args": {"item": alpha_note, "texto": "Alpha"}}, *stalled,
                      {"action": "note", "args": {"item": beta_note, "texto": "Beta"}},
                      *[{"action": "note", "args": {"texto": "Sem mais candidatos"}}] * 8],
                     snapshot=alpha, delivery_contract=contract(criterio={"preco_tipo": "pix"}).model_dump())
    driver.delivery.ledger.evidence_attempts = 1
    driver.delivery.config.rodadas_sem_avanco_max = 6
    if not exhausted:
        driver._acting_steps = 3  # três ações do percurso anterior à primeira nota
    original_call = driver._call

    async def call(action, args):
        if action == "browser.session_tabs":
            return {"tabs": [{"tab_ref": 42, "url": alpha_url}, {"tab_ref": 52, "url": beta_url}]}
        if action == "browser.snapshot":
            if "B" not in driver._abas:
                driver._abas["B"] = Aba(rotulo="B", tab_ref=52, url=beta_url, origem="auxiliar")
                driver.delivery.read(beta, tab="B", step=0)
            return beta if driver._ativa == "B" else alpha
        return await original_call(action, args)

    driver._call = call
    result = await driver.run("Confira o preço Pix dos SSDs.")
    switch = len(stalled) + 1
    assert [step.action for step in result.steps[:switch]] == ["note"] * switch
    assert [(step.action, step.ok) for step in result.steps[switch:switch + 2]] == [
        ("trocar_aba", True), ("note", True),
    ], result.steps
    assert ("EVIDENCE_EXHAUSTED" in result.steps[1].detail) is exhausted
    assert [c.key for c in driver.delivery.ledger.ranked()] == [beta_url]
    assert result.delivery_result["outcome"] == "partial"
    assert "5% off" in driver.delivery.ledger.candidates[alpha_url].errors["pix"]
    assert result.failure["code"] == "sem_avanco"
