"""F6: notícias e fontes cadastradas.

docs/pesquisa-web-implementacao-plan.md §5-F6. Aceites cobertos aqui:
- virada de dia (23:50 e 00:10 no fuso do usuário);
- item sem data fora; data vem do feed/busca, nunca do redator;
- só entra no relatório item cuja URL está no diário;
- redator fora do ar: lista só com os títulos, dita;
- cadastro: sem busca aberta; ``fontes_e_web`` soma as duas;
- reatamento depois da coleta não relê nem duplica o diário.
Sem rede: feeds, busca, leitura e LLM falsos; diário real em ``tmp_path``.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from core.jobs import runner_pesquisa as rp
from core.noticias.coleta import Manchete
from core.pesquisa import escolha, noticias as nt
from core.pesquisa.diario import Diario
from shared.ajustes import Pesquisa
from tests.test_pesquisa_runner import DANIEL, _DB, _JM, _Relogio, _abrir

FORTALEZA = ZoneInfo("America/Fortaleza")


def _aj(**kw):
    base = {"conferencia_corpo_min_palavras": 80, "consulta_intervalo_s": 0.1, "noticias_itens_max": 3}
    base.update(kw)
    return Pesquisa(**base)


def _em(h, m=0, dia=1):
    return datetime(2026, 12, dia, h, m, tzinfo=FORTALEZA)


# ── janela ──────────────────────────────────────────────────────────────────
def test_janela_as_2350_cobre_o_dia_inteiro():
    j = nt.janela_do_dia(_em(23, 50), "America/Fortaleza")
    assert j.inicio == _em(0, 0)
    assert j.contem(_em(0, 5)) and j.contem(_em(23, 49))
    assert not j.contem(_em(23, 59, dia=30 + 0).replace(month=11))  # 30/11 23:59: ontem


def test_janela_as_0010_so_tem_dez_minutos_e_ontem_fica_fora():
    j = nt.janela_do_dia(_em(0, 10), "America/Fortaleza")
    assert j.contem(_em(0, 3))
    assert not j.contem(datetime(2026, 11, 30, 23, 50, tzinfo=FORTALEZA))


def test_data_do_utc_e_comparada_no_fuso_do_usuario():
    # 02:30 UTC de 01/12 = 23:30 de 30/11 em Fortaleza (UTC-3): é de ontem.
    j = nt.janela_do_dia(_em(10, 0), "America/Fortaleza")
    assert not j.contem(nt.data_de("2026-12-01T02:30:00+00:00"))
    assert j.contem(nt.data_de("2026-12-01T05:00:00+00:00"))


def test_item_sem_data_nao_conta_e_naive_vira_utc():
    j = nt.janela_do_dia(_em(10, 0), "America/Fortaleza")
    assert not j.contem(None) and nt.data_de("") is None and nt.data_de("lixo") is None
    assert nt.data_de("2026-12-01T08:00:00").tzinfo is not None


def test_janela_vai_e_volta_do_spec():
    j = nt.janela_do_dia(_em(9, 30), "America/Fortaleza")
    assert nt.Janela.de_spec(j.para_spec()) == j
    assert nt.Janela.de_spec({"x": 1}) is None


# ── tema ────────────────────────────────────────────────────────────────────
def test_categoria_do_cadastro_igual_ao_tema_vale_a_categoria_inteira():
    anc = ("ia", "ai", "inteligencia artificial")
    assert nt.do_tema("Nova versão do modelo", "", "https://x.com/a", "ia", "notícias de IA", anc)
    assert not nt.do_tema("Eleição no Senado", "", "https://x.com/b", "politica", "notícias de IA", anc)


def test_tema_sem_nome_forte_nao_filtra():
    assert nt.do_tema("Qualquer coisa", "", "https://x.com/a", "", "notícias de hoje", ())


# ── redator ─────────────────────────────────────────────────────────────────
def test_interpretar_descarta_numero_inexistente_repetido_e_sem_titulo():
    bruto = json.dumps({"itens": [
        {"n": 1, "titulo": "A", "frase": "fa"}, {"n": 1, "titulo": "A de novo", "frase": ""},
        {"n": 9, "titulo": "fantasma", "frase": ""}, {"n": 2, "titulo": "", "frase": "x"},
        {"n": "3", "titulo": "C", "frase": "fc"}, {"n": 2, "titulo": "B", "frase": "fb"},
    ]})
    itens = nt.interpretar("texto antes " + bruto + " depois", 3, 5)
    assert [(i.n, i.titulo) for i in itens] == [(1, "A"), (3, "C"), (2, "B")]
    assert nt.interpretar("sem json", 3, 5) == [] and nt.interpretar('{"itens": 3}', 3, 5) == []


def test_interpretar_respeita_o_teto_de_itens():
    bruto = json.dumps({"itens": [{"n": i, "titulo": f"t{i}", "frase": ""} for i in range(1, 8)]})
    assert len(nt.interpretar(bruto, 8, 5)) == 5


def test_renderizar_usa_link_e_data_do_diario_nao_do_modelo():
    j = nt.janela_do_dia(_em(15, 0), "America/Fortaleza")
    fontes = [{"url": "https://g1.globo.com/ia/n1", "publicado_em": "2026-12-01T12:42:00+00:00"}]
    md = nt.renderizar([nt.Item(1, "Título do modelo", "O fato.")], fontes, tema="IA", janela=j)
    assert "### 1. Título do modelo" in md
    assert "01/12/2026 09:42 · [g1.globo.com](https://g1.globo.com/ia/n1)" in md
    assert "O fato." in md


def test_renderizar_sem_itens_diz_que_nao_achou():
    md = nt.renderizar([], [], tema="IA", janela=nt.janela_do_dia(_em(0, 10), "America/Fortaleza"))
    assert "Não encontrei" in md and "## O que não encontrei" in md


# ── fluxo no runner ─────────────────────────────────────────────────────────
class _Pagina:
    def __init__(self, url, titulo, texto):
        self.url, self.title, self.text = url, titulo, texto


def _leitura(url, titulo, texto):
    return SimpleNamespace(pagina=_Pagina(url, titulo, texto), via="direto",
                           veredito=SimpleNamespace(status="completo", motivo=""))


def _m(titulo, url, quando, fonte="G1 IA", cat="ia"):
    return Manchete(fonte_id="1", fonte_nome=fonte, categoria=cat, linha_editorial="", titulo=titulo, url=url,
                    publicado_em=quando, resumo_feed="")


class _Web:
    def __init__(self, resultados=None, erro=None):
        self.resultados, self.erro, self.chamadas = resultados or [], erro, []

    async def search(self, q, **kw):
        self.chamadas.append((q, kw))
        if self.erro:
            return {"error": self.erro, "message": "fora"}
        return {"results": self.resultados, "backend": "bing_noticias"}


def _montar(db, tmp_path, *, web=None, fontes=None, manchetes=None, completar=None, paginas=None):
    lidas: list[str] = []
    coletas: list[str] = []

    async def fontes_fn(user_id):
        return fontes if fontes is not None else [{"id": "1", "nome": "G1 IA", "categoria": "ia", "url": "https://g1.globo.com/ia"}]

    async def coletar(fonte, *, desde, limite):
        coletas.append(fonte["nome"])
        return list((manchetes or {}).get(fonte["nome"], [])), None

    async def ler(url):
        lidas.append(url)
        return _leitura(url, f"Título de {url[-3:]}", (paginas or {}).get(url, "Texto da matéria. " * 40))

    async def completar_padrao(sistema, usuario, max_tokens):
        return json.dumps({"itens": [{"n": 1, "titulo": "Primeira", "frase": "Aconteceu a primeira."},
                                      {"n": 2, "titulo": "Segunda", "frase": "Aconteceu a segunda."}]})

    relogio = _Relogio()
    runner = rp.build_pesquisa_runner(
        db=db, ajustes_fn=lambda: _aj(), relogio=relogio, diario_fn=lambda pid: Diario(pid, tmp_path),
        web_search=web, fontes_fn=fontes_fn, coletar_fn=coletar, ler_fn=ler,
        completar_fn=completar or completar_padrao,
    )
    return runner, lidas, coletas


async def _job_noticias(db, **args):
    pedido = {"tema": "notícias de IA", "recorte": "noticias", "escopo": "fontes_cadastradas", **args}
    r = await _abrir(db, args=pedido)
    assert r["ok"], r
    job = db.jobs[__import__("uuid").UUID(r["job_id"])]
    job.status = "running"
    return job


@pytest.fixture(autouse=True)
def _cadastro_existe(monkeypatch):
    async def hosts(db, user_id):
        return ["g1.globo.com"]

    from core.pesquisa import retriever

    monkeypatch.setattr(retriever, "hosts_do_cadastro", hosts)


def _hoje(horas_atras=1):
    return datetime.now(timezone.utc) - timedelta(hours=horas_atras)


@pytest.mark.asyncio
async def test_tool_grava_a_janela_do_dia_no_spec():
    db = _DB()
    job = await _job_noticias(db)
    j = nt.Janela.de_spec(job.spec_json["janela"])
    assert j is not None and j.inicio.hour == 0 and j.fim >= j.inicio


@pytest.mark.asyncio
async def test_cadastro_entrega_so_itens_do_diario_e_sem_busca_aberta(tmp_path, monkeypatch):
    db = _DB()
    job = await _job_noticias(db)
    # janela do dia inteiro: o teste não depende da hora em que roda
    job.spec_json = {**job.spec_json, "janela": nt.Janela(
        datetime.now(timezone.utc) - timedelta(hours=20), datetime.now(timezone.utc), "UTC").para_spec()}
    web = _Web()
    runner, lidas, coletas = _montar(db, tmp_path, web=web, manchetes={"G1 IA": [
        _m("Primeira", "https://g1.globo.com/ia/aaa", _hoje(2)),
        _m("Segunda", "https://g1.globo.com/ia/bbb", _hoje(3)),
        _m("Sem data", "https://g1.globo.com/ia/ccc", None),
        _m("De antes", "https://g1.globo.com/ia/ddd", _hoje(40)),
    ]})
    terminal = await runner(job)

    assert terminal["status"] == "completed"
    assert web.chamadas == []  # escopo cadastro: nenhuma busca aberta
    assert sorted(lidas) == ["https://g1.globo.com/ia/aaa", "https://g1.globo.com/ia/bbb"]
    rel = terminal["extra_metadata"]["entrega"]["relatorio"]
    assert "### 1. Primeira" in rel and "### 2. Segunda" in rel and "Sem data" not in rel and "De antes" not in rel
    assert "(https://g1.globo.com/ia/aaa)" in rel
    task = await db.get_research_task_by_job(job.id)
    assert task.status == "completed" and task.stats_json["redator"] == "neo"
    # 2 de 3 itens: parcial, dito como fato
    assert terminal["extra_metadata"]["pesquisa"]["parcial"] is True
    assert any("Achei 2 notícia" in f for f in terminal["extra_metadata"]["entrega"]["fatos"])
    diario = Diario(str(job.id), tmp_path)
    assert all(f["publicado_em"] for f in diario.fontes())  # data gravada pelo código


@pytest.mark.asyncio
async def test_url_inventada_pelo_redator_nao_entra(tmp_path):
    db = _DB()
    job = await _job_noticias(db)
    job.spec_json = {**job.spec_json, "janela": nt.Janela(
        datetime.now(timezone.utc) - timedelta(hours=20), datetime.now(timezone.utc), "UTC").para_spec()}

    async def inventor(sistema, usuario, max_tokens):
        return json.dumps({"itens": [{"n": 1, "titulo": "Real", "frase": "f", "url": "https://golpe.com/x"},
                                      {"n": 7, "titulo": "Inventada", "frase": "f"}]})

    runner, _, _ = _montar(db, tmp_path, completar=inventor, manchetes={"G1 IA": [
        _m("Real", "https://g1.globo.com/ia/aaa", _hoje(1))]})
    terminal = await runner(job)
    rel = terminal["extra_metadata"]["entrega"]["relatorio"]
    assert "golpe.com" not in rel and "Inventada" not in rel and "g1.globo.com/ia/aaa" in rel


@pytest.mark.asyncio
async def test_redator_fora_do_ar_entrega_so_os_titulos_e_diz(tmp_path):
    db = _DB()
    job = await _job_noticias(db)
    job.spec_json = {**job.spec_json, "janela": nt.Janela(
        datetime.now(timezone.utc) - timedelta(hours=20), datetime.now(timezone.utc), "UTC").para_spec()}

    async def quebrado(sistema, usuario, max_tokens):
        raise RuntimeError("provedor fora")

    runner, _, _ = _montar(db, tmp_path, completar=quebrado, manchetes={"G1 IA": [
        _m("Uma", "https://g1.globo.com/ia/aaa", _hoje(1))]})
    terminal = await runner(job)
    assert terminal["status"] == "completed"
    entrega = terminal["extra_metadata"]["entrega"]
    assert "g1.globo.com/ia/aaa" in entrega["relatorio"]
    assert any("só o título" in f for f in entrega["fatos"])


@pytest.mark.asyncio
async def test_nada_na_janela_diz_que_nao_achou_e_e_parcial(tmp_path):
    db = _DB()
    job = await _job_noticias(db)
    runner, _, _ = _montar(db, tmp_path, manchetes={"G1 IA": []})
    terminal = await runner(job)
    entrega = terminal["extra_metadata"]["entrega"]
    assert terminal["status"] == "completed" and "Não encontrei" in entrega["relatorio"]
    assert terminal["extra_metadata"]["pesquisa"]["parcial"] is True


@pytest.mark.asyncio
async def test_fonte_cadastrada_que_nao_responde_e_dita(tmp_path):
    db = _DB()
    job = await _job_noticias(db)

    async def coletar(fonte, *, desde, limite):
        return [], "ConnectError: caiu"

    runner = rp.build_pesquisa_runner(
        db=db, ajustes_fn=lambda: _aj(), relogio=_Relogio(), diario_fn=lambda pid: Diario(pid, tmp_path),
        fontes_fn=lambda u: _async([{"nome": "G1 IA", "categoria": "ia"}]), coletar_fn=coletar,
        ler_fn=lambda u: _async(None), completar_fn=lambda *a: _async("{}"),
    )
    terminal = await runner(job)
    fatos = terminal["extra_metadata"]["entrega"]["fatos"]
    assert any("não respondeu" in f and "G1 IA" in f for f in fatos)


async def _async(valor):
    return valor


@pytest.mark.asyncio
async def test_fontes_e_web_soma_cadastro_e_busca_com_cadastro_primeiro(tmp_path):
    db = _DB()
    job = await _job_noticias(db, escopo="fontes_e_web")
    job.spec_json = {**job.spec_json, "janela": nt.Janela(
        datetime.now(timezone.utc) - timedelta(hours=20), datetime.now(timezone.utc), "UTC").para_spec()}
    web = _Web([
        {"url": "https://outro.com/n1", "title": "Nova IA da busca", "published_at": _hoje(1).isoformat(), "snippet": ""},
        {"url": "https://outro.com/sem", "title": "Sem data", "snippet": ""},
    ])
    runner, lidas, _ = _montar(db, tmp_path, web=web, manchetes={"G1 IA": [
        _m("Do cadastro", "https://g1.globo.com/ia/aaa", _hoje(5))]})
    await runner(job)
    assert web.chamadas and web.chamadas[0][1]["category"] == "news" and web.chamadas[0][1]["recency"] == "day"
    assert lidas[0] == "https://g1.globo.com/ia/aaa" and "https://outro.com/n1" in lidas
    assert "https://outro.com/sem" not in lidas


@pytest.mark.asyncio
async def test_busca_fora_do_ar_e_dita(tmp_path):
    db = _DB()
    job = await _job_noticias(db, escopo="web")
    runner, _, _ = _montar(db, tmp_path, web=_Web(erro="all_backends_failed"))
    terminal = await runner(job)
    assert any("busca de notícias não respondeu" in f for f in terminal["extra_metadata"]["entrega"]["fatos"])


@pytest.mark.asyncio
async def test_reatar_depois_da_coleta_nao_rele_nem_duplica_o_diario(tmp_path):
    db = _DB()
    job = await _job_noticias(db)
    job.spec_json = {**job.spec_json, "janela": nt.Janela(
        datetime.now(timezone.utc) - timedelta(hours=20), datetime.now(timezone.utc), "UTC").para_spec()}
    runner, lidas, coletas = _montar(db, tmp_path, manchetes={"G1 IA": [
        _m("Primeira", "https://g1.globo.com/ia/aaa", _hoje(2))]})
    await runner(job)
    job.status = "running"
    await runner(job)  # o reload devolveu o job para a fila
    assert coletas == ["G1 IA"] and lidas == ["https://g1.globo.com/ia/aaa"]
    assert len(Diario(str(job.id), tmp_path).fontes()) == 1


@pytest.mark.asyncio
async def test_prazo_vira_timeout(tmp_path):
    import asyncio

    db = _DB()
    job = await _job_noticias(db)
    job.spec_json = {**job.spec_json, "limites": {**job.spec_json["limites"], "prazo_s": 0.05}}

    async def devagar(fonte, *, desde, limite):
        await asyncio.sleep(5)
        return [], None

    runner = rp.build_pesquisa_runner(
        db=db, ajustes_fn=lambda: _aj(), relogio=_Relogio(), diario_fn=lambda pid: Diario(pid, tmp_path),
        fontes_fn=lambda u: _async([{"nome": "G1 IA", "categoria": "ia"}]), coletar_fn=devagar,
    )
    terminal = await runner(job)
    assert terminal["status"] == "timeout"


def test_consulta_da_busca_tira_as_palavras_do_pedido():
    assert nt.consulta_da_busca("notícias de hoje sobre energia solar no Brasil") == "energia solar Brasil"
    assert nt.consulta_da_busca("Quero as últimas notícias de IA") == "IA"
    assert nt.consulta_da_busca("notícias de hoje") == "notícias de hoje"  # sem assunto: o tema inteiro


def test_consulta_da_busca_tira_data_e_publicadas():
    assert nt.consulta_da_busca("notícias de energia solar no Brasil publicadas hoje, 1º de dezembro de 2026") == "energia solar Brasil"
    assert nt.consulta_da_busca("notícias de IA de hoje, 1 de dezembro de 2026") == "IA"


@pytest.mark.asyncio
async def test_busca_junta_a_consulta_cheia_e_o_nucleo_sem_repetir_url(tmp_path):
    j = nt.Janela(datetime.now(timezone.utc) - timedelta(hours=20), datetime.now(timezone.utc), "UTC")

    class W:
        def __init__(self):
            self.qs = []

        async def search(self, q, **kw):
            self.qs.append(q)
            base = [{"url": "https://a.com/1", "title": "Brasil solar", "published_at": _hoje(1).isoformat()}]
            if q == "energia solar":
                base.append({"url": "https://b.com/2", "title": "Solar no Brasil", "published_at": _hoje(2).isoformat()})
            return {"results": base, "backend": "x"}

    w = W()
    achadas, falhou = await nt.candidatas_da_busca(w, "notícias de energia solar no Brasil", janela=j, aj=_aj(), diario=Diario("t", tmp_path))
    assert w.qs == ["energia solar Brasil", "energia solar"] and not falhou
    assert sorted(c.url for c in achadas) == ["https://a.com/1", "https://b.com/2"]
