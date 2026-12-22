"""Falha de comando de shell vai direto ao cérebro (docs/terminal-e-busca-local-plan.md, F1a).

Antes, um roteiro de recuperação no core adivinhava o próximo comando pelo texto do
erro: procurava o programa em flatpak/snap/dpkg (sf9m), montava `mkdir -p … && : >`
para "permissão negada" com `requires_approval=False` (yd6c), deixava o
`execute_command` de fora (y7rg) e despachava, sem conferir, o `tool_name` e o
`requires_approval` que um LLM utilitário devolvia (wcws). Agora o core não monta
comando nenhum depois de uma falha: o cérebro recebe a saída e o erro uma vez, e o
que roda sem card continua decidido no cliente.
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from modules.desktop.ai_service import AIService, AIServiceResponse
from shared.types import IntentType

ERROS = {
    "permissão negada": "ls: /private/var/root: Permission denied\n--- stdout ---\ntotal 0\n[exit 1]",
    "privacidade do Mac": "ls: /Users/x/Library/Mail: Operation not permitted\n[exit 1]",
    "programa não existe": "zsh: command not found: magick\n[exit 127]",
    "caminho não existe": "cat: /Users/x/Desktop/nao-existe.txt: No such file or directory\n[exit 1]",
    "saída não zero": "[exit 1]",
}


class _Sessoes:
    def __init__(self):
        self.mensagens: list[dict] = []

    async def add_message(self, **kw):
        self.mensagens.append(kw)

    async def get_or_create_session(self, **kw):
        return SimpleNamespace(id=kw.get("session_id"), user_id=None)


def _svc(*, shell_do_cerebro: bool = True):
    svc = object.__new__(AIService)
    svc.settings = SimpleNamespace(neo_brain_shell_enabled=shell_do_cerebro, neo_file_actuation_enabled=False)
    svc.sessions = _Sessoes()
    svc._pending_actuations = {}
    svc._pending_traces = {}
    svc._live_sessions = set()
    svc._image_capable_sessions = set()
    svc._session_registers = {}
    svc._session_disk_evidence = {}
    retomadas: list[dict] = []

    async def _retomada(session_id, **kw):
        retomadas.append(kw)
        yield AIServiceResponse(
            intent=IntentType.DIRECT_RESPONSE, session_id=session_id, message="cérebro", is_final=True,
        )

    async def _sem_llm_utilitario(*a, **kw):
        raise AssertionError("nenhum LLM utilitário decide o próximo comando")

    svc._resume_after_command = _retomada
    svc._utility_llm = _sem_llm_utilitario
    return svc, retomadas


async def _falha(svc, *, tool_name="run_command", erro="[exit 1]", comando="ls -la /private/var/root", **kw):
    return [
        r async for r in svc.process_tool_result(
            session_id=uuid4(), tool_name=tool_name, tool_call_id="t1", success=False,
            result=None, error=erro, user_message="lista essa pasta", command=comando,
            tool_arguments={"command": comando}, **kw,
        )
    ]


def _comandos_montados_pelo_core(respostas) -> list:
    return [r for r in respostas if r.tool_request or r.command_request]


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_name", ["run_command", "execute_command"])
@pytest.mark.parametrize("tipo", list(ERROS))
async def test_toda_falha_de_shell_vai_ao_cerebro_uma_vez(tool_name, tipo):
    svc, retomadas = _svc()

    respostas = await _falha(svc, tool_name=tool_name, erro=ERROS[tipo])

    assert len(retomadas) == 1, "o cérebro recebe a falha exatamente uma vez"
    assert retomadas[0]["success"] is False
    assert retomadas[0]["error"] == ERROS[tipo]
    assert retomadas[0]["pend"]["_escalated"] is True
    assert retomadas[0]["pend"]["command"] == "ls -la /private/var/root"
    assert not _comandos_montados_pelo_core(respostas), "o core não monta comando depois de uma falha"
    assert [r.message for r in respostas if r.is_final] == ["cérebro"]


@pytest.mark.asyncio
async def test_sem_shell_do_cerebro_a_falha_e_dita_sem_inventar_comando():
    svc, retomadas = _svc(shell_do_cerebro=False)

    respostas = await _falha(svc, erro=ERROS["permissão negada"])

    assert not retomadas
    assert not _comandos_montados_pelo_core(respostas)
    final = next(r for r in respostas if r.is_final)
    assert final.message.startswith("Não consegui executar `ls -la /private/var/root`.")
    assert "Permission denied" in final.message


@pytest.mark.asyncio
async def test_falha_que_ja_foi_ao_cerebro_nao_volta():
    svc, retomadas = _svc()

    respostas = await _falha(svc, erro=ERROS["programa não existe"], _escalated=True)

    assert not retomadas
    assert not _comandos_montados_pelo_core(respostas)
    assert next(r for r in respostas if r.is_final).message.startswith("Não consegui executar")


@pytest.mark.asyncio
async def test_ferramenta_nomeada_nao_vira_turno_do_cerebro():
    """Sessão 74539cf0: um 404 de catálogo não é programa sumido nem caso para o cérebro."""
    svc, retomadas = _svc()

    respostas = await _falha(
        svc, tool_name="save_generated_file", erro="Download falhou: 404 Not Found",
        comando="save_generated_file",
    )

    assert not retomadas
    assert not _comandos_montados_pelo_core(respostas)
    assert "404 Not Found" in next(r for r in respostas if r.is_final).message


def test_o_servidor_grpc_so_passa_argumentos_que_o_core_aceita():
    """Um argumento que o `process_tool_result` não aceita derruba todo resultado de
    ferramenta com TypeError, no caminho quente. Confere as chamadas do grpc_server."""
    aceitos = set(inspect.signature(AIService.process_tool_result).parameters)
    arvore = ast.parse((Path(__file__).resolve().parents[1] / "grpc_server.py").read_text(encoding="utf-8"))
    chamadas = [
        no for no in ast.walk(arvore)
        if isinstance(no, ast.Call) and getattr(no.func, "attr", None) == "process_tool_result"
    ]

    assert chamadas
    for chamada in chamadas:
        passados = {k.arg for k in chamada.keywords if k.arg}
        assert passados <= aceitos, passados - aceitos


@pytest.mark.asyncio
@pytest.mark.parametrize("do_cerebro", [False, True])
async def test_finder_fecha_turno_ao_confirmar_que_o_alvo_sumiu(do_cerebro, monkeypatch):
    svc, retomadas = _svc()
    sid = uuid4()
    caminho = "/Users/x/Documents/recibo removido.pdf"
    comando = '/usr/bin/open -R "/Users/x/Documents/recibo removido.pdf"'
    if do_cerebro:
        comando = 'cd "/Users/x/Documents" && open -R "recibo removido.pdf"'
        svc._pending_actuations[str(sid)] = {"kind": "shell", "command": comando}
    else:
        svc.settings.neo_brain_shell_enabled = False
    finais = []
    slog = SimpleNamespace(log_tool_result=lambda *a, **kw: None, log_event=lambda *a: None,
                           log_final_response=lambda texto, *a, **kw: finais.append(texto))
    monkeypatch.setattr("modules.desktop.ai_service.get_session_logger", lambda _sid: slog)

    respostas = [
        r async for r in svc.process_tool_result(
            session_id=sid, tool_name="execute_command", tool_call_id="t1", success=False,
            command="" if do_cerebro else comando,
            error=f"The file {caminho} does not exist.\n[exit 1]",
            user_message="abre o finder nesse arquivo",
        )
    ]

    assert not retomadas
    assert not _comandos_montados_pelo_core(respostas)
    assert str(sid) not in svc._pending_actuations
    assert len(respostas) == 1 and respostas[0].is_final
    assert "já não está neste caminho" in respostas[0].message
    assert caminho in respostas[0].message
    assert finais == [respostas[0].message]


@pytest.mark.asyncio
@pytest.mark.parametrize("comando", [
    'cat "/Users/x/Documents/recibo.pdf"',
    'open -R "/Users/x/Documents/outro.pdf"',
    'open "/Users/x/Documents/recibo.pdf" "/Users/x/Documents/outro.pdf"',
])
async def test_ausencia_do_alvo_do_finder_exige_um_unico_open_compativel(comando):
    svc, retomadas = _svc()
    respostas = await _falha(
        svc, comando=comando,
        erro="The file /Users/x/Documents/recibo.pdf does not exist.\n[exit 1]",
    )
    assert len(retomadas) == 1
    assert respostas[-1].message == "cérebro"
