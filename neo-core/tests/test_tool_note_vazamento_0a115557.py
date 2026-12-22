"""Sessão 0a115557 (21/11): a nota técnica do turno anterior vazou na resposta.

A nota era colada no fim do `content` do assistente no histórico; o modelo
imitou o rodapé e escreveu uma nota inventada, que foi mostrada, salva no banco
e reinjetada no turno seguinte. Ver core/session/tool_note.py.
"""

from uuid import UUID, uuid4

import pytest

from core.agent.agent_executor import AgentExecutor  # noqa: F401 — import do seam
from core.session.session_manager import PersistentSessionManager
from core.session.tool_note import (
    TOOL_NOTE_HEADER,
    expand_tool_notes,
    strip_tool_trace_note,
)
from modules.desktop.ai_service import AIService, AIServiceResponse
from shared.types import IntentType

RESPOSTA_VAZADA = (
    "O beta. Lorenzo. O cara que vive de história no YouTube.\n\n"
    "Você tá com saudade dele ou quer mexer em alguma coisa dele?\n\n"
    "[nota técnica automática do turno anterior — não é algo que você disse; "
    "use como contexto do que já foi feito, não repita isso ao usuário]\n"
    "- search_pks: {'query': 'Lorenzo', 'found': True, 'count': 2}\n"
    "- wm_read: {'note': 'go-treinos-app', 'conteudo': 'App Go Treinos ..."
)
LIMPA = (
    "O beta. Lorenzo. O cara que vive de história no YouTube.\n\n"
    "Você tá com saudade dele ou quer mexer em alguma coisa dele?"
)


def test_filtro_corta_a_nota_antiga_que_o_modelo_imitou():
    assert strip_tool_trace_note(RESPOSTA_VAZADA) == LIMPA


def test_filtro_corta_o_cabecalho_novo():
    texto = f"Feito.\n\n{TOOL_NOTE_HEADER}\n- neo_bash → `ls` (exit=0)"
    assert strip_tool_trace_note(texto) == "Feito."


def test_filtro_nao_mexe_em_texto_sem_nota():
    assert strip_tool_trace_note("Lembro, sim. [link] e [nota] soltos.") == (
        "Lembro, sim. [link] e [nota] soltos."
    )
    assert strip_tool_trace_note(None) is None
    assert strip_tool_trace_note("") == ""


def test_resposta_que_e_so_nota_nao_vira_vazia():
    """Final vazio derruba o turno (`is_final and message`) — pior que o vazamento."""
    so_nota = f"{TOOL_NOTE_HEADER}\n- x: y"
    assert strip_tool_trace_note(so_nota) == so_nota


def test_saida_ao_usuario_passa_pelo_filtro():
    resp = AIServiceResponse(intent=IntentType.COGNITIVE, session_id=uuid4(), message=RESPOSTA_VAZADA)
    assert resp.message == LIMPA


def test_expand_poe_a_nota_como_system_logo_depois_da_resposta():
    hist = [
        {"role": "user", "content": "lembra do Lorenzo?"},
        {"role": "assistant", "content": "Lembro.", "tool_note": f"{TOOL_NOTE_HEADER}\n- search_pks: ok"},
        {"role": "user", "content": "e ele?"},
    ]
    out = expand_tool_notes(hist)
    assert [m["role"] for m in out] == ["user", "assistant", "system", "user"]
    assert out[1]["content"] == "Lembro."
    assert out[2]["content"].startswith(TOOL_NOTE_HEADER)
    assert all("tool_note" not in m for m in out)


class _FakeDB:
    def __init__(self, history):
        self.history = history
        self.saved: list[dict] = []

    async def fetch_session_history(self, session_id, limit=20):
        return list(self.history)

    async def save_message(self, **kw):
        self.saved.append(kw)
        return None


class _NoEmbeddings:
    available = False


def _manager(db):
    m = PersistentSessionManager.__new__(PersistentSessionManager)
    m.db = db
    m.embeddings = _NoEmbeddings()
    m.token_counter = None

    class _S:
        history_limit_messages = 20
        history_max_tokens_budget = 10_000
        history_max_elisions = 3

    m.settings = _S()
    return m


@pytest.mark.asyncio
async def test_historico_cura_mensagem_ja_contaminada_no_banco():
    """A resposta vazada da 0a115557 já está no banco; o LLM não pode mais vê-la."""
    db = _FakeDB([
        {"role": "user", "content": "que so passa o dia no pc?", "token_count": 5},
        {"role": "assistant", "content": RESPOSTA_VAZADA, "token_count": 50, "extra_metadata": None},
    ])
    hist = await _manager(db).get_history(uuid4(), current_embedding=None)
    assert hist[1]["content"] == LIMPA
    assert "tool_note" not in hist[1]


@pytest.mark.asyncio
async def test_add_message_nao_salva_nota_vazada():
    db = _FakeDB([])
    await _manager(db).add_message(session_id=uuid4(), role="assistant", content=RESPOSTA_VAZADA)
    assert db.saved[0]["content"] == LIMPA


@pytest.mark.asyncio
async def test_add_message_do_usuario_fica_intacta():
    """O usuário colando um log com o cabeçalho não perde a mensagem."""
    db = _FakeDB([])
    await _manager(db).add_message(session_id=uuid4(), role="user", content=RESPOSTA_VAZADA)
    assert db.saved[0]["content"] == RESPOSTA_VAZADA


def test_memoria_do_agente_leva_a_nota_como_system():
    """SERVER_TOOL: "cade os arquivos?" precisa saber o que o turno anterior fez."""
    nota = f"{TOOL_NOTE_HEADER}\n- neo_write_file → /workspace/a.txt (3 bytes)"
    hist = [
        {"role": "user", "content": "gera os arquivos"},
        {"role": "assistant", "content": "Prontos.", "tool_note": nota},
        {"role": "user", "content": "cade os arquivos?"},
    ]
    memory = AIService._build_server_tool_memory(UUID(int=1), hist, "cade os arquivos?")
    msgs = memory.get_messages()
    assert [m.role.value for m in msgs] == ["user", "assistant", "system"]
    assert msgs[1].content == "Prontos."
    assert msgs[2].content == nota
