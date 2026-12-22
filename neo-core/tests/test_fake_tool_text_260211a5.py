"""Sessão 260211a5 (25/11, conversa da tarefa Portwatch): o caderno escrito como texto.

Nas interações 8 e 9 o modelo terminou a resposta com ``[[wm_write]] … [[/wm_write]]``
em vez de chamar a tool: nada foi gravado, o bloco chegou ao Daniel e ficou no
banco. Ele copiava as respostas das execuções agendadas #11–#13, que estavam no
histórico com o bloco (a #12 e a #13 só com o corpo e o fechamento, sobra do
filtro antigo da agenda). Ver core/session/fake_tool_text.py.
"""

from uuid import uuid4

import pytest

from core.scheduler.memory import extract_state
from core.session.fake_tool_text import strip_fake_tool_text
from modules.desktop.ai_service import AIServiceResponse
from shared.types import IntentType
from tests.test_tool_note_vazamento_0a115557 import _FakeDB, _manager

# Interação 9 (23:33 UTC), encurtada: o bloco veio inteiro, com abertura e fechamento.
CORPO_9 = (
    "Mudou de novo — e agora tem baixa no placar.\n\n"
    "**Líder segue AvatarManz, 83,1%** (build privado, RX 7900 XTX, ~16 fps).\n\n"
    "Marco mais avançado continua \"playable\", 43 projetos rastreados."
)
RESPOSTA_9 = CORPO_9 + (
    "\n\n[[wm_write]]\n"
    "note: portwatch-gta6-monitor\n"
    "title: portwatch gta6 monitor\n"
    "summary: Snapshot 25/11/2026 22:09Z: AvatarManz lidera (83,1%).\n"
    "content: |\n"
    "  ## Snapshot 25/11/2026 22:09Z (tracker updated 2026-11-25T22:09:30Z)\n"
    "  - Líder: AvatarManz (83,1%)\n"
    "  - Marco mais avançado: playable. Projetos rastreados: 43.\n"
    "[[/wm_write]]"
)

# Execução #12 como ficou no banco: o filtro antigo tirou só a abertura de uma linha.
CORPO_12 = (
    "Houve mudanças relevantes. O projeto **Belobug** (build AMD) assumiu a liderança.\n\n"
    "* **Mudança na escala de pontuação:** \"Playable\" agora é 50% da barra."
)
SALVA_12 = CORPO_12 + (
    "\n\n\n\n\nnote: portwatch-gta6-monitor\n"
    "title: portwatch gta6 monitor\n"
    "status: active\n"
    "summary: Snapshot 25/11/2026: Belobug (77,4%) lidera.\n"
    "content: |\n"
    "  ## Snapshot 25/11/2026 11:24 (updated 2026-11-25T13:45:26Z)\n"
    "  - Líder: Belobug (77,4%)\n"
    "[[/wm_write]]"
)


# ── As formas ──────────────────────────────────────────────────────────────


def test_bloco_inteiro_da_interacao_9_sai():
    assert strip_fake_tool_text(RESPOSTA_9) == (CORPO_9, 1)


def test_bloco_sem_abertura_que_ficou_no_banco_sai():
    assert strip_fake_tool_text(SALVA_12) == (CORPO_12, 1)


def test_forma_de_uma_linha_sai():
    assert strip_fake_tool_text('Anotei. [[wm_write note="portwatch-gta6-monitor" text="x"]]') == ("Anotei.", 1)


def test_bloco_aberto_e_nunca_fechado_corta_ate_o_fim():
    assert strip_fake_tool_text("Resumo.\n[[wm_write]]\nnote: x\ncontent: |\n  - líder: CGBJ") == ("Resumo.", 1)


def test_bloco_aberto_para_no_state_da_agenda():
    """O estado da execução agendada vem depois e não pode ir junto."""
    texto = "Mudou.\n[[wm_write]]\nnote: x\ncontent: |\n  - a\n[[STATE]]líder: Belobug[[/STATE]]"
    out, n = strip_fake_tool_text(texto)
    assert n == 1 and out == "Mudou.\n[[STATE]]líder: Belobug[[/STATE]]"


def test_texto_sem_tool_falsa_fica_identico():
    texto = "Rodei o wm_write? Não. Veja: note: isto é texto normal.\n\n\n\nFim."
    assert strip_fake_tool_text(texto) == (texto, 0)
    assert strip_fake_tool_text(None) == (None, 0)
    assert strip_fake_tool_text("") == ("", 0)


def test_resposta_que_e_so_a_tool_falsa_nao_vira_vazia():
    """Final vazio derruba o turno (`is_final and message`): pior que o vazamento."""
    so = "[[wm_write]]\nnote: x\n[[/wm_write]]"
    assert strip_fake_tool_text(so) == (so, 0)


def test_agenda_continua_esvaziando_o_aviso():
    """Na agenda o vazio tem tratamento próprio; o comportamento antigo fica."""
    e = extract_state("[[NO_CHANGE]]\n[[wm_write]]\nnote: x\n[[/wm_write]]")
    assert e.text == "Sem mudanças." and e.fake_tools == 1


# ── Os três lugares ────────────────────────────────────────────────────────


def test_saida_ao_usuario_passa_pelo_filtro():
    resp = AIServiceResponse(intent=IntentType.COGNITIVE, session_id=uuid4(), message=RESPOSTA_9)
    assert resp.message == CORPO_9


@pytest.mark.asyncio
async def test_add_message_nao_salva_a_tool_falsa():
    db = _FakeDB([])
    await _manager(db).add_message(session_id=uuid4(), role="assistant", content=RESPOSTA_9)
    assert db.saved[0]["content"] == CORPO_9


@pytest.mark.asyncio
async def test_add_message_do_usuario_fica_intacta():
    """O Daniel colando um bloco desses não perde a mensagem."""
    db = _FakeDB([])
    await _manager(db).add_message(session_id=uuid4(), role="user", content=RESPOSTA_9)
    assert db.saved[0]["content"] == RESPOSTA_9


@pytest.mark.asyncio
async def test_historico_cura_as_mensagens_que_o_modelo_copiava():
    db = _FakeDB([
        {"role": "user", "content": "Consulte o monitor do port…", "token_count": 5},
        {"role": "assistant", "content": SALVA_12, "token_count": 80, "extra_metadata": None},
        {"role": "user", "content": "olha como tá o andamento do gta vi no port", "token_count": 9},
        {"role": "assistant", "content": RESPOSTA_9, "token_count": 90, "extra_metadata": None},
    ])
    hist = await _manager(db).get_history(uuid4(), current_embedding=None)
    assistente = [m["content"] for m in hist if m["role"] == "assistant"]
    assert assistente == [CORPO_12, CORPO_9]
    assert not any("wm_write" in c or "note: portwatch" in c for c in assistente)
