"""Alcance conferido antes do efeito (docs/alcance-e-memoria-do-agente-plan.md, C4).

Session-ff2477c3 e session-134ed20c (28/11): ``browser_local_task`` com
``file:///Users/usuario/…/plano.md`` virou job, avisou o Daniel com popup e só morreu
no 1º passo do driver ("só navego para http(s)"). Aqui a recusa vem no portão,
antes de o executor criar qualquer coisa — em sombra também, porque é capacidade,
não permissão.
"""

from __future__ import annotations

import pytest

from core.authority import ExecutorComPortao
from core.authority.gate import gate_tool_call
from shared import ToolCall, ToolResult
from shared.alcance import MAC, SANDBOX, fora_do_alcance, lugar_do_caminho

_PLANO = "file:///Users/usuario/Documents/projects/neo/neo-core/docs/bots-sessao-filha-plan.md"


def test_lugar_do_caminho():
    assert lugar_do_caminho("/Users/usuario/Documents/x.md") == MAC
    assert lugar_do_caminho("~/Downloads/a.pdf") == MAC
    assert lugar_do_caminho(_PLANO) == MAC
    assert lugar_do_caminho("/workspace/files/a.csv") == SANDBOX
    assert lugar_do_caminho("/etc/hosts") == "desconhecido"


@pytest.mark.parametrize("tool,args", [
    ("browser_local_task", {"task": f"Leia o arquivo local {_PLANO} e transcreva o §4.2"}),
    ("browser_local_task", {"task": "ler", "start_url": _PLANO}),
    ("browser_task", {"task": f"abra {_PLANO}"}),
    ("web_fetch", {"url": _PLANO}),
    ("browser_local_task", {"task": "ler", "context": {"links": [_PLANO]}}),
])
def test_alvo_file_fica_fora(tool, args):
    fora = fora_do_alcance(tool, args)
    assert fora is not None
    motivo, saida = fora
    assert "file://" in motivo
    # A recusa ensina o caminho que alcança, em vez de deixar o modelo improvisar.
    assert "zion_get" in saida and "read_user_file" in saida


@pytest.mark.parametrize("tool,args", [
    ("browser_local_task", {"task": "ver a cotação do dólar", "start_url": "https://www.google.com"}),
    # O navegador do Mac abre o localhost do Mac (12 jobs legítimos no corpus).
    ("browser_local_task", {"task": "testa o app", "start_url": "http://localhost:5173"}),
    # Caminho do disco como DESTINO não é alvo.
    ("browser_local_task", {"task": "baixa o PDF da prefeitura e salva em ~/Downloads/boletos"}),
    ("web_fetch", {"url": "https://exemplo.com/a.pdf"}),
    # Ferramenta fora da tabela não é conferida.
    ("neo_bash", {"command": "cat file:///x"}),
])
def test_alvo_alcancavel_passa(tool, args):
    assert fora_do_alcance(tool, args) is None


@pytest.mark.asyncio
async def test_portao_recusa_em_sombra_e_o_executor_nem_e_chamado(monkeypatch):
    monkeypatch.setenv("NEO_RELEASE_GATE_MODE", "shadow")
    decisao = await gate_tool_call("browser_local_task", {"task": f"abra {_PLANO}"})
    assert decisao.blocked
    assert "não roda neste turno" in decisao.mensagem()
    assert "read_user_file" in decisao.mensagem()

    chamadas: list[str] = []

    class _Jobs:
        async def execute_tool_call(self, tc: ToolCall) -> ToolResult:
            chamadas.append(tc.name)
            return ToolResult(tool_call_id=tc.id, name=tc.name, result={"ok": True, "job_id": "x"}, execution_time=0)

    ex = ExecutorComPortao(_Jobs(), rotulo="jobs")
    tr = await ex.execute_tool_call(ToolCall(name="browser_local_task", arguments={"task": "ler", "start_url": _PLANO}))
    assert chamadas == []
    assert tr.error and "file://" in tr.error
