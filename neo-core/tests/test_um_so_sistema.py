"""Provedor que só repassa a 1ª mensagem de sistema (9router, rota cx/).

Falha fai_20261205_8p2s: o 9router converte o pedido para o formato Responses e
só a PRIMEIRA mensagem de sistema chega ao modelo. Os avisos da abertura (forma
da resposta final, handoff, arquivos, skills, aviso de continuação do recall) e
as do meio da conversa (registro do turno anterior, bloco "Arquivo de
conversas") sumiam. Medido em 05/12: a regra numa 2ª mensagem de sistema valeu
0 de 3; juntada na primeira, 3 de 3.

O conserto é por provedor (lista `[catalogo].provedores_um_sistema`): a abertura
vira uma mensagem só, e cada sistema do meio vai como mensagem de usuário
marcada como nota do sistema, no lugar em que estava.
"""

import pytest

from shared.types import Message, MessageRole


def _msg(role: MessageRole, texto: str, **kw) -> Message:
    return Message(role=role, content=texto, **kw)


S, U, A = MessageRole.SYSTEM, MessageRole.USER, MessageRole.ASSISTANT


def test_abertura_vira_uma_mensagem_so_e_o_meio_vira_nota():
    from core.llm.openai_provider import _NOTA_DO_SISTEMA, _um_so_sistema

    corpo = [
        {"role": "system", "content": "persona"},
        {"role": "system", "content": "forma da resposta"},
        {"role": "system", "content": ""},
        {"role": "user", "content": "oi"},
        {"role": "assistant", "content": "olá"},
        {"role": "system", "content": "Arquivo de conversas: ..."},
        {"role": "user", "content": "e a página 2?"},
    ]
    saida = _um_so_sistema(corpo)

    assert [m["role"] for m in saida] == ["system", "user", "assistant", "user", "user"]
    assert saida[0]["content"] == "persona\n\nforma da resposta"
    assert saida[3]["content"] == _NOTA_DO_SISTEMA + "Arquivo de conversas: ..."
    # A ordem do resto não muda: a nota fica onde o bloco estava.
    assert saida[4]["content"] == "e a página 2?"
    assert sum(m["role"] == "system" for m in saida) == 1


def test_sem_mensagem_de_sistema_nada_muda():
    from core.llm.openai_provider import _um_so_sistema

    corpo = [{"role": "user", "content": "oi"}, {"role": "assistant", "content": "olá"}]
    assert _um_so_sistema(corpo) == corpo


def test_conteudo_em_partes_vira_texto():
    from core.llm.openai_provider import _um_so_sistema

    corpo = [
        {"role": "system", "content": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]},
        {"role": "system", "content": "c"},
        {"role": "user", "content": [{"type": "text", "text": "foto"},
                                     {"type": "image_url", "image_url": {"url": "data:x"}}]},
    ]
    saida = _um_so_sistema(corpo)
    assert saida[0] == {"role": "system", "content": "a\nb\n\nc"}
    # A mensagem do usuário com imagem passa intacta.
    assert saida[1] is corpo[2]


class _FakeClient:
    def __init__(self):
        self.chamadas: list[dict] = []
        outer = self

        class _Completions:
            async def create(self, **params):
                from openai._models import construct_type
                from openai.types.chat import ChatCompletion

                outer.chamadas.append(params)
                return construct_type(type_=ChatCompletion, value={
                    "id": "x", "object": "chat.completion", "created": 0, "model": "m",
                    "choices": [{"index": 0, "finish_reason": "stop",
                                 "message": {"role": "assistant", "content": "ok"}}],
                })

        class _Chat:
            completions = _Completions()

        self.chat = _Chat()

    def with_options(self, **_):
        return self


def _provedor(nome: str | None):
    from core.llm.compatible_provider import OpenAICompatibleProvider

    prov = OpenAICompatibleProvider.__new__(OpenAICompatibleProvider)
    prov.client = _FakeClient()
    prov.nome_no_catalogo = nome
    return prov


_CONVERSA = [
    _msg(S, "persona"),
    _msg(S, "aviso do recall"),
    _msg(U, "oi"),
    _msg(S, "registro do turno anterior"),
    _msg(U, "continua"),
]


@pytest.mark.asyncio
async def test_9router_recebe_uma_mensagem_de_sistema():
    prov = _provedor("9router")
    await prov.complete(messages=_CONVERSA, model="cx/gpt-6-luna")

    enviadas = prov.client.chamadas[0]["messages"]
    assert [m["role"] for m in enviadas] == ["system", "user", "user", "user"]
    assert "aviso do recall" in enviadas[0]["content"]
    assert "registro do turno anterior" in enviadas[2]["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize("nome", ["openrouter", None])
async def test_outro_provedor_manda_como_esta(nome):
    prov = _provedor(nome)
    await prov.complete(messages=_CONVERSA, model="m")

    enviadas = prov.client.chamadas[0]["messages"]
    assert [m["role"] for m in enviadas] == ["system", "system", "user", "system", "user"]


@pytest.mark.asyncio
async def test_lista_vazia_desliga(monkeypatch):
    from shared import ajustes as mod

    real = mod.ajustes()
    falso = real.model_copy(update={
        "catalogo": real.catalogo.model_copy(update={"provedores_um_sistema": []}),
    })
    monkeypatch.setattr(mod, "ajustes", lambda: falso)

    prov = _provedor("9router")
    await prov.complete(messages=_CONVERSA, model="m")
    assert sum(m["role"] == "system" for m in prov.client.chamadas[0]["messages"]) == 3


def test_roteador_grava_o_nome_do_catalogo_na_instancia(monkeypatch):
    """O nome vem do catálogo: a regra vale para o provedor como ele está cadastrado."""
    from core.llm import router as rmod

    class _Spec:
        name = "9router"
        adapter = "openai_compatible"
        base_url = "http://x/v1"
        default_model = "cx/gpt-6-luna"
        enabled = True

    class _Catalogo:
        provider_by_name = {"9router": _Spec()}

    monkeypatch.setattr(rmod.catalog, "current", lambda: _Catalogo())
    r = rmod.LLMRouter.__new__(rmod.LLMRouter)
    r._providers, r._fingerprints = {}, {}
    monkeypatch.setattr(r, "_resolve_key", lambda spec, keys: "k", raising=False)
    monkeypatch.setattr(r, "_apply_default_model", lambda: None, raising=False)

    r.rebuild({})
    assert r._providers["9router"].nome_no_catalogo == "9router"

    # Instância reaproveitada (mesma chave) também leva o nome.
    r._providers["9router"].nome_no_catalogo = None
    r.rebuild({})
    assert r._providers["9router"].nome_no_catalogo == "9router"


def test_9router_esta_na_lista_do_toml_de_producao():
    """Se alguém esvaziar `[catalogo].provedores_um_sistema`, as notas voltam a sumir."""
    from shared.ajustes import ajustes

    assert "9router" in ajustes().catalogo.provedores_um_sistema


@pytest.mark.asyncio
async def test_retomada_do_cliente_chega_inteira_ao_modelo_na_rota_cx():
    """Sessão 6d398b86: a retomada manda o transcript e a nota DEPOIS da mensagem do usuário.

    No 9router isso sumia (só a 1ª mensagem de sistema chegava), e o modelo buscava o
    anexo de novo. A F0 do plano arquivos-do-pedido mediu: sem as notas, 6 de 6 buscam
    de novo. O formato é o da retomada (`_handle_direct_response`): abertura, usuário,
    sistema do transcript, sistema da nota de retomada.
    """
    from modules.desktop.ai_service import _passo_da_entrega, _render_actuation_steps

    passo = _passo_da_entrega("save_generated_file", {}, {"file_id": "f-1"}, "/Users/d/Desktop/rel.pdf", "saved")
    conversa = [
        _msg(S, "persona"),
        _msg(S, "arquivos desta conversa"),
        _msg(U, "salva a fatura na minha area de trabalho"),
        _msg(S, _render_actuation_steps([passo])),
        _msg(S, "ENTREGUE AGORA: /Users/d/Desktop/rel.pdf."),
    ]
    prov = _provedor("9router")
    await prov.complete(messages=conversa, model="cx/gpt-6-luna")

    enviadas = prov.client.chamadas[0]["messages"]
    assert sum(m["role"] == "system" for m in enviadas) == 1
    assert enviadas[0]["role"] == "system"
    texto_depois = "\n".join(m["content"] for m in enviadas[1:])
    assert "JÁ FEZ" in texto_depois and "rel.pdf" in texto_depois
    assert "ENTREGUE AGORA" in texto_depois
