"""Memória da tarefa na tool e na tela (docs/agenda-conversa-por-tarefa-plan.md, F4).

E o defeito da F2 medido no Portwatch (#11–#13, 25/11): o modelo escreveu o
snapshot num bloco ``[[wm_write]] … [[/wm_write]]`` em vez do ``[[STATE]]``, e o
filtro só conhecia a forma de uma linha. O corpo do bloco chegou ao Daniel nos
três avisos.
"""

from __future__ import annotations

import uuid

import pytest

from core.scheduler import ScheduleService
from core.scheduler.executor import ScheduleToolExecutor
from core.scheduler.memory import extract_state
from core.scheduler.service import normalize_payload
from core.scheduler.tools import SCHEDULE_TOOLS
from shared import ToolCall
from tests.scheduler.test_tick import FakeDB, make_task

# ── O bloco de tool falsa (o que chegou ao Daniel) ────────────────────────

RESPOSTA_13 = """Houve mudanças relevantes. O projeto **Belobug** assumiu a liderança com 77,4%.

[[wm_write]]
note: portwatch-gta6-monitor
title: portwatch gta6 monitor
content: |
  ## Snapshot 25/11/2026 13:45
  - Líder: Belobug (77,4%)
[[/wm_write]]"""


def test_tool_falsa_em_bloco_sai_inteira() -> None:
    e = extract_state(RESPOSTA_13)
    assert e.text == "Houve mudanças relevantes. O projeto **Belobug** assumiu a liderança com 77,4%."
    assert e.fake_tools == 1
    assert e.state is None  # o snapshot no caderno NÃO vira estado: é `state_missing`


def test_tool_falsa_em_bloco_nunca_fechado_corta_ate_o_fim() -> None:
    e = extract_state("Resumo.\n[[wm_write]]\nnote: x\ncontent: |\n  - líder: CGBJ")
    assert e.text == "Resumo." and e.fake_tools == 1


def test_bloco_de_tool_falsa_nao_leva_o_estado_junto() -> None:
    e = extract_state("Mudou.\n[[wm_write]]\nnote: x\n[[/wm_write]]\n[[STATE]]líder: Belobug[[/STATE]]")
    assert e.text == "Mudou." and e.state == "líder: Belobug"


def test_fechamento_solto_tambem_sai() -> None:
    assert extract_state("Ok. [[/wm_write]]").text == "Ok."


# ── O campo `memory` no cadastro ───────────────────────────────────────────


def _payload(**over):
    base = {"name": "Vigia", "quando": "a cada 2 horas", "action_kind": "prompt",
            "action_json": {"texto": "confere o tracker"}}
    base.update(over)
    return base


def test_memory_entra_no_cadastro_e_e_desligada_por_padrao() -> None:
    assert normalize_payload(_payload(), user_id=None)["memory"] is False
    assert normalize_payload(_payload(memory=True), user_id=None)["memory"] is True


def test_to_dict_separa_a_escolha_da_que_vale() -> None:
    service = ScheduleService(db=FakeDB(), channels=object())
    d = service.to_dict(make_task(action_kind="prompt", action_json={"texto": "x"},
                                  only_if_changed=True, memory=False), with_preview=False)
    assert d["memory"] is False
    assert d["memory_effective"] is True and d["memory_reason"] == 'é "só se mudar"'
    d = service.to_dict(make_task(memory=True), with_preview=False)  # notify
    assert d["memory"] is True and d["memory_effective"] is False


# ── A tool (só liga) ───────────────────────────────────────────────────────


class _DB(FakeDB):
    async def create_scheduled_task(self, task):
        self.tasks[task.id] = task
        return task


def _executor():
    db = _DB()
    service = ScheduleService(db=db, channels=object())
    return db, ScheduleToolExecutor(service=service, user_id=uuid.uuid4(), session_id=uuid.uuid4())


async def _chamar(ex, tool, **args):
    res = await ex.execute_tool_call(ToolCall(id="t1", name=tool, arguments=args))
    assert res.error is None, res.error
    return res.result


def test_schema_tem_memory_e_nao_tem_mais_sessao() -> None:
    por_nome = {t.name: t for t in SCHEDULE_TOOLS}
    criar = por_nome["schedule_create"]
    assert "memory" in criar.parameters and "sessao" not in criar.parameters
    assert "caderno" in criar.description
    assert "memory" in por_nome["schedule_update"].parameters


@pytest.mark.asyncio
async def test_criar_com_so_se_mudar_diz_que_a_memoria_ligou_sozinha() -> None:
    db, ex = _executor()
    r = await _chamar(ex, "schedule_create", nome="Portwatch", quando="a cada 2 horas",
                      acao_tipo="prompt", texto="confere o tracker", so_se_mudar=True)
    assert r["memoria"] == 'ligada, porque é "só se mudar"'
    tarefa = db.tasks[uuid.UUID(r["id"])]
    assert tarefa.memory is False and tarefa.only_if_changed is True


@pytest.mark.asyncio
async def test_criar_pedindo_memoria() -> None:
    db, ex = _executor()
    r = await _chamar(ex, "schedule_create", nome="Resumo", quando="todo dia às 8h",
                      acao_tipo="prompt", texto="o que mudou desde ontem?", memory="true")
    assert r["memoria"] == "ligada, porque você ligou"
    assert db.tasks[uuid.UUID(r["id"])].memory is True


@pytest.mark.asyncio
async def test_memoria_nao_vale_para_aviso_fixo_e_a_tool_diz() -> None:
    _, ex = _executor()
    r = await _chamar(ex, "schedule_create", nome="Remédio", quando="todo dia às 8h",
                      acao_tipo="notify", titulo="Remédio", corpo="toma", memory=True)
    assert r["memoria"] == "desligada, porque é ação sem turno"


@pytest.mark.asyncio
async def test_update_so_liga_nunca_desliga() -> None:
    db, ex = _executor()
    tarefa = make_task(action_kind="prompt", action_json={"texto": "x"}, memory=True)
    db.tasks[tarefa.id] = tarefa
    r = await _chamar(ex, "schedule_update", id=str(tarefa.id), memory=False)
    assert r == {"ok": False, "error": "nada para mudar."}
    assert tarefa.memory is True

    outra = make_task(action_kind="prompt", action_json={"texto": "x"}, memory=False)
    db.tasks[outra.id] = outra
    r = await _chamar(ex, "schedule_update", id=str(outra.id), memory=True)
    assert r["ok"] and r["memoria"] == "ligada, porque você ligou"
    assert outra.memory is True


@pytest.mark.asyncio
async def test_editar_outro_campo_preserva_a_memoria_escolhida() -> None:
    db, ex = _executor()
    tarefa = make_task(action_kind="prompt", action_json={"texto": "x"}, memory=True)
    db.tasks[tarefa.id] = tarefa
    await _chamar(ex, "schedule_update", id=str(tarefa.id), nome="Outro nome")
    assert tarefa.memory is True and tarefa.name == "Outro nome"


# ── Texto que pede caderno é recusado (sessão d647fde6, 25/11) ─────────────

TEXTO_COPIADO = (
    "Consulte o monitor do port de GTA VI para PC em https://portwatch-vi.xyz/. Compare com o "
    "último snapshot que você anotou no caderno de trabalho na nota 'portwatch-gta6-monitor' "
    "e me avise SÓ se houver mudança relevante."
)


@pytest.mark.asyncio
async def test_criar_com_texto_pedindo_caderno_e_recusado_para_reescrever() -> None:
    db, ex = _executor()
    r = await _chamar(ex, "schedule_create", nome="Vigia", quando="todo dia às 9h",
                      acao_tipo="prompt", texto=TEXTO_COPIADO, so_se_mudar=True)
    assert r["ok"] is False and "caderno" in r["error"] and "Reescreva" in r["error"]
    assert not db.tasks  # nada criado

    r = await _chamar(ex, "schedule_create", nome="Vigia", quando="todo dia às 9h",
                      acao_tipo="prompt", so_se_mudar=True,
                      texto="Confere https://portwatch-vi.xyz/data/tracker.json e me avisa se mudou o líder.")
    assert r["ok"] is True and "código" in r["nota"]


@pytest.mark.asyncio
async def test_update_com_texto_pedindo_caderno_e_recusado() -> None:
    db, ex = _executor()
    tarefa = make_task(action_kind="prompt", action_json={"texto": "x"})
    db.tasks[tarefa.id] = tarefa
    r = await _chamar(ex, "schedule_update", id=str(tarefa.id), texto="registre com wm_write o snapshot")
    assert r["ok"] is False and tarefa.action_json == {"texto": "x"}


@pytest.mark.asyncio
async def test_aviso_fixo_nao_passa_pela_guarda_e_nota_nao_fala_de_memoria() -> None:
    _, ex = _executor()
    r = await _chamar(ex, "schedule_create", nome="Caderno", quando="todo dia às 8h",
                      acao_tipo="notify", titulo="Caderno", corpo="leva o caderno da escola")
    assert r["ok"] is True and "memória" not in r["nota"]


@pytest.mark.asyncio
async def test_para_depois_de_n_vezes_vira_max_runs() -> None:
    db, ex = _executor()
    r = await _chamar(ex, "schedule_create", nome="Vigia", quando="a cada 10 minutos", acao_tipo="prompt",
                      texto="Confere o tracker e me avisa se mudou o líder.", so_se_mudar=True, max_runs=4)
    assert r["ok"] and r["para_depois_de"] == "4 execuções"
    assert db.tasks[uuid.UUID(r["id"])].max_runs == 4
    r = await _chamar(ex, "schedule_create", nome="Outra", quando="a cada 10 minutos", acao_tipo="prompt",
                      texto="Confere o tracker.", max_runs="0")
    assert db.tasks[uuid.UUID(r["id"])].max_runs is None and "para_depois_de" not in r
