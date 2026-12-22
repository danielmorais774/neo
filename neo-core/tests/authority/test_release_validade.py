"""fai_20261121_rmr5 — liberação aprovada vence e só vale na conversa onde foi pedida.

Caso real: uma liberação de DADO (CPF e e-mail para um endereço), aprovada em 03/10
numa auditoria e nunca usada, cobriu em 21/11 um e-mail sem relação, de outra
conversa, para o mesmo endereço.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from core.authority import TurnAuthority, covering_release, evaluate
from core.release import ReleaseError
from core.release.service import ReleaseService, aprovada_vencida
from db.models.release_request import STATUS_APROVADA, STATUS_USADA, ReleaseRequest
from tests.authority.test_release_service import _DB

EMAIL = {"para": "alguem@x.test", "assunto": "oi", "corpo": "texto"}


def _rel(*, horas=1, sessao=None, status=STATUS_APROVADA):
    return ReleaseRequest(
        id=uuid4(), user_id=uuid4(), session_id=sessao, campos=["pks:cpf"], destino_tipo="email",
        destino="alguem@x.test", finalidade="teste", status=status,
        decided_at=datetime.utcnow() - timedelta(hours=horas), risco_motivos=[],
    )


# ── o prazo depois de aprovar ────────────────────────────────────────────

def test_aprovada_ha_pouco_vale_e_a_de_semanas_atras_venceu():
    assert not aprovada_vencida(_rel(horas=1))
    assert aprovada_vencida(_rel(horas=24 * 49))  # 03/10 → 21/11


def test_o_prazo_vem_do_neo_toml(monkeypatch):
    import shared.ajustes as aj

    monkeypatch.setattr(aj, "ajustes", lambda: SimpleNamespace(liberacao=SimpleNamespace(validade_apos_aprovar_h=2)))
    assert aprovada_vencida(_rel(horas=3)) and not aprovada_vencida(_rel(horas=1))


def test_so_aprovada_vence():
    assert not aprovada_vencida(_rel(horas=24 * 49, status=STATUS_USADA))
    sem_data = _rel()
    sem_data.decided_at = None
    assert not aprovada_vencida(sem_data)


@pytest.mark.asyncio
async def test_consumir_uma_vencida_e_recusado_e_ela_nao_vira_usada():
    db = _DB()
    velha = _rel(horas=24 * 49)
    db.store[velha.id] = velha
    with pytest.raises(ReleaseError) as erro:
        await ReleaseService(db).consume(velha.id)
    assert erro.value.code == "vencida"
    assert velha.status == STATUS_APROVADA


@pytest.mark.asyncio
async def test_consumir_uma_dentro_do_prazo_continua_funcionando():
    db = _DB()
    nova = _rel(horas=1)
    db.store[nova.id] = nova
    await ReleaseService(db).consume(nova.id)
    assert nova.status == STATUS_USADA


# ── a conversa onde foi pedida ───────────────────────────────────────────

def test_liberacao_de_outra_conversa_nao_cobre():
    pedida_em = uuid4()
    rel = [_rel(sessao=pedida_em)]
    assert covering_release("email_send", EMAIL, rel, session_id=pedida_em) is not None
    assert covering_release("email_send", EMAIL, rel, session_id=uuid4()) is None


def test_comparacao_da_conversa_aceita_texto_e_uuid():
    pedida_em = uuid4()
    assert covering_release("email_send", EMAIL, [_rel(sessao=pedida_em)], session_id=str(pedida_em)) is not None


def test_sem_conversa_dos_dois_lados_vale_so_o_destino_como_antes():
    assert covering_release("email_send", EMAIL, [_rel(sessao=None)], session_id=uuid4()) is not None
    assert covering_release("email_send", EMAIL, [_rel(sessao=uuid4())], session_id=None) is not None


def test_o_portao_usa_a_conversa_do_turno():
    pedida_em = uuid4()
    rel = [_rel(sessao=pedida_em)]
    outra = TurnAuthority(session_id=uuid4())
    outra.taint("email_message")
    mesma = TurnAuthority(session_id=pedida_em)
    mesma.taint("email_message")
    assert evaluate("email_send", outra, EMAIL, approved=rel).release_id is None
    assert evaluate("email_send", mesma, EMAIL, approved=rel).release_id == str(rel[0].id)
