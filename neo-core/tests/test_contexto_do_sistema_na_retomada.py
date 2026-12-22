"""As rodadas depois do começo do turno recebem o mesmo contexto do sistema (fai_20261207_8x4r).

E2E de 07/12, conversa a0535e77, interação 5: "lê o código da imagem codigo.png". Depois do
Tool Result, o prompt da retomada tinha 30.166 caracteres contra 36.488 da rodada 1. Saíram
a instrução de imagem no chat, a de arquivo local, o e-mail do Neo, os arquivos baixados e
os chamados abertos. O começo do turno montava 11 blocos e 2 notas; `_reenter_cognitive`
remontava 3. Os desvios do `_handle_client_tool` mandavam só a base, e o fallback do Home
Assistant só a nota dele.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from modules.desktop.ai_service import AIService
from shared.types import IntentType, RoutingDecision

PEDIDO = "lê o código da imagem codigo.png que está na área de trabalho"
TURNO = "c0ffee00-0000-4000-8000-000000000002"
META = {
    "_operation_turn_id": TURNO,
    "client": "neo-desktop-tauri",
    "os_platform": "darwin",
    "home_dir": "/Users/usuario",
}
EMAIL = "## Seus dados\nSeu email: neo@exemplo.com"
ARTEFATOS = "## Arquivos que já estão na máquina do usuário\n- relatorio.pdf"
ARQUIVOS = "## Arquivo que já está na máquina dele\n- codigo.png (Área de Trabalho)"
CHAMADOS = "## CHAMADOS DE SUPORTE ABERTOS\n- #12 impressora"
NOTA = "## Resolução de esclarecimento\nA pergunta ORIGINAL do usuário foi: \"qual o código?\""


@pytest.fixture
def svc(monkeypatch):
    """Serviço com as fontes de cada bloco simuladas; o cérebro só anota o que recebeu."""
    import core.composition.tools as composicao
    import core.suporte.painel as painel

    monkeypatch.setattr(painel, "bloco_para_o_cerebro", AsyncMock(return_value=CHAMADOS))
    monkeypatch.setattr(composicao, "bloco_para_o_cerebro", AsyncMock(return_value=""))

    svc = AIService.__new__(AIService)
    svc.db = SimpleNamespace()
    svc.file_store = None
    svc.sessions = SimpleNamespace(get_history=AsyncMock(return_value=[]))
    svc._neo_identity_block = AsyncMock(return_value=EMAIL)
    svc._build_recent_missions_context = AsyncMock(return_value=None)
    svc._recent_artifacts = AsyncMock(return_value=(ARTEFATOS, {}))
    svc._file_links_block = AsyncMock(return_value=ARQUIVOS)
    svc._session_registers = {}
    svc.recebido = []

    async def cerebro(sid, msg, history, decision, trace=None, system_context=None, **kw):
        svc.recebido.append(system_context)
        return
        yield

    svc._handle_direct_response = cerebro
    return svc


async def _contexto_do_comeco(svc, sid, dono):
    """O que o começo do turno manda à rodada 1: os blocos e a nota que ele decidiu."""
    texto, _, _ = await svc._contexto_do_sistema(
        sid, dono, META, user_message=PEDIDO, history=[], registrar_anexos=True,
    )
    svc._guardar_estado_do_turno(sid, META, contexto_indice=None, notas=[NOTA])
    return "\n\n".join((texto, NOTA))


@pytest.mark.asyncio
async def test_retomada_recebe_o_mesmo_contexto_da_rodada_1(svc):
    """O caso da a0535e77: a volta do run_command que leu a imagem."""
    sid, dono = uuid4(), uuid4()
    rodada_1 = await _contexto_do_comeco(svc, sid, dono)
    pend = {"metadata": META, "user_id": str(dono), "depth": 0, "steps": []}

    async for _ in svc._reenter_cognitive(
        sid, user_message=PEDIDO, pend=pend, extra_note=None, slog=None, trace=None,
    ):
        pass

    (retomada,) = svc.recebido
    assert retomada == rodada_1
    for bloco in ("[[IMAGE:", EMAIL, ARTEFATOS, ARQUIVOS, CHAMADOS, NOTA):
        assert bloco in retomada


@pytest.mark.asyncio
async def test_desvio_do_client_tool_ao_cerebro_recebe_o_contexto_do_turno(svc):
    """O comando do classificador citava o sandbox: o cérebro assume com o turno inteiro."""
    sid, dono = uuid4(), uuid4()
    rodada_1 = await _contexto_do_comeco(svc, sid, dono)
    svc._fix_command_quoting = lambda comando, *_: comando
    decisao = RoutingDecision(
        intent=IntentType.CLIENT_TOOL, raw_command="cp /workspace/codigo.png ~/Desktop/",
    )

    async for _ in svc._handle_client_tool(
        sid, PEDIDO, decisao, user_id=dono, metadata=META, history=[],
    ):
        pass

    assert svc.recebido == [rodada_1]


@pytest.mark.asyncio
async def test_fallback_do_home_assistant_leva_o_contexto_do_turno_e_a_nota_no_fim(svc):
    sid, dono = uuid4(), uuid4()
    rodada_1 = await _contexto_do_comeco(svc, sid, dono)
    svc._skill_executor = SimpleNamespace(
        execute=AsyncMock(return_value=SimpleNamespace(ok=False, message="sem comando")),
    )
    svc._build_birra_sink = AsyncMock(return_value=None)
    svc._affect_directive_for_skill = AsyncMock(return_value=None)
    decisao = RoutingDecision(intent=IntentType.HOME_ASSISTANT)

    async for _ in svc._handle_home_assistant(
        sid, "a luz da sala está acesa?", [], decisao, user_id=dono, metadata=META,
    ):
        pass

    (recebido,) = svc.recebido
    assert recebido.startswith(rodada_1.split(NOTA)[0].rstrip())
    assert "Sistema operacional do usuário" in recebido
    assert recebido.endswith("converse normalmente usando o histórico. Se o usuário pergunta sobre uma AÇÃO "
                             "ANTERIOR (ex.: como você chegou a um valor), explique com base na conversa.")


@pytest.mark.asyncio
async def test_notas_de_outro_turno_nao_entram(svc):
    sid, dono = uuid4(), uuid4()
    await _contexto_do_comeco(svc, sid, dono)
    outro = {**META, "_operation_turn_id": "outro-turno"}

    texto = await svc._contexto_da_rodada(sid, dono, outro, user_message=PEDIDO, history=[])

    assert NOTA not in texto
    assert EMAIL in texto


@pytest.mark.asyncio
async def test_anexos_do_pedido_sao_do_pedido_na_retomada_sem_gravar_de_novo():
    """Antes a retomada mandava metadata=None: o anexo deste pedido virava anexo antigo."""
    svc, sid = AIService.__new__(AIService), uuid4()
    svc.file_store = object()
    svc.db = None  # sem banco, sem ledger: só o que a sessão lembra
    svc._session_attachments = {str(sid): ["f-1"]}
    svc._remember_session_attachments = lambda *a: pytest.fail("gravou de novo")
    svc._record_attachments = AsyncMock(side_effect=AssertionError("gravou de novo"))
    svc._parse_attachment_ids = lambda md: ["f-1"] if md else []
    svc._manifest_lines = AsyncMock(side_effect=lambda ids, **kw: [f"- {i}" for i in ids])

    manifesto = await svc._build_attachments_manifest(
        {"attachments": ["f-1"]}, session_id=sid, registrar=False,
    )

    frescos, antigos = svc._manifest_lines.await_args_list
    assert frescos.args[0] == ["f-1"] and antigos.args[0] == []
    assert "- f-1" in manifesto
