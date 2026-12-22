"""file_stage de tabela volta com o perfil (docs/material-do-turno-e-tabelas-plan.md §4).

Na session-8dd37b6c o cérebro gastou uma rodada com ``head -2`` + pandas só para saber
as colunas, e mesmo assim supôs o fuso e não viu que a janela cruzava a meia-noite.
O perfil é calculado pelo sistema no stage, e uma falha dele nunca derruba o stage.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from core.files.stagers import WorkbenchStager, e_tabela
from shared import ajustes as mod_ajustes


class _Resultado:
    def __init__(self, exit_code=0, stdout="", stderr="") -> None:
        self.exit_code = exit_code
        self.stdout = stdout
        self.stderr = stderr


class _Sandbox:
    workspace_root = "/workspace"

    def __init__(self, perfil: _Resultado | Exception | None = None) -> None:
        self.comandos: list[str] = []
        self._perfil = perfil or _Resultado(stdout="Tabela: x.csv · 3 linhas\nFuso de quando: UTC")

    async def run(self, command, **kw):
        self.comandos.append(command)
        if "tabela.py perfil" in command:
            if isinstance(self._perfil, Exception):
                raise self._perfil
            return self._perfil
        return _Resultado()


def _entry(name: str, mime: str = "text/csv"):
    return SimpleNamespace(id="f1", sha256="a" * 64, name=name, mime=mime)


@pytest.fixture(autouse=True)
def _ajustes_padrao(tmp_path, monkeypatch):
    monkeypatch.setenv("NEO_AJUSTES", str(tmp_path / "neo.toml"))
    monkeypatch.setattr(mod_ajustes, "_cache", None)


@pytest.mark.asyncio
async def test_csv_volta_com_o_perfil_e_o_fuso_do_usuario():
    sandbox = _Sandbox()
    stager = WorkbenchStager(sandbox, fuso="America/Fortaleza")
    ref = await stager.stage(_entry("gastos.csv"), Path("/x"), name="gastos.csv")
    assert "PERFIL DA TABELA" in ref["note"] and "Fuso de quando: UTC" in ref["note"]
    perfil = sandbox.comandos[1]
    assert "/skills/analise-csv/scripts/tabela.py perfil /workspace/files/gastos.csv" in perfil
    assert "--fuso America/Fortaleza" in perfil


@pytest.mark.asyncio
async def test_pdf_nao_roda_perfil():
    sandbox = _Sandbox()
    ref = await WorkbenchStager(sandbox).stage(
        _entry("nota.pdf", "application/pdf"), Path("/x"), name="nota.pdf"
    )
    assert len(sandbox.comandos) == 1
    assert "PERFIL" not in ref["note"]


@pytest.mark.asyncio
@pytest.mark.parametrize("falha", [_Resultado(exit_code=2, stderr="tabela vazia"), RuntimeError("caiu")])
async def test_perfil_que_falha_nao_derruba_o_stage(falha):
    ref = await WorkbenchStager(_Sandbox(falha)).stage(_entry("a.csv"), Path("/x"), name="a.csv")
    assert ref["path"] == "/workspace/files/a.csv"
    assert "PERFIL" not in ref["note"]


@pytest.mark.asyncio
async def test_desligado_no_neo_toml(tmp_path):
    (tmp_path / "neo.toml").write_text("[tabela]\nperfil_ao_materializar = false\n")
    sandbox = _Sandbox()
    await WorkbenchStager(sandbox).stage(_entry("a.csv"), Path("/x"), name="a.csv")
    assert len(sandbox.comandos) == 1


@pytest.mark.parametrize(
    "nome,mime,esperado",
    [
        ("a.csv", "", True),
        ("A.TSV", "", True),
        ("extrato.xlsx", "", True),
        ("sem_extensao", "text/csv; charset=utf-8", True),
        ("x.bin", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", True),
        ("nota.pdf", "application/pdf", False),
        ("foto.jpg", "image/jpeg", False),
    ],
)
def test_e_tabela(nome, mime, esperado):
    assert e_tabela(SimpleNamespace(mime=mime), nome) is esperado
