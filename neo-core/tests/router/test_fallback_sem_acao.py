"""Sem classificador, quem escolhe a ação é o cérebro (fai_20261209_4khj).

Na session-3ae88152 a chave do OpenRouter do classificador estourou o limite
(403 key_limit). O plano B por palavra-chave contou "arquivos" e "downloads" e
despachou um `ls -la "$HOME"` FIXO para um pedido de `shasum`. Como a política do
desktop não confere `$HOME`, o turno parou num card de permissão para um comando
que não respondia nada.

Nos diários de prod, os ramos por palavra-chave erraram assim: WhatsApp 0 de 4,
dados externos 0 de 3, comando fixo 0 de 1. As frases abaixo são as reais. Elas
passam pelo `classify` inteiro com o provedor caindo, nos dois modos que levam ao
plano B: exceção do provedor e resposta sem JSON.
"""

import pytest

from core.router.intent_router import IntentRouter
from shared import IntentType

from tests.router.test_classifier_truncation import (
    FakeLLMRouter,
    FakeProvider,
    FakeRegistry,
    FakeResponse,
)

_FRASES_DE_PROD = [
    # → `ls -la "$HOME"` (session-3ae88152)
    "na pasta ~/Downloads/documents, roda o shasum -a 256 nos tres guias de pro labore "
    "usando so os nomes dos arquivos, sem o caminho completo, e me diz se sao iguais",
    # → skill de WhatsApp
    "me gera um prompt para eu mandar para o claude code analisar e corrigir esse caso",
    "faz um relatorio da minha finança e envia para o meu email pessoal",
    "cria um arquivo xlss e envia ele por email",
    # → busca na web
    "abre o mercadolivre e pesquisa por cripador de rg45",
    "Qual a temperatura do ar-condicionado?",
    # → skill da casa, direto e sem a trava do imperativo
    "Desliga a luz.",
    "liga o meu ar condicionado do quarto",
    # → plano de cliente montado pela heurística de leitura + escrita
    "leia o relatorio.txt e crie um resumo.md na mesma pasta",
]


class _ProvedorFora(FakeProvider):
    """Como a chave do OpenRouter sem saldo: toda chamada levanta."""

    async def complete(self, **kwargs):
        self.calls.append(kwargs)
        raise RuntimeError("Error code: 403 - Key limit exceeded (total limit)")


def _sem_acao(decision) -> None:
    assert decision.intent in (IntentType.DIRECT_RESPONSE, IntentType.COGNITIVE), decision.explanation
    assert decision.raw_command is None
    assert decision.tool_name is None
    assert decision.skill_name is None
    assert decision.requires_approval is False
    assert not decision.needs_plan


@pytest.mark.asyncio
@pytest.mark.parametrize("frase", _FRASES_DE_PROD)
async def test_provedor_fora_leva_o_pedido_ao_cerebro(frase):
    provider = _ProvedorFora([])
    router = IntentRouter(llm_router=FakeLLMRouter(provider), tool_registry=FakeRegistry())
    decision = await router.classify(frase)
    assert provider.calls, "o classificador tem de ter sido tentado"
    _sem_acao(decision)


@pytest.mark.asyncio
@pytest.mark.parametrize("frase", _FRASES_DE_PROD[:3])
async def test_resposta_sem_json_leva_o_pedido_ao_cerebro(frase):
    """O outro caminho do plano B: o modelo respondeu prosa em vez do JSON."""
    prosa = [FakeResponse("Claro! Vou verificar isso para você.")] * 3
    router = IntentRouter(llm_router=FakeLLMRouter(FakeProvider(prosa)), tool_registry=FakeRegistry())
    _sem_acao(await router.classify(frase))
