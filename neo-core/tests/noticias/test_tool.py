"""`noticias_resumo`: o código decide entre o guardado e gerar um novo (§11.5)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from core.noticias import tool as tool_mod
from core.noticias.tool import NoticiasResumo

AGORA = datetime.now(timezone.utc)


class _Cad:
    linhas: dict[str, dict] = {}

    def __init__(self, **kw):
        pass

    async def ultimo_resumo(self, categoria, *, desde):
        l = self.linhas.get(categoria)
        if l and datetime.fromisoformat(l["gerado_em"]) >= desde:
            return l
        return None


class _DB:
    def __init__(self):
        self.jobs = []

    async def create_agent_job(self, job):
        self.jobs.append(job)
        return job


class _JM:
    def poke(self):
        pass


class _Store:
    def __init__(self, vivos):
        self.vivos = vivos

    async def get(self, fid):
        if fid in self.vivos:
            return SimpleNamespace(name=f"noticias-{fid}.mp3", size_bytes=1000, status="available")
        return SimpleNamespace(name="x", size_bytes=0, status="expired")


def _linha(categoria, horas, audio="a1", fiel=True):
    return {"categoria": categoria, "gerado_em": (AGORA - timedelta(hours=horas)).isoformat(),
            "resumo": f"## {categoria}", "audio": audio, "audio_fiel": fiel}


def _tool(monkeypatch, linhas, vivos=("a1", "a2", "a3", "e1")):
    _Cad.linhas = linhas
    monkeypatch.setattr(tool_mod, "Cadastros", _Cad)
    db = _DB()
    t = NoticiasResumo(db=db, job_manager=_JM(), user_id=uuid.uuid4(), session_id=uuid.uuid4(),
                       dataset_registry=object(), file_store=_Store(set(vivos)))
    return t, db


@pytest.mark.asyncio
async def test_edicao_recente_vai_por_entrega_literal_sem_gerar(monkeypatch):
    """session-713feffe: copiando 16 mil caracteres o modelo 'corrigiu' uma URL.
    O texto agora vai pela entrega literal de job; o modelo só diz uma frase."""
    t, db = _tool(monkeypatch, {"edicao": {**_linha("edicao", 3, audio="e1"),
                                            "resumo": "## Política\n1. **STF decide** — x\n2. **Senado vota** — y"}})
    r = await t.executar({})
    assert r["guardado"] and r["idade"].startswith("há 3 h")
    assert "resumo" not in r and "arquivos" not in r  # o modelo não recebe o texto para copiar
    assert r["topicos"] == ["STF decide", "Senado vota"]
    job = db.jobs[0]
    assert job.notify_policy == "chat" and "categorias" in job.spec_json
    assert job.spec_json["entrega"]["texto"].startswith("## Política")
    assert job.spec_json["entrega"]["arquivos"] == [{"file_id": "e1", "name": "noticias-e1.mp3", "size_bytes": 1000}]


@pytest.mark.asyncio
async def test_edicao_velha_gera_job_no_chat(monkeypatch):
    t, db = _tool(monkeypatch, {"edicao": _linha("edicao", 25)})
    r = await t.executar({})
    assert r["job_id"] and db.jobs[0].notify_policy == "chat"
    assert db.jobs[0].spec_json == {"categorias": ["tecnologia", "ia", "politica"], "forcar": False, "origem": "pedido"}


@pytest.mark.asyncio
async def test_uma_categoria_guardada(monkeypatch):
    t, db = _tool(monkeypatch, {"politica": _linha("politica", 1, audio="a2")})
    r = await t.executar({"categorias": ["politica"]})
    assert r["guardado"] and db.jobs[0].spec_json["entrega"]["texto"] == "## politica"


@pytest.mark.asyncio
async def test_atualizar_sempre_gera(monkeypatch):
    t, db = _tool(monkeypatch, {"politica": _linha("politica", 1)})
    await t.executar({"categorias": ["politica"], "atualizar": True})
    assert db.jobs[0].spec_json["forcar"] is True and db.jobs[0].spec_json["categorias"] == ["politica"]


@pytest.mark.asyncio
async def test_agenda_e_calada_e_sem_sessao(monkeypatch):
    t, db = _tool(monkeypatch, {"edicao": _linha("edicao", 1)})
    r = await t.executar({"origem": "agenda"})
    job = db.jobs[0]
    assert job.notify_policy == "silent" and job.session_id is None
    assert job.spec_json["origem"] == "agenda" and "note" not in r


@pytest.mark.asyncio
async def test_categoria_invalida_vira_todas(monkeypatch):
    t, db = _tool(monkeypatch, {})
    await t.executar({"categorias": ["esporte"]})
    assert db.jobs[0].spec_json["categorias"] == ["tecnologia", "ia", "politica"]


@pytest.mark.asyncio
async def test_audio_expirado(monkeypatch):
    t, db = _tool(monkeypatch, {"edicao": _linha("edicao", 2, audio="velho")}, vivos=())
    db_arquivos = lambda r, t: db.jobs[0].spec_json["entrega"]["arquivos"]  # noqa: E731
    r = await t.executar({})
    assert db_arquivos(r, t) == [] and "expirou" in r["note"]


@pytest.mark.asyncio
async def test_audio_nao_conferido_avisa(monkeypatch):
    t, _ = _tool(monkeypatch, {"edicao": _linha("edicao", 2, audio="e1", fiel=False)})
    r = await t.executar({})
    assert r["audio_fiel"] is False and "diferenças" in r["note"]


# --- session-89e3ac17: o mesmo resumo colado 2x no mesmo minuto ------------------


def test_ja_na_conversa_por_categoria_e_edicao():
    ent = [{"categorias": ["ia", "politica", "tecnologia"], "gerado_em": ["G1"]}]
    assert tool_mod._ja_na_conversa(ent, {"categorias": ["ia", "politica", "tecnologia"], "gerado_em": ["G1"]})
    assert tool_mod._ja_na_conversa(ent, {"categorias": ["politica"], "gerado_em": ["G1"]})
    assert not tool_mod._ja_na_conversa(ent, {"categorias": ["politica"], "gerado_em": ["G2"]})  # edição nova
    so_pol = [{"categorias": ["politica"], "gerado_em": ["G1"]}]
    assert not tool_mod._ja_na_conversa(so_pol, {"categorias": ["ia", "politica", "tecnologia"], "gerado_em": ["G1"]})
    assert not tool_mod._ja_na_conversa([], {"categorias": ["ia"], "gerado_em": ["G1"]})


@pytest.mark.asyncio
async def test_resumo_ja_colado_nao_cola_de_novo(monkeypatch):
    edicao = {**_linha("edicao", 1, audio="e1"), "resumo": "## IA\n1. **Modelo novo** — x"}
    t, db = _tool(monkeypatch, {"edicao": edicao})

    entregas: list[dict] = []

    async def recentes(minutos):
        return entregas

    t._entregas_recentes = recentes
    r = await t.executar({})
    assert "ja_na_conversa" not in r and len(db.jobs) == 1
    entregas.append(db.jobs[0].spec_json["entregue"])  # o que o 1º pedido gravou

    r = await t.executar({})  # a retomada pediu de novo
    assert r["ja_na_conversa"] and len(db.jobs) == 1  # nenhum job de entrega a mais
    assert r["topicos"] == ["Modelo novo"] and "NÃO repita" in r["note"]

    # atualizar continua gerando (é um pedido novo de verdade)
    r = await t.executar({"atualizar": True})
    assert len(db.jobs) == 2 and "entrega" not in db.jobs[1].spec_json
