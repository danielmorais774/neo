"""web_pesquisa recusa o que se ACHA (letra, link, imagem…): caso 9dbdc459 (02/12)."""
import asyncio

import pytest

from core.jobs.pesquisa_tool import PesquisaEnqueuer
from core.pesquisa import escolha
from shared.ajustes import ajustes


@pytest.mark.parametrize("tema,item", [
    ("letra completa da música “Always”, de Bon Jovi", "letra"),
    ("a letra de Always", "letra"),
    ("Cifra de Garota de Ipanema", "cifra"),
    ("link do vídeo oficial do clipe", "link"),
    ("imagem do brasão de Portugal", "imagem"),
])
def test_tema_de_item_e_pontual(tema, item):
    assert escolha.item_pontual(tema) == item


# Temas reais de research_task (prod, 12-01/12-02): nenhum pode ser recusado.
@pytest.mark.parametrize("tema", [
    "notícias de hoje sobre energia solar no Brasil",
    "causas da Revolução Industrial e por que começou na Inglaterra",
    "vantagens do Apache Kafka em comparação com RabbitMQ",
    "Primeira Revolução Industrial",
    "MongoDB e Couchbase: quando cada um vale a pena?",
    "músicas parecidas com Garota de Ipanema bossa nova",
    "arquitetura técnica publicada do Claude Anthropic",
    "Impactos econômicos e sociais da adoção de energia solar no Nordeste brasileiro",
    "história da letra cursiva",
    "impacto dos vídeos curtos na atenção",
    "",
])
def test_assunto_nao_e_pontual(tema):
    assert escolha.item_pontual(tema) == ""


def test_lista_vem_do_toml():
    assert "letra" in ajustes().pesquisa.item_pontual


class _Db:
    def __init__(self):
        self.criou = False

    async def create_agent_job(self, *a, **k):  # pragma: no cover — não pode chamar
        self.criou = True
        raise AssertionError("abriu job")


def test_enqueue_recusa_sem_abrir_job(monkeypatch):
    monkeypatch.setattr(escolha, "pesquisa_disponivel", lambda aj=None: True)
    db = _Db()
    enq = PesquisaEnqueuer(db=db, job_manager=None, user_id="u", session_id="s",
                           mensagem="pesquisa a letra da musica e coloca no pdf")
    r = asyncio.run(enq.enqueue({"tema": "letra completa da música “Always”, de Bon Jovi", "profundidade": "curta"}))
    assert r["ok"] is False and "web_search" in r["error"] and "web_fetch" in r["error"]
    assert not db.criou


def test_noticias_com_item_na_frente_nao_e_recusada():
    # recorte=noticias fica fora da guarda (o tema "link…" de notícia é síntese datada)
    from core.jobs.pesquisa_tool import normalizar_pedido
    assert normalizar_pedido({"tema": "imagens da enchente de hoje", "recorte": "noticias"})["recorte"] == "noticias"


@pytest.mark.parametrize("query,cat,esperado", [
    ("Bon Jovi Always lyrics letra completa", "music", "general"),  # caso 61fe8479
    ("cifra de Garota de Ipanema", "videos", "general"),
    ("Always Bon Jovi", "music", "music"),
    ("letra de Always", "general", "general"),
    ("Bon Jovi Always clipe oficial", "videos", "videos"),
])
def test_texto_de_musica_nao_vai_para_categoria_de_midia(query, cat, esperado):
    from modules.web_search.executor import _categoria_do_texto

    assert _categoria_do_texto(query, cat) == esperado
