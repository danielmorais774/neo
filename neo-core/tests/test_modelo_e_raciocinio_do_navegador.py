"""O hy4-flash no select do navegador do servidor, e o raciocínio escolhido no painel.

28/11: o select do "Subagente (browser-use)" só oferece modelos que leem imagem,
e a marca do catálogo era digitada à mão — 8 dos 26 modelos do OpenRouter
estavam marcados como cegos e liam imagem, o hy4-flash entre eles. E o
raciocínio do slot não tinha controle: o GLM 5.3 gastava a saída inteira
pensando (sessões 04a88f81 e 56629bdc).
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from core.jobs.runner_browser import pedido_de_raciocinio_para
from core.llm import catalog
from modules.llm_catalog import gateway, store
from modules.model_config import store as model_store
from tests.test_llm_catalog import _model_row, env  # noqa: F401 — fixture

LISTA = {
    "tencent/hy4-flash": ["text", "image"],
    "deepseek/deepseek-v4.1-flash": ["text", "image"],
    "deepseek-cego/x": ["text"],
}


def test_correcao_so_sobe_cego_para_ve():
    linhas = [
        SimpleNamespace(model_id="tencent/hy4-flash", vision=False),
        SimpleNamespace(model_id="deepseek/deepseek-v4.1-flash@fireworks", vision=False),
        SimpleNamespace(model_id="deepseek-cego/x", vision=True),
        SimpleNamespace(model_id="nao/listado", vision=False),
    ]
    marcar, avisos = gateway.correcoes(linhas, LISTA)
    assert [m.model_id for m in marcar] == [
        "tencent/hy4-flash", "deepseek/deepseek-v4.1-flash@fireworks",
    ]
    assert avisos == ["deepseek-cego/x"]


@pytest.fixture
def _gateway(monkeypatch):
    async def _lista(**_):
        return LISTA

    monkeypatch.setattr(gateway, "modalidades", _lista)


@pytest.mark.asyncio
async def test_sincronizar_marca_o_que_o_gateway_diz_que_le_imagem(env, _gateway):  # noqa: F811
    await store.refresh(env.db, env.router)
    # Cadastrado à mão, sem visão (o checkbox nasce desmarcado), antes da sincronização.
    with env.db._factory() as s:
        from db.models.llm_catalog import LLMModel

        s.add(LLMModel(provider="openrouter", model_id="tencent/hy4-flash", label="hy4", vision=False))
        s.commit()
    await store.refresh(env.db, env.router)
    assert catalog.supports_vision("tencent/hy4-flash") is False

    corrigidos = await store.sincronizar_visao(env.db, env.router)

    assert "tencent/hy4-flash" in corrigidos
    assert catalog.supports_vision("tencent/hy4-flash") is True
    assert await store.sincronizar_visao(env.db, env.router) == []


@pytest.mark.asyncio
async def test_cadastrar_modelo_do_openrouter_pega_a_visao_do_gateway(env, _gateway):  # noqa: F811
    await store.refresh(env.db, env.router)
    await store.create_model(env.db, env.router, "openrouter", {"model_id": "tencent/hy4-flash"})
    assert catalog.supports_vision("tencent/hy4-flash") is True


@pytest.mark.asyncio
async def test_hy4_entra_no_slot_e_o_raciocinio_e_guardado(env, _gateway):  # noqa: F811
    await store.refresh(env.db, env.router)
    await store.create_model(env.db, env.router, "openrouter", {"model_id": "tencent/hy4-flash"})

    salvo = await model_store.set_model_config(
        env.db, "browser_agent", "openrouter", "tencent/hy4-flash", raciocinio="desligado"
    )
    assert salvo == {"provider": "openrouter", "model": "tencent/hy4-flash", "raciocinio": "desligado"}

    # Trocar só o modelo (ou renomeá-lo no catálogo) não desfaz a escolha.
    model_store.invalidate_cache()
    outra = await model_store.set_model_config(
        env.db, "browser_agent", "openrouter", "google/gemini-3.1-flash-lite"
    )
    assert outra["raciocinio"] == "desligado"

    # Valor inválido volta ao padrão do slot; slot sem a escolha não ganha a chave.
    assert model_store.normalize("browser_agent", "openrouter", "tencent/hy4-flash", "x")[
        "raciocinio"
    ] == "teto"
    assert "raciocinio" not in model_store.normalize("cognitive", "openrouter", "a/b", "desligado")


def test_catalogo_do_painel_manda_as_opcoes_so_no_slot_que_tem():
    payload = model_store.build_catalog([], {})
    papeis = {r["key"]: r for r in payload["roles"]}
    assert [o["value"] for o in papeis["browser_agent"]["reasoning_options"]] == [
        "desligado", "teto", "livre",
    ]
    assert "reasoning_options" not in papeis["cognitive"]
    assert "tencent/hy4-flash" in papeis["browser_agent"]["suggested_models"]["openrouter"]


@pytest.mark.parametrize(
    ("escolha", "esperado"),
    [("desligado", {"enabled": False}), ("teto", {"max_tokens": 2000}), ("livre", None)],
)
def test_escolha_vira_o_campo_do_openrouter(escolha, esperado):
    assert pedido_de_raciocinio_para(escolha, 2000) == esperado
    assert pedido_de_raciocinio_para("teto", 0) is None


@pytest.mark.asyncio
async def test_banco_ja_certo_com_memoria_velha_rele(env, _gateway):  # noqa: F811
    """Corrigido por outro processo: a sincronização do painel ainda relê a memória."""
    from db.models.llm_catalog import LLMModel

    await store.refresh(env.db, env.router)
    with env.db._factory() as s:
        s.add(LLMModel(provider="openrouter", model_id="tencent/hy4-flash", label="hy4", vision=False))
        s.commit()
    await store.refresh(env.db, env.router)
    with env.db._factory() as s:
        linha = s.query(LLMModel).filter(LLMModel.model_id == "tencent/hy4-flash").one()
        linha.vision = True
        s.commit()
    assert catalog.supports_vision("tencent/hy4-flash") is False

    assert "tencent/hy4-flash" not in await store.sincronizar_visao(env.db, env.router)
    assert catalog.supports_vision("tencent/hy4-flash") is True
    # Já sincronizado de tudo: chamar de novo não muda nada nem relê à toa.
    assert await store.sincronizar_visao(env.db, env.router) == []
