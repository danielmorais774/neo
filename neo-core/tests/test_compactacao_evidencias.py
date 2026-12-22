import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from core.memory.compactacao_evidencias import compactar
from core.memory.consolidador import Evidencia, consolidar
from core.memory.indice_prompt import ContextoDoIndice
from shared.ajustes import Ajustes, CompactacaoDeEvidencias, ConsolidadorDeEvidencias
from tests.test_context_selector import _make_decision, _make_selector


def contar(texto):
    return len(texto.split())


def test_medicao_conta_evidencia_antes_do_corte_e_exclui_preferencias():
    a = Evidencia("conversas", "a", "Amostra " * 30)
    b = Evidencia("pks", "b", "Outra evidência")
    pref = Evidencia("preferencias", "p", "Use o formato solicitado.")
    diario = consolidar(
        [a, b, pref], itens_pedidos=(), orcamento=20, contar_tokens=contar,
        compactacao=CompactacaoDeEvidencias(modo="medir", disparo_tokens=25, alvo_tokens=15),
    )

    medicao = diario["compactacao"]
    assert diario["tokens"] <= 20
    assert medicao["tokens_antes_do_orcamento"] == 40
    assert medicao["excesso_tokens"] == 15
    assert medicao["candidatos"] == 2
    assert medicao["provedor_chamado"] is False


@pytest.mark.asyncio
async def test_disparo_nao_conta_preferencias_nem_chama_modelo_abaixo_do_limite():
    escolher = AsyncMock()
    resumir = AsyncMock()
    pref = Evidencia("preferencias", "p", "Formato " * 100)
    dado = Evidencia("conversas", "1", "O valor é 22.")
    resultado = await compactar(
        [(pref,), (dado,)], pedido="Qual o valor?",
        config=CompactacaoDeEvidencias(disparo_tokens=25, alvo_tokens=10),
        contar_tokens=contar, escolher=escolher, resumir=resumir,
    )
    assert resultado.evidencias == (pref, dado)
    assert resultado.estado == "abaixo_do_disparo"
    escolher.assert_not_awaited()
    resumir.assert_not_awaited()


@pytest.mark.asyncio
async def test_copia_frase_original_e_nao_transfere_cobertura_do_trecho_removido():
    dado = Evidencia(
        "conversas", "1", "A válvula BX-42 custa R$ 123,91. Outra " + "palavra " * 60,
        itens=frozenset({1, 2}),
    )
    escolher = AsyncMock(return_value=[1])
    resumir = AsyncMock()
    resultado = await compactar(
        [(dado,)], pedido="Qual o valor da BX-42?",
        config=CompactacaoDeEvidencias(disparo_tokens=30, alvo_tokens=20),
        contar_tokens=contar, escolher=escolher, resumir=resumir,
    )
    assert resultado.evidencias[0].trecho == "A válvula BX-42 custa R$ 123,91."
    assert resultado.evidencias[0].id == dado.id
    assert not resultado.evidencias[0].itens
    assert resultado.omitidas == 1 and resultado.aviso
    resumir.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("falha", ["id", "prazo"])
async def test_fallback_mantem_divergencia_em_grupo_e_avisa(falha):
    async def escolher(*args):
        if falha == "prazo":
            await asyncio.sleep(1)
        return [True]

    primeira = Evidencia("pks", "a", "Preço antigo 40", fato=("preco", "40"))
    segunda = Evidencia("arquivos", "b", "Preço atual 70", fato=("preco", "70"))
    ruido = Evidencia("conversas", "c", "ruído " * 60)
    resultado = await compactar(
        [(primeira, segunda), (ruido,)], pedido="Quanto custa?",
        config=CompactacaoDeEvidencias(disparo_tokens=30, alvo_tokens=20, prazo_s=0.01),
        contar_tokens=contar, escolher=escolher,
    )
    assert resultado.estado == ("fallback_prazo" if falha == "prazo" else "fallback_falha")
    assert resultado.falha == ({"motivo": "prazo"} if falha == "prazo" else {"motivo": "selecao_invalida"})
    assert resultado.evidencias == (primeira, segunda)
    assert resultado.aviso


@pytest.mark.asyncio
@pytest.mark.parametrize(("codigo", "preco"), [("bx-42", "123,91"), ("bx-42", "123,19"), ("kx-42", "123,91")])
async def test_resumo_mantem_fonte_e_e_rejeitado_quando_muda_dado(codigo, preco):
    pequeno = Evidencia("caderno", "a", "Orçamento chegou.")
    comprido = Evidencia(
        "arquivos", "b", "Registro bx-42 em dados/preco.txt: R$ 123,91. " + "ruído " * 50,
    )
    resumir = AsyncMock(return_value=f"{codigo} dados/preco.txt R$ {preco}.")
    resultado = await compactar(
        [(pequeno,), (comprido,)], pedido="Qual o valor?",
        config=CompactacaoDeEvidencias(disparo_tokens=25, alvo_tokens=20),
        contar_tokens=contar, escolher=AsyncMock(return_value=[1, 2]), resumir=resumir,
    )
    resumir.assert_awaited_once()
    if (codigo, preco) == ("bx-42", "123,91"):
        assert resultado.estado == "resumida"
        assert resultado.evidencias[1].id == comprido.id
        assert resultado.evidencias[1].trecho.startswith("[Resumo]")
    else:
        assert resultado.estado == "extraida"
        assert resultado.evidencias == (pequeno,)


@pytest.mark.asyncio
async def test_sombra_so_chama_em_excesso_e_preserva_o_prompt(monkeypatch):
    dono = uuid4()
    config = Ajustes(
        consolidador=ConsolidadorDeEvidencias(modo="sombra", contas=[dono]),
        compactacao=CompactacaoDeEvidencias(
            modo="medir", provedor="teste", modelo="teste", disparo_tokens=40, alvo_tokens=25,
        ),
    )
    monkeypatch.setattr("core.agent.context_selector.ajustes", lambda: config)
    seletor = _make_selector()
    diario = []
    chamar = AsyncMock(return_value=SimpleNamespace(get_content=lambda: '{"ids":[1]}'))
    llm = SimpleNamespace(get_provider=lambda nome: SimpleNamespace(complete=chamar))
    seletor._llm_compactacao = llm
    contexto = ContextoDoIndice("", {}, evidencias=(
        Evidencia("conversas", "m1", "O código é BM-91. Outra " + "palavra " * 30),
    ))
    args = dict(
        user_message="Qual é o código?", user_id=dono, decision=_make_decision(),
        system_context=None, recovered_context=[], contexto_indice=contexto,
        diario_consolidador=diario.append,
    )
    controle, _ = await seletor.build_prompt(**args)
    chamar.assert_not_awaited()
    assert diario[-1]["compactacao"]["excesso_tokens"] > 0

    sombra = config.compactacao.model_copy(update={"modo": "sombra"})
    config = config.model_copy(update={"compactacao": sombra})
    prompt, _ = await seletor.build_prompt(**args)
    chamar.assert_awaited_once()
    assert controle == prompt
    assert diario[-1]["compactacao"]["estado"] == "extraida"
    assert diario[-1]["compactacao"]["provedor_chamado"] is True
    assert diario[-1]["compactacao"]["pre_cortada"] is False
    assert diario[-1]["compactacao"]["tokens_enviados"] > 0
    assert "falha" not in diario[-1]["compactacao"]

    config = config.model_copy(update={
        "consolidador": config.consolidador.model_copy(update={"modo": "ligado"}),
        "compactacao": sombra.model_copy(update={"modo": "ligado", "alvo_tokens": 35}),
    })
    prompt_ligado, _ = await seletor.build_prompt(**args)
    assert chamar.await_count == 2
    assert prompt_ligado.count("O código é BM-91.") == 1
    assert "Outra palavra" not in prompt_ligado
    assert "ficou de fora" in prompt_ligado
    assert diario[-1]["aplicado"] is True


@pytest.mark.asyncio
async def test_aviso_depois_da_extracao_diz_parcial_e_nao_ausente():
    """A frase do item pode ter saído: o aviso não pode afirmar que não há evidência (tsk_20261206_hi8b)."""
    from core.agent.context_selector import montar_evidencias

    dado = Evidencia(
        "conversas", "1", "A válvula BX-42 custa R$ 123,91. Outra " + "palavra " * 60,
        itens=frozenset({1}),
    )
    resultado = await compactar(
        [(dado,)], pedido="Qual o valor da BX-42?",
        config=CompactacaoDeEvidencias(disparo_tokens=30, alvo_tokens=20),
        contar_tokens=contar, escolher=AsyncMock(return_value=[1]),
    )
    texto = montar_evidencias(resultado.evidencias, itens=(1, 2), nomes=("Preço", "Laudo"))
    assert "Evidência parcial para o item 1" in texto
    assert "insuficiente nos resultados recuperados para o item 1" not in texto
    assert "insuficiente nos resultados recuperados para o item 2" in texto
    diario = consolidar(
        resultado.evidencias, itens_pedidos=(1, 2), orcamento=500, contar_tokens=contar,
    )
    assert {a["item"]: a["motivo"] for a in diario["avisos"]} == {
        1: "evidencia_parcial", 2: "sem_evidencia_selecionada",
    }


@pytest.mark.asyncio
async def test_chamada_ao_modelo_fixa_provedor_e_preco_maximo():
    from core.memory.compactacao_evidencias import resumidor_do_modelo, seletor_do_modelo

    chamar = AsyncMock(return_value=SimpleNamespace(
        get_content=lambda: '{"ids":[1]}', finish_reason=lambda: "stop",
    ))
    llm = SimpleNamespace(get_provider=lambda nome: SimpleNamespace(complete=chamar))
    config = CompactacaoDeEvidencias(modo="sombra", provedor="openrouter", modelo="google/x")
    await seletor_do_modelo(llm, config)("pedido", ("a",))
    await resumidor_do_modelo(llm, config)("pedido", "trecho")

    for chamada in chamar.await_args_list:
        pin = chamada.kwargs["extra_body"]["provider"]
        assert pin["only"] == ["google-ai-studio", "google-vertex"]
        assert pin["max_price"] == {"prompt": 0.30, "completion": 1.60}

    chamar.reset_mock()
    outro = config.model_copy(update={"provedor": "groq"})
    await seletor_do_modelo(llm, outro)("pedido", ("a",))
    assert "extra_body" not in chamar.await_args.kwargs


@pytest.mark.asyncio
@pytest.mark.parametrize(("resumo", "aceito"), [
    ("A válvula BX-42 não custa R$ 123,91.", False),
    ("A válvula BX-42 custa R$ 123,91.", False),   # nenhuma negação a menos, mas é igual ao original: sem ganho
    ("BX-42: R$ 123,91, sem desconto.", False),
    ("BX-42 nunca foi barata: R$ 123,91.", True),
])
async def test_resumo_que_perde_ou_cria_negacao_e_rejeitado(resumo, aceito):
    pequeno = Evidencia("caderno", "a", "Orçamento chegou.")
    original = "Registro: a válvula BX-42 nunca foi barata, R$ 123,91. " + "ruído " * 50
    comprido = Evidencia("arquivos", "b", original)
    resultado = await compactar(
        [(pequeno,), (comprido,)], pedido="Qual o valor?",
        config=CompactacaoDeEvidencias(disparo_tokens=25, alvo_tokens=20),
        contar_tokens=contar, escolher=AsyncMock(return_value=[1, 2]),
        resumir=AsyncMock(return_value=resumo),
    )
    assert (resultado.estado == "resumida") is aceito


@pytest.mark.asyncio
async def test_auditoria_distingue_selecoes_com_as_mesmas_contagens():
    """Duas escolhas com o mesmo estado e tokens abrem lacunas diferentes: o diário tem que dizer qual
    (tsk_20261206_ps5g). Sem texto, só ids, frases e itens."""
    a = Evidencia("conversas", "a", "A caixa é azul. Fica na sala.", itens=frozenset({1}))
    b = Evidencia("conversas", "b", "O laudo está no cofre. Foi assinado.", itens=frozenset({2}))
    ruido = Evidencia("conversas", "c", "ruído " * 60)
    config = CompactacaoDeEvidencias(disparo_tokens=30, alvo_tokens=20)

    async def com(ids):
        return await compactar(
            [(a,), (b,), (ruido,)], pedido="p", config=config, contar_tokens=contar,
            escolher=AsyncMock(return_value=ids),
        )

    so_a, so_b = await com([1]), await com([4])  # 1-2: a · 3-4: b · 5: ruído
    assert (so_a.estado, so_a.omitidas) == (so_b.estado, so_b.omitidas)
    assert so_a.auditoria["fontes"][0]["frases"] == [1] and so_a.auditoria["fontes"][1]["estado"] == "fora"
    assert so_a.auditoria["fontes"][0]["estado"] == "parcial"
    assert so_b.auditoria["fontes"][1]["frases"] == [2]
    # A frase escolhida de cada fonte não cobre o item: parcial, nunca "coberto".
    assert so_a.auditoria["candidata"]["parciais"] == [1] and so_a.auditoria["candidata"]["perdidos"] == [2]
    assert so_b.auditoria["candidata"]["parciais"] == [2] and so_b.auditoria["candidata"]["perdidos"] == [1]
    assert "caixa" not in str(so_a.auditoria)
    # O ranking puro, no mesmo orçamento, mantém fontes inteiras na ordem e nunca o ruído.
    ranking = so_a.auditoria["ranking_puro"]
    assert ranking["fontes"][0] == "a" and "c" not in ranking["fontes"]
    assert 1 in ranking["cobertos"] and 2 in ranking["cobertos"] + ranking["perdidos"]


def _fontes(n, palavras=10):
    """Fontes de ``palavras`` palavras: com a moldura de citar(), 4 tokens a mais cada."""
    return [(Evidencia("conversas", str(i), f"fonte{i} " + "palavra " * (palavras - 1)),) for i in range(n)]


@pytest.mark.asyncio
async def test_acima_do_teto_chama_o_modelo_com_as_fontes_do_ranking_que_cabem():
    """O teto limita o que vai ao modelo, não decide se ele é chamado (fai_20261206_mpsu)."""
    grupos = _fontes(6)  # 14 tokens cada: 84 no total
    escolher = AsyncMock(return_value=[2])
    resultado = await compactar(
        grupos, pedido="p",
        config=CompactacaoDeEvidencias(disparo_tokens=30, alvo_tokens=20, max_entrada_tokens=50),
        contar_tokens=contar, escolher=escolher,
    )
    # 50 - 1 do pedido = 49: cabem as 3 primeiras do ranking (42 tokens).
    unidades = escolher.await_args.args[1]
    assert len(unidades) == 3 and unidades[0].startswith("fonte0")
    assert resultado.estado == "extraida"
    assert resultado.evidencias == grupos[1]
    assert (resultado.pre_cortada, resultado.tokens_enviados, resultado.tokens_antes) == (True, 42, 84)
    assert resultado.falha is None
    fontes = resultado.auditoria["fontes"]
    assert [f["enviada"] for f in fontes] == [True, True, True, False, False, False]
    assert fontes[1]["estado"] == "inteiro" and fontes[4]["total_frases"] is None


@pytest.mark.asyncio
async def test_sem_fonte_que_caiba_no_teto_nao_chama_o_modelo():
    escolher = AsyncMock()
    resultado = await compactar(
        _fontes(1, palavras=60), pedido="p",
        config=CompactacaoDeEvidencias(disparo_tokens=30, alvo_tokens=20, max_entrada_tokens=50),
        contar_tokens=contar, escolher=escolher,
    )
    assert resultado.estado == "fallback_teto_entrada"
    assert resultado.pre_cortada is True
    escolher.assert_not_awaited()


class _ErroHttp(Exception):
    """Imita o APIStatusError do SDK da OpenAI: status e corpo do erro."""

    def __init__(self):
        super().__init__("Error code: 400")
        self.status_code = 400
        self.body = {"message": "openrouter/google/x is not a valid model ID", "code": 400}


async def _erro_do_provedor(*args):
    from shared.exceptions import LLMProviderError

    try:
        raise _ErroHttp()
    except _ErroHttp as erro:
        try:
            raise LLMProviderError("Erro na completion OpenAI") from erro
        except LLMProviderError as embrulho:
            raise LLMProviderError("Erro na completion OpenRouter") from embrulho


async def _erro_do_codigo(*args):
    raise TypeError("argumento inesperado")


def _llm_respondendo(conteudo):
    resposta = SimpleNamespace(get_content=lambda: conteudo, finish_reason=lambda: "stop")
    return SimpleNamespace(get_provider=lambda nome: SimpleNamespace(complete=AsyncMock(return_value=resposta)))


@pytest.mark.asyncio
@pytest.mark.parametrize(("caso", "esperado"), [
    ("provedor", {"motivo": "infra", "tipo": "_ErroHttp", "status": 400,
                  "mensagem": "openrouter/google/x is not a valid model ID"}),
    ("codigo", {"motivo": "interno", "tipo": "TypeError"}),
    ("nao_json", {"motivo": "selecao_invalida"}),
    ("nao_cabe", {"motivo": "sem_evidencia_no_orcamento"}),
])
async def test_fallback_diz_por_que_falhou(caso, esperado):
    """O estado fallback_falha juntava erro de infraestrutura, seleção ruim e defeito (fai_20261206_2m2d)."""
    from core.memory.compactacao_evidencias import seletor_do_modelo

    config = CompactacaoDeEvidencias(disparo_tokens=30, alvo_tokens=20, provedor="openrouter", modelo="google/x")
    escolher = {
        "provedor": _erro_do_provedor,
        "codigo": _erro_do_codigo,
        "nao_json": seletor_do_modelo(_llm_respondendo("Claro! As citações são 1 e 2."), config),
        "nao_cabe": AsyncMock(return_value=[1]),
    }[caso]
    grupos = _fontes(1, palavras=60) if caso == "nao_cabe" else _fontes(3)
    resultado = await compactar(grupos, pedido="p", config=config, contar_tokens=contar, escolher=escolher)
    assert resultado.estado == "fallback_falha"
    assert resultado.falha == esperado
