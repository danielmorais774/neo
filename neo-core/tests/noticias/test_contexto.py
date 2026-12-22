"""Pedido curto de continuação ativa a skill de notícias pelo contexto (session-ccb47f10)."""

from __future__ import annotations

import uuid

import pytest

from core.noticias import contexto
from modules.desktop import ai_service as svc


@pytest.mark.parametrize("msg,casa", [
    ("me conta o resumo de novo", True),
    ("me conta o resumo", True),
    ("me fala o resumo das notícias", True),
    ("fala para mim", True),
    ("lê pra mim", True),
    ("quero ouvir", True),
    ("toca o áudio", True),
    # outro assunto ou pedido de FAZER um resumo: não
    ("faz um resumo do pdf", False),
    ("me conta o resumo do livro", False),
    ("o resumo da reunião", False),
    ("Tenta de novo fazer um resumo", False),
    ("Sim, faz a analise e cria o arquivo de resumo", False),
    ("qual o clima hoje?", False),
    ("me conta o resumo de novo, mas antes abre o arquivo do relatório trimestral da empresa", False),
])
def test_afordancia(msg, casa):
    assert contexto.pede_continuacao(msg) is casa


@pytest.mark.asyncio
async def test_skill_por_contexto_exige_a_ancora(monkeypatch):
    estado = {"recente": False}

    async def recente(db, uid, horas):
        return estado["recente"]

    monkeypatch.setattr(contexto, "entrega_recente", recente)
    service = svc.AIService.__new__(svc.AIService)
    service.db = object()
    uid = uuid.uuid4()
    assert await service._skill_por_contexto("me conta o resumo de novo", uid) is None
    estado["recente"] = True
    assert await service._skill_por_contexto("me conta o resumo de novo", uid) == "noticias"
    assert await service._skill_por_contexto("fala para mim", uid) == "noticias"
    assert await service._skill_por_contexto("qual o clima hoje?", uid) is None


@pytest.mark.asyncio
async def test_entrega_recente_sem_db_e_falso():
    assert await contexto.entrega_recente(None, uuid.uuid4(), 6) is False
    assert await contexto.entrega_recente(object(), uuid.uuid4(), 6) is False  # sem get_session
    assert await contexto.entrega_recente(object(), uuid.uuid4(), 0) is False
