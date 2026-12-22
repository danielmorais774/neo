import json
from unittest.mock import AsyncMock
import pytest
from core.entrega.adapter import DeliverySession
from core.entrega.contrato import normalize_contract
from core.entrega.redacao import compact_result, fallback, tokens
from core.entrega.turno import FAILURE_MESSAGE
from tests.test_cognitive_tool_loop import _svc, _ScriptedProvider, _Resp, _FakeExecutor
from tests.test_delivery_adapters import result_for_dispatch
from tests.test_camadas_da_entrega import _disp
from core.cognitive import cognitive_tools_for
from uuid import uuid4
from shared import ToolCall
from shared.types import Message, MessageRole

@pytest.mark.parametrize('raw',[{'tipo':'acao','unidade':'formulário','criterio':{'campo':'envio'},'campos':['resultado do envio']},{'tipo':'acao','onde':['127.0.0.1:8765']}])
def test_action_normalization(raw):
 c,n=normalize_contract(raw,start_url='http://127.0.0.1:8765/form')
 assert c.tipo=='acao' and c.onde==['127.0.0.1'] and c.campos==[]

def test_rank_synonyms_and_required_fields():
 c,n=normalize_contract({'tipo':'ranqueada','quantidade':'3','campos':['preço à vista','miniatura da imagem','preco','desconhecido'],'criterio':{'campo':'nome','ordem':'crescente'},'onde':['https://loja.test:443/search']})
 assert c.tipo=='ranqueada' and c.campos==['preco','imagem','nome','link'] and c.onde==['loja.test'] and n

@pytest.mark.parametrize('raw',['{',[],{'tipo':'qualquer'},{'tipo':'coleta','campos':['desconhecido']}])
def test_degrades_with_warning(raw):
 c,n=normalize_contract(raw)
 assert c.tipo=='livre' and n and 'modo livre' in n[-1]

@pytest.mark.asyncio
@pytest.mark.parametrize('placeholder',['...','…','','   '])
async def test_loop_replaces_placeholder(placeholder):
 p=_ScriptedProvider([_Resp(tool_calls=[ToolCall(id='1',name='search_pks',arguments={'query':'a'})]),_Resp(content=placeholder)])
 out=await _svc()._run_cognitive_tool_loop(provider=p,messages=[Message(role=MessageRole.USER,content='consulte')],req_model=None,model_name='m',provider_name='p',tools=cognitive_tools_for(uuid4()),tool_executor=_FakeExecutor({'ok':False,'error':'falha de validação'}),slog=None,trace=None)
 assert out==FAILURE_MESSAGE

@pytest.mark.asyncio
async def test_loop_stops_reformulated_refusals():
 p=_ScriptedProvider([_Resp(tool_calls=[ToolCall(id=str(i),name='search_pks',arguments={'query':str(i)})]) for i in range(3)])
 e=_FakeExecutor({'ok':False,'error':'argumento inválido'})
 out=await _svc()._run_cognitive_tool_loop(provider=p,messages=[Message(role=MessageRole.USER,content='consulte')],req_model=None,model_name='m',provider_name='p',tools=cognitive_tools_for(uuid4()),tool_executor=e,slog=None,trace=None)
 assert out==FAILURE_MESSAGE and len(e.calls)==2

def test_blocker_reaches_user_and_survives_empty_read():
 d=DeliverySession({'tipo':'ranqueada','campos':['nome','preco','link'],'quantidade':3})
 d.read({'url':'https://loja.test','evidence_text':'Access Denied 403 CAPTCHA','evidence_links':True},tab='A',step=1)
 d.read({'url':'https://loja.test','text':''},tab='A',step=2)
 r=d.finish('failed',judge=False);_,report=fallback(r)
 assert r['outcome']=='blocked' and r['blocker'] and r['gap_details'][0]['code']=='missing_items'
 assert 'seu navegador local' in report and 'failed' not in report and 'verificador' not in report

def test_action_blocks_have_content():
 d=DeliverySession({'tipo':'acao'});d.ledger.effect={'confirmed':True,'clicked':True,'excerpt':'Enviado com sucesso','fields':['Nome: Teste'],'operation_id':'unique'}
 r=d.finish('done');_,report=fallback(r)
 assert 'Enviado com sucesso' in report and 'Nome: Teste' in report and tokens(r)['confirmacao']

@pytest.mark.asyncio
async def test_large_backstage_does_not_skip_redactor_and_checks_persist():
 j=result_for_dispatch();r=j.extra_metadata['delivery_result'];r['candidates'][0]['discard_evidence']={'excerpt':'x'*20000}
 assert len(json.dumps(compact_result(r)))<12000
 disp,_,_,provider=_disp('Encontrei {{1}}.');disp.db.update_agent_job=AsyncMock()
 assert await disp._compose(j)=='Encontrei Alpha.'
 assert len(provider.prompts)==1 and 'x'*100 not in provider.prompts[0]
 assert disp.db.update_agent_job.call_args.kwargs['extra_metadata']['entrega']['conferencia']['checks']

from tests.test_browser_operations import setup

@pytest.mark.asyncio
async def test_actual_enqueue_normalizes_instead_of_returning_pydantic_error(setup):
 db,executor=setup
 out=await executor()._browser_task({'task':'Preencher formulário de teste','start_url':'http://127.0.0.1:8765/form','delivery_contract':json.dumps({'tipo':'acao','unidade':'formulário','campos':['resultado do envio'],'criterio':{'campo':'envio'},'onde':['127.0.0.1:8765']})})
 assert out['ok'] and len(db.jobs)==1
 assert next(iter(db.jobs.values())).spec_json['delivery_contract']['tipo']=='acao'

def test_blocker_clears_after_recovery_with_proven_data():
 d=DeliverySession({'tipo':'coleta','campos':['nome']})
 d.read({'url':'https://loja.test','text':'Access Denied 403'},tab='A',step=1)
 d.read({'url':'https://loja.test/a','evidence_links':True,'evidence_text':'Alpha'},tab='A',step=2)
 assert d.ledger.blocker
 assert not d.observe({'chave':'https://loja.test/a','campos':{'nome':{'valor':'Alpha','trecho':'Alpha'}}},tab='A')
 assert not d.finish('done')['blocker']
