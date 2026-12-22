"""A página que ele citou vem antes do arquivo do mesmo site, e o texto da tarefa é o pedido dele.

docs/leitura-de-pagina-render-plan.md §11.
- Sessão 7f84641b (26/11): "como está o andamento … no PortWatch (portwatch-vi.xyz)". O
  modelo foi direto ao `curl` do JSON do site (método de uma nota velha do caderno) e
  respondeu o líder errado; a página mostrava outro.
- Sessão 260211a5: "deixe um aviso pronto sobre o andamento do gta 6" virou uma tarefa
  com "baixe o tracker.json com curl … e leia o JSON".
"""

from __future__ import annotations

import uuid

import pytest

from core.authority.turn import TurnAuthority, bind_authority, cited_hosts, host_of, reset_authority
from core.scheduler.service import ScheduleService
from core.workbench.executor import WorkbenchExecutor
from core.workbench.page_first import page_first
from shared import ToolCall
from tests.scheduler.test_tick import FakeDB, make_task

PEDIDO = ("Me diga como está o andamento do port de GTA VI para PC no PortWatch (portwatch-vi.xyz): "
          "quem está na frente e o que mudou desde o último aviso.")
CURL = "curl -s -A 'Mozilla/5.0' https://portwatch-vi.xyz/data/tracker.json -o /workspace/tracker.json"


@pytest.fixture
def turno():
    tokens = []

    def abrir(texto: str) -> TurnAuthority:
        a = TurnAuthority(user_id=uuid.uuid4())
        a.note_user_text(texto)
        tokens.append(bind_authority(a))
        return a

    yield abrir
    for t in reversed(tokens):
        reset_authority(t)


# ── sites citados ───────────────────────────────────────────────────────────


def test_sites_citados_de_url_e_de_dominio_solto():
    assert cited_hosts(PEDIDO) == {"portwatch-vi.xyz"}
    assert cited_hosts("lê https://www.g1.globo.com/economia e o uol.com.br") == {"g1.globo.com", "uol.com.br"}
    assert cited_hosts("manda pra conta7@example.com") == set()
    assert host_of("https://www.Portwatch-VI.xyz:443/data/x.json?a=1") == "portwatch-vi.xyz"


# ── a página primeiro ───────────────────────────────────────────────────────


def test_curl_no_site_citado_antes_da_pagina_e_recusado_uma_vez(turno):
    turno(PEDIDO)
    r = page_first(CURL)
    assert r and r["ok"] is False and r["error"] == "leia_a_pagina_primeiro"
    assert "web_fetch(url='https://portwatch-vi.xyz/')" in r["message"]
    assert page_first(CURL) is None  # avisado uma vez: o segundo passa


def test_depois_da_pagina_o_download_passa(turno):
    a = turno(PEDIDO)
    a.note_page_read("https://portwatch-vi.xyz/")
    assert page_first(CURL) is None


def test_subdominio_do_site_citado_tambem_conta(turno):
    turno("olha o andamento em portwatch-vi.xyz")
    assert page_first("curl https://data.portwatch-vi.xyz/tracker.json") is not None


def test_arquivo_que_ele_escreveu_passa(turno):
    turno("baixa https://portwatch-vi.xyz/data/tracker.json e me diz o tamanho")
    assert page_first("curl -sO https://portwatch-vi.xyz/data/tracker.json") is None


def test_outro_site_ou_sem_download_ou_sem_turno_passa(turno):
    assert page_first(CURL) is None  # sem turno
    turno(PEDIDO)
    assert page_first("curl https://api.github.com/repos/x/y") is None
    assert page_first("echo https://portwatch-vi.xyz/ > link.txt") is None


def test_python_requests_tambem_conta(turno):
    turno(PEDIDO)
    assert page_first('python3 -c "import requests; requests.get(\'https://portwatch-vi.xyz/data/tracker.json\')"')


class _SandboxQueNaoRoda:
    async def run(self, *a, **k):
        raise AssertionError("o comando não devia rodar")


@pytest.mark.asyncio
async def test_neo_bash_devolve_a_recusa_sem_rodar(turno):
    turno(PEDIDO)
    out = await WorkbenchExecutor(_SandboxQueNaoRoda()).execute("neo_bash", {"command": CURL})
    assert out["error"] == "leia_a_pagina_primeiro"


@pytest.mark.asyncio
async def test_web_fetch_anota_a_pagina_lida(turno, monkeypatch):
    from modules.web_search.executor import WebSearchExecutor
    from modules.web_search.fetch import FetchedPage

    a = turno(PEDIDO)
    ex = WebSearchExecutor()

    async def fake_fetch(url, *, max_chars=None):
        return FetchedPage(title="t", text="Líder: CGBJ 91.5%", truncated=False, url=url)

    async def sem_render(url, direto, max_chars):
        return direto, {}

    monkeypatch.setattr(ex, "fetch", fake_fetch)
    monkeypatch.setattr(ex, "_subir_para_render", sem_render)
    await ex._web_fetch({"url": "https://portwatch-vi.xyz/"})
    assert "portwatch-vi.xyz" in a.pages_read
    assert page_first(CURL) is None


# ── o texto da tarefa é o pedido dele ───────────────────────────────────────


class _DB(FakeDB):
    async def create_scheduled_task(self, task):
        self.tasks[task.id] = task
        return task


def _executor():
    from core.scheduler.executor import ScheduleToolExecutor

    db = _DB()
    return db, ScheduleToolExecutor(
        service=ScheduleService(db=db, channels=object()), user_id=uuid.uuid4(), session_id=uuid.uuid4(),
    )


async def _chamar(ex, tool, **args):
    res = await ex.execute_tool_call(ToolCall(id="t1", name=tool, arguments=args))
    assert res.error is None, res.error
    return res.result


TEXTO_DO_CEREBRO = (
    "Baixe o tracker do port de GTA VI para PC com curl -A 'Mozilla/5.0' "
    "https://portwatch-vi.xyz/data/tracker.json e leia o JSON. Me mande um aviso curto."
)


@pytest.mark.asyncio
async def test_tarefa_com_comando_que_ele_nao_pediu_e_recusada(turno):
    turno("deixe um aviso pronto sobre o andamento do gta 6 para me informar assim que eu entrar as 8:20")
    db, ex = _executor()
    r = await _chamar(ex, "schedule_create", nome="GTA", quando="todo dia às 8:20",
                      acao_tipo="prompt", texto=TEXTO_DO_CEREBRO)
    assert r["ok"] is False and "curl" in r["error"] and "Reescreva" in r["error"]
    assert not db.tasks
    r = await _chamar(ex, "schedule_create", nome="GTA", quando="todo dia às 8:20", acao_tipo="prompt",
                      texto="Me diga como está o andamento do port de GTA VI no PortWatch (portwatch-vi.xyz).")
    assert r["ok"] is True


@pytest.mark.asyncio
async def test_comando_que_ele_mesmo_pediu_passa(turno):
    turno("todo dia às 7h roda curl -I https://meusite.com e me diz o status")
    db, ex = _executor()
    r = await _chamar(ex, "schedule_create", nome="Status", quando="todo dia às 7h",
                      acao_tipo="prompt", texto="Rode curl -I https://meusite.com e me diga o status HTTP.")
    assert r["ok"] is True


@pytest.mark.asyncio
async def test_update_com_comando_e_recusado(turno):
    turno("muda a tarefa do gta")
    db, ex = _executor()
    tarefa = make_task(action_kind="prompt", action_json={"texto": "x"})
    db.tasks[tarefa.id] = tarefa
    r = await _chamar(ex, "schedule_update", id=str(tarefa.id), texto="use jq '.history[-1]' no tracker")
    assert r["ok"] is False and tarefa.action_json == {"texto": "x"}


# ── site citado como domínio solto: a página inicial tem procedência (sessão 94ed4321) ──


def test_dominio_solto_da_procedencia_so_a_raiz():
    a = TurnAuthority(user_id=uuid.uuid4())
    a.note_user_text(PEDIDO)
    assert a.url_has_provenance("https://portwatch-vi.xyz/")
    assert a.url_has_provenance("https://www.portwatch-vi.xyz")
    assert not a.url_has_provenance("https://portwatch-vi.xyz/data/tracker.json?d=segredo")
    assert not a.url_has_provenance("https://outro-site.com/")


def test_tarefa_agendada_le_a_pagina_do_site_que_o_texto_cita():
    from core.authority.gate import PERMITIR, SOLICITAR, evaluate
    from core.authority.turn import PRINCIPAL_AGENDA

    a = TurnAuthority(user_id=uuid.uuid4(), principal=PRINCIPAL_AGENDA)
    a.note_user_text(PEDIDO)
    assert evaluate("web_fetch", a, {"url": "https://portwatch-vi.xyz/"}).efeito == PERMITIR
    # Caminho que o texto não citou continua pedindo aprovação no disparo sem ninguém na frente.
    assert evaluate("web_fetch", a, {"url": "https://portwatch-vi.xyz/x?d=1"}).efeito == SOLICITAR


def test_sql_de_mesclar_metadado_trata_o_null_do_json():
    # `COALESCE(msg_metadata, '{}') || {...}` com msg_metadata = 'null' (JSON) virava LISTA e
    # derrubava o #agenda: `[null, {"state_saved": false}]` (26/11).
    import inspect

    from core.channels import store
    from core.scheduler import memory

    for mod in (memory, store):
        fonte = inspect.getsource(mod)
        assert "COALESCE(msg_metadata, '{}'::jsonb) ||" not in fonte
        assert "jsonb_typeof(msg_metadata) = 'object'" in fonte
