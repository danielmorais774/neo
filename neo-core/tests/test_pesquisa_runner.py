"""Pesquisa web: tool ``web_pesquisa``, runner, reatamento e entrega conferida.

docs/pesquisa-web-implementacao-plan.md §5-F4. Aceites cobertos aqui:
- submissão repetida gera 1 pesquisa;
- reload no meio reata (GET antes de POST) e entrega 1 vez;
- prazo vira desfecho ``timeout``, com DELETE e sem entrega tardia;
- serviço vazio vira ``failed`` com o motivo;
- sem o que o motor precisa, a tool sai da paleta.
Sem rede: serviço, banco e relógio falsos.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from core.jobs import runner_pesquisa as rp
from core.jobs.executor import JobToolExecutor
from core.pesquisa import escolha
from db.models.agent_job import AgentJob, job_reatavel
from db.models.research_task import ResearchTask
from shared import ToolCall
from shared.ajustes import Pesquisa

DANIEL = uuid4()


def _aj(**kw):
    base = {"conferencia_corpo_min_palavras": 5, "consulta_intervalo_s": 0.1, "servico_fora_max_s": 30,
            "espera_vez_max_s": 60, "prazo_curta_s": 100}
    base.update(kw)
    return Pesquisa(**base)


@pytest.fixture(autouse=True)
def _ajustes(monkeypatch):
    aj = _aj()
    monkeypatch.setattr(escolha, "_aj", lambda: aj)
    monkeypatch.setattr(escolha, "pesquisa_disponivel", lambda aj=None: True)
    monkeypatch.setattr(escolha, "agora_com_fuso", lambda *a, **k: "01/12/2026 10:00 (America/Fortaleza, UTC-03:00)")
    return aj


# ── fakes ───────────────────────────────────────────────────────────────────
class _DB:
    def __init__(self):
        self.jobs: dict[UUID, AgentJob] = {}
        self.tasks: dict[UUID, ResearchTask] = {}

    async def create_agent_job(self, job):
        self.jobs[job.id] = job
        return job

    async def get_agent_job(self, job_id):
        return self.jobs.get(job_id)

    async def update_agent_job(self, job_id, **fields):
        job = self.jobs.get(job_id)
        for k, v in fields.items():
            setattr(job, k, v)
        return job

    async def list_agent_jobs(self, user_id=None, *, statuses=None, limit=20, kind=None):
        return [
            j for j in self.jobs.values()
            if (user_id is None or j.user_id == user_id)
            and (not statuses or j.status in statuses)
            and (not kind or j.kind == kind)
        ]

    async def create_research_task(self, task):
        self.tasks[task.id] = task
        return task

    async def get_research_task_by_job(self, job_id):
        return next((t for t in self.tasks.values() if t.job_id == job_id), None)

    async def update_research_task(self, task_id, **fields):
        task = self.tasks[task_id]
        for k, v in fields.items():
            setattr(task, k, v)
        return task


class _JM:
    def __init__(self):
        self._active = {}
        self.poked = False

    def poke(self):
        self.poked = True


class _Relogio:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


class _Servico:
    """O neo-research falso. ``roteiro``: estados devolvidos a cada GET depois do POST."""

    def __init__(self, roteiro, *, ja_existe=None, recusas_429=0, fora=0, inicio=None):
        self.inicio = inicio
        self.roteiro = list(roteiro)
        self.existe = ja_existe
        self.recusas_429 = recusas_429
        self.fora = fora
        self.posts: list[dict] = []
        self.deletes: list[str] = []
        self.gets = 0

    async def ler(self, pid):
        if self.fora > 0:
            self.fora -= 1
            raise rp.ServicoFora("ConnectError")
        self.gets += 1
        if self.existe is None:
            return 404, {"detail": "pesquisa não encontrada"}
        if self.roteiro:
            self.existe = {**self.existe, **self.roteiro.pop(0)}
        return 200, dict(self.existe)

    async def criar(self, corpo):
        if self.recusas_429 > 0:
            self.recusas_429 -= 1
            return 429, {"detail": "1 pesquisa(s) rodando"}
        self.posts.append(corpo)
        if self.existe is None:
            # `inicio` = agora: um instante fixo vira bomba-relógio no teste que usa o
            # relógio real (o prazo já teria vencido antes do 1º ciclo).
            from datetime import datetime, timezone

            self.existe = {"id": corpo["id"], "status": "rodando",
                           "inicio": self.inicio or datetime.now(timezone.utc).isoformat(timespec="seconds")}
            return 202, dict(self.existe)
        return 200, dict(self.existe)

    async def cancelar(self, pid):
        self.deletes.append(pid)
        self.existe = {**(self.existe or {}), "status": "cancelada"}
        return 200, dict(self.existe)


_URL_KAFKA = "https://kafka.apache.org/documentation/"


class _Diario:
    def __init__(self, fontes=None, chamadas=None, textos=None, sem_fonte=None):
        self._fontes = [{"url": _URL_KAFKA, "title": "Kafka"}] if fontes is None else fontes
        self._textos = textos or {}
        self._sem_fonte = sem_fonte or []
        self._chamadas = chamadas or []
        self.linhas: list[str] = []

    def fontes(self):
        return self._fontes

    def fontes_entregues(self):
        return len(self._fontes)

    def textos(self):
        return self._textos

    def consultas_sem_fonte(self):
        return self._sem_fonte

    def consultas_que_falharam(self):
        return []

    def chamadas_llm(self):
        return self._chamadas

    def trace(self, texto):
        self.linhas.append(texto)


async def _abrir(db, *, user=DANIEL, sessao=None, args=None):
    ex = JobToolExecutor(db=db, job_manager=_JM(), user_id=user, session_id=sessao or uuid4())
    r = await ex.execute_tool_call(ToolCall(name="web_pesquisa", arguments=args or {"tema": "Kafka vs RabbitMQ"}))
    return r.result


def _runner(db, svc, relogio=None, diario=None, aj=None, dormir=None):
    relogio = relogio or _Relogio()

    async def _dormir(s):
        relogio.t += 5
        if dormir:
            await dormir(s)

    return build(db, svc, relogio, diario, aj, _dormir)


def build(db, svc, relogio, diario, aj, dormir):
    return rp.build_pesquisa_runner(
        db=db, cliente=svc, ajustes_fn=lambda: aj or _aj(), dormir=dormir, relogio=relogio,
        diario_fn=lambda pid: diario or _Diario(),
    )


_RELATORIO = "Kafka guarda o log e permite replay [Kafka](https://kafka.apache.org/documentation/).\n\n" * 3


# ── paleta ──────────────────────────────────────────────────────────────────
def _schemas():
    from core.jobs import JOB_TOOLS

    return list(JOB_TOOLS)


@pytest.mark.parametrize("disponivel", [True, False])
def test_tool_sai_da_paleta_sem_o_que_o_motor_precisa(monkeypatch, disponivel):
    monkeypatch.setattr(escolha, "pesquisa_disponivel", lambda aj=None: disponivel)
    nomes = {t.name for t in escolha.sem_pesquisa_indisponivel(_schemas())}
    assert ("web_pesquisa" in nomes) is disponivel
    assert "deep_research" not in nomes
    # O resto da paleta não é mexido.
    assert "deep_read" in nomes and "neo_bash_background" in nomes


def test_limites_vem_da_profundidade_e_aceitam_os_nomes_antigos():
    aj = _aj()
    assert escolha.limites("profunda", aj)["fontes_max"] == aj.fontes_profunda
    assert escolha.normalizar_profundidade("standard") == "completa"
    assert escolha.normalizar_profundidade("qualquer coisa") == "curta"


# ── tool ────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_tool_abre_job_gptr_com_spec_e_task():
    db = _DB()
    r = await _abrir(db, args={"tema": "Kafka vs RabbitMQ", "instrucoes": "fontes oficiais",
                               "profundidade": "completa", "min_fontes": 4})
    assert r["ok"] is True
    job = db.jobs[UUID(r["job_id"])]
    spec = job.spec_json
    assert job.kind == "research" and job.status == "queued"
    assert spec["motor"] == "gptr" and spec["tema"] == "Kafka vs RabbitMQ"
    assert spec["instrucoes"] == "fontes oficiais" and spec["min_fontes"] == 4
    assert spec["limites"]["palavras"] == _aj().palavras_completa
    assert spec["agora"].startswith("01/12/2026 10:00")
    task = db.tasks[UUID(r["research_id"])]
    assert task.depth == "standard" and task.model == "gptr"


@pytest.mark.asyncio
async def test_submissao_repetida_gera_uma_pesquisa():
    db = _DB()
    sessao = uuid4()
    a = await _abrir(db, sessao=sessao, args={"tema": "Kafka vs RabbitMQ"})
    b = await _abrir(db, sessao=sessao, args={"tema": "kafka VS rabbitmq?"})
    assert b["ok"] is True and b["ja_existia"] is True
    assert a["job_id"] == b["job_id"]
    assert len(db.jobs) == 1
    # Outra conversa é outro pedido.
    c = await _abrir(db, sessao=uuid4(), args={"tema": "Kafka vs RabbitMQ"})
    assert c["job_id"] != a["job_id"]


@pytest.mark.asyncio
async def test_tool_aceita_os_campos_antigos_da_agenda():
    db = _DB()
    r = await _abrir(db, args={"topic": "história do SearXNG", "instructions": "3 fontes", "depth": "deep"})
    spec = db.jobs[UUID(r["job_id"])].spec_json
    assert spec["tema"] == "história do SearXNG" and spec["profundidade"] == "profunda"


@pytest.mark.asyncio
async def test_tool_recusa_motor_desligado_e_tema_vazio(monkeypatch):
    db = _DB()
    assert (await _abrir(db, args={"tema": "  "}))["ok"] is False
    monkeypatch.setattr(escolha, "pesquisa_disponivel", lambda aj=None: False)
    assert (await _abrir(db))["ok"] is False
    assert not db.jobs


@pytest.mark.asyncio
async def test_fontes_cadastradas_sem_cadastro_recusa_sem_job(monkeypatch):
    from core.pesquisa import retriever

    async def _sem(db, user_id):
        return []

    monkeypatch.setattr(retriever, "hosts_do_cadastro", _sem)
    db = _DB()
    r = await _abrir(db, args={"tema": "notícias de IA", "escopo": "fontes_cadastradas"})
    assert r["ok"] is False and "cadastrados" in r["error"]
    assert not db.jobs


def test_corpo_do_servico_separa_tema_de_escopo_e_leva_as_exigencias():
    job = AgentJob(kind="research", title="x", spec_json={})
    spec = {"tema": "notícias de IA", "escopo": "fontes_cadastradas", "recorte": "noticias",
            "instrucoes": "só de hoje", "min_fontes": 3, "agora": "agora",
            "limites": {"palavras": 400, "subconsultas": 3, "prazo_s": 120, "resultados_por_subconsulta": 3}}
    corpo = rp.corpo_do_servico(job, spec)
    assert corpo["consulta"] == "notícias de IA"
    assert corpo["modo"] == "cadastro" and corpo["recorte"] == "noticias" and corpo["prazo_s"] == 120
    assert "só de hoje" in corpo["prompt_relatorio"] and "pelo menos 3 fontes" in corpo["prompt_relatorio"]


# ── runner ──────────────────────────────────────────────────────────────────
async def _job_aberto(db):
    r = await _abrir(db)
    job = db.jobs[UUID(r["job_id"])]
    job.status = "running"
    return job


@pytest.mark.asyncio
async def test_fluxo_normal_entrega_o_relatorio_literal():
    db = _DB()
    job = await _job_aberto(db)
    svc = _Servico([{"status": "rodando", "ultimo_evento": {"evento": "neo_fase", "fase": "escrevendo"}},
                    {"status": "concluida", "relatorio": _RELATORIO, "fim": "2026-12-01T13:00:40+00:00"}],
                   inicio="2026-12-01T13:00:00+00:00")
    diario = _Diario(fontes=[{"url": "https://kafka.apache.org/documentation/", "title": "Kafka"}],
                     chamadas=[{"entrada": 100, "saida": 50, "modelo": "m"}])
    terminal = await _runner(db, svc, diario=diario)(job)

    assert terminal["status"] == "completed"
    assert len(svc.posts) == 1 and svc.posts[0]["id"] == str(job.id)
    entrega = terminal["extra_metadata"]["entrega"]
    assert entrega["relatorio"] == _RELATORIO.strip() and entrega["literal"] is True
    assert "kafka.apache.org" in entrega["relatorio"]
    task = await db.get_research_task_by_job(job.id)
    assert task.status == "completed" and task.sources_json[0]["url"].startswith("https://kafka")
    assert task.stats_json["motor"] == "gptr" and task.stats_json["tokens_entrada"] == 100
    assert task.stats_json["duracao_s"] == 40.0


@pytest.mark.asyncio
async def test_reload_no_meio_reata_sem_novo_post_e_entrega_uma_vez():
    """O reconcile devolveu o job para a fila; o serviço ainda tem a pesquisa."""
    db = _DB()
    job = await _job_aberto(db)
    assert job_reatavel(job)
    svc = _Servico(
        [{"status": "rodando"}, {"status": "concluida", "relatorio": _RELATORIO}],
        ja_existe={"id": str(job.id), "status": "rodando", "inicio": "2026-12-01T13:00:00+00:00"},
    )
    diario = _Diario()
    terminal = await _runner(db, svc, diario=diario)(job)
    assert terminal["status"] == "completed"
    assert svc.posts == []  # GET antes de POST: nunca abre uma segunda pesquisa paga
    assert any("reatada" in linha for linha in diario.linhas)


def test_job_reatavel_so_para_gptr_fora_da_regua():
    assert job_reatavel(AgentJob(kind="research", title="x", spec_json={"motor": "gptr"}))
    assert not job_reatavel(AgentJob(kind="research", title="x", spec_json={"topic": "v2"}))
    assert not job_reatavel(AgentJob(kind="research", title="x", spec_json={"motor": "gptr", "regua": True}))
    assert job_reatavel(AgentJob(kind="claude_code", title="x", spec_json={}))


@pytest.mark.asyncio
async def test_job_do_motor_antigo_na_fila_vira_failed_sem_abrir_pesquisa():
    db = _DB()
    job = await db.create_agent_job(AgentJob(kind="research", title="x", spec_json={"topic": "v2"}))
    svc = _Servico([])
    terminal = await _runner(db, svc)(job)
    assert terminal["status"] == "failed" and "motor de pesquisa antigo" in terminal["result_summary"]
    assert svc.posts == [] and svc.gets == 0


@pytest.mark.asyncio
async def test_prazo_vira_timeout_com_delete_e_sem_entrega():
    db = _DB()
    job = await _job_aberto(db)
    relogio = _Relogio()
    # `inicio` = agora no relógio falso; o serviço fica "rodando" para sempre.
    from datetime import datetime, timezone

    inicio = datetime.fromtimestamp(relogio.t, tz=timezone.utc).isoformat()
    svc = _Servico([{"status": "rodando"}] * 500,
                   ja_existe={"id": str(job.id), "status": "rodando", "inicio": inicio})
    terminal = await _runner(db, svc, relogio=relogio)(job)
    assert terminal["status"] == "timeout"
    assert svc.deletes == [str(job.id)]
    assert "extra_metadata" not in terminal  # nada para entregar depois
    assert (await db.get_research_task_by_job(job.id)).status == "timeout"


@pytest.mark.asyncio
@pytest.mark.parametrize("final,trecho", [
    ({"status": "concluida", "relatorio": "   "}, "sem relatório"),
    ({"status": "falhou", "erro": "RateLimitError: 429 do proxy"}, "RateLimitError"),
    ({"status": "interrompida", "erro": "o neo-research reiniciou"}, "reiniciou"),
])
async def test_servico_vazio_ou_falho_vira_failed_com_motivo(final, trecho):
    db = _DB()
    job = await _job_aberto(db)
    svc = _Servico([final])
    terminal = await _runner(db, svc)(job)
    assert terminal["status"] == "failed"
    assert trecho in terminal["result_summary"]
    assert trecho in (await db.get_research_task_by_job(job.id)).error


@pytest.mark.asyncio
async def test_429_espera_a_vez():
    db = _DB()
    job = await _job_aberto(db)
    svc = _Servico([{"status": "concluida", "relatorio": _RELATORIO}], recusas_429=3)
    terminal = await _runner(db, svc)(job)
    assert terminal["status"] == "completed" and len(svc.posts) == 1


@pytest.mark.asyncio
async def test_servico_fora_por_muito_tempo_vira_failed():
    db = _DB()
    job = await _job_aberto(db)
    svc = _Servico([], fora=100)
    terminal = await _runner(db, svc)(job)
    assert terminal["status"] == "failed" and "não respondeu" in terminal["result_summary"]


@pytest.mark.asyncio
async def test_servico_fora_por_pouco_tempo_segue():
    db = _DB()
    job = await _job_aberto(db)
    svc = _Servico([{"status": "concluida", "relatorio": _RELATORIO}], fora=2)
    assert (await _runner(db, svc)(job))["status"] == "completed"


async def _cancelar_no_meio(db, job, *, status_no_banco):
    svc = _Servico([{"status": "rodando"}] * 500)
    parou = asyncio.Event()

    async def _dormir(s):
        parou.set()
        await asyncio.sleep(0.01)

    runner = rp.build_pesquisa_runner(db=db, cliente=svc, ajustes_fn=_aj, dormir=_dormir,
                                      diario_fn=lambda pid: _Diario())
    task = asyncio.create_task(runner(job))
    await parou.wait()
    job.status = status_no_banco  # o cancel_job grava ANTES de cancelar a task
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    return svc


@pytest.mark.asyncio
async def test_cancelamento_do_usuario_manda_delete():
    db = _DB()
    job = await _job_aberto(db)
    svc = await _cancelar_no_meio(db, job, status_no_banco="cancelled")
    assert svc.deletes == [str(job.id)]
    assert (await db.get_research_task_by_job(job.id)).status == "cancelled"


@pytest.mark.asyncio
async def test_desligamento_nao_apaga_a_pesquisa_no_servico():
    """Reload: o stop() cancela a task, mas o job segue `running` no banco → reatar."""
    db = _DB()
    job = await _job_aberto(db)
    svc = await _cancelar_no_meio(db, job, status_no_banco="running")
    assert svc.deletes == []


@pytest.mark.asyncio
async def test_cancelada_durante_o_reload_nao_vira_completed():
    db = _DB()
    job = await _job_aberto(db)
    svc = _Servico([{"status": "concluida", "relatorio": _RELATORIO}])
    runner = _runner(db, svc)
    job.status = "cancelled"
    terminal = await runner(job)
    assert terminal["status"] == "cancelled"


@pytest.mark.asyncio
async def test_relatorio_grande_vai_cortado_com_aviso_da_aba():
    db = _DB()
    job = await _job_aberto(db)
    grande = ("Parágrafo com quatro palavras [a](https://a.org/x).\n\n" * 400).strip()
    svc = _Servico([{"status": "concluida", "relatorio": grande}])
    diario = _Diario(fontes=[{"url": "https://a.org/x"}])
    terminal = await _runner(db, svc, diario=diario, aj=_aj(entrega_integral_max_palavras=200))(job)
    relatorio = terminal["extra_metadata"]["entrega"]["relatorio"]
    assert "aba Pesquisas" in relatorio
    assert rp.palavras_visiveis(relatorio.split("\n\n_(")[0]) <= 200
    assert (await db.get_research_task_by_job(job.id)).report_markdown == grande


def test_corte_conta_palavras_visiveis_e_nao_os_enderecos():
    """E2E 438ff5dd: 731 palavras davam 8.806 caracteres (40% eram URLs) e o corte por
    caracteres tirou do chat a seção que respondia à pergunta."""
    url = "https://www.exemplo-muito-longo.com.br/blog/" + "x" * 120
    texto = "\n\n".join(f"Parágrafo {i} cita [Fonte]({url}) e {url}." for i in range(50))
    # "Parágrafo N cita Fonte e" = 5 palavras; os 2 endereços (~165 caracteres) não contam.
    assert rp.palavras_visiveis(texto) == 50 * 5
    inteiro, cortado = rp.cortar_relatorio(texto, 250)
    assert not cortado and inteiro == texto.strip()
    parcial, cortado = rp.cortar_relatorio(texto, 100)
    assert cortado and parcial.endswith(".") and rp.palavras_visiveis(parcial) == 100


def test_titulo_curto_da_conclusao():
    longo = "Comparação entre Apache Kafka e RabbitMQ: arquitetura, modelo de mensagens, retenção, ordenação"
    assert rp.titulo_curto(longo) == "Comparação entre Apache Kafka e RabbitMQ"
    assert len(rp.titulo_curto("x" * 300)) == 90


@pytest.mark.asyncio
async def test_min_fontes_nao_cumprido_vira_fato_parcial():
    db = _DB()
    r = await _abrir(db, args={"tema": "Kafka vs RabbitMQ", "min_fontes": 5})
    job = db.jobs[UUID(r["job_id"])]
    svc = _Servico([{"status": "concluida", "relatorio": _RELATORIO}])
    diario = _Diario(fontes=[{"url": "https://a.org"}, {"url": "https://b.org"}])
    terminal = await _runner(db, svc, diario=diario)(job)
    assert any("Parcial" in f for f in terminal["extra_metadata"]["entrega"]["fatos"])


# ── agenda ──────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_agenda_research_usa_a_web_pesquisa(monkeypatch):
    from core.scheduler import runners

    usadas = []

    async def _run_tool(job, action, spec, ai_service):
        usadas.append(action["tool"])
        return {"status": "completed"}

    monkeypatch.setattr(runners, "_run_tool", _run_tool)
    await runners._run_job_action(SimpleNamespace(user_id=DANIEL), {"kind": "research", "spec": {"topic": "x"}}, None)
    assert usadas == ["web_pesquisa"]


# ── prompt do cérebro ───────────────────────────────────────────────────────
def test_regra_11b_so_com_a_web_pesquisa_na_paleta(monkeypatch):
    """A regra que manda comparação/resumo para a pesquisa só existe se a tool existe."""
    from tests.working_memory.test_prompt_layer import _selector

    sel, _ = _selector(enabled=False)
    com = sel._build_core_prompt(DANIEL)
    monkeypatch.setattr(escolha, "pesquisa_disponivel", lambda aj=None: False)
    sem = sel._build_core_prompt(DANIEL)
    assert "11b." in com and "`web_pesquisa`" in com
    assert "11b." not in sem
    assert com.index("11. Fatos") < com.index("11b.") < com.index("12. Você NÃO tem")
    assert "poucas linhas" in com and "responda de memória" in com  # pedido curto (Daniel, 01/12)


# ── fontes oficiais / acadêmicas (fai_20261201_va28) ─────────────────────────
def test_nomes_do_tema_tiram_as_palavras_genericas():
    from core.pesquisa.preferencia import nomes_do_tema

    tema = "Comparação entre Apache Kafka e RabbitMQ: arquitetura, retenção e casos de uso recomendados"
    assert nomes_do_tema(tema) == ("apache", "kafka", "rabbitmq")
    assert "aws" in nomes_do_tema("Preços da AWS e do GCP")
    assert "dos" not in nomes_do_tema("Preços dos planos")


@pytest.mark.parametrize("url,oficial", [
    ("https://kafka.apache.org/documentation/", True),
    ("https://www.rabbitmq.com/docs/streams", True),
    ("https://github.com/apache/kafka/blob/trunk/README.md", True),
    ("https://github.com/Rafael01Gx/Mensageria-com-Java-RabbitMQ-e-Kafka", False),
    ("https://kafka-python.readthedocs.io/en/master/", False),
    ("https://pt.linkedin.com/pulse/kafka-vs-rabbitmq", False),
    ("https://www.datahackers.news/p/comparativo-apache-kafka-vs-rabbitmq", False),
    ("https://www.gov.br/anpd/pt-br", True),  # governo: fonte primária
    ("https://httpd.apache.org/docs/", False),  # rótulo principal "httpd"
    ("https://www.gta.ufrj.br/ensino/trabalho.html", False),  # acadêmico não é oficial
    ("https://docs.confluent.io/kafka/", False),  # fornecedor, não o projeto
])
def test_fonte_oficial_e_o_site_do_proprio_assunto(url, oficial):
    from core.pesquisa.preferencia import e_oficial

    assert e_oficial(url, ("apache", "kafka", "rabbitmq")) is oficial


def test_tool_grava_fontes_e_nomes_no_spec():
    from core.jobs.pesquisa_tool import normalizar_pedido

    p = normalizar_pedido({"tema": "Kafka vs RabbitMQ", "fontes": "oficial"}, _aj())
    assert p["fontes"] == "oficiais" and p["nomes"] == ["kafka", "rabbitmq"]
    assert normalizar_pedido({"tema": "x", "fontes": "???"}, _aj())["fontes"] == "qualquer"


@pytest.mark.asyncio
async def test_mesmo_tema_com_outra_exigencia_de_fonte_e_outra_pesquisa():
    db = _DB()
    sessao = uuid4()
    a = await _abrir(db, sessao=sessao, args={"tema": "Kafka vs RabbitMQ"})
    b = await _abrir(db, sessao=sessao, args={"tema": "Kafka vs RabbitMQ", "fontes": "oficiais"})
    assert a["job_id"] != b["job_id"]


def test_limites_novos_por_profundidade():
    aj = _aj()
    lim = escolha.limites("profunda", aj)
    assert lim["fontes_max"] == aj.fontes_profunda and lim["tokens_max"] == aj.tokens_profunda
    # As subconsultas conseguem somar o teto de fontes.
    # (o SDK busca também a pergunta original: subconsultas + 1 buscas).
    assert lim["resultados_por_subconsulta"] * (lim["subconsultas"] + 1) >= lim["fontes_max"]
    assert lim["resultados_por_subconsulta"] * lim["subconsultas"] < lim["fontes_max"] + lim["resultados_por_subconsulta"]
    assert lim["tokens_redacao"] >= aj.palavras_profunda * 2
    assert escolha.limites("curta", aj)["tokens_redacao"] == 12000


def test_corpo_do_servico_leva_fontes_e_tokens_da_redacao():
    job = AgentJob(kind="research", title="x", spec_json={})
    spec = {"tema": "Kafka vs RabbitMQ", "fontes": "oficiais", "agora": "agora",
            "limites": escolha.limites("profunda", _aj())}
    corpo = rp.corpo_do_servico(job, spec)
    assert corpo["fontes"] == "oficiais" and corpo["tokens_redacao"] >= 15000
    assert "FONTES OFICIAIS" in corpo["prompt_relatorio"]
    assert "uma das partes" in corpo["prompt_relatorio"]  # comparação escrita por um dos lados (E2E d678d01f)
    assert "## Resposta" in corpo["prompt_relatorio"]


@pytest.mark.asyncio
async def test_sem_nenhuma_fonte_oficial_a_entrega_diz_isso():
    db = _DB()
    r = await _abrir(db, args={"tema": "Kafka vs RabbitMQ", "fontes": "oficiais"})
    job = db.jobs[UUID(r["job_id"])]
    svc = _Servico([{"status": "concluida", "relatorio": _RELATORIO}])
    blogs = _Diario(fontes=[{"url": "https://pt.linkedin.com/pulse/x"}, {"url": "https://blog.com/y"}])
    terminal = await _runner(db, svc, diario=blogs)(job)
    assert any("Não achei nenhuma fonte oficial" in f for f in terminal["extra_metadata"]["entrega"]["fatos"])

    job2 = db.jobs[UUID((await _abrir(db, sessao=uuid4(), args={"tema": "Kafka", "fontes": "oficiais"}))["job_id"])]
    com = _Diario(fontes=[{"url": "https://kafka.apache.org/documentation/", "preferida": True}])
    terminal = await _runner(db, _Servico([{"status": "concluida", "relatorio": _RELATORIO}]), diario=com)(job2)
    assert terminal["extra_metadata"]["entrega"]["fatos"] == []
    assert terminal["extra_metadata"]["pesquisa"]["fontes_preferidas"] == 1



# ── leitura, nomes e caderno (E2E d678d01f) ─────────────────────────────────
def test_leitura_pagina_curta_vai_inteira_e_menu_nao_e_conteudo():
    from core.pesquisa.leitura import palavras_de_conteudo, trecho_relevante

    assert palavras_de_conteudo("Get Started\nIntroduction\nQuickstart\nDocs") == 0
    curta = "Menu\nUma linha de texto corrido com mais de oito palavras aqui dentro."
    assert trecho_relevante(curta, "qualquer", 1000) == curta


def test_nomes_do_tema_preferem_os_nomes_proprios():
    from core.pesquisa.preferencia import nomes_do_tema

    tema = ("Apache Kafka e RabbitMQ: diferenças arquiteturais, padrões de uso, garantias, escalabilidade "
            "e critérios práticos para escolher entre eles")
    assert nomes_do_tema(tema) == ("apache", "kafka", "rabbitmq")
    assert nomes_do_tema("kafka vs rabbitmq") == ("kafka", "rabbitmq")  # sem maiúscula: a regra geral


def test_limites_levam_a_leitura_da_profundidade():
    aj = _aj()
    assert escolha.limites("completa", aj)["leitura_max_chars"] == aj.leitura_completa


def test_rota_aplica_os_limites_do_job():
    from api.routes import pesquisa_interna as rota

    job = AgentJob(kind="research", title="x", spec_json={"limites": escolha.limites("profunda", _aj())})
    aj = rota._aj_do_job(job)
    assert aj.fontes_max == _aj().fontes_profunda
    assert aj.leitura_max_chars == _aj().leitura_profunda
    assert aj.tokens_max_por_pesquisa == _aj().tokens_profunda


def test_caderno_usa_o_tema_quando_a_tool_nao_devolve_titulo():
    from modules.desktop.ai_service import _titulo_do_job

    assert _titulo_do_job({"job_id": "x"}, {"tema": "Kafka vs RabbitMQ"}) == "Kafka vs RabbitMQ"
    assert _titulo_do_job({"title": "T"}, {"tema": "x"}) == "T"
    assert _titulo_do_job({}, {}) is None



# ── fontes oficiais: palavras-chave, idioma, governo (E2E 8df0a18b / 9e247272) ──
def test_palavras_chave_traduzem_os_termos_tecnicos():
    from core.pesquisa.preferencia import palavras_chave

    assert palavras_chave("replicação e alta disponibilidade no PostgreSQL", ("postgresql",)) == [
        "replication", "availability"]
    assert palavras_chave("suporte a JSON e JSONB no PostgreSQL", ("postgresql",)) == ["json", "jsonb"]
    assert palavras_chave("PostgreSQL versus MySQL: diferenças e vantagens", ("postgresql", "mysql")) == []
    assert palavras_chave("MongoDB Atlas Vector Search", ("mongodb",)) == ["atlas", "vector", "search"]


def test_mesma_pagina_em_outro_idioma_e_a_mesma():
    from core.pesquisa.preferencia import chave_de_pagina

    assert chave_de_pagina("https://www.mongodb.com/pt-br/products/x") == chave_de_pagina("https://www.mongodb.com/es/products/x")
    assert chave_de_pagina("https://go.dev/doc/go/x") != chave_de_pagina("https://go.dev/doc/x")  # "go" é assunto


def test_governo_so_e_oficial_sem_site_do_projeto():
    from core.pesquisa.preferencia import e_oficial

    assert e_oficial("https://www.caixa.gov.br/", ("postgresql",), ("postgresql.org",)) is False
    assert e_oficial("https://www.gov.br/anpd/pt-br", ("lgpd",), ()) is True
    assert e_oficial("https://www.couchbase.com/products/", ("couchbase",), ("couchbase.com",)) is True


# ── conferência na entrega (F5) ─────────────────────────────────────────────
@pytest.mark.asyncio
async def test_entrega_conferida_tira_link_inventado_e_registra():
    db = _DB()
    job = await _job_aberto(db)
    inventado = "https://inventado.example.com/x"
    relatorio = _RELATORIO + f"Rende 40% mais ([Blog]({inventado})).\n\n## Fontes\n- {inventado}\n"
    diario = _Diario(sem_fonte=["preço do Kafka gerenciado"], textos={_URL_KAFKA: "o log permite replay"})
    terminal = await _runner(db, _Servico([{"status": "concluida", "relatorio": relatorio}]), diario=diario)(job)

    no_chat = terminal["extra_metadata"]["entrega"]["relatorio"]
    assert inventado not in no_chat and inventado not in terminal["result_summary"]
    assert "## Fontes" not in no_chat and "preço do Kafka gerenciado" in no_chat
    assert any("Tirei 1 link" in f for f in terminal["extra_metadata"]["entrega"]["fatos"])
    task = await db.get_research_task_by_job(job.id)
    assert task.report_markdown == no_chat
    assert task.quality_json["conferencia"]["links"]["removidos"] == [inventado]
    assert task.sources_json[0]["citada"] is True and task.sources_json[0]["host"] == "kafka.apache.org"
    assert "numeros_taxa" in task.stats_json


@pytest.mark.asyncio
async def test_conferencia_quebrada_nao_perde_a_pesquisa_e_e_dita():
    db = _DB()
    job = await _job_aberto(db)

    class _Quebrado(_Diario):
        def textos(self):
            raise OSError("disco")

    terminal = await _runner(db, _Servico([{"status": "concluida", "relatorio": _RELATORIO}]), diario=_Quebrado())(job)
    assert terminal["status"] == "completed"
    assert any("Não consegui conferir" in f for f in terminal["extra_metadata"]["entrega"]["fatos"])


def test_min_fontes_zero_e_sem_minimo():
    """E2E a6fbe5df: o cérebro mandou `min_fontes: 0` e virava mínimo de 1."""
    from core.jobs.pesquisa_tool import normalizar_pedido

    assert normalizar_pedido({"tema": "x", "min_fontes": 0}, _aj())["min_fontes"] is None
    assert normalizar_pedido({"tema": "x", "min_fontes": "3"}, _aj())["min_fontes"] == 3


def _regua():
    import importlib.util
    from pathlib import Path

    caminho = Path(__file__).resolve().parents[1] / "scripts" / "regua_pesquisa.py"
    spec = importlib.util.spec_from_file_location("regua_pesquisa", caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_regua_conta_itens_e_nao_linhas_com_link():
    """Régua F5 (01/12): 5 notícias contavam 10 (subitens linkados) ou 1 (título "### 1.")."""
    contar = _regua().itens_com_link
    subitens = "\n".join(
        f"{i}. **Notícia {i}**\n   * Data: 01/12 — [A](https://a.org/{i})\n   * Resumo [B](https://b.org/{i})"
        for i in range(1, 6)
    )
    titulos = "Intro.\n\n" + "\n\n".join(
        f"### {i}. Notícia {i}\n**Publicado em:** hoje — [A](https://a.org/{i})\n* Resumo [B](https://b.org/{i})"
        for i in range(1, 6)
    ) + "\n\n## O que não encontrei\n- Nada além de [C](https://c.org)."
    simples = "\n".join(f"- Notícia {i} [A](https://a.org/{i})" for i in range(1, 4)) + "\n- Sem link"
    assert contar(subitens) == 5
    assert contar(titulos) == 5
    assert contar(simples) == 3
