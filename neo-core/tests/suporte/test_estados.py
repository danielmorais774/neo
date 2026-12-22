"""G3 — a máquina de estados do chamado: em código, com teto de voltas."""

from __future__ import annotations

import pytest

from core.suporte import estados as e


def _anda(estado, *eventos, voltas=0, max_voltas=2):
    passo = e.Passo(estado, voltas)
    for ev in eventos:
        passo = e.avancar(passo.estado, ev, voltas=passo.voltas, max_voltas=max_voltas)
    return passo


def test_caminho_feliz_do_bug_ate_resolvido():
    passo = _anda(
        e.RECEBIDO, "iniciar_triagem", "triada_bug", "daniel_abriu", "coder_iniciou", "pr_aberto",
        "revisor_iniciou", "revisor_aprovou", "preview_ok", "merge_visto", "producao_ok",
    )
    assert passo.estado == e.RESOLVIDO and e.terminal(passo.estado)


@pytest.mark.parametrize("classe,esperado", [
    ("bug", e.FICHA_PRONTA),
    ("nao_e_bug", e.RESPOSTA_PRONTA),
    ("falta_informacao", e.RESPOSTA_PRONTA),
    ("suspeito", e.SUSPEITO),
])
def test_cada_classe_da_triagem_vai_para_o_seu_estado(classe, esperado):
    assert e.avancar(e.TRIANDO, e.evento_da_triagem(classe)).estado == esperado


def test_classe_desconhecida_levanta():
    with pytest.raises(e.TransicaoInvalida):
        e.evento_da_triagem("urgente")


def test_suspeito_nunca_chega_a_issue_nem_coder():
    for ev in ("daniel_abriu", "coder_iniciou", "pr_aberto"):
        with pytest.raises(e.TransicaoInvalida):
            e.avancar(e.SUSPEITO, ev)


def test_evento_fora_da_tabela_nao_e_ignorado():
    with pytest.raises(e.TransicaoInvalida, match="não vale"):
        e.avancar(e.FICHA_PRONTA, "merge_visto")


def test_duas_voltas_de_ajuste_e_a_terceira_pergunta():
    # A volta conta quando o coder AJUSTA, não quando o revisor pede.
    p = _anda(e.REVISANDO, "revisor_pediu_ajuste")
    assert (p.estado, p.voltas, p.pergunta) == (e.AJUSTANDO, 0, False)
    p = _anda(p.estado, "coder_ajustou", voltas=p.voltas)
    assert (p.estado, p.voltas) == (e.REVISANDO, 1)
    p = _anda(p.estado, "revisor_pediu_ajuste", "coder_ajustou", voltas=p.voltas)
    assert (p.estado, p.voltas) == (e.REVISANDO, 2)
    p = _anda(p.estado, "revisor_pediu_ajuste", voltas=p.voltas)
    assert (p.estado, p.voltas, p.pergunta) == (e.AGUARDANDO_DANIEL, 2, True)


def test_pedido_que_nao_vira_ajuste_nao_gasta_volta():
    """Ensaio do F5: o ajuste travou (coder_falhou) e mesmo assim a volta tinha sido gasta."""
    p = _anda(e.REVISANDO, "revisor_pediu_ajuste", "coder_falhou")
    assert (p.estado, p.voltas) == (e.AGUARDANDO_DANIEL, 0)
    p = _anda(e.REVISANDO, "revisor_pediu_ajuste", "ajuste_nao_enviado")
    assert p.voltas == 0


def test_o_teto_vem_do_parametro():
    p = e.avancar(e.REVISANDO, "revisor_pediu_ajuste", voltas=0, max_voltas=0)
    assert p.estado == e.AGUARDANDO_DANIEL and p.pergunta


def test_preview_que_falha_pede_ajuste_e_respeita_o_teto():
    p = e.avancar(e.VERIFICANDO_PREVIEW, "preview_falhou", voltas=1, max_voltas=2)
    assert (p.estado, p.voltas) == (e.AJUSTANDO, 1)
    assert e.avancar(e.VERIFICANDO_PREVIEW, "preview_falhou", voltas=2, max_voltas=2).pergunta


def test_depois_da_pergunta_o_daniel_decide():
    assert e.avancar(e.AGUARDANDO_DANIEL, "daniel_mandou_ajustar").estado == e.AJUSTANDO
    assert e.avancar(e.AGUARDANDO_DANIEL, "daniel_encerrou").estado == e.ENCERRADO


def test_triagem_que_falhou_pode_ser_refeita():
    assert _anda(e.TRIANDO, "triagem_falhou", "refazer").estado == e.TRIANDO


def test_fora_do_escopo_descarta_e_e_terminal():
    passo = e.avancar(e.TRIANDO, e.evento_da_triagem("fora_do_escopo"))
    assert passo.estado == e.DESCARTADO and e.terminal(passo.estado)
