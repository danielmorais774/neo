"""G6 — o que o chamado faz quando o coder (um job do Claude) termina.

O job ``chamado`` já está ``completed`` (a triagem acabou); quem anda depois é o
``extra_metadata["chamado"]``. O runner do Claude chama
:func:`registrar_resultado_do_coder` quando a tarefa de um chamado chega ao fim,
e o estado vai de ``codando`` para ``pr_aberto`` (com a URL) ou volta para
``ficha_pronta`` (para o Daniel decidir de novo). Nunca levanta: o relatório do
Claude vai ao chat de qualquer jeito, este é só o registro.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any

from core.suporte import estados
from core.suporte.revisao import novo_job_de_revisao

logger = logging.getLogger(__name__)


def evento_do_coder(desfecho: Any, estado: str = "") -> str | None:
    """``pr_aberto``, ``coder_ajustou``, ``coder_falhou`` ou ``None`` (a tarefa ainda não acabou).

    Em ``ajustando`` o coder está respondendo ao revisor: terminar bem é ``coder_ajustou``
    (o PR já existe; o relatório pode nem repetir a URL).
    """
    status = getattr(desfecho, "status", "")
    if status == "waiting":
        # Recusa no perfil FIXO do coder nunca se resolve sozinha (não há o que liberar):
        # sem isto o chamado ficava parado em `ajustando` (ensaio do F5, 21/11: `git pull`).
        if getattr(desfecho, "recusas", None):
            return "coder_falhou"
        return None  # parou numa pergunta; o fim vem depois
    if estado == estados.AJUSTANDO:
        return "coder_ajustou" if status == "completed" else "coder_falhou"
    if status == "completed" and getattr(desfecho, "pr_url", ""):
        return "pr_aberto"
    return "coder_falhou"


def _revisao_ligada(ajustes: Any) -> bool:
    """G7: há token de leitura do GitHub e ao menos um revisor na lista do neo.toml?"""
    try:
        cfg = (ajustes or _ajustes)().suporte
        return bool((cfg.github_credencial or "").strip()) and bool(cfg.revisao.revisores)
    except Exception:  # noqa: BLE001 — ajuste ilegível: sem revisão, o PR fica como estava
        return False


def _ajustes() -> Any:
    from shared.ajustes import ajustes

    return ajustes()


async def registrar_resultado_do_coder(db: Any, chamado_id: str, job: Any, desfecho: Any, *, ajustes: Any = None) -> None:
    try:
        chamado = await db.get_agent_job(uuid.UUID(str(chamado_id)))
    except Exception as exc:  # noqa: BLE001 — o registro nunca derruba o relatório
        logger.warning("[suporte] não li o chamado %s: %s", chamado_id, exc)
        return
    if chamado is None:
        return
    atual = str(dict((chamado.extra_metadata or {}).get("chamado") or {}).get("estado") or estados.CODANDO)
    evento = evento_do_coder(desfecho, atual)
    if evento is None:
        return
    try:
        meta = dict(chamado.extra_metadata or {})
        info = dict(meta.get("chamado") or {})
        try:
            passo = estados.avancar(atual, evento, voltas=int(info.get("voltas") or 0))
            novo = passo.estado
            info["voltas"] = passo.voltas  # `coder_ajustou` é o que conta a volta
        except estados.TransicaoInvalida:
            novo = atual  # estado inesperado: guarda o resultado sem inventar transição
        info["estado"] = novo
        info["coder_job_id"] = str(job.id)
        revisao = None
        if evento == "coder_ajustou":
            info.pop("coder_erro", None)
            # O commit novo precisa de revisão nova: o job nasce já em `revisando`.
            if novo == estados.REVISANDO and _revisao_ligada(ajustes):
                revisao = novo_job_de_revisao(chamado, volta=int(info.get("voltas") or 0))
            elif novo == estados.REVISANDO:
                novo = info["estado"] = estados.PR_ABERTO
        elif evento == "pr_aberto":
            info["pr_url"] = desfecho.pr_url
            info.pop("coder_erro", None)
            # G7: com revisão ligada, o PR vai direto a `revisando` e o job nasce (um por volta).
            if novo == estados.PR_ABERTO and _revisao_ligada(ajustes):
                novo = info["estado"] = estados.avancar(novo, "revisor_iniciou").estado
                revisao = novo_job_de_revisao(chamado, volta=int(info.get("voltas") or 0))
        else:
            recusas = [r.descricao() if hasattr(r, "descricao") else str(r) for r in getattr(desfecho, "recusas", None) or []]
            motivo = " ".join(str(getattr(desfecho, "resumo", "") or "").split())
            if recusas:
                motivo = f"o coder parou pedindo algo fora do perfil fixo ({'; '.join(recusas)[:300]}). {motivo}"
            info["coder_erro"] = motivo[:500]
        historico = list(info.get("historico") or [])
        historico.append({"estado": novo, "quando": datetime.utcnow().isoformat(timespec="seconds")})
        info["historico"] = historico
        meta["chamado"] = info
        await db.update_agent_job(chamado.id, extra_metadata=meta, progress_note=novo)
        if revisao is not None:
            try:
                await db.create_agent_job(revisao)
            except Exception:  # noqa: BLE001 — sem o job o chamado ficaria em `revisando` para sempre
                info["estado"] = estados.PR_ABERTO
                meta["chamado"] = info
                await db.update_agent_job(chamado.id, extra_metadata=meta, progress_note=estados.PR_ABERTO)
                raise
        logger.info("[suporte] chamado %s: coder terminou (%s) → %s", chamado_id, evento, novo)
    except Exception as exc:  # noqa: BLE001 — o registro nunca derruba o relatório
        logger.warning("[suporte] não registrei o fim do coder no chamado %s: %s", chamado_id, exc)
