"""O contrato atravessa tool, loop, desfecho e redator sem virar prosa livre."""
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from core.entrega.adapter import DeliverySession
from core.entrega.server import ServerDelivery
from core.entrega.terminal import attach_terminal
from core.jobs.camadas import camadas_da_entrega, montar_delivery
from scripts.replay_entrega import replay, verify
from tests.browser_local.test_driver import _driver, _snapshot
from tests.test_browser_assentar import carregar
from tests.test_camadas_da_entrega import _disp, _job_do_mix


CONTRACT = {"tipo": "coleta", "quantidade": 1, "campos": ["nome"]}
SNAP = {"url": "https://example.test/a", "evidence_links": True, "evidence_text": "Alpha"}
ITEM = {"chave": "https://example.test/a", "campos": {"nome": {"valor": "Alpha", "trecho": "Alpha"}}}


@pytest.mark.asyncio
async def test_local_done_refuses_then_accepts_only_after_bound_observation():
    d = _driver([{"action": "done", "args": {"answer": "Pronto"}},
                 {"action": "note", "args": {"texto": "Alpha", "item": ITEM}},
                 {"action": "done", "args": {"answer": "Pronto"}}],
                snapshot=_snapshot(**SNAP), delivery_contract=CONTRACT)
    result = await d.run("Leia o nome Alpha")
    assert result.status == "completed"
    assert result.delivery_result["outcome"] == "complete"
    assert any(s.action == "done" and not s.ok for s in result.steps)
    assert result.delivery_result["items"][0]["fields"]["nome"]["tab"] == "A"


@pytest.mark.asyncio
async def test_local_give_up_does_not_claim_completed_delivery():
    d = _driver([{"action": "give_up", "args": {"reason": "não deu"}}], delivery_contract=CONTRACT)
    result = await d.run("Leia o nome")
    assert result.delivery_result["outcome"] == "partial"


@pytest.mark.asyncio
async def test_parallel_child_stamps_real_tab_and_shares_book():
    from core.browser_local.driver import Aba
    d = _driver([], delivery_contract=CONTRACT)
    child = d._novo_filho(Aba(rotulo="C", tab_ref=42, url=SNAP["url"], origem="inicial"), 3)
    child.delivery.read(SNAP, tab="C", step=1)
    await child._executar("note", {"texto": "Alpha [aba B]", "item": ITEM, "aba": "B"})
    result = d.delivery.finish("done")
    assert result["items"][0]["fields"]["nome"]["tab"] == "C"


@pytest.mark.asyncio
async def test_ler_abas_uses_linked_snapshot_from_same_tab_when_extract_is_old():
    from core.browser_local.driver import Aba
    d = _driver([], delivery_contract=CONTRACT)
    d._abas = {"B": Aba(rotulo="B", tab_ref=52, url=SNAP["url"], origem="auxiliar")}
    calls = []
    async def call(action, args=None):
        calls.append((action, args))
        if action == "browser.extract":
            return {"text": "Alpha", "url": SNAP["url"]}
        if action == "browser.snapshot":
            assert args["tab_ref"] == 52
            return dict(SNAP)
        return {"ok": True}
    d._call = call
    await d._acao_ler_abas(["B"], None)
    assert not d.delivery.observe(ITEM, tab="B")
    result = d.delivery.finish("done")
    assert result["outcome"] == "complete"
    assert result["items"][0]["fields"]["nome"]["tab"] == "B"


@pytest.mark.asyncio
async def test_effect_click_cannot_be_repeated_and_old_confirmation_is_refused():
    d = _driver([], delivery_contract={"tipo": "acao"}, operation_id="authorization")
    snap = _snapshot(elements=[{"ref": 2, "tag": "button", "text": "Enviar"}],
                     effect_region={"form_present": True, "fields": ["Nome: Teste"], "text": "Obrigado pela visita"})
    # O modelo não precisa etiquetar o clique: o código reconhece o envio.
    await d._perform("click", {"ref": 2}, snap)
    with pytest.raises(ValueError, match="já foi mandado"):
        await d._perform("click", {"ref": 2}, snap)
    assert "recusada" in await d._executar("note", {"texto": "fim", "confirmacao": "Obrigado pela visita"}, snap)
    new = {**snap, "effect_region": {"text": "Enviado com sucesso", "form_present": False}}
    assert "registrada" in await d._executar("note", {"texto": "fim", "confirmacao": "Enviado com sucesso"}, new)
    assert d.delivery.finish("done")["outcome"] == "complete"


def test_server_structured_output_binds_to_captured_reading_and_judge_only_downgrades():
    delivery = ServerDelivery(CONTRACT)
    delivery.session.read(SNAP, tab="server", step=1)
    delivery.readings[1] = delivery.session.readings["server"]
    history = NS(final_result=lambda: json.dumps({"observacoes": [{"passo": 1, **ITEM}], "resumo": "qualquer narrativa"}))
    assert delivery.check(history, step=2) == []
    assert delivery.finish("done", judge=True)["outcome"] == "complete"
    assert delivery.finish("done", judge=False)["outcome"] == "partial"
    # Freio do próprio laço (prazo) com o livro cumprido não rebaixa (cd34a86c);
    # parada pedida por alguém continua rebaixando.
    assert delivery.finish("timeout", judge=True)["outcome"] == "complete"
    assert delivery.finish("stopped", judge=True)["outcome"] == "partial"


def test_server_never_accepts_model_invented_step():
    delivery = ServerDelivery(CONTRACT)
    history = NS(final_result=lambda: json.dumps({"observacoes": [{"passo": 99, **ITEM}], "resumo": "Sucesso"}))
    assert delivery.check(history, step=2)
    assert delivery.finish("done")["outcome"] == "partial"


@pytest.mark.asyncio
@pytest.mark.parametrize("transport_error", [False, True])
async def test_server_consumes_submit_once_even_when_transport_result_is_uncertain(transport_error):
    delivery = ServerDelivery({"tipo": "acao"}, operation_id="authorization")
    delivery.step = 3
    node = NS(node_name="BUTTON", node_value="", attributes={}, children_nodes=[],
              parent_node=NS(node_name="FORM", parent_node=None))
    calls = []
    async def element(index):
        return node
    async def sample(browser):
        return {"effect_region": {"text": "Enviar", "fields": ["Nome: Teste"], "form_present": True}}
    delivery.sample = sample
    async def click(**kwargs):
        calls.append(kwargs)
        if transport_error:
            raise TimeoutError("resultado incerto")
        return NS(error=None)
    guarded = delivery.guard_effect("click", click, NS)
    args = {"params": NS(index=5), "browser_session": NS(get_element_by_index=element)}
    if transport_error:
        with pytest.raises(TimeoutError):
            await guarded(**args)
    else:
        await guarded(**args)
    assert "já foi tentado" in (await guarded(**args)).error
    assert len(calls) == 1
    assert bool(delivery.clicks) is not transport_error
    assert delivery.regions[3]["fields"] == ["Nome: Teste"]


def test_server_toggle_is_not_a_submit_and_label_comes_from_dom():
    assert not ServerDelivery.is_submit(NS(node_name="INPUT", attributes={"type": "checkbox", "value": "Confirmar"}))
    assert ServerDelivery.is_submit(NS(node_name="BUTTON", attributes={}, node_value="", children_nodes=[NS(node_value="Enviar", children_nodes=[])]))


@pytest.mark.parametrize("tab,expected", [("original", "complete"), ("outra", "partial")])
def test_server_effect_uses_real_command_step_and_same_tab(tab, expected):
    d = ServerDelivery({"tipo": "acao"}, operation_id="authorization")
    d.clicks = {2}
    d.regions = {2: {"text": "Enviar", "form_present": True, "fields": ["Nome: Teste"], "tab": "original"},
                 3: {"text": "Enviado com sucesso", "tab": tab}}
    history = NS(final_result=lambda: json.dumps({"observacoes": [], "resumo": "", "efeito_passo": 3, "confirmacao": "Enviado com sucesso"}))
    d.check(history, step=4)
    assert d.finish("done")["outcome"] == expected


@pytest.mark.asyncio
async def test_local_does_not_repeat_final_command_after_uncertain_transport():
    d = _driver([], delivery_contract={"tipo": "acao"}, operation_id="authorization")
    snap = _snapshot(elements=[{"ref": 2, "tag": "button", "text": "Enviar"}])
    calls = []
    async def uncertain(*args):
        calls.append(args)
        raise TimeoutError("o comando pode ter chegado")
    d._agir_no_device = uncertain
    with pytest.raises(TimeoutError):
        await d._perform("click", {"ref": 2}, snap)
    with pytest.raises(ValueError, match="já foi mandado"):
        await d._perform("click", {"ref": 2}, snap)
    assert len(calls) == 1


def test_image_attribute_and_owner_are_available_without_treating_text_as_image():
    d = DeliverySession({"tipo": "coleta", "campos": ["nome", "imagem"]})
    image = {"url": "https://example.test/image.png", "owner": SNAP["url"], "label": "og:image"}
    d.read({**SNAP, "evidence_images": [image]}, tab="A", step=1)
    assert image["url"] in d.state_text() and '"owner"' in d.state_text()
    assert not d.observe({**ITEM, "campos": {**ITEM["campos"], "imagem": {"valor": image["url"]}}}, tab="A")
    assert d.finish("done")["outcome"] == "complete"
    from core.entrega.redacao import receipt
    text = receipt(d.finish("done"))
    assert "1 item conferido" in text and "li 0" not in text


@pytest.mark.parametrize("status", ["failed", "timeout", "stopped", "waiting"])
def test_early_runner_exits_also_have_delivery_outcome(status):
    terminal = attach_terminal({"status": status, "result_summary": "sem conexão"}, {"delivery_contract": CONTRACT})
    assert terminal["status"] == status
    assert terminal["extra_metadata"]["delivery_result"]["outcome"] == "partial"
    assert "Não consegui concluir" in terminal["result_summary"]


def result_for_dispatch():
    d = DeliverySession(CONTRACT)
    d.read(SNAP, tab="A", step=1)
    d.observe(ITEM, tab="A")
    terminal = attach_terminal({"status": "completed"}, {"delivery_contract": CONTRACT}, result=d.finish("done"))
    return _job_do_mix(extra_metadata=terminal["extra_metadata"], spec_json={"delivery_contract": CONTRACT})


@pytest.mark.asyncio
async def test_redactor_gets_facts_and_rewrites_bad_value_once_then_uses_code_fallback():
    disp, _, _, provider = _disp("{{1.nome}} por R$ 1,00", "Enviei R$ 999,00")
    job = result_for_dispatch()
    text = await disp._compose(job)
    assert "R$" not in text and "conferida" in text
    assert len(provider.prompts) == 2 and "Alpha" in provider.prompts[0]
    assert "fallback em código" in job.extra_metadata["entrega"]["conferencia"]["checks"]


@pytest.mark.asyncio
async def test_redactor_whole_item_reference_resolves_and_delivery_v2_keeps_evidence():
    disp, _, _, _ = _disp("Encontrei {{1}}.")
    job = result_for_dispatch()
    text = await disp._compose(job)
    assert text == "Encontrei Alpha."
    delivery = disp._delivery(job, text)
    assert delivery["v"] == 2
    assert delivery["backstage"]["conferencia"]["result"]["items"][0]["fields"]["nome"]["excerpt"] == "Alpha"


def test_public_replay_runs_against_checked_golden():
    fixture = json.loads((Path(__file__).parent / "fixtures/delivery/ranking.json").read_text())
    result = replay(fixture)
    verify(result, fixture["expected"])
    assert len(result["items"]) == 3
    assert result["items"][0]["fields"]["preco"]["value"] == "R$ 1.054,24"


def test_legacy_replay_respects_explicit_labeled_scope_instead_of_ads(tmp_path):
    from scripts.replay_entrega import replay_legacy
    path = tmp_path / "trace.md"
    path.write_text('''\n## Passo 1/10
- URL: `https://example.test/search`
<details><summary>página como o modelo viu</summary>
```
[1] a "Anúncio R$ 1,00 no PIX" → /ad1
[2] a "Anúncio R$ 2,00 no PIX" → /ad2
[3] a "Anúncio R$ 3,00 no PIX" → /ad3
[4] a "Alpha R$ 100,00 no PIX" → /wanted
```
''')
    result = replay_legacy(path, {"contract": {"tipo": "ranqueada", "quantidade": 3, "campos": ["nome", "preco", "link"]},
                                  "candidate_url_contains": ["/wanted"]})
    assert any("/wanted" in gap for gap in result["gaps"])
    assert not any("/ad" in c["key"] for c in result["candidates"])
    assert result["outcome"] == "partial" and not result["coverage"]["catalog"]


def test_inaccessible_candidate_stays_pending_until_page_proof_recovers():
    d = DeliverySession(CONTRACT)
    d.ledger.inaccessible(SNAP["url"], "timeout")
    assert not next(iter(d.ledger.candidates.values())).discarded
    assert any("acesso" in gap for gap in d.finish("done")["gaps"])
    d.read(SNAP, tab="A", step=1)
    assert not d.observe(ITEM, tab="A")
    assert d.finish("done")["outcome"] == "complete"


def test_headless_qualifier_before_task_verb_is_respected():
    from core.browser_local.gate import headless_requested
    assert headless_requested("no meu navegador, sem janela, veja os três itens")


def test_server_schema_has_named_fields_and_allows_previously_recorded_observations():
    from core.entrega.server import ItemObservation, DeliveryOutput
    schema = ItemObservation.model_json_schema()
    assert {"nome", "preco", "vendedor"} <= set(schema["$defs"]["ObservedFields"]["properties"])
    output = DeliveryOutput.model_validate({"observacoes": [], "resumo": "os dados já estão no livro"})
    assert output.observacoes == []


def test_server_delivery_accepts_broader_core_settings():
    delivery = ServerDelivery(CONTRACT, {"evidencia_max_tentativas": 4, "retentativas_sem_conteudo": 1})
    assert delivery.session.ledger.evidence_attempts == 4
