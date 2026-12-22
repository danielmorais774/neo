"""A busca ranqueada tem recuperação limitada antes de uma desistência prematura."""
from unittest.mock import AsyncMock

import pytest

from tests.browser_local.test_driver import _driver, _snapshot
from tests.test_delivery_pipeline import BASE, contract


DELIVERY = contract(onde=["store.test"]).model_dump()
GIVE_UP = {"action": "give_up", "args": {"reason": "não consigo abrir os produtos"}}
PAGE = BASE + "/search"
PRODUCT = BASE + "/item/a?offer=1"
LIST = f"⟦→{PRODUCT}⟧ SSD Alpha NVMe 1 TB R$ 90,00 no PIX ⟦/→⟧"
ITEM_REF = {"ref": 27, "tag": "a", "text": "SSD Alpha NVMe 1 TB", "href": PRODUCT}


def page(**over):
    return _snapshot(**{
        "url": PAGE, "ready": "complete", "elements": [ITEM_REF],
        "evidence_links": True, "evidence_text": LIST,
        "evidence_catalog": {"text": "", "certain": False},
        **over,
    })


@pytest.mark.asyncio
async def test_false_lack_of_refs_recovers_and_opens_the_observed_href():
    snap = page()
    driver = _driver([GIVE_UP, {"action": "abrir_aba", "args": {"ref": 27}}, GIVE_UP],
                     snapshot=snap, delivery_contract=DELIVERY)
    act = driver._act

    async def device(action, args, timeout):
        if action == "browser.open_tab":
            assert args["url"] == PRODUCT
            driver._acted.append((action, args))
            return {"tab_ref": 52, "url": PRODUCT}
        return await act(action, args, timeout)

    driver._act = device
    model_calls = []
    decide = driver._decide

    async def decide_with_prompt(task, context, snapshot):
        model_calls.append(snapshot["ranked_candidate_routes"])
        return await decide(task, context, snapshot)

    driver._decide = decide_with_prompt
    result = await driver.run("Confira os menores preços na página do item.")
    assert [(step.action, step.ok) for step in result.steps] == [
        ("give_up", False), ("abrir_aba", True), ("give_up", True)
    ]
    assert 'abrir_aba {"ref": 27}' in result.steps[0].detail
    assert 'abrir_aba {"ref": 27}' in model_calls[0]
    assert sum(action == "browser.open_tab" for action, _ in driver._acted) == 1
    assert not result.delivery_result["items"]


@pytest.mark.asyncio
async def test_persistent_give_up_gets_only_one_candidate_recovery():
    driver = _driver([GIVE_UP] * 4, snapshot=page(), delivery_contract=DELIVERY)
    result = await driver.run("Confira os menores preços.")
    assert [step.ok for step in result.steps] == [False, True]
    assert "candidatos que ainda precisavam de conferência" in result.summary
    assert all(name != "browser.open_tab" for name, _ in driver._acted)


@pytest.mark.asyncio
@pytest.mark.parametrize("over", [
    {"delivery_blocker": "Verificação de acesso", "ready": "loading"},
    {"url": BASE + "/login"},
    {"elements": [{"ref": 27, "tag": "a", "href": PRODUCT, "chrome": True}]},
    {"elements": [{"ref": 28, "tag": "a", "href": "https://other.test/item/a"}],
     "evidence_text": "⟦→https://other.test/item/a⟧ SSD Alpha NVMe 1 TB R$ 90,00 no Pix ⟦/→⟧"},
    {"evidence_text": "Nenhum resultado", "elements": []},
])
async def test_allows_give_up_when_no_safe_route_is_available(over):
    driver = _driver([GIVE_UP, GIVE_UP], snapshot=page(**over), delivery_contract=DELIVERY)
    result = await driver.run("Confira os menores preços.")
    assert [step.ok for step in result.steps] == [True]
    assert sum(name == "browser.snapshot" for name, _ in driver._acted) == 1


@pytest.mark.asyncio
async def test_loading_gets_one_bounded_snapshot_then_can_stop():
    driver = _driver([GIVE_UP] * 3, snapshot=page(ready="loading", elements=[], evidence_text=""),
                     delivery_contract=DELIVERY)
    result = await driver.run("Confira os menores preços.")
    snapshots = [args for name, args in driver._acted if name == "browser.snapshot"]
    assert [step.ok for step in result.steps] == [False, True]
    assert len(snapshots) == 2 and snapshots[1]["assentar_ms"] > 0


@pytest.mark.asyncio
async def test_stop_during_recovery_wins():
    before = page(ready="loading", elements=[], evidence_text="")
    driver = _driver([GIVE_UP] * 3, snapshot=before, delivery_contract=DELIVERY)
    take = driver._snapshot

    async def snapshot(params=None):
        if (params or {}).get("assentar_ms"):
            before["stop"] = True
        return await take(params)

    driver._snapshot = snapshot
    result = await driver.run("Confira os menores preços.")
    assert [step.ok for step in result.steps] == [False]
    assert result.status == "stopped"


@pytest.mark.asyncio
async def test_routes_keep_the_observed_catalog_order_and_avoid_related_links():
    second = BASE + "/item/b"
    related = BASE + "/item/c"
    catalog = LIST + f"\n⟦→{second}⟧ SSD Beta NVMe 1 TB R$ 100,00 no Pix ⟦/→⟧"
    snap = page(
        evidence_text=catalog + f"\n⟦→{related}⟧ Outro produto R$ 1,00 no Pix ⟦/→⟧",
        evidence_catalog={"text": catalog, "certain": True},
        elements=[{"ref": 29, "tag": "a", "href": related},
                  {"ref": 28, "tag": "a", "href": second}, ITEM_REF],
    )
    driver = _driver([GIVE_UP, GIVE_UP], snapshot=snap, delivery_contract=DELIVERY)
    result = await driver.run("Confira os menores preços.")
    detail = result.steps[0].detail
    assert detail.index('"ref": 27') < detail.index('"ref": 28')
    assert '"ref": 29' not in detail


@pytest.mark.asyncio
async def test_empty_snapshot_does_not_add_a_retry_for_a_free_task():
    driver = _driver([GIVE_UP] * 3, snapshot=page(ready="loading"))
    result = await driver.run("Leia a página.")
    assert [(step.action, step.ok) for step in result.steps] == [("give_up", True)]
