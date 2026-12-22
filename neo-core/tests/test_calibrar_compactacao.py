"""Régua F8c: as checagens que impedem gastar chamadas num erro que se repete (fai_20261206_2m2d)."""

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import calibrar_compactacao as regua  # noqa: E402

from shared.ajustes import CompactacaoDeEvidencias  # noqa: E402
from shared.types import Message, MessageRole  # noqa: E402

CONFIG = CompactacaoDeEvidencias(modo="sombra", provedor="openrouter", modelo="google/x")


def _endpoint(tag, entrada, saida, parametros=("response_format",)):
    return {
        "tag": tag, "status": 0, "supported_parameters": list(parametros),
        "pricing": {"prompt": str(entrada / 1e6), "completion": str(saida / 1e6)},
    }


def test_endpoints_elegiveis_seguem_provedor_preco_e_response_format():
    aceitos, recusados = regua.endpoints_elegiveis([
        _endpoint("google-ai-studio", 0.25, 1.50),
        _endpoint("google-vertex/global/flex", 0.125, 0.75),
        _endpoint("google-ai-studio/priority", 0.45, 2.70),
        _endpoint("deepinfra", 0.10, 0.40),
        _endpoint("google-vertex/global", 0.25, 1.50, parametros=()),
    ], CONFIG)
    assert [a["tag"] for a in aceitos] == ["google-ai-studio", "google-vertex/global/flex"]
    assert len(recusados) == 3
    assert any("acima do preço" in r for r in recusados)
    assert any("fora de provedores" in r for r in recusados)
    assert any("sem response_format" in r for r in recusados)


@pytest.mark.parametrize(("provedor", "modelo"), [("openrouter", None), (None, "google/x"), ("groq", "llama")])
def test_config_recusa_par_incompleto_e_provedor_sem_preco_maximo(monkeypatch, provedor, modelo):
    monkeypatch.setattr(regua, "ajustes", lambda: SimpleNamespace(compactacao=CONFIG))
    with pytest.raises(SystemExit):
        regua._config(provedor, modelo)


def test_config_sem_argumentos_usa_o_par_do_neo_toml(monkeypatch):
    monkeypatch.setattr(regua, "ajustes", lambda: SimpleNamespace(compactacao=CONFIG))
    assert (regua._config(None, None).provedor, regua._config(None, None).modelo) == ("openrouter", "google/x")


@pytest.mark.asyncio
@pytest.mark.parametrize("tamanho", ["janela", "acima"])
async def test_cada_caso_chama_o_modelo_com_as_esperadas(tamanho):
    """A bateria de 06/12 não chamou o modelo em 5 de 6 casos: a régua confere antes de gastar."""
    from core.agent.token_counter import TokenCounter

    contar = TokenCounter().count
    pedido, gabarito, distrator = regua.CASOS[0]
    amostra = regua.montar_amostra(0, gabarito, distrator, tamanho)
    unidades, simulado = await regua._o_que_seria_enviado(amostra, pedido, CONFIG, contar)
    assert unidades is not None
    assert all(any(g in u for u in unidades) for g in gabarito)
    assert simulado.pre_cortada is (tamanho == "acima")
    assert simulado.tokens_enviados + contar(pedido) <= CONFIG.max_entrada_tokens


@pytest.mark.asyncio
async def test_gasto_reserva_o_pior_caso_e_acerta_pelo_uso_real():
    uso = SimpleNamespace(model_dump=lambda: {"prompt_tokens": 1000, "completion_tokens": 10})
    resposta = SimpleNamespace(_response=SimpleNamespace(usage=uso, provider="Google AI Studio"))
    provedor = SimpleNamespace(complete=AsyncMock(return_value=resposta))
    medido = regua.ProvedorMedido(provedor, CONFIG, lambda t: len(t.split()), teto_usd=0.01, margem=2.0)
    mensagens = [Message(role=MessageRole.USER, content="palavra " * 500)]

    await medido.complete(messages=mensagens, max_tokens=256, extra_body={"provider": {"only": ["x"]}})
    enviado = provedor.complete.await_args.kwargs["extra_body"]
    assert enviado == {"provider": {"only": ["x"]}, "usage": {"include": True}}
    assert medido.gasto_max_usd == pytest.approx(regua.custo_maximo_usd(1000, 10, CONFIG))
    assert medido.usos[0]["endpoint"] == "Google AI Studio"

    # Sem resposta (prazo), a reserva fica: a chamada pode ter sido cobrada.
    provedor.complete = AsyncMock(side_effect=TimeoutError)
    with pytest.raises(TimeoutError):
        await medido.complete(messages=mensagens, max_tokens=256)
    reserva = regua.custo_maximo_usd(1000, 256, CONFIG)
    assert medido.gasto_max_usd == pytest.approx(regua.custo_maximo_usd(1000, 10, CONFIG) + reserva)

    medido.teto_usd = medido.gasto_max_usd + reserva / 2
    with pytest.raises(regua.TetoDeGasto):
        await medido.complete(messages=mensagens, max_tokens=256)
