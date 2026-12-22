"""Destino explícito não perde para escolha do modelo ou janela de outro chat."""
from types import SimpleNamespace as NS

import pytest

from core.browser_local.gate import server_browser_requested, local_browser_requested
from shared import ToolCall
from tests.browser_local.test_janela_gruda_na_conversa import _executor, _job, _liga_o_local
from tests.test_navegador_pedido_explicito import _router, _raw, TOOLS
from modules.desktop.ai_service import _aviso_navegador_pedido
from core.authority import TurnAuthority
from uuid import uuid4


@pytest.mark.parametrize('texto', [
    'Entra no portal pelo seu navegador interno com meu login do cofre.',
    'Consulta no navegador do servidor.', 'Abre usando o navegador da VPS.',
    'Use seu browser para consultar os prazos.',
    'Não use meu navegador, use o seu navegador interno.',
])
def test_destino_do_usuario(texto):
    assert server_browser_requested(texto)
    assert not local_browser_requested(texto)


@pytest.mark.parametrize('texto', [
    'Use meu navegador local', 'Faça no meu navegador sem janela',
    'Não use seu navegador interno, use meu navegador.',
    'Não quero seu navegador, use meu Chrome.', 'Veja os prazos do portal.',
    'Não quero usar seu navegador interno, use meu Chrome.',
    'Faça no meu navegador interno, sem janela.',
])
def test_sem_pedido_de_servidor(texto):
    assert not server_browser_requested(texto)


@pytest.mark.asyncio
@pytest.mark.parametrize('tool', ['browser_task','browser_local_task'])
async def test_modelo_e_janela_de_outro_chat_nao_trocam_o_destino(tool):
    sessao=uuid4()
    outro=_job(uuid4(), tab=88, headless=False,url='https://portal.example/',minutos=1)
    ex=_executor('Entra pelo seu navegador interno com meu login do cofre.',jobs=[outro],session_id=sessao)
    assert await ex._gate_browser(tool,{'visible':True,'task':'Abrir no navegador local'})=='browser_task'


@pytest.mark.asyncio
async def test_continuacao_herda_fala_e_nao_o_job_local_errado():
    sessao=uuid4()
    errado=_job(sessao,tab=99,headless=False,minutos=1,url='https://portal.example/')
    errado.spec_json={'headless':False,'janela_por':'cerebro'}
    ex=_executor('Agora liste os nomes.',jobs=[errado],session_id=sessao,
                 falas=[('Entra no portal pelo seu navegador interno.',3),('Agora liste os nomes.',0)])
    assert (await ex._modo_da_sessao())[0]=='servidor'
    assert await ex._gate_browser('browser_local_task',{'visible':True})=='browser_task'


@pytest.mark.asyncio
async def test_mudanca_explicita_posterior_para_local_e_respeitada():
    ex=_executor('Agora use meu navegador.',jobs=[],falas=[('Use seu navegador interno.',3)])
    assert await ex._gate_browser('browser_task')=='browser_local_task'


@pytest.mark.asyncio
async def test_executor_enfileira_servidor_sem_abrir_local():
    ex=_executor('Use seu navegador interno.',jobs=[])
    chamados=[]
    async def servidor(args): chamados.append(args); return {'ok':True,'job_id':'job-teste'}
    async def local(args): raise AssertionError('não pode chamar local')
    ex._browser_task=servidor
    ex._browser_local_task=local
    result=await ex.execute_tool_call(ToolCall(id='t',name='browser_local_task',arguments={'task':'consultar portal'}))
    assert len(chamados)==1 and result.result['onde_rodou']=='servidor'


@pytest.mark.asyncio
@pytest.mark.parametrize('contas', [1,2])
async def test_reescrita_transporta_rotulo_do_cofre_so_quando_unico(contas):
    ex=_executor('Use seu navegador interno.',jobs=[])
    async def listar():
        return [NS(label=f'conta-{i}',kind='password',fields={'domain':'https://portal.example/'}) for i in range(contas)]
    ex.credential_store=NS(list=listar)
    chamados=[]
    async def servidor(args): chamados.append(args); return {'ok':True}
    ex._browser_task=servidor
    result=await ex.execute_tool_call(ToolCall(id='t',name='browser_local_task',
        arguments={'task':'consulte https://portal.example/'}))
    if contas==1:
        assert chamados[0]['credentials']=='conta-0'
    else:
        assert not chamados and result.result['ok'] is False


@pytest.mark.parametrize('fala', ['Entra pelo seu navegador interno.', 'Abre cada disciplina e lista os prazos.'])
def test_tool_escolhida_nao_vira_pedido_de_janela(fala):
    decision=_router()._parse_classification(_raw('browser_local_task'),user_message=fala)
    if server_browser_requested(fala):
        assert not decision.navegador_do_usuario
    assert _aviso_navegador_pedido(decision,TOOLS,TurnAuthority(),user_message=fala) is None
