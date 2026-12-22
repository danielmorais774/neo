"""Percurso de uma lista ranqueada com painel de pagamento por produto."""
import pytest

from tests.browser_local.test_driver import _driver, _snapshot
from tests.test_delivery_pipeline import BASE, contract, item


LIST_URL = BASE + "/search"
ALPHA_URL = BASE + "/item/alpha"
BETA_URL = BASE + "/item/beta"
ALPHA_NAME = "SSD Alpha NVMe 1 TB"
BETA_NAME = "SSD Beta NVMe 1 TB"
PANEL = "Ver opções de pagamento"
ALPHA_IMAGE = BASE + "/image/alpha.png"
BETA_IMAGE = BASE + "/image/beta.png"
DISCOUNT = "5% off à vista no Pix"
PIX_HELP = "Escolha Pix para pagar à vista de forma rápida e segura."


class MissingListRecovery(AssertionError):
    """A busca preservou o primeiro item e parou sem visitar o segundo."""


def _action(action, **args):
    return {"action": action, "args": args}


def _item_snapshot(url, title, text, image, elements=()):
    return _snapshot(url=url, title=title, text=text, elements=list(elements),
                     evidence_text=text, evidence_links=True, evidence_title=title,
                     evidence_item_page=True, evidence_images=[{"url": image, "owner": url}])


async def _run_search(*, panel_text, next_candidate=True, stop_on_panel=False):
    alpha_card = f"⟦→{ALPHA_URL}⟧ {ALPHA_NAME} R$ 100,00 ⟦/→⟧"
    beta_card = f"⟦→{BETA_URL}⟧ {BETA_NAME} R$ 120,00 ⟦/→⟧"
    cards = "\n".join([alpha_card, beta_card]) if next_candidate else alpha_card
    refs = [{"ref": 11, "tag": "a", "text": ALPHA_NAME, "href": ALPHA_URL}]
    if next_candidate:
        refs.append({"ref": 12, "tag": "a", "text": BETA_NAME, "href": BETA_URL})
    search = _snapshot(url=LIST_URL, elements=refs, text=cards, evidence_links=True, evidence_text=cards,
                       evidence_catalog={"text": cards, "certain": True})
    alpha_text = f"{ALPHA_NAME}\nR$ 100,00\n{DISCOUNT}"
    alpha = _item_snapshot(ALPHA_URL, ALPHA_NAME, alpha_text, ALPHA_IMAGE,
                           [{"ref": 50, "tag": "a", "text": PANEL}])
    dialog = {"ref": 60, "tag": "div", "type": "dialog", "text": PANEL, "texto": panel_text,
              "menu": True, "raiz": True, "panel": PANEL}
    close = {"ref": 61, "tag": "button", "text": "Close", "menu": True, "panel": PANEL}
    alpha_with_panel = _item_snapshot(ALPHA_URL, ALPHA_NAME, alpha_text + "\n" + panel_text,
                                      ALPHA_IMAGE, [dialog, close])
    beta = _item_snapshot(BETA_URL, BETA_NAME, f"{BETA_NAME}\nR$ 120,00 no PIX", BETA_IMAGE)
    alpha_partial = {"chave": ALPHA_URL, "campos": {
        "nome": {"valor": ALPHA_NAME, "trecho": ALPHA_NAME},
        "imagem": {"valor": ALPHA_IMAGE},
    }}
    alpha_note = _action("note", texto=ALPHA_NAME, item=alpha_partial)
    beta_note = item(BETA_URL, BETA_NAME, "R$ 120,00")
    beta_note["campos"]["imagem"] = {"valor": BETA_IMAGE}
    useful_panel = panel_text != PIX_HELP
    opening = [_action("abrir_aba", ref=11), _action("trocar_aba", aba="B"), alpha_note, _action("click", ref=50)]
    if useful_panel:
        alpha_full = item(ALPHA_URL, ALPHA_NAME, "R$ 95,00")
        alpha_full["campos"]["imagem"] = {"valor": ALPHA_IMAGE}
        opening += [_action("click", ref=61), _action("note", texto=ALPHA_NAME, item=alpha_full)]
    else:
        opening += [alpha_note, _action("click", ref=61)]
    delivery = contract(quantidade=2, onde=["store.test"], fonte="pagina_do_item",
                        criterio={"preco_tipo": "pix"}, campos=["nome", "preco", "link", "imagem"])
    driver = _driver([], delivery_contract=delivery.model_dump())
    acted = []
    tabs = {42: LIST_URL}
    panel_open = False

    async def device(action, args, _timeout):
        nonlocal panel_open
        acted.append((action, dict(args)))
        if action == "browser.claim":
            return {"tab_ref": 42}
        if action == "browser.session_tabs":
            return {"tabs": [{"tab_ref": ref, "url": url} for ref, url in tabs.items()]}
        if action == "browser.snapshot":
            url = tabs[args["tab_ref"]]
            if url == ALPHA_URL:
                if panel_open and stop_on_panel:
                    return {**alpha_with_panel, "stop": True}
                return alpha_with_panel.copy() if panel_open else alpha.copy()
            return search.copy() if url == LIST_URL else beta.copy()
        if action == "browser.open_tab":
            url = args["url"]
            assert url in {ALPHA_URL, BETA_URL}
            ref = 52 if url == ALPHA_URL else 62
            tabs[ref] = url
            return {"tab_ref": ref, "url": url}
        if action == "browser.click":
            panel_open = args["ref"] == 50
            return {"ok": True, "label": PANEL if panel_open else "Close"}
        return {"ok": True}

    async def decide(_task, _context, snapshot):
        if opening:
            return opening.pop(0)
        if useful_panel or not next_candidate:
            return _action("give_up", reason="Fim da cena")
        if snapshot["url"] == ALPHA_URL and not panel_open:
            return _action("trocar_aba", aba="A")
        if snapshot["url"] == LIST_URL:
            if 62 not in tabs:
                return _action("abrir_aba", ref=12)
            return _action("trocar_aba", aba="C")
        if snapshot["url"] == BETA_URL and not driver.delivery.ledger.candidates[BETA_URL].current("preco"):
            return _action("note", texto=BETA_NAME, item=beta_note)
        return _action("give_up", reason="Terminei a leitura das rotas")

    driver._act = device
    driver._decide = decide
    result = await driver.run("Confira os menores preços Pix de SSD NVMe de 1 TB na página de cada item.")
    return result, driver.delivery.ledger, acted


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, raises=MissingListRecovery,
                   reason="fai_20261129_uf8u: o freio não retoma a lista com candidato inédito")
async def test_payment_panel_without_explicit_pix_does_not_end_search():
    result, book, acted = await _run_search(panel_text=PIX_HELP)
    alpha = book.candidates[ALPHA_URL]
    assert alpha.current("nome").value == ALPHA_NAME
    assert alpha.current("link").value == ALPHA_URL
    assert alpha.current("imagem").value == ALPHA_IMAGE
    assert alpha.current("preco") is None and alpha.errors.get("pix") and not alpha.discarded
    opened = [args["url"] for action, args in acted if action == "browser.open_tab"]
    if opened == [ALPHA_URL] and result.failure["code"] == "sem_avanco":
        raise MissingListRecovery([(step.action, step.ok, step.detail) for step in result.steps])
    assert opened == [ALPHA_URL, BETA_URL]
    assert book.candidates[BETA_URL].current("preco").value == "R$ 120,00"
    assert result.delivery_result["outcome"] == "partial"


@pytest.mark.asyncio
async def test_panel_with_owned_pix_price_is_protected_and_supplies_proof():
    result, book, acted = await _run_search(panel_text="R$ 95,00 no PIX", next_candidate=False)
    assert 61 not in [args["ref"] for action, args in acted if action == "browser.click"]
    assert any("não feche o painel" in step.detail for step in result.steps)
    assert book.candidates[ALPHA_URL].current("preco").value == "R$ 95,00"


@pytest.mark.asyncio
async def test_stalled_panel_without_another_route_stops():
    result, book, acted = await _run_search(panel_text=PIX_HELP, next_candidate=False)
    assert [args["url"] for action, args in acted if action == "browser.open_tab"] == [ALPHA_URL]
    assert any("não feche o painel" in step.detail for step in result.steps)
    assert result.failure["code"] == "sem_avanco"
    assert book.candidates[ALPHA_URL].current("preco") is None


@pytest.mark.asyncio
async def test_stop_while_checking_panel_prevents_opening_next_candidate():
    result, _, acted = await _run_search(panel_text=PIX_HELP, stop_on_panel=True)
    assert result.status == "stopped"
    assert [args["url"] for action, args in acted if action == "browser.open_tab"] == [ALPHA_URL]
