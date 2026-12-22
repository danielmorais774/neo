"""O navegador do servidor visível no painel, e o que ele coletou não some.

Sessões 04a88f81 e 56629bdc (28/11): o GLM 5.3 gastava os 4096 tokens da lib
pensando e o JSON da ação saía cortado; a tarefa acabou os passos sem `done`, e
o `results.md` com a lista de um item foi descartado. O painel mostrava
"Browser trabalhando…" do começo ao fim: o passo a passo só existia no stdout
do container.
"""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from core.jobs.diario_browser import DiarioDoServidor, passo_em_markdown
from core.jobs.runner_browser import build_browser_runner
from tests.test_browser_runner_diagnosis import _FakeDB, _job

_RAIZ_DO_REPO = Path(__file__).resolve().parents[2]

PASSOS = [
    {"n": 1, "url": "https://portal.exemplo/#!/access/login", "avaliacao": "", "memoria": "",
     "objetivo": "Entrar com o login do cofre", "acoes": [{"nome": "input", "args": {"index": 4}}],
     "resultados": [], "erros": []},
    {"n": 2, "url": "", "avaliacao": "", "memoria": "", "objetivo": "", "acoes": [],
     "resultados": [], "erros": ["Model output was truncated at max_completion_tokens=4096"]},
    {"n": 3, "url": "https://portal.exemplo/#!/app/item/X", "avaliacao": "Abriu o item",
     "memoria": "Matéria de Exemplo: 2 atividades", "objetivo": "Salvar em results.md",
     "acoes": [{"nome": "write_file", "args": {"file_name": "results.md"}}],
     "resultados": [], "erros": []},
]
COLETADO = {"results.md": "# Pendências\n- Matéria de Exemplo: trabalho — até 05/12 23:59"}


class _Cliente:
    """O container de mentira: passos ao vivo no GET, resultado sem `done` no POST."""

    pedidos: list[dict] = []

    def __init__(self, *a, **kw):
        self.entregues = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, url, params=None):
        desde = int((params or {}).get("since") or 0)
        return SimpleNamespace(json=lambda: {"running": True, "passos": PASSOS[desde:2]})

    async def post(self, url, json=None):
        _Cliente.pedidos.append(json)
        await asyncio.sleep(0.05)
        return SimpleNamespace(status_code=200, json=lambda: {
            "ok": True, "success": None, "final_result": None,
            "current_url": "https://portal.exemplo/#!/app/item/X",
            "diario": PASSOS, "arquivos": COLETADO, "screenshots": [],
        })


@pytest.fixture
def _ajustes_rapidos(monkeypatch):
    from shared import ajustes as mod

    real = mod.ajustes()
    servidor = real.navegador.servidor.model_copy(update={"diario_intervalo_s": 1.0})
    falso = real.model_copy(update={"navegador": real.navegador.model_copy(update={"servidor": servidor})})
    monkeypatch.setattr(mod, "ajustes", lambda: falso)
    return servidor


@pytest.mark.asyncio
async def test_diario_no_painel_teto_no_pedido_e_coleta_no_resumo(tmp_path, monkeypatch, _ajustes_rapidos):
    monkeypatch.setattr(httpx, "AsyncClient", _Cliente)
    _Cliente.pedidos = []
    db = _FakeDB()
    job = _job(db)
    runner = build_browser_runner(db=db, base_url="http://agente", trace_dir=str(tmp_path))

    terminal = await runner(job)

    pedido = _Cliente.pedidos[0]
    assert pedido["max_completion_tokens"] == _ajustes_rapidos.saida_max_tokens
    assert pedido["reasoning_max_tokens"] == _ajustes_rapidos.raciocinio_max_tokens
    assert terminal["status"] == "failed"
    assert "Matéria de Exemplo: trabalho" in terminal["result_summary"]
    assert job.log_path == str(tmp_path / str(job.id))
    diario = (tmp_path / str(job.id) / "trace.md").read_text()
    for trecho in ("## Passo 1", "## Passo 3", "truncated", "Salvar em results.md", "## Fim"):
        assert trecho in diario
    assert diario.count("## Passo 1") == 1


@pytest.mark.asyncio
async def test_servico_fora_do_ar_tambem_fecha_o_diario(tmp_path, monkeypatch):
    class _Fora(_Cliente):
        async def post(self, url, json=None):
            raise httpx.ConnectError("fora")

    monkeypatch.setattr(httpx, "AsyncClient", _Fora)
    db = _FakeDB()
    job = _job(db)
    terminal = await build_browser_runner(db=db, base_url="http://x", trace_dir=str(tmp_path))(job)
    assert terminal["status"] == "failed"
    assert "## Fim" in (tmp_path / str(job.id) / "trace.md").read_text()


def test_passo_sem_decisao_fica_explicito():
    assert "não devolveu uma decisão" in passo_em_markdown({"n": 7})


def test_diarios_antigos_sao_podados(tmp_path):
    for i in range(5):
        DiarioDoServidor(tmp_path, f"job-{i}", manter=3)
    assert len([p for p in tmp_path.iterdir() if p.is_dir()]) <= 3


def test_job_logs_le_o_diario_do_servidor(tmp_path):
    from core.jobs.executor import JobToolExecutor

    d = DiarioDoServidor(tmp_path, "j1")
    d.passos(PASSOS)
    lido = JobToolExecutor._ler_diario_local(str(d.dir), 100_000)
    assert lido is not None and "## Passo 3" in lido[0]


# ── o módulo do container (puro, sem a browser-use) ───────────────────────


def _diario_do_container():
    caminho = _RAIZ_DO_REPO / "docker" / "neo-browser-agent" / "app" / "diario.py"
    spec = importlib.util.spec_from_file_location("diario_do_container", caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_container_le_passos_inclusive_os_que_falharam_e_os_arquivos():
    mod = _diario_do_container()
    acao = SimpleNamespace(model_dump=lambda exclude_none: {"click": {"index": 9}})
    historico = [
        SimpleNamespace(
            model_output=SimpleNamespace(evaluation_previous_goal="ok", memory="m", next_goal="abrir",
                                         action=[acao]),
            state=SimpleNamespace(url="https://a"), result=[]),
        SimpleNamespace(model_output=None, state=SimpleNamespace(url="https://a"),
                        result=[SimpleNamespace(error="Model output was truncated", extracted_content=None)]),
    ]
    arquivos = {"todo.md": "plano", "results.md": "achei 2"}
    agente = SimpleNamespace(
        # 0.13: o histórico mora em `agent.history`, não em `agent.state.history`.
        history=SimpleNamespace(history=historico), state=SimpleNamespace(),
        file_system=SimpleNamespace(
            list_files=lambda: list(arquivos),
            get_file=lambda n: SimpleNamespace(content=arquivos[n]),
        ),
    )
    passos = mod.passos(agente)
    assert [p["n"] for p in passos] == [1, 2]
    assert passos[0]["acoes"] == [{"nome": "click", "args": {"index": "9"}}]
    assert passos[1]["erros"] == ["Model output was truncated"]
    assert [p["n"] for p in mod.passos(agente, 1)] == [2]
    assert mod.arquivos(agente) == {"results.md": "achei 2"}
    assert mod.passos(SimpleNamespace()) == [] and mod.arquivos(SimpleNamespace()) == {}


def test_container_ainda_le_o_historico_no_lugar_antigo():
    mod = _diario_do_container()
    antigo = SimpleNamespace(state=SimpleNamespace(history=SimpleNamespace(history=[
        SimpleNamespace(model_output=None, state=None, result=[])
    ])))
    assert [p["n"] for p in mod.passos(antigo)] == [1]


# ── perfil travado por um Chromium que não existe mais (15dbf5e6, 863cc4b0) ──


def _perfil_do_container():
    caminho = _RAIZ_DO_REPO / "docker" / "neo-browser-agent" / "app" / "perfil.py"
    spec = importlib.util.spec_from_file_location("perfil_do_container", caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _travar(perfil, alvo):
    import os

    perfil.mkdir(exist_ok=True)
    os.symlink(alvo, perfil / "SingletonLock")
    os.symlink("123", perfil / "SingletonCookie")
    os.symlink("/tmp/x/SingletonSocket", perfil / "SingletonSocket")


def test_trava_de_outro_host_e_tirada(tmp_path):
    mod = _perfil_do_container()
    perfil = tmp_path / "user-default"
    _travar(perfil, "f064beb3420e-413")
    assert mod.destravar_perfil(perfil) is True
    assert not any((perfil / n).is_symlink() for n in mod._TRAVAS)


def test_trava_do_proprio_processo_vivo_fica(tmp_path):
    import os
    import socket

    mod = _perfil_do_container()
    perfil = tmp_path / "vivo"
    _travar(perfil, f"{socket.gethostname()}-{os.getpid()}")
    assert mod.destravar_perfil(perfil) is False
    assert (perfil / "SingletonLock").is_symlink()


def test_trava_de_processo_morto_no_mesmo_host_e_tirada(tmp_path):
    import socket

    mod = _perfil_do_container()
    perfil = tmp_path / "morto"
    _travar(perfil, f"{socket.gethostname()}-999999")
    assert mod.destravar_perfil(perfil) is True
    assert mod.destravar_perfil(tmp_path / "sem-trava") is False
