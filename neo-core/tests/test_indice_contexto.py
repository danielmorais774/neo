import asyncio
import importlib.util
import json
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from core.memory import indice
from shared.ajustes import IndiceDeContexto


class LivroEmMemoria:
    def __init__(self, inicial: Decimal = Decimal(0)):
        self.registros: list[tuple[str, Decimal, int]] = []
        self.inicial = inicial

    async def gasto(self, dia, origem):
        return self.inicial + sum(c for o, c, _ in self.registros if o == origem)

    async def somar(self, dia, origem, custo, tokens):
        self.registros.append((origem, custo, tokens))


def _servico(handler, *, livro=None, teto=None):
    service = indice.IndiceDeContextoService(
        None, "mock", "https://example.invalid/v1", livro=livro or LivroEmMemoria(),
        teto_execucao_usd=teto,
    )
    service.client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://example.invalid/v1/",
    )
    return service


def _ok(corpo, *, custo=None, dims=1):
    uso = {"total_tokens": 3 * len(corpo["input"])}
    if custo is not None:
        uso["cost"] = custo
    return httpx.Response(200, json={
        "data": [{"index": i, "embedding": [1.0] * dims} for i in range(len(corpo["input"]))],
        "usage": uso,
    })


def test_trechos_guardam_offset_original_e_limitam_tokens(monkeypatch):
    class Encoding:
        def encode_ordinary(self, trecho):
            return list(trecho)

    monkeypatch.setattr(indice.tiktoken, "get_encoding", lambda _: Encoding())
    config = IndiceDeContexto(trecho_chars=40, sobreposicao_chars=20, trecho_tokens=20)
    texto = "   " + "abcdefghijklmnopqrstuvwxyz" * 2 + "  "
    partes = list(indice.trechos(texto, config))
    assert partes[0].inicio == 3
    assert partes[-1].inicio + len(partes[-1].texto) == len(texto.rstrip())
    assert all(len(t.texto) <= 20 and texto[t.inicio:].startswith(t.texto) for t in partes)
    assert all(b.inicio > a.inicio for a, b in zip(partes, partes[1:]))


@pytest.mark.parametrize(("role", "conteudo", "metadata", "entra"), [
    ("user", "resultado intermediário", {"source": "schedule"}, False),
    ("user", "ordem gerada pelo sistema", {"source": "bot_step"}, False),
    ("user", "[Continuação automática — não é mensagem do usuário.] Job terminou",
     {"source": "schedule", "unattended": True}, False),
    ("assistant", "aviso suprimido", {"silenced": "já foi entregue antes"}, False),
    ("assistant", "aviso suprimido", {"silenced": True}, False),
    ("assistant", "resultado final da agenda", {"source": "schedule"}, True),
    ("assistant", "resultado com marca vazia", {"silenced": " \n "}, True),
    ("user", "Explique o marcador [Continuação automática] no diário.", None, True),
    # O texto não decide: sem o campo de origem, o prefixo é fala do usuário.
    ("user", "[Continuação automática] colado pelo usuário", None, True),
])
def test_trechos_excluem_turnos_internos_e_avisos_calados(
    monkeypatch, role, conteudo, metadata, entra,
):
    monkeypatch.setattr(indice, "trechos", lambda texto, _: iter([indice.Trecho(0, texto)]))
    config = IndiceDeContexto(user_min_chars=1, assistant_min_chars=1)
    mensagem = {
        "role": role, "content": conteudo, "msg_metadata": metadata,
        "user_id": uuid4(), "excluida": False,
    }
    assert bool(indice.trechos_da_mensagem(mensagem, config)) is entra


class _MetaQueAnota(dict):
    def __init__(self, *args, lidas: set, **kwargs):
        super().__init__(*args, **kwargs)
        self.lidas = lidas

    def get(self, chave, padrao=None):
        self.lidas.add(chave)
        return super().get(chave, padrao)

    def __getitem__(self, chave):
        self.lidas.add(chave)
        return super().__getitem__(chave)


def test_gatilho_do_banco_observa_toda_chave_que_decide_a_entrada():
    """Chave nova em `_ignorar_mensagem` sem migração nova deixaria a marca tardia no índice."""
    lidas: set = set()
    for role in ("user", "assistant"):
        for meta in ({}, {"silenced": "x"}, {"silenced": True}, {"source": "schedule"}):
            indice._ignorar_mensagem({
                "role": role, "content": "x", "msg_metadata": _MetaQueAnota(meta, lidas=lidas),
            })
    assert lidas <= set(indice.CHAVES_DE_ELEGIBILIDADE)

    spec = importlib.util.spec_from_file_location("mk7", next(
        (Path(__file__).resolve().parents[1] / "alembic" / "versions").glob("mk7a8b9c0d1e_*.py")
    ))
    migracao = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migracao)
    assert set(migracao.CHAVES_DE_ELEGIBILIDADE) == set(indice.CHAVES_DE_ELEGIBILIDADE)


@pytest.mark.asyncio
async def test_embeddings_ordena_por_indice_e_fixa_provedor_e_preco():
    recebidos = []

    def handler(request):
        corpo = json.loads(request.content)
        recebidos.append(corpo)
        return httpx.Response(200, json={"data": [
            {"index": i, "embedding": [i + 1]} for i in reversed(range(len(corpo["input"])))
        ]})

    service = _servico(handler)
    async with service:
        config = IndiceDeContexto(dimensoes=1, lote_trechos=2)
        resultado = await service.embeddings(["a", "b", "c"], "search_document", config, origem=indice.ORIGEM_CONVERSAS)
    assert resultado == [[1], [2], [1]]
    assert [r["input"] for r in recebidos] == [["a", "b"], ["c"]]
    assert all(r["input_type"] == "search_document" and r["dimensions"] == 1 for r in recebidos)
    assert all(
        r["provider"] == {"only": ["cohere"], "max_price": {"prompt": 0.08}} for r in recebidos
    )


@pytest.mark.asyncio
async def test_embeddings_rejeita_dimensao_incompativel():
    service = _servico(lambda _: httpx.Response(
        200, json={"data": [{"index": 0, "embedding": [1]}]},
    ))
    async with service:
        with pytest.raises(indice.EntradaRecusada, match="vetor inválido"):
            await service.embeddings(["x"], "search_query", IndiceDeContexto(), origem=indice.ORIGEM_BUSCA)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 413, 422])
async def test_recusa_da_entrada_e_separada_da_falha_do_provedor(status):
    service = _servico(lambda _: httpx.Response(status, json={"error": {}}))
    async with service:
        with pytest.raises(indice.EntradaRecusada):
            await service.embeddings(["x"], "search_query", IndiceDeContexto(dimensoes=1), origem=indice.ORIGEM_BUSCA)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 402, 403, 404, 408, 429, 500, 503])
async def test_falha_da_conta_ou_do_provedor_nao_culpa_a_entrada(status):
    livro = LivroEmMemoria()
    service = _servico(lambda _: httpx.Response(status, json={"error": {}}), livro=livro)
    async with service:
        with pytest.raises(indice.FalhaDoProvedor, match=str(status)):
            await service.embeddings(["x"], "search_query", IndiceDeContexto(dimensoes=1), origem=indice.ORIGEM_BUSCA)
    assert livro.registros == [("busca", Decimal(0), 0)]


@pytest.mark.asyncio
async def test_sem_resposta_conta_a_reserva_e_resposta_sem_dados_e_falha_do_provedor():
    def cai(_):
        raise httpx.ReadTimeout("lento")

    livro = LivroEmMemoria()
    async with _servico(cai, livro=livro) as service:
        with pytest.raises(indice.FalhaDoProvedor, match="ReadTimeout"):
            await service.embeddings(["abc"], "search_query", IndiceDeContexto(dimensoes=1), origem=indice.ORIGEM_BUSCA)
    assert livro.registros[0][1] == Decimal(3 + 16) * Decimal("0.08") / 1_000_000

    async with _servico(lambda _: httpx.Response(200, json={"error": "x"})) as service:
        with pytest.raises(indice.FalhaDoProvedor, match="sem os vetores"):
            await service.embeddings(["abc"], "search_query", IndiceDeContexto(dimensoes=1), origem=indice.ORIGEM_BUSCA)


@pytest.mark.asyncio
async def test_custo_informado_vai_ao_livro_e_sem_custo_vale_tokens_vezes_tarifa():
    livro = LivroEmMemoria()
    config = IndiceDeContexto(dimensoes=1)
    async with _servico(lambda r: _ok(json.loads(r.content), custo=1e-7), livro=livro) as service:
        await service.embeddings(["a"], "search_document", config, origem=indice.ORIGEM_CONVERSAS)
    async with _servico(lambda r: _ok(json.loads(r.content)), livro=livro) as service:
        await service.embeddings(["a"], "search_document", config, origem=indice.ORIGEM_CONVERSAS)
    assert livro.registros == [
        ("diario", Decimal("1E-7"), 3),
        ("diario", 3 * Decimal("0.08") / 1_000_000, 3),
    ]


@pytest.mark.asyncio
async def test_teto_do_dia_para_antes_de_chamar():
    chamadas = []

    def handler(request):
        chamadas.append(request)
        return _ok(json.loads(request.content))

    livro = LivroEmMemoria(inicial=Decimal("0.02"))
    async with _servico(handler, livro=livro) as service:
        with pytest.raises(indice.TetoDeCusto, match="teto"):
            await service.embeddings(["a"], "search_document", IndiceDeContexto(dimensoes=1), origem=indice.ORIGEM_CONVERSAS)
    assert chamadas == []


@pytest.mark.asyncio
async def test_teto_da_execucao_usa_so_o_gasto_dela_e_grava_como_preenchimento():
    livro = LivroEmMemoria(inicial=Decimal("100"))  # o teto do dia não vale aqui
    config = IndiceDeContexto(dimensoes=1, lote_trechos=1)
    custo = 1e-6  # a reserva de "a" é (1 + 16) × 0,08 / 1e6 = 1,36e-6
    service = _servico(lambda r: _ok(json.loads(r.content), custo=custo), livro=livro, teto="0.0000025")
    async with service:
        await service.embeddings(["a", "b"], "search_document", config, origem=indice.ORIGEM_CONVERSAS)
        with pytest.raises(indice.TetoDeCusto):
            await service.embeddings(["c"], "search_document", config, origem=indice.ORIGEM_CONVERSAS)
    assert [o for o, _, _ in livro.registros] == ["preenchimento", "preenchimento"]
    assert service.gasto_execucao == Decimal("2E-6")


@pytest.mark.asyncio
async def test_cobranca_acima_da_reserva_para_o_indice():
    service = _servico(lambda r: _ok(json.loads(r.content), custo=1.0))
    async with service:
        with pytest.raises(indice.TetoDeCusto, match="acima da reserva"):
            await service.embeddings(["a"], "search_document", IndiceDeContexto(dimensoes=1), origem=indice.ORIGEM_CONVERSAS)


def test_grupos_cabem_numa_chamada_e_mensagem_grande_vai_sozinha():
    def item(n):
        return ({"id": n}, [indice.Trecho(0, "x")] * n)

    tamanhos = [[len(p) for _, p in g] for g in indice.grupos([item(2), item(1), item(5), item(0), item(1)], 3)]
    assert tamanhos == [[2, 1], [5], [0, 1]]


@pytest.mark.asyncio
async def test_busca_de_conta_fora_da_lista_nao_envia_a_consulta():
    chamadas = []
    conta = uuid4()

    def handler(request):
        chamadas.append(request)
        return _ok(json.loads(request.content))

    async with _servico(handler) as service:
        assert await service.buscar("qual foi o mix", conta, IndiceDeContexto(), limite=5) == []
        config = IndiceDeContexto(contas=[uuid4()])
        assert await service.buscar("qual foi o mix", conta, config, limite=5) == []
    assert chamadas == []


@pytest.mark.asyncio
async def test_lote_sem_contas_nao_toca_no_banco_nem_no_provedor():
    service = indice.IndiceDeContextoService(None, "mock", "https://example.invalid/v1", livro=LivroEmMemoria())
    async with service:
        assert await service.processar_lote(IndiceDeContexto(), historico=True) == (0, 0)


@pytest.mark.asyncio
async def test_laco_de_fundo_dobra_a_espera_na_falha_e_espera_o_teto(monkeypatch):
    config = IndiceDeContexto(
        modo="sombra", intervalo_s=10, espera_base_s=5, espera_max_s=50, pausa_lote_s=0.5,
    )
    resultados = iter([
        indice.FalhaDoProvedor("HTTP 429"), indice.FalhaDoProvedor("HTTP 429"),
        indice.FalhaDoProvedor("HTTP 429"), indice.FalhaDoProvedor("HTTP 429"),
        (3, 4), (0, 0), indice.TetoDeCusto("teto"), RuntimeError("banco"),
    ])
    esperas = []

    class Fake:
        async def processar_lote(self, _config):
            resultado = next(resultados)
            if isinstance(resultado, Exception):
                raise resultado
            return resultado

    async def dormir(segundos):
        esperas.append(segundos)
        if len(esperas) == 8:
            raise asyncio.CancelledError

    monkeypatch.setattr(indice, "ajustes", lambda: type("A", (), {"indice": config})())
    monkeypatch.setattr(indice.asyncio, "sleep", dormir)
    with pytest.raises(asyncio.CancelledError):
        await indice.gravar_em_sombra(Fake())
    assert esperas == [10, 20, 40, 50, 0.5, 10, 50, 10]


@pytest.mark.asyncio
async def test_chamadas_da_mesma_origem_conferem_o_teto_uma_de_cada_vez():
    primeira_chegou, liberar = asyncio.Event(), asyncio.Event()
    chamadas = []

    async def provedor(request):
        corpo = json.loads(request.content)
        chamadas.append(corpo["input"])
        primeira_chegou.set()
        await liberar.wait()
        return _ok(corpo, custo=0.0000013)

    config = IndiceDeContexto(dimensoes=1, teto_usd_dia=0.0000014)
    async with _servico(provedor) as service:
        conversa = indice.ORIGEM_CONVERSAS
        primeira = asyncio.create_task(service.embeddings(["a"], "search_document", config, origem=conversa))
        await primeira_chegou.wait()
        segunda = asyncio.create_task(service.embeddings(["b"], "search_document", config, origem=conversa))
        await asyncio.sleep(0)
        liberar.set()
        await primeira
        with pytest.raises(indice.TetoDeCusto, match="diario"):
            await segunda
    assert chamadas == [["a"]]


@pytest.mark.asyncio
async def test_trabalho_de_fundo_nao_esgota_nem_atrasa_a_busca_do_turno():
    """fai_20261207_v9x5: arquivos, gravação e busca somavam no mesmo teto e esperavam na mesma
    trava. Com o teto no fim, a busca do turno ficava sem vetor até a meia-noite."""
    dono = uuid4()
    liberar = asyncio.Event()
    chamadas = []

    async def provedor(request):
        corpo = json.loads(request.content)
        chamadas.append(corpo["input"][0])
        if corpo["input"] == ["arquivo"]:
            await liberar.wait()
        return _ok(corpo, custo=0.0000015)

    livro = LivroEmMemoria()
    teto = 0.000003  # cabe uma chamada de cada origem: a reserva de "conversa" é 1,92e-6
    config = IndiceDeContexto(
        dimensoes=1, contas=[dono], teto_usd_dia=teto, teto_busca_usd_dia=teto, arquivo_teto_usd_dia=teto,
    )
    async with _servico(provedor, livro=livro) as service:
        await service.embeddings(["conversa"], "search_document", config, origem=indice.ORIGEM_CONVERSAS)
        with pytest.raises(indice.TetoDeCusto, match="diario"):
            await service.embeddings(["outra"], "search_document", config, origem=indice.ORIGEM_CONVERSAS)
        arquivo = asyncio.create_task(
            service.embeddings(["arquivo"], "search_document", config, origem=indice.ORIGEM_ARQUIVOS),
        )
        while "arquivo" not in chamadas:
            await asyncio.sleep(0)
        # O arquivo ainda está no provedor e o teto das conversas acabou: a busca passa.
        assert await asyncio.wait_for(service.embeddings_de_busca(["pergunta"], dono, config), 1) == [[1.0]]
        liberar.set()
        await arquivo
        with pytest.raises(indice.TetoDeCusto, match="arquivos"):
            await service.embeddings(["mais"], "search_document", config, origem=indice.ORIGEM_ARQUIVOS)
    assert [o for o, _, _ in livro.registros] == ["diario", "busca", "arquivos"]


def test_versao_de_leitura_e_arquivo_so_muda_com_o_que_fica_gravado():
    """fai_20261207_fqkg: linha com outra versão sai da busca e é paga de novo."""
    base = IndiceDeContexto()
    so_mensagens = base.model_copy(update={"max_trechos": 3, "user_min_chars": 500, "assistant_min_chars": 1})
    limites = base.model_copy(update={
        "teto_usd_dia": 1.0, "arquivo_teto_usd_dia": 1.0, "arquivo_max_mb": 1, "arquivo_max_chars": 10,
        "arquivo_extracao_prazo_s": 1.0, "teto_busca_usd_dia": 1.0,
    })
    for outra in (so_mensagens, limites):
        assert indice._versao_leitura(outra) == indice._versao_leitura(base)
        assert indice._versao_arquivo(outra) == indice._versao_arquivo(base)
    assert indice._versao(so_mensagens) != indice._versao(base)
    assert indice._limites_arquivo(limites) != indice._limites_arquivo(base)
    trecho = base.model_copy(update={"trecho_chars": 400})
    assert indice._versao_leitura(trecho) != indice._versao_leitura(base)
    assert indice._versao_arquivo(trecho) != indice._versao_arquivo(base)
