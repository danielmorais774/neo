"""``envio_automatico``: e-mail de máquina ou em massa, só pelos cabeçalhos (fai_20261209_529d)."""

from __future__ import annotations

import email

import pytest

from core.mailbox.client import MailSummary, envio_automatico


def _msg(cabecalhos: str) -> email.message.Message:
    return email.message_from_string(f"{cabecalhos}\nSubject: oi\n\ncorpo")


@pytest.mark.parametrize("cabecalhos,trecho", [
    ("From: Conta <conta@servico.test>\nAuto-Submitted: auto-generated", "Auto-Submitted"),
    ("From: Conta <conta@servico.test>\nAuto-Submitted: auto-replied; reason=x", "Auto-Submitted"),
    ("From: Loja <loja@servico.test>\nPrecedence: bulk", "Precedence: bulk"),
    ("From: Lista <lista@servico.test>\nList-Id: <novidades.servico.test>", "lista ou newsletter"),
    ("From: Loja <ofertas@loja.test>\nList-Unsubscribe: <mailto:sair@loja.test>", "lista ou newsletter"),
    ("From: Correio <x@servico.test>\nReturn-Path: <>", "remetente nulo"),
    ("From: Equipe <equipe-noreply@servico.test>", "não recebe resposta"),
    ("From: no-reply@servico.test", "não recebe resposta"),
    ("From: Banco <nao-responda@banco.test>", "não recebe resposta"),
    ("From: MAILER-DAEMON@servico.test", "não recebe resposta"),
])
def test_envio_automatico_pelos_cabecalhos(cabecalhos, trecho):
    assert trecho in envio_automatico(_msg(cabecalhos))


@pytest.mark.parametrize("cabecalhos", [
    "From: Maria Lopes <maria.lopes@cliente.test>",
    "From: Maria <maria@cliente.test>\nAuto-Submitted: no",
    "From: Maria <maria@cliente.test>\nReturn-Path: <maria@cliente.test>",
    # "noreply" no meio de uma palavra não é o marcador
    "From: Arnold <arnold.noreplyson@cliente.test>",
    "From: Reply Tech <contato@replytech.test>",
])
def test_email_de_pessoa_nao_e_automatico(cabecalhos):
    assert envio_automatico(_msg(cabecalhos)) == ""


def test_resumo_so_leva_o_campo_quando_ha_marcador():
    base = dict(uid="1", subject="s", sender="a@b.test", date="", snippet="", unread=True)
    assert "automatico" not in MailSummary(**base).to_dict()
    assert MailSummary(**base, automatic="Precedence: bulk").to_dict()["automatico"] == "Precedence: bulk"
