"""file_stage com vários arquivos e o que o turno seguinte vê da busca por item (session-3cd719f8)."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from core.files import ledger as L
from core.files.executor import FilesExecutor
from core.files.stagers import WorkbenchStager
from core.files.store import FileStore, FileStoreError, _nome_livre
from core.session.session_manager import _render_tool_trace_note
from core.working_memory.render import _trace_entry_lines, render_step_summary
from modules.desktop.ai_service import _summarize_tool_call
from shared import ToolResult


class Sandbox:
    workspace_root = "/workspace"

    def __init__(self, stdout="", exit_code=0, stderr=""):
        self.comandos, self.r = [], SimpleNamespace(stdout=stdout, stderr=stderr, exit_code=exit_code)

    async def run(self, command, timeout=None, **_):
        self.comandos.append(command)
        return self.r


def _entrada(nome, status="available"):
    return SimpleNamespace(id=uuid4(), name=nome, status=status, sha256=uuid4().hex * 2, mime="image/jpeg")


def _mesa(entradas, sandbox, tmp_path):
    store = FileStore(db=None, root=str(tmp_path))
    store._stagers = {"workbench": WorkbenchStager(sandbox)}
    tabela = {str(e.id): e for e in entradas}
    tocados = []

    async def get(fid):
        return tabela.get(str(fid))

    async def touch(fid):
        tocados.append(fid)

    store.get, store._touch = get, touch
    return FilesExecutor(store), tocados


@pytest.mark.asyncio
async def test_vinte_arquivos_numa_ida_ao_sandbox(tmp_path):
    fotos = [_entrada(f"raça {i}'s.jpg") for i in range(20)]
    sandbox = Sandbox()
    ex, tocados = _mesa(fotos, sandbox, tmp_path)
    # O modelo preenche `file_id` e `name` vazios junto da lista.
    r = await ex.execute("file_stage", {"file_id": "", "name": "", "file_ids": [str(f.id) for f in fotos]})
    assert len(sandbox.comandos) == 1 and sandbox.comandos[0].count("\ncp ") == 20
    assert (r["pedidos"], r["no_sandbox"], "falhas" in r) == (20, 20, False) and len(tocados) == 20
    assert r["arquivos"][0] == {"file_id": str(fotos[0].id), "path": "/workspace/files/raça 0's.jpg"}


@pytest.mark.asyncio
async def test_o_que_falta_e_dito_e_o_resto_vai(tmp_path):
    a, b, c = _entrada("a.jpg"), _entrada("b.jpg"), _entrada("c.jpg", status="expired")
    ex, _ = _mesa([a, b, c], Sandbox(stdout="__STAGE_FALHOU__1\n", stderr="No such file"), tmp_path)
    r = await ex.execute("file_stage", {"file_ids": [str(a.id), str(b.id), str(c.id), "sumiu"]})
    assert [x["path"] for x in r["arquivos"]] == ["/workspace/files/a.jpg"] and r["pedidos"] == 4
    assert {f["file_id"]: f["motivo"] for f in r["falhas"]} == {
        str(b.id): "No such file", str(c.id): "arquivo está 'expired'", "sumiu": "não existe no catálogo"}


@pytest.mark.asyncio
async def test_um_so_continua_como_era_e_nenhum_e_erro(tmp_path):
    a = _entrada("a.jpg")
    ex, _ = _mesa([a], Sandbox(), tmp_path)
    for args in ({"file_id": str(a.id)}, {"file_ids": [str(a.id)]}, {"file_id": str(a.id), "file_ids": [str(a.id)]}):
        r = await ex.execute("file_stage", args)
        assert r["path"] == "/workspace/files/a.jpg" and "arquivos" not in r
    assert (await ex.execute("file_stage", {"file_ids": ["x", "y"]}))["error"] == "not_found"
    with pytest.raises(FileStoreError):
        await ex._store.stage_many([str(i) for i in range(200)])


def test_nomes_iguais_no_lote_nao_se_sobrescrevem():
    usados: set[str] = set()
    assert [_nome_livre(n, usados) for n in ("foto.jpg", "Foto.jpg", "foto.jpg", "sem_ext", "sem_ext")] == [
        "foto.jpg", "Foto (2).jpg", "foto (3).jpg", "sem_ext", "sem_ext (2)"]


def test_o_rastro_do_lote_chega_ao_caderno():
    r = {"pedidos": 2, "target": "workbench", "arquivos": [{"file_id": "1", "path": "/w/a"}, {"file_id": "2", "path": "/w/b"}]}
    entrada = _summarize_tool_call("file_stage", {}, ToolResult(tool_call_id="1", name="file_stage", result=r, execution_time=0.1))
    (linha,) = _trace_entry_lines(entrada)
    assert "2 de 2" in linha and "/w/a" in linha and "/w/b" in linha
    assert "2 arquivos no sandbox" in render_step_summary(entrada)


# ── o turno seguinte ─────────────────────────────────────────────────────────
def _evento(i, sessao, nota="busca:L1", **campos):
    from datetime import datetime, timedelta

    return SimpleNamespace(**{
        "id": uuid4(), "doc_key": f"doc-{i}", "session_id": sessao, "user_id": None, "action": "saved",
        "name": f"Raça {i}.jpg", "host_path": None, "sandbox_path": None, "file_id": uuid4(), "sha256": f"{i:064d}",
        "size_bytes": 1000, "status": "ok", "note": nota, "created_at": datetime(2026, 12, 2, 20, 44) + timedelta(seconds=i),
        **campos,
    })


def test_o_registro_mostra_todos_os_ids_da_busca_numa_entrada():
    sessao = uuid4()
    fotos = [_evento(i, sessao) for i in range(20)]
    outro = _evento(99, sessao, nota="", name="relatorio.pdf", sandbox_path="/workspace/relatorio.pdf")
    antes = L.render_block(L.build_views([*[SimpleNamespace(**{**vars(f), "note": ""}) for f in fotos], outro], session_id=sessao))
    bloco = L.render_block(L.build_views([*fotos, outro], session_id=sessao))
    assert sum(str(f.file_id) in antes for f in fotos) < 8 < sum(str(f.file_id) in bloco for f in fotos) == 20
    assert "relatorio.pdf" in bloco and "omitidos" not in bloco and "composicao_fotos(ultima_busca=true)" in bloco
    assert bloco.index("Raça 0=") < bloco.index("Raça 19=")
    assert "«Raça 19.jpg» — está no catálogo, NÃO no sandbox" in antes  # sem a nota: uma a uma, e a origem certa


def test_foto_da_busca_que_ja_foi_ao_sandbox_diz_onde_esta():
    sessao = uuid4()
    fotos = [_evento(i, sessao) for i in range(3)]
    levada = SimpleNamespace(**{**vars(fotos[1]), "action": "staged", "note": "", "sandbox_path": "/workspace/files/Raça 1.jpg"})
    bloco = L.render_block(L.build_views([*fotos, levada], session_id=sessao))
    assert "3 fotos da busca" in bloco and "(no sandbox: /workspace/files/Raça 1.jpg)" in bloco


def test_a_nota_do_turno_anterior_aponta_o_caminho():
    nota = _render_tool_trace_note({"tool_trace": [{
        "tool": "neo_buscar_por_item", "ok": True, "summary": "20 de 20 itens entregues",
        "arquivos": [{"item": "Pug", "file_id": "x"}]}]})
    assert "20 de 20" in nota and "composicao_fotos(ultima_busca=true)" in nota and "Não busque de novo" in nota
