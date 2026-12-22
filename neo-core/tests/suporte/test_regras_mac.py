"""A triagem lê o REGRAS.md do Mac (repositório privado), pelo desktop."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.suporte import runner as runner_mod
from core.suporte import build_chamado_runner
from core.suporte.regras import RegrasIndisponiveis, ler_regras_do_mac
from db.models.agent_job import AgentJob
from tests.suporte.test_triagem import EMAIL_A, FICHA_A, REGRAS_MD, _Modelo


def _mac(device_id="mac-1", os_platform="macos"):
    return SimpleNamespace(device_id=device_id, os_platform=os_platform)


class _Db:
    def __init__(self, *devices):
        self.devices = list(devices)

    async def get_connected_devices(self, user_id=None):
        return self.devices


class _Bc:
    def __init__(self, conectados=("mac-1",), resposta=None):
        self.conectados = set(conectados)
        self.resposta = resposta if resposta is not None else {"ok": True, "result": {"files": [{"conteudo": REGRAS_MD}]}}
        self.pedidos: list[tuple] = []

    def is_connected(self, device_id):
        return device_id in self.conectados

    async def request(self, device_id, acao, args, timeout=0):
        self.pedidos.append((device_id, acao, args))
        return self.resposta


@pytest.mark.asyncio
async def test_le_o_arquivo_da_pasta_pelo_canal_do_desktop():
    bc = _Bc()
    texto = await ler_regras_do_mac(db=_Db(_mac()), pasta="/Users/d/forno", arquivo="REGRAS.md", broadcaster=bc)
    assert "R2" in texto
    assert bc.pedidos == [("mac-1", "claude.collect", {"cwd": "/Users/d/forno", "paths": ["REGRAS.md"]})]


@pytest.mark.asyncio
async def test_so_conta_mac_conectado_agora():
    with pytest.raises(RegrasIndisponiveis, match="não está aberto no Mac"):
        await ler_regras_do_mac(db=_Db(_mac()), pasta="/p", broadcaster=_Bc(conectados=()))
    with pytest.raises(RegrasIndisponiveis, match="não está aberto no Mac"):
        await ler_regras_do_mac(db=_Db(_mac(os_platform="windows")), pasta="/p", broadcaster=_Bc())


@pytest.mark.asyncio
async def test_dois_macs_nao_se_chuta():
    db = _Db(_mac("a"), _mac("b"))
    with pytest.raises(RegrasIndisponiveis, match="mais de um Mac"):
        await ler_regras_do_mac(db=db, pasta="/p", broadcaster=_Bc(conectados=("a", "b")))


@pytest.mark.asyncio
@pytest.mark.parametrize("resposta,trecho", [
    ({"ok": True, "result": {"files": []}}, "não existe"),
    ({"ok": True, "result": {"files": [{"conteudo": "outra coisa"}]}}, "não parece"),
    ({"ok": False, "error": "a pasta da tarefa não existe mais"}, "o Mac não leu"),
])
async def test_arquivo_ausente_ou_errado_ou_erro_do_mac(resposta, trecho):
    with pytest.raises(RegrasIndisponiveis, match=trecho):
        await ler_regras_do_mac(db=_Db(_mac()), pasta="/p", broadcaster=_Bc(resposta=resposta))


@pytest.mark.asyncio
@pytest.mark.parametrize("pasta,arquivo", [("", "REGRAS.md"), ("/p", "../x"), ("/p", "/etc/passwd")])
async def test_entrada_invalida(pasta, arquivo):
    with pytest.raises(RegrasIndisponiveis):
        await ler_regras_do_mac(db=_Db(_mac()), pasta=pasta, arquivo=arquivo, broadcaster=_Bc())


# ── a escolha da fonte no runner ─────────────────────────────────────────

def _runner(fonte, monkeypatch):
    chamadas: list[str] = []

    async def mac(**kw):
        chamadas.append("mac")
        return REGRAS_MD

    async def github(**kw):
        chamadas.append("github")
        return REGRAS_MD

    monkeypatch.setattr(runner_mod, "ler_regras_do_mac", mac)
    monkeypatch.setattr(runner_mod, "ler_regras", github)

    cfg = SimpleNamespace(
        credencial="s", repo_remoto="github.com/a/b", repo_branch="main", regras_arquivo="REGRAS.md",
        regras_fonte=fonte, repo_pasta="/repo", triagem_timeout_s=30,
    )

    async def ler_mensagem(**kw):
        return {"id": "7", **EMAIL_A, "anexos": [], "truncado": False}

    async def coord(r):
        return {"host": "h", "port": 993, "address": "s@x", "password": "p"}, "s"

    async def llm():
        return _Modelo(FICHA_A)

    class Db:
        async def update_agent_job(self, *a, **k):
            return None

        async def get_active_session(self, *a, **k):
            return None

    run = build_chamado_runner(db=Db(), get_store=lambda: None, ajustes=lambda: SimpleNamespace(suporte=cfg),
                               llm_factory=llm, ler_mensagem=ler_mensagem, coordenadas=coord)
    job = AgentJob(kind="chamado", title="t", spec_json={"uid": "7", "de": EMAIL_A["de"], "assunto": EMAIL_A["assunto"]})
    return run, job, chamadas


@pytest.mark.asyncio
@pytest.mark.parametrize("fonte", ["mac", "github"])
async def test_runner_usa_a_fonte_configurada(fonte, monkeypatch):
    run, job, chamadas = _runner(fonte, monkeypatch)
    terminal = await run(job)
    assert terminal["status"] == "completed" and chamadas == [fonte]
