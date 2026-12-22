"""G11 — o e-mail de fechamento sai por código, para a equipe, e fecha o chamado."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from core.authority import NEGAR, PRINCIPAL_AGENDA, TurnAuthority, evaluate
from core.jobs.executor import JobToolExecutor
from core.suporte import estados
from core.suporte.fechar import (
    FechamentoRecusado, equipe_do_endereco, escolher_chamado, meta_depois_de_fechar, montar_email,
)
from db.models.agent_job import AgentJob

PR = "https://github.com/danielmorais774/forno-azul-demo/pull/4"
FICHA = {
    "classe": "bug", "regra": "R2", "titulo": "R2: Entrega cobrada em pedido de R$ 80,00 exatos",
    "resumo": "Pedido de R$ 80,00 paga entrega de R$ 8,00.",
    "esperado": "Entrega grátis a partir de R$ 80,00", "atual": "Cobra R$ 8,00",
    "pedido_de_reembolso": True,
    "resposta_sugerida": "Oi! Você tinha razão. Já corrigimos. Nossa equipe fala com você.",
}


def _chamado(estado=estados.PR_ABERTO, de="Maria Silva <cliente@x.test>", **info):
    return AgentJob(
        kind="chamado", title="Chamado: x", status="completed",
        spec_json={"uid": "7", "de": de, "assunto": "Cobraram entrega"},
        extra_metadata={"chamado": {"estado": estado, "ficha": FICHA, "pr_url": PR, "voltas": 0, "historico": [], **info}},
    )


def test_email_de_bug_vai_para_a_equipe_com_o_que_o_codigo_sabe():
    assunto, corpo = montar_email(_chamado())
    assert assunto.startswith("[Resolvido] R2: Entrega cobrada") and assunto.endswith("(PR #4)")
    assert PR in corpo and "Maria Silva" in corpo        # o nome vem do "De" que o Daniel mandou
    assert "decisão do suporte" in corpo and "nada foi prometido" in corpo
    assert "> Oi! Você tinha razão" in corpo             # o rascunho vai citado, para o suporte decidir
    # nada que o código não verificou:
    assert "conferi" not in corpo.lower() and "revisado" not in corpo.lower()


def test_email_de_resposta_pronta():
    c = _chamado(estados.RESPOSTA_PRONTA, pr_url="")
    assunto, corpo = montar_email(c)
    assert assunto == "[Para responder] Cobraram entrega" and "Nada foi respondido ao cliente" in corpo


@pytest.mark.parametrize("estado", [estados.FICHA_PRONTA, estados.SUSPEITO, estados.CODANDO, estados.RESOLVIDO])
def test_outros_estados_nao_fecham(estado):
    with pytest.raises(FechamentoRecusado):
        montar_email(_chamado(estado))


def test_sem_pr_gravado_nao_fecha_como_corrigido():
    with pytest.raises(FechamentoRecusado, match="PR"):
        montar_email(_chamado(pr_url=""))


def test_escolha_sem_chute():
    a, b = _chamado(), _chamado()
    assert escolher_chamado([a, _chamado(estados.SUSPEITO)]) is a
    with pytest.raises(FechamentoRecusado, match="2 chamados"):
        escolher_chamado([a, b])
    with pytest.raises(FechamentoRecusado):
        escolher_chamado([_chamado(estados.SUSPEITO)])


def test_alias_da_equipe():
    assert equipe_do_endereco("conta2@example.com") == "conta2+equipe@example.com"
    assert equipe_do_endereco("conta8@example.com", "time") == "conta8+time@example.com"
    with pytest.raises(FechamentoRecusado):
        equipe_do_endereco("")


def test_estado_depois_de_fechar():
    c = _chamado()
    meta = meta_depois_de_fechar(c, para="s+equipe@x.test", message_id="<m>")
    assert meta["chamado"]["estado"] == estados.RESOLVIDO and meta["chamado"]["equipe_avisada"]["para"] == "s+equipe@x.test"
    assert meta_depois_de_fechar(_chamado(estados.RESPOSTA_PRONTA), para="p")["chamado"]["estado"] == estados.ENCERRADO


def test_a_tabela_tem_a_nova_transicao():
    assert estados.avancar(estados.PR_ABERTO, "correcao_confirmada").estado == estados.RESOLVIDO
    with pytest.raises(estados.TransicaoInvalida):
        estados.avancar(estados.FICHA_PRONTA, "correcao_confirmada")


def test_agenda_nao_fecha():
    assert evaluate("chamado_fechar", TurnAuthority(principal=PRINCIPAL_AGENDA)).efeito == NEGAR


class _Db:
    def __init__(self, *jobs):
        self.jobs = {j.id: j for j in jobs}

    async def update_agent_job(self, job_id, **campos):
        for k, v in campos.items():
            setattr(self.jobs[job_id], k, v)

    async def list_agent_jobs(self, user_id=None, *, statuses=None, limit=20, kind=None):
        return [j for j in self.jobs.values() if kind is None or j.kind == kind]


def _ex(db, enviar):
    jm = SimpleNamespace(chamado_enviar_equipe=enviar)
    return JobToolExecutor(db=db, job_manager=jm, user_id=uuid.uuid4(), session_id=uuid.uuid4())


@pytest.mark.asyncio
async def test_tool_envia_e_fecha_uma_vez_so():
    c = _chamado()
    enviados = []

    async def enviar(assunto, corpo):
        enviados.append((assunto, corpo))
        return {"para": "s+equipe@x.test", "message_id": "<m>"}

    ex = _ex(_Db(c), enviar)
    r = await ex._chamado_fechar({})
    assert r["ok"] and r["para"] == "s+equipe@x.test" and "EQUIPE" in r["note"]
    assert c.extra_metadata["chamado"]["estado"] == estados.RESOLVIDO
    r2 = await ex._chamado_fechar({})            # não reenvia "por garantia"
    assert not r2["ok"] and len(enviados) == 1


@pytest.mark.asyncio
async def test_email_que_nao_saiu_deixa_o_chamado_aberto():
    c = _chamado()

    async def enviar(assunto, corpo):
        raise RuntimeError("smtp fora")

    r = await _ex(_Db(c), enviar)._chamado_fechar({})
    assert not r["ok"] and "continua aberto" in r["error"]
    assert c.extra_metadata["chamado"]["estado"] == estados.PR_ABERTO


# ── encerrar sem e-mail (fai_20261209_529d: o 9bc61afc não tinha como sair) ──

def test_todo_estado_encerravel_tem_a_transicao_na_tabela():
    from core.suporte.fechar import ENCERRAVEIS

    for estado in ENCERRAVEIS:
        assert estados.avancar(estado, "daniel_encerrou").estado == estados.ENCERRADO


@pytest.mark.asyncio
@pytest.mark.parametrize("estado", [estados.RESPOSTA_PRONTA, estados.SUSPEITO, estados.FICHA_PRONTA])
async def test_sem_email_encerra_sem_enviar_nada(estado):
    c = _chamado(estado)

    async def enviar(assunto, corpo):
        raise AssertionError("não devia mandar e-mail")

    r = await _ex(_Db(c), enviar)._chamado_fechar({"sem_email": True})
    assert r["ok"] and "SEM e-mail" in r["note"]
    assert c.extra_metadata["chamado"]["estado"] == estados.ENCERRADO
    assert [h["estado"] for h in c.extra_metadata["chamado"]["historico"]] == [estados.ENCERRADO]


@pytest.mark.asyncio
async def test_sem_email_com_dois_abertos_pede_o_id_e_com_o_id_encerra_o_certo():
    a, b = _chamado(estados.RESPOSTA_PRONTA), _chamado(estados.SUSPEITO)

    async def enviar(assunto, corpo):
        raise AssertionError("não devia mandar e-mail")

    ex = _ex(_Db(a, b), enviar)
    r = await ex._chamado_fechar({"sem_email": True})
    assert not r["ok"] and "Pergunte ao Daniel" in r["error"]
    r = await ex._chamado_fechar({"sem_email": True, "chamado": str(b.id)[:8]})
    assert r["ok"] and b.extra_metadata["chamado"]["estado"] == estados.ENCERRADO
    assert a.extra_metadata["chamado"]["estado"] == estados.RESPOSTA_PRONTA


@pytest.mark.asyncio
async def test_sem_email_nao_encerra_com_o_coder_trabalhando():
    c = _chamado(estados.CODANDO)

    async def enviar(assunto, corpo):
        raise AssertionError("não devia mandar e-mail")

    r = await _ex(_Db(c), enviar)._chamado_fechar({"sem_email": True, "chamado": str(c.id)[:8]})
    assert not r["ok"] and "codando" in r["error"]
