"""Tempo controlado testa o controlador; Chromium real é testado pelo contrato."""
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parents[2] / 'docker/neo-browser-agent/app'


def carregar(nome):
    spec = importlib.util.spec_from_file_location('teste_browser_' + nome, ROOT / (nome + '.py'))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


m = carregar('assentar')


class Relogio:
    def __init__(self): self.t = 0.0
    def agora(self): return self.t
    async def dormir(self, s): self.t += s


def agent():
    return NS(state=NS(stopped=False, paused=False), history=NS(history=[]))


@pytest.mark.asyncio
@pytest.mark.parametrize('caso', ['parada', 'rota', 'infinita', 'relogio', 'sem_amostra', 'sem_tempo'])
async def test_assentamento(caso):
    r = Relogio()
    a = agent()
    async def ler(_):
        if caso == 'sem_amostra': return None
        if caso == 'infinita': return {'url':'/home', 'linhas': list(range(int(r.t*10)+1))}
        return {'url': '/nova' if caso == 'rota' and r.t >= 1.2 else '/home',
                'linhas': [1, int(r.t) + 2 if caso in ('infinita','relogio') else 2,
                           int(r.t * 10) + 100 if caso == 'infinita' else 3]}
    c = m.Controle(m.Config(espera_modo='ligado'), prazo=35 if caso == 'sem_tempo' else 100,
                   max_steps=10, clock=r.agora, sleep=r.dormir, sample=ler)
    c.esperar = True
    await c.inicio(a)
    if caso in ('sem_amostra','sem_tempo'): assert r.t == 0
    elif caso == 'parada': assert 1.5 <= r.t <= 2
    elif caso == 'rota': assert c.leitura['url'] == '/nova' and r.t >= 2.7
    elif caso == 'relogio': assert c.esperas[-1]['assentou'] == 'sim'
    else: assert 8 <= r.t <= 8.5 and c.esperas[-1]['assentou']=='teto'


@pytest.mark.parametrize('mudancas,modo,idade,recusas,passos,tempo,esperada', [
    (True,'ligado',2,0,3,90,'recusar'), (True,'medir',2,0,3,90,'teria_recusado'),
    (True,'off',2,0,3,90,'aceitar'), (False,'ligado',2,0,3,90,'aceitar'),
    (True,'ligado',12,0,3,90,'aceitar'), (True,'ligado',None,0,3,90,'aceitar'),
    (True,'ligado',2,2,3,90,'aceitar'), (True,'ligado',2,0,1,90,'aceitar'),
    (True,'ligado',2,0,3,20,'aceitar'),
])
def test_matriz(mudancas,modo,idade,recusas,passos,tempo,esperada):
    decisao,_ = m.decidir_encerramento(idade_s=idade,mudou=mudancas,linhas_novas=2,modo=modo,
        recusas=recusas,passos_restantes=passos,tempo_restante_s=tempo,cfg=m.Config())
    assert decisao == esperada


@pytest.mark.asyncio
@pytest.mark.parametrize('success', [True,False])
async def test_recusa_muda_o_resultado_compartilhado_e_reserva_tempo(success):
    r=Relogio(); a=agent()
    async def ler(_): return {'url':'/home','linhas':[1,2] if r.t>=4 else [1]}
    c=m.Controle(m.Config(espera_modo='ligado'),prazo=100,max_steps=10,
                 clock=r.agora,sleep=r.dormir,sample=ler)
    c.ultima_acao=0; c.leitura={'url':'/home','linhas':[1]}
    resultado=NS(is_done=True,success=success,error=None,attachments=None,extracted_content='0 pendentes')
    a.history.history=[NS(model_output=None,result=[resultado])]
    await c.fim(a)
    assert resultado.is_done is False and resultado.success is None
    assert 'Leia a página de novo' in resultado.long_term_memory
    assert c.recusas==1 and r.t<=12


@pytest.mark.asyncio
async def test_cancelamento_e_falha_na_amostra_nao_sao_teto():
    a=agent(); a.state.stopped=True
    async def nunca(_): raise AssertionError('não lê depois do stop')
    c=m.Controle(m.Config(espera_modo='ligado'),prazo=1e20,max_steps=10,sample=nunca)
    c.esperar=True
    await c.inicio(a)
    assert c.leitura is None


def test_formato_nao_corrige_e_oculta_credencial():
    f=carregar('formato')
    for texto,esperada in [('{}','valido'), ('{} extra','texto_depois'), ('{} {}','texto_depois_copia'),
                           ('We need {}','texto_antes'), ('{"x":','outro')]:
        assert f.classificar(texto)==esperada
    assert f.classificar('{}','length')=='cortado'
    stats={}
    f.registrar(stats,NS(choices=[NS(message=NS(content='Senha pessoal123 {}'),finish_reason='stop')]),('pessoal123',))
    assert 'pessoal123' not in str(stats)
