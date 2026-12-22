"""O adaptador mantém o request e a resposta; observa erros sem executar JSON."""
import ast
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS

import pytest

from tests.test_browser_assentar import carregar, ROOT


def fabrica(monkeypatch, create):
    # Extrai só o adaptador, sem subir FastAPI, sessões ou Chromium no teste puro.
    tree=ast.parse((ROOT/'app.py').read_text())
    nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('_make_llm','_exige_raciocinio')]
    client=NS(chat=NS(completions=NS(create=create)))
    class FakeChat:
        def __init__(self, **kw): self.model=kw['model']
        def get_client(self): return client
    mod=ModuleType('browser_use'); mod.ChatOpenAI=FakeChat
    monkeypatch.setitem(sys.modules,'browser_use',mod)
    env={'formato':carregar('formato'),'LLM_MODEL':'modelo','LLM_API_KEY':'oculta','LLM_BASE_URL':'http://gateway'}
    exec(compile(ast.Module(body=nodes,type_ignores=[]),'adaptador','exec'),env)
    return env['_make_llm']


@pytest.mark.asyncio
async def test_rota_mescla_provider_sem_apagar_raciocinio_e_nao_remenda_json(monkeypatch):
    calls=[]
    response=NS(choices=[NS(message=NS(content='{} extra'),finish_reason='stop')],provider='provedor')
    async def create(**kwargs): calls.append(kwargs); return response
    factory=fabrica(monkeypatch,create)
    stats={}
    llm=factory(exigir_saida_estruturada=True,stats=stats,reasoning={'max_tokens':2000})
    result=await llm.get_client().chat.completions.create(extra_body={'provider':{'order':['x']}})
    assert result is response
    assert calls[0]['extra_body']=={'provider':{'order':['x'],'require_parameters':True},'reasoning':{'max_tokens':2000},'usage':{'include':True}}
    assert stats['falhas']=={'texto_depois':1}


@pytest.mark.asyncio
async def test_modelo_sem_endpoint_e_recusa_de_moderacao_sao_distintos(monkeypatch):
    class Error(Exception):
        status_code=404
    async def create(**kwargs): raise Error('No endpoints found')
    stats={}; factory=fabrica(monkeypatch,create)
    with pytest.raises(Error):
        await factory(exigir_saida_estruturada=True,stats=stats).get_client().chat.completions.create()
    assert stats['modelo_incompativel'] is True and stats['chamadas']==1
    f=carregar('formato')
    e=Error('Invalid prompt: flagged'); e.status_code=400
    assert f.classe_do_erro(e)=='modelo_recusou_prompt'
