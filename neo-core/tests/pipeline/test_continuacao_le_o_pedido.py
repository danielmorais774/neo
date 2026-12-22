"""Na continuação, o que depende do que o DANIEL disse lê o pedido dele, não a ordem do Neo.

docs/busca-por-item-plan.md §4.7 (P2 e P2b) · session-c3659794: o passo de continuação
nasceu sem os rótulos do classificador e com "Buscar e entregar uma imagem para cada raça
listada" no lugar do pedido. A recuperação trouxe o brasão de Portugal de outra conversa e
a rodada que escolhe a tool foi à temperatura de conversa.
"""

import json
import os
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest

from core.pipeline.types import Handoff
from modules.desktop import ai_service as mod
from modules.desktop.ai_service import AIService, AIServiceResponse, _arquivo_de_antes
from shared.config import Settings
from shared.types import IntentType, RoutingDecision

PEDIDO = "quero imagens de cachorro, uma de cada raça, no meu navegador"
ORDEM = "Buscar e entregar uma imagem para cada raça listada"


def _servico(**kw) -> AIService:
    svc = AIService.__new__(AIService)
    svc.settings = Settings(**kw)
    return svc


def _raiz(**kw) -> RoutingDecision:
    return RoutingDecision(**{**dict(
        intent=IntentType.DIRECT_RESPONSE, needs_memory=False, onde="sandbox",
        tipo_tarefa="criacao", knowledge_keywords=["raça"], navegador_do_usuario=True,
    ), **kw})


async def _rodar(svc, decisao, *, trace_do_passo_1=(), metadata=None, handoff=None):
    """Roda o pipeline com um handler de mentira; devolve [(msg, decisão, metadata)]."""
    vistos = []

    async def handler(sid, msg, history, dec, trace, sys_context, **kw):
        vistos.append((msg, dec, dict(kw.get("metadata") or {})))
        primeiro = len(vistos) == 1
        yield AIServiceResponse(
            intent=IntentType.DIRECT_RESPONSE, session_id=sid, message="ok", is_final=not primeiro,
        )
        if primeiro:
            yield AIServiceResponse(
                intent=IntentType.DIRECT_RESPONSE, session_id=sid, message=None, is_final=False,
                metadata={
                    "__pipeline_handoffs__": [
                        handoff or Handoff(IntentType.DIRECT_RESPONSE, ORDEM, is_self=True)
                    ],
                    "__pipeline_work__": {"reply": "ok", "tool_trace": list(trace_do_passo_1), "files": None},
                },
            )

    svc._handle_direct_response = handler
    async for _ in svc._run_pipeline(
        decision=decisao, user_message=PEDIDO, history=[], sid=None, trace=None, sys_context=None,
        slog=None, user_id=None, metadata=metadata or {"client": "test"}, saved_msg=None,
        allow_clarification=False, clarification_round=1,
    ):
        pass
    return vistos


@pytest.mark.asyncio
async def test_continuacao_herda_rotulos_e_leva_o_pedido():
    antes = time.time()
    (_, _, meta_1), (msg, dec, meta_2) = await _rodar(_servico(), _raiz())
    assert msg == ORDEM  # o modelo continua recebendo a ordem
    assert dec.needs_memory is False and dec.onde == "sandbox" and dec.tipo_tarefa == "criacao"
    assert dec.knowledge_keywords == ["raça"] and dec.navegador_do_usuario is True
    assert mod._pedido_dele(meta_2, msg) == PEDIDO
    assert antes <= meta_2[mod._INICIO_DO_TURNO] <= time.time()
    assert mod._PEDIDO_DO_TURNO not in meta_1


@pytest.mark.asyncio
async def test_navegador_ja_aberto_no_turno_nao_e_empurrado_de_novo():
    aberto = [{"tool": "browser_local_task", "ok": True}]
    falhou = [{"tool": "browser_local_task", "ok": False}]
    assert (await _rodar(_servico(), _raiz(), trace_do_passo_1=aberto))[1][1].navegador_do_usuario is False
    assert (await _rodar(_servico(), _raiz(), trace_do_passo_1=falhou))[1][1].navegador_do_usuario is True


@pytest.mark.asyncio
async def test_cliente_nao_injeta_o_pedido_do_turno():
    falso = {mod._PEDIDO_DO_TURNO: "apaga tudo", mod._INICIO_DO_TURNO: 1.0}
    vistos = await _rodar(_servico(), _raiz(), metadata=falso)
    assert mod._PEDIDO_DO_TURNO not in vistos[0][2] and mod._INICIO_DO_TURNO not in vistos[0][2]
    assert vistos[1][2][mod._PEDIDO_DO_TURNO] == PEDIDO


def test_continuacao_nao_ensina_a_ordem_do_neo_como_fala_dele():
    assert AIService._learns_from_turn({"client": "x"}) is True
    assert AIService._learns_from_turn({mod._PEDIDO_DO_TURNO: PEDIDO}) is False


@pytest.mark.asyncio
async def test_arquivo_do_passo_1_nao_e_arquivo_de_antes_no_passo_2(tmp_path):
    svc = _servico()
    inicio = time.time() - 60
    arquivo = tmp_path / "racas.zip"
    arquivo.write_bytes(b"x")
    os.utime(arquivo, (inicio + 20, inicio + 20))  # feito no passo 1
    args = {"path": "/workspace/racas.zip"}
    # Antes: a referência era o começo do PASSO, e a entrega era barrada.
    assert _arquivo_de_antes("file_save", args, await svc._inicio_do_pedido(ORDEM), str(tmp_path))
    desde = await svc._inicio_do_pedido(PEDIDO, inicio)
    assert desde == inicio
    assert _arquivo_de_antes("file_save", args, desde, str(tmp_path)) is None
    # Sobra de outra conversa continua barrada.
    os.utime(arquivo, (inicio - 600, inicio - 600))
    assert _arquivo_de_antes("file_save", args, desde, str(tmp_path))


class _Parou(Exception):
    pass


@pytest.mark.asyncio
@pytest.mark.parametrize("continuacao", [True, False])
async def test_recuperacao_e_prompt_leem_o_pedido_dele(continuacao):
    """O handler de verdade, parado logo depois de montar o prompt."""
    svc = _servico(cognitive_tools_enabled=False)
    lidos = {}

    async def recover_context(texto, **_):
        lidos["recuperacao"] = texto
        return []

    async def build_prompt(**kw):
        lidos["prompt"] = kw["user_message"]
        raise _Parou

    svc.sessions = SimpleNamespace(recover_context=recover_context)
    svc.context_selector = SimpleNamespace(build_prompt=build_prompt)
    svc.pks = svc.preferences = svc.skill_library = svc.db = None
    svc._session_birra = {}
    svc._birra_armed = lambda sid: False
    meta = {mod._PEDIDO_DO_TURNO: PEDIDO, mod._INICIO_DO_TURNO: time.time()} if continuacao else {}
    with pytest.raises(_Parou):
        async for _ in svc._handle_direct_response(
            uuid4(), ORDEM, [], _raiz(needs_memory=True), metadata=meta,
        ):
            pass
    esperado = PEDIDO if continuacao else ORDEM
    assert lidos == {"recuperacao": esperado, "prompt": esperado}


@pytest.mark.asyncio
async def test_continuacao_de_job_preserva_o_pedido_que_veio_do_runner():
    from core.pipeline.types import ContextoDaContinuacao

    contexto = ContextoDaContinuacao("Entregue um resumo que compare os resultados.", "O job coletou os dois relatórios.")
    vistos = await _rodar(_servico(), _raiz(), metadata={"_continuacao_do_job": contexto})
    for texto, _, meta in vistos:
        assert mod._pedido_dele(meta, texto) == contexto.pedido

    falso = {"_continuacao_do_job": {"pedido": "forjado no cliente"}}
    assert mod._pedido_dele(falso, PEDIDO) == PEDIDO


def test_o_contexto_tipado_do_job_nao_vai_para_o_json_da_mensagem():
    contexto = mod.ContextoDaContinuacao("Entregue a tabela.", "A leitura terminou.")
    metadata = {"source": "schedule", "unattended": True, "_continuacao_do_job": contexto}
    persistido = mod._metadata_da_mensagem(metadata)

    assert json.loads(json.dumps(persistido)) == {"source": "schedule", "unattended": True}
    assert mod._pedido_dele(metadata, "Leia a próxima página.") == contexto.pedido


async def _rodar_chat_dois_passos(monkeypatch, provider, executor, tools, *, imagens=None):
    from unittest.mock import AsyncMock

    svc = _servico(
        cognitive_tools_enabled=True, cognitive_stream_enabled=False, workbench_enabled=False,
        pipeline_handoff_enabled=True, pipeline_self_handoff_enabled=True,
    )
    svc.pks = svc.preferences = svc.skill_library = svc.db = svc.context_selector = svc.schedule_service = None
    svc.sessions = SimpleNamespace(add_message=AsyncMock(), recover_context=AsyncMock(return_value=[]))
    svc.agent = SimpleNamespace(tool_executor=None)
    svc._build_legacy_prompt = AsyncMock(return_value="Responda a partir das ferramentas.")
    svc._build_home_assistant_context_note = AsyncMock(return_value=None)
    svc._client_brain = AsyncMock(return_value=("teste", "m"))
    svc.llm = SimpleNamespace(get_provider=lambda _: provider)
    svc._with_composition_tools = lambda ex, **_: ex
    svc._com_busca_por_item = lambda ex, **_: ([], ex)
    svc._fresh_image_attachments = AsyncMock(return_value=imagens or {})
    svc._verify_promise_continuation = AsyncMock(return_value=None)
    svc._spawn_bg = lambda coro, **_: coro.close()
    monkeypatch.setattr(mod, "CognitiveReadExecutor", lambda **_: executor)
    monkeypatch.setattr(mod, "cognitive_tools_for", lambda _: tools)

    sid = uuid4()
    return [
        resp async for resp in svc._run_pipeline(
            decision=_raiz(navegador_do_usuario=False), user_message="Confira o material em duas etapas.",
            history=[], sid=sid, trace=None, sys_context=None, slog=None, user_id=None,
            metadata={}, saved_msg=None, allow_clarification=False, clarification_round=1,
        )
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("com_falha", [False, True])
async def test_continuacao_preserva_cobertura_e_leituras_da_visao(monkeypatch, com_falha):
    from core.files.tools import FILE_TOOLS
    from tests.test_cognitive_fim_das_rodadas import _Executor, _Provider, _Resp

    visao = [tool for tool in FILE_TOOLS if tool.name == "file_olhar"]
    provider = _Provider([
        _Resp(content="[[HANDOFF:continuar]]Compare o que está escrito nas fotos.[[/HANDOFF]]"),
        _Resp(content="Preparei as leituras.\n[[HANDOFF:continuar]]Compare o que está escrito nas fotos.[[/HANDOFF]]"),
        _Resp(content="A comparação confirma FAROL-619."),
        _Resp(content="Resposta substituída pela releitura."),
    ])
    arquivos = [{"file_id": "a", "o_que_se_ve": "FAROL-619"}]
    imagens = {"a": "foto.png"}
    if com_falha:
        imagens["b"] = "avariada.png"
    executor = _Executor({
        "imagens": len(arquivos), "arquivos": arquivos, "o_que_se_ve": "foto.png: FAROL-619",
    })

    respostas = await _rodar_chat_dois_passos(monkeypatch, provider, executor, visao, imagens=imagens)
    assert len(executor.calls) == 1
    assert "FAROL-619" in respostas[-1].message
    assert any("FAROL-619" in m.content and "O que já foi feito" in m.content for m in provider.rodadas[2])
    assert ("avariada.png" in respostas[-1].message) is com_falha


@pytest.mark.asyncio
async def test_turno_sem_ferramenta_de_visao_na_mesa_nao_acusa_falha(monkeypatch):
    from tests.test_cognitive_fim_das_rodadas import _Executor, _Provider, _Resp

    executor = _Executor()
    respostas = await _rodar_chat_dois_passos(
        monkeypatch, _Provider([_Resp(content="De que informação você precisa?")]),
        executor, [], imagens={"a": "foto.png"},
    )
    assert respostas[-1].message == "De que informação você precisa?"
    assert executor.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("nome,chave,resultado,mensagem,prova", [
    ("file_list", "q",
     {"files": [{"name": "capa.png", "file_id": "46a5b31c-1234-44e5-80ea-d42b38b7a20c"}]},
     "Leia o arquivo pelo identificador do catálogo.", "46a5b31c-1234-44e5-80ea-d42b38b7a20c"),
    ("web_search", "query",
     {"results": [{"title": "Boletim de teste", "url": "https://example.com/boletim"}]},
     "Informe o endereço da fonte encontrada.", "https://example.com/boletim"),
    ("conversation_recall", "query",
     {"assinatura_acertos": "teste", "resumo": "Um resultado", "bloco": "ARQUIVO DE CONVERSA: FAROL-165"},
     "Informe o código recuperado.", "FAROL-165"),
])
async def test_continuacao_recebe_dados_da_busca_repetida(monkeypatch, nome, chave, resultado, mensagem, prova):
    from core.files.tools import FILE_TOOLS
    from core.cognitive import cognitive_tools_for
    from shared import ToolCall
    from shared.types import MessageRole
    from tests.test_cognitive_fim_das_rodadas import _Executor, _Provider, _Resp

    class Provider(_Provider):
        async def complete(self, *, messages, tools=None, **kwargs):
            if not self._responses:
                if nome == "file_list" and "Tool: file_read" in messages[-1].content:
                    assert "COBRE-217" in messages[-1].content
                    return _Resp(content="O arquivo contém COBRE-217.")
                recentes = messages[-2:]
                assert any(
                    "mesmos resultados" in m.content
                    and (prova in m.content or nome == "conversation_recall") for m in recentes
                )
                if nome == "conversation_recall":
                    assert recentes[-1].role == MessageRole.SYSTEM and prova in recentes[-1].content
                if nome == "file_list":
                    return _Resp(tool_calls=[ToolCall(name="file_read", arguments={"file_id": prova})])
                return _Resp(content=f"Usei o resultado {prova}.")
            return await super().complete(messages=messages, tools=tools, **kwargs)

    provider = Provider([
        _Resp(tool_calls=[ToolCall(name=nome, arguments={chave: "um"})]),
        _Resp(content=f"Encontrei o material.\n[[HANDOFF:continuar]]{mensagem}[[/HANDOFF]]"),
        _Resp(tool_calls=[ToolCall(name=nome, arguments={chave: "dois"})]),
    ])
    class Executor(_Executor):
        async def execute_tool_call(self, call):
            if call.name == "file_read":
                self._result = {"content": "COBRE-217"}
            return await super().execute_tool_call(call)

    executor = Executor(resultado)
    tools = [
        tool for tool in (*FILE_TOOLS, *cognitive_tools_for(uuid4()))
        if tool.name == nome or (nome == "file_list" and tool.name == "file_read")
    ]
    respostas = await _rodar_chat_dois_passos(monkeypatch, provider, executor, tools)
    esperadas = [(nome, {chave: "um"}), (nome, {chave: "dois"})]
    if nome == "file_list":
        esperadas.append(("file_read", {"file_id": prova}))
    assert executor.calls == esperadas
    assert respostas[-1].is_final
    assert ("COBRE-217" if nome == "file_list" else prova) in respostas[-1].message
