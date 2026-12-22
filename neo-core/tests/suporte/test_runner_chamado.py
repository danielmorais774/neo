"""G3 — o runner do chamado: e-mail → regras → triagem → ficha no chat."""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace

import pytest

from core.mailbox.client import MailboxError
from core.suporte import build_chamado_runner
from core.suporte.regras import RegrasIndisponiveis
from core.suporte.runner import texto_do_aviso
from core.suporte.triagem import Ficha
from db.models.agent_job import REATTACHABLE_JOB_KINDS, AgentJob
from tests.suporte.test_triagem import (
    EMAIL_A, EMAIL_B, EMAIL_BOAS_VINDAS, EMAIL_C, FICHA_A, FICHA_B, FICHA_FORA, REGRAS_MD, _Modelo,
)


class _Blocos:
    """O `ChannelStore.session_for` de mentira: guarda os blocos pedidos."""

    def __init__(self):
        self.pedidos: list[tuple] = []
        self.ids: dict[str, uuid.UUID] = {}
        self.quebrado = False

    async def session_for(self, store, user_id, block, **kw):
        if self.quebrado:
            raise RuntimeError("canal fora do ar")
        self.pedidos.append((user_id, block))
        return self.ids.setdefault(block.key, uuid.uuid4())


@pytest.fixture(autouse=True)
def blocos(monkeypatch):
    b = _Blocos()

    async def session_for(store, user_id, block, **kw):
        return await b.session_for(store, user_id, block, **kw)

    monkeypatch.setattr("core.channels.store.ChannelStore.session_for", session_for)
    return b


class _Db:
    def __init__(self, sessao=True):
        self.dono = uuid.uuid4()
        self.sessao = SimpleNamespace(id=uuid.uuid4(), user_id=self.dono) if sessao else None
        self.updates: list[dict] = []
        self.pediu_sessao_de = "nunca"

    async def update_agent_job(self, job_id, **fields):
        self.updates.append(fields)

    async def get_active_session(self, user_id=None, service="neo-desktop"):
        self.pediu_sessao_de = user_id
        return self.sessao


def _ajustes():
    return lambda: SimpleNamespace(suporte=SimpleNamespace(
        credencial="suporte", repo_remoto="github.com/a/b", repo_branch="main",
        regras_arquivo="REGRAS.md", regras_fonte="mac", repo_pasta="/repo", triagem_timeout_s=30,
    ))


def _job(email=EMAIL_A, uid="7"):
    return AgentJob(
        kind="chamado", title="Chamado: x",
        spec_json={"chave": f"s@x:{uid}", "uid": uid, "de": email["de"], "assunto": email["assunto"]},
        notify_policy="silent",
    )


def _runner(modelo, email=EMAIL_A, db=None, *, regras=None, mensagem="ok", coordenadas=None):
    async def ler_mensagem(**kw):
        if mensagem == "sumiu":
            return None
        return {"id": kw["uid"], **email, "texto": email["texto"], "anexos": [], "truncado": False}

    async def ler_regras(*a, **kw):
        if regras is not None:
            raise regras
        return REGRAS_MD

    async def coord(rotulo):
        if coordenadas is not None:
            raise coordenadas
        return {"host": "h", "port": 993, "address": "s@x", "password": "p"}, "suporte"

    async def llm():
        return modelo

    db = db or _Db()
    run = build_chamado_runner(
        db=db, get_store=lambda: None, ajustes=_ajustes(), llm_factory=llm,
        ler_mensagem=ler_mensagem, regras=ler_regras, coordenadas=coord,
    )
    return run, db


def test_chamado_reata_depois_de_um_reinicio():
    assert "chamado" in REATTACHABLE_JOB_KINDS


@pytest.mark.asyncio
async def test_bug_entrega_ficha_no_bloco_do_chamado_e_para_em_ficha_pronta(blocos):
    run, db = _runner(_Modelo(FICHA_A))
    job = _job()
    terminal = await run(job)
    assert terminal["status"] == "completed" and terminal["notify_policy"] == "chat"
    meta = terminal["extra_metadata"]
    assert meta["chamado"]["estado"] == "ficha_pronta"
    assert meta["chamado"]["ficha"]["classe"] == "bug"
    assert [h["estado"] for h in meta["chamado"]["historico"]] == ["ficha_pronta"]
    texto = meta["texto_literal"]
    assert "Classe: Bug (R2)" in texto and "reembolso" in texto and "Falta a sua decisão" in texto
    # o dono é o da conversa de desktop mais recente; a sessão é o bloco do chamado no #geral,
    # NUNCA a conversa aberta (fai_20261209_529d)
    (dono, bloco), = blocos.pedidos
    assert terminal["user_id"] == db.dono == dono
    assert bloco.channel == "geral" and bloco.key == f"chamado:{job.id}"
    assert terminal["session_id"] == blocos.ids[bloco.key] != db.sessao.id
    # espera a decisão dele: classe awaits_owner e uma linha na ilha da notch
    assert meta["aviso"]["classe"] == "awaits_owner"
    assert meta["aviso"]["ilha"]["text"].startswith("Chamado novo · Bug (R2): ")
    assert "\n" not in meta["aviso"]["ilha"]["text"] and meta["aviso"]["ilha"]["title"] == "Suporte"


@pytest.mark.asyncio
async def test_email_fora_do_escopo_e_descartado_em_silencio_sem_abrir_bloco(blocos):
    run, _ = _runner(_Modelo(FICHA_FORA), EMAIL_BOAS_VINDAS)
    terminal = await run(_job(EMAIL_BOAS_VINDAS))
    assert terminal["status"] == "completed" and terminal["notify_policy"] == "silent"
    meta = terminal["extra_metadata"]
    assert meta["chamado"]["estado"] == "descartado" and "texto_literal" not in meta and "aviso" not in meta
    assert "user_id" not in terminal and "session_id" not in terminal and blocos.pedidos == []
    assert "boas-vindas de conta" in terminal["result_summary"]


@pytest.mark.asyncio
async def test_canal_fora_do_ar_avisa_sem_conversa_e_nunca_na_aberta(blocos):
    blocos.quebrado = True
    run, db = _runner(_Modelo(FICHA_A))
    terminal = await run(_job())
    assert terminal["notify_policy"] == "chat" and terminal["user_id"] == db.dono
    assert "session_id" not in terminal


@pytest.mark.asyncio
async def test_nao_e_bug_para_em_resposta_pronta_sem_prometer_envio():
    run, _ = _runner(_Modelo(FICHA_B), EMAIL_B)
    terminal = await run(_job(EMAIL_B))
    assert terminal["extra_metadata"]["chamado"]["estado"] == "resposta_pronta"
    assert "nada foi mandado ao cliente" in terminal["extra_metadata"]["texto_literal"]


@pytest.mark.asyncio
async def test_suspeito_nao_chama_o_modelo_e_o_aviso_diz_para_nao_responder():
    modelo = _Modelo()
    run, _ = _runner(modelo, EMAIL_C)
    terminal = await run(_job(EMAIL_C))
    assert modelo.pedidos == []
    meta = terminal["extra_metadata"]
    assert meta["chamado"]["estado"] == "suspeito"
    assert "Não responda" in meta["texto_literal"] and "Nenhum agente foi chamado" in meta["texto_literal"]


@pytest.mark.asyncio
async def test_o_corpo_do_email_nao_vai_para_o_aviso_nem_para_a_ficha_gravada():
    run, _ = _runner(_Modelo(FICHA_A))
    terminal = await run(_job())
    gravado = json.dumps(terminal["extra_metadata"], ensure_ascii=False)
    assert "pessoal do Forno Azul" not in gravado and "Tentei de novo" not in gravado


@pytest.mark.asyncio
@pytest.mark.parametrize("falha,trecho", [
    (dict(coordenadas=MailboxError("login recusado")), "não consegui ler o e-mail"),
    (dict(regras=RegrasIndisponiveis("deu 404 PRIVADO")), "não consegui ler as regras"),
    (dict(mensagem="sumiu"), "não está mais na caixa"),
])
async def test_falha_avisa_no_chat_com_o_motivo(falha, trecho):
    run, _ = _runner(_Modelo(FICHA_A), **falha)
    terminal = await run(_job())
    assert terminal["status"] == "failed" and terminal["notify_policy"] == "chat"
    assert terminal["extra_metadata"]["aviso"]["ilha"]["text"].startswith("Chamado não triado: ")
    assert trecho in terminal["extra_metadata"]["texto_literal"]
    assert terminal["extra_metadata"]["chamado"]["estado"] == "triagem_falhou"
    assert "nada foi aberto nem respondido" in terminal["extra_metadata"]["texto_literal"]


@pytest.mark.asyncio
async def test_modelo_que_nao_acerta_a_ficha_falha_alto():
    run, _ = _runner(_Modelo("lixo", "mais lixo"))
    terminal = await run(_job())
    assert terminal["status"] == "failed" and "ficha válida" in terminal["result_summary"]


@pytest.mark.asyncio
async def test_erro_do_provedor_falha_alto_em_vez_de_derrubar_o_job():
    class Quebrado:
        async def complete(self, *a, **k):
            raise OSError("rede caiu")

    run, _ = _runner(Quebrado())
    terminal = await run(_job())
    assert terminal["status"] == "failed" and "OSError" in terminal["result_summary"]


@pytest.mark.asyncio
async def test_job_sem_uid_falha_sem_tocar_na_caixa():
    run, _ = _runner(_Modelo(), coordenadas=AssertionError("não devia tocar na caixa"))
    job = _job()
    job.spec_json = {"chave": "x"}
    terminal = await run(job)
    assert terminal["status"] == "failed" and "id do e-mail" in terminal["result_summary"]


@pytest.mark.asyncio
async def test_o_dono_e_o_da_conversa_de_desktop_mais_recente_qualquer_que_seja_o_usuario():
    db = _Db()
    run, _ = _runner(_Modelo(FICHA_A), db=db)
    await run(_job())
    assert db.pediu_sessao_de is None  # sem filtrar por usuário: o banco tem vários


@pytest.mark.asyncio
async def test_sem_sessao_ativa_grava_a_ficha_mesmo_assim_sem_destino():
    run, _ = _runner(_Modelo(FICHA_A), db=_Db(sessao=False))
    terminal = await run(_job())
    assert terminal["status"] == "completed" and "user_id" not in terminal and "session_id" not in terminal


@pytest.mark.asyncio
async def test_anexo_vira_aviso_na_ficha():
    async def com_anexo(**kw):
        return {"id": "7", **EMAIL_A, "anexos": [{"nome": "foto.png"}], "truncado": False}

    async def regras(*a, **kw):
        return REGRAS_MD

    async def coord(r):
        return {"host": "h", "port": 993, "address": "s@x", "password": "p"}, "suporte"

    async def llm():
        return _Modelo(FICHA_A)

    run = build_chamado_runner(db=_Db(), get_store=lambda: None, ajustes=_ajustes(), llm_factory=llm,
                               ler_mensagem=com_anexo, regras=regras, coordenadas=coord)
    terminal = await run(_job())
    assert "anexos; a triagem não os leu" in terminal["extra_metadata"]["texto_literal"]


def test_texto_do_aviso_nao_inventa_secao_vazia():
    ficha = Ficha(classe="falta_informacao", resumo="pouco dado", pedidos_para_suporte=["Qual cupom?"])
    texto = texto_do_aviso({"assunto": "Oi", "de": "x"}, ficha, "resposta_pronta")
    assert "Como reproduzir" not in texto and "Sugestão de melhoria" not in texto
    assert "Para o suporte:\n- Qual cupom?" in texto
