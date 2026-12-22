from datetime import date, datetime
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from core.memory.indice_sombra import buscar_em_sombra
from modules.desktop.ai_service import AIService
from shared.ajustes import IndiceDeContexto
from shared.types import RotuloIndice


def trecho(id_, sessao, texto):
    return {"mensagem_id": id_, "session_id": sessao, "posicao": 0,
            "data": datetime(2026, 12, 4), "trecho": texto}


@pytest.mark.asyncio
async def test_termo_exato_fora_da_atual_entra_mesmo_com_limite_prepublicacao():
    sessao, dono = uuid4(), uuid4()
    outra = uuid4()
    indice = Mock()
    indice.embeddings_de_busca = AsyncMock(return_value=[[0.1], [0.2]])
    indice.buscar_vetor = AsyncMock(side_effect=[
        [trecho("ruido", sessao, "BX-910")], [],
        [trecho("certo", outra, "É uma válvula BX-91")], [],
    ])
    indice.buscar_por_palavra = AsyncMock(side_effect=[[], [trecho("certo", outra, "É uma válvula BX-91")]])
    resultado = await buscar_em_sombra(
        indice, original="e aquela válvula?", dono=dono, sessao=sessao,
        config=IndiceDeContexto(contas=[dono], busca_sombra_limite=1),
        rotulo=RotuloIndice(nivel="N2", passado="outra", consulta="Códigos da válvula BX-91",
                           fontes=["conversas"], termos_exatos=["BX-91"]),
    )
    indice.embeddings_de_busca.assert_awaited_once()
    assert resultado["aneis"] == {"atual": 1, "outras": 1}
    assert resultado["selecionados"] == [{"mensagem": "certo", "sessao": str(outra), "posicao": 0}]


@pytest.mark.asyncio
async def test_embedding_indisponivel_preserva_palavra_e_escopo_atual():
    sessao, dono = uuid4(), uuid4()
    indice = Mock()
    indice.embeddings_de_busca = AsyncMock(side_effect=TimeoutError)
    indice.buscar_vetor = AsyncMock()
    indice.buscar_por_palavra = AsyncMock(return_value=[trecho("um", sessao, "BX-91")])
    resultado = await buscar_em_sombra(
        indice, original="Qual a BX-91?", dono=dono, sessao=sessao,
        config=IndiceDeContexto(contas=[dono]),
        rotulo=RotuloIndice(nivel="N1", passado="atual", fontes=["conversas"], termos_exatos=["BX-91"]),
    )
    assert resultado["status"] == "degradado"
    assert resultado["aneis"] == {"atual": 1}
    indice.buscar_vetor.assert_not_awaited()
    assert indice.buscar_por_palavra.await_args.kwargs["sessao"] == sessao


@pytest.mark.asyncio
async def test_sem_rotulo_e_fonte_fora_das_conversas_nao_disparam_embeddings():
    indice = Mock()
    indice.embeddings_de_busca = AsyncMock()
    dono = uuid4()
    kwargs = dict(original="as fotos", dono=dono, sessao=uuid4(), config=IndiceDeContexto(contas=[dono]))
    assert (await buscar_em_sombra(indice, rotulo=None, **kwargs))["status"] == "sem_rotulo"
    # Pedido de arquivo é registrado como tal, não como índice que falta.
    for fontes, status in ((["arquivos"], "pedido_de_arquivo"), (["arquivos", "PKS"], "pedido_de_arquivo"),
                           (["PKS"], "so_pks")):
        rotulo = RotuloIndice(nivel="N2", passado="atual", fontes=fontes)
        assert (await buscar_em_sombra(indice, rotulo=rotulo, chat_vazio=True, **kwargs))["status"] == status
    indice.embeddings_de_busca.assert_not_awaited()


def _indice_vazio_na_atual(sessao, outra):
    indice = Mock()
    indice.embeddings_de_busca = AsyncMock(return_value=[[0.1]])
    indice.buscar_vetor = AsyncMock(side_effect=[[], [trecho("certo", outra, "O escudo veio da Wikimedia")]])
    indice.buscar_por_palavra = AsyncMock()
    return indice


@pytest.mark.asyncio
async def test_atual_em_chat_vazio_busca_nas_outras_e_anota():
    sessao, dono, outra = uuid4(), uuid4(), uuid4()
    indice = _indice_vazio_na_atual(sessao, outra)
    resultado = await buscar_em_sombra(
        indice, original="de onde voce pegou o escudo da espanha?", dono=dono, sessao=sessao,
        config=IndiceDeContexto(contas=[dono]), chat_vazio=True,
        rotulo=RotuloIndice(nivel="N1", passado="atual", fontes=["conversas", "arquivos"]),
    )
    assert resultado["status"] == "ok" and resultado["chat_vazio"] is True
    assert resultado["aneis"] == {"atual": 0, "outras": 1}
    assert resultado["correcoes"] == ["atual_em_chat_vazio"]
    assert resultado["selecionados"][0]["mensagem"] == "certo"
    assert indice.buscar_vetor.await_args_list[1].kwargs["exceto_sessao"] == sessao


@pytest.mark.asyncio
async def test_n0_com_outra_busca():
    sessao, dono, outra = uuid4(), uuid4(), uuid4()
    indice = _indice_vazio_na_atual(sessao, outra)
    resultado = await buscar_em_sombra(
        indice, original="você lembra qual foi o último mix que eu te passei?", dono=dono, sessao=sessao,
        config=IndiceDeContexto(contas=[dono]),
        rotulo=RotuloIndice(nivel="N0", passado="outra", fontes=["conversas"], recorte="ultimo"),
    )
    assert resultado["status"] == "ok" and resultado["nivel"] == "N0"
    assert resultado["correcoes"] == ["n0_com_passado"]
    assert resultado["aneis"] == {"atual": 0, "outras": 1}


@pytest.mark.asyncio
async def test_sombra_confere_novamente_o_dono_antes_de_enviar():
    ai = object.__new__(AIService)
    ai.indice_sombra = Mock()
    ai.indice_sombra.embeddings_de_busca = AsyncMock()
    ai.router = Mock()
    ai.router.rotular_indice = AsyncMock()
    dono = uuid4()
    slog = Mock()
    await ai._diario_indice_sombra(
        original="a foto BX-91", user_id=dono, sid=uuid4(), mensagem_id=uuid4(),
        slog=slog, historico=[], data_indice=date(2026, 12, 4),
    )
    ai.router.rotular_indice.assert_not_awaited()
    ai.indice_sombra.embeddings_de_busca.assert_not_awaited()
    slog.log_event.assert_not_called()


def _ai_da_sombra(monkeypatch, dono, rotulo_do_modelo):
    from core.router.intent_router import RotuloDoModelo
    import modules.desktop.ai_service as modulo

    config = IndiceDeContexto(modo="sombra", contas=[dono], busca_sombra_dono=str(dono), rotulo_prazo_s=0.7)
    monkeypatch.setattr(modulo, "ajustes", lambda: Mock(indice=config))
    ai = object.__new__(AIService)
    ai.indice_sombra = Mock()
    ai.indice_sombra.embeddings_de_busca = AsyncMock(return_value=[[0.1]])
    ai.indice_sombra.buscar_vetor = AsyncMock(return_value=[])
    ai.router = Mock()
    ai.router.rotular_indice = AsyncMock(return_value=RotuloDoModelo(*rotulo_do_modelo))
    return ai


@pytest.mark.asyncio
async def test_diario_pede_o_rotulo_com_prazo_depois_da_resposta(monkeypatch):
    dono, sessao = uuid4(), uuid4()
    rotulo = RotuloIndice(nivel="N1", passado="atual", fontes=["conversas"])
    ai = _ai_da_sombra(monkeypatch, dono, (rotulo, "{...}", 812.0, None))
    hist = [{"role": "user", "content": "de onde veio o escudo?"}]
    slog = Mock()
    await ai._diario_indice_sombra(
        original="de onde veio o escudo?", user_id=dono, sid=sessao, mensagem_id=None, slog=slog,
        historico=hist, data_indice=date(2026, 12, 4), chat_vazio=True,
    )
    ai.router.rotular_indice.assert_awaited_once_with(
        "de onde veio o escudo?", hist, date(2026, 12, 4), prazo_s=0.7,
    )
    registro = slog.log_event.call_args.args[1]
    assert registro["rotulo_ms"] == 812.0 and "rotulo_falha" not in registro
    assert registro["status"] == "ok" and registro["correcoes"] == ["atual_em_chat_vazio"]


@pytest.mark.asyncio
async def test_diario_registra_por_que_ficou_sem_rotulo(monkeypatch):
    dono = uuid4()
    ai = _ai_da_sombra(monkeypatch, dono, (None, "não é json", 95.0, "invalido"))
    slog = Mock()
    await ai._diario_indice_sombra(
        original="oi", user_id=dono, sid=uuid4(), mensagem_id=None, slog=slog,
        historico=[], data_indice=date(2026, 12, 4),
    )
    registro = slog.log_event.call_args.args[1]
    assert (registro["status"], registro["rotulo_falha"], registro["rotulo_bruto"]) == (
        "sem_rotulo", "invalido", "não é json",
    )
    ai.indice_sombra.embeddings_de_busca.assert_not_awaited()


@pytest.mark.asyncio
async def test_diario_da_rota_sem_classificador_nao_chama_o_modelo(monkeypatch):
    dono = uuid4()
    ai = _ai_da_sombra(monkeypatch, dono, (None, "", 0.0, "prazo"))
    slog = Mock()
    await ai._diario_indice_sombra(
        original="pode rodar", user_id=dono, sid=uuid4(), mensagem_id=None, slog=slog,
        motivo="rota_sem_classificador",
    )
    registro = slog.log_event.call_args.args[1]
    assert (registro["status"], registro["motivo"]) == ("sem_rotulo", "rota_sem_classificador")
    ai.router.rotular_indice.assert_not_awaited()


@pytest.mark.asyncio
async def test_sombra_nao_envia_consulta_de_conta_fora_da_lista():
    dono = uuid4()
    indice = Mock()
    indice.embeddings_de_busca = AsyncMock()
    indice.buscar_por_palavra = AsyncMock()
    resultado = await buscar_em_sombra(
        indice, original="Era a BX-91?", dono=dono, sessao=uuid4(),
        config=IndiceDeContexto(modo="sombra", busca_sombra_dono=str(dono)),
        rotulo=RotuloIndice(nivel="N1", passado="atual", fontes=["conversas"], termos_exatos=["BX-91"]),
    )
    assert resultado["status"] == "conta_nao_autorizada"
    indice.embeddings_de_busca.assert_not_awaited()
    indice.buscar_por_palavra.assert_not_awaited()
