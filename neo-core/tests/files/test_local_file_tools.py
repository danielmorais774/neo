"""Leitura e edição de texto no disco do usuário pelo desktop (services/file_ops.rs).

O desktop passa o conteúdo pro core processar e só ele toca o disco. O que estes
testes travam no lado do core:

* liberação por turno — só o que o cliente anuncia em `client_tools` e só o motor
  escolhido no painel (Neo edita / opencode edita);
* o modelo e o prazo do opencode vêm do painel, nunca do LLM;
* cada `status` do desktop volta ao cérebro com a orientação certa (e o conteúdo
  lido fica inteiro no transcript, que é de onde sai o `old_string`);
* o schema do `edits` leva `items` — sem ele provedor estrito recusa a tool.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from modules.desktop.ai_service import (
    _busca_no_disco_repetida,
    _cartoes_de_busca_argus,
    _classificador_montou_busca_no_shell,
    _client_tools_of,
    _destravaveis,
    _filtros_busca_no_disco,
    _gate_local_file_tools,
    _pistas_restantes_no_disco,
    _pedido_de_localizar_arquivo_no_mac,
    _render_actuation_steps,
    _render_file_tool_result,
)
from modules.desktop.file_edit_config import (
    DEFAULTS,
    get_file_edit_config,
    invalidate_file_edit_config_cache,
    normalize_file_edit_config,
)
from modules.desktop.tools import DESKTOP_TOOLS

PATH = "/Users/usuario/Desktop/plano-de-acao/analise.md"
TODAS = json.dumps([
    "read_user_file", "edit_user_file", "write_file", "delegate_file_edit", "buscar_arquivos",
])


def _nomes(tools):
    return {t.name for t in tools}


def _tools():
    return [SimpleNamespace(name=n) for n in (
        "read_user_file", "edit_user_file", "delegate_file_edit", "write_file", "run_command",
        "buscar_arquivos",
    )]


# ── liberação por turno ─────────────────────────────────────────────────────


def test_cliente_sem_client_tools_nao_recebe_as_tools_novas() -> None:
    """Desktop antigo: a tool sem braço do outro lado travaria o turno."""
    assert _nomes(_gate_local_file_tools(_tools(), {}, "neo")) == {"write_file", "run_command"}


def test_motor_neo_edita_com_as_proprias_tools() -> None:
    nomes = _nomes(_gate_local_file_tools(_tools(), {"client_tools": TODAS}, "neo"))
    assert {"read_user_file", "edit_user_file"} <= nomes
    assert "delegate_file_edit" not in nomes


def test_motor_opencode_troca_a_edicao_pela_delegacao() -> None:
    nomes = _nomes(_gate_local_file_tools(_tools(), {"client_tools": TODAS}, "opencode"))
    assert {"read_user_file", "delegate_file_edit"} <= nomes
    assert "edit_user_file" not in nomes


def test_opencode_escolhido_mas_ausente_na_maquina_cai_no_neo() -> None:
    sem_opencode = json.dumps(["read_user_file", "edit_user_file", "write_file"])
    nomes = _nomes(_gate_local_file_tools(_tools(), {"client_tools": sem_opencode}, "opencode"))
    assert "edit_user_file" in nomes and "delegate_file_edit" not in nomes


def test_client_tools_aceita_lista_ou_json_e_ignora_lixo() -> None:
    assert _client_tools_of({"client_tools": ["a"]}) == {"a"}
    assert _client_tools_of({"client_tools": '["a","b"]'}) == {"a", "b"}
    assert _client_tools_of({"client_tools": "{nao json"}) == set()
    assert _client_tools_of(None) == set()


def test_busca_local_so_entra_em_cliente_que_anuncia() -> None:
    tools = _tools()
    assert "buscar_arquivos" in _nomes(_gate_local_file_tools(tools, {"client_tools": TODAS}, "neo"))
    busca = [tool for tool in tools if tool.name == "buscar_arquivos"]
    assert not _destravaveis(busca, [], {"read_user_file"})
    assert _destravaveis(busca, [], {"buscar_arquivos"}) == busca


# ── schema ──────────────────────────────────────────────────────────────────


def test_edits_declara_items_e_o_provider_manda() -> None:
    from core.llm.openai_provider import OpenAIProvider

    tool = next(t for t in DESKTOP_TOOLS if t.name == "edit_user_file")
    assert tool.parameters["edits"].items["required"] == ["old_string", "new_string"]
    formatted = object.__new__(OpenAIProvider).format_tools_for_api([tool])
    props = formatted[0]["function"]["parameters"]["properties"]
    assert props["edits"]["items"]["type"] == "object"
    assert "items" not in props["path"]


def test_schema_da_busca_e_exclusivo_do_cerebro() -> None:
    from core.router.intent_router import _BRAIN_ONLY_CLIENT_TOOLS
    from modules.desktop.tools import FILE_ACTUATION_TOOL_NAMES

    tool = next(t for t in DESKTOP_TOOLS if t.name == "buscar_arquivos")
    assert tool.execution == "client-side"
    assert tool.name in _BRAIN_ONLY_CLIENT_TOOLS & FILE_ACTUATION_TOOL_NAMES
    assert set(tool.parameters) == {
        "nome", "conteudo", "sem_indice", "significado", "variantes", "tipo", "pasta",
        "modificado_desde", "limite", "valor", "conteudo_exato", "recursivo", "rotulos_visuais", "fontes",
    }
    assert tool.parameters["recursivo"].type == "boolean"
    assert tool.parameters["variantes"].items == {"type": "string"}
    assert "pdf" in tool.parameters["tipo"].enum


def test_busca_argus_conserva_trecho_e_cobertura_sem_inventar_caminho() -> None:
    payload = {
        "status": "ok", "motor": "argus", "argus_status": "partial", "parcial": True,
        "cobertura": [{"connection_id": "archive", "outcome": "failed", "error": {"code": "source_unavailable"}}],
        "resultados": [
            {"titulo": "notas da versão.md", "caminho": PATH, "trecho": "Revisão concluída",
             "trecho_locator": {"coordinate": "line_one_based", "line": 2}},
            {"titulo": "referência opaca"},
        ],
    }
    saida, nota = _render_file_tool_result("buscar_arquivos", payload, None, "")
    assert json.loads(saida) == payload
    assert "`caminho` inteiro" in nota
    assert "trecho_locator" in nota
    assert "cobertura parcial" in nota
    texto = _cartoes_de_busca_argus("Revisão concluída.", [{"caminhos_argus": [PATH, PATH, "/tmp/nome|outro"]}])
    assert texto == f"Revisão concluída.\n\n[[FILE:{PATH}]]"


def test_so_a_busca_montada_pelo_classificador_no_shell_vai_para_buscar_arquivos() -> None:
    """A rota muda pelo programa do comando do classificador, não pelas palavras do pedido.

    fai_20261208_wxwr: o pedido de ler a última resposta do Codex em `~/.codex` casava com
    as palavras de busca e perdia o `ls -t ~/.codex` que o classificador tinha montado.
    """
    from shared.types import IntentType, RoutingDecision

    def shell(comando: str) -> RoutingDecision:
        return RoutingDecision(intent=IntentType.CLIENT_TOOL, tool_name="run_command", raw_command=comando)

    pedido = "Acha no meu Mac o arquivo de guia que uso para emitir meu pró-labore"
    for comando in (
        "find ~ -iname '*pro*labore*'",
        "cd ~/Documents && find . -iname '*guia*'",
        "mdfind -name guia | head -20",
        "/usr/bin/find ~/Downloads -name '*.pdf'",
        "LC_ALL=C sudo find / -name guia.pdf 2>/dev/null",
        "rg --files ~ | grep -i labore",
        "fd guia ~",
        "grep -r -i -F 'conteúdo' ~/Documents",
        "rg -i 'conteúdo' ~/Documents",
    ):
        assert _classificador_montou_busca_no_shell(pedido, shell(comando)), comando
    pelo_argumento = RoutingDecision(
        intent=IntentType.CLIENT_TOOL, tool_name="run_command", tool_arguments={"command": "find ~ -name x"}
    )
    assert _classificador_montou_busca_no_shell(pedido, pelo_argumento)

    ler_o_codex = "Procura nos arquivos do Codex aqui no Mac (fica em ~/.codex) e me fala a última resposta dele"
    for comando in ("ls -t ~/.codex", "cat ~/notas/guia.txt", "rg labore ~/Documents", "ls ~/Downloads | grep pdf"):
        assert not _classificador_montou_busca_no_shell(ler_o_codex, shell(comando)), comando
    assert not _classificador_montou_busca_no_shell(pedido, RoutingDecision(intent=IntentType.DIRECT_RESPONSE))

    for pedido_do_terminal in (
        "Use mdfind no terminal pra achar o arquivo",
        "roda find ~ -name guia.pdf",
        "find ~ -name guia.pdf",
        "procura com o comando fd o guia",
        "acha o guia via shell",
    ):
        assert not _classificador_montou_busca_no_shell(pedido_do_terminal, shell("find ~ -name guia.pdf")), (
            pedido_do_terminal
        )


def test_busca_repetida_nao_tenta_de_novo_um_resultado_vazio_com_outro_limite() -> None:
    metadata = {"home_dir": "/Users/teste"}
    anterior = _filtros_busca_no_disco({"nome": " Guia ", "pasta": "~/Downloads"}, metadata)
    atual = _filtros_busca_no_disco({"nome": "guia", "pasta": "/Users/teste/Downloads/"}, metadata)
    passos = [{"busca_no_disco": {"filtros": anterior, "limite": 20, "tem_mais": False}}]
    assert _busca_no_disco_repetida(passos, atual, 50)
    passos[0]["busca_no_disco"]["tem_mais"] = True
    assert not _busca_no_disco_repetida(passos, atual, 50)
    assert _busca_no_disco_repetida(passos, atual, 20)
    outros_filtros = _filtros_busca_no_disco({"conteudo": "DAS", "pasta": "~/Downloads"}, metadata)
    assert not _busca_no_disco_repetida(passos, outros_filtros, 20)


@pytest.mark.parametrize(("pedido", "esperado"), [
    ("Procura a minha nota fiscal que emiti para a empresa", True),
    ("Por favor, localize os meus PDFs do mês", True),
    ("Onde fica a pasta do projeto Tucano Azul?", True),
    ("Onde está a pasta de contratos?", True),
    ("Acha minha fatura de dezembro", True),
    ("Acha o manual da cafeteira moka zeppelin", False),
    ("Busca minha nota fiscal no email", False),
    ("Procura meu arquivo via shell", False),
    ("Onde estava a nota fiscal que você achou ontem?", False),
])
def test_pedido_explicito_de_busca_local(pedido, esperado) -> None:
    from shared.types import IntentType, RoutingDecision

    decision = RoutingDecision(intent=IntentType.DIRECT_RESPONSE, onde="nenhum")
    assert _pedido_de_localizar_arquivo_no_mac(pedido, decision) is esperado


def test_busca_repetida_reconhece_as_mesmas_variantes_no_mesmo_escopo() -> None:
    escopo = {"pasta": "/Users/teste/Downloads", "tipo": "documento"}
    anterior = _filtros_busca_no_disco({**escopo, "significado": "dinheiro que gastei"}, None)
    atual = _filtros_busca_no_disco({**escopo, "significado": "dinheiro que eu gastei"}, None)
    variantes = ("reembolso de despesas", "ressarcimento de viagem")
    passos = [
        {"busca_no_disco": {"filtros": anterior, "limite": 20, "tem_mais": False, "variantes": variantes}},
    ]
    assert _busca_no_disco_repetida(passos, atual, 20, variantes)
    assert not _busca_no_disco_repetida(passos, atual, 20, ("outro assunto",))
    outra_pasta = _filtros_busca_no_disco(
        {**escopo, "pasta": "/Users/teste/Documents", "significado": "dinheiro que eu gastei"}, None,
    )
    assert not _busca_no_disco_repetida(passos, outra_pasta, 20, variantes)


def test_retoma_pistas_nao_tentadas_com_o_mesmo_valor_e_escopo() -> None:
    filtros = _filtros_busca_no_disco({
        "valor": "2537", "tipo": "pdf", "significado": "nota fiscal da empresa",
    }, None)
    propostas = ("nota fiscal da empresa", "empresa NFS-e", "empresa ISS")
    passos = [{"busca_no_disco": {
        "filtros": filtros, "limite": 20, "tem_mais": False,
        "pistas_propostas": propostas, "pistas_tentadas": ("NFS e Empresa",),
    }}]
    assert _pistas_restantes_no_disco(passos, filtros, 20, propostas) == (
        "nota fiscal da empresa", "empresa ISS",
    )
    filtros_outro_valor = filtros[:-2] + ("5000", filtros[-1])
    assert _pistas_restantes_no_disco(passos, filtros_outro_valor, 20, propostas) == propostas

# ── config do painel ────────────────────────────────────────────────────────


def test_normalize_config_descarta_valor_invalido() -> None:
    cfg = normalize_file_edit_config(
        {"engine": "vim", "opencode_model": "sem barra", "opencode_timeout_s": 99999}
    )
    assert cfg["engine"] == "neo"
    assert cfg["opencode_model"] == DEFAULTS["opencode_model"]
    assert cfg["opencode_timeout_s"] == 1800


@pytest.mark.asyncio
async def test_config_do_usuario_cai_no_global_quando_nao_existe() -> None:
    invalidate_file_edit_config_cache()
    global_pref = SimpleNamespace(key="config", value=json.dumps({"engine": "opencode"}))

    class _Db:
        async def get_preferences(self, user_id=None, service=None, category=None):
            return [] if user_id else [global_pref]

    cfg = await get_file_edit_config(_Db(), uuid4())
    assert cfg["engine"] == "opencode"
    invalidate_file_edit_config_cache()


# ── emissão pelo cérebro ────────────────────────────────────────────────────


class _Sessions:
    async def add_message(self, **kw):
        return None


def _service():
    from modules.desktop.ai_service import AIService

    svc = object.__new__(AIService)
    svc.sessions = _Sessions()
    svc._pending_actuations = {}
    svc._pending_traces = {}
    svc._session_seen_files = {}
    svc.file_store = None
    svc.db = None
    return svc


class _Car:
    def __init__(self, tool, args):
        self.tool_name, self.arguments, self.tool_call_id = tool, args, "c1"


async def _emit(svc, tool, args, *, client_tools=TODAS, steps=None, pedido="edita", metadata=None, sid=None):
    return [
        r async for r in svc._emit_client_actuation(
            _Car(tool, args), session_id=sid or uuid4(), user_message=pedido,
            user_id=uuid4(), metadata={**(metadata or {}), "client_tools": client_tools},
            slog=None, trace=None, steps=steps,
        )
    ]


@pytest.mark.asyncio
async def test_delegacao_usa_modelo_e_prazo_do_painel() -> None:
    invalidate_file_edit_config_cache()
    saidas = await _emit(_service(), "delegate_file_edit", {
        "path": PATH, "instruction": "troca x", "model": "openai/gpt-caro", "timeout_s": 9,
    })
    args = json.loads(next(r for r in saidas if r.tool_request).tool_request["arguments"])
    assert args["model"] == DEFAULTS["opencode_model"]
    assert args["timeout_s"] == DEFAULTS["opencode_timeout_s"]


@pytest.mark.asyncio
async def test_caminho_do_sandbox_nao_vira_leitura_no_disco() -> None:
    svc = _service()
    saidas = await _emit(svc, "read_user_file", {"path": "/workspace/files/x.md"})
    assert not [r for r in saidas if r.tool_request]
    assert svc._pending_actuations == {}


@pytest.mark.asyncio
async def test_busca_despacha_sem_card_com_teto_do_core() -> None:
    from shared.ajustes import ajustes

    saidas = await _emit(_service(), "buscar_arquivos", {"nome": "notas", "limite": 999})
    request = next(r.tool_request for r in saidas if r.tool_request)
    assert not request["requires_approval"]
    assert json.loads(request["arguments"]) == {
        "nome": "notas", "limite": ajustes().busca_arquivos.limite_resultados,
    }


@pytest.mark.asyncio
async def test_busca_sem_indice_preserva_modo_e_filtros_no_desktop() -> None:
    args = {"conteudo": "nota fiscal", "sem_indice": True, "tipo": "pdf", "pasta": "~/Downloads"}
    antigo = await _emit(_service(), "buscar_arquivos", args, client_tools=["buscar_arquivos"])
    assert not any(r.tool_request for r in antigo)
    assert "sem índice" in antigo[-1].message

    atual = await _emit(
        _service(), "buscar_arquivos", args,
        client_tools=["buscar_arquivos", "buscar_arquivos_sem_indice"],
    )
    pedido = next(r.tool_request for r in atual if r.tool_request)
    assert pedido["requires_approval"] is False
    recebido = json.loads(pedido["arguments"])
    recebido.pop("limite")
    assert recebido == args


@pytest.mark.asyncio
async def test_argus_aceita_busca_exata_e_encaminha_sem_indice() -> None:
    args = {"conteudo": "Revisão concluída", "conteudo_exato": True, "tipo": "pdf", "sem_indice": False}
    atual = await _emit(
        _service(), "buscar_arquivos", args,
        client_tools=["buscar_arquivos", "buscar_arquivos_argus", "buscar_arquivos_pistas"],
    )
    recebido = json.loads(next(r.tool_request for r in atual if r.tool_request)["arguments"])
    assert recebido.pop("limite") == 20
    assert recebido == {**args, "sem_indice": True}
    assert _filtros_busca_no_disco(args, {}) != _filtros_busca_no_disco({**args, "conteudo": "revisão concluída"}, {})
    antigo = await _emit(_service(), "buscar_arquivos", args, client_tools=["buscar_arquivos"])
    assert not any(r.tool_request for r in antigo)
    assert "acentos exatos" in antigo[-1].message


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("opcoes", "sem_indice"), [({}, True), ({"sem_indice": None}, True), ({"sem_indice": False}, False)],
)
async def test_busca_usa_varredura_por_padrao_no_desktop_atual(opcoes, sem_indice) -> None:
    saidas = await _emit(
        _service(), "buscar_arquivos", {"nome": "relatório", **opcoes},
        client_tools=["buscar_arquivos", "buscar_arquivos_sem_indice"],
    )
    pedido = next(r.tool_request for r in saidas if r.tool_request)
    assert json.loads(pedido["arguments"])["sem_indice"] is sem_indice


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("opcoes", "sem_indice"), [({}, False), ({"sem_indice": True}, True), ({"sem_indice": False}, False)],
)
async def test_busca_hibrida_respeita_pedido_explicito_de_varredura(opcoes, sem_indice) -> None:
    saidas = await _emit(
        _service(), "buscar_arquivos", {"nome": "relatório", **opcoes},
        client_tools=["buscar_arquivos", "buscar_arquivos_sem_indice", "buscar_arquivos_hibrido"],
    )
    pedido = next(r.tool_request for r in saidas if r.tool_request)
    assert json.loads(pedido["arguments"])["sem_indice"] is sem_indice


@pytest.mark.asyncio
@pytest.mark.parametrize("opcoes", [{}, {"sem_indice": True}, {"sem_indice": False}])
async def test_desktop_disco_primeiro_preserva_a_estrategia(opcoes) -> None:
    saidas = await _emit(
        _service(), "buscar_arquivos", {"nome": "relatório", **opcoes},
        client_tools=["buscar_arquivos", "buscar_arquivos_hibrido", "buscar_arquivos_disco_primeiro"],
    )
    pedido = next(r.tool_request for r in saidas if r.tool_request)
    args = json.loads(pedido["arguments"])
    assert {k: v for k, v in args.items() if k == "sem_indice"} == opcoes


@pytest.mark.asyncio
@pytest.mark.parametrize("suporta_significado", [True, False])
async def test_busca_por_significado_preserva_filtros_e_respeita_cliente(suporta_significado) -> None:
    consulta = {
        "significado": "Dinheiro gasto a trabalho",
        "variantes": [
            "dinheiro gasto a trabalho", " ", "reembolso de despesas", "Reembolso de despesas",
            "ressarcimento de viagem", "diárias",
        ],
        "tipo": "pdf", "pasta": "~/Documentos", "modificado_desde": "2026-01-01", "limite": 5,
    }
    capacidade = ["buscar_arquivos_significado"] if suporta_significado else []
    saidas = await _emit(
        _service(), "buscar_arquivos", consulta, client_tools=["buscar_arquivos", *capacidade],
    )
    request = next(r.tool_request for r in saidas if r.tool_request)
    assert request["requires_approval"] is False
    args = json.loads(request["arguments"])
    assert args.pop("tipo") == "pdf"
    assert args.pop("pasta") == "~/Documentos"
    assert args.pop("modificado_desde") == "2026-01-01"
    assert args.pop("limite") == 5
    if suporta_significado:
        assert args == {
            "significado": "Dinheiro gasto trabalho",
            "variantes": ["reembolso despesas", "ressarcimento viagem"],
        }
    else:
        assert args == {"conteudo": "reembolso despesas"}


@pytest.mark.asyncio
@pytest.mark.parametrize("suporta_pistas", [True, False])
async def test_busca_combinada_preserva_valor_texto_e_assunto_no_cliente_novo(suporta_pistas) -> None:
    consulta = {
        "conteudo": "código P-1", "significado": "nota fiscal da empresa",
        "variantes": ["empresa NFS-e"], "valor": "2537", "tipo": "pdf",
    }
    capacidades = ["buscar_arquivos", "buscar_arquivos_significado"]
    if suporta_pistas:
        capacidades.append("buscar_arquivos_pistas")
    saidas = await _emit(_service(), "buscar_arquivos", consulta, client_tools=capacidades)
    args = json.loads(next(r.tool_request for r in saidas if r.tool_request)["arguments"])
    assert args["conteudo"] == "código P-1"
    assert args["tipo"] == "pdf"
    assert ("valor" in args) is suporta_pistas
    assert ("significado" in args) is suporta_pistas
    if suporta_pistas:
        assert args["valor"] == "2537"
        assert args["variantes"] == ["empresa NFS-e"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("tentada", "restante"), [
    ("nota fiscal empresa", "empresa NFS-e"),
    ("empresa NFS-e", "nota fiscal empresa"),
])
async def test_busca_repetida_despacha_a_pista_que_o_desktop_ainda_nao_testou(tentada, restante) -> None:
    filtros = {"valor": "2537", "tipo": "pdf", "significado": "nota fiscal da empresa"}
    passos = [{"busca_no_disco": {
        "filtros": _filtros_busca_no_disco(filtros, None), "limite": 20, "tem_mais": False,
        "pistas_propostas": ("nota fiscal empresa", "empresa NFS-e"),
        "pistas_tentadas": (tentada,),
    }}]
    saidas = await _emit(_service(), "buscar_arquivos", filtros, steps=passos,
                         client_tools=["buscar_arquivos", "buscar_arquivos_pistas"])
    args = json.loads(next(r.tool_request for r in saidas if r.tool_request)["arguments"])
    assert args["significado"] == restante
    assert args["valor"] == "2537"


# ── retomada ────────────────────────────────────────────────────────────────


async def _resume(svc, tool, *, success=True, result=None, error=None, pend_extra=None, user_message="edita"):
    capturado = {}

    async def _reenter(session_id, *, user_message, pend, extra_note, slog, trace, steps=None):
        capturado.update(note=extra_note, steps=steps)
        return
        yield  # pragma: no cover

    async def _note(*a, **k):
        return None

    svc._reenter_cognitive = _reenter
    svc._note_client_step = _note
    sid = uuid4()
    async for resp in svc._resume_after_file_tool(
        sid, tool_name=tool, success=success,
        result=json.dumps(result) if result is not None else None, error=error,
        user_message=user_message, pend={"path": PATH, "metadata": {}, "steps": [], **(pend_extra or {})},
        slog=None, trace=None,
    ):
        if resp.is_final:
            capturado["final"] = resp.message
    return sid, capturado


@pytest.mark.asyncio
async def test_leitura_volta_com_sha_e_marca_versao_vista() -> None:
    svc = _service()
    sid, cap = await _resume(svc, "read_user_file", result={
        "status": "ok", "path": PATH, "sha256": "abc123", "start_line": 1, "end_line": 2,
        "total_lines": 2, "eol": "lf", "content": "# Título\nlinha\n",
    })
    assert "abc123" in cap["note"] and "edit_user_file" in cap["note"]
    passo = cap["steps"][-1]
    assert passo["kind"] == "file_read" and "# Título" in passo["output"]
    assert svc._disk_file_was_seen(sid, PATH)


@pytest.mark.asyncio
async def test_busca_retorna_ao_cerebro_e_fundamenta_caminho_sem_validar_sobrescrita() -> None:
    svc = _service()
    sid, cap = await _resume(svc, "buscar_arquivos", result={
        "status": "ok", "motor": "spotlight", "total": 1, "parcial": True,
        "cortes": ["tempo"], "resultados": [{"caminho": PATH, "trecho": "/var/nao-fundamentado"}],
    })
    assert "parcial" in cap["note"]
    assert PATH in cap["steps"][-1]["output"]
    assert await svc._file_path_is_grounded(PATH, sid, "", None)
    assert not await svc._file_path_is_grounded("/var/nao-fundamentado", sid, "", None)
    assert not svc._disk_file_was_seen(sid, PATH)


@pytest.mark.asyncio
async def test_argus_concluido_com_limite_de_formatos_encerra_consulta_igual() -> None:
    filtros = _filtros_busca_no_disco({"conteudo": "Revisão concluída", "tipo": "documento", "conteudo_exato": True}, {})
    _, cap = await _resume(
        _service(), "buscar_arquivos",
        result={"status": "ok", "motor": "argus", "argus_status": "completed", "parcial": True,
                "cortes": ["formatos_documentais_limitados"], "resultados": []},
        pend_extra={"filtros_busca_local": filtros, "limite_busca_local": 20},
    )
    assert _busca_no_disco_repetida(cap["steps"], filtros, 20)


@pytest.mark.asyncio
async def test_argus_com_valor_conferido_bloqueia_repeticao_por_mero_assunto() -> None:
    args = {"tipo": "pdf", "valor": "2537", "significado": "nota fiscal original"}
    filtros = _filtros_busca_no_disco(args, {})
    _, cap = await _resume(
        _service(), "buscar_arquivos",
        result={
            "status": "ok", "motor": "argus", "argus_status": "partial", "parcial": True,
            "comparacao": "valor_conferido", "resultados": [{"caminho": PATH}],
        },
        pend_extra={"filtros_busca_local": filtros, "limite_busca_local": 20},
    )
    assert "conferencia" in cap["note"]
    mesmas_raizes = _filtros_busca_no_disco({**args, "significado": "nota reformulada"}, {})
    outra_quantia = _filtros_busca_no_disco({**args, "valor": "5000"}, {})
    assert _busca_no_disco_repetida(cap["steps"], mesmas_raizes, 20, ("outra variante",))
    assert not _busca_no_disco_repetida(cap["steps"], outra_quantia, 20)
    assert _cartoes_de_busca_argus("Sem confirmação do tipo.", cap["steps"]) == "Sem confirmação do tipo."
    assert f"[[FILE:{PATH}]]" in _cartoes_de_busca_argus(f"Encontrei em `{PATH}`.", cap["steps"])


@pytest.mark.asyncio
async def test_busca_por_significado_so_fundamenta_resultado_com_evidencia() -> None:
    svc = _service()
    possivel = "/Users/usuario/Documents/candidato.md"
    sid, cap = await _resume(svc, "buscar_arquivos", result={
        "status": "ok", "modo": "significado", "motor": "kensaku", "total": 2,
        "resultados": [
            {"caminho": PATH, "trecho": "reembolso de despesas", "evidencia": "trecho"},
            {"caminho": possivel},
        ],
    })
    assert "evidências por pista" in cap["note"]
    assert await svc._file_path_is_grounded(PATH, sid, "", None)
    assert not await svc._file_path_is_grounded(possivel, sid, "", None)


@pytest.mark.asyncio
async def test_busca_por_significado_sem_evidencia_volta_ao_cerebro_sem_fundamentar() -> None:
    svc = _service()
    sid, cap = await _resume(svc, "buscar_arquivos", result={
        "status": "ok", "modo": "significado", "motor": "kensaku", "total": 1,
        "resultados": [{"caminho": PATH, "trecho": "possível candidato"}],
    })
    assert "final" not in cap
    assert "não prova que o arquivo não exista" in cap["note"]
    assert not await svc._file_path_is_grounded(PATH, sid, "", None)


@pytest.mark.asyncio
async def test_primeira_busca_vazia_numa_pasta_indicada_volta_ao_cerebro() -> None:
    # fai_20261208_9y77: o pedido era ler o conteúdo de ~/.codex; a busca por assunto com
    # tipo=documento voltou vazia e o código encerrava o turno com frase pronta.
    _, cap = await _resume(_service(), "buscar_arquivos", result={
        "status": "ok", "modo": "significado", "motor": "varredura_local", "total": 0,
        "parcial": False, "cortes": [], "resultados": [], "consultas_executadas": 2,
    })
    assert "final" not in cap
    assert "conteúdo de uma pasta indicada" in cap["note"]
    assert cap["steps"][-1]["tool"] == "buscar_arquivos"


@pytest.mark.asyncio
async def test_opencode_gravou_o_cerebro_confere_o_diff() -> None:
    _, cap = await _resume(_service(), "delegate_file_edit", result={
        "status": "saved", "path": PATH, "engine": "opencode", "model": "m",
        "session_id": "ses_9", "summary": "troquei", "diff": "@@ -1 +1 @@\n-a\n+b\n",
        "sha256": "novo", "lines_added": 1, "lines_removed": 1,
    })
    assert "CONFIRA" in cap["note"] and "session_id" in cap["note"]
    assert "-a\n+b" in cap["steps"][-1]["output"]


@pytest.mark.asyncio
async def test_trecho_que_nao_casou_mostra_linhas_parecidas() -> None:
    _, cap = await _resume(_service(), "edit_user_file", result={
        "status": "no_match", "path": PATH, "edit_index": 0, "message": "não existe",
        "similar_lines": [{"line": 7, "text": "  - banana"}],
    })
    assert "Nada foi gravado" in cap["note"]
    assert "7:   - banana" in cap["steps"][-1]["output"]


@pytest.mark.asyncio
async def test_falha_de_transporte_nao_afirma_nada() -> None:
    _, cap = await _resume(_service(), "edit_user_file", success=False, error="caminho vazio")
    assert "Não afirme" in cap["note"]
    assert cap["steps"][-1]["ok"] is False


def test_leitura_fica_inteira_no_transcript_mesmo_sem_ser_o_ultimo_passo() -> None:
    conteudo = "\n".join(f"linha {i} " + "x" * 40 for i in range(300))
    steps = [
        {"command": f"read_user_file {PATH}", "ok": True, "output": conteudo,
         "kind": "file_read", "path": PATH},
        {"command": f"edit_user_file {PATH}", "ok": True, "output": "status=no_match: x",
         "kind": "file", "path": PATH},
    ]
    texto = _render_actuation_steps(steps)
    assert "linha 299" in texto, "a leitura foi cortada no orçamento de passo antigo"


def test_status_desconhecido_nao_afirma_sucesso() -> None:
    _, nota = _render_file_tool_result("edit_user_file", {"status": "estranho"}, None, PATH)
    assert "sem afirmar" in nota


@pytest.mark.asyncio
async def test_write_file_com_versao_velha_volta_pro_cerebro() -> None:
    svc = _service()
    notas = []

    async def _reenter(session_id, *, user_message, pend, extra_note, slog, trace, steps=None):
        notas.append(extra_note)
        return
        yield  # pragma: no cover

    svc._reenter_cognitive = _reenter
    async for _ in svc._confirm_file_delivery(
        uuid4(), success=True,
        result=json.dumps({"status": "stale", "path": PATH, "message": "mudou", "current_sha256": "z"}),
        error=None, user_message="grava", pend={"tool_name": "write_file"}, slog=None, trace=None,
    ):
        pass
    assert notas and "Releia" in notas[0]


@pytest.mark.asyncio
async def test_busca_local_sem_avanco_fecha_com_cobertura_mesmo_com_trace_id_novo() -> None:
    from modules.desktop.ai_service import _EstadoDoLaco

    svc = _service()
    passos = [
        {
            "tool": "buscar_arquivos",
            "command": f"buscar_arquivos com variante {i}",
            "ok": True,
            "output": json.dumps({
                "status": "ok", "resultados": [], "argus_status": "partial",
                "trace_id": f"trace_{i}", "parcial": True, "cortes": ["prazo_argus"],
                "cobertura": [{"pasta": "Mesa", "outcome": "completed"},
                              {"pasta": "Documentos", "outcome": "cancelled"}],
            }),
        }
        for i in range(3)
    ]
    estado = _EstadoDoLaco("turno")
    assert len(estado.absorver(passos)) == 2
    assert estado.rodadas_repetidas == 2
    saidas = await _emit(svc, "buscar_arquivos", {"nome": "outra variante"}, steps=passos)
    assert not any(r.tool_request for r in saidas)
    assert saidas[-1].is_final
    assert "Mesa" in saidas[-1].message and "incompleta em Documentos" in saidas[-1].message


@pytest.mark.asyncio
async def test_varredura_recursiva_do_cognitivo_volta_para_busca_local() -> None:
    svc = _service()
    svc.settings = SimpleNamespace(neo_files_enabled=True, neo_file_actuation_enabled=True)
    svc._fix_command_quoting = lambda command, *_: command
    retomada = []

    async def reentrar(*_, steps, **__):
        retomada.extend(steps)
        for step in ():
            yield step

    svc._reenter_cognitive = reentrar
    respostas = await _emit(
        svc, "run_command", {"command": "grep -r -F 'texto' ~/Documents"},
        client_tools=["run_command", "buscar_arquivos"],
    )
    assert not any(r.tool_request for r in respostas)
    assert retomada[-1]["busca_desviada_do_shell"]



@pytest.mark.asyncio
async def test_busca_por_assunto_apresenta_candidato_unico_com_o_trecho() -> None:
    _, resposta = await _resume(
        _service(), "buscar_arquivos",
        user_message="Acha aquele documento em que pedi o reembolso da visita a Pelotas",
        result={
            "status": "ok", "modo": "significado", "parcial": True,
            "resultados": [{
                "caminho": PATH, "evidencia": "pistas_parciais",
                "trecho": "Solicito ressarcimento das despesas da visita a Pelotas.",
            }],
        },
    )
    assert PATH in resposta["final"]
    assert "ressarcimento das despesas da visita a Pelotas" in resposta["final"]
    assert "note" not in resposta


@pytest.mark.asyncio
@pytest.mark.parametrize("cliente_novo", [True, False])
async def test_refinar_busca_para_raiz_muda_identidade(cliente_novo):
    svc = _service()
    sid = uuid4()
    capacidades = ["buscar_arquivos", "buscar_arquivos_pistas", "buscar_arquivos_argus"]
    if cliente_novo:
        capacidades.append("buscar_arquivos_profundidade")
    consulta = {"tipo": "imagem", "pasta": "/Users/usuario/Downloads",
                "significado": "imagens de gato na raiz de Downloads", "recursivo": True}
    await _emit(svc, "buscar_arquivos", consulta, client_tools=capacidades,
                pedido="procura por imagens de gato na minha pasta de downloads", sid=sid)
    antes = svc._pending_actuations[str(sid)]["filtros_busca_local"]
    passo = {
        "tool": "buscar_arquivos", "ok": True,
        "output": json.dumps({"status": "ok", "resultados": [{"caminho": "/Users/usuario/Downloads/imagens/gato.png"}]}),
        "busca_no_disco": {"filtros": antes, "limite": 20, "tem_mais": False,
                          "pistas_propostas": ("gato",), "pistas_tentadas": ("gato",)},
    }
    saidas = await _emit(svc, "buscar_arquivos", consulta, client_tools=capacidades,
                        pedido="ta nas raiz de downloads", sid=sid, steps=[passo] * 3)
    request = next(r.tool_request for r in saidas if r.tool_request)
    args = json.loads(request["arguments"])
    pend = svc._pending_actuations[str(sid)]
    assert pend["filtros_busca_local"] != antes
    assert pend["filtros_busca_local"][-1] == antes[-1] == "gato"
    if cliente_novo:
        assert args["recursivo"] is False
    else:
        assert "recursivo" not in args
    assert pend["profundidade_no_core"] is not cliente_novo
    assert pend["chamada_cliente"]["recursivo"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("pasta", ["/Users/usuario/Downloads", None])
async def test_desktop_antigo_filtra_pelo_pai_antes_de_logar_e_retomar(monkeypatch, pasta):
    from types import SimpleNamespace

    from modules.desktop import ai_service

    svc = _service()
    sid = uuid4()
    await _emit(
        svc, "buscar_arquivos", {"tipo": "imagem", "pasta": pasta, "recursivo": False},
        client_tools=["buscar_arquivos"], metadata={"home_dir": "/Users/usuario"},
        sid=sid,
    )
    logs = []
    slog = SimpleNamespace(log_tool_result=lambda tool, **kw: logs.append(json.loads(kw["result"])))
    monkeypatch.setattr(ai_service, "get_session_logger", lambda session: slog)
    monkeypatch.setattr(ai_service, "get_obs", lambda: SimpleNamespace(start_trace=lambda **kw: object()))
    svc._pending_traces = {}
    retomadas = []

    async def retomar(*args, **kwargs):
        retomadas.append(json.loads(kwargs["result"]))
        if False:
            yield

    svc._resume_after_file_tool = retomar
    payload = {
        "status": "ok", "motor": "argus", "parcial": False, "total": 5,
        "cobertura": [{"pasta": "Downloads", "outcome": "completed"}],
        "resultados": [{"caminho": caminho} for caminho in (
            "/Users/usuario/Downloads/direto.png", "/Users/usuario/Downloads/imagens/gato.png",
            "/Users/usuario/Desktop/mesa.png", "/Users/usuario/DownloadsX/prefixo.png", "sem-pai.png",
        )],
    }
    async for _ in svc.process_tool_result(sid, "buscar_arquivos", "c1", True, json.dumps(payload)):
        pass
    assert logs == retomadas
    assert len(retomadas) == 1
    resultado = retomadas[0]
    esperados = ["/Users/usuario/Downloads/direto.png"]
    if pasta is None:
        esperados.append("/Users/usuario/Desktop/mesa.png")
    assert [i["caminho"] for i in resultado["resultados"]] == esperados
    assert resultado["total"] == len(esperados)
    assert resultado["parcial"] is True
    assert resultado["cobertura"][0]["profundidade"] == "filtrada_no_core"
    assert resultado["cobertura"][0]["outcome"] == "truncated"


@pytest.mark.asyncio
async def test_busca_de_midia_so_repassa_achados_e_so_fundamenta_evidencia():
    svc = _service()
    nome = "/Users/usuario/Downloads/gato.png"
    falso = "/Users/usuario/Downloads/imagens/download.png"
    sid, cap = await _resume(
        svc,
        "buscar_arquivos",
        result={
            "status": "ok", "modo": "significado", "motor": "argus",
            "resultados": [{"caminho": falso, "evidencia": "nome"}, {"caminho": nome, "evidencia": "nome"}],
        },
        pend_extra={"busca_midia": {"tipo": "imagem", "significado": "gato"}},
    )
    passo = cap["steps"][-1]
    assert falso not in passo["output"] and nome in passo["output"]
    assert passo["caminhos_argus"] == [nome]
    assert "cujo nome combina" in cap["note"] and "posso conferir visualmente" in cap["note"]
    assert await svc._file_path_is_grounded(nome, sid, "", None)
    assert not await svc._file_path_is_grounded(falso, sid, "", None)


@pytest.mark.asyncio
@pytest.mark.parametrize("compativel", [False, True])
async def test_despacho_visual_so_envia_contrato_para_desktop_compativel(compativel):
    svc = _service()
    capacidades = ["buscar_arquivos", "buscar_arquivos_argus", "buscar_arquivos_pistas"]
    if compativel:
        capacidades += ["buscar_arquivos_visual", "buscar_arquivos_profundidade"]
    saidas = await _emit(
        svc, "buscar_arquivos", {
            "tipo": "imagem", "significado": "fotos de gato", "rotulos_visuais": ["Cat", "???"],
            "visual": {"max_imagens": 2000},
        },
        client_tools=capacidades, pedido="use a busca visual para procurar fotos de gato só na raiz de Downloads",
    )
    args = json.loads(next(r.tool_request for r in saidas if r.tool_request)["arguments"])
    assert "rotulos_visuais" not in args
    if compativel:
        assert args["visual"]["rotulos"] == ["cat"]
        assert args["visual"]["max_imagens"] == 300
        assert args["recursivo"] is False
    else:
        assert "visual" not in args
        assert "recursivo" not in args


@pytest.mark.asyncio
async def test_miniatura_so_chega_ao_provedor_e_nao_ao_diario_ou_retomada(monkeypatch, tmp_path):
    from modules.desktop import ai_service
    from observability import session_file_logger

    svc = _service()
    sid = uuid4()
    await _emit(
        svc, "buscar_arquivos", {"tipo": "imagem", "significado": "gato"},
        client_tools=["buscar_arquivos", "buscar_arquivos_visual", "buscar_arquivos_pistas"],
        pedido="procure fotos de gato com busca visual", sid=sid,
    )
    retomadas, enviadas = [], []
    monkeypatch.setattr(session_file_logger, "_LOGS_DIR", tmp_path)
    slog = session_file_logger.SessionFileLogger(sid)
    monkeypatch.setattr(ai_service, "get_session_logger", lambda session: slog)
    monkeypatch.setattr(ai_service, "get_obs", lambda: SimpleNamespace(start_trace=lambda **kw: object()))
    svc._pending_traces = {}

    async def retomar(*args, **kwargs):
        retomadas.append(kwargs["result"])
        if False:
            yield

    async def completar(*, messages, **kwargs):
        enviadas.extend(messages[-1].images)
        return SimpleNamespace(get_content=lambda: '{"corresponde":"sim"}')

    svc._resume_after_file_tool = retomar
    svc.llm = SimpleNamespace(get_provider_for_model=lambda _: SimpleNamespace(complete=completar))
    jpeg = "/9j/2Q=="
    payload = {
        "status": "ok", "motor": "visual", "resultados": [],
        "cobertura_visual": {
            "enumeracao_completa": True, "enumeradas": 1, "inconclusivas": 1,
            "confirmadas": 0, "descartadas": 0, "verificadas": 1,
        },
        "miniaturas": [{"item": {"caminho": "/Users/usuario/Downloads/IMG_0001.jpg"}, "jpeg": jpeg}],
    }
    async for _ in svc.process_tool_result(sid, "buscar_arquivos", "c1", True, json.dumps(payload)):
        pass
    assert enviadas == [f"data:image/jpeg;base64,{jpeg}"]
    assert len(retomadas) == 1
    diario = (tmp_path / f"session-{sid}.md").read_text()
    assert retomadas[0] in diario
    assert jpeg not in diario and '"miniaturas"' not in diario
    assert "visual_modelo" in diario
    assert "Conferência visual" in diario and '"enviadas_modelo": 1' in diario


@pytest.mark.asyncio
@pytest.mark.parametrize("desfecho", ["nome", "reserva", "reserva_confirmada", "so_nome", "cancelada"])
async def test_busca_de_imagem_prioriza_argus_e_reserva_visual_para_quando_falta_evidencia(
    monkeypatch, tmp_path, desfecho,
):
    from modules.desktop import ai_service
    from observability import session_file_logger

    svc = _service()
    sid = uuid4()
    pasta = "/Users/usuario/Desktop"
    certo = f"{pasta}/gato-siames.png"
    isca = f"{pasta}/gatopardo.png"
    pedido = "encontra uma imagem de gato na minha área de trabalho"
    if desfecho == "so_nome":
        pedido += " apenas pelo nome"
    elif desfecho == "reserva":
        pedido += " e se não achar use a busca visual"
    capacidades = [
        "buscar_arquivos", "buscar_arquivos_pistas", "buscar_arquivos_argus",
        "buscar_arquivos_visual", "buscar_arquivos_profundidade",
    ]
    emitidas = await _emit(svc, "buscar_arquivos", {
        "tipo": "imagem", "pasta": pasta, "significado": "gato área trabalho",
        "rotulos_visuais": ["cat"], "visual": {"max_imagens": 2000},
        "modificado_desde": "2026-12-01", "limite": 4,
    }, client_tools=capacidades, pedido=pedido, sid=sid)
    primeira = next(r.tool_request for r in emitidas if r.tool_request)
    assert json.loads(primeira["arguments"]) == {
        "tipo": "imagem", "pasta": pasta, "nome": "gato", "sem_indice": True,
        "modificado_desde": "2026-12-01", "limite": 4,
    }
    monkeypatch.setattr(session_file_logger, "_LOGS_DIR", tmp_path)
    slog = session_file_logger.SessionFileLogger(sid)
    monkeypatch.setattr(ai_service, "get_session_logger", lambda session: slog)
    monkeypatch.setattr(ai_service, "get_obs", lambda: SimpleNamespace(start_trace=lambda **kw: object()))

    svc.llm = object()  # Um resultado visual sem miniaturas não usa o provedor.
    payload = {
        "status": "ok", "motor": "argus", "parcial": True,
        "argus_status": "cancelled" if desfecho == "cancelada" else "partial",
        "resultados": [{"caminho": isca, "evidencia": "nome", "origem": "argus", "verification_status": "verified"}],
    }
    if desfecho == "nome":
        payload["resultados"].append({"caminho": certo, "origem": "argus", "verification_status": "verified"})

    async def retornar(chamada, resultado):
        return [
            resp async for resp in svc.process_tool_result(
                sid, "buscar_arquivos", chamada["tool_call_id"], True, json.dumps(resultado),
            )
        ]

    respostas = await retornar(primeira, payload)
    if desfecho == "cancelada":
        assert len(respostas) == 1 and respostas[0].message == "A busca foi cancelada."
        assert respostas[0].is_final
        return
    if desfecho in {"reserva", "reserva_confirmada"}:
        segunda = next(resp.tool_request for resp in respostas if resp.tool_request)
        args = json.loads(segunda["arguments"])
        assert args["visual"]["rotulos"] == ["cat"]
        assert args["significado"] == "gato"
        assert {campo: args[campo] for campo in ("tipo", "pasta", "limite", "modificado_desde")} == {
            campo: valor for campo, valor in json.loads(primeira["arguments"]).items()
            if campo in {"tipo", "pasta", "limite", "modificado_desde"}
        }
        generico = f"{pasta}/IMG_0001.jpg"
        confirmada = desfecho == "reserva_confirmada"
        respostas = await retornar(segunda, {
            "status": "ok", "motor": "visual", "parcial": True,
            "resultados": [{"caminho": generico, "evidencia": "visual_local"}] if confirmada else [],
            "cobertura_visual": {
                "enumeracao_completa": True, "enumeradas": 10,
                "confirmadas": int(confirmada), "descartadas": 2 - int(confirmada),
                "inconclusivas": 1, "motivo": "limite_imagens",
            },
        })
        assert "Conferi 2 de 10 imagens" in respostas[-1].message
        if confirmada:
            assert f"[[FILE:{generico}]]" in respostas[-1].message
            assert "pela análise visual no Mac" in respostas[-1].message
    assert not any(resp.tool_request for resp in respostas)
    final = respostas[-1]
    assert final.is_final and isca not in final.message
    if desfecho == "nome":
        assert final.message.startswith("Encontrei uma imagem cujo nome combina")
        assert f"`{certo}`" in final.message
        assert "posso conferir visualmente se é a imagem certa" in final.message
        assert f"[[FILE:{certo}]]" in final.message
        assert "ficou incompleta" in final.message
