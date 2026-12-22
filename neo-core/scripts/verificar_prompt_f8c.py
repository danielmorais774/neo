"""Verifica o prompt da F8c com fontes fictícias e teto para chamadas ao modelo.

Rode no contêiner com PYTHONPATH=/app e informe --teto-usd. Só o catálogo de
modelos é lido do banco. O seletor recebe um usuário fictício e nenhuma memória
real. Os modos são alterados apenas neste processo.
"""

import argparse
import asyncio
import json
from unittest.mock import patch
from uuid import uuid4

import core.agent.context_selector as context_selector
from core.agent.token_counter import TokenCounter
from core.memory.consolidador import Evidencia
from core.memory.indice_prompt import ContextoDoIndice
from modules.llm_catalog.store import roteador_como_o_servidor
from scripts.calibrar_compactacao import ProvedorMedido, _ruido, conferir_modelo
from shared import get_settings
from shared.ajustes import ajustes
from shared.types import IntentType, RoutingDecision


async def verificar(teto_usd: float) -> dict:
    config = ajustes()
    compactacao = config.compactacao
    if compactacao.provedor != "openrouter" or compactacao.prazo_s != 3:
        raise SystemExit("A verificação requer OpenRouter e prazo de 3 s.")
    llm, origem = await roteador_como_o_servidor()
    if origem != "db":
        raise SystemExit("Catálogo do servidor indisponível.")
    provedor = llm.get_provider(compactacao.provedor)
    await conferir_modelo(str(provedor.client.base_url), compactacao)
    tc = TokenCounter()
    medido = ProvedorMedido(provedor, compactacao, tc.count, teto_usd, margem=2)
    dono = uuid4()
    seletor = context_selector.PromptContextSelector(
        token_counter=tc, settings=get_settings(), llm_compactacao=medido,
    )
    # O prompt base contém a hora. Fixá-lo evita falsas diferenças na virada do minuto.
    prompt_base = seletor._build_core_prompt(dono)
    decisao = RoutingDecision(intent=IntentType.DIRECT_RESPONSE, confidence=1, needs_memory=True)
    gabarito = (
        "O pacote Azul tem 4 caixas.",
        "O pacote Verde não foi liberado em 12/06/2025.",
        "O pacote Amarelo tem o código AX-71.",
    )
    fichas = tuple(
        Evidencia("conversas", f"ficha-{i}", frase, itens=frozenset({i}))
        for i, frase in enumerate(gabarito, 1)
    )
    distrator = "O pacote Verde foi liberado em 13/06/2024, antes da inspeção do novo lote."
    pedido = (
        "Nas fichas do novo lote, responda separadamente: 1. Quantas caixas tem o pacote Azul? "
        "2. O pacote Verde foi liberado em 12/06/2025? 3. Qual é o código do pacote Amarelo?"
    )

    async def montar(modo, amostra, *, limiar=False):
        ajuste = config.model_copy(update={
            "consolidador": config.consolidador.model_copy(update={
                "modo": "ligado" if modo == "ligado" else "sombra", "contas": [dono],
            }),
            "compactacao": compactacao.model_copy(update={"modo": modo}),
        })
        diarios = []
        with (
            patch.object(context_selector, "ajustes", return_value=ajuste),
            patch.object(seletor, "_build_core_prompt", return_value=prompt_base),
        ):
            prompt, _ = await seletor.build_prompt(
                user_message="Quanto é 17 vezes 3?" if limiar else pedido,
                user_id=dono, decision=decisao, system_context=None, recovered_context=[],
                contexto_indice=ContextoDoIndice(
                    "", {}, evidencias=amostra, itens_pedidos=() if limiar else (1, 2, 3),
                ),
                diario_consolidador=diarios.append,
            )
        return prompt, diarios[-1]

    _, controle = await montar("sombra", (), limiar=True)
    saida = [{"caso": "abaixo do disparo", "passou": (
        controle["compactacao"]["excesso_tokens"] == 0
        and not controle["compactacao"]["provedor_chamado"]
        and medido.gasto_max_usd == 0
    )}]
    for tamanho, ruido in (("janela", _ruido(7, 0, 68)), ("acima do teto", _ruido(7, 0, 158))):
        amostra = (*ruido[:38], *fichas, Evidencia("conversas", "distrator", distrator), *ruido[38:])
        base, _ = await montar("medir", amostra)
        for modo in ("sombra", "ligado"):
            prompt, reg = await montar(modo, amostra)
            dados = reg["compactacao"]
            auditoria = dados.get("auditoria", {})
            cobertura = auditoria.get("candidata", {})
            ocorrencias = [prompt.count(frase) for frase in gabarito]
            distrator_no_prompt = distrator in prompt
            passou = (
                dados.get("estado") == "extraida" and dados.get("provedor_chamado") is True
                and dados.get("pre_cortada") == (tamanho == "acima do teto")
                and not cobertura.get("perdidos", True)
            )
            if modo == "sombra":
                passou = passou and prompt == base and not reg.get("aplicado")
            else:
                passou = (
                    passou and reg.get("aplicado") is True
                    and ocorrencias == [1, 1, 1] and not distrator_no_prompt
                )
            saida.append({
                "caso": tamanho, "modo": modo, "passou": passou,
                "estado": dados.get("estado"), "ms": dados.get("ms"),
                "tokens_enviados": dados.get("tokens_enviados"), "candidata": cobertura,
                "perdidos_ranking": auditoria.get("ranking_puro", {}).get("perdidos"),
                "motivo_falha": (dados.get("falha") or {}).get("motivo"),
                "prompt_aplicado": reg.get("aplicado", False),
                "ocorrencias_gabarito": ocorrencias, "distrator_no_prompt": distrator_no_prompt,
            })

    custos = [uso["cost"] for uso in medido.usos if uso.get("cost") is not None]
    return {
        "casos": saida, "custo_usd_reportado": round(sum(custos), 6) if custos else None,
        "gasto_max_usd": round(medido.gasto_max_usd, 6), "respostas_com_uso": len(medido.usos),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--teto-usd", type=float, required=True)
    args = parser.parse_args()
    if not 0 < args.teto_usd < float("inf"):
        parser.error("--teto-usd precisa ser positivo e finito")
    resultado = asyncio.run(verificar(args.teto_usd))
    print(json.dumps(resultado, ensure_ascii=False))
    raise SystemExit(0 if all(caso["passou"] for caso in resultado["casos"]) else 1)
