"""A pasta do `run_command` chega ao comando que o desktop executa (fai_20261209_6xnn).

Na session-ed595982 o cérebro pediu `shasum -a 256 "Guia….pdf" …` com
`working_dir=/Users/usuario/Downloads/documents`. O comando rodou na home e deu
"No such file or directory" para os três PDFs, que estavam na pasta pedida.

Mecanismo: o card (`command_request`) leva só texto. A política do desktop confere
esse texto, o card o mostra e o `execute_command` depois da aprovação só roda se o
texto bater com o aprovado. O `working_dir` ficava fora desse caminho em todo
produtor de card: o shell do cérebro, o passo de plano que pede aprovação e o
`raw_command` do classificador.

Correção: `_comando_do_card` põe `cd '<pasta>' && ` no texto, nos três produtores.
A política do desktop lê esse prefixo e confere o resto dentro da pasta
(`command_policy.rs`).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from uuid import uuid4

import pytest

from core.planning.plan_manager import ExecutionPlan, PlanManager, PlanStep
from modules.desktop.ai_service import (
    AIService,
    ClientActuationRequested,
    _comando_do_card,
)
from shared.types import IntentType, RoutingDecision

PASTA = "/Users/usuario/Downloads/documents"
SHASUM = 'shasum -a 256 "Guia_Completo_Prolabore_eSocial_DAS.pdf" "Guia_Completo_Prolabore_eSocial_DAS (1).pdf"'
MAC = {"client": "neo-desktop-tauri", "os_platform": "macos", "home_dir": "/Users/usuario"}


async def _collect(agen) -> list:
    return [x async for x in agen]


# ── O helper ────────────────────────────────────────────────────────────────


def test_pasta_entra_no_texto_do_comando():
    assert _comando_do_card(SHASUM, PASTA, MAC) == f"cd {PASTA} && {SHASUM}"


def test_pasta_com_espaco_e_aspas_vai_citada():
    pasta = "/Users/usuario/Documents/Meus Docs/it's"
    out = _comando_do_card("ls", pasta, MAC)
    assert out == "cd '/Users/usuario/Documents/Meus Docs/it'\"'\"'s' && ls"


@pytest.mark.parametrize("pasta", ["", None, "   ", "~", "/Users/usuario", "/Users/usuario/"])
def test_sem_pasta_ou_na_home_o_comando_nao_muda(pasta):
    """A home é onde o desktop já roda: o prefixo seria ruído no card."""
    assert _comando_do_card("ls -la", pasta, MAC) == "ls -la"


def test_til_vira_a_home_do_desktop():
    assert _comando_do_card("ls", "~/Downloads", MAC) == "cd /Users/usuario/Downloads && ls"


def test_til_sem_home_no_metadata_fica_fora_das_aspas():
    """Entre aspas o shell não expande `~`; o `cd` falharia."""
    assert _comando_do_card("ls", "~/Meus Docs", {}) == "cd ~/'Meus Docs' && ls"


def test_comando_que_ja_entra_na_pasta_nao_ganha_outro_cd():
    cmd = f"cd {PASTA} && ls"
    assert _comando_do_card(cmd, "/tmp", MAC) == cmd


def test_windows_nao_recebe_sintaxe_de_posix():
    md = {"os_platform": "windows", "home_dir": "C:\\Users\\d"}
    assert _comando_do_card("dir", "C:\\Users\\d\\Downloads", md) == "dir"


# ── Produtor 1: o shell pedido pelo cérebro ─────────────────────────────────


def _svc_cerebro() -> AIService:
    svc = AIService.__new__(AIService)
    svc.file_store = None
    svc._session_attachments = {}
    svc._pending_actuations = {}
    svc._pending_traces = {}
    svc._live_sessions = set()
    svc._image_capable_sessions = set()
    svc._session_registers = {}
    return svc


@pytest.mark.asyncio
async def test_shell_do_cerebro_leva_a_pasta_no_card_e_no_estado_de_retomada():
    """O caso da session-ed595982: nomes relativos + working_dir."""
    svc = _svc_cerebro()
    sid = uuid4()
    car = ClientActuationRequested(
        "run_command",
        {"command": SHASUM, "working_dir": PASTA, "timeout": 30, "reason": "Comparando."},
        "tc1",
    )
    out = await _collect(svc._emit_client_actuation(
        car, session_id=sid, user_message="compare os 3 arquivos", user_id=None,
        metadata=MAC, trace=None, slog=None,
    ))

    card = next(r for r in out if r.command_request)
    esperado = f"cd {PASTA} && {SHASUM}"
    assert card.command_request["command"] == esperado
    # O gRPC devolve `metadata["command"]` ao `process_command_approval`, e o
    # desktop só executa o texto que aprovou: os três têm de ser o mesmo.
    assert card.metadata["command"] == esperado
    assert svc._pending_actuations[str(sid)]["command"] == esperado


@pytest.mark.asyncio
async def test_shell_do_cerebro_sem_pasta_continua_igual():
    svc = _svc_cerebro()
    car = ClientActuationRequested("run_command", {"command": "df -h"}, "tc2")
    out = await _collect(svc._emit_client_actuation(
        car, session_id=uuid4(), user_message="espaço em disco", user_id=None,
        metadata=MAC, trace=None, slog=None,
    ))
    assert next(r for r in out if r.command_request).command_request["command"] == "df -h"


# ── Produtor 2: passo de plano que pede aprovação ───────────────────────────


class _FakeToolSchema:
    def __init__(self, name, execution):
        self.name = name
        self.execution = execution


class _FakeRegistry:
    def get_all(self):
        return [_FakeToolSchema("run_command", "client-side")]


class _FakePlanner:
    def __init__(self, plan):
        self._plan = plan

    async def generate_plan(self, **kwargs):
        return self._plan

    def store_plan(self, session_id, plan):
        pass

    def clear_plans(self, session_id):
        pass

    build_plan_update = PlanManager.build_plan_update


def _svc_plano(requires_approval: bool) -> AIService:
    step = PlanStep(
        index=0, description="Comparar os PDFs", tool_name="run_command",
        tool_arguments={"command": "shasum -a 256 a.pdf b.pdf", "working_dir": PASTA},
        requires_approval=requires_approval,
    )
    svc = object.__new__(AIService)
    svc.tools = _FakeRegistry()
    svc.planner = _FakePlanner(ExecutionPlan(goal="comparar", steps=[step]))
    svc._pending_traces = {}
    return svc


async def _despachar_plano(svc: AIService) -> list:
    decision = RoutingDecision(intent=IntentType.CLIENT_TOOL, needs_plan=True)
    return await _collect(svc._handle_client_tool(
        session_id=uuid4(), user_message="compare os pdfs", decision=decision, metadata=MAC,
    ))


@pytest.mark.asyncio
async def test_passo_de_plano_com_aprovacao_leva_a_pasta_no_card():
    responses = await _despachar_plano(_svc_plano(requires_approval=True))
    card = next(r for r in responses if r.command_request)
    esperado = f"cd {PASTA} && shasum -a 256 a.pdf b.pdf"
    assert card.command_request["command"] == esperado
    assert card.metadata["command"] == esperado


@pytest.mark.asyncio
async def test_passo_de_plano_sem_aprovacao_segue_com_working_dir_nos_argumentos():
    """Controle: o `tool_request` já leva a pasta, e o desktop a usa como cwd."""
    responses = await _despachar_plano(_svc_plano(requires_approval=False))
    pedido = next(r for r in responses if r.tool_request)
    args = json.loads(pedido.tool_request["arguments"])
    assert args["command"] == "shasum -a 256 a.pdf b.pdf"
    assert args["working_dir"] == PASTA


# ── Produtor 3: `raw_command` do classificador ──────────────────────────────


@pytest.mark.asyncio
async def test_raw_command_do_classificador_leva_a_pasta_no_card():
    svc = object.__new__(AIService)
    svc._pending_traces = {}
    decision = RoutingDecision(
        intent=IntentType.CLIENT_TOOL, tool_name="run_command",
        raw_command="ls -la", tool_arguments={"command": "ls -la", "working_dir": PASTA},
    )
    out = await _collect(svc._handle_client_tool(
        session_id=uuid4(), user_message="lista a pasta documents", decision=decision,
        metadata=MAC,
    ))
    card = next(r for r in out if r.command_request)
    assert card.command_request["command"] == f"cd {PASTA} && ls -la"
    assert card.metadata["command"] == f"cd {PASTA} && ls -la"


# ── Da aprovação à execução ─────────────────────────────────────────────────


class _Sessao:
    id = uuid4()
    user_id = None


class _Sessoes:
    async def get_or_create_session(self, **kw):
        return _Sessao()


@pytest.mark.asyncio
async def test_aprovado_o_card_o_execute_command_leva_o_mesmo_texto():
    """O desktop casa o `execute_command` com o texto aprovado: tem de chegar igual."""
    svc = object.__new__(AIService)
    svc._pending_traces = {}
    svc._pending_actuations = {}
    svc.sessions = _Sessoes()
    texto = f"cd {PASTA} && {SHASUM}"
    out = await _collect(svc.process_command_approval(
        session_id=uuid4(), command_id="c1", approved=True, command=texto,
    ))
    pedido = next(r for r in out if r.tool_request)
    assert pedido.tool_request["tool_name"] == "execute_command"
    assert json.loads(pedido.tool_request["arguments"])["command"] == texto


# ── A classe inteira ────────────────────────────────────────────────────────


def test_todo_produtor_de_card_passa_pela_pasta():
    """Um `command_request` novo sem `_comando_do_card` volta a perder a pasta.

    Conta os produtores no código; se mudar, cubra o novo produtor com um teste
    acima e atualize o número.
    """
    fonte = (Path(__file__).resolve().parents[1] / "modules/desktop/ai_service.py").read_text(
        encoding="utf-8"
    )
    produtores = len(re.findall(r"command_request=\{", fonte))
    usos = len(re.findall(r"_comando_do_card\(", fonte)) - 1  # menos a definição
    assert produtores == 3, f"{produtores} produtores de command_request: cubra o novo"
    assert usos == produtores
