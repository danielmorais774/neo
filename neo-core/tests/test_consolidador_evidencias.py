from datetime import datetime
from uuid import uuid4

import pytest

from core.memory.consolidador import Evidencia, consolidar, janela_do_acerto, selecionar_evidencias
from core.memory.indice_prompt import ContextoDoIndice
from db.models.user_preference import UserPreference
from shared.types import MemorySearchResult
from shared.ajustes import Ajustes, ConsolidadorDeEvidencias, Preferencias
from tests.test_context_selector import _make_decision, _make_selector


def test_deduplica_e_repoe_vaga_sem_perder_preferencia_ou_inventar_evidencia():
    candidatos = [
        Evidencia("conversas", "m1", "O código é BX-42.", itens=frozenset({1}), mensagem_id="m1"),
        Evidencia("arquivos", "arq", "O código é BX-42.", itens=frozenset({1})),
        Evidencia("conversas", "m1.2", "O lote chegou.", mensagem_id="m1"),
        Evidencia("leituras", "grande", "palavra " * 100),
        Evidencia("caderno", "n1", "Pedido entregue."),
        Evidencia("preferencias", "p1", "Use tabelas."),
    ]
    diario = consolidar(candidatos, itens_pedidos=(1, 2), orcamento=23, contar_tokens=lambda t: len(t.split()))

    assert [e["id"] for e in diario["incluidos"]] == ["p1", "m1", "n1"]
    assert {e["id"]: e["motivo"] for e in diario["descartados"]} == {
        "arq": "mesmo_trecho", "m1.2": "mesma_mensagem", "grande": "orcamento",
    }
    assert diario["avisos"] == [{"item": 2, "motivo": "sem_evidencia_selecionada"}]
    assert "BX-42" not in str(diario)
    assert "Use tabelas" not in str(diario)


def test_preserva_os_dois_valores_datados_e_remove_fato_repetido():
    candidatos = [
        Evidencia("pks", "pksA", "Status: pronto", datetime(2026, 12, 1), fato=("proj/status", "pronto")),
        Evidencia("leituras", "docA", "O projeto já está pronto.", fato=("proj/status", "pronto")),
        Evidencia("arquivos", "docB", "Status: aberto", datetime(2026, 12, 2), fato=("proj/status", "aberto")),
    ]
    diario = consolidar(candidatos, itens_pedidos=(), orcamento=500, contar_tokens=len)

    assert [(e["id"], e["data"][:10], e["motivo"]) for e in diario["incluidos"]] == [
        ("pksA", "2026-12-01", "divergencia"), ("docB", "2026-12-02", "divergencia"),
    ]
    assert [e["motivo"] for e in diario["descartados"]] == ["mesmo_fato"]


@pytest.mark.asyncio
async def test_seletor_em_sombra_preserva_prompt_e_registra_preferencia(monkeypatch):
    dono = uuid4()
    config = Ajustes(
        preferencias=Preferencias(por_item=True, contas=[dono], chaves_gerais=["estilo/saudacao"]),
    )
    monkeypatch.setattr("core.agent.context_selector.ajustes", lambda: config)
    seletor = _make_selector()
    pref = UserPreference(category="estilo", key="saudacao", value="Cumprimente em português.")

    async def buscar(**kwargs):
        return "", [pref], {"candidates": [{"score": 1.0}]}, "O projeto fica na sala azul."

    monkeypatch.setattr(seletor, "_fetch_parallel", buscar)
    diario = []
    args = dict(
        user_message="O que falamos sobre o projeto?",
        user_id=dono, decision=_make_decision(), system_context=None, recovered_context=[],
        contexto_indice=ContextoDoIndice(
            "", {}, evidencias=(
                Evidencia("conversas", "m1", "O projeto fica na sala azul.", itens=frozenset({1})),
            ), itens_pedidos=(1, 2),
        ),
        diario_consolidador=diario.append,
    )
    prompt_controle, _ = await seletor.build_prompt(**args)
    assert diario == []

    config = config.model_copy(update={
        "consolidador": ConsolidadorDeEvidencias(modo="sombra", contas=[dono]),
    })
    prompt_sombra, _ = await seletor.build_prompt(**args)
    assert prompt_controle == prompt_sombra
    assert "Cumprimente em português" in prompt_sombra
    # O PKS entra como bloco nativo, depois das preferências, e não como citação.
    assert [(e["origem"], e["motivo"]) for e in diario[0]["incluidos"]] == [
        ("preferencias", "preservado"), ("pks", "preservado"), ("conversas", "selecionado"),
    ]
    assert diario[0]["descartados"] == []
    assert diario[0]["avisos"][0]["item"] == 2

    def falhar(*args, **kwargs):
        raise ValueError("falha simulada")

    monkeypatch.setattr("core.agent.context_selector.selecionar_evidencias", falhar)
    prompt_fallback, _ = await seletor.build_prompt(**args)
    assert prompt_fallback == prompt_controle
    assert diario[-1]["status"] == "erro"


@pytest.mark.asyncio
async def test_ligado_substitui_blocos_e_exibe_lacuna_identificavel(monkeypatch):
    dono = uuid4()
    config = Ajustes(
        consolidador=ConsolidadorDeEvidencias(modo="ligado", contas=[dono]),
        preferencias=Preferencias(por_item=True, contas=[dono], chaves_gerais=["estilo/saida"]),
    )
    monkeypatch.setattr("core.agent.context_selector.ajustes", lambda: config)
    seletor = _make_selector()
    pref = UserPreference(category="estilo", key="saida", value="Use tabelas.")
    evidencia = "A válvula BX-42 custa R$ 123,91."
    fato_pks = "- oficina: Rua das Flores, 12"

    async def buscar(**kwargs):
        return "", [pref], {"candidates": [{"score": 1.0}]}, fato_pks

    monkeypatch.setattr(seletor, "_fetch_parallel", buscar)
    diario = []
    contexto = ContextoDoIndice(
        "Texto antigo do índice", {}, evidencias=(
            Evidencia("conversas", "m1", evidencia, itens=frozenset({1}), escopo="outra conversa"),
        ), itens_pedidos=(1, 2), nomes_itens=("Preço da BX-42", "Endereço do laudo"),
    )
    kwargs = dict(
        user_message="Qual era o preço e onde está o laudo?", user_id=dono,
        decision=_make_decision(), system_context="Sistema do teste", recovered_context=[],
        contexto_indice=contexto, diario_consolidador=diario.append,
    )
    prompt, rastros = await seletor.build_prompt(**kwargs)
    assert prompt.count(evidencia) == 1
    assert "## Preferências do Usuário" in prompt and "Use tabelas." in prompt
    # PKS continua bloco nativo, antes das citações e sem a moldura de citação.
    assert prompt.count(fato_pks) == 1 and f"> {fato_pks}" not in prompt
    assert prompt.index("## Conhecimento do Usuário") < prompt.index("## Evidências recuperadas")
    assert "Sistema do teste" in prompt
    assert "outra conversa" in prompt
    assert "item 2" in prompt and "> Endereço do laudo" in prompt
    assert any(c.source == "consolidador" and c.included for c in rastros)
    assert diario[-1]["aplicado"] is True

    kwargs["contexto_indice"] = ContextoDoIndice("amostra fora de sincronia", {})
    fallback, rastros = await seletor.build_prompt(**kwargs)
    assert "Conhecimento do Usuário" in fallback
    assert not any(c.source == "consolidador" for c in rastros)
    assert diario[-1]["status"] == "amostra_incompleta"


def test_bloco_preservado_grande_nao_estoura_nem_expulsa_as_citacoes():
    """PKS grande já veio cortado pela camada dele: entra inteiro e as citações
    ficam com o orçamento inteiro por cima (tsk_20261206_y3qd)."""
    pks = Evidencia("pks", "user_knowledge", "## Conhecimento do Usuário\n" + "fato " * 500, preservar=True)
    conversas = [
        Evidencia("conversas", f"m{i}", f"Trecho {i} " + "palavra " * 20, mensagem_id=f"m{i}") for i in range(5)
    ]
    selecao = selecionar_evidencias(
        [*conversas, pks], itens_pedidos=(), orcamento=60, contar_tokens=lambda t: len(t.split()),
    )

    assert selecao.evidencias[0] is pks
    incluidos = {e["id"]: e["motivo"] for e in selecao.diario["incluidos"]}
    assert incluidos["user_knowledge"] == "preservado"
    assert [i for i, m in incluidos.items() if m == "selecionado"] == ["m0", "m1"]
    assert {e["motivo"] for e in selecao.diario["descartados"]} == {"orcamento"}
    assert selecao.diario["tokens"] - selecao.diario["tokens_preservados"] <= 60
    assert selecao.diario["limite"] == selecao.diario["tokens_preservados"] + 60


@pytest.mark.asyncio
async def test_ligado_com_pks_grande_mantem_o_bloco_e_corta_so_as_citacoes(monkeypatch):
    dono = uuid4()
    config = Ajustes(consolidador=ConsolidadorDeEvidencias(modo="ligado", contas=[dono], orcamento_tokens=120))
    monkeypatch.setattr("core.agent.context_selector.ajustes", lambda: config)
    seletor = _make_selector(budget_user_pks=900)
    # 400 tokens no contador do teste: dentro da camada do PKS, acima do orçamento das citações.
    pks = "\n".join(f"- campo{i}: valor{i}" for i in range(100))

    async def buscar(**kwargs):
        return "", [], {"candidates": [{"score": 1.0}]}, pks

    monkeypatch.setattr(seletor, "_fetch_parallel", buscar)
    diario = []
    trechos = tuple(
        Evidencia("conversas", f"m{i}", f"Conversa {i}: " + "detalhe " * 15, mensagem_id=f"m{i}")
        for i in range(6)
    )
    prompt, rastros = await seletor.build_prompt(
        user_message="O que eu sei sobre isso?", user_id=dono, decision=_make_decision(),
        system_context=None, recovered_context=[],
        contexto_indice=ContextoDoIndice("Texto antigo do índice", {}, evidencias=trechos),
        diario_consolidador=diario.append,
    )

    assert diario[-1]["aplicado"] is True
    assert pks in prompt and "## Conhecimento do Usuário" in prompt
    assert "Conversa 0:" in prompt
    incluidos = {e["id"]: e["motivo"] for e in diario[-1]["incluidos"]}
    assert incluidos["user_knowledge"] == "preservado"
    assert diario[-1]["descartados"] and all(e["origem"] == "conversas" for e in diario[-1]["descartados"])
    assert diario[-1]["tokens"] - diario[-1]["tokens_preservados"] <= 120


def test_janela_do_acerto_pega_o_trecho_que_casou_e_nao_o_comeco():
    texto = "Começo da conversa sobre outras coisas. " * 20 + "O código do portão da garagem é 4471. " + "fim " * 50
    janela = janela_do_acerto(texto, "qual era o código do portão?", 300)

    assert "4471" in janela
    assert janela.startswith("…") and janela.endswith("…")
    assert len(janela) <= 302
    # Sem nenhum termo em comum, vale o começo, como antes.
    # Sem acerto vai o começo, e o corte também é marcado (fai_20261207_8c8c).
    assert janela_do_acerto(texto, "previsão do tempo", 300) == texto.strip()[:300] + "…"
    assert janela_do_acerto("curto", "qualquer", 300) == "curto"


def test_janela_do_acerto_casa_forma_flexionada_e_prefere_mais_termos():
    texto = (
        "válvula " + "x " * 200 + "Ontem compramos a válvula nova na loja do centro. "
        + "y " * 200 + "Só a loja aparece aqui."
    )
    janela = janela_do_acerto(texto, "onde eu comprei a válvula?", 120)

    assert "compramos a válvula" in janela


@pytest.mark.asyncio
@pytest.mark.parametrize("modo", ["desligado", "ligado"])
async def test_conversa_recuperada_entra_pelo_trecho_que_casou(monkeypatch, modo):
    """O dado depois dos 300 primeiros caracteres chega ao prompt (tsk_20261206_i64p)."""
    dono = uuid4()
    config = Ajustes(consolidador=ConsolidadorDeEvidencias(modo=modo, contas=[dono]))
    monkeypatch.setattr("core.agent.context_selector.ajustes", lambda: config)
    seletor = _make_selector()

    async def buscar(**kwargs):
        return "", [], None, ""

    monkeypatch.setattr(seletor, "_fetch_parallel", buscar)
    lembranca = MemorySearchResult(
        content="Falamos de várias coisas naquele dia. " * 15 + "O código do portão da garagem é 4471.",
        final_score=0.9, message_id=uuid4(), session_id=uuid4(),
    )
    prompt, rastros = await seletor.build_prompt(
        user_message="qual era o código do portão?", user_id=dono, decision=_make_decision(),
        system_context=None, recovered_context=[lembranca], diario_consolidador=[].append,
    )

    assert "4471" in prompt
    assert any(c.source == "consolidador" and c.included for c in rastros) is (modo == "ligado")
