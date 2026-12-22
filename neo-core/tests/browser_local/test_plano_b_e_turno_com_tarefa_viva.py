"""Troca de navegador e turno com tarefa viva (sessões 7df0763a, bb009a8f, bc253143).

Na 7df0763a o login falhou sem janela; o código abriu janela por conta própria,
passou a contá-la como escolha do Daniel, trouxe de volta para a máquina dele as
três tentativas no servidor e disse ao cérebro que "ele pediu para ver". O turno
ficou 158 s em `sleep` e consultas. Nas outras, o Neo disse "entrei" com a
tarefa na fila.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from core.jobs.em_andamento import AINDA_NAO_TERMINOU, cortar_alegacoes, e_so_espera
from shared import ToolCall
from tests.browser_local.test_janela_gruda_na_conversa import (
    _cria,
    _executor,
    _job,
    _liga_o_local,  # noqa: F401 — fixture autouse
)

_SITE = "https://campus.faculdade.edu.br/"
_LOGIN = f"{_SITE}#!/access/login"
_PEDIDO = "entra no portal da faculdade e veja as tarefas mais recentes"


class _Cofre:
    def __init__(self, dominio: str = _SITE) -> None:
        self.itens = [SimpleNamespace(
            label="portal", kind="password", fields={"username": "u@x.com", "domain": dominio}
        )]

    async def list(self):
        return self.itens


def _da_sessao(mensagem=_PEDIDO, *, status="failed", janela_por=None, tab=-1, falas=None,
               minutos=1):
    sessao = uuid4()
    anterior = _job(sessao, tab=tab, url=_LOGIN, minutos=minutos, headless=tab < 0, status=status)
    if janela_por:
        anterior.spec_json = {"headless": False, "janela_por": janela_por}
    ex = _executor(
        mensagem, jobs=[anterior], session_id=sessao, falas=falas or [(mensagem, minutos + 1)]
    )
    return ex


@pytest.mark.asyncio
async def test_servidor_e_plano_b_quando_a_local_falhou_neste_pedido():
    ex = _da_sessao()
    assert await ex._gate_browser("browser_task", {"task": _SITE}) == "browser_task"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["running", "completed"])
async def test_tarefa_viva_ou_concluida_continua_sendo_herdada(status):
    ex = _da_sessao(status=status)
    assert await ex._gate_browser("browser_task", {"task": _SITE}) == "browser_local_task"


@pytest.mark.asyncio
async def test_ele_falando_depois_da_falha_continua_na_maquina_dele():
    """'ainda tá lá, dá pra continuar' (b230a40d): a aba é a dele."""
    ex = _da_sessao("dá pra continuar", falas=[(_PEDIDO, 8), ("dá pra continuar", 0)], minutos=3)
    assert await ex._gate_browser("browser_task", {"task": _SITE}) == "browser_local_task"


@pytest.mark.asyncio
async def test_janela_aberta_pelo_codigo_nao_vira_escolha_da_conversa():
    ex = _da_sessao(janela_por="site", tab=77)
    assert await ex._modo_da_sessao() == (None, "")


@pytest.mark.asyncio
@pytest.mark.parametrize("origem", ["conversa", "cerebro"])
async def test_janela_pedida_continua_grudando(origem):
    ex = _da_sessao(janela_por=origem, tab=77)
    assert (await ex._modo_da_sessao())[0] == "janela"


@pytest.mark.asyncio
async def test_parar_no_login_nao_abre_janela_quando_o_cofre_tem_o_login():
    ex = _da_sessao()
    ex.credential_store = _Cofre()
    resultado, spec = await _cria(ex, task=f"abrir {_SITE}")
    assert spec["headless"] is True and resultado["janela"] is False
    assert "janela_por" not in spec


@pytest.mark.asyncio
async def test_parar_no_login_sem_cofre_continua_abrindo_janela():
    ex = _da_sessao()
    ex.credential_store = _Cofre("outro-site.com")
    _, spec = await _cria(ex, task=f"abrir {_SITE}")
    assert spec["headless"] is False and spec["janela_por"] == "site"


@pytest.mark.asyncio
async def test_nota_do_portao_diz_o_motivo_real():
    ex = _da_sessao(status="running")
    ex._browser_local_task = _ok
    resultado = await ex.execute_tool_call(
        ToolCall(id="1", name="browser_task", arguments={"task": _SITE})
    )
    aviso = resultado.result["aviso"]
    assert "continua a tarefa local" in aviso and "ele pediu para ver" not in aviso


async def _ok(args):
    return {"ok": True, "job_id": "j"}


# ── turno com tarefa viva ──────────────────────────────────────────────────


@pytest.mark.parametrize("comando", ["sleep 45; echo waited", "sleep 75", "sleep 5 && date"])
def test_comando_que_so_dorme(comando):
    assert e_so_espera(comando)


@pytest.mark.parametrize(
    "comando",
    ["python3 -m http.server & sleep 2; curl localhost:8000", "echo oi", "sleepy", "", "ls"],
)
def test_comando_que_faz_algo_roda(comando):
    assert not e_so_espera(comando)


@pytest.mark.asyncio
async def test_sleep_e_recusado_so_com_tarefa_viva():
    ex = _da_sessao(status="running")
    chamada = ToolCall(id="1", name="neo_bash", arguments={"command": "sleep 60; echo ok"})
    recusado = await ex.execute_tool_call(chamada)
    assert recusado.result["ok"] is False and "chega SOZINHO" in recusado.result["error"]

    ex = _da_sessao(status="completed")
    ex._bash = _ok
    assert (await ex.execute_tool_call(chamada)).result["ok"] is True


@pytest.mark.asyncio
async def test_terceira_olhada_numa_tarefa_viva_manda_encerrar():
    ex = _da_sessao(status="running")
    alvo = ex.db.jobs[0]

    async def _dono(_):
        return alvo

    ex._get_owned = _dono
    alvo.exit_code, alvo.log_path, alvo.progress_note = None, None, ""
    assert (await ex._status({"job_id": str(alvo.id)}))["ok"] is True
    assert (await ex._status({"job_id": str(alvo.id)}))["ok"] is True
    terceira = await ex._logs({"job_id": str(alvo.id)})
    assert terceira["ok"] is False and "encerre o turno" in terceira["error"]
    alvo.status = "completed"
    assert (await ex._status({"job_id": str(alvo.id)}))["ok"] is True


# ── o que a resposta afirma ────────────────────────────────────────────────


@pytest.mark.parametrize(
    "resposta",
    [
        "Job rodando. Já entrei no portal com o login do cofre — te aviso assim que sair.",
        "Já está rodando no navegador interno. Entrei no portal com a credencial.\n"
        "Te aviso quando terminar.",
        "Fiz o login e estou vendo as disciplinas.",
    ],
)
def test_frase_que_so_a_tarefa_veria_sai(resposta):
    limpo, cortadas = cortar_alegacoes(resposta)
    assert cortadas and "ntrei" not in limpo and "Fiz o login" not in limpo
    # Sem repetir o aviso quando o que sobrou já avisa (sessão 56629bdc).
    assert limpo.count("aviso") + limpo.count("ainda não terminou") == 1


@pytest.mark.parametrize(
    "resposta",
    [
        "Abri a tarefa no seu navegador. Te aviso quando terminar.",
        "Ainda não entrei: a tarefa está na fila.",
        "Quando eu entrar no portal te aviso.",
        "A tarefa vai checar se você já está logado.",
    ],
)
def test_andamento_honesto_fica(resposta):
    assert cortar_alegacoes(resposta) == (resposta, [])


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "cortada"), [("queued", True), ("failed", True),
                                                   ("completed", False)])
async def test_a_resposta_so_afirma_depois_de_tarefa_concluida(status, cortada):
    from modules.desktop.ai_service import AIService

    job_id = uuid4()

    async def _job_de(_):
        return SimpleNamespace(status=status)

    servico = SimpleNamespace(db=SimpleNamespace(get_agent_job=_job_de))
    trace = [{"tool": "browser_task", "async_job": True, "job_id": str(job_id)}]
    texto = "Entrei no portal."
    saida = await AIService._sem_alegacao_antecipada(servico, texto, trace)
    assert (saida != texto) is cortada
    # Turno que não abriu tarefa de navegador não é mexido.
    assert await AIService._sem_alegacao_antecipada(servico, texto, []) == texto
