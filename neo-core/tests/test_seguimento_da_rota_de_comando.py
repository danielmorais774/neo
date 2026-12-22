"""Seguimento da rota de comando do classificador (fai_20261208_dcc4).

Depois do comando do classificador, um LLM utilitário decide se falta mais um
comando (`_check_followup_needed`). A cadeia levava só o contador: o verificador via
o último comando, nada barrava um comando que já tinha rodado, e a resposta final
lia só a última saída. Na sessão e1b9c8c2 ("dá uma olhada nos .txt da pasta … e me
diz se as ideias fazem sentido") o `ls` virou `cat a b` e depois o MESMO `cat a b`.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from modules.desktop.ai_service import (
    AIService,
    AIServiceResponse,
    _cadeia_para_resposta,
    _passo_do_seguimento,
    _seguimento_repetido,
)
from shared.types import IntentType

PEDIDO = "Dá uma olhada nos arquivos .txt da pasta ~/teste e me diz se as ideias fazem sentido"
LS = "ls -la ~/teste | grep '\\.txt$'"
SAIDA_LS = "-rw-r--r-- 1 x staff 311 ideias.txt\n-rw-r--r-- 1 x staff 251 numeros.txt"
CAT = "cat /Users/x/teste/ideias.txt /Users/x/teste/numeros.txt"
SAIDA_CAT = "1. Cartão fidelidade\n2. Abrir às 6h30\n06h30-08h: 40 pessoas"


class _Sessoes:
    def __init__(self):
        self.mensagens: list[dict] = []

    async def add_message(self, **kw):
        self.mensagens.append(kw)

    async def get_or_create_session(self, **kw):
        return SimpleNamespace(id=kw.get("session_id"), user_id=None)

    async def get_history(self, *a, **kw):
        return []


def _svc(proximo: str | None):
    """Serviço com o verificador e o formatador falsos; `proximo` é o comando que o verificador pede."""
    svc = object.__new__(AIService)
    svc.settings = SimpleNamespace(neo_brain_shell_enabled=True, neo_file_actuation_enabled=False)
    svc.sessions = _Sessoes()
    svc._pending_actuations = {}
    svc._pending_traces = {}
    svc._live_sessions = set()
    svc._image_capable_sessions = set()
    svc._session_registers = {}
    svc._session_disk_evidence = {}
    chamadas: dict[str, list] = {"verificador": [], "formatador": [], "cerebro": []}

    async def _verificador(**kw):
        chamadas["verificador"].append(kw)
        if proximo is None:
            return {"needed": False}
        return {"needed": True, "command": proximo, "explanation": "lendo os arquivos"}

    async def _formatador(user_message, command, output, **kw):
        chamadas["formatador"].append({"command": command, "output": output})
        return "resposta"

    async def _cerebro(session_id, **kw):
        chamadas["cerebro"].append(kw)
        yield AIServiceResponse(
            intent=IntentType.DIRECT_RESPONSE, session_id=session_id, message="cérebro", is_final=True,
        )

    svc._check_followup_needed = _verificador
    svc._format_tool_result = _formatador
    svc._resume_after_command = _cerebro
    return svc, chamadas


async def _resultado(svc, *, comando, saida=None, erro=None, passos=None, contagem=0):
    return [
        r async for r in svc.process_tool_result(
            session_id=uuid4(), tool_name="run_command", tool_call_id="t1",
            success=erro is None, result=saida, error=erro, user_message=PEDIDO,
            command=comando, tool_arguments={"command": comando},
            _followup_count=contagem, _followup_steps=passos,
        )
    ]


def test_passo_que_ja_rodou_na_cadeia_e_repeticao():
    passos = [_passo_do_seguimento(LS, SAIDA_LS), _passo_do_seguimento(CAT, SAIDA_CAT)]
    assert _seguimento_repetido(passos, CAT)
    assert _seguimento_repetido(passos, "cat  /Users/x/teste/ideias.txt   /Users/x/teste/numeros.txt")
    assert not _seguimento_repetido(passos, "cat /Users/x/teste/outro.txt")
    assert not _seguimento_repetido(passos, "wc -l /Users/x/teste/ideias.txt")


def test_resposta_le_todos_os_passos():
    assert _cadeia_para_resposta([], CAT, SAIDA_CAT) == (CAT, SAIDA_CAT)
    comando, saida = _cadeia_para_resposta([_passo_do_seguimento(LS, SAIDA_LS)], CAT, SAIDA_CAT)
    assert comando == f"{LS}; {CAT}"
    assert saida.index(f"$ {LS}") < saida.index("ideias.txt") < saida.index(f"$ {CAT}") < saida.index("40 pessoas")


@pytest.mark.asyncio
async def test_seguimento_leva_os_passos_e_nao_formata_resposta_descartada():
    svc, chamadas = _svc(proximo=CAT)

    respostas = await _resultado(svc, comando=LS, saida=SAIDA_LS)

    pedido = next(r for r in respostas if r.tool_request)
    assert '"command": "' + CAT.replace('"', '\\"') + '"' in pedido.tool_request["arguments"]
    assert [p["command"] for p in pedido.metadata["_followup_steps"]] == [LS]
    assert pedido.metadata["_followup_count"] == 1
    assert not chamadas["formatador"], "com passo seguinte, a resposta formatada seria descartada"
    assert not any(r.is_final for r in respostas)


@pytest.mark.asyncio
async def test_comando_que_ja_rodou_na_cadeia_nao_roda_de_novo():
    """O caso da e1b9c8c2: depois do `cat`, o verificador pede o mesmo `cat`."""
    svc, chamadas = _svc(proximo=CAT)

    respostas = await _resultado(
        svc, comando=CAT, saida=SAIDA_CAT, passos=[_passo_do_seguimento(LS, SAIDA_LS)], contagem=1,
    )

    assert not [r for r in respostas if r.tool_request or r.command_request]
    assert [p["command"] for p in chamadas["verificador"][0]["anteriores"]] == [LS]
    assert len(chamadas["formatador"]) == 1
    lido = chamadas["formatador"][0]["output"]
    assert "ideias.txt" in lido and "40 pessoas" in lido, "a resposta lê o ls e o cat"
    assert [r.message for r in respostas if r.is_final] == ["resposta"]


@pytest.mark.asyncio
async def test_falha_de_um_passo_vai_ao_cerebro_com_os_passos_ja_rodados():
    svc, chamadas = _svc(proximo=None)
    ls = _passo_do_seguimento(LS, SAIDA_LS)

    await _resultado(svc, comando=CAT, erro="cat: x: No such file or directory\n[exit 1]", passos=[ls], contagem=1)

    assert len(chamadas["cerebro"]) == 1
    assert chamadas["cerebro"][0]["pend"]["steps"] == [ls]
