"""O Python do sandbox sai com o perfil de UA do web_fetch (caso 89ff536d, 02/12).

O ``python-requests/2.x`` leva 403 do Wikimedia; o Neo desistiu da bandeira e
desenhou um brasão inventado. ``skills/_sandbox/sitecustomize.py`` troca só o UA
GENÉRICO da biblioteca: identificado nos hosts da política, navegador no resto.
"""
import http.server
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

PASTA = Path(__file__).resolve().parents[1] / "skills" / "_sandbox"


@pytest.fixture()
def eco():
    """Servidor local que devolve o User-Agent recebido."""

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            corpo = json.dumps({"ua": self.headers.get("User-Agent")}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/"
    srv.shutdown()


def _rodar(codigo: str, hosts: str, url: str, com_env: bool = True) -> list[str]:
    env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
    env["NO_PROXY"] = "*"
    if com_env:
        env.update({
            "PYTHONPATH": str(PASTA),
            "NEO_UA_IDENTIFICADO": "NeoAssistant/1.0 (teste) neo-sandbox",
            "NEO_UA_NAVEGADOR": "Mozilla/5.0 Teste",
            "NEO_UA_HOSTS_IDENTIFICADOS": hosts,
        })
    r = subprocess.run([sys.executable, "-c", codigo, url], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout.split("\n")[:-1]


_CODIGO = """
import json, sys, urllib.request, requests, httpx, asyncio
u = sys.argv[1]
print(requests.get(u).json()["ua"])
print(json.load(urllib.request.urlopen(u))["ua"])
print(httpx.get(u).json()["ua"])
async def a():
    async with httpx.AsyncClient() as c:
        return (await c.get(u)).json()["ua"]
print(asyncio.run(a()))
print(requests.get(u, headers={"User-Agent": "MeuScript/1"}).json()["ua"])
req = urllib.request.Request(u, headers={"User-Agent": "MeuScript/2"})
print(json.load(urllib.request.urlopen(req))["ua"])
"""


def test_host_da_politica_recebe_ua_identificado(eco):
    saidas = _rodar(_CODIGO, "127.0.0.1", eco)
    assert saidas[:4] == ["NeoAssistant/1.0 (teste) neo-sandbox"] * 4
    # UA que o script escolheu fica como está.
    assert saidas[4:] == ["MeuScript/1", "MeuScript/2"]


def test_outro_host_recebe_ua_de_navegador(eco):
    saidas = _rodar(_CODIGO, "wikimedia.org,wikipedia.org", eco)
    assert saidas[:4] == ["Mozilla/5.0 Teste"] * 4


def test_sem_as_variaveis_nada_muda(eco):
    saidas = _rodar(_CODIGO, "", eco, com_env=False)
    assert saidas[0].startswith("python-requests/")
    assert saidas[1].startswith("Python-urllib/")


def test_env_do_sandbox_leva_o_perfil(monkeypatch):
    from core.workbench import sandbox

    env = sandbox._env_do_sandbox()
    assert env["PYTHONPATH"] == "/skills/_sandbox"
    assert "wikimedia.org" in env["NEO_UA_HOSTS_IDENTIFICADOS"].split(",")
    assert env["NEO_UA_IDENTIFICADO"].startswith("NeoAssistant/") and "python-httpx" not in env["NEO_UA_IDENTIFICADO"]
    assert env["NEO_UA_NAVEGADOR"].startswith("Mozilla/5.0")


def test_desligado_no_toml_nao_injeta(monkeypatch):
    import shared.ajustes as mod
    from core.workbench import sandbox

    atual = mod.ajustes()
    desligado = atual.model_copy(update={"web": atual.web.model_copy(update={"sandbox_ua": False})})
    monkeypatch.setattr(mod, "ajustes", lambda: desligado)
    assert sandbox._env_do_sandbox() == {}
