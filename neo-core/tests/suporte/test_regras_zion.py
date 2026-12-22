"""O REGRAS.md pelo espelho no Zion: hash conferido, e o Mac como reserva."""

from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest

from core.suporte import build_chamado_runner
from core.suporte import runner as runner_mod
from core.suporte.regras import RegrasIndisponiveis, extrair_regras_do_registro, ler_regras_do_zion
from core.zion.cliente import ZionIndisponivel, ZionRecusou
from db.models.agent_job import AgentJob
from tests.suporte.test_triagem import EMAIL_A, FICHA_A, REGRAS_MD, _Modelo


def _body(texto=REGRAS_MD, sha=None, marcadores=True):
    texto = texto.strip()
    sha = sha or hashlib.sha256(texto.encode()).hexdigest()
    miolo = f"===REGRAS-INICIO===\n{texto}\n===REGRAS-FIM===" if marcadores else texto
    return f"Espelho do REGRAS.md.\nsha256 (do texto): {sha}\n{miolo}"


class _Cliente:
    def __init__(self, resposta=None, erro=None):
        self.resposta, self.erro, self.pedidos = resposta, erro, []

    async def chamar(self, tool, args):
        self.pedidos.append((tool, args))
        if self.erro:
            raise self.erro
        return self.resposta


def _registro(**kw):
    return {"id": "mem_1", "status": "active", "superseded_by": None, "body": _body(), **kw}


def test_extrai_o_texto_e_confere_o_hash():
    assert extrair_regras_do_registro(_body()) == REGRAS_MD.strip()


def test_hash_que_nao_bate_e_recusado():
    with pytest.raises(RegrasIndisponiveis, match="não bate"):
        extrair_regras_do_registro(_body(sha="0" * 64))
    editado = _body().replace("R$ 80,00 ou mais", "R$ 50,00 ou mais")
    with pytest.raises(RegrasIndisponiveis, match="não bate"):
        extrair_regras_do_registro(editado)


def test_sem_marcadores_ou_sem_hash_e_recusado():
    with pytest.raises(RegrasIndisponiveis, match="marcadores"):
        extrair_regras_do_registro(_body(marcadores=False))
    sem_hash = _body().replace("sha256", "outra coisa")
    with pytest.raises(RegrasIndisponiveis, match="sha256"):
        extrair_regras_do_registro(sem_hash)


def test_texto_que_nao_e_o_regras_e_recusado():
    with pytest.raises(RegrasIndisponiveis, match="R1"):
        extrair_regras_do_registro(_body("# Outra coisa qualquer"))


@pytest.mark.asyncio
async def test_le_pelo_record_get_com_full():
    c = _Cliente(_registro())
    assert "R2" in await ler_regras_do_zion(registro_id="mem_1", cliente=c)
    assert c.pedidos == [("record_get", {"id": "mem_1", "full": True})]


@pytest.mark.asyncio
@pytest.mark.parametrize("cliente,trecho", [
    (_Cliente(erro=ZionIndisponivel("fora do ar")), "o Zion não respondeu"),
    (_Cliente(erro=ZionRecusou("sem acesso")), "o Zion não respondeu"),
    (_Cliente({"error": "not_found", "message": "não existe"}), "não achou"),
    (_Cliente(_registro(superseded_by="mem_2")), "substituído"),
    (_Cliente(_registro(status="archived")), "substituído"),
])
async def test_falhas_do_zion_viram_regras_indisponiveis(cliente, trecho):
    with pytest.raises(RegrasIndisponiveis, match=trecho):
        await ler_regras_do_zion(registro_id="mem_1", cliente=cliente)


@pytest.mark.asyncio
async def test_sem_id_configurado():
    with pytest.raises(RegrasIndisponiveis, match="regras_zion_id"):
        await ler_regras_do_zion(registro_id="  ", cliente=_Cliente())


# ── a ordem das fontes no runner ─────────────────────────────────────────

def _runner(monkeypatch, *, zion_falha=False, mac_falha=False):
    usadas: list[str] = []

    async def zion(**kw):
        usadas.append("zion")
        if zion_falha:
            raise RegrasIndisponiveis("espelho quebrado")
        return REGRAS_MD

    async def mac(**kw):
        usadas.append("mac")
        if mac_falha:
            raise RegrasIndisponiveis("desktop fechado")
        return REGRAS_MD

    monkeypatch.setattr(runner_mod, "ler_regras_do_zion", zion)
    monkeypatch.setattr(runner_mod, "ler_regras_do_mac", mac)
    cfg = SimpleNamespace(
        credencial="s", repo_remoto="github.com/a/b", repo_branch="main", regras_arquivo="REGRAS.md",
        regras_fonte="zion", regras_zion_id="mem_1", repo_pasta="/repo", triagem_timeout_s=30,
    )

    async def ler_mensagem(**kw):
        return {"id": "7", **EMAIL_A, "anexos": [], "truncado": False}

    async def coord(r):
        return {"host": "h", "port": 993, "address": "s@x", "password": "p"}, "s"

    async def llm():
        return _Modelo(FICHA_A)

    class Db:
        async def update_agent_job(self, *a, **k):
            return None

        async def get_active_session(self, *a, **k):
            return None

    run = build_chamado_runner(db=Db(), get_store=lambda: None, ajustes=lambda: SimpleNamespace(suporte=cfg),
                               llm_factory=llm, ler_mensagem=ler_mensagem, coordenadas=coord)
    job = AgentJob(kind="chamado", title="t", spec_json={"uid": "7", "de": EMAIL_A["de"], "assunto": EMAIL_A["assunto"]})
    return run, job, usadas


@pytest.mark.asyncio
async def test_zion_primeiro_e_o_mac_nem_e_tocado(monkeypatch):
    run, job, usadas = _runner(monkeypatch)
    assert (await run(job))["status"] == "completed" and usadas == ["zion"]


@pytest.mark.asyncio
async def test_zion_quebrado_cai_no_mac(monkeypatch):
    run, job, usadas = _runner(monkeypatch, zion_falha=True)
    assert (await run(job))["status"] == "completed" and usadas == ["zion", "mac"]


@pytest.mark.asyncio
async def test_as_duas_fontes_quebradas_falha_alto_com_os_dois_motivos(monkeypatch):
    run, job, usadas = _runner(monkeypatch, zion_falha=True, mac_falha=True)
    terminal = await run(job)
    texto = terminal["extra_metadata"]["texto_literal"]
    assert terminal["status"] == "failed" and "espelho quebrado" in texto and "desktop fechado" in texto
