"""As conversas do Daniel com o Claude Code e o Codex: lista e última resposta final.

Ver docs/progresso-na-retomada-plan.md, F3.
"""

from __future__ import annotations

import time
import uuid

import pytest

from core.authority import NEGAR, PERMITIR, PRINCIPAL_AGENDA, PRINCIPAL_EXTERNO, TurnAuthority, evaluate
from core.jobs import JOB_TOOL_NAMES
from core.jobs.executor import JobToolExecutor
from core.notifications.device_control import DeviceOffline

CODEX = "01a25249-31ac-7640-90fb-5a6286c81d77"
CLAUDE = "83b85516-60f9-4365-806e-05d66a81aadd"


class _Mac:
    def __init__(self, **respostas):
        self.respostas = respostas
        self.pedidos: list[tuple[str, dict]] = []

    async def request(self, device_id, acao, args, timeout=30):
        self.pedidos.append((acao, args))
        r = self.respostas[acao]
        if isinstance(r, list):
            r = r.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    def is_connected(self, device_id):
        return True


@pytest.fixture
def mac(monkeypatch):
    canal = _Mac()

    async def _o_mac(self):
        return "mac-1", ""

    monkeypatch.setattr(JobToolExecutor, "_mac_do_claude", _o_mac)
    monkeypatch.setattr("core.notifications.device_control.get_device_control_broadcaster", lambda: canal)
    return canal


def _executor():
    return JobToolExecutor(db=object(), job_manager=object(), user_id=uuid.uuid4(), session_id=None)


# ── portão e catálogo ────────────────────────────────────────────────────

def test_ler_as_conversas_e_so_para_o_daniel():
    for nome in ("agente_sessoes", "agente_resposta"):
        assert evaluate(nome, TurnAuthority()).efeito == PERMITIR
        contaminado = TurnAuthority()
        contaminado.taint("web_fetch")
        assert evaluate(nome, contaminado).efeito == PERMITIR, "é ele perguntando"
        for principal in (PRINCIPAL_AGENDA, PRINCIPAL_EXTERNO):
            assert evaluate(nome, TurnAuthority(principal=principal)).efeito == NEGAR, (nome, principal)


def test_entram_no_toolset_sem_depender_da_chave_do_claude():
    from core.claude_code import chave

    assert {"agente_sessoes", "agente_resposta"} <= set(JOB_TOOL_NAMES)
    assert not {"agente_sessoes", "agente_resposta"} & set(chave.TOOLS), "o Codex não depende do Claude ligado"
    # a compatibilidade: a lista do Claude continua lá
    assert "claude_sessoes" in JOB_TOOL_NAMES


# ── lista ────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_lista_do_codex_com_titulos_iguais_mostra_id_horario_e_pedido(mac):
    mac.respostas["sessoes.listar"] = {"ok": True, "result": {"provedor": "codex", "sessoes": [
        {"sessionId": CODEX, "titulo": "Revisar sessão", "pasta": "~/neo", "origem": "codex_vscode",
         "ultimo_uso_min": 5, "ultimo_pedido": "reescreve para mim", "turno_aberto": False},
        {"sessionId": "01a2523e-5a97-7f03-a6ac-490f14d170ef", "titulo": "Revisar sessão", "pasta": "~/neo",
         "origem": "Codex Desktop", "ultimo_uso_min": 600, "ultimo_pedido": "e o wireguard?", "turno_aberto": True},
    ]}}
    r = await _executor()._agente_sessoes({"provedor": "Codex"})
    assert r["ok"] and r["provedor"] == "codex"
    a, b = r["sessoes"]
    assert (a["sessionId"], a["usada"], a["onde"], a["ultimo_pedido"]) == (CODEX, "há 5 min", "VSCode", "reescreve para mim")
    assert "estado" not in a
    assert (b["onde"], b["usada"], b["estado"]) == ("app do Codex", "há 10 h", "com um pedido sem resposta final")
    assert "agente_resposta(provedor=\"codex\"" in r["note"]
    acao, args = mac.pedidos[0]
    assert acao == "sessoes.listar"
    assert args["provedor"] == "codex" and args["recentes_horas"] == 24.0 and args["pedidos"] == 1


@pytest.mark.asyncio
async def test_lista_do_claude_tira_tarefas_do_neo_e_respeita_as_horas_pedidas(mac):
    mac.respostas["sessoes.listar"] = {"ok": True, "result": {"provedor": "claude", "sessoes": [
        {"sessionId": CLAUDE, "titulo": "Teto", "origem": "claude-vscode", "estado": "busy",
         "ultimo_uso_min": 0, "ultimo_pedido": "x", "turno_aberto": True, "tarefa_do_neo": False, "vazia": False},
        {"sessionId": "t", "titulo": "tarefa", "tarefa_do_neo": True},
        {"sessionId": "v", "vazia": True},
    ]}}
    r = await _executor()._agente_sessoes({"provedor": "claude", "horas": 9999})
    assert [s["sessionId"] for s in r["sessoes"]] == [CLAUDE]
    assert r["sessoes"][0]["estado"] == "aberta, trabalhando agora"
    assert mac.pedidos[0][1]["recentes_horas"] == 720.0, "teto de horas"


@pytest.mark.asyncio
async def test_lista_vazia_e_provedor_invalido(mac):
    mac.respostas["sessoes.listar"] = {"ok": True, "result": {"provedor": "codex", "sessoes": []}}
    r = await _executor()._agente_sessoes({"provedor": "codex"})
    assert r["ok"] and r["sessoes"] == [] and "Codex" in r["note"]
    r = await _executor()._agente_sessoes({"provedor": "gemini"})
    assert not r["ok"] and "claude ou codex" in r["error"]
    assert len(mac.pedidos) == 1, "provedor inválido nem vai ao Mac"


# ── resposta ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_resposta_final_inteira_com_o_pedido(mac):
    texto = "**Sim, o Neo entrou em loop.**\n\n- a\n- b"
    mac.respostas["sessoes.resposta"] = {"ok": True, "result": {
        "provedor": "codex", "sessionId": CODEX, "titulo": "Revisar sessão", "pasta": "~/neo",
        "resposta": texto, "resposta_chars": len(texto), "respondida_em_ms": time.time() * 1000 - 3 * 60_000,
        "pedido": "o que houve nessa sessão?", "pedido_sem_resposta": None, "turno_aberto": False,
        "subagente": False,
    }}
    r = await _executor()._agente_resposta({"provedor": "codex", "sessao": CODEX.upper()})
    assert r["ok"] and r["resposta"] == texto, "o texto chega intacto, com as linhas"
    assert r["pedido"] == "o que houve nessa sessão?" and r["respondida"] == "há 3 min"
    assert "Entregue como está" in r["note"] and "caracteres" not in r["note"]
    acao, args = mac.pedidos[0]
    assert acao == "sessoes.resposta" and args["sessionId"] == CODEX, "o ID vai normalizado"
    assert args["resposta_max"] == 12000


@pytest.mark.asyncio
async def test_resposta_cortada_e_pedido_depois_dela(mac):
    mac.respostas["sessoes.resposta"] = {"ok": True, "result": {
        "provedor": "claude", "sessionId": CLAUDE, "titulo": "T", "resposta": "abc…", "resposta_chars": 30000,
        "pedido": "p1", "pedido_sem_resposta": "p2", "turno_aberto": True,
    }}
    r = await _executor()._agente_resposta({"provedor": "claude", "sessao": CLAUDE})
    assert "30000 caracteres" in r["note"]
    assert "“p2”, ainda em andamento" in r["note"]


@pytest.mark.asyncio
async def test_conversa_sem_resposta_final_e_subagente(mac):
    mac.respostas["sessoes.resposta"] = {"ok": True, "result": {
        "provedor": "codex", "sessionId": CODEX, "resposta": None, "pedido": None,
        "pedido_sem_resposta": "só comecei", "turno_aberto": False, "subagente": True,
    }}
    r = await _executor()._agente_resposta({"provedor": "codex", "sessao": CODEX})
    assert r["ok"] and "resposta" not in r
    assert "ainda não tem nenhuma resposta final" in r["note"]
    assert "interrompido" in r["note"] and "subagente" in r["note"]


@pytest.mark.asyncio
async def test_id_invalido_nao_vai_ao_mac_e_mac_fora_vira_frase(mac):
    r = await _executor()._agente_resposta({"provedor": "codex", "sessao": "../../etc"})
    assert not r["ok"] and "agente_sessoes" in r["error"]
    assert mac.pedidos == []
    mac.respostas["sessoes.resposta"] = DeviceOffline("mac-1")
    r = await _executor()._agente_resposta({"provedor": "codex", "sessao": CODEX})
    assert not r["ok"] and "não está conectado" in r["error"]
    mac.respostas["sessoes.resposta"] = {"ok": False, "error": "essa conversa do Codex não está neste Mac"}
    mac.respostas["sessoes.listar"] = {"ok": True, "result": {"provedor": "codex", "sessoes": []}}
    r = await _executor()._agente_resposta({"provedor": "codex", "sessao": CODEX})
    assert not r["ok"] and "não é de nenhuma conversa neste Mac" in r["error"] and r["sessoes"] == []
    mac.respostas["sessoes.resposta"] = {"ok": False, "error": "arquivo ilegível"}
    r = await _executor()._agente_resposta({"provedor": "codex", "sessao": CODEX})
    assert r == {"ok": False, "error": "arquivo ilegível"}, "outro erro do Mac passa como veio"


def test_leituras_de_conversa_rodam_de_novo_na_retomada():
    from shared.ajustes import ajustes

    livres = set(ajustes().cerebro.retomada_releitura_livre)
    assert {"agente_sessoes", "agente_resposta", "claude_sessoes"} <= livres
    assert ajustes().trabalho.resposta_final_max == 12000


# ── ID copiado errado (sessão d9ff799e: começo de um ID, fim de outro) ──────

CERTO = "60fcc4e2-ded7-46bb-b7bc-346dfc1fcf9b"
OUTRA = "efbb037e-b401-47e6-8fd7-5945955e9e0a"
MISTURADO = "60fcc4e2-ded7-46e6-8fd7-5945955e9e0a"
_AUSENTE = {"ok": False, "error": "essa sessão do Claude Code não está neste Mac"}


def _lista(*ids):
    return {"ok": True, "result": {"provedor": "claude", "sessoes": [
        {"sessionId": i, "titulo": f"T {i[:4]}", "ultimo_uso_min": 1, "tarefa_do_neo": False, "vazia": False}
        for i in ids
    ]}}


@pytest.mark.asyncio
async def test_id_misturado_e_lido_pela_conversa_do_mesmo_comeco(mac):
    mac.respostas["sessoes.resposta"] = [_AUSENTE, {"ok": True, "result": {
        "provedor": "claude", "sessionId": CERTO, "titulo": "Recusa de comando", "resposta": None,
        "pedido_sem_resposta": "proxima fase", "turno_aberto": True,
    }}]
    mac.respostas["sessoes.listar"] = _lista(CERTO, OUTRA)
    r = await _executor()._agente_resposta({"provedor": "claude", "sessao": MISTURADO})
    assert r["ok"] and r["sessionId"] == CERTO and r["id_corrigido"] == MISTURADO
    assert "não existe" in r["note"] and "Recusa de comando" in r["note"]
    assert "ainda não tem nenhuma resposta final" in r["note"] and "ainda em andamento" in r["note"]
    lidas = [a["sessionId"] for acao, a in mac.pedidos if acao == "sessoes.resposta"]
    assert lidas == [MISTURADO, CERTO]


@pytest.mark.asyncio
async def test_id_sem_parecida_volta_a_lista_sem_chutar(mac):
    mac.respostas["sessoes.resposta"] = _AUSENTE
    # duas com o mesmo começo também não servem: seria chute
    gemea = "60fcc4e2-0000-4000-8000-000000000000"
    for lista in (_lista(OUTRA), _lista(CERTO, gemea)):
        mac.pedidos.clear()
        mac.respostas["sessoes.listar"] = lista
        r = await _executor()._agente_resposta({"provedor": "claude", "sessao": MISTURADO})
        assert not r["ok"] and "Copie exatamente" in r["error"]
        assert {s["sessionId"] for s in r["sessoes"]} == {s["sessionId"] for s in lista["result"]["sessoes"]}
        assert [a for a, _ in mac.pedidos].count("sessoes.resposta") == 1


@pytest.mark.asyncio
async def test_claude_enviar_com_id_errado_nao_corrige_sozinho(mac, monkeypatch):
    from shared.config import get_settings

    monkeypatch.setattr(get_settings(), "claude_code_enabled", True)

    class _JM:
        _claude_runner = object()

        def poke(self):
            pass

    class _DB:
        criados: list = []

        async def create_agent_job(self, job):
            self.criados.append(job)
            return job

    mac.respostas["claude.enviar"] = {"ok": False, "error": "essa sessão do Claude não está neste Mac"}
    mac.respostas["sessoes.listar"] = _lista(CERTO, OUTRA)
    db = _DB()
    ex = JobToolExecutor(db=db, job_manager=_JM(), user_id=uuid.uuid4(), session_id=None)
    r = await ex._claude_enviar({"sessao": MISTURADO, "pedido": "roda os testes"})
    assert not r["ok"] and "Copie exatamente" in r["error"]
    assert CERTO in {s["sessionId"] for s in r["sessoes"]}
    assert [a for a, _ in mac.pedidos].count("claude.enviar") == 1, "não reenviou para a parecida"
    assert db.criados == []
