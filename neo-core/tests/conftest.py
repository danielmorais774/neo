"""Fixtures de todos os testes do neo-core."""

import pytest


@pytest.fixture(autouse=True)
def _sem_lista_do_openrouter(monkeypatch):
    """O catálogo confere a visão com o OpenRouter (rede): nos testes, lista vazia.

    Quem testa a sincronização sobrescreve `gateway.modalidades`.
    """
    from modules.llm_catalog import gateway

    async def _vazia(**_):
        return {}

    monkeypatch.setattr(gateway, "modalidades", _vazia)
