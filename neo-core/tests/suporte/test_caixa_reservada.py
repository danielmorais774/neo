"""A caixa de suporte não atrapalha o "email do Neo" de sempre (tools sem rótulo)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.mailbox.client import MailboxError
from core.mailbox.tools import MailboxToolExecutor


def _caixa(label, address):
    return SimpleNamespace(
        id=label, label=label, kind="email",
        fields={"address": address, "imap_host": "imap.test"},
    )


class _Cofre:
    def __init__(self, caixas):
        self.caixas = caixas

    async def list_by_kind(self, kind):
        return list(self.caixas)

    async def resolve(self, label):
        for c in self.caixas:
            if c.label == label:
                return c, "segredo"
        return None

    async def touch(self, _id):
        return None


def _reservar(monkeypatch, rotulo):
    import shared.ajustes as aj

    monkeypatch.setattr(aj, "ajustes", lambda: SimpleNamespace(suporte=SimpleNamespace(credencial=rotulo)))


PESSOAL = _caixa("email-pessoal-do-neo", "neo@x.test")
SUPORTE = _caixa("suporte-forno-azul", "suporte@x.test")


@pytest.mark.asyncio
async def test_sem_rotulo_usa_a_pessoal_e_ignora_a_de_suporte(monkeypatch):
    _reservar(monkeypatch, "suporte-forno-azul")
    conn, label = await MailboxToolExecutor(_Cofre([SUPORTE, PESSOAL]))._mailbox(None)
    assert label == "email-pessoal-do-neo" and conn["address"] == "neo@x.test"


@pytest.mark.asyncio
async def test_com_rotulo_explicito_usa_a_de_suporte(monkeypatch):
    _reservar(monkeypatch, "suporte-forno-azul")
    conn, label = await MailboxToolExecutor(_Cofre([SUPORTE, PESSOAL]))._mailbox("suporte-forno-azul")
    assert label == "suporte-forno-azul"


@pytest.mark.asyncio
async def test_so_a_de_suporte_cadastrada_ainda_e_usada(monkeypatch):
    _reservar(monkeypatch, "suporte-forno-azul")
    _, label = await MailboxToolExecutor(_Cofre([SUPORTE]))._mailbox(None)
    assert label == "suporte-forno-azul"


@pytest.mark.asyncio
async def test_sem_reserva_configurada_duas_caixas_continuam_exigindo_escolha(monkeypatch):
    _reservar(monkeypatch, "")
    with pytest.raises(MailboxError, match="mais de uma caixa"):
        await MailboxToolExecutor(_Cofre([SUPORTE, PESSOAL]))._mailbox(None)


@pytest.mark.asyncio
async def test_duas_livres_alem_da_reservada_exigem_escolha(monkeypatch):
    _reservar(monkeypatch, "suporte-forno-azul")
    outra = _caixa("outra", "o@x.test")
    with pytest.raises(MailboxError, match="mais de uma caixa"):
        await MailboxToolExecutor(_Cofre([SUPORTE, PESSOAL, outra]))._mailbox(None)
