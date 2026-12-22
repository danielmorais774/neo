import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from modules.desktop.ai_service import (
    AIService,
    _resposta_com_busca_visual,
    _resultado_suficiente_da_busca,
)
from modules.desktop.busca_visual import (
    contexto_busca_midia,
    desfecho_por_evidencia,
    resultados_por_evidencia,
)

_PASTA = "/Users/usuario/Downloads"
_BUSCA = {"tipo": "imagem", "significado": "gato", "pasta": _PASTA, "recursivo": False}


def _retorno(**dados):
    return {
        "status": "ok", "modo": "significado", "motor": "varredura_local+argus", "parcial": False,
        "escopo": {"pasta": _PASTA, "recursivo": False},
        "cobertura": [{"pasta": "Downloads", "outcome": "completed"}],
        "resultados": [
            {"caminho": f"{_PASTA}/imagens/Gemini_Generated_Image_.png"},
            {"caminho": f"{_PASTA}/imagens/download.png", "evidencia": "nome"},
        ],
        **dados,
    }


def _passo(payload, busca=_BUSCA):
    return {"tool": "buscar_arquivos", "command": "buscar_arquivos", "ok": True,
            "output": json.dumps(payload), "busca_midia": contexto_busca_midia(busca)}


@pytest.mark.parametrize("tipo", ["imagem", "video", "audio"])
def test_metadado_e_evidencia_de_nome_sem_o_assunto_nao_contam(tipo):
    busca = {**_BUSCA, "tipo": tipo}
    payload = _retorno()
    assert resultados_por_evidencia(payload, busca) == []
    assert desfecho_por_evidencia(payload, busca) == "Não consegui conferir pelo conteúdo."


def test_nome_literal_e_rotulado_sem_afirmar_que_conferiu_conteudo():
    busca = {**_BUSCA, "significado": "viagem Gramado Canela"}
    caminho = f"{_PASTA}/foto-viagem-gramado-canela.jpg"
    payload = _retorno(resultados=[{"caminho": caminho, "evidencia": "nome"}])
    passos = [_passo(payload, busca)]
    texto = _resultado_suficiente_da_busca(payload, "acha as fotos da viagem pra Gramado e Canela", passos)
    assert texto.startswith("Encontrei uma imagem cujo nome combina com o que você procura.")
    assert f"`{caminho}`" in texto
    assert texto.endswith("Se quiser, posso conferir visualmente se é a imagem certa.")


def test_assunto_vem_do_pedido_efetivo_e_cobre_literal_dentro_da_imagem():
    assert contexto_busca_midia({"tipo": "imagem", "nome": "gato.jpg"}) is None
    busca = contexto_busca_midia({"tipo": "imagem", "conteudo": "Fatura Enel"})
    item = {"caminho": f"{_PASTA}/print-0001.png", "evidencia": "texto_na_imagem"}
    payload = _retorno(resultados=[item], cobertura_visual={
        "enumeracao_completa": True, "enumeradas": 5, "confirmadas": 1, "descartadas": 4,
    })
    texto = desfecho_por_evidencia(payload, busca)
    assert "Conferi as 5 imagens" in texto
    assert item["caminho"] in texto and "(pelo texto na imagem)" in texto


@pytest.mark.parametrize(("total", "esperado"), [
    (0, "Não há imagens"),
    (5, "Conferi as 5 imagens"),
])
def test_ausencia_global_exige_enumeracao_e_evidencia_completas(total, esperado):
    payload = _retorno(resultados=[], cobertura_visual={
        "enumeracao_completa": True, "enumeradas": total, "confirmadas": 0, "descartadas": total,
    })
    texto = desfecho_por_evidencia(payload, _BUSCA)
    assert texto.startswith(esperado)
    if total:
        assert texto.endswith("e nenhuma mostra gato.")


def test_cobertura_parcial_so_fala_das_imagens_decididas():
    payload = _retorno(resultados=[], parcial=True, cobertura_visual={
        "enumeracao_completa": True, "enumeradas": 5, "verificadas": 4,
        "confirmadas": 0, "descartadas": 2, "inconclusivas": 2, "ilegiveis": 1,
        "motivo": "tempo",
    })
    texto = desfecho_por_evidencia(payload, _BUSCA)
    assert "Conferi 2 de 5 imagens" in texto
    assert "imagens ilegíveis" in texto and "o prazo acabou" in texto
    assert "Nenhuma das conferidas mostra gato." in texto
    assert "nenhuma mostra gato" not in texto
    payload["cobertura_visual"]["enumeracao_completa"] = False
    assert "a listagem da pasta ficou incompleta" in desfecho_por_evidencia(payload, _BUSCA)


@pytest.mark.parametrize("evidencia", ["texto_na_imagem", "visual_local", "visual_modelo"])
def test_evidencia_visual_aceita_foto_de_nome_generico(evidencia):
    item = {"caminho": f"{_PASTA}/IMG_0001.jpg", "evidencia": evidencia}
    assert resultados_por_evidencia(_retorno(resultados=[item]), _BUSCA) == [item]


@pytest.mark.asyncio
async def test_guarda_de_repeticao_ignora_ausencia_inventada_com_resultados_de_metadado():
    async def gravar(*args, **kwargs):
        pass

    async def formatar(*args, **kwargs):
        return "Não encontrei imagens de gato diretamente na raiz."

    svc = object.__new__(AIService)
    svc.sessions = SimpleNamespace(add_message=gravar)
    svc._format_tool_result = formatar
    passos = [_passo(_retorno())]
    respostas = [
        resp async for resp in svc._answer_from_steps(
            uuid4(), "ta nas raiz de downloads", passos, motivo="repetição", slog=None,
        )
    ]
    assert respostas[-1].message == "Não consegui conferir pelo conteúdo."
    assert _resposta_com_busca_visual(await formatar(), passos) == respostas[-1].message


def test_desfecho_usa_a_busca_da_raiz_mais_recente():
    fora = f"{_PASTA}/imagens/gato.png"
    antes = _passo(_retorno(resultados=[{"caminho": fora, "evidencia": "nome"}]))
    depois = _passo(_retorno(resultados=[]))
    assert fora not in _resposta_com_busca_visual(f"Encontrei o arquivo {fora}.", [antes, depois])


@pytest.mark.asyncio
@pytest.mark.parametrize("habilitado", [False, True])
async def test_provedor_visual_respeita_tetos_e_preserva_inconclusivas(habilitado):
    import asyncio

    from modules.desktop.busca_visual import conferir_miniaturas, opcoes_visuais
    from shared.ajustes import BuscaVisual

    config = BuscaVisual(modelo_habilitado=habilitado, modelo_paralelo=2, modelo_max_imagens=4)
    opcoes = opcoes_visuais(config, ["cat"])
    ativas = pico = chamadas = 0
    respostas = iter(['{"corresponde":"sim"}', '{"corresponde":"nao"}', "inválido", '{"corresponde":"nao"}'])

    async def completar(**kwargs):
        nonlocal ativas, pico, chamadas
        chamadas += 1
        ativas += 1
        pico = max(pico, ativas)
        texto = next(respostas)
        await asyncio.sleep(0)
        ativas -= 1
        return SimpleNamespace(get_content=lambda: texto)

    llm = SimpleNamespace(get_provider_for_model=lambda _: SimpleNamespace(complete=completar))
    miniaturas = [
        {"item": {"caminho": f"{_PASTA}/{i}.jpg"}, "jpeg": "/9j/2Q==", "quadro_unico": i == 3}
        for i in range(5)
    ]
    payload = _retorno(resultados=[], cobertura_visual={
        "enumeracao_completa": True, "enumeradas": 5, "inconclusivas": 5,
        "confirmadas": 0, "descartadas": 0,
    })
    medidas = await conferir_miniaturas(payload, miniaturas, _BUSCA, opcoes, config, llm, limite=20)
    cobertura = payload["cobertura_visual"]
    if habilitado:
        assert medidas["enviadas_modelo"] == chamadas == 4
        assert pico == 2
        assert cobertura["confirmadas"] == cobertura["descartadas"] == 1
        assert cobertura["inconclusivas"] == 3
        assert payload["resultados"][0]["evidencia"] == "visual_modelo"
    else:
        assert opcoes["modelo_max_imagens"] == opcoes["miniaturas_max_bytes"] == 0
        assert medidas["enviadas_modelo"] == chamadas == 0
        assert cobertura["inconclusivas"] == 5


def test_resultado_visual_truncado_nao_repassa_bytes():
    from modules.desktop.busca_visual import separar_miniaturas

    assert separar_miniaturas('{"miniaturas":[{"jpeg":"/9j/', visual=True) == (None, None, [])


@pytest.mark.asyncio
async def test_prazo_do_modelo_mantem_as_decisoes_que_ja_chegaram():
    import asyncio

    from modules.desktop.busca_visual import conferir_miniaturas, opcoes_visuais
    from shared.ajustes import BuscaVisual

    config = BuscaVisual(modelo_paralelo=2, modelo_prazo_s=0.05)
    chamadas = 0

    async def completar(**kwargs):
        nonlocal chamadas
        chamadas += 1
        if chamadas == 2:
            await asyncio.Event().wait()
        return SimpleNamespace(get_content=lambda: '{"corresponde":"sim"}')

    llm = SimpleNamespace(get_provider_for_model=lambda _: SimpleNamespace(complete=completar))
    miniaturas = [
        {"item": {"caminho": f"{_PASTA}/{i}.jpg"}, "jpeg": "/9j/2Q=="}
        for i in range(2)
    ]
    payload = _retorno(resultados=[], cobertura_visual={
        "enumeracao_completa": True, "enumeradas": 2, "inconclusivas": 2,
        "confirmadas": 0, "descartadas": 0,
    })
    await conferir_miniaturas(payload, miniaturas, _BUSCA, opcoes_visuais(config, []), config, llm, limite=20)
    assert chamadas == 2
    assert payload["cobertura_visual"]["confirmadas"] == payload["cobertura_visual"]["inconclusivas"] == 1
