"""Contrato com Chromium e modelo roteirizado, sem API paga ou site externo.

Executar no container: python /app/contrato_browser_use.py
"""
from __future__ import annotations

import asyncio
import functools
import json
import logging
import os
import re
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ["BROWSER_USE_VERSION_CHECK"] = "false"
os.environ["ANONYMIZED_TELEMETRY"] = "false"

from browser_use import Agent, Browser, BrowserProfile
from browser_use.llm.base import BaseChatModel
from browser_use.llm.views import ChatInvokeCompletion

from assentar import Config, Controle


class Silencioso(SimpleHTTPRequestHandler):
    def log_message(self, *args): pass


class Roteiro(BaseChatModel):
    model = "roteiro-local"
    _verified_api_keys = True
    provider = "roteiro"
    name = "roteiro-local"

    def __init__(self, caso, url):
        self.caso, self.url = caso, url
        self.chamadas = 0
        self.prompts = []

    async def ainvoke(self, messages, output_format=None, **kwargs):
        texto = "\n".join(getattr(m, "text", "") for m in messages)
        atual = next((getattr(m, "text", "") for m in reversed(messages) if m.role == "user"), texto)
        self.prompts.append(texto)
        n = self.chamadas
        self.chamadas += 1
        if n == 0:
            acao = {"navigate": {"url": self.url, "new_tab": False}}
        elif n == 1 and (self.caso == "rota" or self.caso.startswith("painel")):
            nome = "Abrir projeto" if self.caso == "rota" else "Abrir painel"
            match = re.search(r"\[(\d+)\]\s*<button[^>]*>\s*" + nome, atual)
            assert match, f"Botão {nome} não encontrado no estado sintético:\n{atual[-12000:]}"
            acao = {"click": {"index": int(match.group(1))}}
        else:
            nota = "O encerramento não foi aceito" in texto
            if self.caso == "painel" and nota:
                assert "Tarefa Horizonte" in atual and "Tarefa Estrela" in atual, atual
                resultado = "Tarefa Horizonte — 02/12/2026 18:00; Tarefa Estrela — 04/12/2026 23:59"
            elif self.caso == "zero" and nota:
                assert "2 pendentes" in atual, atual
                resultado = "2 pendentes"
            elif self.caso == "rota":
                resultado = "rota nova" if "#!/projeto/x" in atual else "rota antiga"
            else:
                resultado = "0 pendentes" if self.caso == "zero" else "painel incompleto"
            acao = {"done": {"text": resultado, "success": not self.caso.startswith("painel") or (nota and self.caso == "painel")}}
        payload = {"thinking": "Roteiro do contrato local", "evaluation_previous_goal": "observado",
                   "memory": "consulta sintética", "next_goal": "seguir roteiro", "action": [acao]}
        return ChatInvokeCompletion(completion=output_format.model_validate(payload), usage=None)


async def executar(base, caso, modo, *, visao=False, politica=False):
    # Delays acima do caminho sem espera tornam a corrida reproduzível; nada
    # depende de um modelo remoto ou da lentidão de um portal real.
    url = base + "/portal_sintetico.html?route_ms=3000&counter_ms=10000&panel_ms=5000#!/home"
    if caso == "painel_infinito":
        url = base + "/portal_sintetico.html?route_ms=3000&counter_ms=60000&panel_ms=60000#!/home"
    with tempfile.TemporaryDirectory(prefix="neo-contrato-") as perfil:
        browser = Browser(browser_profile=BrowserProfile(
            user_data_dir=perfil, headless=True, executable_path="/usr/bin/chromium", args=["--no-sandbox"],
        ))
        llm = Roteiro(caso, url)
        from policy import POLICY
        agent = Agent(task="Consulte somente o portal sintético conforme o roteiro.", llm=llm,
                      browser=browser, use_vision=visao, use_judge=False, calculate_cost=False,
                      extend_system_message=POLICY if politica else None,
                      enable_planning=False, message_compaction=False, generate_gif=False,
                      directly_open_url=False, enable_signal_handler=False)
        cfg = Config(espera_modo=modo)
        controle = Controle(cfg, prazo=time.monotonic()+120, max_steps=8)
        agent._neo_controle = controle
        passos = []
        ids = []

        async def inicio(a):
            await controle.inicio(a)
            ids.append(id(a.history))

        async def fim(a):
            # Prova o contrato dos objetos compartilhados no done.
            if a.history.is_done():
                assert a.history.history[-1].result[-1] is a.state.last_result[-1]
            antes = a.history.is_done()
            await controle.fim(a)
            if antes and not a.history.is_done():
                assert a.state.last_result[-1].is_done is False
                assert a.state.last_result[-1].long_term_memory
            passos.append(a.state.n_steps)

        try:
            hist = await agent.run(max_steps=8, on_step_start=inicio, on_step_end=fim)
            assert not any(hist.errors()), hist.errors()
            assert len(set(ids)) == 1, "O histórico foi substituído"
            assert passos == sorted(set(passos)), passos
            final = hist.final_result()
            if caso == "painel_infinito":
                assert final == "painel incompleto" and controle.recusas <= cfg.done_recusas_max
                assert len(hist.history) <= 5
            elif caso == "rota":
                assert final == ("rota antiga" if modo == "off" else "rota nova"), final
            elif modo in ("off", "medir"):
                assert final == ("0 pendentes" if caso == "zero" else "painel incompleto"), final
                if modo == "medir":
                    assert any(e["decisao"] == "teria_recusado" for e in controle.encerramentos)
            else:
                assert controle.recusas >= 1, controle.dados()
                assert "2 pendentes" in final if caso == "zero" else "04/12/2026" in final
                assert "O encerramento não foi aceito" in llm.prompts[-1]
            print("CONTRATO " + json.dumps({"caso": caso, "modo": modo, "passos": len(hist.history),
                  "final": final, **controle.dados()}, ensure_ascii=False), flush=True)
        finally:
            await browser.kill()


async def main():
    handler = functools.partial(Silencioso, directory=str(Path(__file__).parent / "fixtures"))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        import argparse
        parser = argparse.ArgumentParser()
        parser.add_argument("--case")
        parser.add_argument("--mode", default="ligado", choices=("off", "medir", "ligado"))
        args = parser.parse_args()
        casos = [(args.case,args.mode)] if args.case else [("rota","off"),("rota","ligado"),("painel","off"),
                           ("painel","medir"),("painel","ligado"),("zero","off"),("zero","ligado"),("painel_infinito","ligado")]
        for caso, modo in casos:
            await executar(base, caso, modo)
        print("CONTRATO OK: hooks, histórico, continuação, corrida SPA, painel e zero provisório.", flush=True)
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    asyncio.run(main())
