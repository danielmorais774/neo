"""O turno seguinte enxerga o que o turno anterior fez no Mac (fai_20261210_q4kn).

Diário 299bb824 (10/12): "pesquisa em um arquivo pdf que tem <número> esse numero
nele" foi ao Mac com `buscar_arquivos` e achou 1 PDF numa varredura parcial. A
resposta foi salva só com a prosa: a retomada depois do Mac começa com o
``tool_trace`` vazio, e os passos do Mac (e o que o servidor leu antes deles) não
entravam no registro salvo. No turno seguinte ("qual a diferença entre esses dois
arquivos?") o cérebro não sabia o que tinha sido buscado nem quantos vieram, e foi
procurar o achado no histórico de conversas três vezes.

Classe: toda resposta que encerra um turno com passos (a final, a pergunta de
esclarecimento e as paradas no meio da ida ao Mac) leva o registro do turno
inteiro, e a nota do turno seguinte mostra os passos mais recentes.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from core.session.session_manager import PersistentSessionManager, _render_tool_trace_note
from modules.desktop import ai_service as mod
from modules.desktop.ai_service import AIService
from modules.desktop.tools import DESKTOP_TOOLS
from shared import ToolCall
from shared.config import Settings
from shared.types import IntentType, RoutingDecision
from tests.test_cognitive_fim_das_rodadas import _Executor, _Provider, _Resp

#: A saída real do Mac no diário 299bb824 (número do documento trocado).
SAIDA_DA_BUSCA = json.dumps({
    "cortes": ["documentos_sem_texto_extraivel", "tempo"], "motor": "varredura_local", "parcial": True,
    "resultados": [{
        "caminho": "/Users/x/Downloads/ExibirDAS-24112026_153237_09_2026.pdf",
        "modificado": "2026-11-24T18:32:37Z", "tamanho": 161298, "tipo": "pdf",
        "trecho": "00.00.00000.0000000-0 Pagar este documento até",
    }],
    "status": "ok", "total": 1,
}, ensure_ascii=False, separators=(",", ":"))

PASSO_DA_BUSCA = {
    "command": "buscar_arquivos", "ok": True, "output": SAIDA_DA_BUSCA, "error": None,
    "kind": "file", "path": "", "tool": "buscar_arquivos",
    "argumentos": {"nome": "", "conteudo": "00.00.00000.0000000-0", "tipo": "pdf", "pasta": "", "significado": ""},
}


# ── a saída do Mac, compacta ─────────────────────────────────────────────────


def test_saida_da_busca_poe_status_e_total_antes_da_lista_e_corta_no_teto():
    """Cortar o JSON cru no teto perdia `status` e `total`, que vêm no fim."""
    muitos = json.loads(SAIDA_DA_BUSCA)
    muitos["resultados"] = muitos["resultados"] * 20
    muitos["total"] = 20

    saida = mod._compactar_saida(json.dumps(muitos, ensure_ascii=False), 300)

    assert len(saida) <= 300 and saida.endswith("…")
    assert saida.startswith('cortes=["documentos_sem_texto_extraivel", "tempo"]; motor=varredura_local; parcial=true')
    assert "status=ok; total=20" in saida
    assert "resultados (20): caminho=/Users/x/Downloads/ExibirDAS-24112026_153237_09_2026.pdf" in saida


def test_saida_de_comando_vai_como_veio_ate_o_teto():
    texto = "a.pdf\nb.pdf\n" + "c.pdf\n" * 200
    saida = mod._compactar_saida(texto, 120)
    assert saida.startswith("a.pdf\nb.pdf\nc.pdf") and len(saida) == 120


def test_registro_dos_passos_na_ordem_com_mac_e_servidor():
    servidor = {
        "kind": "servidor", "tool": "conversation_recall", "command": "conversation_recall {}", "ok": True,
        "output": "bloco grande", "registro": {"tool": "conversation_recall", "ok": True, "summary": "3 conversas"},
    }
    antigo = {"kind": "servidor", "tool": "wm_read", "command": "wm_read {}", "ok": True, "output": "x"}
    falhou = {"command": "ls ~/Nada", "ok": False, "output": "", "error": "No such file", "tool": "run_command"}

    registro = mod._registro_dos_passos([servidor, antigo, PASSO_DA_BUSCA, falhou])

    assert [e["tool"] for e in registro] == ["conversation_recall", "buscar_arquivos", "run_command"]
    assert registro[0] == servidor["registro"]
    busca = registro[1]
    assert busca["no_mac"] and busca["ok"]
    assert busca["argumentos"] == '{"conteudo": "00.00.00000.0000000-0", "tipo": "pdf"}'
    assert "parcial=true" in busca["saida"] and "total=1" in busca["saida"]
    assert registro[2] == {
        "tool": "run_command", "ok": False, "no_mac": True, "chamada": "ls ~/Nada", "error": "No such file",
    }


# ── a nota do turno seguinte ─────────────────────────────────────────────────


def test_nota_mostra_o_passo_do_mac_com_o_que_foi_pedido_e_o_que_voltou():
    nota = _render_tool_trace_note(mod._metadata_do_registro([PASSO_DA_BUSCA]))
    linha = next(linha for linha in nota.splitlines() if "no Mac" in linha)
    assert linha.startswith('- buscar_arquivos no Mac: `buscar_arquivos` {"conteudo": "00.00.00000.0000000-0"')
    assert "parcial=true" in linha and "total=1" in linha and "ExibirDAS-24112026_153237_09_2026.pdf" in linha


def test_nota_fica_com_os_passos_mais_recentes_e_conta_os_de_antes():
    trace = [{"tool": f"t{i}", "ok": True, "summary": f"passo {i}"} for i in range(12)]
    nota = _render_tool_trace_note({"tool_trace": trace})
    assert "(+4 passo(s) antes destes neste turno, não listados)" in nota
    assert "- t11: passo 11" in nota and "- t3: passo 3" not in nota


def test_nota_respeita_o_teto_mantendo_o_mais_recente():
    trace = [{"tool": f"t{i}", "ok": True, "summary": "x" * 110} for i in range(8)]
    trace.append({"tool": "buscar_arquivos", "no_mac": True, "ok": True, "chamada": "buscar_arquivos", "saida": "y" * 480})
    nota = _render_tool_trace_note({"tool_trace": trace, "files": [{"name": "a.pdf", "file_id": "f1"}]})
    assert len(nota) <= 1600
    assert "buscar_arquivos no Mac" in nota and "entregue ao usuário: 'a.pdf'" in nota
    assert "passo(s) antes destes" in nota


# ── o ciclo: servidor → Mac → retomada → próximo turno ───────────────────────


def _servico():
    svc = AIService.__new__(AIService)
    svc.settings = Settings(
        cognitive_tools_enabled=True, cognitive_stream_enabled=False, workbench_enabled=False,
    )
    svc.pks = svc.preferences = svc.skill_library = svc.db = svc.context_selector = svc.schedule_service = None
    svc.sessions = SimpleNamespace(add_message=AsyncMock(), recover_context=AsyncMock(return_value=[]))
    svc.agent = SimpleNamespace(tool_executor=None)
    svc._build_legacy_prompt = AsyncMock(return_value="Responda a partir das ferramentas.")
    svc._build_home_assistant_context_note = AsyncMock(return_value=None)
    svc._client_brain = AsyncMock(return_value=("teste", "m"))
    svc._with_composition_tools = lambda ex, **_: ex
    svc._com_busca_por_item = lambda ex, **_: ([], ex)
    svc._fresh_image_attachments = AsyncMock(return_value={})
    svc._verify_promise_continuation = AsyncMock(return_value=None)
    svc._spawn_bg = lambda coro, **_: coro.close()
    return svc


async def _turno(svc, monkeypatch, provider, executor, tools, *, passos=None, esclarecer=False):
    svc.llm = SimpleNamespace(get_provider=lambda _: provider)
    monkeypatch.setattr(mod, "CognitiveReadExecutor", lambda **_: executor)
    monkeypatch.setattr(mod, "cognitive_tools_for", lambda _: tools)
    decisao = RoutingDecision(intent=IntentType.DIRECT_RESPONSE, needs_memory=False)
    return [
        r async for r in svc._handle_direct_response(
            uuid4(), "pesquisa em um arquivo pdf que tem esse numero nele", [], decisao,
            metadata={"client_tools": json.dumps(["buscar_arquivos"])},
            allow_clarification=esclarecer, _actuation_steps=passos,
        )
    ]


@pytest.mark.asyncio
async def test_o_que_o_servidor_leu_antes_do_mac_e_a_ida_ao_mac_chegam_ao_turno_seguinte(monkeypatch):
    from core.cognitive import cognitive_tools_for

    recall = next(t for t in cognitive_tools_for(uuid4()) if t.name == "conversation_recall")
    busca = next(t for t in DESKTOP_TOOLS if t.name == "buscar_arquivos")
    svc = _servico()
    estacionou: dict = {}

    async def _estaciona(car, **kw):
        estacionou.update(tool=car.tool_name, steps=kw["steps"])
        return
        yield  # noqa: unreachable — gerador vazio

    svc._emit_client_actuation = _estaciona

    # Passada 1: o servidor lê o histórico, depois o cérebro vai ao Mac.
    await _turno(svc, monkeypatch, _Provider([
        _Resp(tool_calls=[ToolCall(name="conversation_recall", arguments={"query": "pdf"})]),
        _Resp(tool_calls=[ToolCall(name="buscar_arquivos", arguments={"conteudo": "00.00", "tipo": "pdf"})]),
    ]), _Executor({"resumo": "nenhuma conversa"}), [recall, busca])

    assert estacionou["tool"] == "buscar_arquivos"
    assert estacionou["steps"][-1]["registro"]["tool"] == "conversation_recall"
    svc.sessions.add_message.assert_not_awaited()

    # Retomada: o passo do Mac entra e o cérebro responde.
    await _turno(svc, monkeypatch, _Provider([_Resp(content="Achei um PDF com esse número.")]),
                 _Executor(), [recall, busca], passos=[*estacionou["steps"], PASSO_DA_BUSCA])

    meta = svc.sessions.add_message.await_args.kwargs["metadata"]
    assert [e["tool"] for e in meta["tool_trace"]] == ["conversation_recall", "buscar_arquivos"]

    # Turno seguinte: o histórico traz a nota logo depois da resposta.
    gerente = PersistentSessionManager.__new__(PersistentSessionManager)
    historico = gerente._render_history([
        {"role": "user", "content": "pesquisa em um arquivo pdf"},
        {"role": "assistant", "content": "Achei um PDF com esse número.", "extra_metadata": meta},
    ])
    nota = historico[-1]["tool_note"]
    assert "conversation_recall" in nota
    assert "buscar_arquivos no Mac" in nota and "total=1" in nota and "parcial=true" in nota


@pytest.mark.asyncio
async def test_pergunta_de_esclarecimento_tambem_leva_o_registro(monkeypatch):
    """Na 299bb824 a pergunta "Quais dois arquivos?" foi salva sem registro nenhum."""
    svc = _servico()
    await _turno(svc, monkeypatch, _Provider([_Resp(content="[[NEED_CLARIFICATION]] Quais dois arquivos?")]),
                 _Executor(), [], passos=[PASSO_DA_BUSCA], esclarecer=True)

    kwargs = svc.sessions.add_message.await_args.kwargs
    assert kwargs["content"] == "Quais dois arquivos?"
    assert kwargs["metadata"]["tool_trace"][0]["tool"] == "buscar_arquivos"


@pytest.mark.asyncio
async def test_resposta_com_o_que_o_turno_ja_tinha_tambem_leva_o_registro():
    """E2E f960b3a4: o `find` rodou no Mac, a guarda de repetição barrou o segundo
    comando e a resposta ("Há 92 arquivos PDF") saiu por `_answer_from_steps`, que
    gravava sem registro nenhum."""
    svc = _servico()
    svc.sessions.get_history = AsyncMock(return_value=[])
    svc._live_sessions, svc._image_capable_sessions, svc._session_registers = set(), set(), {}
    svc._format_tool_result = AsyncMock(return_value="Há 3 arquivos PDF na pasta Downloads.")
    comando = "find '/Users/x/Downloads' -type f -iname '*.pdf' -print"
    passos = [{"command": comando, "ok": True, "output": "a.pdf\nb.pdf\nc.pdf", "error": None, "tool": "run_command"}]

    respostas = [r async for r in svc._answer_from_steps(uuid4(), "quantos pdf?", passos, motivo="repetição", slog=None)]

    assert respostas[-1].message == "Há 3 arquivos PDF na pasta Downloads."
    trace = svc.sessions.add_message.await_args.kwargs["metadata"]["tool_trace"]
    assert trace == [{
        "tool": "run_command", "ok": True, "no_mac": True, "chamada": comando, "saida": "a.pdf\nb.pdf\nc.pdf",
    }]


@pytest.mark.asyncio
async def test_turno_sem_passo_nenhum_salva_como_antes(monkeypatch):
    svc = _servico()
    await _turno(svc, monkeypatch, _Provider([_Resp(content="Oi!")]), _Executor(), [])
    assert svc.sessions.add_message.await_args.kwargs["metadata"] is None
