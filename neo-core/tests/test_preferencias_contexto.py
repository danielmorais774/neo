import json
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

import core.agent.context_selector as modulo
from core.agent.preferencias_contexto import renderizar_preferencias, selecionar_preferencias
from shared.ajustes import Ajustes, Preferencias
from tests.router.test_classifier_truncation import build_sombra
from tests.test_context_selector import _make_decision, _make_selector


def pref(categoria, chave, valor):
    return SimpleNamespace(category=categoria, key=chave, value=valor)


_ITENS = [
    pref("behavior", "respostas_curtas", "Seja conciso nas respostas."),
    pref("tools", "git_commit", "Separe as alterações em commits pequenos."),
    pref("behavior", "revisao_codigo", "Ordene os achados da revisão por impacto."),
    pref("formatting", "planilha_moeda", "Formate moeda da planilha em reais."),
]
_ASSUNTOS = {
    "Criar um commit no Git": ["tools/git_commit"],
    "Revisar mudanças em código": ["behavior/revisao_codigo"],
    "Montar ou editar planilha": ["formatting/planilha_moeda"],
}


@pytest.mark.parametrize(("pedido", "assunto"), [
    ("Registra essas alterações no repositório.", "Criar um commit no Git"),
    ("Record the current changes in version control.", "Criar um commit no Git"),
    ("Dá uma olhada nesse diff e aponta o que pode quebrar.", "Revisar mudanças em código"),
    ("Put these expenses into a workbook.", "Montar ou editar planilha"),
    ("Qual é a diferença entre branch e commit?", None),
    ("Tirei férias e não quero mexer no Git.", None),
])
@pytest.mark.asyncio
async def test_rotulo_da_tarefa_controla_preferencias_no_prompt(monkeypatch, pedido, assunto):
    dono = uuid4()
    ajustes = Ajustes(preferencias=Preferencias(
        por_item=True, contas=[dono], chaves_gerais=["behavior/respostas_curtas"],
        assuntos=_ASSUNTOS,
    ))
    monkeypatch.setattr(modulo, "ajustes", lambda: ajustes)
    resposta = json.dumps({"indice": {
        "nivel": "N0", "passado": "nenhuma", "assuntos_preferencias": [assunto] if assunto else [],
    }})
    router, provider = build_sombra([], resposta)
    rotulo = await router.rotular_indice(
        pedido, None, date(2026, 12, 5), prazo_s=3, assuntos_preferencias=tuple(_ASSUNTOS),
    )
    chamada = provider.calls[0]
    assert pedido == chamada["messages"][-1].content
    sistema = chamada["messages"][0].content
    assert all(item.value not in sistema for item in _ITENS)

    fonte = SimpleNamespace(
        get_preference_items=AsyncMock(return_value=_ITENS),
        get_preferences_text=AsyncMock(),
    )
    seletor = _make_selector(prefs=fonte)
    prompt, trace = await seletor.build_prompt(
        user_message=pedido, user_id=dono, decision=_make_decision(),
        system_context=None, recovered_context=[],
        assuntos_preferencias=rotulo.rotulo.assuntos_preferencias,
    )
    incluidas = {c.key: c.text for c in trace if c.included and c.source == "prefs_por_item"}
    assert incluidas.keys() == {"behavior/respostas_curtas", *_ASSUNTOS.get(assunto, [])}
    assert all(texto in prompt for texto in incluidas.values())
    assert prompt.count("## Preferências do Usuário") == 1
    fonte.get_preference_items.assert_awaited_once_with(user_id=dono, service="neo-desktop")
    fonte.get_preferences_text.assert_not_awaited()


@pytest.mark.asyncio
async def test_conta_nao_autorizada_usa_o_caminho_anterior(monkeypatch):
    ajustes = Ajustes(preferencias=Preferencias(por_item=True, contas=[uuid4()], assuntos=_ASSUNTOS))
    monkeypatch.setattr(modulo, "ajustes", lambda: ajustes)
    fonte = SimpleNamespace(
        get_preference_items=AsyncMock(), get_preferences_text=AsyncMock(return_value=""),
    )
    seletor = _make_selector(prefs=fonte)
    conta = uuid4()
    await seletor.build_prompt(
        user_message="Registre as mudanças", user_id=conta, decision=_make_decision(),
        system_context=None, recovered_context=[], assuntos_preferencias=("Criar um commit no Git",),
    )
    fonte.get_preferences_text.assert_awaited_once_with(user_id=conta, service="neo-desktop")
    fonte.get_preference_items.assert_not_awaited()


def test_orcamento_pula_item_grande_e_reaproveita_a_vaga():
    preferencias = [
        pref("tools", "git_commit_longo", "Use git " + "explicação " * 100),
        pref("tools", "git_commit_curto", "Um commit por mudança de Git."),
        pref("behavior", "respostas_curtas", "Use frases curtas."),
    ]
    selecionadas = selecionar_preferencias(
        preferencias, assuntos=("Criar um commit",),
        ajustes=Preferencias(
            chaves_gerais=["behavior/respostas_curtas"],
            assuntos={"Criar um commit": ["tools/git_commit_longo", "tools/git_commit_curto"]},
        ),
        orcamento=30, contar_tokens=lambda texto: len(texto.split()),
    )
    por_chave = {c.key: c for c in selecionadas}
    assert por_chave["tools/git_commit_longo"].skip_reason == "budget"
    assert por_chave["tools/git_commit_curto"].included
    assert por_chave["behavior/respostas_curtas"].included
    bloco = renderizar_preferencias(selecionadas)
    assert len(bloco.split()) == sum(c.est_tokens for c in selecionadas if c.included) <= 30


def test_ignoradas_e_invalidas_ficam_fora_mesmo_se_rotulo_incluir():
    mapeadas = ["oauth/rust_oauth", "Model-Config/rust_model", "intent_router/rust_router",
                "tools/rust_velha", "tools/rust_atual"]
    selecionadas = selecionar_preferencias([
        pref("oauth", "rust_oauth", "oauth figurativo"),
        pref("Model-Config", "rust_model", "id de modelo fictício"),
        pref("intent_router", "rust_router", "regra interna fictícia"),
        pref("tools", "rust_velha", "Use a versão antiga de Rust."),
        pref("tools", "rust_atual", "Use a versão atual de Rust."),
        pref("tools", "trust", "Use trust como palavra de teste."),
    ], assuntos=("Programar em Rust", "Rótulo inventado"), ajustes=Preferencias(
        chaves_ignoradas=["tools/rust_velha"], assuntos={"Programar em Rust": mapeadas},
    ), orcamento=500, contar_tokens=len)
    assert [c.key for c in selecionadas if c.included] == ["tools/rust_atual"]
    assert {c.key for c in selecionadas} == {"tools/rust_velha", "tools/rust_atual", "tools/trust"}
