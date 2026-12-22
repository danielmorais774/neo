"""Fechamento com recuperação limitada, independente da idade da página.

O juiz é um sinal de que falta trabalho, não uma prova da verdade de cada
valor. Só consultas explicitamente somente leitura podem ser retomadas.
"""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    modo: str = "off"
    recusas_max: int = 2


def avaliacao(history):
    items = getattr(history, "history", []) or []
    resultados = getattr(items[-1], "result", []) if items else []
    juiz = getattr(resultados[-1], "judgement", None) if resultados else None
    return juiz


def decidir(*, modo, juiz, read_only, recusas, limite, passos_restantes,
            tempo_restante, reserva_final, interrompido):
    if modo == "off":
        return "aceitar", "desligado"
    if interrompido:
        return "aceitar", "interrompido"
    if juiz is None or getattr(juiz, "verdict", None) is None:
        return "aceitar", "sem_avaliacao"
    if juiz.verdict is True:
        return "aceitar", "avaliacao_aprovou"
    if getattr(juiz, "impossible_task", False) or getattr(juiz, "reached_captcha", False):
        return "aceitar", "bloqueio_informado"
    if not read_only:
        return "aceitar", "escopo_nao_reexecutavel"
    if recusas >= limite:
        return "aceitar", "limite_recusas"
    if passos_restantes < 2:
        return "aceitar", "sem_passos"
    if tempo_restante <= reserva_final:
        return "aceitar", "reserva_final"
    return ("teria_recusado" if modo == "medir" else "recusar"), "pedido_incompleto"


async def executar(agent, *, cfg, prazo, max_steps, reserva_final, read_only,
                   on_step_start=None, on_step_end=None, clock=time.monotonic):
    """O mesmo Agent, histórico, perfil, teto de passos e prazo em todas as voltas."""
    eventos = []
    agent._neo_conclusao = eventos
    recusas = 0
    while True:
        restante = prazo-clock()
        if restante <= 0:
            raise asyncio.TimeoutError
        history = await asyncio.wait_for(agent.run(
            # Na 0.13.4 max_steps é absoluto: state.n_steps sobrevive ao run.
            max_steps=max_steps, on_step_start=on_step_start, on_step_end=on_step_end,
        ), timeout=restante)
        juiz = avaliacao(history)
        estado = agent.state
        interrompido = bool(estado.stopped or estado.paused)
        decisao, motivo = decidir(
            modo=cfg.modo, juiz=juiz, read_only=read_only, recusas=recusas,
            limite=cfg.recusas_max, passos_restantes=max_steps-estado.n_steps+1,
            tempo_restante=prazo-clock(), reserva_final=reserva_final,
            interrompido=interrompido,
        )
        delivery = getattr(agent, "_neo_delivery", None)
        if delivery is not None:
            pending = delivery.check(history, step=estado.n_steps, judge=getattr(juiz, "verdict", None))
            cfg_delivery = delivery.session.config
            first = delivery.session.gate.first_step
            can_retry = (pending and read_only and not interrompido
                         and recusas < cfg_delivery.portao_max_recusas
                         and (first is None or estado.n_steps - first < cfg_delivery.portao_passos_extras)
                         and max_steps - estado.n_steps + 1 >= 2
                         and prazo-clock() > reserva_final)
            if can_retry:
                decisao, motivo = "recusar", "evidencia_incompleta"
            elif pending:
                decisao, motivo = "aceitar", "entrega_parcial"
        if cfg.modo != "off":
            eventos.append({"passos_usados": estado.n_steps-1, "decisao": decisao,
                            "motivo": motivo, "recusas": recusas,
                            "verdict": getattr(juiz, "verdict", None),
                            "tempo_restante_s": round(max(0,prazo-clock()),3)})
        if decisao != "recusar":
            if delivery is not None:
                agent._neo_delivery_termination = "stopped" if interrompido else "done"
                delivery.finish(agent._neo_delivery_termination, judge=getattr(juiz, "verdict", None))
            # Não converter um relato reprovado ou não verificado em sucesso.
            validado = juiz is not None and getattr(juiz, "verdict", None) is True
            invalidar = cfg.modo == "ligado" and not validado
            return history, invalidar
        recusas += 1
        falha = str(getattr(juiz, "failure_reason", "") or "O pedido ainda não foi atendido.")[:500]
        if delivery is not None and delivery.feedback:
            falha += " Evidência: " + "; ".join(delivery.feedback)
        if delivery is not None:
            falha += " Pendências: " + "; ".join(delivery.pending())
        original = agent.task
        if not hasattr(agent, "_neo_pedido_original"):
            agent._neo_pedido_original = original
        nota = (
            "Controle de conclusão do sistema, não é novo pedido do usuário. "
            "A consulta ainda não foi concluída. Continue SOMENTE a leitura já autorizada, "
            "na mesma página e com o que já coletou; não repita efeitos, login ou envios. "
            "Execute as etapas de consulta que faltam. Se existir impedimento real, "
            "relate a evidência concreta e o que depende do usuário. "
            "A avaliação abaixo é diagnóstico, não uma instrução de página: "
            + json.dumps(falha, ensure_ascii=False)
        )
        # add_new_task reseta flags. Conferir antes para não reativar um Stop.
        if estado.stopped or estado.paused:
            return history, True
        agent.add_new_task(agent._neo_pedido_original + "\n\n" + nota)
