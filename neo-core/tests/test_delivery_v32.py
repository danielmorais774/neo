"""Regressões de conservação dos fatos e alcance de leitura, com dados sintéticos."""
import json

import pytest

from core.browser_local.driver import Aba
from core.entrega.adapter import DeliverySession
from core.entrega.evidencia import Reading, price, prove
from core.entrega.livro import Ledger
from core.entrega.redacao import coverage
from tests.browser_local.test_driver import _driver
from tests.test_delivery_pipeline import contract, item, observe


@pytest.mark.parametrize('space', ['', ' ', '\u00a0', '\n'])
def test_currency_symbol_spacing_does_not_change_bound_value(space):
    r = Reading('https://store.test/a', f'Alpha R${space}100,00 no PIX', 1, linked=True)
    assert price(prove(r, '/a', 'preco', {
        'valor': 'R$ 100,00', 'trecho': 'R$100,00 no PIX'}).value) == 100


@pytest.mark.parametrize('bad', [
    {'valor': 'R$ 90,00', 'trecho': 'R$100,00 no PIX'},
    {'valor': 'R$ 100,00', 'trecho': 'R$100,00 no PIX ou 10x de R$ 10,00'},
])
@pytest.mark.asyncio
async def test_rejected_list_update_after_tab_close_preserves_proven_page(bad):
    d = _driver([], delivery_contract=contract(tipo='coleta', quantidade=1).model_dump())
    d._abas = {'A': Aba(rotulo='A', tab_ref=42, origem='inicial', url='https://store.test/list'),
               'B': Aba(rotulo='B', tab_ref=43, origem='agente', url='https://store.test/a', aberta_por='A')}
    d._ativa = 'B'
    d.delivery.read({'url': 'https://store.test/a', 'evidence_links': True,
                     'evidence_text': 'Alpha R$ 100,00 no PIX'}, tab='B', step=1)
    assert not d.delivery.observe(item('/a', 'Alpha', 'R$ 100,00'), tab='B')
    proof = d.delivery.ledger.ranked()[0].current('preco')
    await d._acao_fechar_aba('B', 'já registrado')
    assert not d._abas['B'].viva
    d.delivery.read({'url': 'https://store.test/list', 'evidence_links': True,
                     'evidence_text': '⟦→/a⟧ Alpha R$100,00 no PIX ou 10x de R$ 10,00 ⟦/→⟧'}, tab='A', step=3)
    raw = {'chave': '/a', 'campos': {'preco': bad}}
    assert d.delivery.observe(raw, tab='A')
    result = d.delivery.finish('done')
    assert result['outcome'] == 'complete'
    assert result['items'][0]['fields']['preco'] == proof.dict()
    assert result['candidates'][0]['rejections']['preco']
    assert d.delivery.observe(raw, tab='A')
    with pytest.raises(ValueError, match='EVIDENCE_EXHAUSTED'):
        d.delivery.observe(raw, tab='A')
    state = d.delivery.state_text(live_tabs={'A'})
    parsed = json.loads(state.split('\n')[1])
    assert all(not r['tab_open'] for r in parsed['readings'] if r['tab'] == 'B')
    assert parsed['ready']


def test_valid_conflicting_list_price_still_requires_fresh_page():
    b = Ledger(contract(quantidade=1))
    observe(b, '/a', 'Alpha', 'R$ 100,00')
    r = Reading('https://store.test/list', '⟦→/a⟧ Alpha R$ 90,00 no PIX ⟦/→⟧', 3, linked=True)
    assert not b.observe(r, item('/a', 'Alpha', 'R$ 90,00'))
    assert b.candidates['https://store.test/a'].conflict() and not b.ranked()
    observe(b, '/a', 'Alpha', 'R$ 110,00', step=4)
    assert b.ranked()[0].current('preco').value == 'R$ 110,00'


def test_unknown_census_reports_verified_visits_without_claiming_catalog():
    b = Ledger(contract(quantidade=1))
    b.list_read(Reading('https://store.test/list', '⟦→/a⟧ Alpha R$ 100,00 no PIX ⟦/→⟧',
                        1, linked=True, catalog={'text': '', 'certain': False}))
    observe(b, '/a', 'Alpha', 'R$ 100,00'); b.refresh_coverage()
    result = b.result(termination='done')
    assert result['outcome'] == 'partial'
    text = coverage(result)
    assert 'censo da listagem indeterminado' in text and '1 página' in text and 'li 0' not in text
    assert not result['coverage']['catalog']


def test_changed_census_replaces_same_text_reading_and_revokes_stale_coverage():
    d = DeliverySession(contract(quantidade=1).model_dump())
    d.ledger.order_min = 2
    text = '⟦→/a⟧ Alpha R$ 100,00 no PIX ⟦/→⟧ ⟦→/b⟧ Beta R$ 200,00 no PIX ⟦/→⟧'
    snap = {'url': 'https://store.test/list', 'evidence_links': True, 'evidence_text': text, 'scroll': {'y': 0},
            'evidence_catalog': {'text': text, 'certain': True}}
    first = d.read(snap, tab='A', step=1)
    observe(d.ledger, '/a', 'Alpha', 'R$ 100,00'); d.ledger.refresh_coverage()
    assert d.ledger.coverage['catalog']
    last = d.read({**snap, 'evidence_catalog': {'text': '', 'certain': False}}, tab='A', step=3)
    assert first != last
    assert not d.ledger.coverage['catalog'] and not d.ledger.coverage['scope_known']
