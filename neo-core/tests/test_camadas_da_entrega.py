"""A entrega de um job em camadas: conclusão, resultado e bastidores.

docs/resposta-final-e-bastidores-plan.md. O caso (job ef9ea89a, 27/11): o Daniel
pediu um mix do YouTube e recebeu, no balão, "Segue o bloco com o que foi
coletado", um item de evidência, o caminho do diário e dois prints (um com as
caixinhas rosa da visão). Medido em 30 dias: 128 de 143 entregas do navegador
levavam o diário no texto.

O conserto é do MECANISMO (uma string só para quatro leitores), não do caso:
estes testes cobrem o navegador e também o Claude Code e as notícias.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from core.jobs.camadas import (
    camadas_da_entrega,
    jobs_abertos,
    jobs_da_mensagem,
    montar_delivery,
    nota_de_bastidores,
    papel_da_mensagem,
    problemas_da_conclusao,
    repartir_imagens,
    texto_do_balao,
)
from core.jobs.dispatcher import ProactiveDispatcher
from db.models.agent_job import AgentJob

JOB_ID = "ef9ea89a-c874-447f-bd45-bbb1a52d0b52"


# ── fakes ───────────────────────────────────────────────────────────────


class _DB:
    def __init__(self):
        self.messages: list[dict] = []
        self.notifications: list[dict] = []

    async def save_message(self, **kw):
        self.messages.append(kw)
        return kw

    async def create_notification(self, **kw):
        self.notifications.append(kw)
        return SimpleNamespace(id=uuid4(), created_at=datetime.utcnow())

    async def update_agent_job(self, job_id, **fields):
        return None

    async def fetch_session_messages(self, **kw):
        return []

    async def get_connected_devices(self, user_id):
        return []


class _Broker:
    def __init__(self):
        self.published: list = []

    async def publish(self, user_id, notif):
        self.published.append(notif)


class _Provider:
    """Devolve as respostas na ordem; guarda os prompts."""

    def __init__(self, *respostas: str):
        self.respostas = list(respostas)
        self.prompts: list[str] = []

    async def complete(self, *, messages, **kw):
        self.prompts.append("\n".join(m.content for m in messages))
        texto = self.respostas.pop(0) if self.respostas else ""
        return SimpleNamespace(get_content=lambda: texto)


class _LLM:
    def __init__(self, provider):
        self.p = provider

    def get_provider(self, _):
        return self.p


def _job_do_mix(**kw) -> AgentJob:
    """O job do caso, com as camadas como o runner do navegador declara agora."""
    base = dict(
        id=uuid4(), user_id=uuid4(), session_id=uuid4(), kind="browser_local",
        title="Tocar mix do YouTube", spec_json={"task": "tocar o mix"}, status="completed",
        notify_policy="chat", result_summary="tocando o mix\n\n(diário do passo a passo: logs/x)",
        started_at=datetime.utcnow() - timedelta(seconds=41), finished_at=datetime.utcnow(),
        extra_metadata={
            "entrega": {
                "fecho": "Mix do YouTube 2 tocando, AC/DC - Shoot to Thrill.",
                "itens": ["tocando AC/DC - Shoot to Thrill (5:20), player em reprodução"],
                "fatos": [],
                "bastidores": [
                    "a aba ficou em https://www.youtube.com/watch?v=x&list=RDAD6wqKo51MU",
                    f"diário do passo a passo: logs/browser_local/{JOB_ID}",
                ],
                "cerebro": [],
            },
            "images": [
                {"file_id": "f-fim", "caption": "a tela quando terminei", "where": "backstage"},
                {"file_id": "f-meio", "caption": "no caminho", "where": "backstage"},
            ],
        },
    )
    base.update(kw)
    return AgentJob(**base)


def _disp(*respostas: str):
    db, broker = _DB(), _Broker()
    prov = _Provider(*respostas)
    return ProactiveDispatcher(db=db, broker=broker, llm_router=_LLM(prov)), db, broker, prov


# ── a guarda da conclusão ──────────────────────────────────────────────


@pytest.mark.parametrize(
    "texto",
    [
        "Tá tocando o Mix do YouTube 2 no seu navegador, começando por AC/DC — Shoot to Thrill.",
        "Achei 3 SSDs; o mais barato é o Kingston NV2 por R$ 389,90/mês no Pix e/ou boleto.",
        "Parei e preciso da sua autorização para continuar.",
    ],
)
def test_conclusao_limpa_passa(texto):
    assert problemas_da_conclusao(texto, 320) == []


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        (f"Pronto, job {JOB_ID} terminou.", "uuid"),
        ("Abri https://youtube.com/watch?v=1 pra você.", "endereço"),
        ("Deixei em logs/browser_local/abc o registro.", "caminho"),
        ("Segue o bloco com o que foi coletado.", "bastidor"),
        ("Olhe o diário para ver os passos.", "bastidor"),
        ("x" * 400, "passou de 320"),
    ],
)
def test_conclusao_suja_e_pega(texto, esperado):
    problemas = problemas_da_conclusao(texto, 320)
    assert any(esperado in p for p in problemas), problemas


# ── as camadas, puras ───────────────────────────────────────────────────


def test_balao_leva_conclusao_fatos_e_resultado_e_nunca_bastidor():
    camadas = camadas_da_entrega({
        "fatos": ["⬇ 1 arquivo na sua pasta de downloads: nota.pdf (1200 bytes)"],
        "itens": ["SSD A — R$ 400", "SSD B — R$ 420"],
        "bastidores": ["a aba ficou em https://x.com/busca", "diário do passo a passo: logs/b/1"],
        "cerebro": ['⏸ … chame `browser_local_task` com `continue_job="1"` e MAIS NADA'],
    })
    texto = texto_do_balao("Achei dois SSDs; o mais barato é o A.", camadas)

    assert texto.startswith("Achei dois SSDs")
    assert "nota.pdf" in texto and "- SSD A — R$ 400" in texto
    for bastidor in ("a aba ficou em", "diário", "continue_job"):
        assert bastidor not in texto


def test_imagens_o_runner_decide_e_o_teto_vale_para_todos():
    balao, bastidores = repartir_imagens(
        [
            {"file_id": "a", "where": "bubble"},
            {"file_id": "b"},  # runner antigo: sem `where`
            {"file_id": "c", "where": "backstage"},
        ],
        1,
    )
    assert [i["file_id"] for i in balao] == ["a"]
    assert [i["file_id"] for i in bastidores] == ["b", "c"]


def test_cartao_de_um_item_vem_fechado_e_de_varios_aberto():
    job = _job_do_mix()
    um = montar_delivery(job=job, prosa="ok", camadas=camadas_da_entrega({"itens": ["x"]}),
                         imagens_bastidores=[], result_open_min_items=2, result_preview_items=3)
    varios = montar_delivery(job=job, prosa="ok", camadas=camadas_da_entrega({"itens": ["x", "y"]}),
                             imagens_bastidores=[], result_open_min_items=2, result_preview_items=3)
    assert um["result_open"] is False  # D1
    assert varios["result_open"] is True


def test_relatorio_aberto_por_padrao_e_fechado_quando_o_runner_diz():
    job = _job_do_mix()
    claude = montar_delivery(job=job, prosa="O Claude terminou.", camadas=camadas_da_entrega(
        {"conclusao": "O Claude terminou.", "relatorio": "## Feito\n..."}),
        imagens_bastidores=[], result_open_min_items=2, result_preview_items=3)
    noticias = montar_delivery(job=job, prosa="Resumo pronto.", camadas=camadas_da_entrega(
        {"conclusao": "Resumo pronto.", "relatorio": "## Tecnologia", "relatorio_aberto": False}),
        imagens_bastidores=[], result_open_min_items=2, result_preview_items=3)
    assert claude["result_open"] is True  # D3
    assert noticias["result_open"] is False  # D6


# ── papéis na trilha ────────────────────────────────────────────────────


def test_papel_de_cada_mensagem():
    abertura = {"tool_trace": [{"tool": "browser_local_task", "async_job": True, "job_id": "j1"}]}
    assert papel_da_mensagem("assistant", abertura) == {"role": "progress", "group": ["j1"]}
    assert papel_da_mensagem("assistant", {"source": "agent_job", "job_id": "j1"}) == {
        "role": "final", "group": ["j1"]}
    assert papel_da_mensagem("assistant", {"source": "agent_job_ao_vivo", "job_id": "j1"})["role"] == "progress"
    assert papel_da_mensagem(
        "assistant", {"source": "agent_job_ao_vivo", "job_id": "j1", "pergunta": True})["role"] == "question"
    assert papel_da_mensagem("assistant", {"tool_trace": [{"tool": "web_search"}]}) is None
    assert papel_da_mensagem("user", abertura) is None


def test_jobs_da_mensagem_soma_os_do_claude_e_todo_job_aberto():
    trace = [
        {"tool": "browser_local_task", "async_job": True, "job_id": "b1"},
        {"tool": "claude_task", "async_job": True, "job_id": "c1"},
        {"tool": "web_search", "ok": True},
    ]
    assert jobs_abertos(trace) == [
        {"id": "b1", "kind": "browser_local"}, {"id": "c1", "kind": "claude_code"}]
    assert jobs_da_mensagem(trace, [{"id": "c1", "kind": "claude_code"}]) == [
        {"id": "c1", "kind": "claude_code"}, {"id": "b1", "kind": "browser_local"}]


# ── o dispatcher, ponta a ponta ─────────────────────────────────────────


@pytest.mark.asyncio
async def test_o_caso_do_mix_balao_limpo_bastidores_no_delivery():
    disp, db, broker, prov = _disp(
        "Tá tocando o Mix do YouTube 2 no seu navegador, começando por AC/DC — Shoot to Thrill."
    )
    job = _job_do_mix()
    await disp.dispatch(job)

    salvo = db.messages[0]
    for sujeira in ("diário", "a aba ficou em", "[[IMAGE:", "Segue o bloco", "RDAD6wqKo51MU"):
        assert sujeira not in salvo["content"], sujeira
    assert "- tocando AC/DC" in salvo["content"], "o resultado continua no texto (cérebro e busca)"

    delivery = salvo["metadata"]["delivery"]
    assert delivery["conclusion"].startswith("Tá tocando")
    assert delivery["result_open"] is False
    assert any("diário" in f for f in delivery["backstage"]["footers"])
    assert [i["file_id"] for i in delivery["backstage"]["images"]] == ["f-fim", "f-meio"]
    assert delivery["backstage"]["job"]["duration_s"] == 41

    payload = broker.published[0]["payload"]
    assert payload["conclusion"] == delivery["conclusion"], "a voz e o notch leem só isto"
    assert payload["display"] == {"role": "final", "group": [str(job.id)]}

    # E o redator recebeu a regra da conclusão, não o endereço da aba.
    assert "ESCREVA SÓ A CONCLUSÃO" in prov.prompts[0]
    assert "RDAD6wqKo51MU" not in prov.prompts[0]


@pytest.mark.asyncio
async def test_sem_janela_o_print_do_fim_vai_no_balao():
    disp, db, *_ = _disp("Achei: o mais barato é o SSD A.")
    meta = _job_do_mix().extra_metadata
    meta["images"][0]["where"] = "bubble"
    await disp.dispatch(_job_do_mix(extra_metadata=meta))
    content = db.messages[0]["content"]
    assert "[[IMAGE:file:f-fim|a tela quando terminei]]" in content
    assert "f-meio" not in content


@pytest.mark.asyncio
async def test_conclusao_suja_ganha_uma_reescrita():
    disp, db, _, prov = _disp(
        "Segue o bloco com o que foi coletado: https://youtube.com/watch?v=x",
        "Tá tocando o mix no seu navegador.",
    )
    await disp.dispatch(_job_do_mix())
    assert len(prov.prompts) == 2
    assert "Reescreva" in prov.prompts[1]
    assert db.messages[0]["metadata"]["delivery"]["conclusion"] == "Tá tocando o mix no seu navegador."


@pytest.mark.asyncio
async def test_conclusao_que_continua_suja_vira_o_texto_fixo():
    disp, db, _, prov = _disp("Segue o bloco.", "Segue o bloco de novo.")
    await disp.dispatch(_job_do_mix())
    conclusao = db.messages[0]["metadata"]["delivery"]["conclusion"]
    assert conclusao.startswith("✅ Terminei: Tocar mix do YouTube.")
    assert "bloco" not in conclusao


@pytest.mark.asyncio
async def test_job_sem_camadas_continua_como_antes():
    """Quem não declarou camadas não muda (nem o redator ganha a regra nova)."""
    disp, db, _, prov = _disp("Converti o CSV: 12 linhas.")
    job = AgentJob(user_id=uuid4(), session_id=uuid4(), kind="sandbox_task", title="CSV",
                   spec_json={"command": "python conv.py"}, status="completed",
                   result_summary="exit=0\n12 linhas", notify_policy="chat")
    await disp.dispatch(job)
    assert db.messages[0]["content"] == "Converti o CSV: 12 linhas."
    assert "ESCREVA SÓ A CONCLUSÃO" not in prov.prompts[0]
    assert db.messages[0]["metadata"]["delivery"]["conclusion"] == "Converti o CSV: 12 linhas."


@pytest.mark.asyncio
async def test_relatorio_do_claude_vai_literal_no_cartao_e_o_balao_abre_com_uma_linha():
    disp, db, _, prov = _disp()
    relatorio = "## O que fiz\n- criei index.html\n\n## Não testei\n- o modo escuro"
    job = AgentJob(user_id=uuid4(), session_id=uuid4(), kind="claude_code", title="Jogo da velha",
                   spec_json={}, status="completed", result_summary=relatorio, notify_policy="chat",
                   extra_metadata={"entrega": {
                       "fecho": f"O Claude terminou. O relatório dele:\n\n{relatorio}", "itens": [],
                       "fatos": [], "bastidores": ["Para abrir no terminal: `cd /x && claude --resume s`"],
                       "literal": True, "conclusao": "O Claude terminou: Jogo da velha.",
                       "relatorio": relatorio}})
    await disp.dispatch(job)
    assert prov.prompts == [], "literal: o redator não é chamado"
    salvo = db.messages[0]
    assert salvo["content"].startswith("O Claude terminou: Jogo da velha.")
    assert "## Não testei\n- o modo escuro" in salvo["content"], "o relatório chega inteiro"
    assert "claude --resume" not in salvo["content"]
    d = salvo["metadata"]["delivery"]
    assert d["report"] == relatorio and d["result_open"] is True


@pytest.mark.asyncio
async def test_noticias_abrem_com_uma_linha_e_o_roteiro_fechado():
    disp, db, *_ = _disp()
    roteiro = "## Tecnologia — 27/11\n1. **Manchete** — texto"
    job = AgentJob(user_id=uuid4(), session_id=uuid4(), kind="noticias", title="Resumo",
                   spec_json={}, status="completed", result_summary=roteiro, notify_policy="chat",
                   extra_metadata={"texto_literal": roteiro, "entrega": {
                       "conclusao": "Seu resumo de notícias está pronto: 6 tópico(s).",
                       "relatorio": roteiro, "relatorio_aberto": False}})
    await disp.dispatch(job)
    d = db.messages[0]["metadata"]["delivery"]
    assert d["conclusion"].startswith("Seu resumo de notícias está pronto")
    assert d["report"] == roteiro and d["result_open"] is False


@pytest.mark.asyncio
async def test_aviso_do_meio_e_andamento_e_pergunta_espera():
    disp, db, broker, _ = _disp()
    job = _job_do_mix(status="running")
    await disp.publicar_durante(job, "Vou enviar essa e seguir.")
    await disp.publicar_durante(job, "Qual dos dois tamanhos?", pergunta=True)
    assert db.messages[0]["metadata"]["pergunta"] is False
    assert db.messages[1]["metadata"]["pergunta"] is True
    assert broker.published[0]["payload"]["display"]["role"] == "progress"
    assert broker.published[1]["payload"]["display"]["role"] == "question"


# ── o cérebro continua vendo os bastidores ──────────────────────────────


def test_nota_de_bastidores_leva_o_uuid_da_retomada():
    retomada = f'⏸ PARADO ESPERANDO VOCÊ. chame `browser_local_task` com `continue_job="{JOB_ID}"` e MAIS NADA'
    delivery = montar_delivery(
        job=_job_do_mix(), prosa="Parei e preciso da sua autorização.",
        camadas=camadas_da_entrega({"cerebro": [retomada], "bastidores": ["a aba ficou em https://x"]}),
        imagens_bastidores=[], result_open_min_items=2, result_preview_items=3,
    )
    nota = nota_de_bastidores(delivery, 1500)
    assert f'continue_job="{JOB_ID}"' in nota
    assert "a aba ficou em https://x" in nota
    assert "o usuário NÃO vê isto" in nota
    assert nota_de_bastidores({"backstage": {}}, 1500) == ""


def test_historico_do_cerebro_tem_os_bastidores_mesmo_com_respostas_depois():
    """O uuid saiu do balão: três respostas depois, o cérebro ainda o recebe."""
    from core.session.session_manager import PersistentSessionManager

    delivery = montar_delivery(
        job=_job_do_mix(), prosa="Parei.",
        camadas=camadas_da_entrega({"cerebro": [f'continue_job="{JOB_ID}"']}),
        imagens_bastidores=[], result_open_min_items=2, result_preview_items=3,
    )
    budgeted = [  # do mais novo para o mais velho, como o `_apply_token_budget` devolve
        {"role": "assistant", "content": "resposta 3"},
        {"role": "user", "content": "e aí?"},
        {"role": "assistant", "content": "resposta 2"},
        {"role": "assistant", "content": "resposta 1"},
        {"role": "assistant", "content": "Parei.", "extra_metadata": {"source": "agent_job", "delivery": delivery}},
    ]
    sm = PersistentSessionManager.__new__(PersistentSessionManager)
    hist = sm._render_history(budgeted)
    entrega = next(h for h in hist if h["content"] == "Parei.")
    assert f'continue_job="{JOB_ID}"' in entrega["tool_note"]
    assert entrega["tool_note"].startswith("[registro automático do sistema")


# ── o histórico que o desktop recebe ────────────────────────────────────


def test_historico_do_desktop_leva_papel_delivery_e_detalhes():
    from api.routes.desktop import _serialize_chat_message

    job_id = str(uuid4())
    entrega = SimpleNamespace(
        id=uuid4(), role="assistant", content="Tá tocando.", created_at=datetime.utcnow(),
        mission_id=None,
        extra_metadata={"source": "agent_job", "job_id": job_id, "kind": "browser_local",
                        "delivery": {"v": 1, "conclusion": "Tá tocando."}},
    )
    abertura = SimpleNamespace(
        id=uuid4(), role="assistant", content="Fechado, abri.", created_at=datetime.utcnow(),
        mission_id=None,
        extra_metadata={"tool_trace": [{"tool": "browser_local_task", "async_job": True, "job_id": job_id}]},
    )
    e = _serialize_chat_message(entrega)
    a = _serialize_chat_message(abertura)
    assert e["display"] == {"role": "final", "group": [job_id]}
    assert e["delivery"]["conclusion"] == "Tá tocando."
    assert e["details"] == {"eventType": "agent_job_result", "jobId": job_id}
    assert a["display"] == {"role": "progress", "group": [job_id]}
    assert a["jobs"] == [{"id": job_id, "kind": "browser_local"}]
