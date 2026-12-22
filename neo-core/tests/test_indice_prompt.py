import asyncio
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from core.memory.indice_prompt import buscar_para_prompt
from core.router.intent_router import RotuloDoModelo
from modules.desktop.ai_service import AIService
from shared.ajustes import Ajustes, IndiceDeContexto, Preferencias
from shared.types import IntentType, RotuloIndice, RoutingDecision


def trecho(mensagem, sessao, texto):
    return {
        "mensagem_id": mensagem, "session_id": sessao, "trecho": texto,
        "data": datetime(2026, 12, 5, 2), "posicao": 0,
    }


def indice_simulado():
    indice = Mock()
    indice.embeddings_de_busca = AsyncMock(return_value=[[0.1]])
    indice.buscar_vetor = AsyncMock(return_value=[])
    indice.buscar_por_palavra = AsyncMock(return_value=[])
    return indice


def contar_palavras(texto):
    return len(texto.split())


@pytest.mark.asyncio
async def test_amostra_f8b_preserva_consulta_e_candidatos_apos_o_corte(monkeypatch):
    monkeypatch.setattr("core.memory.indice_sombra.time", SimpleNamespace(monotonic=lambda: 0.0))
    dono, atual = uuid4(), uuid4()
    indice = indice_simulado()
    indice.buscar_vetor.return_value = [
        trecho("primeiro", atual, "A válvula BX-91 é azul."),
        trecho("reserva", atual, "A válvula BX-92 é cinza."),
    ]
    args = dict(
        original="Quais as cores da BX-91 e da BX-92?", dono=dono, sessao=atual,
        config=IndiceDeContexto(contas=[dono], busca_prompt_limite_n1=1),
        contar_tokens=contar_palavras,
        rotulo=RotuloIndice(nivel="N1", passado="atual", fontes=["conversas"]),
    )
    legado = await buscar_para_prompt(indice, **args)
    sombra = await buscar_para_prompt(indice, **args, consolidar_em_sombra=True)

    assert sombra.texto == legado.texto
    assert sombra.diario == legado.diario
    assert not legado.evidencias
    assert [e.mensagem_id for e in sombra.evidencias] == ["primeiro", "reserva"]
    assert all(e.consulta == args["original"] for e in sombra.evidencias)

    indice.buscar_vetor.return_value[-1].pop("posicao")
    degradado = await buscar_para_prompt(indice, **args, consolidar_em_sombra=True)
    assert degradado.texto == legado.texto
    assert degradado.erro_amostra == "KeyError"


@pytest.mark.asyncio
async def test_repoe_a_vaga_depois_dos_limites_da_conversa_e_do_orcamento():
    dono, atual, outra, terceira = (uuid4() for _ in range(4))
    indice = indice_simulado()
    indice.buscar_vetor.side_effect = [[], [
        trecho("primeiro", outra, "Primeiro trecho"),
        trecho("excedente da conversa", outra, "Mais um da mesma conversa"),
        trecho("excedente de tokens", terceira, "texto " * 80),
        trecho("reposto", terceira, "Trecho reposto"),
    ]]
    config = IndiceDeContexto(
        contas=[dono], busca_prompt_limite_n1=2, busca_prompt_por_conversa=1,
        busca_prompt_orcamento_tokens=50,
    )
    resposta = await buscar_para_prompt(
        indice, original="um dado de antes", dono=dono, sessao=atual, config=config,
        contar_tokens=contar_palavras,
        rotulo=RotuloIndice(nivel="N1", passado="outra", fontes=["conversas"]),
    )
    assert [t["mensagem"] for t in resposta.diario["selecionados"]] == ["primeiro", "reposto"]
    assert resposta.diario["descartes"] == {"teto_conversa": 1, "orcamento": 1}
    assert "[04/12/2026 · outra conversa]" in resposta.texto
    assert "> Trecho reposto" in resposta.texto
    assert contar_palavras(resposta.texto) == resposta.diario["tokens"] <= 50


@pytest.mark.asyncio
async def test_termo_faltante_sobe_um_nivel_reutilizando_o_vetor_e_preservando_o_escopo():
    dono, atual = uuid4(), uuid4()
    indice = indice_simulado()
    indice.buscar_vetor.side_effect = [
        [trecho("ruido", atual, "BX-910")],
        [trecho("ruido", atual, "BX-910")],
        [trecho("certo", atual, "A válvula BX-91 é a vermelha")],
    ]
    config = IndiceDeContexto(contas=[dono])
    resposta = await buscar_para_prompt(
        indice, original="e a válvula?", dono=dono, sessao=atual, config=config,
        contar_tokens=contar_palavras,
        rotulo=RotuloIndice(nivel="N1", passado="atual", fontes=["conversas"],
                           consulta="Qual a válvula BX-91?", termos_exatos=["BX-91"]),
    )
    assert [t["nivel"] for t in resposta.diario["tentativas"]] == ["N1", "N2"]
    assert resposta.diario["termos_faltando"] == 0
    assert [c.args[0] for c in indice.embeddings_de_busca.await_args_list] == [
        ["e a válvula?"], ["Qual a válvula BX-91?"],
    ]
    assert all(c.kwargs["sessao"] == atual for c in indice.buscar_vetor.await_args_list)
    assert resposta.diario["selecionados"][0]["mensagem"] == "certo"
    assert "> A válvula BX-91 é a vermelha" in resposta.texto


@pytest.mark.asyncio
async def test_prazo_da_ampliacao_preserva_trecho_sem_palavra_literal(monkeypatch):
    import core.memory.indice_prompt as modulo

    dono, sessao = uuid4(), uuid4()

    async def busca(indice, rota, **kwargs):
        if len(rota.consultas) == 1:
            return [trecho("n1", sessao, "O sedã azul ficou na garagem.")], {"status": "ok"}
        await asyncio.Future()

    monkeypatch.setattr(modulo, "buscar_na_rota", busca)
    contexto = await buscar_para_prompt(
        indice_simulado(), original="Onde ficou o automóvel?", dono=dono, sessao=sessao,
        config=IndiceDeContexto(contas=[dono], busca_prompt_prazo_s=0.05),
        contar_tokens=contar_palavras,
        rotulo=RotuloIndice(nivel="N1", passado="atual", fontes=["conversas"],
                           consulta="Onde estacionaram o automóvel?", termos_exatos=["automóvel"]),
    )
    assert contexto.diario["status"] == "ok"
    assert contexto.diario["termos_faltando"] == 1
    assert contexto.diario["tentativas"][-1] == {"nivel": "N2", "status": "prazo"}
    assert contexto.texto.endswith("> O sedã azul ficou na garagem.")


@pytest.mark.asyncio
async def test_flag_n3_desligada_evitar_variantes_na_subida():
    dono, sessao = uuid4(), uuid4()
    indice = indice_simulado()
    await buscar_para_prompt(
        indice, original="Onde ficou o automóvel?", dono=dono, sessao=sessao,
        config=IndiceDeContexto(contas=[dono], busca_sombra_n3=False),
        contar_tokens=contar_palavras,
        rotulo=RotuloIndice(nivel="N2", passado="atual", fontes=["conversas"],
                           variantes=["sedã", "carro"]),
    )
    indice.embeddings_de_busca.assert_awaited_once()
    assert indice.embeddings_de_busca.await_args.args[0] == ["Onde ficou o automóvel?"]


@pytest.mark.asyncio
async def test_rota_e_rotulo_ativo_iniciam_juntos_com_o_schema_medido():
    ai = object.__new__(AIService)
    rota_iniciada, rotulo_iniciado = asyncio.Event(), asyncio.Event()
    decisao = RoutingDecision(intent=IntentType.DIRECT_RESPONSE)
    rotulo = RotuloDoModelo(RotuloIndice(nivel="N0", passado="nenhuma"), "", 20.0, None)

    async def classificar():
        rota_iniciada.set()
        await asyncio.wait_for(rotulo_iniciado.wait(), 1)
        return decisao

    async def rotular(*args, **kwargs):
        rotulo_iniciado.set()
        await asyncio.wait_for(rota_iniciada.wait(), 1)
        return rotulo

    ai.router = Mock(rotular_indice=AsyncMock(side_effect=rotular))
    dia = date(2026, 12, 5)
    resultado = await ai._classificar_com_rotulo(
        classificar(), original="oi", historico=[], data_indice=dia,
        config=IndiceDeContexto(rotulo_prazo_s=0.7),
    )
    assert resultado[:2] == (decisao, rotulo)
    ai.router.rotular_indice.assert_awaited_once_with("oi", [], dia, prazo_s=0.7, por_partes=False)


@pytest.mark.asyncio
async def test_preview_ativo_com_rotulo_indisponivel_mantem_prompt_sem_memoria_antiga(monkeypatch):
    import modules.desktop.ai_service as modulo

    dono = uuid4()
    config = IndiceDeContexto(modo="ligado", contas=[dono], busca_sombra_dono=str(dono))
    monkeypatch.setattr(modulo, "ajustes", lambda: Ajustes(indice=config))
    ai = object.__new__(AIService)
    ai._contexto_do_sistema = AsyncMock(return_value=(None, {}, False))
    ai.pks = None
    ai.indice_sombra = indice_simulado()
    ai.router = Mock()
    ai.router.classify = AsyncMock(return_value=RoutingDecision(intent=IntentType.DIRECT_RESPONSE))
    ai.router.rotular_indice = AsyncMock(return_value=RotuloDoModelo(None, "", 35.0, "prazo"))
    ai.sessions = Mock(recover_context=AsyncMock())
    ai.context_selector = Mock(build_prompt=AsyncMock(return_value=("Prompt do Neo", [])))
    ai._preview_register = Mock(return_value=None)
    resultado = await ai.preview_prompt(user_id=dono, user_message="Qual foi aquele mix?")
    assert resultado["system_prompt"] == "Prompt do Neo"
    assert ai.router.rotular_indice.await_count == 1
    ai.indice_sombra.embeddings_de_busca.assert_not_awaited()
    ai.sessions.recover_context.assert_not_awaited()


@pytest.mark.asyncio
async def test_preview_recebe_assuntos_da_conta_mesmo_quando_nao_ha_busca(monkeypatch):
    import modules.desktop.ai_service as modulo

    dono = uuid4()
    assunto = "Criar um commit no Git"
    config = Ajustes(
        indice=IndiceDeContexto(modo="ligado", contas=[dono], busca_sombra_dono=str(dono)),
        preferencias=Preferencias(
            por_item=True, contas=[dono], assuntos={assunto: ["tools/git_commit"]},
        ),
    )
    monkeypatch.setattr(modulo, "ajustes", lambda: config)
    ai = object.__new__(AIService)
    ai._contexto_do_sistema = AsyncMock(return_value=(None, {}, False))
    ai.pks = None
    ai.indice_sombra = indice_simulado()
    rotulo = RotuloIndice(
        nivel="N0", passado="nenhuma", assuntos_preferencias=(assunto, "Inventado"),
    )
    ai.router = Mock(
        classify=AsyncMock(return_value=RoutingDecision(intent=IntentType.DIRECT_RESPONSE)),
        rotular_indice=AsyncMock(return_value=RotuloDoModelo(rotulo, "", 35.0, None)),
    )
    ai.context_selector = Mock(build_prompt=AsyncMock(return_value=("Prompt", [])))
    ai._preview_register = Mock(return_value=None)

    await ai.preview_prompt(user_id=dono, user_message="Registre essas mudanças.")

    assert ai.router.rotular_indice.await_args.kwargs["assuntos_preferencias"] == (assunto,)
    assert ai.context_selector.build_prompt.await_args.kwargs["assuntos_preferencias"] == (assunto,)
    ai.indice_sombra.embeddings_de_busca.assert_not_awaited()


@pytest.mark.asyncio
async def test_roteamento_sem_passado_para_antes_do_embedding():
    dono = uuid4()
    indice = indice_simulado()
    resposta = await buscar_para_prompt(
        indice, original="bom dia", dono=dono, sessao=uuid4(), config=IndiceDeContexto(contas=[dono]),
        contar_tokens=contar_palavras, rotulo=RotuloIndice(nivel="N0", passado="nenhuma"),
    )
    assert resposta.texto == "" and resposta.diario["status"] == "sem_busca"
    indice.embeddings_de_busca.assert_not_awaited()


@pytest.mark.asyncio
async def test_pedido_historico_em_ingles_usa_o_recorte_ultimo_em_n1():
    dono, atual, outra = uuid4(), uuid4(), uuid4()
    indice = indice_simulado()
    antigo = trecho("mix-antigo", outra, "North mix")
    novo = trecho("mix-recente", outra, "South mix")
    novo["data"] = datetime(2026, 12, 6, 2)
    indice.buscar_vetor.side_effect = [[], [antigo, novo]]
    resultado = await buscar_para_prompt(
        indice, original="Which mix did I send you last?", dono=dono, sessao=atual,
        config=IndiceDeContexto(contas=[dono], busca_prompt_limite_n1=1),
        contar_tokens=contar_palavras,
        rotulo=RotuloIndice(nivel="N1", passado="outra", fontes=["conversas"], recorte="ultimo"),
    )
    assert resultado.texto.endswith("> South mix")
    assert len(resultado.diario["tentativas"]) == 1


@pytest.mark.asyncio
async def test_parte_sem_evidencia_dispara_consultas_independentes_uma_vez():
    dono, sessao = uuid4(), uuid4()
    indice = indice_simulado()
    valor_a = trecho("a", sessao, "Canal ARC-42 está na primeira página.")
    valor_b = trecho("b", sessao, "Canal SKY-19 está na terceira página.")
    indice.buscar_vetor.return_value = [valor_a]
    indice.buscar_por_palavra.return_value = [valor_a, valor_b]
    indice.embeddings_de_busca.side_effect = lambda consultas, *_: [[0.1]] * len(consultas)
    resultado = await buscar_para_prompt(
        indice, original="Qual a página dos dois canais?", dono=dono, sessao=sessao,
        config=IndiceDeContexto(contas=[dono]), contar_tokens=contar_palavras,
        rotulo=RotuloIndice(
            nivel="N1", passado="atual", fontes=["conversas"],
            partes=[
                {"consulta": "página de ARC-42", "termos_exatos": ["ARC-42"]},
                {"consulta": "página de SKY-19", "termos_exatos": ["SKY-19"]},
            ],
        ),
    )
    assert [t["partes_faltando"] for t in resultado.diario["tentativas"]] == [1, 0]
    assert [t["nivel"] for t in resultado.diario["tentativas"]] == ["N1", "N2"]
    assert indice.embeddings_de_busca.await_args_list[1].args[0] == ["página de ARC-42", "página de SKY-19"]
    assert {r["mensagem"] for r in resultado.diario["selecionados"]} == {"a", "b"}


@pytest.mark.asyncio
async def test_preview_segue_o_caminho_do_turno_e_devolve_o_diario_do_consolidador(monkeypatch):
    """Sem o callback a compactação não roda e a prévia deixa de ser fiel (tsk_20261206_u4je)."""
    import modules.desktop.ai_service as modulo

    dono = uuid4()
    monkeypatch.setattr(modulo, "ajustes", lambda: Ajustes())
    ai = object.__new__(AIService)
    ai._contexto_do_sistema = AsyncMock(return_value=(None, {}, False))
    ai.pks = None
    ai.router = Mock(classify=AsyncMock(return_value=RoutingDecision(intent=IntentType.DIRECT_RESPONSE)))
    ai.sessions = Mock(recover_context=AsyncMock(return_value=[]))

    async def montar(**kwargs):
        kwargs["diario_consolidador"]({"modo": "sombra", "compactacao": {"estado": "extraida", "ms": 812.0}})
        return "Prompt", []

    ai.context_selector = Mock(build_prompt=AsyncMock(side_effect=montar))
    ai._preview_register = Mock(return_value=None)

    resultado = await ai.preview_prompt(user_id=dono, user_message="Qual foi aquele mix?")

    assert resultado["consolidador"]["compactacao"]["estado"] == "extraida"
