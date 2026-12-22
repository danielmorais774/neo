"""Contraexemplos reais com valores e páginas sintéticos; nunca usa diário privado."""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from core.entrega.adapter import DeliverySession
from core.entrega.evidencia import Reading, prove
from core.entrega.livro import Ledger
from core.entrega.redacao import check_draft, fallback, render_draft
from tests.test_delivery_pipeline import contract, item, observe
from tests.test_delivery_adapters import CONTRACT, SNAP, ITEM
from tests.browser_local.test_driver import _driver, _snapshot
from tests.test_cognitive_tool_loop import _svc, _ScriptedProvider, _Resp, _FakeExecutor
from shared import ToolCall
from shared.types import Message, MessageRole
from core.cognitive import cognitive_tools_for
from uuid import uuid4


def test_visual_previous_price_cannot_be_proven_even_without_word_de():
    r = Reading('https://store.test/a', 'Alpha ⟦anterior⟧ R$ 150,00 ⟦/anterior⟧ R$ 100,00 no PIX', 1, linked=True)
    with pytest.raises(ValueError):
        prove(r, '/a', 'preco', {'valor':'R$ 150,00', 'trecho':'R$ 150,00 no PIX'})
    assert prove(r, '/a', 'preco', {'valor':'R$ 100,00', 'trecho':'R$ 100,00 no PIX'}).value == 'R$ 100,00'


@pytest.mark.parametrize("excerpt", ["R$ 999,99 à vista no PIX", "R$ 999,99à vista no PIX"])
def test_rendered_shadow_digits_ignore_invisible_formatting_characters(excerpt):
    r = Reading("https://store.test/a", "R$ \u200b999\u200b,99\u200b\u200bà vista no PIX", 1, linked=True)
    assert prove(r, "/a", "preco", {"valor": "R$ 999,99", "trecho": excerpt}, price_type="pix").value == "R$ 999,99"


def test_inline_discount_badge_can_accompany_a_labeled_final_pix_price():
    text = "R$ 999,99 -15% à vista no PIX"
    r = Reading("https://store.test/a", text, 1, linked=True)
    assert prove(r, "/a", "preco", {"valor": "R$ 999,99", "trecho": text}, price_type="pix").value == "R$ 999,99"


def test_reading_id_survives_other_region_but_not_navigation_or_updated_region():
    d = DeliverySession(CONTRACT)
    rid = d.read({**SNAP, 'evidence_region':'document'}, tab='B', step=1)
    assert not d.observe({**ITEM, 'reading_id':rid}, tab='A')  # id carimba B sem depender da ativa
    d.read({**SNAP, 'evidence_text':'short', 'evidence_region':'snapshot'}, tab='B', step=2)
    assert not d.observe({**ITEM, 'reading_id':rid}, tab='B')
    d.read({**SNAP, 'evidence_text':'Beta', 'evidence_region':'document'}, tab='B', step=3)
    with pytest.raises(ValueError, match='leitura desconhecida'):
        d.observe({**ITEM, 'reading_id':rid}, tab='B')
    new = d.read(SNAP, tab='B', step=4)
    d.read({**SNAP,'url':'https://example.test/other'}, tab='B', step=5)
    with pytest.raises(ValueError): d.observe({**ITEM,'reading_id':new},tab='B')


@pytest.mark.asyncio
async def test_nested_tab_alias_never_uses_active_page():
    d = _driver([], delivery_contract=CONTRACT)
    d.delivery.read({'url':'https://example.test/wrong','evidence_links':True,'evidence_text':'Other'},tab='A',step=1)
    d.delivery.read(SNAP,tab='B',step=1)
    await d._executar('note', {'texto':'Alpha','item':{**ITEM,'aba':'B'}})
    assert d.delivery.finish('done')['items'][0]['fields']['nome']['tab']=='B'
    with pytest.raises(ValueError, match='aba desconhecida'):
        await d._executar('note', {'texto':'Alpha','item':{**ITEM,'aba':'missing'}})


def test_repeated_bad_field_is_blocked_but_proven_correction_can_recover():
    d=DeliverySession(contract(quantidade=1).model_dump())
    d.read({'url':'https://store.test/a','evidence_links':True,'evidence_text':'Alpha R$ 100,00 no PIX'},tab='B',step=1)
    wrong=item('/a','Alpha','R$ 90,00')
    assert d.observe(wrong,tab='B') and d.observe(wrong,tab='B')
    with pytest.raises(ValueError,match='EVIDENCE_EXHAUSTED'): d.observe(wrong,tab='B')
    assert not d.observe(item('/a','Alpha','R$ 100,00'),tab='B')


def test_unused_optional_schema_field_does_not_reject_requested_proven_fields():
    d=DeliverySession(CONTRACT);d.read(SNAP,tab='B',step=1)
    raw={**ITEM,'campos':{**ITEM['campos'],'valor':{'valor':SNAP['url'],'trecho':SNAP['url']}}}
    assert not d.observe(raw,tab='B')
    assert d.finish('done')['outcome']=='complete'
    assert 'contrato cumprido' in d.observation_receipt(raw,tab='B')
    state=d.state_text()
    assert '"ready": true' in state and '"confirmed_items": 1' in state and '"coverage"' not in state


def test_missing_thumbnail_keeps_verified_price_but_outcome_partial():
    b=Ledger(contract(quantidade=1,campos=['nome','preco','link','imagem']))
    observe(b,'/a','Alpha','R$ 100,00')
    r=b.result(termination='done')
    assert len(r['items'])==1 and r['outcome']=='partial'
    assert 'R$ 100,00' in fallback(r)[1] and 'Não conferido' in fallback(r)[1]


def test_missing_price_keeps_other_bound_fields_without_ranking():
    d=DeliverySession({'tipo':'coleta','quantidade':1,'campos':['nome','preco','link']})
    d.read(SNAP,tab='B',step=1); assert not d.observe(ITEM,tab='B')
    r=d.finish('failed')
    assert not r['items'] and r['partial_items'][0]['fields']['nome']['value']=='Alpha'
    assert 'Alpha' in fallback(r)[1] and 'sem posição' in fallback(r)[1]


def test_complete_ranking_does_not_append_checked_but_unselected_items_as_partial():
    b=Ledger(contract(quantidade=1),order_min=2)
    b.list_read(Reading('https://store.test/list','⟦→/a⟧ Alpha R$ 100,00 no PIX ⟦/→⟧ ⟦→/b⟧ Beta R$ 200,00 no PIX ⟦/→⟧',1,linked=True,from_start=True))
    observe(b,'/a','Alpha','R$ 100,00');observe(b,'/b','Beta','R$ 200,00');b.refresh_coverage()
    result=b.result(termination='done')
    assert result['outcome']=='complete' and len(result['items'])==1 and not result['partial_items']


def test_money_and_item_references_are_not_counts():
    b=Ledger(contract(quantidade=3)); observe(b,'/a','Alpha','R$ 100,00'); r=b.result(termination='failed')
    for token in ['total','1','dif 1 1']:
        assert check_draft('Faltam {{'+token+'}} itens. {{lacunas}}',r)
    assert '2 itens' in render_draft('Faltam {{quantidade_faltante}} itens. {{lacunas}}',r)


def test_failure_cause_survives_terminal_projection():
    d=DeliverySession(CONTRACT); d.failure={'code':'round_limit','actions':24,'rounds':88}
    report=fallback(d.finish('failed'))[1]
    assert 'limite de rodadas' in report and 'encontrou um problema' not in report


def test_catalog_scope_excludes_advertising_and_sidebar_links():
    text=('⟦→/ad⟧ Patrocinado R$ 900,00 no PIX ⟦/→⟧ '
          '⟦→/a⟧ Alpha R$ 100,00 no PIX ⟦/→⟧ ⟦→/b⟧ Beta R$ 200,00 no PIX ⟦/→⟧')
    b=Ledger(contract(quantidade=1),order_min=2)
    r=Reading('https://store.test/list',text+' ⟦→/sidebar⟧ Tinta R$ 1,00 no PIX ⟦/→⟧',1,
              linked=True,from_start=True,catalog={'text':text,'certain':True})
    b.list_read(r)
    assert b.coverage['read']==2 and b.coverage['ordered']
    assert not any(c.key.endswith(('/ad','/sidebar')) for c in b.candidates.values())
    b.list_read(Reading(r.url,r.text,2,linked=True,from_start=True,catalog={'text':text,'certain':False}))
    assert not b.coverage['ordered']


@pytest.mark.asyncio
async def test_old_reader_never_confirms_prices_without_visual_price_semantics():
    d=_driver([],snapshot=_snapshot(evidence_links=True,evidence_version=1),delivery_contract=contract().model_dump())
    r=await d.run('Leia preços')
    assert r.failure['code']=='reader_incompatible' and not r.delivery_result['items']
    assert 'Reinicie' in fallback(r.delivery_result)[1]


@pytest.mark.asyncio
async def test_queued_delivery_stops_polling_before_any_model_status_can_stream():
    provider=_ScriptedProvider([_Resp(tool_calls=[ToolCall(id='1',name='browser_local_task',arguments={})]),
                                _Resp(content='parou no passo inicial')])
    executor=_FakeExecutor({'ok':True,'job_id':'job','status':'queued','delivery_phrase':'Consulta em andamento'})
    queue=asyncio.Queue()
    out=await _svc()._run_cognitive_tool_loop(provider=provider,messages=[Message(role=MessageRole.USER,content='consulte')],
        req_model=None,model_name='m',provider_name='p',tools=cognitive_tools_for(uuid4()),tool_executor=executor,slog=None,trace=None,progress=queue)
    assert out=='Consulta em andamento' and len(provider.tool_flags)==1
    assert all('parou' not in str(queue.get_nowait()) for _ in range(queue.qsize()))


@pytest.mark.asyncio
async def test_persistent_protocol_error_never_touches_page_or_repeats_effect():
    d=_driver([],delivery_contract=CONTRACT)
    provider=d.llm.provider
    provider.complete=AsyncMock(return_value=_Resp(content='{"action":"click","args":{"ref":2}'))
    result=await d.run('Leia Alpha')
    assert provider.complete.await_count==d.delivery.config.protocolo_max_tentativas
    assert result.failure['code']=='protocol_error'
    assert not any(s.action=='click' and s.ok for s in result.steps)


@pytest.mark.asyncio
async def test_valid_protocol_reemission_uses_same_page_and_book():
    d=_driver([],snapshot=_snapshot(**SNAP),delivery_contract=CONTRACT)
    d.llm.provider.complete=AsyncMock(side_effect=[_Resp(content='{"action":"note","args":{'),
        _Resp(content=json.dumps({'action':'note','args':{'texto':'Alpha','item':ITEM}})),
        _Resp(content=json.dumps({'action':'done','args':{'answer':'fim'}}))])
    result=await d.run('Leia Alpha')
    assert result.delivery_result['outcome']=='complete'
    assert d.llm.provider.complete.await_count==3
