"""Filtro de pertinência da busca (E2E 50a4ec3b, 01/12): "IPCA 2025 tabela oficial
IBGE" voltou pornografia pelo Yahoo do ddgs. Resultado sem termo da consulta sai;
tudo fora = o backend falhou nesta consulta e vai o próximo."""

import pytest

from modules.web_search.backends import SearchResult
from modules.web_search.executor import WebSearchExecutor
from modules.web_search.pertinencia import pertinente, termos

LIXO = [
    SearchResult(title="Bokep Terbaru 2026 - Koleksi Video Dewasa", url="https://bokepindonesia.me/x", snippet="video"),
    SearchResult(title="INDO18.COM | Streaming Video", url="https://www.indo18.com/", snippet=""),
]
BOM = SearchResult(title="IPCA de 2025: mês a mês e acumulado", url="https://oinvestimentocerto.com/ipca-2025", snippet="")


class _B:
    def __init__(self, name, results):
        self.name, self.results, self.calls = name, results, 0

    async def search(self, query, *, recency, category, n):
        self.calls += 1
        return list(self.results)[:n]


def test_termos_ignoram_anos_meses_e_palavras_vazias():
    assert termos("IPCA 2025 tabela oficial IBGE") == ["ipca", "ibge"]
    assert termos("notícias de hoje 20 novembro 2026") == []
    assert termos("Kafka vs RabbitMQ diferenças") == ["kafka", "rabbitmq", "diferencas"]


def test_pertinente_por_titulo_trecho_ou_url():
    ts = termos("IPCA 2025 tabela oficial IBGE")
    assert pertinente(ts, "Inflação de 2025", "segundo o IBGE", "https://g1.globo.com/a")
    assert pertinente(ts, "Inflação", "", "https://sidra.ibge.gov.br/tabela/1737")
    assert not pertinente(ts, "Bokep Terbaru 2026", "Video Dewasa", "https://bokepindonesia.me/")
    assert pertinente([], "qualquer", "", "")  # consulta sem termo: não filtra


@pytest.mark.asyncio
async def test_tudo_fora_do_tema_vai_para_o_proximo_backend():
    ruim, bom = _B("searxng", LIXO), _B("ddgs", [BOM])
    ex = WebSearchExecutor()
    ex.backends = [ruim, bom]
    out = await ex.search("IPCA 2025 tabela oficial IBGE")
    assert out["backend"] == "ddgs"
    assert "fora do tema" in out["fallback"]
    assert [r["url"] for r in out["results"]] == [BOM.url]
    # Não degrada: na consulta seguinte o searxng é tentado primeiro de novo.
    await ex.search("IPCA 2024 IBGE")
    assert ruim.calls == 2


@pytest.mark.asyncio
async def test_descarte_parcial_limpa_a_lista_e_conta():
    ex = WebSearchExecutor()
    ex.backends = [_B("searxng", [*LIXO, BOM])]
    out = await ex.search("IPCA 2025 tabela oficial IBGE")
    assert [r["url"] for r in out["results"]] == [BOM.url]
    assert out["fora_do_tema_descartados"] == 2


@pytest.mark.asyncio
async def test_noticias_nao_passam_pelo_filtro():
    manchete = SearchResult(title="Dezenas de tendas permanecem na praça", url="https://g1.globo.com/x", snippet="")
    ex = WebSearchExecutor()
    ex.backends = [_B("searxng", [manchete])]
    ex._disponiveis = {"searxng": ex.backends[0]}
    out = await ex.search("notícias de hoje", category="news")
    assert out["results"][0]["url"] == manchete.url


@pytest.mark.asyncio
async def test_ddgs_usa_a_lista_de_motores_sem_yahoo(monkeypatch):
    from modules.web_search import backends

    texto, noticias = backends._motores_ddgs()
    assert "yahoo" not in texto and "yahoo" not in noticias
    assert texto.startswith("bing")
