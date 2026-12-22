"""Régua: fatos observados, limites de tempo e prefixo contrafactual."""
import importlib.util
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('regua', ROOT / 'scripts/regua_ranqueada.py')
regua = importlib.util.module_from_spec(spec)
spec.loader.exec_module(regua)


def event(number, gain=False, **kwargs):
    return {'round':number, 'ledger_gain':gain, 'executed':False, 'refused':False, **kwargs}


def test_distinguishes_choice_action_refusal_and_midnight_without_inventing_latency():
    data = regua.read_trace('''## Passo 1/25 · 23:59:59.000
- escolheu: `navigate` {"url":"https://private.example/path?b=2&a=1"}
- ▶ `navigate` {} → ok · 500ms
## Passo 2/25 · 00:00:02.000
- escolheu: `note` {"texto":"private text"}
- ❌ **recusado antes de tocar na página**: erro
## Passo 3/25 · 00:00:03.000
- escolheu: `navigate` {"url":"https://private.example/path?a=1&b=2"}
## Fim · 00:00:04.000
- estado: **stopped**
- passos: 2
- duração: 5.0s
''')
    result = regua.measure(data)
    assert (result['decisions'],result['executed_actions'],result['refusals_before_action']) == (3,1,1)
    assert data['events'][1]['elapsed_s'] == 3
    assert result['chosen_navigation_revisits'] == 1 and result['navigation_revisits'] == 0
    assert result['request_to_visible_s'] is None and result['first_guard_intervention'] is None
    exported = json.dumps(data)
    assert 'private' not in exported and 'example' not in exported


def test_replay_stops_at_first_guard_and_does_not_predict_remainder():
    data = {'events':[event(i) for i in range(1,12)]}
    result = regua.measure(data, no_gain_max=6)
    assert result['first_guard_intervention'] == {'round':6,'reason':'sem_avanco'}
    assert result['counterfactual_after_intervention'] == 'unknown'


def test_long_valid_traversal_exposes_unsafe_initial_threshold():
    data = {'events':[event(1,True)] + [event(i) for i in range(2,10)] + [event(10,True)]}
    assert regua.measure(data,no_gain_max=6)['first_guard_intervention']['round'] == 7
    assert regua.measure(data,no_gain_max=9)['first_guard_intervention'] is None
    assert regua.measure(data,no_gain_max=0)['first_guard_intervention'] is None


def test_unknown_gain_cannot_support_a_stop_or_navigation_refusal():
    data = {'events':[event(i,None,destination='url-1') for i in range(1,12)]}
    assert regua.measure(data)['first_guard_intervention'] is None
    assert regua.measure(data)['rounds_with_unknown_ledger_gain'] == 11


def test_return_to_list_after_gain_is_allowed_then_third_visit_without_gain_is_refused():
    data = {'events':[event(1,destination='list',executed=True,ok=True), event(2,True,destination='item',executed=True,ok=True),
                      event(3,destination='list',executed=True,ok=True),event(4,destination='list')]}
    assert regua.measure(data)['first_guard_intervention'] == {'round':4,'reason':'revisita_sem_avanco'}


def test_ready_contract_has_its_own_reason():
    result=regua.measure({'events':[event(1,True,contract_ready=True)]})
    assert result['first_guard_intervention'] == {'round':1,'reason':'contrato_cumprido'}


def test_e2e_includes_failures_and_unknowns_and_separates_cache():
    runs=[{'scene':'S1','cache':'cold','outcome':'complete','request_to_visible_s':20,'ranking_correct':True},
          {'scene':'S1','cache':'cold','outcome':'failed','request_to_visible_s':60,'ranking_correct':False},
          {'scene':'S1','cache':'cold','outcome':'partial','execution_s':5},
          {'scene':'S1','cache':'warm','outcome':'complete','request_to_visible_s':10}]
    cold,warm=regua.summarize_e2e(runs)
    assert cold['sample_size'] == 3 and cold['failed'] == 1 and cold['partial'] == 1
    assert cold['request_to_visible_s'] == {'known':2,'unknown':1,'p50':40,'p90':60}
    assert cold['ranking'] == {'correct':1,'incorrect':1,'unknown':1}
    assert warm['request_to_visible_s']['p50'] == 10


def test_successful_repeated_note_does_not_count_same_field_again():
    note='- escolheu: `note` {"item":{"chave":"https://shop.test/a","campos":{"nome":{"valor":"Alpha"}}}}\n- ▶ `note` {} → ok · 20ms — Item conferido na fonte exigida pelo contrato\n'
    data=regua.read_trace('## Passo 1/25 · 01:00:00.000\n'+note+'## Passo 2/25 · 01:00:01.000\n'+note)
    assert regua.measure(data)['accepted_field_gains_lower_bound'] == 1
    assert regua.measure(data)['first_confirmed_item']['exact_s'] is None


@pytest.mark.parametrize('case,rounds,actions,refusals,duration',[
    ('cd34a86c',38,32,6,175.4),('b18c1e05',23,22,0,121.1),
    ('813e78d2',56,54,2,284.0),('c7ead0e9',89,66,21,443.4),('c98eb40a',24,18,6,161.1),
])
def test_historical_counts_against_manually_reviewed_diaries(case,rounds,actions,refusals,duration):
    data=json.loads((ROOT / f'tests/replay/ranked/{case}.replay.json').read_text())
    result=regua.measure(data)
    assert (result['decisions'], result['executed_actions'], result['refusals_before_action']) == (rounds,actions,refusals)
    assert result['duration_s'] == duration
    assert result['request_to_visible_s'] is None
    assert all(e['ledger_gain'] is None for e in data['events'])


def test_oracle_covers_reviews_and_routes_without_importing_validator():
    spec=importlib.util.spec_from_file_location('ranked_fixture',ROOT/'scripts/ranked_fixture.py')
    fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
    expected=json.loads((ROOT/'tests/replay/ranked/expected.json').read_text())
    from urllib.parse import urlsplit
    reviews=set()
    for row in expected['dom']+expected['items']:
        path=urlsplit(row['path'])
        assert fixture.scene(path.path,path.query) is not None, row['id']
        reviews.update(row['review'])
    for row in expected['contracts']: reviews.update(row['review'])
    assert reviews == {'R1','R2','R3','R4','R5','R6'}
    assert 'não comprar SSD SATA' in expected['contracts'][1]['expected']


def test_trace_attributes_ranked_gain_to_the_completed_round():
    data = regua.read_trace("""## Passo 1/25 · 01:00:00.000
- escolheu: `extract` {}
## Passo 1/25 · 01:00:01.000
**01:00:01.050 · ganho do livro na rodada 1**
não
- escolheu: `note` {}
**01:00:01.940 · ganho do livro na rodada 2**
sim
""")
    assert [event["ledger_gain"] for event in data["events"]] == [False, True]
