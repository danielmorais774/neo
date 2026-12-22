"""Contrato real de continuação após juiz, com Chromium e modelo roteirizado."""
import asyncio
import functools
import json
import re
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

# Importa antes da biblioteca para desligar telemetria/version check neste teste.
from contrato_browser_use import Silencioso, Roteiro, Agent, Browser, BrowserProfile, ChatInvokeCompletion
from conclusao import Config, executar


class Modelo(Roteiro):
    def __init__(self, url, caso):
        super().__init__('conclusao',url)
        self.caso=caso
        self.julgamentos=0

    async def ainvoke(self,messages,output_format=None,**kwargs):
        if 'verdict' in output_format.model_fields:
            self.julgamentos+=1
            completo=self.chamadas>=5 and self.caso!='limite'
            return ChatInvokeCompletion(completion=output_format.model_validate({
                'verdict':completo, 'reasoning':'Conferência do roteiro sintético.',
                'failure_reason':None if completo else 'Faltou listar os dois nomes e prazos.',
                'impossible_task':False, 'reached_captcha':False,
            }),usage=None)
        atual=next(m.text for m in reversed(messages) if m.role=='user')
        self.prompts.append('\n'.join(getattr(m,'text','') for m in messages))
        n=self.chamadas; self.chamadas+=1
        if n==0: acao={'navigate':{'url':self.url,'new_tab':False}}
        elif n==1:
            match=re.search(r'\[(\d+)\]\s*<button[^>]*>\s*Abrir painel',atual)
            assert match, atual
            acao={'click':{'index':int(match.group(1))}}
        elif n==2: acao={'wait':{'seconds':2}}
        elif n==3 or self.caso=='limite':
            acao={'done':{'text':'Parei sem listar nomes nem prazos.','success':self.caso=='falso_sucesso'}}
        else:
            assert 'Tarefa Horizonte' in atual and 'Tarefa Estrela' in atual, atual
            acao={'done':{'text':'Tarefa Horizonte — 02/12/2026 18:00; Tarefa Estrela — 04/12/2026 23:59','success':True}}
        payload={'thinking':'Roteiro local','evaluation_previous_goal':'observado','memory':'consulta',
                 'next_goal':'consultar','action':[acao]}
        return ChatInvokeCompletion(completion=output_format.model_validate(payload),usage=None)


async def caso(base, nome):
    with tempfile.TemporaryDirectory(prefix='neo-fechamento-') as perfil:
        browser=Browser(browser_profile=BrowserProfile(user_data_dir=perfil,keep_alive=True,
            headless=True,executable_path='/usr/bin/chromium',args=['--no-sandbox']))
        modelo=Modelo(base+'/portal_sintetico.html?panel_ms=1000&counter_ms=1000#!/home',nome)
        a=Agent(task='Abra o painel e liste os dois nomes com os prazos. Só leitura.',llm=modelo,browser=browser,
            use_vision=False,use_judge=True,calculate_cost=False,enable_planning=False,
            message_compaction=False,generate_gif=False,directly_open_url=False,enable_signal_handler=False)
        identidade=id(a.history)
        passos=[]
        async def fim(a): passos.append(a.state.n_steps)
        try:
            h,invalida=await executar(a,cfg=Config('ligado',2),prazo=time.monotonic()+120,
                max_steps=8,reserva_final=30,read_only=True,on_step_end=fim)
            assert id(h)==identidade and passos==sorted(set(passos)), passos
            assert not any(h.errors()),h.errors()
            if nome=='limite':
                assert invalida and len(h.history)==6 and modelo.julgamentos==3
            else:
                assert not invalida and h.is_successful() is True
                assert '04/12/2026' in h.final_result()
                assert modelo.julgamentos==2 and 'Controle de conclusão do sistema' in modelo.prompts[-1]
            print('CONCLUSAO '+json.dumps({'caso':nome,'passos':len(h.history),'n_steps':a.state.n_steps,
                'eventos':a._neo_conclusao,'invalida':invalida,'juizes':modelo.julgamentos}),flush=True)
        finally: await browser.kill()


async def main():
    handler=functools.partial(Silencioso,directory=str(Path(__file__).parent/'fixtures'))
    server=ThreadingHTTPServer(('127.0.0.1',0),handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        for nome in ('desistencia','falso_sucesso','limite'):
            await caso(f'http://127.0.0.1:{server.server_port}',nome)
        print('CONCLUSAO OK: mesmo histórico e orçamento; recuperação e limite comprovados.',flush=True)
    finally: server.shutdown();server.server_close()


if __name__=='__main__': asyncio.run(main())
