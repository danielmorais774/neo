"""A trava de cobertura dentro do laço do cérebro (docs/cobertura-do-conjunto-plan.md §4.3).

O caso é o da session-56c09623: a pasta foi listada com `buscar_arquivos` (2 arquivos),
`ideias-cafeteria.txt` foi puxado do Mac por `request_user_file`, e nesta passada o
cérebro lê o arquivo com `file_read` e responde sem `numeros.txt`.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

import pytest

from core.cobertura.livro import Contexto
from core.files.tools import FILE_TOOLS
from modules.desktop import ai_service as mod
from modules.desktop.ai_service import (
    AIService,
    ClientActuationRequested,
    _CoberturaDoPedido,
    _EstadoDoLaco,
    _render_actuation_steps,
)
from modules.desktop.tools import DESKTOP_TOOLS
from shared import ToolCall, ToolResult
from shared.types import Message, MessageRole

from tests.test_progresso_na_retomada import _Resp, _svc

HOME = "/Users/usuario"
PASTA = f"{HOME}/Documents/neo-e2e-ajh4"
PEDIDO = "Dá uma olhada nos arquivos .txt da pasta ~/Documents/neo-e2e-ajh4 e me fala se as ideias fazem sentido"
FID = "8a7a539a-2b6b-4a57-a846-5541ce4c1f58"
RESPOSTA = "As ideias fazem sentido: cartão fidelidade e abrir às 6h30 são boas apostas."

_MESA = [t for t in [*FILE_TOOLS, *DESKTOP_TOOLS] if t.name in (
    "file_read", "request_user_file", "read_user_file", "run_command", "buscar_arquivos",
)]


def _anteriores() -> list[dict[str, Any]]:
    busca = {"status": "ok", "parcial": False, "cortes": [], "total": 2, "resultados": [
        {"caminho": f"{PASTA}/numeros.txt"}, {"caminho": f"{PASTA}/ideias-cafeteria.txt"}]}
    return [
        {"command": "buscar_arquivos", "ok": True, "output": json.dumps(busca), "error": None,
         "kind": "file", "path": "", "tool": "buscar_arquivos",
         "argumentos": {"pasta": PASTA, "tipo": "documento", "nome": "", "conteudo": "", "significado": ""}},
        {"command": f"request_user_file {PASTA}/ideias-cafeteria.txt",
         "caminho_puxado": f"{PASTA}/ideias-cafeteria.txt", "ok": True,
         "output": f"chegou 'ideias-cafeteria.txt' (file_id={FID})", "error": None},
    ]


class _Modelo:
    """Roteiro por rodada: lista de chamadas, ou um texto de resposta."""

    def __init__(self, roteiro: list[Any]) -> None:
        self.roteiro = list(roteiro)
        self.mensagens: list[list[Message]] = []
        self.mesas: list[set[str] | None] = []

    async def complete(self, *, messages, tools=None, **_kw):
        self.mensagens.append(list(messages))
        self.mesas.append({t.name for t in tools} if tools else None)
        passo = self.roteiro.pop(0) if self.roteiro else RESPOSTA
        if isinstance(passo, str) or tools is None:
            return _Resp(content=passo if isinstance(passo, str) else RESPOSTA)
        return _Resp(tool_calls=[ToolCall(id=f"c{len(self.mensagens)}_{i}", name=n, arguments=a)
                                 for i, (n, a) in enumerate(passo)])


class _Servidor:
    async def execute_tool_call(self, tc: ToolCall) -> ToolResult:
        if tc.name == "file_read":
            resultado: Any = {"content": "Ideias para a cafeteria\n1. Cartão fidelidade", "start_line": 1,
                              "end_line": 2, "has_more": False, "truncated_by_cap": False,
                              "file_id": tc.arguments.get("file_id"), "name": "ideias-cafeteria.txt"}
        else:
            resultado = {"error": f"fora do roteiro: {tc.name}"}
        return ToolResult(tool_call_id=tc.id, name=tc.name, result=resultado, execution_time=0.0)


def _cobertura(modo: str) -> _CoberturaDoPedido:
    return _CoberturaDoPedido(
        rotulo="pasta", pedido=PEDIDO, ctx=Contexto(home=HOME, prompt_chars=60000 if modo == "ligado" else 0),
        modo=modo, anteriores=_anteriores(), servidor_inicial=0,
    )


async def _laco(modelo: _Modelo, cobertura: _CoberturaDoPedido | None, estado: _EstadoDoLaco | None = None) -> str:
    svc = _svc()
    passos = _anteriores()
    return await svc._run_cognitive_tool_loop(
        provider=modelo, messages=[Message(role=MessageRole.USER, content=PEDIDO),
                                   Message(role=MessageRole.SYSTEM, content=_render_actuation_steps(passos))],
        req_model=None, model_name="m", provider_name="p", tools=_MESA, tool_executor=_Servidor(),
        slog=None, trace=None, server_steps=[], pedido=PEDIDO,
        passos_do_pedido=passos, estado_do_laco=estado or _EstadoDoLaco("t"), cobertura=cobertura,
    )


@pytest.mark.asyncio
async def test_ligada_reabre_e_pede_o_arquivo_que_faltou():
    modelo = _Modelo([[("file_read", {"file_id": FID})], RESPOSTA,
                      [("read_user_file", {"path": f"{PASTA}/numeros.txt"})]])
    estado = _EstadoDoLaco("t")
    with pytest.raises(ClientActuationRequested) as pedido_ao_mac:
        await _laco(modelo, _cobertura("ligado"), estado)
    assert pedido_ao_mac.value.tool_name == "read_user_file"
    assert pedido_ao_mac.value.arguments["path"] == f"{PASTA}/numeros.txt"
    aviso = modelo.mensagens[2][-1].content
    assert "numeros.txt" in aviso and "Ainda não leu" in aviso
    # A rodada reaberta vai só com ferramentas de leitura.
    assert modelo.mesas[2] <= {"read_user_file", "request_user_file", "run_command", "file_read"}
    assert "buscar_arquivos" not in modelo.mesas[2]
    assert estado.cobertura_marca == (True, 1)


@pytest.mark.asyncio
async def test_ligada_sem_avanco_encerra_com_o_desfecho_do_codigo():
    modelo = _Modelo([[("file_read", {"file_id": FID})], RESPOSTA, RESPOSTA])
    texto = await _laco(modelo, _cobertura("ligado"))
    assert texto.startswith(RESPOSTA)
    assert "Li 1 de 2 arquivos .txt de ~/Documents/neo-e2e-ajh4." in texto
    assert "`numeros.txt`" in texto


@pytest.mark.asyncio
async def test_resposta_que_ja_conta_a_lacuna_nao_ganha_o_desfecho():
    honesta = "Li só ideias-cafeteria.txt; não consegui abrir numeros.txt. " + RESPOSTA
    modelo = _Modelo([[("file_read", {"file_id": FID})], honesta, honesta])
    texto = await _laco(modelo, _cobertura("ligado"))
    assert texto == honesta


@pytest.mark.asyncio
async def test_sombra_so_escreve_no_diario():
    modelo = _Modelo([[("file_read", {"file_id": FID})], RESPOSTA])
    assert await _laco(modelo, _cobertura("sombra")) == RESPOSTA
    assert len(modelo.mensagens) == 2


@pytest.mark.asyncio
async def test_sem_conjunto_a_trava_nao_roda():
    modelo = _Modelo([[("file_read", {"file_id": FID})], RESPOSTA])
    assert await _laco(modelo, None) == RESPOSTA


@pytest.mark.asyncio
async def test_pergunta_ao_usuario_nao_dispara():
    pergunta = f"{mod.NEED_CLARIFICATION_SENTINEL} Qual dos dois arquivos você quer?"
    modelo = _Modelo([pergunta])
    assert await _laco(modelo, _cobertura("ligado")) == pergunta


@pytest.mark.asyncio
async def test_a_marca_de_avanco_sobrevive_a_ida_ao_mac():
    """Reabriu, foi ao Mac, voltou e respondeu de novo sem ler: não reabre outra vez."""
    estado = _EstadoDoLaco("t")
    estado.cobertura_marca = (True, 1)  # a reabertura da passada anterior
    modelo = _Modelo([[("file_read", {"file_id": FID})], RESPOSTA])
    texto = await _laco(modelo, _cobertura("ligado"), estado)
    assert len(modelo.mensagens) == 2 and "Li 1 de 2" in texto


def test_render_mantem_a_leitura_do_item_fora_da_janela():
    passos = [{"command": f"cd {PASTA} && ls", "ok": True, "output": "a.txt\nb.txt", "tool": "run_command"},
              {"command": f"cat {PASTA}/a.txt", "ok": True, "output": "CONTEUDO-A", "tool": "run_command"}]
    passos += [{"command": f"echo {n}", "ok": True, "output": str(n), "tool": "run_command"} for n in range(7)]
    sem = _render_actuation_steps(passos)
    assert "CONTEUDO-A" not in sem
    com = _render_actuation_steps(passos, manter={1: 10})
    assert "CONTEUDO-A" in com and "### Passo 2:" in com
    assert "As saídas dos passos 1, 3 já foram usadas" in com


@pytest.mark.asyncio
async def test_orcamento_esgotado_responde_com_o_que_leu_e_o_desfecho(monkeypatch):
    nomes = [f"f{n:02d}.txt" for n in range(30)]
    passos = [{"command": f"cd {PASTA} && ls", "ok": True, "output": "\n".join(nomes), "tool": "run_command"}]
    passos += [{"command": f"read_user_file {PASTA}/{n} (linhas 1–1 de 1)", "ok": True, "kind": "file_read",
                "path": f"{PASTA}/{n}", "tool": "read_user_file", "output": f"status=ok\nconteudo de {n}"}
               for n in nomes[:11]]
    svc = _svc()
    mostrados: list[str] = []

    async def _formatar(_pedido, _comandos, blocos, **_kw):
        mostrados.append(blocos)
        return "Resumo dos arquivos."

    monkeypatch.setattr(svc, "_format_tool_result", _formatar, raising=False)
    cob = _CoberturaDoPedido(rotulo="pasta", pedido=PEDIDO.replace("neo-e2e-ajh4", "neo-e2e-ajh4"),
                             ctx=Contexto(home=HOME, prompt_chars=60000), modo="ligado", anteriores=passos)
    respostas = [r async for r in svc._answer_from_steps(
        uuid4(), PEDIDO, passos, motivo="teto", slog=None, cobertura=cob, orcamento_esgotado=True)]
    final = next(r.message for r in respostas if r.is_final)
    assert final.startswith("Resumo dos arquivos.")
    assert "Li 11 de 30" in final and "limite de leituras" in final
    assert all(n in final for n in nomes[11:])
    # As 11 leituras chegaram ao prompt da resposta, não só as 6 últimas.
    assert all(f"conteudo de {n}" in mostrados[0] for n in nomes[:11])


@pytest.mark.asyncio
async def test_trava_de_pasta_so_com_o_mac_na_mesa():
    """Sessão filha e agenda rodam sem ninguém na frente: a trava de pasta não teria como ler."""
    svc = _svc()
    com_mac = {"home_dir": HOME, "client_tools": json.dumps(["read_user_file", "buscar_arquivos"])}

    async def cobertura(metadata):
        return await svc._cobertura_do_pedido("pasta", pedido=PEDIDO, metadata=metadata, user_id=None, anteriores=[])

    assert (await cobertura(com_mac)) is not None
    assert (await cobertura({**com_mac, "unattended": True})) is None
    assert (await cobertura({"home_dir": HOME, "client": "neo-bot-step"})) is None


def test_rotulo_vem_do_estado_do_turno_na_retomada_depois_do_plano():
    """E2E 52832497: o classificador rotulou `pasta` e mandou um plano ao Mac; o cérebro
    entrou pela retomada, com uma decisão nova sem o rótulo, e a trava não montou o livro."""
    from shared.types import IntentType, RoutingDecision

    svc = _svc()
    md = {"_operation_turn_id": "t1"}
    svc._guardar_estado_do_turno("s1", md, contexto_indice=None, conjunto="pasta")
    retomada = RoutingDecision(intent=IntentType.DIRECT_RESPONSE, confidence=1.0, explanation="retomada")
    assert svc._rotulo_do_conjunto("s1", md, retomada) == "pasta"
    assert svc._rotulo_do_conjunto("s1", md, None) == "pasta"
    # Outro turno da mesma sessão não herda o rótulo.
    assert svc._rotulo_do_conjunto("s1", {"_operation_turn_id": "t2"}, None) is None
