"""O texto lido pelo navegador vira arquivo, gravado pelo código (fai_20261203_4zqw).

Job 76e9ae23 (03/12): "salva num .txt o que aparece na tela" abriu com o contrato
de DOWNLOAD. O agente leu tudo, não tinha como gravar e desistiu; a entrega disse
que não confirmou o download, com o texto pronto.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

import shared.ajustes as _ajustes_mod
from core.entrega.contrato import normalize_contract
from core.jobs import texto_em_arquivo as tea
from core.jobs.dispatcher import ProactiveDispatcher
from core.jobs.manager import JobManager
from core.jobs.release_resume import spec_de_continuacao
from core.jobs.runner_browser import build_browser_runner
from core.workbench.sandbox import SandboxResult
from db.models.agent_job import AgentJob
from tests.browser_local.test_gate_dispatch import _executor, _liga_o_local  # noqa: F401 — fixture
from tests.test_browser_runner_diagnosis import _client_devolvendo, _FakeDB as _DBDoRunner
from tests.test_jobs import _FakeBroker, _FakeDB, _RecDispatcher, _WritableSandbox

PEDIDO = "abre localhost:3000 no meu navegador local e salva num .txt o que aparece na tela"
CONTRATO = ('{"tipo":"arquivo","quantidade":1,"unidade":"arquivo de texto","restricoes":[],'
            '"onde":["localhost:3000"],"campos":["valor"],"fonte":"tela do navegador"}')
TAREFA = "Abra http://localhost:3000 e capture o texto que aparece na tela. Salve em um arquivo .txt."


class _Store:
    def __init__(self, falha: Exception | None = None) -> None:
        self.gravados, self.falha = [], falha

    async def ingest_bytes(self, data, *, name, **kw):
        if self.falha:
            raise self.falha
        entrada = SimpleNamespace(id=uuid4(), name=name, size_bytes=len(data), mime=kw.get("mime"), status="available")
        self.gravados.append((name, data.decode(), kw))
        return entrada


# ── 1. o formato solto, nas palavras dele ───────────────────────────────────
@pytest.mark.parametrize("fala,formato", [
    (PEDIDO, "txt"),
    # Pedidos reais de 05/11 a 08/11.
    ("eu queria que tivesse anotado as questoes para salvar em um arquivo .txt na minha area de trablho", "txt"),
    ("anotas essas questoes em .txt para mim, nao esquece das alternativas", "txt"),
    ("save the page text as a txt.", "txt"),
    ("salva em .md", "md"),
    ("baixa o notas.txt", ""),
    ("abre /Users/usuario/a.txt e me diz", ""),
    ("baixa https://x.com/a.txt", ""),
    ("baixa o video e retorna aqui com botao de download", ""),
    ("responde em md", ""),
])
def test_formato_solto_e_pedido_de_arquivo_de_texto(fala, formato):
    assert tea._formato(fala) == formato


def _decidir(bruto, pedido="", task=""):
    contrato, _ = normalize_contract(bruto)
    return tea.formato_pedido(bruto, contrato, pedido=pedido, task=task)


def test_o_tipo_do_contrato_limita_onde_o_formato_vale():
    assert _decidir(CONTRATO, PEDIDO) == "txt"
    # Turno do sistema: sem fala dele, vale a tarefa do cérebro, que já disse "arquivo".
    assert _decidir(CONTRATO, "", TAREFA) == "txt"
    assert _decidir('{"tipo":"arquivo"}', "baixa o hino em mp3", "baixe o MP3") == ""
    assert _decidir('{"tipo":"livre"}', PEDIDO) == "txt"
    assert _decidir('{"tipo":"livre"}', "", TAREFA) == ""  # só o cérebro falou em .txt
    # Enviar um .txt num formulário é ação; ranking já é tabela.
    assert _decidir('{"tipo":"acao"}', "sobe o .txt no formulário") == ""
    assert _decidir('{"tipo":"ranqueada","quantidade":3,"campos":["nome","preco","link"]}', PEDIDO) == ""


def test_tipo_texto_vale_sem_formato_escrito_e_nao_degrada_o_contrato():
    bruto = '{"tipo":"texto","onde":["localhost:3000"]}'
    contrato, notas = normalize_contract(bruto)
    assert contrato.tipo == "livre" and notas == []
    assert _decidir(bruto, "monta um arquivo com todas as questões") == "txt"


def test_ajuste_desligado_volta_ao_que_era(monkeypatch):
    base = _ajustes_mod.Ajustes()
    monkeypatch.setattr(_ajustes_mod, "ajustes", lambda: base.model_copy(
        update={"jobs": base.jobs.model_copy(update={"texto_em_arquivo": False})}))
    assert _decidir(CONTRATO, PEDIDO) == ""


# ── 2. a abertura do job, nos dois navegadores ──────────────────────────────
@pytest.mark.asyncio
async def test_navegador_dele_abre_sem_contrato_de_download():
    ex = _executor(PEDIDO)
    r = await ex._browser_local_task({"task": TAREFA, "title": "Capturar tela", "delivery_contract": CONTRATO,
                                      "start_url": "http://localhost:3000"})
    spec = ex.db.criados[-1].spec_json
    assert r["ok"] is True and spec["texto_em_arquivo"] == "txt"
    assert spec["delivery_contract"]["tipo"] == "livre" and spec["delivery_contract"]["onde"] == ["localhost"]
    assert "Baixando" not in r["delivery_phrase"]
    assert tea.ORDEM not in spec["task"]  # a tarefa é comparada com a de outros jobs


@pytest.mark.asyncio
async def test_navegador_do_servidor_abre_igual(monkeypatch):
    from shared.config import get_settings

    monkeypatch.setattr(get_settings(), "browser_agent_enabled", True, raising=False)
    ex = _executor("no navegador do servidor, abre exemplo.com e salva num .txt o texto da página")
    r = await ex._browser_task({"task": "Abra exemplo.com e salve o texto num .txt", "title": "Texto",
                                "delivery_contract": '{"tipo":"arquivo"}', "start_url": "https://exemplo.com"})
    assert r["ok"] is True, r
    spec = ex.db.criados[-1].spec_json
    assert spec["texto_em_arquivo"] == "txt" and spec["delivery_contract"]["tipo"] == "livre"


@pytest.mark.asyncio
async def test_download_de_verdade_continua_com_prova_de_download():
    ex = _executor("no meu navegador, baixa a fatura em pdf")
    await ex._browser_local_task({"task": "Baixe a fatura em PDF", "title": "Fatura", "delivery_contract": '{"tipo":"arquivo"}'})
    spec = ex.db.criados[-1].spec_json
    assert "texto_em_arquivo" not in spec and spec["delivery_contract"]["tipo"] == "arquivo"


def test_retomada_por_liberacao_lembra_do_arquivo():
    parado = AgentJob(user_id=uuid4(), session_id=uuid4(), kind="browser_local", title="x", status="waiting",
                      spec_json={"task": "t", "texto_em_arquivo": "txt"}, extra_metadata={})
    row = SimpleNamespace(id=uuid4(), campos=["cpf"], destino="x.com")
    assert spec_de_continuacao(parado, row)["texto_em_arquivo"] == "txt"


def test_a_ordem_nao_vira_pedido_de_acompanhar_download():
    from core.browser_local.driver import _pede_acompanhar_download

    assert _pede_acompanhar_download(tea.ORDEM) is False
    assert tea.com_ordem("currículo", {"texto_em_arquivo": "txt"}).endswith("currículo")
    assert tea.com_ordem("currículo", {}) == "currículo"


# ── 3. o fim do job ─────────────────────────────────────────────────────────
def _job(**spec) -> AgentJob:
    return AgentJob(user_id=uuid4(), session_id=uuid4(), kind="browser_local", title="Capturar tela do localhost:3000",
                    spec_json={"task": TAREFA, "texto_em_arquivo": "txt", **spec}, status="running")


def _terminal(status="completed"):
    return {"status": status, "result_summary": "Li a página.", "extra_metadata": {"entrega": {"fatos": [], "itens": []}}}


@pytest.mark.asyncio
async def test_grava_tudo_o_que_foi_lido_e_pendura_o_botao():
    store, job = _Store(), _job()
    t = await tea.entregar(_terminal(), job, store, trechos=["Menu: Início, Financeiro", "Tabela: 6 projetos"])
    nome, conteudo, kw = store.gravados[0]
    assert nome == "capturar-tela-do-localhost-3000.txt"
    assert conteudo == "Menu: Início, Financeiro\n\nTabela: 6 projetos\n"
    assert kw["user_id"] == job.user_id and kw["session_id"] == job.session_id and kw["retention"] == "perm"
    arquivo = t["extra_metadata"]["files"][0]
    assert arquivo["name"] == nome and arquivo["file_id"] and arquivo["size_bytes"] == len(conteudo.encode())
    assert t["extra_metadata"]["entrega"]["fatos"] == [f"Arquivo: {nome}"] and nome in t["result_summary"]


@pytest.mark.asyncio
async def test_parou_no_meio_entrega_o_que_leu_e_diz():
    t = await tea.entregar(_terminal("failed"), _job(), _Store(), trechos=["metade"])
    assert t["status"] == "failed" and t["extra_metadata"]["files"]
    assert "só com o que li antes de parar" in t["extra_metadata"]["entrega"]["fatos"][0]


@pytest.mark.asyncio
async def test_sem_texto_ou_sem_catalogo_a_mensagem_diz_que_falta_o_arquivo():
    t = await tea.entregar(_terminal(), _job(), _Store(), trechos=["", "  "])
    assert "files" not in t["extra_metadata"] and "não há arquivo" in t["extra_metadata"]["entrega"]["fatos"][0]
    for store in (None, _Store(RuntimeError("cota cheia"))):
        t = await tea.entregar(_terminal(), _job(), store, trechos=["texto"])
        assert "files" not in t["extra_metadata"]
        assert "não consegui gravar o arquivo" in t["extra_metadata"]["entrega"]["fatos"][0]


@pytest.mark.asyncio
async def test_nao_entrega_quando_nao_e_a_hora():
    store = _Store()
    casos = [
        (_job(then="monte e entregue com file_save"), {}, "completed"),  # a continuação entrega
        (_job(texto_em_arquivo=""), {}, "completed"),                     # não era pedido de arquivo
        (_job(), {"baixou": True}, "completed"),                          # a página ofereceu o arquivo
        (_job(), {}, "waiting"),                                          # parada: ainda vai continuar
    ]
    for job, extra, status in casos:
        t = await tea.entregar(_terminal(status), job, store, trechos=["texto"], **extra)
        assert "files" not in t["extra_metadata"] and t["extra_metadata"]["entrega"]["fatos"] == []
    assert store.gravados == []


@pytest.mark.asyncio
async def test_continuacao_pendurada_depois_nao_entrega_outro_igual():
    db = _FakeDB()
    sandbox = _WritableSandbox(SandboxResult(0, "", ""))
    jm = JobManager(db=db, sandbox=sandbox, dispatcher=_RecDispatcher(), tick_interval=1)
    jm.set_scheduled_runner(lambda job: None)
    job = _job(pedido=PEDIDO)
    terminal = await tea.entregar(_terminal(), job, _Store(), trechos=["texto"])
    terminal["extra_metadata"]["entrega"]["itens"] = ["texto"]
    job.spec_json = {**job.spec_json, "then": "avisar que terminou"}  # o verificador de promessa pendurou
    db.jobs[job.id] = job
    await jm._settle(job, terminal)
    texto = next(j for j in db.jobs.values() if j.kind == "scheduled_prompt").spec_json["action"]["texto"]
    assert "capturar-tela-do-localhost-3000.txt`, com o texto lido, JÁ foi entregue" in texto
    assert "entregue ESTE com file_save" not in texto
    assert "itens_arquivo" not in terminal["extra_metadata"]


# ── ponta a ponta: runner → dispatcher → mensagem e notificação ─────────────
class _Permissivo:
    """Banco falso do runner local: o que ele não usa devolve None."""

    def __init__(self):
        self.jobs = {}

    def __getattr__(self, nome):
        async def _nada(*a, **k):
            return [] if nome.startswith("list") else None
        return _nada


@pytest.mark.asyncio
async def test_navegador_dele_ponta_a_ponta(monkeypatch):
    from core.jobs.runner_browser_local import build_browser_local_runner

    vistos = {}
    notas = ["Menu lateral: Início, Financeiro, Bibliotecas", "Projetos: Relatório Anual (04/05/2026)"]

    class _Driver:
        def __init__(self, **kw):
            self.downloaded, self.download_pending = [], None
            self.download_pending_id, self.follow_download = None, False

        async def run(self, task, *, context="", **kw):
            vistos.update(task=task, context=context)
            return SimpleNamespace(
                status="completed", summary="Copiei o texto.", fecho="Copiei o texto da tela.", notes=notas,
                campos=[], revisao=[], url="http://localhost:3000/#!/app/home", steps=[1, 2], abas=[], pending="",
                pergunta="", screenshots=[], screenshot_captions=[], delivery_result=None, respostas=[],
            )

    class _Canal:
        async def request(self, *a, **k):
            return {"ok": True, "result": {"ok": True}}

    monkeypatch.setattr("core.browser_local.driver.BrowserLocalDriver", _Driver)
    monkeypatch.setattr("core.notifications.device_control.get_device_control_broadcaster", lambda: _Canal())
    store = _Store()
    job = _job(device_id="mac", context="material", pedido=PEDIDO)
    job.notify_policy = "chat"
    terminal = await build_browser_local_runner(
        db=_Permissivo(), llm_router=None, model="m", get_file_store=lambda: store)(job)

    assert terminal["status"] == "completed"
    assert vistos["context"].startswith(tea.ORDEM) and vistos["context"].endswith("material")
    assert vistos["task"] == TAREFA
    assert store.gravados[0][1] == "\n\n".join(notas) + "\n"
    assert terminal["extra_metadata"]["entrega"]["conclusao_le_itens"] is True

    # E chega ao chat: o botão na mensagem gravada e na notificação.
    db, broker = _FakeDB(), _FakeBroker()
    for k, v in terminal.items():
        setattr(job, k, v)
    db.jobs[job.id] = job
    disp = ProactiveDispatcher(db=db, broker=broker)
    notif = await disp._create_notification(job, kind="chat_message", title="t", body="b")
    assert notif["payload"]["files"][0]["name"] == "capturar-tela-do-localhost-3000.txt"
    await disp.dispatch(job)
    assert db.messages[0]["metadata"]["files"] == terminal["extra_metadata"]["files"]
    assert "Arquivo: capturar-tela-do-localhost-3000.txt" in db.messages[0]["content"]


@pytest.mark.asyncio
async def test_navegador_do_servidor_ponta_a_ponta(monkeypatch):
    monkeypatch.setattr(httpx, "AsyncClient", _client_devolvendo({
        "ok": True, "success": True, "final_result": "Example Domain\nThis domain is for use in examples.",
        "current_url": "https://exemplo.com"}))
    db, store = _DBDoRunner(), _Store()
    job = AgentJob(user_id=uuid4(), session_id=uuid4(), kind="browser", title="Texto do exemplo",
                   spec_json={"task": "t", "session": "user-default", "texto_em_arquivo": "txt"}, status="running")
    db.jobs[job.id] = job
    terminal = await build_browser_runner(db=db, base_url="http://browser", get_file_store=lambda: store)(job)
    assert store.gravados[0][1] == "Example Domain\nThis domain is for use in examples.\n"
    assert terminal["extra_metadata"]["files"][0]["name"] == "texto-do-exemplo.txt"
