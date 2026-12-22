"""As correções depois da 1ª tarefa à parte real (sessão filha 1949fccc, 28/11).

58 rodadas: pasta antiga explorada, escopo inflado, HTML em pedaços (12 páginas),
nota de continuação de 35 mil caracteres repetida em 25 rodadas, e o botão de
baixar que não aparecia no bloco do canal.
"""

from __future__ import annotations

from core.bots.self import brief as b
from core.bots.self import delegate


def _trace_gordo(n=40):
    html = "<div>" + "texto da página " * 300 + "</div>"
    trace = [{"tool": "neo_bash", "ok": True, "command": f"cat >> doc.html << 'EOF'\n{html}\nEOF",
              "exit_code": 0, "stdout_preview": "x" * 2000} for _ in range(n)]
    trace.insert(5, {"tool": "web_fetch", "ok": False, "error": "barrado: sem procedência"})
    return trace


def test_nota_de_continuacao_tem_teto_e_guarda_falha_e_arquivo():
    from modules.desktop.ai_service import _format_work_note

    nota = _format_work_note("Passo 1", "", _trace_gordo(), [{"name": "doc.pdf", "file_id": "f1"}])
    assert len(nota) <= 6000 + 50
    assert "FALHOU" in nota and "doc.pdf" in nota  # falha e arquivo nunca saem
    assert "omitida" in nota  # e diz que cortou
    assert "⏎" in nota or "\n" not in nota.split("\n", 2)[-1][:5]  # valor numa linha só


def test_nota_pequena_fica_igual_sem_aviso_de_corte():
    from modules.desktop.ai_service import _format_work_note

    nota = _format_work_note("Passo 1", "", [{"tool": "neo_bash", "ok": True, "command": "ls"}], None)
    assert nota == "Passo 1:\n  - `neo_bash` OK (command=ls)"


def test_a_filha_recebe_a_pasta_da_tarefa():
    pasta = delegate.workdir_of("monta um pdf sobre a primeira revolução industrial em no…")
    assert pasta.startswith("/workspace/a-parte/") and "revolucao-industrial" in pasta
    assert pasta != delegate.workdir_of("monta um pdf sobre a primeira revolução industrial em no…")
    msg = b.child_message(text="faz o pdf", brief=b.Brief(task="Monte o PDF."), quotes=[], missing=[],
                          files=[], ref_max_chars=3000, workdir=pasta)
    assert f"`{pasta}`" in msg and "mkdir -p" in msg


def test_prompt_de_trabalho_tem_as_regras_novas():
    from modules.desktop.ai_service import _bot_step_work_prompt

    p = _bot_step_work_prompt()
    assert "Pasta desta tarefa" in p and "sem ampliar" in p and "UM script Python" in p
    assert "pdfinfo" in p and "no máximo UMA vez" in p
    assert len(p) < 3000


def test_frase_do_pai_sem_ponto_duplo():
    assert delegate.started_reply("monta um pdf sobre a primeira revolução industrial em no…") == (
        "Vou fazer à parte: monta um pdf sobre a primeira revolução industrial em no… "
        "Te entrego aqui quando ficar pronto."
    )
    assert delegate.started_reply("resume o artigo").startswith("Vou fazer à parte: resume o artigo. Te")


import pytest  # noqa: E402


@pytest.mark.asyncio
async def test_bloco_do_canal_manda_os_arquivos_da_mensagem(monkeypatch):
    """O repasse chegava sem botão: o `list_blocks` não mandava `files` (fai_20261128_svdz)."""
    from contextlib import asynccontextmanager
    from datetime import datetime
    from uuid import uuid4

    from core.channels.store import ChannelStore

    sid = uuid4()
    bloco = {"id": sid, "session_key": None, "status": "active", "message_count": 2,
             "last_activity_at": datetime(2026, 11, 28, 13, 1), "started_at": datetime(2026, 11, 28, 12, 55),
             "session_metadata": {"title": "pdf"}, "topic_summary": None, "task_id": None}
    msgs = [{"session_id": sid, "id": uuid4(), "role": "assistant", "content": "Montei o PDF.",
             "created_at": datetime(2026, 11, 28, 13, 1),
             "msg_metadata": {"source": "agent_job", "files": [
                 {"file_id": "f1", "name": "revolucao.pdf", "size_bytes": 1410837}, {"name": "sem id"}]}}]

    class _R:
        def __init__(self, rows):
            self.rows = rows

        def mappings(self):
            return self

        def all(self):
            return self.rows

    class _DB:
        n = 0

        @asynccontextmanager
        async def get_session(self):
            yield self

        async def execute(self, statement, params):
            _DB.n += 1
            return _R([bloco] if _DB.n == 1 else msgs)

    store = ChannelStore(_DB())

    async def canal(user_id, slug):
        return uuid4()

    monkeypatch.setattr(store, "_channel_id", canal)
    [b] = await store.list_blocks(uuid4(), "geral", messages=3)
    assert b["messages"][0]["files"] == [{"id": "f1", "name": "revolucao.pdf", "sizeBytes": 1410837}]
