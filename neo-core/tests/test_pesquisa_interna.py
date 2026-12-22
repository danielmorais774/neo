"""F2 da pesquisa web: diário, retriever, proxy de LLM e as rotas internas.

docs/pesquisa-web-implementacao-plan.md §2.2–§2.4. Tudo com fakes: sem rede,
sem banco, sem LLM.
"""

import asyncio
import json
import uuid
from types import SimpleNamespace

import pytest

from core.pesquisa import preferencia, proxy_llm, retriever
from core.pesquisa.diario import Diario


def _aj(**kw):
    base = dict(
        internos=True, fontes_max=8, leitura_max_chars=12000, resultados_por_subconsulta=3,
        tokens_max_por_pesquisa=200000, retentativa_max_tokens=8000, retentativa_min_tokens=4000,
        oficiais_consulta_extra="official documentation", oficiais_nomes_max=4, oficiais_sites_max=3,
        oficiais_termo_padrao="features",
        leitura_min_palavras=20,
    )
    base.update(kw)
    return SimpleNamespace(**base)


# ── diário ──────────────────────────────────────────────────────────────────
def test_diario_sobrevive_a_outra_instancia(tmp_path):
    """Arquivo, não memória: o --reload do neo-core não zera os tetos."""
    d = Diario("job-1", raiz=tmp_path)
    d.registrar_fonte({"url": "https://www.a.com/x/", "url_busca": "https://a.com/x?utm_source=b"})
    d.registrar_llm({"entrada": 100, "saida": 50})
    outra = Diario("job-1", raiz=tmp_path)
    assert outra.urls_entregues() == {"https://a.com/x"}
    assert outra.fontes_entregues() == 1
    assert outra.tokens_usados() == 150


# ── retriever ───────────────────────────────────────────────────────────────
class _Executor:
    def __init__(self, resultados, erro=None):
        self.resultados = resultados
        self.erro = erro
        self.chamadas = []

    async def search(self, query, *, recency, category, n):
        self.chamadas.append({"query": query, "recency": recency, "category": category, "n": n})
        if self.erro:
            return {"error": "all_backends_failed", "message": self.erro}
        return {"results": self.resultados[:n], "backend": "searxng"}


def _leitura(url, texto="texto da fonte " * 20, status="completo", final=None):
    pagina = SimpleNamespace(url=final or url, title=f"Título {url}", text=texto)
    return SimpleNamespace(via="direto", veredito=SimpleNamespace(status=status, motivo=""), pagina=pagina)


def _ler(falham=()):
    async def ler(url):
        if url in falham:
            return SimpleNamespace(via="direto", veredito=SimpleNamespace(status="falhou", motivo="403"), pagina=None)
        return _leitura(url)
    return ler


def _r(url):
    return {"url": url, "title": url, "snippet": "", "published_at": "2026-11-30T12:00:00+00:00", "source": "x"}


@pytest.mark.asyncio
async def test_retriever_entrega_texto_pronto_e_registra_no_diario(tmp_path):
    d = Diario("j", raiz=tmp_path)
    ex = _Executor([_r("https://blog.exemplo.com/a"), _r("https://kafka.apache.org/doc"), _r("https://b.com/c")])
    out = await retriever.buscar(consulta="kafka retenção", executor=ex, diario=d, aj=_aj(), ler=_ler())
    urls = [x["url"] for x in out["resultados"]]
    assert len(urls) == 3 and all(x["raw_content"] for x in out["resultados"])
    assert ex.chamadas[0]["category"] == "general" and ex.chamadas[0]["recency"] == "any"
    fontes = d.fontes()
    assert {f["url"] for f in fontes} == set(urls)
    assert all(f["sha256"] and f["chars"] > 0 and f["consulta"] == "kafka retenção" for f in fontes)


@pytest.mark.asyncio
async def test_retriever_mantem_a_relevancia_da_busca_acima_do_tier(tmp_path):
    """Aceite da F2 (01/12): ordenar por tier trouxe a Wikipédia de Franz Kafka
    para "Kafka vs RabbitMQ". A ordem da busca manda; o tier só vai ao diário."""
    d = Diario("j", raiz=tmp_path)
    ex = _Executor([
        _r("https://kafka.apache.org/documentation/"),
        _r("https://www.rabbitmq.com/docs"),
        _r("https://aws.amazon.com/compare/rabbitmq-vs-kafka/"),
        _r("https://fr.wikipedia.org/wiki/Franz_Kafka"),
        _r("https://www.usp.br/qualquer-coisa"),
    ])
    out = await retriever.buscar(consulta="Kafka vs RabbitMQ", executor=ex, diario=d, aj=_aj(), ler=_ler())
    assert [x["url"] for x in out["resultados"]] == [
        "https://kafka.apache.org/documentation/",
        "https://www.rabbitmq.com/docs",
        "https://aws.amazon.com/compare/rabbitmq-vs-kafka/",
    ]
    assert [f["posicao_na_busca"] for f in d.fontes()] == [1, 2, 3]
    assert all("tier" in f for f in d.fontes())


@pytest.mark.asyncio
async def test_retriever_respeita_o_teto_de_fontes_e_nao_repete(tmp_path):
    d = Diario("j", raiz=tmp_path)
    ex = _Executor([_r(f"https://s{i}.com/p") for i in range(6)])
    primeira = await retriever.buscar(consulta="q1", executor=ex, diario=d, aj=_aj(fontes_max=4), ler=_ler())
    segunda = await retriever.buscar(consulta="q2", executor=ex, diario=d, aj=_aj(fontes_max=4), ler=_ler())
    terceira = await retriever.buscar(consulta="q3", executor=ex, diario=d, aj=_aj(fontes_max=4), ler=_ler())
    assert len(primeira["resultados"]) == 3
    # Só sobra 1 vaga, e as já entregues não voltam.
    assert len(segunda["resultados"]) == 1
    assert {x["url"] for x in segunda["resultados"]}.isdisjoint({x["url"] for x in primeira["resultados"]})
    assert terceira["resultados"] == [] and "teto" in terceira["nota"]
    assert d.fontes_entregues() == 4


@pytest.mark.asyncio
async def test_retriever_subconsultas_em_paralelo_nao_furam_o_teto_nem_repetem(tmp_path):
    """1ª pesquisa da F3 (01/12): o SDK dispara as subconsultas em paralelo e o
    retriever entregou 12 fontes com teto 8."""
    import asyncio

    d = Diario("j-paralelo", raiz=tmp_path)
    ex = _Executor([_r(f"https://s{i}.com/p") for i in range(10)])

    async def ler_devagar(url):
        await asyncio.sleep(0.01)
        return _leitura(url)

    saidas = await asyncio.gather(*(
        retriever.buscar(consulta=f"q{i}", executor=ex, diario=d, aj=_aj(fontes_max=4), ler=ler_devagar)
        for i in range(3)
    ))
    entregues = [x["url"] for s in saidas for x in s["resultados"]]
    assert len(entregues) == 4
    assert len(set(entregues)) == 4
    assert d.fontes_entregues() == 4
    assert retriever._COORDENACOES == {}  # nada reservado sobrando


@pytest.mark.asyncio
async def test_retriever_subconsulta_que_termina_nao_esquece_a_que_ainda_busca(tmp_path):
    """Régua da F3: A terminava e liberava a coordenação com B ainda buscando; C
    criava outra e não via a reserva de B (11 fontes com teto 8)."""
    import asyncio

    d = Diario("j-corrida", raiz=tmp_path)

    class _ExecutorComAtraso:
        def __init__(self):
            self.urls = [f"https://s{i}.com/p" for i in range(12)]

        async def search(self, query, *, recency, category, n):
            await asyncio.sleep({"A": 0.0, "B": 0.2, "C": 0.0}[query])
            return {"results": [_r(u) for u in self.urls][:n], "backend": "searxng"}

    async def ler(url):
        await asyncio.sleep(0.01)
        return _leitura(url)

    ex = _ExecutorComAtraso()
    aj = _aj(fontes_max=4)

    async def c_depois():
        await asyncio.sleep(0.08)  # A já terminou; B ainda está buscando
        return await retriever.buscar(consulta="C", executor=ex, diario=d, aj=aj, ler=ler)

    saidas = await asyncio.gather(
        retriever.buscar(consulta="A", executor=ex, diario=d, aj=aj, ler=ler),
        retriever.buscar(consulta="B", executor=ex, diario=d, aj=aj, ler=ler),
        c_depois(),
    )
    entregues = [x["url"] for s in saidas for x in s["resultados"]]
    assert len(entregues) == len(set(entregues)) <= 4
    assert d.fontes_entregues() <= 4
    assert retriever._COORDENACOES == {}


@pytest.mark.asyncio
async def test_retriever_consulta_repetida_nao_gasta_vaga(tmp_path):
    """O SDK busca a pergunta original duas vezes (planejamento + subconsulta)."""
    d = Diario("j-rep", raiz=tmp_path)
    ex = _Executor([_r(f"https://s{i}.com/kafka") for i in range(8)])
    primeira = await retriever.buscar(consulta="Kafka ou RabbitMQ?", executor=ex, diario=d, aj=_aj(), ler=_ler())
    repetida = await retriever.buscar(consulta="kafka  ou rabbitmq?", executor=ex, diario=d, aj=_aj(), ler=_ler())
    assert len(primeira["resultados"]) == 3
    assert repetida == {"resultados": [], "nota": "consulta repetida nesta pesquisa"}
    assert d.fontes_entregues() == 3 and len(ex.chamadas) == 1


@pytest.mark.asyncio
async def test_retriever_nao_tenta_de_novo_o_que_ja_falhou(tmp_path):
    d = Diario("j-falha", raiz=tmp_path)
    ex = _Executor([_r("https://www.reddit.com/r/x"), _r("https://a.com/1"), _r("https://b.com/2"), _r("https://c.com/3")])
    lidas: list[str] = []

    async def ler(url):
        lidas.append(url)
        if "reddit" in url:
            return SimpleNamespace(via="direto", veredito=SimpleNamespace(status="falhou", motivo="403"), pagina=None)
        return _leitura(url)

    await retriever.buscar(consulta="q1", executor=ex, diario=d, aj=_aj(), ler=ler, max_resultados=1)
    await retriever.buscar(consulta="q2", executor=ex, diario=d, aj=_aj(), ler=ler, max_resultados=1)
    assert lidas.count("https://www.reddit.com/r/x") == 1
    assert d.urls_que_falharam() == {"https://reddit.com/r/x"}


@pytest.mark.asyncio
async def test_retriever_modo_cadastro_nao_entrega_host_de_fora(tmp_path):
    d = Diario("j", raiz=tmp_path)
    ex = _Executor([_r("https://g1.globo.com/x"), _r("https://blog.qualquer.com/y"), _r("https://www.cnnbrasil.com.br/z")])
    out = await retriever.buscar(
        consulta="ia", executor=ex, diario=d, aj=_aj(), ler=_ler(), modo="cadastro",
        recorte="noticias", cadastro_hosts=["globo.com", "cnnbrasil.com.br"],
    )
    hosts = {retriever.host(x["url"]) for x in out["resultados"]}
    assert hosts == {"g1.globo.com", "cnnbrasil.com.br"}
    assert ex.chamadas[0]["category"] == "news" and ex.chamadas[0]["recency"] == "day"


@pytest.mark.asyncio
async def test_retriever_pula_o_que_nao_abriu_e_busca_que_falhou_vira_nota(tmp_path):
    d = Diario("j", raiz=tmp_path)
    ex = _Executor([_r("https://a.com/1"), _r("https://b.com/2"), _r("https://c.com/3"), _r("https://d.com/4")])
    out = await retriever.buscar(
        consulta="q", executor=ex, diario=d, aj=_aj(), ler=_ler(falham={"https://a.com/1"}), max_resultados=2
    )
    assert [x["url"] for x in out["resultados"]] == ["https://b.com/2", "https://c.com/3"]
    assert "não abriu https://a.com/1" in (d.dir / "trace.md").read_text()

    falhou = await retriever.buscar(consulta="outra consulta", executor=_Executor([], erro="nenhum backend"), diario=d, aj=_aj(), ler=_ler())
    assert falhou == {"resultados": [], "nota": "nenhum backend"}


@pytest.mark.asyncio
async def test_retriever_duas_urls_da_busca_que_levam_a_mesma_pagina_entram_uma_vez(tmp_path):
    """Aceite da F2 (01/12): a mesma página da AWS saiu duas vezes e o diário passou do teto."""
    d = Diario("j", raiz=tmp_path)

    async def ler(url):
        return _leitura(url, final="https://aws.amazon.com/pt/compare/kafka-vs-rabbitmq/")

    ex = _Executor([_r("https://aws.amazon.com/compare/kafka-vs-rabbitmq/"), _r("https://aws.amazon.com/pt/compare/kafka-vs-rabbitmq/?nc=1")])
    out = await retriever.buscar(consulta="q", executor=ex, diario=d, aj=_aj(), ler=ler)
    assert [x["url"] for x in out["resultados"]] == ["https://aws.amazon.com/pt/compare/kafka-vs-rabbitmq/"]
    assert len(d.fontes()) == 1


@pytest.mark.asyncio
async def test_retriever_url_final_do_redirect_conta_como_entregue(tmp_path):
    d = Diario("j", raiz=tmp_path)

    async def ler(url):
        return _leitura(url, final="https://destino.com/artigo")

    await retriever.buscar(consulta="q", executor=_Executor([_r("https://encurtador.com/abc")]), diario=d, aj=_aj(), ler=ler)
    assert d.urls_entregues() == {"https://encurtador.com/abc", "https://destino.com/artigo"}


# ── proxy de LLM ────────────────────────────────────────────────────────────
class _Resp:
    def __init__(self, conteudo, fim="stop", uso=(10, 5)):
        self._conteudo, self._fim = conteudo, fim
        self._response = SimpleNamespace(usage=SimpleNamespace(prompt_tokens=uso[0], completion_tokens=uso[1])) if uso else None

    def get_content(self):
        return self._conteudo

    def finish_reason(self):
        return self._fim


class _Provider:
    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.chamadas = []

    async def complete(self, **kw):
        self.chamadas.append(kw)
        return self.respostas.pop(0)


class _Router:
    def __init__(self, provider):
        self.provider = provider

    def get_provider_for_model(self, modelo):
        return self.provider


@pytest.fixture
def modelos(monkeypatch):
    async def fake_get_model_config(db, role, *, fallback_provider=None, fallback_model=None):
        return {"provider": "openrouter", "model": f"modelo-de-{role}"}

    import modules.model_config as mc

    monkeypatch.setattr(mc, "get_model_config", fake_get_model_config)


@pytest.mark.asyncio
async def test_proxy_resolve_apelido_pelo_papel_e_conta_tokens(tmp_path, modelos):
    d = Diario("j", raiz=tmp_path)
    prov = _Provider([_Resp("resposta")])
    out = await proxy_llm.completar(
        corpo={"model": "neo-redator", "messages": [{"role": "system", "content": "s"}, {"role": "user", "content": [{"type": "text", "text": "oi"}]}]},
        router=_Router(prov), db=None, diario=d, aj=_aj(),
    )
    assert prov.chamadas[0]["model"] == "modelo-de-pesquisa_redator"  # o papel da própria pesquisa
    assert out["choices"][0]["message"]["content"] == "resposta"
    assert out["usage"] == {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    assert out["model"] == "neo-redator"
    assert d.tokens_usados() == 15


@pytest.mark.asyncio
async def test_proxy_recusa_apelido_desconhecido_e_tools(tmp_path, modelos):
    d = Diario("j", raiz=tmp_path)
    with pytest.raises(proxy_llm.ErroDoProxy) as e:
        await proxy_llm.completar(corpo={"model": "gpt-4o", "messages": [{"role": "user", "content": "x"}]},
                                  router=_Router(_Provider([])), db=None, diario=d, aj=_aj())
    assert e.value.status == 400
    with pytest.raises(proxy_llm.ErroDoProxy) as e:
        await proxy_llm.completar(corpo={"model": "neo-rapido", "tools": [{}], "messages": [{"role": "user", "content": "x"}]},
                                  router=_Router(_Provider([])), db=None, diario=d, aj=_aj())
    assert e.value.status == 400


@pytest.mark.asyncio
async def test_proxy_resposta_vazia_retenta_com_o_dobro_e_soma_o_uso(tmp_path, modelos):
    d = Diario("j", raiz=tmp_path)
    prov = _Provider([_Resp("", fim="length", uso=(100, 2000)), _Resp("agora sim", uso=(100, 300))])
    out = await proxy_llm.completar(
        corpo={"model": "neo-rapido", "max_tokens": 2000, "messages": [{"role": "user", "content": "x"}]},
        router=_Router(prov), db=None, diario=d, aj=_aj(),
    )
    assert [c["max_tokens"] for c in prov.chamadas] == [2000, 4000]
    assert out["choices"][0]["message"]["content"] == "agora sim"
    assert out["usage"]["total_tokens"] == 2500
    [chamada] = d.chamadas_llm()
    assert chamada["retentou_vazio"] is True


@pytest.mark.asyncio
async def test_proxy_pedido_curto_retenta_com_o_piso_e_vazio_de_novo_e_erro(tmp_path, modelos):
    """Aceite da F2 (01/12): 200 tokens voltou vazio duas vezes (200 → 400)."""
    d = Diario("j", raiz=tmp_path)
    prov = _Provider([_Resp("", fim="length", uso=(50, 200)), _Resp("", fim="length", uso=(50, 4000))])
    with pytest.raises(proxy_llm.ErroDoProxy) as e:
        await proxy_llm.completar(
            corpo={"model": "neo-rapido", "max_tokens": 200, "messages": [{"role": "user", "content": "x"}]},
            router=_Router(prov), db=None, diario=d, aj=_aj(retentativa_min_tokens=4000),
        )
    assert [c["max_tokens"] for c in prov.chamadas] == [200, 4000]
    assert e.value.status == 502 and "sem texto" in e.value.mensagem
    # O gasto foi real e entra no teto da pesquisa mesmo sem resposta.
    assert d.tokens_usados() == 4300
    assert d.chamadas_llm()[0]["vazio"] is True


@pytest.mark.asyncio
async def test_proxy_teto_de_tokens_da_pesquisa_e_429(tmp_path, modelos):
    d = Diario("j", raiz=tmp_path)
    d.registrar_llm({"entrada": 900, "saida": 200})
    prov = _Provider([_Resp("nunca")])
    with pytest.raises(proxy_llm.ErroDoProxy) as e:
        await proxy_llm.completar(corpo={"model": "neo-rapido", "messages": [{"role": "user", "content": "x"}]},
                                  router=_Router(prov), db=None, diario=d, aj=_aj(tokens_max_por_pesquisa=1000))
    assert e.value.status == 429
    assert prov.chamadas == []


@pytest.mark.asyncio
async def test_proxy_erro_do_provedor_vira_502_sem_derrubar(tmp_path, modelos):
    class _Quebrado:
        async def complete(self, **kw):
            raise RuntimeError("403 Key limit exceeded")

    with pytest.raises(proxy_llm.ErroDoProxy) as e:
        await proxy_llm.completar(corpo={"model": "neo-rapido", "messages": [{"role": "user", "content": "x"}]},
                                  router=_Router(_Quebrado()), db=None, diario=Diario("j", raiz=tmp_path), aj=_aj())
    assert e.value.status == 502 and "Key limit" in e.value.mensagem


# ── rotas: autenticação ─────────────────────────────────────────────────────
@pytest.fixture
def cliente(monkeypatch, tmp_path, modelos):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.routes import pesquisa_interna as rota
    from core.pesquisa import diario as diario_mod

    jobs = {
        "ativo": SimpleNamespace(id=uuid.uuid4(), kind="research", status="running", user_id=uuid.uuid4()),
        "fim": SimpleNamespace(id=uuid.uuid4(), kind="research", status="completed", user_id=uuid.uuid4()),
        "outro": SimpleNamespace(id=uuid.uuid4(), kind="noticias", status="running", user_id=uuid.uuid4()),
    }

    class _Db:
        async def get_agent_job(self, job_id):
            return next((j for j in jobs.values() if j.id == job_id), None)

    monkeypatch.setattr(rota, "_segredo", lambda: "segredo")
    monkeypatch.setattr(rota, "_aj", lambda: _aj())
    monkeypatch.setattr(diario_mod, "RAIZ_PADRAO", tmp_path)
    rota.configurar(db=_Db(), llm_router=_Router(_Provider([_Resp("ok")])), web_search=_Executor([_r("https://a.com/1")]))
    app = FastAPI()
    app.include_router(rota.router)
    return TestClient(app), jobs, rota


def _auth(segredo, job):
    return {"Authorization": f"Bearer {segredo}.{job.id}"}


def test_rota_sem_credencial_ou_com_segredo_errado_e_401(cliente):
    c, jobs, _ = cliente
    assert c.get("/internal/llm/v1/models").status_code == 401
    assert c.get("/internal/llm/v1/models", headers=_auth("errado", jobs["ativo"])).status_code == 401
    assert c.get("/internal/llm/v1/models", headers={"Authorization": "Bearer segredo.nao-e-uuid"}).status_code == 401


def test_rota_job_desconhecido_de_outro_tipo_ou_terminado(cliente):
    c, jobs, _ = cliente
    desconhecido = SimpleNamespace(id=uuid.uuid4())
    assert c.get("/internal/llm/v1/models", headers=_auth("segredo", desconhecido)).status_code == 404
    assert c.get("/internal/llm/v1/models", headers=_auth("segredo", jobs["outro"])).status_code == 404
    assert c.get("/internal/llm/v1/models", headers=_auth("segredo", jobs["fim"])).status_code == 409


def test_rota_desligada_ou_sem_segredo(cliente, monkeypatch):
    c, jobs, rota = cliente
    monkeypatch.setattr(rota, "_segredo", lambda: "")
    assert c.get("/internal/llm/v1/models", headers=_auth("", jobs["ativo"])).status_code == 503
    monkeypatch.setattr(rota, "_aj", lambda: _aj(internos=False))
    assert c.get("/internal/llm/v1/models", headers=_auth("segredo", jobs["ativo"])).status_code == 404


def test_rota_chat_completions_com_e_sem_stream(cliente):
    c, jobs, rota = cliente
    corpo = {"model": "neo-rapido", "messages": [{"role": "user", "content": "x"}]}
    r = c.post("/internal/llm/v1/chat/completions", json=corpo, headers=_auth("segredo", jobs["ativo"]))
    assert r.status_code == 200 and r.json()["choices"][0]["message"]["content"] == "ok"

    rota.configurar(db=rota._deps["db"], llm_router=_Router(_Provider([_Resp("em stream")])), web_search=rota._deps["web_search"])
    r = c.post("/internal/llm/v1/chat/completions", json={**corpo, "stream": True}, headers=_auth("segredo", jobs["ativo"]))
    linhas = [l[6:] for l in r.text.splitlines() if l.startswith("data: ")]
    assert linhas[-1] == "[DONE]"
    assert json.loads(linhas[0])["choices"][0]["delta"]["content"] == "em stream"
    assert json.loads(linhas[1])["choices"][0]["finish_reason"] == "stop"


def test_rota_erro_do_proxy_sai_no_formato_da_openai(cliente):
    c, jobs, _ = cliente
    r = c.post("/internal/llm/v1/chat/completions", json={"model": "gpt-4o", "messages": [{"role": "user", "content": "x"}]},
               headers=_auth("segredo", jobs["ativo"]))
    assert r.status_code == 400 and r.json()["error"]["code"] == 400


# ── exigência de fonte (fai_20261201_va28) ─────────────────────────────────
class _ExecutorDaWeb(_Executor):
    """Uma "web" pequena: descoberta por "<nome> official documentation", `site:` filtra
    pelo host, a categoria science tem o seu índice e o resto é a busca comum."""

    def __init__(self, web, comum, descoberta, ciencia=()):
        super().__init__([])
        self.web, self.comum, self.descoberta, self.ciencia = web, comum, descoberta, list(ciencia)

    async def search(self, query, *, recency, category, n):
        self.chamadas.append({"query": query, "recency": recency, "category": category, "n": n})
        if category == "science":
            res = self.ciencia
        elif query.startswith("site:"):
            alvo = query.split()[0][5:]
            res = [u for u in self.web if u["url"].split("/")[2].removeprefix("www.").endswith(alvo)]
        elif query.endswith("official documentation"):
            res = self.descoberta.get(query.split()[0], [])
        else:
            res = self.comum
        return {"results": res[:n], "backend": "ddgs"}


def _rt(url, titulo):
    return {**_r(url), "title": titulo}


_WEB = [
    _rt("https://kafka.apache.org/41/configuration/topic-configs/", "Topic configs: retention.ms"),
    _rt("https://kafka.apache.org/43/configuration/topic-configs/", "Topic configs: retention.ms"),  # outra versão
    _rt("https://kafka.apache.org/documentation/", "Kafka documentation: log retention"),
    _rt("https://www.rabbitmq.com/docs/compare/kafka", "RabbitMQ vs Kafka: retention and replay"),
    _rt("https://www.rabbitmq.com/docs/streams", "Streams: retention policies"),
]
_DESCOBERTA = {
    "apache": [_r("https://httpd.apache.org/docs/")],  # rótulo "httpd": não é do Kafka
    "kafka": [_r("https://kafka.apache.org/"), _r("https://docs.confluent.io/kafka/")],
    "rabbitmq": [_r("https://www.rabbitmq.com/docs")],
}
_BLOGS = [_r(f"https://blog{i}.com/kafka-vs-rabbitmq") for i in range(6)]


@pytest.mark.asyncio
async def test_retriever_oficiais_descobre_os_sites_e_busca_dentro_deles(tmp_path):
    ex = _ExecutorDaWeb(_WEB, _BLOGS, _DESCOBERTA)
    d = Diario("j-of", raiz=tmp_path)
    out = await retriever.buscar(consulta="Kafka vs RabbitMQ retenção", executor=ex, diario=d, aj=_aj(),
                                 ler=_ler(), max_resultados=4, fontes="oficiais",
                                 nomes=("apache", "kafka", "rabbitmq"))
    assert d.oficiais() == {"apache": None, "kafka": "kafka.apache.org", "rabbitmq": "rabbitmq.com"}
    # Palavras-chave curtas, não a frase: "retenção" vira "retention".
    assert any(c["query"] == "site:kafka.apache.org kafka retention" for c in ex.chamadas)
    urls = [r["url"] for r in out["resultados"]]
    # Intercaladas: uma do Kafka, uma do RabbitMQ; a versão /43/ da mesma página fica de fora.
    assert urls[:2] == ["https://kafka.apache.org/41/configuration/topic-configs/",
                        "https://www.rabbitmq.com/docs/compare/kafka"]
    assert "https://kafka.apache.org/43/configuration/topic-configs/" not in urls
    assert all(f["preferida"] for f in d.fontes())


@pytest.mark.asyncio
async def test_retriever_descobre_os_sites_oficiais_uma_vez_so(tmp_path):
    ex = _ExecutorDaWeb(_WEB, _BLOGS, _DESCOBERTA)
    d = Diario("j-uma", raiz=tmp_path)
    await asyncio.gather(*(
        retriever.buscar(consulta=f"q{i}", executor=ex, diario=d, aj=_aj(fontes_max=20), ler=_ler(),
                         max_resultados=2, fontes="oficiais", nomes=("kafka", "rabbitmq"))
        for i in range(3)
    ))
    descobertas = [c for c in ex.chamadas if c["query"].endswith("official documentation")]
    assert len(descobertas) == 2  # kafka e rabbitmq, não 2 × 3 subconsultas


@pytest.mark.asyncio
async def test_retriever_oficiais_sem_site_achado_cai_na_busca_comum(tmp_path):
    ex = _ExecutorDaWeb(_WEB, _BLOGS, {})
    d = Diario("j-sem", raiz=tmp_path)
    out = await retriever.buscar(consulta="q", executor=ex, diario=d, aj=_aj(), ler=_ler(),
                                 max_resultados=2, fontes="oficiais", nomes=("kafka",))
    assert len(out["resultados"]) == 2 and not any(f["preferida"] for f in d.fontes())


@pytest.mark.asyncio
async def test_retriever_fontes_academicas_usa_a_categoria_cientifica(tmp_path):
    ex = _ExecutorDaWeb([], [_r("https://blog.com/a")], {}, ciencia=[_r("https://arxiv.org/abs/1234.5678")])
    d = Diario("j-ac", raiz=tmp_path)
    out = await retriever.buscar(consulta="efeito X", executor=ex, diario=d, aj=_aj(), ler=_ler(),
                                 max_resultados=1, fontes="academicas")
    assert out["resultados"][0]["url"] == "https://arxiv.org/abs/1234.5678"
    assert {c["category"] for c in ex.chamadas} == {"general", "science"}


@pytest.mark.asyncio
async def test_retriever_sem_exigencia_faz_uma_busca_so(tmp_path):
    ex = _Executor([_r("https://a.com/x")])
    await retriever.buscar(consulta="q", executor=ex, diario=Diario("j-q", raiz=tmp_path), aj=_aj(), ler=_ler())
    assert len(ex.chamadas) == 1


# ── leitura: o trecho relevante, não o começo (E2E d678d01f) ──────────────
_MENU = "\n".join(["Get Started", "Introduction", "Quickstart", "Docs", "Design", "Community"] * 20)


@pytest.mark.asyncio
async def test_retriever_recusa_pagina_so_de_navegacao(tmp_path):
    async def ler(url):
        texto = _MENU if "indice" in url else "Texto corrido de verdade sobre o assunto pesquisado aqui. " * 10
        return _leitura(url, texto=texto)

    ex = _Executor([_r("https://kafka.apache.org/indice/"), _r("https://kafka.apache.org/design/")])
    d = Diario("j-nav", raiz=tmp_path)
    out = await retriever.buscar(consulta="kafka design", executor=ex, diario=d, aj=_aj(), ler=ler)
    assert [r["url"] for r in out["resultados"]] == ["https://kafka.apache.org/design/"]
    assert any("indice" in u for u in d.urls_que_falharam())


@pytest.mark.asyncio
async def test_retriever_entrega_o_trecho_relevante_da_pagina_longa(tmp_path):
    longa = _MENU + "\n" + "\n".join(
        [f"Parágrafo {i} sobre a história do projeto e da comunidade ao longo dos anos." for i in range(300)]
        + ["## Retenção", "O Kafka guarda as mensagens em disco e o consumidor faz replay a partir de qualquer offset."]
    )

    async def ler(url):
        return _leitura(url, texto=longa)

    d = Diario("j-rel", raiz=tmp_path)
    out = await retriever.buscar(consulta="replay offset retenção kafka", executor=_Executor([_r("https://a.org/x")]),
                                 diario=d, aj=_aj(leitura_max_chars=2000), ler=ler)
    texto = out["resultados"][0]["raw_content"]
    assert len(texto) <= 2000
    assert "replay a partir de qualquer offset" in texto and "## Retenção" in texto
    assert "Quickstart" not in texto  # o menu não ocupa o espaço



@pytest.mark.asyncio
async def test_retriever_oficial_sem_relacao_nao_passa_na_frente(tmp_path):
    """E2E 8df0a18b: CVE, ftp e e-mails de 2005 do postgresql.org na frente da documentação."""
    web = [
        _rt("https://www.postgresql.org/support/security/CVE-2026-14669/", "CVE-2026-14669"),
        _rt("https://www.postgresql.org/ftp/source/v17.5/", "File Browser"),
        _rt("https://www.postgresql.org/docs/current/logical-replication.html", "Logical Replication"),
    ]
    comum = [_rt("https://blog.com/pg-replicacao", "Replicação no PostgreSQL na prática")]
    ex = _ExecutorDaWeb(web, comum, {"postgresql": [_r("https://www.postgresql.org/docs/")]})
    d = Diario("j-rel-of", raiz=tmp_path)
    out = await retriever.buscar(consulta="replicação no PostgreSQL", executor=ex, diario=d, aj=_aj(), ler=_ler(),
                                 max_resultados=2, fontes="oficiais", nomes=("postgresql",))
    urls = [r["url"] for r in out["resultados"]]
    assert urls[0] == "https://www.postgresql.org/docs/current/logical-replication.html"
    marcadas = {f["url"]: f["preferida"] for f in d.fontes()}
    assert marcadas[urls[0]] is True and not any(v for u, v in marcadas.items() if "CVE" in u)


@pytest.mark.asyncio
async def test_descoberta_tenta_outras_consultas_e_usa_o_dominio_do_projeto(tmp_path):
    class _Ex(_ExecutorDaWeb):
        async def search(self, query, *, recency, category, n):
            if query == "couchbase docs":
                self.chamadas.append({"query": query, "recency": recency, "category": category, "n": n})
                return {"results": [_r("https://docs.couchbase.com/home/")], "backend": "ddgs"}
            return await super().search(query, recency=recency, category=category, n=n)

    ex = _Ex([], _BLOGS, {"couchbase": [_r("https://hub.docker.com/_/couchbase")]})
    d = Diario("j-cb", raiz=tmp_path)
    await retriever.buscar(consulta="q", executor=ex, diario=d, aj=_aj(), ler=_ler(), max_resultados=1,
                           fontes="oficiais", nomes=("couchbase",))
    assert d.oficiais() == {"couchbase": "couchbase.com"}  # docs. e www. no mesmo site:


@pytest.mark.asyncio
async def test_busca_fora_do_ar_nao_grava_nao_achei(tmp_path):
    class _Caiu(_Executor):
        async def search(self, query, *, recency, category, n):
            if "official" in query or query.endswith("docs") or query == "kafka":
                return {"error": "all_backends_failed", "message": "fora"}
            return {"results": _BLOGS[:n], "backend": "ddgs"}

    d = Diario("j-caiu", raiz=tmp_path)
    await retriever.buscar(consulta="q", executor=_Caiu([]), diario=d, aj=_aj(), ler=_ler(), max_resultados=1,
                           fontes="oficiais", nomes=("kafka",))
    assert d.oficiais() == {}  # a próxima subconsulta tenta de novo


# ── assunto, fila e nova tentativa (E2E a6fbe5df, régua da F5) ──────────────
from core.pesquisa.preferencia import ancoras_do_tema, sobre_o_tema  # noqa: E402


def test_ancoras_sao_os_nomes_fortes_do_tema():
    assert ancoras_do_tema("Redis versus Memcached: diferenças, recursos e casos de uso") == ("redis", "memcached")
    assert ancoras_do_tema("Quero um resumo da Primeira Revolução Industrial.") == ("primeira", "revolucao", "industrial")
    ia = ancoras_do_tema("Notícias do dia sobre AI.")
    assert {"ia", "ai", "inteligencia artificial", "chatgpt"} <= set(ia)
    assert "inteligencia artificial" in ancoras_do_tema("notícias de inteligência artificial de hoje")
    # Sem nome forte, sem filtro: "vetoriais" não casaria com "vector databases".
    assert ancoras_do_tema("comparação de bancos de dados vetoriais") == ()


@pytest.mark.parametrize("resultado,sobre", [
    ({"title": "ScamAdviser | Check Any Website for Scams & Fraud", "url": "https://www.scamadviser.com/"}, False),
    ({"title": "Stigstream - Watch Free Movies Online", "url": "https://stigstream.sbs/"}, False),
    ({"title": "Use Cases", "url": "https://docs.memcached.org/userguide/usecases/"}, True),  # pelo host
    ({"title": "Caching", "snippet": "Redis e Memcached guardam em memória", "url": "https://a.dev/x"}, True),
])
def test_sobre_o_tema_olha_titulo_trecho_e_endereco(resultado, sobre):
    assert sobre_o_tema(resultado, ("redis", "memcached")) is sobre


def test_sobre_o_tema_aceita_a_raiz_em_outra_lingua():
    anc = ancoras_do_tema("Quero um resumo da Primeira Revolução Industrial.")
    assert sobre_o_tema({"title": "Industrial Revolution | Britannica", "url": "https://www.britannica.com/x"}, anc)
    assert not sobre_o_tema({"title": "'indonesia' Search - XNXX", "url": "https://www.xnxx.com/search/indonesia/1"}, anc)


def test_raiz_sozinha_nao_basta_com_varias_ancoras():
    anc = ancoras_do_tema("Quero um resumo da Primeira Revolução Industrial.")
    # "pet industry" ~ "industrial" pela raiz, e só: era a página de vagas da Chewy.
    assert not sobre_o_tema({"title": "Jobs | Chewy", "snippet": "transforming the pet industry",
                             "url": "https://careers.chewy.com/jobs"}, anc)
    # Duas raízes (industrial revolution) passam, e um tema de uma âncora só aceita uma.
    assert sobre_o_tema({"title": "The Industrie Revolutions", "url": "https://a.org/x"}, anc)
    assert sobre_o_tema({"title": "Redisson docs", "url": "https://a.org/x"}, ("redisson",))


def _rs(url, titulo, trecho=""):
    return {"url": url, "title": titulo, "snippet": trecho}


_LIXO = [_rs(f"https://lixo{i}.example.com/", f"Site qualquer {i}") for i in range(4)]
_BONS = [_rs(f"https://blog{i}.example.com/redis", f"Redis vs Memcached {i}") for i in range(4)]


@pytest.mark.asyncio
async def test_retriever_nem_le_o_que_esta_fora_do_tema_quando_o_tema_enche_a_cota(tmp_path):
    lidas = []

    async def ler(url):
        lidas.append(url)
        return _leitura(url)

    d = Diario("j", raiz=tmp_path)
    ex = _Executor(_LIXO + _BONS)
    out = await retriever.buscar(consulta="diferenças entre Redis e Memcached", executor=ex, diario=d,
                                 aj=_aj(), ler=ler, tema="Redis versus Memcached")
    assert all("lixo" not in u for u in lidas)
    assert [x["url"] for x in out["resultados"]] == [r["url"] for r in _BONS[:3]]
    assert all(f["sobre_o_tema"] for f in d.fontes())
    assert "fora do tema" in (tmp_path / "j" / "trace.md").read_text()


@pytest.mark.asyncio
async def test_retriever_nao_completa_a_cota_com_fora_do_tema(tmp_path):
    """E2E a559ad4b: 1 resultado do tema e 7 fora; completar a cota entregou pornografia."""
    lidas = []

    async def ler(url):
        lidas.append(url)
        return _leitura(url)

    d = Diario("j", raiz=tmp_path)
    ex = _Executor(_LIXO[:2] + _BONS[:1])
    out = await retriever.buscar(consulta="Redis", executor=ex, diario=d, aj=_aj(), ler=ler,
                                 tema="Redis versus Memcached")
    assert [x["url"] for x in out["resultados"]] == [_BONS[0]["url"]]
    assert lidas == [_BONS[0]["url"]]
    assert [f["url"] for f in d.fora_do_tema()] == [r["url"] for r in _LIXO[:2]]


@pytest.mark.asyncio
async def test_retriever_sem_tema_nao_filtra(tmp_path):
    d = Diario("j", raiz=tmp_path)
    out = await retriever.buscar(consulta="bancos vetoriais", executor=_Executor(_LIXO), diario=d,
                                 aj=_aj(), ler=_ler(), tema="comparação de bancos de dados vetoriais")
    assert len(out["resultados"]) == 3


_RUIDO = ("brainly.com.br", "prezi.com", "blogdoenem.com.br")
_REV = [
    _rs("https://brainly.com.br/tarefa/1", "Revolução Industrial: resumo - Brainly"),
    _rs("https://prezi.com/p/x/revolucao-industrial", "Revolução Industrial - Prezi"),
    _rs("https://www.blogdoenem.com.br/revolucao-industrial", "Revolução Industrial: resumo ENEM"),
    _rs("https://pt.wikipedia.org/wiki/Revolu%C3%A7%C3%A3o_Industrial", "Revolução Industrial – Wikipédia"),
]


@pytest.mark.asyncio
async def test_retriever_nao_le_site_de_licao_nem_cursinho(tmp_path):
    lidas = []

    async def ler(url):
        lidas.append(url)
        return _leitura(url)

    d = Diario("j", raiz=tmp_path)
    out = await retriever.buscar(consulta="Revolução Industrial causas", executor=_Executor(_REV), diario=d,
                                 aj=_aj(ruido_hosts=_RUIDO, ruido_liberado_por=("vestibular",)), ler=ler,
                                 tema="Resumo da Revolução Industrial")
    assert lidas == [_REV[3]["url"]]
    assert [x["url"] for x in out["resultados"]] == [_REV[3]["url"]]
    assert {f["motivo"] for f in d.fora_do_tema()} == {"site de lição/cursinho"}
    assert len(d.fora_do_tema()) == 3


@pytest.mark.asyncio
async def test_retriever_libera_cursinho_quando_o_pedido_pede(tmp_path):
    d = Diario("j", raiz=tmp_path)
    out = await retriever.buscar(consulta="Revolução Industrial questões", executor=_Executor(_REV), diario=d,
                                 aj=_aj(ruido_hosts=_RUIDO, ruido_liberado_por=("enem", "vestibular")), ler=_ler(),
                                 tema="Questões de vestibular sobre a Revolução Industrial")
    assert len(out["resultados"]) == 3
    assert d.fora_do_tema() == []


def test_e_ruido_casa_por_sufixo_e_ruido_liberado_por_palavra():
    assert preferencia.e_ruido("https://www.brainly.com.br/x", _RUIDO)
    assert preferencia.e_ruido("https://pt.prezi.com/x", _RUIDO)
    assert not preferencia.e_ruido("https://notbrainly.com.br/x", _RUIDO)
    assert preferencia.ruido_liberado(("enem",), "Questões do ENEM de história")
    assert not preferencia.ruido_liberado(("enem",), "Primeira Revolução Industrial")


_CAUDA = [
    _rs("https://aprovatotal.com.br/revolucao-industrial", "Revolução Industrial: causas e consequências", "resumo para o ENEM"),
    _rs("https://planejamentosdeaula.com/aula-1", "Plano de aula sobre máquinas a vapor", "Revolução Industrial para o 8º ano"),
    _rs("https://pt.wikipedia.org/wiki/Revolu%C3%A7%C3%A3o_Industrial", "Revolução Industrial – Wikipédia"),
    _rs("https://www.scielo.br/j/x/a/1", "Industrialização e trabalho na Revolução Industrial inglesa"),
]


@pytest.mark.asyncio
async def test_tema_sem_site_com_referencia_le_so_a_referencia_e_o_tema_inteiro(tmp_path):
    lidas = []

    async def ler(url):
        lidas.append(url)
        return _leitura(url)

    d = Diario("j", raiz=tmp_path)
    out = await retriever.buscar(consulta="Revolução Industrial causas", executor=_Executor(_CAUDA), diario=d,
                                 aj=_aj(referencia_estrita=True, preferencia_padrao=True), ler=ler,
                                 tema="Resumo da Primeira Revolução Industrial")
    # aprovatotal cobre o tema inteiro no título: fica. O plano de aula (só "Revolução
    # Industrial" no trecho) sai, embora não esteja em nenhuma lista.
    assert "https://planejamentosdeaula.com/aula-1" not in lidas
    assert any("wikipedia" in u for u in lidas) and any("scielo" in u for u in lidas)
    assert [f["motivo"] for f in d.fora_do_tema()] == ["fora da referência"]


@pytest.mark.asyncio
async def test_sem_nenhuma_referencia_nao_filtra(tmp_path):
    d = Diario("j", raiz=tmp_path)
    out = await retriever.buscar(consulta="Revolução Industrial causas", executor=_Executor(_CAUDA[:2]), diario=d,
                                 aj=_aj(referencia_estrita=True, preferencia_padrao=True), ler=_ler(),
                                 tema="Resumo da Primeira Revolução Industrial")
    assert len(out["resultados"]) == 2
    assert d.fora_do_tema() == []


class _ExecutorLento(_Executor):
    """Conta quantas buscas estão em andamento ao mesmo tempo."""

    def __init__(self, resultados):
        super().__init__(resultados)
        self.agora = 0
        self.pico = 0

    async def search(self, query, **kw):
        self.agora += 1
        self.pico = max(self.pico, self.agora)
        await asyncio.sleep(0.01)
        self.agora -= 1
        return await super().search(query, **kw)


@pytest.mark.asyncio
async def test_buscas_de_uma_pesquisa_passam_pela_fila(tmp_path):
    d = Diario("j", raiz=tmp_path)
    ex = _ExecutorLento([_r(f"https://a.com/{i}") for i in range(10)])
    aj = _aj(fontes_max=60, buscas_em_paralelo=2)
    await asyncio.gather(*(
        retriever.buscar(consulta=f"kafka assunto {i}", executor=ex, diario=d, aj=aj, ler=_ler())
        for i in range(8)
    ))
    assert len(ex.chamadas) == 8 and ex.pico == 2


class _ExecutorQueCai(_Executor):
    def __init__(self, resultados, quedas):
        super().__init__(resultados)
        self.quedas = quedas

    async def search(self, query, **kw):
        if self.quedas > 0:
            self.quedas -= 1
            self.chamadas.append({"query": query})
            return {"error": "all_backends_failed", "message": "Nenhum backend de busca respondeu agora."}
        return await super().search(query, **kw)


@pytest.mark.asyncio
async def test_busca_sem_backend_tenta_de_novo(tmp_path):
    d = Diario("j", raiz=tmp_path)
    ex = _ExecutorQueCai([_r("https://a.com/1")], quedas=1)
    out = await retriever.buscar(consulta="kafka", executor=ex, diario=d, ler=_ler(),
                                 aj=_aj(buscas_retentativas=1, buscas_retentativa_s=0))
    assert len(ex.chamadas) == 2 and len(out["resultados"]) == 1
    assert d.consultas_que_falharam() == []


@pytest.mark.asyncio
async def test_busca_que_falhou_de_vez_nao_vira_nao_achei(tmp_path):
    d = Diario("j", raiz=tmp_path)
    ex = _ExecutorQueCai([], quedas=5)
    await retriever.buscar(consulta="kafka retenção", executor=ex, diario=d, ler=_ler(),
                           aj=_aj(buscas_retentativas=1, buscas_retentativa_s=0))
    assert len(ex.chamadas) == 2
    assert d.consultas_que_falharam() == ["kafka retenção"]
    assert d.consultas_sem_fonte() == []


# ── referência sem exigência e prazo da subconsulta (Daniel, 01/12) ─────────
@pytest.mark.asyncio
async def test_sem_exigencia_prefere_o_site_do_assunto_com_uma_busca_a_mais(tmp_path):
    ex = _ExecutorDaWeb(_WEB, _BLOGS, _DESCOBERTA)
    d = Diario("j-ref", raiz=tmp_path)
    aj = _aj(preferencia_padrao=True, preferencia_nomes_max=3)
    outs = []
    for consulta in ("Kafka vs RabbitMQ retenção", "RabbitMQ streams retenção e replay"):
        outs.append(await retriever.buscar(consulta=consulta, executor=ex, diario=d, aj=aj, ler=_ler(),
                                           max_resultados=2, nomes=("apache", "kafka", "rabbitmq"),
                                           tema="Kafka vs RabbitMQ"))
    # Descoberta leve: 1 busca por nome, 1 vez na pesquisa.
    descobertas = [c["query"] for c in ex.chamadas if c["query"].endswith("official documentation")]
    assert descobertas == ["apache official documentation", "kafka official documentation",
                           "rabbitmq official documentation"]
    # Uma busca site: por subconsulta, revezando os sites.
    sites = [c["query"].split()[0] for c in ex.chamadas if c["query"].startswith("site:")]
    assert sites == ["site:kafka.apache.org", "site:rabbitmq.com"]
    assert outs[0]["resultados"][0]["url"].startswith("https://kafka.apache.org/")
    assert outs[1]["resultados"][0]["url"].startswith("https://www.rabbitmq.com/")


@pytest.mark.asyncio
async def test_sem_exigencia_fonte_de_referencia_passa_na_frente(tmp_path):
    comum = [_rt("https://brainly.com.br/tarefa/1", "Revolução Industrial resumo"),
             {**_rt("https://pt.wikipedia.org/wiki/Revolução_Industrial", "Revolução Industrial – Wikipédia"),
              "snippet": "As causas da Revolução Industrial incluem…"},
             {**_rt("https://www.revistas.usp.br/x", "A Revolução Industrial inglesa"),
              "snippet": "Discute as causas e o pioneirismo inglês."}]
    ex = _ExecutorDaWeb([], comum, {})
    d = Diario("j-hist", raiz=tmp_path)
    out = await retriever.buscar(consulta="causas da Revolução Industrial", executor=ex, diario=d, ler=_ler(),
                                 aj=_aj(preferencia_padrao=True), max_resultados=3,
                                 nomes=("primeira", "revolucao", "industrial"), tema="Primeira Revolução Industrial")
    hosts = [r["url"].split("/")[2] for r in out["resultados"]]
    assert hosts == ["pt.wikipedia.org", "www.revistas.usp.br", "brainly.com.br"]
    # Sem termo da subconsulta, a referência não passa na frente (lição da F2:
    # a Wikipédia de Franz Kafka numa pesquisa sobre o software).
    assert d.oficiais() == {"primeira": None, "revolucao": None, "industrial": None}


@pytest.mark.asyncio
async def test_tema_sem_site_busca_o_artigo_na_wikipedia(tmp_path, monkeypatch):
    from core.pesquisa import wikipedia

    pedidos = []

    async def buscar(texto, *, wiki="pt", n=3, timeout=8.0):
        pedidos.append((texto, wiki, n))
        if texto == "Revolução Industrial":
            return [{"url": "https://pt.wikipedia.org/wiki/Revolu%C3%A7%C3%A3o_Industrial",
                     "title": "Revolução Industrial – Wikipédia", "snippet": "A Revolução Industrial foi…"}]
        return [{"url": "https://pt.wikipedia.org/wiki/Cercamento", "title": "Cercamento – Wikipédia",
                 "snippet": "Os cercamentos precederam a Revolução Industrial na Inglaterra"},
                {"url": "https://pt.wikipedia.org/wiki/O_Capital", "title": "O Capital – Wikipédia",
                 "snippet": "obra de Marx"}]

    monkeypatch.setattr(wikipedia, "buscar", buscar)
    comum = [{**_rt("https://brainly.com.br/tarefa/1", "Revolução Industrial resumo"), "snippet": "Revolução Industrial"}]
    ex = _ExecutorDaWeb([], comum, {})
    d = Diario("j-wiki", raiz=tmp_path)
    tema = "causas da Revolução Industrial e por que começou na Inglaterra"
    out = await retriever.buscar(consulta="papel dos cercamentos na Revolução Industrial", executor=ex, diario=d,
                                 ler=_ler(), aj=_aj(preferencia_padrao=True, referencia_busca_extra=True),
                                 max_resultados=3, nomes=("revolucao", "industrial", "inglaterra"), tema=tema)
    assert pedidos == [("Revolução Industrial", "pt", 1), ("papel dos cercamentos na Revolução Industrial", "pt", 2)]
    urls = [r["url"] for r in out["resultados"]]
    # O artigo do tema e o da subconsulta na frente; "O Capital" (tangencial) nem é lido.
    assert urls[:2] == ["https://pt.wikipedia.org/wiki/Revolu%C3%A7%C3%A3o_Industrial",
                        "https://pt.wikipedia.org/wiki/Cercamento"]
    assert "https://pt.wikipedia.org/wiki/O_Capital" not in urls
    # A origem de cada fonte fica no diário (a busca comum e a extra se misturam).
    origem = {f["url"]: f["origem"] for f in d.fontes()}
    assert origem["https://pt.wikipedia.org/wiki/Cercamento"] == "wikipedia (API)"
    assert origem.get("https://brainly.com.br/tarefa/1", "busca (ddgs)") == "busca (ddgs)"

    # Desligada, nada de Wikipédia.
    pedidos.clear()
    await retriever.buscar(consulta="causas", executor=_ExecutorDaWeb([], comum, {}),
                           diario=Diario("j-wiki2", raiz=tmp_path), ler=_ler(),
                           aj=_aj(preferencia_padrao=True, referencia_busca_extra=False),
                           nomes=("revolucao",), tema=tema)
    assert pedidos == []


@pytest.mark.asyncio
async def test_wikipedia_fora_do_ar_nao_derruba_a_subconsulta(tmp_path, monkeypatch):
    from core.pesquisa import wikipedia

    async def fora(texto, **kw):
        raise wikipedia.Falhou("429 da Wikimedia (Retry-After: sem)")

    monkeypatch.setattr(wikipedia, "buscar", fora)
    comum = [{**_rt("https://a.com/ri", "Revolução Industrial"), "snippet": "Revolução Industrial"}]
    out = await retriever.buscar(consulta="causas da Revolução Industrial", executor=_ExecutorDaWeb([], comum, {}),
                                 diario=Diario("j-wfora", raiz=tmp_path), ler=_ler(),
                                 aj=_aj(preferencia_padrao=True, referencia_busca_extra=True),
                                 nomes=("revolucao", "industrial"), tema="Revolução Industrial")
    assert [r["url"] for r in out["resultados"]] == ["https://a.com/ri"]
    trace = (tmp_path / "j-wfora" / "trace.md").read_text()
    assert "429 da Wikimedia" in trace and "None" not in trace


def test_consulta_de_referencia_usa_os_nomes_com_acento():
    from core.pesquisa.preferencia import consulta_de_referencia

    assert consulta_de_referencia("causas da Revolução Industrial e por que começou na Inglaterra", "x") == \
        "Revolução Industrial"
    assert consulta_de_referencia("", "causas do ludismo") == "causas do ludismo"


@pytest.mark.asyncio
async def test_noticias_e_pedido_com_exigencia_nao_usam_o_modo_referencia(tmp_path):
    ex = _ExecutorDaWeb(_WEB, _BLOGS, _DESCOBERTA)
    d = Diario("j-not", raiz=tmp_path)
    await retriever.buscar(consulta="Kafka hoje", executor=ex, diario=d, ler=_ler(), recorte="noticias",
                           aj=_aj(preferencia_padrao=True), nomes=("kafka",), tema="Kafka")
    assert not any("official documentation" in c["query"] or c["query"].startswith("site:") for c in ex.chamadas)


@pytest.mark.asyncio
async def test_prazo_da_subconsulta_abandona_leitura_lenta(tmp_path):
    async def ler(url):
        if "lenta" in url:
            await asyncio.sleep(5)
        return _leitura(url)

    d = Diario("j-prazo", raiz=tmp_path)
    ex = _Executor([_r("https://a.com/kafka-lenta"), _r("https://b.com/kafka")])
    t0 = asyncio.get_running_loop().time()
    out = await retriever.buscar(consulta="kafka", executor=ex, diario=d, ler=ler, aj=_aj(subconsulta_prazo_s=1))
    assert asyncio.get_running_loop().time() - t0 < 3
    assert [r["url"] for r in out["resultados"]] == ["https://b.com/kafka"]
    assert "abandonada" in (tmp_path / "j-prazo" / "trace.md").read_text()


@pytest.mark.asyncio
async def test_prazo_vencido_sem_fonte_nao_vira_nao_achei(tmp_path):
    async def ler(url):
        await asyncio.sleep(5)
        return _leitura(url)

    d = Diario("j-prazo2", raiz=tmp_path)
    await retriever.buscar(consulta="kafka", executor=_Executor([_r("https://a.com/kafka")]), diario=d, ler=ler,
                           aj=_aj(subconsulta_prazo_s=1))
    assert d.consultas_que_falharam() == ["kafka"] and d.consultas_sem_fonte() == []


@pytest.mark.parametrize("fontes,mensagem,esperado", [
    # Régua da F5 (sessão f9e11169): o cérebro pôs `academicas` por conta própria.
    ("academicas", "Quais foram as causas da Revolução Industrial e por que ela começou na Inglaterra?", "qualquer"),
    ("academicas", "Quero artigos científicos sobre a Revolução Industrial", "academicas"),
    ("academicas", "pesquise estudos revisados por pares sobre sono", "academicas"),
    ("oficiais", "Qual a vantagem de usar Kafka no lugar do RabbitMQ?", "qualquer"),
    ("oficiais", "Compare Redis e Memcached. Quero as fontes oficiais.", "oficiais"),
    ("oficiais", "compare Kafka e RabbitMQ pela documentação", "oficiais"),
    ("oficiais", "", "oficiais"),            # agenda / ciclo sem mensagem: não há como conferir
    ("qualquer", "qualquer coisa", "qualquer"),
])
def test_exigencia_de_fontes_so_vale_se_o_usuario_pediu(fontes, mensagem, esperado):
    from core.pesquisa.preferencia import exigencia_confirmada

    assert exigencia_confirmada(fontes, mensagem) == esperado


@pytest.mark.asyncio
async def test_nome_proprio_da_subconsulta_nao_abre_a_porta_para_fora_do_tema(tmp_path):
    # "Atos" (de Navegação) casou com a Bíblia, "Atos 2" (diário eddb6990).
    biblia = {**_rt("https://www.bibliaonline.com.br/acf/atos", "Atos – Bíblia"), "snippet": "Atos dos Apóstolos"}
    boa = {**_rt("https://a.org/navegacao", "Revolução Industrial e comércio"), "snippet": "Revolução Industrial"}
    ex = _Executor([biblia, boa])
    d = Diario("j-atos", raiz=tmp_path)
    out = await retriever.buscar(consulta="papel dos Atos de Navegação na Revolução Industrial", executor=ex, diario=d,
                                 ler=_ler(), aj=_aj(), tema="Revolução Industrial")
    assert [r["url"] for r in out["resultados"]] == ["https://a.org/navegacao"]


def test_cobre_o_tema_e_o_artigo_do_assunto_inteiro():
    from core.pesquisa.preferencia import cobre_o_tema

    anc = ancoras_do_tema("causas da Revolução Industrial e por que começou na Inglaterra")
    assert cobre_o_tema({"title": "Industrial Revolution - Wikipedia",
                         "url": "https://en.wikipedia.org/wiki/Industrial_Revolution"}, anc)
    assert not cobre_o_tema({"title": "Inglaterra – Wikipédia, a enciclopédia livre",
                             "url": "https://pt.wikipedia.org/wiki/Inglaterra"}, anc)
    # A lição da F2: um nome só (Franz Kafka) não é o tema Kafka × RabbitMQ.
    assert not cobre_o_tema({"title": "Franz Kafka - Wikipedia", "url": "https://en.wikipedia.org/wiki/Franz_Kafka"},
                            ("kafka", "rabbitmq"))
    assert cobre_o_tema({"title": "Ludismo – Wikipédia", "url": "https://pt.wikipedia.org/wiki/Ludismo"}, ("ludismo",))


@pytest.mark.asyncio
async def test_referencia_sobre_o_tema_inteiro_passa_na_frente_sem_termo_da_subconsulta(tmp_path):
    comum = [{**_rt("https://blogdoenem.com.br/revolucao-industrial", "Revolução Industrial ENEM"), "snippet": "causas"},
             _rt("https://en.wikipedia.org/wiki/Industrial_Revolution", "Industrial Revolution - Wikipedia"),
             _rt("https://pt.wikipedia.org/wiki/Inglaterra", "Inglaterra – Wikipédia, a enciclopédia livre")]
    ex = _ExecutorDaWeb([], comum, {})
    d = Diario("j-cobre", raiz=tmp_path)
    out = await retriever.buscar(consulta="causas da Revolução Industrial e por que começou na Inglaterra",
                                 executor=ex, diario=d, ler=_ler(), max_resultados=3,
                                 aj=_aj(preferencia_padrao=True, referencia_busca_extra=False),
                                 nomes=("revolucao", "industrial", "inglaterra"),
                                 tema="causas da Revolução Industrial e por que começou na Inglaterra")
    urls = [r["url"] for r in out["resultados"]]
    assert urls[0] == "https://en.wikipedia.org/wiki/Industrial_Revolution"
    assert {f["url"]: f["preferida"] for f in d.fontes()}["https://pt.wikipedia.org/wiki/Inglaterra"] is False


def test_bill_gates_nao_passa_na_frente_por_raiz_de_pioneirismo():
    from core.pesquisa.preferencia import ancoras_do_tema, preferida_aqui

    tema = "causas da Revolução Industrial e por que começou na Inglaterra"
    anc = ancoras_do_tema(tema)
    nomes = ("revolucao", "industrial", "inglaterra")
    consulta = "causas da Revolução Industrial e fatores do pioneirismo inglês"
    gates = {"url": "https://pt.wikipedia.org/wiki/Bill_Gates", "title": "Bill Gates – Wikipédia, a enciclopédia livre",
             "snippet": "Pioneiro da revolução dos microcomputadores das décadas de 1970 e 1980"}
    proto = {"url": "https://pt.wikipedia.org/wiki/Protoind%C3%BAstria", "title": "Protoindústria – Wikipédia",
             "snippet": "antecedeu a Revolução Industrial. Embora normalmente a Inglaterra seja o berço"}
    artigo = {"url": "https://pt.wikipedia.org/wiki/Revolu%C3%A7%C3%A3o_Industrial",
              "title": "Revolução Industrial – Wikipédia", "snippet": ""}
    blog = {"url": "https://blogdoenem.com.br/revolucao-industrial", "title": "Revolução Industrial: causas", "snippet": ""}
    assert not preferida_aqui(gates, "referencia", nomes, (), consulta, anc)
    # Relevante E com dois nomes do tema no trecho: passa.
    assert preferida_aqui(proto, "referencia", nomes, (), "Protoindústria e antecedentes", anc)
    assert preferida_aqui(artigo, "referencia", nomes, (), consulta, anc)
    assert not preferida_aqui(blog, "referencia", nomes, (), consulta, anc)  # tier 3


@pytest.mark.asyncio
async def test_wikipedia_cache_e_429_com_nova_tentativa(monkeypatch):
    import httpx

    from core.pesquisa import wikipedia

    chamadas = []

    def responder(request):
        chamadas.append(str(request.url))
        if len(chamadas) == 1:
            return httpx.Response(429, headers={"retry-after": "0"})
        return httpx.Response(200, json={"query": {"search": [{"title": "Ludismo", "snippet": "o <b>ludismo</b>"}]}})

    real = httpx.AsyncClient

    def cliente(*a, **kw):
        return real(*a, transport=httpx.MockTransport(responder), **kw)

    monkeypatch.setattr(wikipedia.httpx, "AsyncClient", cliente)
    monkeypatch.setattr(wikipedia, "_CACHE", {})
    monkeypatch.setattr(wikipedia.HttpWikimedia, "blocked", {})
    r1 = await wikipedia.buscar("Ludismo", n=1)
    r2 = await wikipedia.buscar("ludismo", n=1)
    assert r1 == r2 == [{"url": "https://pt.wikipedia.org/wiki/Ludismo", "title": "Ludismo – Wikipédia",
                         "snippet": "o ludismo", "source": "wikipedia"}]
    assert len(chamadas) == 2  # o 429 e a nova tentativa; a 2ª busca veio do cache


@pytest.mark.asyncio
async def test_wikipedia_bloqueio_longo_falha_com_motivo(monkeypatch):
    import time

    from core.pesquisa import wikipedia

    monkeypatch.setattr(wikipedia, "_CACHE", {})
    monkeypatch.setattr(wikipedia.HttpWikimedia, "blocked", {"pt.wikipedia.org": time.monotonic() + 120})
    with pytest.raises(wikipedia.Falhou, match="silêncio"):
        await wikipedia.buscar("Ludismo")


@pytest.mark.asyncio
async def test_artigo_tangencial_da_wikipedia_nao_gasta_vaga(tmp_path, monkeypatch):
    from core.pesquisa import wikipedia

    async def buscar(texto, *, wiki="pt", n=3, timeout=8.0):
        if texto == "Revolução Industrial":
            return [{"url": "https://pt.wikipedia.org/wiki/RI", "title": "Revolução Industrial – Wikipédia", "snippet": ""}]
        # Cita a Revolução Industrial no trecho (passa no filtro de tema), mas é sobre outra coisa.
        return [{"url": "https://pt.wikipedia.org/wiki/Idade_Moderna", "title": "Idade Moderna – Wikipédia",
                 "snippet": "período que termina com a Revolução Industrial"}]

    monkeypatch.setattr(wikipedia, "buscar", buscar)
    comum = [{**_rt("https://a.com/carvao", "Carvão na Revolução Industrial"), "snippet": "Revolução Industrial"}]
    d = Diario("j-tang", raiz=tmp_path)
    out = await retriever.buscar(consulta="papel do carvão e do ferro na industrialização britânica",
                                 executor=_ExecutorDaWeb([], comum, {}), diario=d, ler=_ler(), max_resultados=3,
                                 aj=_aj(preferencia_padrao=True, referencia_busca_extra=True),
                                 nomes=("revolucao", "industrial", "inglaterra"),
                                 tema="causas da Revolução Industrial e por que começou na Inglaterra")
    assert [r["url"] for r in out["resultados"]] == ["https://pt.wikipedia.org/wiki/RI", "https://a.com/carvao"]
