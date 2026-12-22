"""E2E 39765b76 (01/12): o Neo entregou como "montado e salvo" um arquivo que sobrou
de outra conversa, porque a montagem nova falhou (ffmpeg sem -y) e o /workspace
persiste. O `file_save` de arquivo anterior ao pedido não roda na 1ª vez."""

import os
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest

from modules.desktop.ai_service import (
    _AVISO_FFMPEG_NAO_SOBRESCREVEU,
    _arquivo_de_antes,
    _ffmpeg_nao_sobrescreveu,
)


def test_arquivo_anterior_ao_pedido_e_pego(tmp_path):
    velho = tmp_path / "audio_final" / "hinos_selecoes.mp3"
    velho.parent.mkdir()
    velho.write_bytes(b"x")
    antes = time.time() - 3600
    os.utime(velho, (antes, antes))
    novo = tmp_path / "audio_final" / "novo.mp3"
    novo.write_bytes(b"y")
    agora = time.time() - 1

    achado = _arquivo_de_antes("file_save", {"path": "/workspace/audio_final/hinos_selecoes.mp3"}, agora, str(tmp_path))
    assert achado and achado[0] == "/workspace/audio_final/hinos_selecoes.mp3"
    assert _arquivo_de_antes("file_save", {"path": "audio_final/hinos_selecoes.mp3"}, agora, str(tmp_path))
    # Feito agora, inexistente, fora do workspace, outra tool ou sem referência: passa.
    assert _arquivo_de_antes("file_save", {"path": "/workspace/audio_final/novo.mp3"}, agora, str(tmp_path)) is None
    assert _arquivo_de_antes("file_save", {"path": "/workspace/nao_existe.mp3"}, agora, str(tmp_path)) is None
    assert _arquivo_de_antes("file_save", {"path": "/etc/passwd"}, agora, str(tmp_path)) is None
    assert _arquivo_de_antes("file_save", {"path": "/workspace/../etc/passwd"}, agora, str(tmp_path)) is None
    assert _arquivo_de_antes("neo_bash", {"path": "/workspace/audio_final/hinos_selecoes.mp3"}, agora, str(tmp_path)) is None
    assert _arquivo_de_antes("file_save", {"path": "/workspace/audio_final/hinos_selecoes.mp3"}, None, str(tmp_path)) is None


def test_ffmpeg_que_nao_sobrescreveu():
    r = {"ok": False, "stderr": "File '/workspace/audio_final/espanha.mp3' already exists. Overwrite? [y/N] Not overwriting - exiting"}
    assert _ffmpeg_nao_sobrescreveu("neo_bash", r)
    assert not _ffmpeg_nao_sobrescreveu("neo_bash", {"stderr": "ok"})
    assert "-y" in _AVISO_FFMPEG_NAO_SOBRESCREVEU


@pytest.mark.asyncio
async def test_inicio_do_pedido_normal_e_continuacao():
    from datetime import datetime, timedelta

    from core.jobs.manager import CONTINUACAO_PREFIXO
    from modules.desktop.ai_service import AIService

    job_id = uuid4()
    criado = datetime.utcnow() - timedelta(minutes=5)

    class _DB:
        async def get_agent_job(self, jid):
            return SimpleNamespace(created_at=criado) if jid == job_id else None

    svc = AIService.__new__(AIService)
    svc.db = _DB()
    agora = await svc._inicio_do_pedido("monte o áudio")
    assert abs(agora - time.time()) < 5
    cont = CONTINUACAO_PREFIXO + f"Job: 'Montar' (job_id={job_id}), estado completed.\n"
    ts = await svc._inicio_do_pedido(cont)
    assert abs(ts - (time.time() - 300)) < 5
    assert await svc._inicio_do_pedido(CONTINUACAO_PREFIXO + "Job: 'x' (job_id=" + str(uuid4()) + ")") is None


def test_promessa_com_job_na_fila_nao_e_mentira():
    """E2E c997a642: o anti-promessa pós-loop forçou o turno a refazer a montagem
    que o job (com `then`) já fazia, e saíram dois arquivos."""
    from modules.desktop.ai_service import _turno_enfileirou_job

    assert _turno_enfileirou_job([{"tool": "neo_bash_background", "async_job": True, "job_id": "c7b7", "then": True}])
    assert not _turno_enfileirou_job([{"tool": "neo_bash_background", "ok": False}])  # recusado: sem job
    assert not _turno_enfileirou_job([{"tool": "neo_bash", "ok": True}])
    assert not _turno_enfileirou_job(None)


# ── entrega vazia (E2E 7b058fbb: xlsx do IPCA só com cabeçalho) ──────────────
def test_arquivo_vazio_e_pego_por_tipo(tmp_path):
    import zipfile

    from modules.desktop.ai_service import _vazio

    def _xlsx(caminho, linhas):
        rows = "".join(
            f'<row r="{i}">' + "".join(f'<c t="inlineStr"><is><t>{v}</t></is></c>' for v in l) + "</row>"
            for i, l in enumerate(linhas, 1)
        )
        with zipfile.ZipFile(caminho, "w") as z:
            z.writestr("xl/worksheets/sheet1.xml", f"<worksheet><sheetData>{rows}</sheetData></worksheet>")

    (tmp_path / "zero.csv").write_bytes(b"")
    (tmp_path / "cab.csv").write_text("Mes,IPCA\n")
    (tmp_path / "ok.csv").write_text("Mes,IPCA\n2025-01,0.16\n")
    (tmp_path / "vazio.json").write_text("[]")
    (tmp_path / "nota.txt").write_text("conteúdo")
    _xlsx(tmp_path / "cab.xlsx", [["Mes", "IPCA"]])
    _xlsx(tmp_path / "ok.xlsx", [["Mes", "IPCA"], ["2025-01", "0.16"]])

    assert _vazio(str(tmp_path / "zero.csv")) == "0 bytes"
    assert "cabeçalho" in _vazio(str(tmp_path / "cab.csv"))
    assert "cabeçalho" in _vazio(str(tmp_path / "cab.xlsx"))
    assert _vazio(str(tmp_path / "vazio.json"))
    assert _vazio(str(tmp_path / "ok.csv")) is None
    assert _vazio(str(tmp_path / "ok.xlsx")) is None
    assert _vazio(str(tmp_path / "nota.txt")) is None


def test_comando_que_deixou_o_destino_com_zero_bytes(tmp_path):
    from modules.desktop.ai_service import _saida_vazia_do_comando

    (tmp_path / "ipca-2025.csv").write_bytes(b"")
    (tmp_path / "ok.csv").write_text("x\n")
    cmd = {"command": "curl -s \"https://api/x?l=N1[all]\" | jq -r '.[]' > /workspace/ipca-2025.csv 2>/dev/null"}
    assert _saida_vazia_do_comando("neo_bash", cmd, {"exit_code": 0}, str(tmp_path)) == ["/workspace/ipca-2025.csv"]
    assert _saida_vazia_do_comando("neo_bash", {"command": "echo x > /workspace/ok.csv"}, {"exit_code": 0}, str(tmp_path)) == []
    assert _saida_vazia_do_comando("neo_bash", cmd, {"exit_code": 1}, str(tmp_path)) == []  # falhou: o erro já aparece
    assert _saida_vazia_do_comando("neo_bash", {"command": "cmd 2> /workspace/ipca-2025.csv"}, {"exit_code": 0}, str(tmp_path)) == []
