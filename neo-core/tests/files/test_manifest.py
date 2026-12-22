"""Manifesto de anexos no prompt (docs/file-store-plan.md §5).

O manifesto dá a ficha do arquivo e orienta a leitura pelas tools file_*.
A F9 pode acrescentar prévias das leituras realizadas na mesma conversa.

Testa ``AIService._build_attachments_manifest`` isoladamente (sem LLM, sem db):
usa um catálogo e resumos simulados.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from db.models.stored_file import StoredFile
from modules.desktop.ai_service import AIService


class _FakeStore:
    """Só o que o manifesto usa: get() + manifest_line()."""

    def __init__(self, entries: list[StoredFile]) -> None:
        self._by_id = {str(e.id): e for e in entries}

    async def get(self, file_id):
        return self._by_id.get(str(file_id))

    @staticmethod
    def manifest_line(entry):
        from core.files.store import FileStore

        return FileStore.manifest_line(entry)


def _svc(store) -> AIService:
    """Instância crua só para exercitar o método (sem passar pelo __init__)."""
    svc = AIService.__new__(AIService)
    svc.file_store = store
    svc._session_attachments = {}
    return svc


def _entry(**kw) -> StoredFile:
    base = dict(
        name="dados.csv", mime="text/csv", size_bytes=2048, sha256="a" * 64,
        origin="upload-desktop", retention="temp", status="available",
        meta_json={"line_count": 120},
    )
    base.update(kw)
    return StoredFile(**base)


@pytest.mark.asyncio
async def test_no_manifest_without_attachments():
    svc = _svc(_FakeStore([]))
    assert await svc._build_attachments_manifest(None) is None
    assert await svc._build_attachments_manifest({}) is None
    assert await svc._build_attachments_manifest({"attachments": []}) is None


@pytest.mark.asyncio
async def test_no_manifest_when_store_disabled():
    svc = _svc(None)  # flag off → file_store None
    out = await svc._build_attachments_manifest({"attachments": ["qualquer-id"]})
    assert out is None


@pytest.mark.asyncio
async def test_manifest_has_ficha_and_instructions_not_content():
    entry = _entry()
    svc = _svc(_FakeStore([entry]))
    out = await svc._build_attachments_manifest({"attachments": [str(entry.id)]})
    assert out is not None
    # A ficha
    assert "dados.csv" in out and str(entry.id) in out and "120 linhas" in out
    # O COMO ler (é isto que ativa as tools)
    assert "file_info" in out and "file_read" in out and "file_stage" in out
    # E o princípio explícito
    assert "conteúdo NÃO está aqui" in out.replace(" ", " ")


@pytest.mark.asyncio
async def test_manifest_accepts_dict_form_from_clients():
    entry = _entry()
    svc = _svc(_FakeStore([entry]))
    out = await svc._build_attachments_manifest({"attachments": [{"file_id": str(entry.id)}]})
    assert out is not None and "dados.csv" in out


@pytest.mark.asyncio
async def test_manifest_accepts_json_string_from_grpc_clients():
    """gRPC manda metadata como map<string,string> → a lista vem serializada.

    Sem isto o anexo do desktop falha SILENCIOSAMENTE (string não é list →
    nenhum manifesto, nenhum erro). Ver docs/file-store-f4-desktop-attachments-plan.md.
    """
    entry = _entry()
    svc = _svc(_FakeStore([entry]))
    import json

    out = await svc._build_attachments_manifest(
        {"attachments": json.dumps([str(entry.id)])}
    )
    assert out is not None and "dados.csv" in out


@pytest.mark.asyncio
async def test_malformed_json_string_is_ignored_without_raising():
    entry = _entry()
    svc = _svc(_FakeStore([entry]))
    assert await svc._build_attachments_manifest({"attachments": "não é json"}) is None
    # JSON válido mas do tipo errado também não pode derrubar o turno.
    assert await svc._build_attachments_manifest({"attachments": '"só-uma-string"'}) is None


@pytest.mark.asyncio
async def test_unavailable_and_unknown_attachments_are_skipped():
    gone = _entry(name="expirado.csv", status="expired")
    ok = _entry(name="bom.csv")
    svc = _svc(_FakeStore([gone, ok]))
    out = await svc._build_attachments_manifest(
        {"attachments": [str(gone.id), str(ok.id), "id-que-nao-existe"]}
    )
    assert "bom.csv" in out and "expirado.csv" not in out


@pytest.mark.asyncio
async def test_all_attachments_unresolvable_yields_no_manifest():
    svc = _svc(_FakeStore([]))
    out = await svc._build_attachments_manifest({"attachments": ["sumiu"]})
    assert out is None


@pytest.mark.asyncio
async def test_manifest_tells_model_to_read_not_to_guess_from_preview():
    """Bug de prod (session a65830cf): o Neo chamou file_info e descreveu um HTML
    de 179 linhas pelo preview ("parece ser..."), sem NUNCA ler (access_count=0).
    O manifesto tem que empurrar para a leitura, não só economizar token.
    """
    entry = _entry()
    svc = _svc(_FakeStore([entry]))
    out = await svc._build_attachments_manifest({"attachments": [str(entry.id)]})
    assert "preview do file_info é só uma amostra" in out
    assert "parece ser" in out  # a proibição explícita do hedge
    # E a fronteira catálogo × disco do usuário (o outro bug do mesmo log).
    assert "NUNCA" in out and "read_file" in out


# ── Anexo vale para a CONVERSA, não só para a mensagem ───────────────────────


@pytest.mark.asyncio
async def test_attachment_persists_on_following_turns_of_the_session():
    """Turno 2 sem `attachments` no metadata ainda enxerga o arquivo do turno 1.

    É a raiz do misroute de prod: sem manifesto, o classificador inventou
    `/Users/usuario/Downloads/form.html` e mandou para o read_file client-side.
    """
    entry = _entry(name="form.html")
    svc = _svc(_FakeStore([entry]))
    sid = "sessao-1"

    first = await svc._build_attachments_manifest(
        {"attachments": [str(entry.id)]}, session_id=sid
    )
    assert "ANEXADOS NESTA MENSAGEM" in first and "form.html" in first

    follow_up = await svc._build_attachments_manifest({}, session_id=sid)
    assert follow_up is not None, "follow-up perdeu o anexo da conversa"
    assert "form.html" in follow_up
    assert "anexados antes" in follow_up
    assert "ANEXADOS NESTA MENSAGEM" not in follow_up


@pytest.mark.asyncio
async def test_new_attachment_is_separated_from_the_older_ones():
    velho = _entry(name="velho.csv")
    novo = _entry(name="novo.csv")
    svc = _svc(_FakeStore([velho, novo]))
    sid = "sessao-2"

    await svc._build_attachments_manifest({"attachments": [str(velho.id)]}, session_id=sid)
    out = await svc._build_attachments_manifest({"attachments": [str(novo.id)]}, session_id=sid)
    novo_block, velho_block = out.split("## OUTROS ARQUIVOS DESTA CONVERSA")
    assert "novo.csv" in novo_block and "velho.csv" not in novo_block
    assert "velho.csv" in velho_block


@pytest.mark.asyncio
async def test_sessions_do_not_leak_attachments_into_each_other():
    entry = _entry()
    svc = _svc(_FakeStore([entry]))
    await svc._build_attachments_manifest({"attachments": [str(entry.id)]}, session_id="sessao-a")
    assert await svc._build_attachments_manifest({}, session_id="sessao-b") is None
    # E sem session_id (chamadores antigos) não há sticky nenhum.
    assert await svc._build_attachments_manifest({}) is None


@pytest.mark.asyncio
async def test_session_attachments_are_capped_to_the_most_recent():
    entries = [_entry(name=f"f{i}.csv") for i in range(12)]
    svc = _svc(_FakeStore(entries))
    sid = "sessao-3"
    for e in entries:
        await svc._build_attachments_manifest({"attachments": [str(e.id)]}, session_id=sid)
    assert len(svc._session_attachments[sid]) == 10
    out = await svc._build_attachments_manifest({}, session_id=sid)
    # Os 2 mais antigos caíram; o mais recente ficou.
    assert "f0.csv" not in out and "f1.csv" not in out and "f11.csv" in out


@pytest.mark.asyncio
async def test_manifest_is_compact_for_many_files():
    entries = [_entry(name=f"f{i}.csv") for i in range(12)]
    svc = _svc(_FakeStore(entries))
    out = await svc._build_attachments_manifest(
        {"attachments": [str(e.id) for e in entries]}
    )
    # Cap de 10 anexos; e o custo é uma linha por arquivo, não o arquivo.
    assert out.count("- f") == 10
    assert len(out) < 2000


@pytest.mark.asyncio
async def test_manifesto_rele_anexos_do_registro_em_um_core_novo():
    dono = uuid4()
    sid = uuid4()
    foto = _entry(name="documento.png", mime="image/png", user_id=dono)
    foto_alheia = _entry(name="outro.png", mime="image/png", user_id=uuid4())
    svc = _svc(_FakeStore([foto, foto_alheia]))
    svc.db = object()

    class Registro:
        async def attached_ids(self, session_id, *, user_id, limit):
            assert session_id == str(sid) and user_id == dono and limit == 10
            return [str(foto.id), str(foto_alheia.id)]

    svc._file_ledger_obj = Registro()
    manifesto = await svc._build_attachments_manifest(None, session_id=sid, user_id=dono)

    assert "file_olhar" in manifesto
    assert "documento.png" in manifesto and str(foto.id) in manifesto
    assert "outro.png" not in manifesto
    assert not svc._session_attachments


@pytest.mark.asyncio
async def test_leitura_guardada_so_entra_no_manifesto_seguinte(monkeypatch):
    from unittest.mock import AsyncMock

    dono = uuid4()
    arquivo = _entry(user_id=dono)
    svc = _svc(_FakeStore([arquivo]))
    svc.db = object()
    id_ = str(arquivo.id)
    sid = uuid4()
    from core.memory.leituras_indice import Resumo

    fatia = Resumo("file_read", "400–600", "Código ZQ-27.", cortado=True)
    ler_resumos = AsyncMock(side_effect=lambda _db, _dono, _sessao, ids: {a: fatia for a in ids})
    monkeypatch.setattr("core.memory.leituras_indice.resumos", ler_resumos)

    primeiro = await svc._build_attachments_manifest({"attachments": [id_]}, user_id=dono, session_id=sid)
    segundo = await svc._build_attachments_manifest({}, user_id=dono, session_id=sid)
    terceiro = await svc._build_attachments_manifest({}, user_id=dono, session_id=sid)

    assert "Código ZQ-27" not in primeiro
    assert segundo == terceiro
    # A prévia diz que é uma fatia e que foi cortada (fai_20261207_8c8c).
    assert f'file_id {id_} (file_read, só as linhas 400–600): "Código ZQ-27.…"' in terceiro
    assert "detalhes ausentes exigem abrir a fonte" in terceiro
