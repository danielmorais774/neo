"""O relatório atravessa runner e dispatcher sem trocar dados por paráfrase."""
import httpx
import pytest

from core.jobs.runner_browser import build_browser_runner
from core.jobs.dispatcher import ProactiveDispatcher
from tests.test_browser_runner_diagnosis import _FakeDB, _job, _client_devolvendo


@pytest.mark.asyncio
async def test_relatorio_integro_e_sem_redator(monkeypatch):
    final = "Próxima atividade encerra em 29/11; a outra ainda não foi conferida.\n" * 40
    monkeypatch.setattr(httpx, "AsyncClient", _client_devolvendo({
        "ok": True, "success": True, "final_result": final,
        "current_url": "https://portal.exemplo/#!/item",
    }))
    db = _FakeDB()
    job = _job(db)
    terminal = await build_browser_runner(db=db, base_url="http://browser")(job)
    e = terminal["extra_metadata"]["entrega"]
    assert e["relatorio"] == final.strip()
    assert "https://portal.exemplo" in e["bastidores"][0]
    for k, v in terminal.items():
        setattr(job, k, v)
    dispatcher = ProactiveDispatcher(db=db, broker=None)
    texto = await dispatcher._compose(job)
    assert "próxima atividade" not in texto.lower()  # relatório vai fora da redação
    assert texto == "O navegador terminou a consulta."


@pytest.mark.asyncio
async def test_falha_preserva_coleta_com_final_e_nao_repete(monkeypatch, tmp_path):
    monkeypatch.setattr(httpx, "AsyncClient", _client_devolvendo({
        "ok": True, "success": False, "final_result": "Confirmei A; não terminei.",
        "arquivos": {"a.md": "Confirmei A", "b.md": "B — prazo 02/12", "c.md": "B — prazo 02/12\nC — prazo 03/12"},
        "uso": {"total_tokens": 42},
    }))
    db = _FakeDB()
    result = await build_browser_runner(db=db, base_url="http://browser", trace_dir=str(tmp_path))(_job(db))
    report = result["extra_metadata"]["entrega"]["relatorio"]
    assert report.count("Confirmei A") == 1
    assert report.count("B — prazo 02/12") == 1
    assert report.count("C — prazo 03/12") == 1
    assert '"total_tokens": 42' in next(tmp_path.glob("*/trace.md")).read_text()
