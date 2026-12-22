"""`file_save` de bytes idênticos a um arquivo da conversa devolve o `file_id` que já existia.

Sessão 6d398b86 (05/12): o anexo do e-mail foi extraído de novo, copiado no sandbox e
publicado com `file_save` quatro vezes. Cinco `file_id`s com o mesmo sha256 e o mesmo nome,
cada um tomado pelo resto do sistema como "a versão atual". O catálogo deduplica o blob,
mas cria uma linha por ingestão.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from core.files.executor import FilesExecutor


class _Store:
    def __init__(self, igual=None, falha=False) -> None:
        self.igual, self.falha = igual, falha
        self.apagados: list = []
        self.retencoes: list = []

    async def harvest(self, path, *, name=None, retention="perm", user_id=None, session_id=None):
        return SimpleNamespace(id=uuid4(), name=name or "rel.pdf", size_bytes=10, retention=retention)

    async def find_equivalente(self, entry):
        if self.falha:
            raise RuntimeError("banco fora")
        return self.igual

    async def set_retention(self, fid, retention):
        self.retencoes.append((fid, retention))
        self.igual.retention = retention
        return self.igual

    async def delete(self, fid):
        self.apagados.append(fid)
        return True


def _existente(retention="perm"):
    return SimpleNamespace(id=uuid4(), name="rel.pdf", size_bytes=10, retention=retention)


@pytest.mark.asyncio
async def test_mesmos_bytes_devolvem_o_id_que_ja_existia_e_descartam_a_linha_nova():
    existente = _existente()
    store = _Store(existente)
    out = await FilesExecutor(store).execute("file_save", {"path": "/workspace/ready/rel.pdf"})  # type: ignore[arg-type]
    assert out["file_id"] == str(existente.id)
    assert out["reaproveitado"] is True and "não criei outra versão" in out["message"]
    assert len(store.apagados) == 1 and store.apagados[0] != existente.id


@pytest.mark.asyncio
async def test_anexo_temporario_reaproveitado_vira_perm():
    """`file_save` é sempre permanente: o anexo `temp` do e-mail não pode expirar em 7 dias."""
    existente = _existente("temp")
    store = _Store(existente)
    out = await FilesExecutor(store).execute("file_save", {"path": "/workspace/ready/rel.pdf"})  # type: ignore[arg-type]
    assert store.retencoes == [(existente.id, "perm")]
    assert out["retention"] == "perm"


@pytest.mark.asyncio
async def test_arquivo_novo_segue_o_caminho_de_sempre():
    store = _Store(None)
    out = await FilesExecutor(store).execute("file_save", {"path": "/workspace/out/novo.pdf"})  # type: ignore[arg-type]
    assert "reaproveitado" not in out and not store.apagados


@pytest.mark.asyncio
async def test_falha_na_busca_nunca_impede_publicar():
    out = await FilesExecutor(_Store(_existente(), falha=True)).execute(  # type: ignore[arg-type]
        "file_save", {"path": "/workspace/out/novo.pdf"}
    )
    assert "reaproveitado" not in out and out["file_id"]


@pytest.mark.asyncio
async def test_chave_desligada_cria_uma_linha_por_publicacao(monkeypatch):
    import core.files.executor as ex

    real = ex.ajustes()
    falso = real.model_copy(update={"cerebro": real.cerebro.model_copy(update={"file_save_reaproveita_igual": False})})
    monkeypatch.setattr(ex, "ajustes", lambda: falso)
    store = _Store(_existente())
    out = await FilesExecutor(store).execute("file_save", {"path": "/workspace/out/novo.pdf"})  # type: ignore[arg-type]
    assert "reaproveitado" not in out and not store.apagados


@pytest.mark.asyncio
async def test_store_sem_o_metodo_continua_funcionando():
    """Dublês e stores antigos sem `find_equivalente` não quebram o `file_save`."""
    class _Velho:
        async def harvest(self, path, **kw):
            return SimpleNamespace(id=uuid4(), name="a.pdf", size_bytes=1, retention="perm")

    out = await FilesExecutor(_Velho()).execute("file_save", {"path": "/workspace/a.pdf"})  # type: ignore[arg-type]
    assert out["file_id"] and "reaproveitado" not in out
