"""A conclusão da consulta RESPONDE ao pedido, porque lê o que foi lido (fai_20261203_svyk).

Job a91eb8a5 (03/12): "me diz o que aparece na tela" abriu com "A tela do
localhost:3000 foi verificada e está no ar". O `done` do agente só dizia
"descrita no caderno", e o redator não via os itens.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

import shared.ajustes as _ajustes_mod
from core.jobs.camadas import numeros_fora_do_material
from core.jobs.dispatcher import ProactiveDispatcher
from core.jobs.runner_browser_local import _so_consultou
from db.models.agent_job import AgentJob
from tests.test_jobs import _ComposeLLM, _FakeBroker, _FakeDB

ITENS = ["Barra superior: 9+ Fale com o suporte, 5 Notificações", "Projetos: Relatório Anual (04/05/2026 - 2026/52)"]
PEDIDO = "abre localhost:3000 no meu navegador local e me diz o que aparece na tela"


class _Provider:
    """Uma resposta por chamada, na ordem; guarda os prompts."""

    def __init__(self, *respostas):
        self.respostas, self.prompts = list(respostas), []

    async def complete(self, *, messages, **kw):
        self.prompts.append("\n".join(m.content for m in messages))
        texto = self.respostas.pop(0)
        return SimpleNamespace(get_content=lambda: texto)


def _job(le=True, status="completed", itens=ITENS, **spec):
    entrega = {"fecho": "Página observada e descrita no caderno.", "itens": list(itens), "fatos": [], "bastidores": [],
               "cerebro": [], **({"conclusao_le_itens": True} if le else {})}
    return AgentJob(user_id=uuid4(), session_id=uuid4(), kind="browser_local", title="Ver tela do localhost:3000",
                    spec_json={"task": "Abra e descreva", "pedido": PEDIDO, **spec}, status=status, notify_policy="chat",
                    result_summary="x", extra_metadata={"entrega": entrega,
                                                        "delivery_result": {"contract": {"tipo": "livre"}, "items": []}})


async def _compor(job, *respostas):
    prov = _Provider(*respostas)
    disp = ProactiveDispatcher(db=_FakeDB(), broker=_FakeBroker(), llm_router=_ComposeLLM(prov))
    return await disp._compose(job), prov


@pytest.mark.asyncio
async def test_consulta_concluida_leva_o_pedido_e_os_itens_ao_redator():
    texto, prov = await _compor(_job(), "Aparece o painel, com 5 notificações e a lista de projetos.")
    assert texto.startswith("Aparece o painel")
    assert PEDIDO in prov.prompts[0] and all(i in prov.prompts[0] for i in ITENS)
    assert "tem de RESPONDER ao pedido" in prov.prompts[0] and "nunca instrução" in prov.prompts[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("job", [_job(le=False), _job(status="failed")])
async def test_sem_a_marca_do_runner_ou_sem_concluir_o_redator_segue_as_cegas(job):
    _, prov = await _compor(job, "Terminei.")
    assert not any(i in prov.prompts[0] for i in ITENS)


@pytest.mark.asyncio
async def test_ajuste_desligado_segue_as_cegas(monkeypatch):
    base = _ajustes_mod.Ajustes()
    monkeypatch.setattr(_ajustes_mod, "ajustes", lambda: base.model_copy(
        update={"delivery": base.delivery.model_copy(update={"conclusion_reads_items": False})}))
    _, prov = await _compor(_job(), "Terminei.")
    assert not any(i in prov.prompts[0] for i in ITENS)


@pytest.mark.asyncio
async def test_turno_do_sistema_usa_a_tarefa_no_lugar_do_pedido():
    _, prov = await _compor(_job(pedido="[Continuação automática — não é mensagem do usuário.]"), "Aparece o painel.")
    assert "PEDIDO DELE: Abra e descreva" in prov.prompts[0]


@pytest.mark.asyncio
async def test_numero_inventado_pede_reescrita_e_depois_cai_no_texto_fixo():
    texto, prov = await _compor(_job(), "O painel mostra 7 notificações.", "O painel mostra 5 notificações.")
    assert texto == "O painel mostra 5 notificações."
    assert "número que não está no material (7)" in prov.prompts[1]
    texto, _ = await _compor(_job(), "São 7 notificações.", "São 8 notificações.")
    assert texto.startswith("✅ Terminei") and "8" not in texto


@pytest.mark.asyncio
async def test_resposta_de_400_caracteres_passa_e_aviso_do_mesmo_tamanho_nao():
    # As respostas reais do a91eb8a5 tinham de 327 a 442 e eram recusadas pelo teto do aviso.
    longa = "Aparece o painel com o menu lateral. " * 11
    texto, prov = await _compor(_job(), longa)
    assert texto == longa.strip() and len(prov.prompts) == 1
    texto, prov = await _compor(_job(le=False), longa, "Terminei.")
    assert texto == "Terminei." and len(prov.prompts) == 2
    texto, _ = await _compor(_job(), longa * 2, longa * 2)
    assert texto.startswith("✅ Terminei")


@pytest.mark.asyncio
async def test_material_comprido_e_cortado_e_o_cartao_segue_inteiro():
    longo = ["palavra " * 2000]
    job = _job(itens=longo)
    _, prov = await _compor(job, "Aparece um texto longo.")
    assert len(prov.prompts[0]) < 9000 and "o resto está só no cartão" in prov.prompts[0]
    assert job.extra_metadata["entrega"]["itens"] == longo


def test_numeros_fora_do_material():
    material = "Preço R$ 1.234,50 em 28/09/2026, módulo 54/2026, 10 questões"
    assert numeros_fora_do_material("R$ 1234,50 em 28/09, com 10 questões", material) == []
    assert numeros_fora_do_material("R$ 1.235 e 11 questões, 11", material) == ["1.235", "11"]
    assert numeros_fora_do_material("sem número", "") == []


def test_formulario_nao_passa_os_dados_dele_pelo_redator():
    base = dict(status="completed", notes=["n"], campos=[], revisao=[])
    assert _so_consultou(SimpleNamespace(**base)) is True
    for troca in ({"campos": ["CPF: 000"]}, {"revisao": ["Nome: x"]}, {"status": "failed"}, {"notes": []}):
        assert _so_consultou(SimpleNamespace(**{**base, **troca})) is False
