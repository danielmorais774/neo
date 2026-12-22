"""A entrega de uma tarefa sem itens para citar sai do código (E15).

Caso: sessão a74222bf, job c8826fea. As 7 questões que faltavam foram salvas e
a página mostrou 100%, mas o balão abriu com "A ação foi concluída com sucesso:
Confirmação lida na página: «…». confirma o resultado, e os campos envolvidos
estão em Campos preenchidos: - Questão 1 …", com a lista inteira duas vezes. O
redator (modelo) escrevia a introdução com as fichas {{confirmacao}} e
{{campos}}, e o código as trocava por blocos com rótulo que o relatório já cola
logo abaixo. Nas coletas com zero itens, 9 de 10 introduções só repetiam as
lacunas do relatório.
"""
from __future__ import annotations

import pytest

from core.browser_local.driver import BrowserLocalDriver
from core.entrega.adapter import DeliverySession
from core.entrega.redacao import fallback, public_gaps
from core.entrega.terminal import attach_terminal
from tests.browser_local.test_driver import _FakeLLM, _FakeProvider
from tests.browser_local.test_envio_por_item import _RESPONDER
from tests.browser_local.test_ja_estava_feito import _QUADRO, _vivo
from tests.test_camadas_da_entrega import _disp, _job_do_mix

#: O que o redator escreveu no c8826fea, ficha por ficha.
_INTRO_DO_C8826FEA = (
    "A ação foi concluída com sucesso: {{confirmacao}} confirma o resultado, "
    "e os campos envolvidos estão em {{campos}}."
)


async def _faltavam_duas_de_cinco():
    """1–3 salvas à mão; a tarefa passa por elas, responde a 4 e a 5 e para."""
    act, estado, _ = _vivo(total=5)
    estado["marcada"].update({1: 3, 2: 2, 3: 4})
    estado["salva"].update({1, 2, 3})
    passos = [{"thought": f"ver a {n}", "action": "click", "args": {"ref": _QUADRO + n}} for n in (2, 3, 4)]
    for _ in (4, 5):
        passos += [{"thought": "marcar", "action": "click", "args": {"ref": 6}},
                   {"thought": "salvar", "action": "click", "args": {"ref": _RESPONDER}}]
    # O `done` do c8826fea contou errado ("as 4 pendentes" com 7 enviadas).
    passos.append({"action": "done", "args": {"answer": "As 4 questões pendentes foram respondidas."}})
    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(_FakeProvider(passos)), model="fake",
                                delivery_contract={"tipo": "acao"}, operation_id="autorizacao")
    result = await driver.run("responda só as que faltam, sem finalizar")
    assert estado["salva"] == {1, 2, 3, 4, 5}
    return result.delivery_result


def _job_como_o_runner_grava(result: dict):
    """O `extra_metadata` que o `runner_browser_local` grava para um contrato."""
    conclusao, relatorio = fallback(result)
    meta = {
        "delivery_result": result,
        "entrega": {
            "fecho": "", "itens": [], "fatos": [], "bastidores": [], "cerebro": [],
            "conclusao": conclusao, "relatorio": relatorio,
            "conferencia": {"outcome": result["outcome"], "result": result, "checks": [], "raw_notes": []},
        },
    }
    return _job_do_mix(extra_metadata=meta, spec_json={"delivery_contract": result["contract"]},
                       title="Responder questões pendentes do quiz")


@pytest.mark.asyncio
async def test_conclusao_da_acao_conta_o_que_a_tarefa_enviou_e_o_que_ja_estava():
    result = await _faltavam_duas_de_cinco()

    conclusao, relatorio = fallback(result)

    assert conclusao == ("**A página confirmou a ação: 5 de 5 respondidas. Marquei e enviei 2 (4–5). "
                         "Já estavam marcadas: 1–3.**")
    assert "As 4" not in conclusao + relatorio, "a contagem é do livro, não do `done`"
    assert relatorio.count("Questão 4 ✓") == 1


@pytest.mark.asyncio
async def test_acao_nao_passa_pelo_redator_e_o_balao_nao_repete_a_lista():
    result = await _faltavam_duas_de_cinco()
    disp, db, _, provider = _disp(_INTRO_DO_C8826FEA)
    job = _job_como_o_runner_grava(result)

    await disp.dispatch(job)

    assert provider.prompts == [], "sem item para citar, o redator não é chamado"
    balao = db.messages[0]["content"]
    assert balao.startswith("**A página confirmou a ação: 5 de 5 respondidas.")
    assert "confirma o resultado" not in balao and "campos envolvidos" not in balao
    assert balao.count("Questão 4 ✓") == 1, balao
    assert balao.count("Confirmação lida na página") <= 1, balao
    assert "conclusão em código: nenhum item para citar" in job.extra_metadata["entrega"]["conferencia"]["checks"]


@pytest.mark.asyncio
async def test_coleta_sem_item_nenhum_tambem_nao_repete_as_lacunas():
    contrato = {"tipo": "coleta", "quantidade": 2, "campos": ["nome"]}
    terminal = attach_terminal({"status": "failed", "result_summary": "erro"}, {"delivery_contract": contrato})
    job = _job_do_mix(extra_metadata=terminal["extra_metadata"], spec_json={"delivery_contract": contrato})
    disp, _, _, provider = _disp("A conclusão é que a coleta não pôde ser concluída: faltam {{quantidade_faltante}}.")

    texto = await disp._compose(job)

    assert provider.prompts == []
    assert texto == "**Não consegui concluir a consulta.**"


@pytest.mark.asyncio
async def test_coleta_com_itens_continua_com_o_redator():
    from tests.test_delivery_adapters import result_for_dispatch

    disp, _, _, provider = _disp("Encontrei {{1}}.")
    assert await disp._compose(result_for_dispatch()) == "Encontrei Alpha."
    assert len(provider.prompts) == 1


@pytest.mark.asyncio
async def test_ficha_de_bloco_da_acao_nao_vale_nem_com_item():
    """Ação com item (rara) passa pelo redator, mas sem as fichas-bloco."""
    d = DeliverySession({"tipo": "acao"}, operation_id="autorizacao")
    result = d.finish("done")
    result["items"] = [{"fields": {"nome": {"value": "Inscrição"}}}]
    result["effect"] = {"confirmed": True, "excerpt": "Enviado com sucesso", "fields": ["Nome: Teste"]}
    job = _job_como_o_runner_grava(result)
    disp, _, _, provider = _disp(_INTRO_DO_C8826FEA, _INTRO_DO_C8826FEA, _INTRO_DO_C8826FEA)

    texto = await disp._compose(job)

    assert "{{" not in texto and "confirma o resultado" not in texto
    checks = job.extra_metadata["entrega"]["conferencia"]["checks"]
    assert any("bloco não permitido" in c for c in checks), checks
    assert "confirmation_ref" not in provider.prompts[0] and "{{confirmacao}}" not in provider.prompts[0]


def test_bloqueio_no_navegador_local_nao_oferece_o_navegador_local():
    d = DeliverySession({"tipo": "acao"}, operation_id="autorizacao")
    d.ledger.blocker = "a página exige login"
    result = d.finish("failed")
    result["navegador"] = "local"

    conclusao, relatorio = fallback(result)

    assert conclusao == "**A tarefa ficou bloqueada.**"
    assert "A página exige login." in relatorio
    assert "navegador local" not in relatorio


def test_bloqueio_no_navegador_do_servidor_ainda_oferece_o_local():
    d = DeliverySession({"tipo": "coleta", "quantidade": 1, "campos": ["nome"]})
    d.ledger.blocker = "a página exige login"
    conclusao, relatorio = fallback(d.finish("failed"))
    assert conclusao == "**A consulta ficou bloqueada.**"
    assert "A página exige login. Posso tentar pelo seu navegador local?" in relatorio


def test_lacuna_de_acao_nao_fala_em_consulta():
    d = DeliverySession({"tipo": "acao"}, operation_id="autorizacao")
    assert "A tarefa aguarda sua resposta." in public_gaps(d.finish("waiting"))
    assert "consulta" not in public_gaps(d.finish("give_up"))


@pytest.mark.asyncio
async def test_o_navegador_local_marca_a_entrega():
    result = await _faltavam_duas_de_cinco()
    assert result["navegador"] == "local"
