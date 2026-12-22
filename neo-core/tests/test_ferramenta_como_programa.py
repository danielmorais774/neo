"""Ferramenta do Neo não é programa de shell (fai_20261208_rkf7)."""

import ast
import json
from pathlib import Path

import pytest

from core.planning.plan_manager import ExecutionPlan, PlanManager, PlanStep
from core.router.intent_router import IntentRouter
from core.tools.como_comando import ferramenta_como_programa, nomes_de_ferramenta
from modules.desktop.ai_service import _dispatch_would_hang
from shared.types import IntentType, RoutingDecision

_INCIDENTE = (
    'wm_read /private/tmp/x/ficha.txt && wm_read /private/tmp/x/ficha.txt '
    '&& cat /private/tmp/x/ficha.txt | grep "código"'
)


@pytest.mark.parametrize(("comando", "nome"), [
    (_INCIDENTE, "wm_read"),
    ("web_fetch --url https://example.com/", "web_fetch"),
    ("wm_read note=sessao-574be623 full=false", "wm_read"),
    ("cd /tmp; search_pks 'x'", "search_pks"),
    ("ls | file_read -", "file_read"),
    ("LANG=C sudo -E data_list", "data_list"),
    ("ls\nschedule_list", "schedule_list"),
    ("if true; then fin_balances; fi", "fin_balances"),
    ("echo $(conversation_recall x)", "conversation_recall"),
])
def test_ferramenta_na_posicao_de_programa(comando, nome):
    assert ferramenta_como_programa(comando) == nome


@pytest.mark.parametrize("comando", [
    None,
    "",
    "cat ficha.txt",
    "grep -rn wm_read .",
    "echo 'wm_read x && web_fetch y'",
    "python3 -c \"import m\nm.web_fetch()\"",
    "cat > a.md <<'EOF'\nweb_fetch --url x\nEOF",
    "./web_fetch.sh",
    "/usr/local/bin/web_fetch",
    "system_profiler SPHardwareDataType",
    "# wm_read\nls",
    "echo 'aspa sem fechar",
])
def test_nome_como_texto_ou_outro_programa_passa(comando):
    assert ferramenta_como_programa(comando) is None


def test_catalogo_cobre_toda_tool_declarada():
    raiz = Path(__file__).resolve().parents[1]
    declaradas = {
        k.value.value
        for pasta in ("core", "modules")
        for arquivo in (raiz / pasta).rglob("*.py")
        for no in ast.walk(ast.parse(arquivo.read_text()))
        if isinstance(no, ast.Call) and getattr(no.func, "id", "") == "ToolSchema"
        for k in no.keywords
        if k.arg == "name" and isinstance(k.value, ast.Constant)
    }
    assert not {n for n in declaradas if "_" in n} - nomes_de_ferramenta()


def test_router_devolve_ao_cognitivo():
    decisao = RoutingDecision(
        intent=IntentType.CLIENT_TOOL, confidence=1.0, tool_name="run_command",
        tool_arguments={}, raw_command=_INCIDENTE, needs_plan=True,
    )
    saida = IntentRouter._reject_tool_as_program(decisao)
    assert saida.intent is IntentType.DIRECT_RESPONSE
    assert saida.raw_command is None and not saida.needs_plan


def test_router_nao_toca_comando_de_verdade():
    decisao = RoutingDecision(
        intent=IntentType.CLIENT_TOOL, confidence=1.0, tool_name="run_command",
        raw_command="df -h",
    )
    assert IntentRouter._reject_tool_as_program(decisao).raw_command == "df -h"


def test_plano_com_ferramenta_como_programa_e_reprovado():
    plano = ExecutionPlan(goal="x", steps=[PlanStep(
        index=0, description="ler", tool_name="run_command",
        tool_arguments={"command": "web_fetch --url https://example.com/"},
    )])
    assert PlanManager._validate_plan(None, plano) is False


def test_passo_refinado_nao_e_despachado():
    assert _dispatch_would_hang("run_command", {"command": "wm_read x"})
    assert not _dispatch_would_hang("run_command", {"command": "cat x"})


@pytest.mark.asyncio
async def test_cerebro_nao_manda_ferramenta_ao_mac():
    from tests.test_progresso_na_retomada import _cmd, _replay

    medida, _, modelo = await _replay(
        [[_cmd("web_fetch --url https://example.com/")], [_cmd("cat /tmp/ficha.txt")]],
        {"cat /tmp/ficha.txt": "código X"}, pedido="lê a página e a ficha", nome="como programa",
    )
    assert medida.comandos == ["cat /tmp/ficha.txt"]
