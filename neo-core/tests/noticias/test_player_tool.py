"""`player_noticias`: a tool client-side do player no notch (docs/noticias-plan.md §15.8)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from core.authority.risk import ATUACAO, FONTE_EXTERNA, classes_of
from core.router.intent_router import SKILL_OWNED_TOOL_PREFIXES
from modules.desktop import ai_service as svc
from modules.desktop.tools import DESKTOP_TOOLS, PLAYER_ACOES

PLAYER = next(t for t in DESKTOP_TOOLS if t.name == "player_noticias")
ANUNCIA = {"client_tools": json.dumps(["read_user_file", "player_noticias"])}


def _t(nome):
    return SimpleNamespace(name=nome)


def test_schema_client_side_com_as_acoes_do_desktop():
    assert PLAYER.execution == "client-side"
    assert set(PLAYER.parameters["acao"].enum) == set(PLAYER_ACOES)
    assert PLAYER.parameters["categorias"].items["type"] == "string"


def test_risco_e_roteamento():
    assert classes_of("player_noticias") == frozenset({ATUACAO, FONTE_EXTERNA})
    assert "player_noticias".startswith(SKILL_OWNED_TOOL_PREFIXES)  # classificador não vê
    assert "player_noticias" in svc._ALL_ACTUATION_TOOLS


def test_sem_anuncio_o_player_sai_da_mesa():
    tools = [_t("noticias_resumo"), PLAYER]
    assert [t.name for t in svc._gate_local_file_tools(tools, {}, None)] == ["noticias_resumo"]
    assert "player_noticias" in [t.name for t in svc._gate_local_file_tools(tools, ANUNCIA, None)]


def test_skill_read_so_destrava_o_que_o_cliente_anunciou():
    unlocked = [_t("noticias_resumo"), PLAYER]
    assert [t.name for t in svc._destravaveis(unlocked, [], None)] == ["noticias_resumo"]
    assert [t.name for t in svc._destravaveis(unlocked, [], set())] == ["noticias_resumo"]
    assert [t.name for t in svc._destravaveis(unlocked, [], {"player_noticias"})] == [
        "noticias_resumo", "player_noticias"]
    assert svc._destravaveis(unlocked, [_t("noticias_resumo")], {"player_noticias"}) == [PLAYER]


def test_lista_carregada_poe_o_player_na_mesa_com_o_estado():
    md = {**ANUNCIA, "noticias_player_ativo": "1", "noticias_player_estado": "tocando faixa 3 de 13"}
    tools, nota = svc._mesa_do_player([_t("web_search")], md)
    assert [t.name for t in tools] == ["web_search", "player_noticias"]
    assert "tocando faixa 3 de 13" in nota and "player_noticias" in nota
    # sem lista carregada, ou sem anúncio: nada muda
    assert svc._mesa_do_player([_t("web_search")], ANUNCIA) == ([_t("web_search")], None)
    tools, nota = svc._mesa_do_player([], {"noticias_player_ativo": "1"})
    assert tools == [] and nota is None
    # já na mesa (skill carregada): não duplica
    tools, _ = svc._mesa_do_player([PLAYER], {**ANUNCIA, "noticias_player_ativo": "true"})
    assert tools == [PLAYER]


@pytest.mark.parametrize("entrada,saida", [
    ({"acao": "pausar"}, {"acao": "pausar"}),
    ({"acao": "FAIXA", "faixa": "3"}, {"acao": "faixa", "faixa": 3}),
    ({"acao": "faixa"}, {"acao": "estado"}),
    ({"acao": "faixa", "faixa": 0}, {"acao": "estado"}),
    ({"acao": "dançar"}, {"acao": "estado"}),
    ({"acao": "tocar", "categorias": ["Politica", "esporte"]}, {"acao": "tocar", "categorias": ["politica"]}),
    ({"acao": "tocar", "categorias": "ia"}, {"acao": "tocar", "categorias": ["ia"]}),
    ({"acao": "categoria", "categorias": []}, {"acao": "tocar"}),
    ({"acao": "pausar", "faixa": 2, "categorias": ["ia"]}, {"acao": "pausar"}),
    ({"acao": "categoria", "categorias": ["ia"], "incluir_ouvidas": True},
     {"acao": "categoria", "categorias": ["ia"], "incluir_ouvidas": True}),
    ({"acao": "tocar", "incluir_ouvidas": False}, {"acao": "tocar"}),
    ({"acao": "pausar", "incluir_ouvidas": True}, {"acao": "pausar"}),
])
def test_argumentos_normalizados_em_codigo(entrada, saida):
    assert svc._player_args(entrada) == saida


def test_estado_vira_lista_numerada_com_a_atual_marcada():
    payload = {"status": "ok", "tocando": True, "faixa": 2, "titulo": "STF julga",
               "faixas": [{"n": 1, "titulo": "Abertura", "categoria": "abertura"},
                          {"n": 2, "titulo": "STF julga", "categoria": "politica"}]}
    saida, nota = svc._render_player_result(payload, None)
    assert saida.startswith("tocando — faixa 2 de 2: STF julga")
    assert "▶ 2. [politica] STF julga" in saida and "\n1. [abertura] Abertura" in saida
    assert "UMA frase" in nota


def test_sem_player_e_falha_nao_deixam_fingir():
    _, nota = svc._render_player_result({"status": "sem_player"}, None)
    assert "Não diga que tocou" in nota
    saida, nota = svc._render_player_result({}, "timeout")
    assert "timeout" in saida and "não diga que tocou" in nota


@pytest.mark.asyncio
async def test_resultado_do_desktop_volta_ao_cerebro_com_o_passo():
    capturado = {}

    async def reenter(session_id, *, user_message, pend, extra_note, slog, trace, steps):
        capturado.update(user_message=user_message, nota=extra_note, steps=steps)
        yield "resposta"

    service = svc.AIService.__new__(svc.AIService)
    service._reenter_cognitive = reenter
    payload = {"status": "ok", "tocando": False, "faixa": 1, "titulo": "Abertura",
               "faixas": [{"n": 1, "titulo": "Abertura", "categoria": "abertura"}]}
    pend = {"player_args": {"acao": "pausar"}, "steps": [{"command": "ls", "ok": True}]}
    saidas = [r async for r in service._resume_after_player(
        "sid", success=True, result=json.dumps(payload), error=None,
        user_message="pausa", pend=pend, slog=None, trace=None,
    )]
    assert saidas == ["resposta"]
    passo = capturado["steps"][-1]
    assert passo["command"] == "player_noticias pausar" and passo["ok"] is True
    assert passo["tool"] == "player_noticias" and "pausado" in passo["output"]
    assert len(capturado["steps"]) == 2 and capturado["user_message"] == "pausa"


def test_ouvidas_marcadas_e_repeticao_avisada():
    payload = {"status": "ok", "tocando": True, "faixa": 1, "titulo": "CAR", "repetindo": True,
               "faixas": [{"n": 1, "titulo": "CAR", "categoria": "politica"},
                          {"n": 2, "titulo": "Bolsonaro", "categoria": "politica", "ouvida": True}]}
    saida, nota = svc._render_player_result(payload, None)
    assert "2. [politica] Bolsonaro ✓ já ouvida" in saida
    assert "▶ 1. [politica] CAR\n" in saida + "\n"
    assert "recomeçou do início" in nota and "não volte" in nota


def test_rotulo_distingue_do_comeco():
    assert svc._player_label({"acao": "tocar", "incluir_ouvidas": True}) == "player_noticias tocar (do começo)"
    assert svc._player_label({"acao": "tocar"}) == "player_noticias tocar"


# --- session-b0b6852e: categoria herdada e "do começo" sem incluir_ouvidas ---------


@pytest.mark.parametrize("args,pedido,esperado", [
    # herdou "politica" do turno anterior: a mensagem não cita categoria → edição inteira
    ({"acao": "tocar", "categorias": ["politica"]}, "me conta o resumo de novo", {"acao": "tocar"}),
    # "do comeco" com as três e sem incluir_ouvidas
    ({"acao": "tocar", "categorias": ["politica", "tecnologia", "ia"]}, "do comeco",
     {"acao": "tocar", "incluir_ouvidas": True}),
    ({"acao": "categoria", "categorias": ["politica"]}, "só política",
     {"acao": "categoria", "categorias": ["politica"]}),
    ({"acao": "categoria", "categorias": ["ia", "politica"]}, "e as de IA?",
     {"acao": "categoria", "categorias": ["ia"]}),
    ({"acao": "categoria", "categorias": ["ia"]}, "alguma coisa sobre inteligência artificial",
     {"acao": "categoria", "categorias": ["ia"]}),
    ({"acao": "categoria", "categorias": ["politica"]}, "toca o resto",
     {"acao": "tocar"}),
    ({"acao": "tocar"}, "repete tudo", {"acao": "tocar", "incluir_ouvidas": True}),
    ({"acao": "tocar"}, "toca desde o início", {"acao": "tocar", "incluir_ouvidas": True}),
    ({"acao": "pausar"}, "do começo", {"acao": "pausar"}),  # só tocar/categoria
])
def test_o_pedido_manda_sobre_o_que_o_modelo_herdou(args, pedido, esperado):
    assert svc._player_pelo_pedido(svc._player_args(args), pedido) == esperado


def test_noticias_resumo_tambem_nao_herda_categoria():
    a = {"categorias": ["politica"]}
    assert svc._categorias_pelo_pedido(a, "me conta o resumo de novo") == {}
    a = {"categorias": ["politica"], "atualizar": True}
    assert svc._categorias_pelo_pedido(a, "atualiza as de política") == {
        "categorias": ["politica"], "atualizar": True}
    assert svc._categorias_pelo_pedido({"categorias": "ia"}, "e de IA?") == {"categorias": ["ia"]}


# --- session-95353bdc: a retomada levava o estado de ANTES do comando ------------


def test_retomada_leva_o_estado_novo_do_player():
    velho = {"noticias_player_ativo": "1", "noticias_player_estado": "pausado faixa 1 de 1: Fechamento",
             "client_tools": "[]"}
    payload = {"status": "ok", "tocando": True, "faixa": 1, "titulo": "Abertura",
               "faixas": [{"n": i, "titulo": "x", "categoria": "ia"} for i in range(1, 14)]}
    md = svc._estado_player_no_metadata(velho, payload)
    assert md["noticias_player_estado"] == "tocando faixa 1 de 13: Abertura"
    assert md["client_tools"] == "[]" and velho["noticias_player_estado"].startswith("pausado")
    # parar esvazia: o player sai da nota
    md = svc._estado_player_no_metadata(velho, {"status": "ok", "faixa": 0, "faixas": []})
    assert "noticias_player_ativo" not in md and "noticias_player_estado" not in md
    # erro/sem_player não mexe
    assert svc._estado_player_no_metadata(velho, {"status": "sem_player"}) == velho


@pytest.mark.asyncio
async def test_resume_reentra_com_o_metadata_atualizado():
    capturado = {}

    async def reenter(session_id, *, user_message, pend, extra_note, slog, trace, steps):
        capturado["md"] = pend["metadata"]
        yield "ok"

    service = svc.AIService.__new__(svc.AIService)
    service._reenter_cognitive = reenter
    payload = {"status": "ok", "tocando": True, "faixa": 2, "titulo": "CAR",
               "faixas": [{"n": 1, "titulo": "A"}, {"n": 2, "titulo": "CAR"}]}
    pend = {"player_args": {"acao": "proxima"},
            "metadata": {"noticias_player_estado": "tocando faixa 1 de 2: A"}}
    [r async for r in service._resume_after_player(
        "sid", success=True, result=json.dumps(payload), error=None,
        user_message="pula", pend=pend, slog=None, trace=None)]
    assert capturado["md"]["noticias_player_estado"] == "tocando faixa 2 de 2: CAR"
    assert pend["metadata"]["noticias_player_estado"] == "tocando faixa 1 de 2: A"  # não muta o original


# --- session-df4672fa: fila em código + carga dupla no mesmo pedido -------------


@pytest.mark.parametrize("entrada,saida", [
    ({"acao": "enfileirar", "faixas": [4, "2", 4, 0]}, {"acao": "enfileirar", "faixas": [4, 2], "onde": "proxima"}),
    ({"acao": "enfileirar", "faixas": [3], "onde": "FIM"}, {"acao": "enfileirar", "faixas": [3], "onde": "fim"}),
    ({"acao": "enfileirar", "faixa": 5}, {"acao": "enfileirar", "faixas": [5], "onde": "proxima"}),
    ({"acao": "tirar", "faixas": [2]}, {"acao": "tirar", "faixas": [2]}),
    ({"acao": "tirar"}, {"acao": "estado"}),
    ({"acao": "enfileirar", "faixas": ["x"]}, {"acao": "estado"}),
])
def test_acoes_de_fila_normalizadas(entrada, saida):
    assert svc._player_args(entrada) == saida


def test_segunda_carga_da_mesma_lista_no_mesmo_pedido_nao_sai():
    passos = [{"command": "player_noticias tocar", "tool": "player_noticias", "ok": True}]
    assert svc._lista_ja_carregada(passos, {"acao": "tocar", "incluir_ouvidas": True})
    assert not svc._lista_ja_carregada(passos, {"acao": "categoria", "categorias": ["ia"]})
    passos = [{"command": "player_noticias categoria ia", "tool": "player_noticias", "ok": True}]
    assert svc._lista_ja_carregada(passos, {"acao": "tocar", "categorias": ["ia"]})
    assert not svc._lista_ja_carregada(passos, {"acao": "tocar"})
    passos = [{"command": "player_noticias tocar (do começo)", "tool": "player_noticias", "ok": True}]
    assert svc._lista_ja_carregada(passos, {"acao": "tocar"})
    assert not svc._lista_ja_carregada(passos, {"acao": "faixa", "faixa": 2})


def test_estado_mostra_a_fila():
    payload = {"status": "ok", "tocando": True, "em_andamento": True, "faixa": 1, "titulo": "Investidores",
               "a_seguir": [4, 5],
               "faixas": [{"n": 1, "titulo": "Investidores", "categoria": "ia", "ouvida": True},
                          {"n": 4, "titulo": "Pesquisadores", "categoria": "ia", "fila": 1},
                          {"n": 5, "titulo": "WeMM", "categoria": "ia", "fila": 2}]}
    saida, _ = svc._render_player_result(payload, None)
    assert "A seguir: 4, 5" in saida
    assert "4. [ia] Pesquisadores (fila 1)" in saida and "▶ 1. [ia] Investidores ✓ já ouvida" in saida
    fim = dict(payload, em_andamento=False, tocando=False, a_seguir=[])
    saida, _ = svc._render_player_result(fim, None)
    assert saida.startswith("fila terminou") and "nada (fila vazia)" in saida


def test_retomada_nao_forca_tool_de_novo():
    """session-89e3ac17: a retomada vinha com tool_choice=required e o modelo chamava
    noticias_resumo outra vez. O portão é a expressão do `force_tool_first`."""
    import inspect

    fonte = inspect.getsource(svc.AIService._handle_direct_response)
    # Sem espaços: a expressão ganhou `and _material is None` (28/11, material do turno).
    plana = "".join(fonte.split())
    assert "force_tool_first=(bool(_autoloaded_tools)andnot_actuation_steps" in plana
    assert ")orrecall_forced" in plana
