"""As emendas: kit fechado no turno da filha e o dispatcher segurando o job interno dela."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest


def test_kit_fechado_tira_mac_navegador_e_agenda_e_poe_step_deliver():
    from modules.desktop.ai_service import AIService

    svc = AIService.__new__(AIService)
    svc.db = object()
    mesa = [SimpleNamespace(name=n) for n in ("neo_bash", "file_save", "web_fetch", "run_command",
                                               "browser_local_task", "schedule_create", "email_send")]
    tools, executor = svc._bot_step_toolset(mesa, object(), user_id=None, session_id=uuid4(),
                                            metadata={"bot_kit": "document", "bot_step_id": "s1"})
    nomes = {t.name for t in tools}
    assert nomes == {"neo_bash", "file_save", "web_fetch", "step_deliver"}


@pytest.mark.asyncio
async def test_dispatcher_segura_job_interno_da_filha():
    from core.jobs.dispatcher import ProactiveDispatcher

    disp = ProactiveDispatcher.__new__(ProactiveDispatcher)

    async def sessao(sid):
        return SimpleNamespace(service="neo-bot-step")

    disp.db = SimpleNamespace(get_conversation_session=sessao)
    assert await disp._na_sessao_filha(SimpleNamespace(session_id=uuid4(), kind="sandbox_task"))
    # a própria etapa é entregue no pai (o job dela é do pai)
    assert not await disp._na_sessao_filha(SimpleNamespace(session_id=uuid4(), kind="bot_step"))

    async def bloco(sid):
        return SimpleNamespace(service="neo-channel")

    disp.db = SimpleNamespace(get_conversation_session=bloco)
    assert not await disp._na_sessao_filha(SimpleNamespace(session_id=uuid4(), kind="sandbox_task"))


def test_resposta_do_pai_e_andamento_do_job_da_etapa():
    from core.jobs.camadas import papel_da_mensagem

    papel = papel_da_mensagem("assistant", {"tool_trace": [{"tool": "delegate", "async_job": True, "job_id": "j1"}]})
    assert papel == {"role": "progress", "group": ["j1"]}
    from core.jobs.camadas import jobs_abertos

    assert jobs_abertos([{"tool": "delegate", "async_job": True, "job_id": "j1"}])[0]["kind"] == "bot_step"
