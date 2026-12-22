"""Onde o Daniel está e o que os chamados esperam dele — em código, a cada turno.

Sessão 50586620 (21/11/2026): o chamado chegou e foi triado, mas a ficha foi entregue
numa conversa de MAIO (``get_active_session`` filtrava ``service="neo-desktop"``, e o
desktop Tauri grava ``neo-desktop-tauri``). Na conversa onde ele estava, o Neo respondeu
"que chamado?" três vezes: nada no contexto dizia que havia um chamado esperando.

Fai_20261209_529d (09/12): a "conversa ativa mais recente" também é o lugar errado. Um
e-mail de boas-vindas virou ficha no meio de uma conversa sobre outro assunto. Desde então
o chamado mora num bloco PRÓPRIO do #geral (``chamado:<id>``, ``core/channels/keys.py``):
a ficha, a revisão e o merge caem nele, e o aviso chega por popup e pela ilha da notch.

As peças:

* :func:`sessao_do_chamado`: o dono e o bloco do chamado no #geral (reaberto se fechou);
* :func:`aviso`: a classe do aviso no portão de atenção e o texto curto da ilha;
* :func:`sessao_do_desktop`: a conversa ATIVA mais recente do desktop, nos dois serviços.
  Hoje só serve para achar o DONO de um chamado que chegou sem dono (o do vigia);
* :func:`bloco_para_o_cerebro` e :func:`listar`: os chamados que esperam o Daniel entram
  no contexto das conversas DELE, e a tool ``chamado_listar`` lista todos com o status.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from core.suporte import estados

logger = logging.getLogger(__name__)

#: Serviços de sessão do desktop. O Tauri é o de hoje; o outro é o legado.
SERVICOS_DO_DESKTOP = ("neo-desktop-tauri", "neo-desktop")

#: O que espera uma decisão ou uma ação do Daniel, e a frase do próximo passo.
ESPERAM_O_DANIEL: dict[str, str] = {
    estados.FICHA_PRONTA: "bug triado: espera ele dizer 'abre a correção' (tool chamado_abrir, sem id se for o único)",
    estados.RESPOSTA_PRONTA: "não é bug: espera ele mandar a resposta ao suporte (chamado_fechar)",
    estados.SUSPEITO: "suspeito: nenhum agente; ele decide se encerra",
    estados.AGUARDANDO_DANIEL: "a revisão parou ou passou do teto de voltas: ele decide ('ajusta mesmo assim' ou 'deixa' = chamado_ajustar; ou chamado_revisar)",
    estados.AGUARDANDO_MERGE: "PR revisado e aprovado: espera o merge dele no GitHub",
    estados.TRIAGEM_FALHOU: "a triagem falhou: ver o motivo",
}
#: Andando sozinho (agente trabalhando); entra no bloco como "em andamento".
EM_ANDAMENTO: dict[str, str] = {
    estados.RECEBIDO: "na fila da triagem",
    estados.TRIANDO: "sendo triado",
    estados.ISSUE_ABERTA: "issue aberta",
    estados.CODANDO: "o coder (Claude Code no Mac) está corrigindo",
    estados.PR_ABERTO: "PR aberto",
    estados.REVISANDO: "o revisor está revisando o PR",
    estados.AJUSTANDO: "o coder está ajustando o PR a pedido do revisor (revisão nova sai sozinha ao terminar)",
    estados.VERIFICANDO_PREVIEW: "verificando o preview",
    estados.VERIFICANDO_PRODUCAO: "verificando a produção",
}
#: Quantos chamados abertos entram no bloco do contexto.
_TETO_BLOCO = 6


#: Ícone da ilha para o aviso do suporte (o Swift cai no padrão se não conhecer).
ICONE_DA_ILHA = "suporte"


async def dono_do_suporte(db: Any, user_id: Any = None) -> Any | None:
    """O dono de um chamado: o do job ou, sem ele (o vigia não sabe de usuário), o da
    conversa de desktop mais recente. ``None`` sem nenhum dos dois."""
    if user_id is not None:
        return user_id
    sessao = await sessao_do_desktop(db, None)
    return getattr(sessao, "user_id", None)


async def sessao_do_chamado(db: Any, chamado: Any) -> tuple[Any | None, Any | None]:
    """``(dono, sessão)`` do que o suporte diz sobre ``chamado``: o bloco dele no #geral.

    Sem dono, ``(None, None)``. Se o bloco não puder ser aberto (canal fora do ar),
    ``(dono, None)``: o aviso ainda sai como popup sem conversa, e NUNCA cai na conversa
    que estiver aberta.
    """
    try:
        dono = await dono_do_suporte(db, getattr(chamado, "user_id", None))
    except Exception as exc:  # noqa: BLE001
        logger.warning("[suporte] não achei o dono do chamado %s: %s", getattr(chamado, "id", "?"), exc)
        return None, None
    if dono is None:
        return None, None
    try:
        from core.channels import ChannelStore, chamado_block

        assunto = (getattr(chamado, "spec_json", None) or {}).get("assunto")
        sid = await ChannelStore(db).session_for(dono, chamado_block(chamado.id, assunto))
    except Exception as exc:  # noqa: BLE001
        logger.warning("[suporte] sem bloco no #geral para o chamado %s: %s", getattr(chamado, "id", "?"), exc)
        return dono, None
    return dono, sid


def aviso(estado: str, linha: str) -> dict[str, Any]:
    """O ``aviso`` de uma entrega do suporte (lido pelo dispatcher dos jobs).

    ``classe``: o que espera uma decisão dele é ``awaits_owner`` (segurado na ausência,
    volta com popup); o resto é ``result``. ``ilha``: o que espera por ele aparece na
    ilha da notch, numa linha (o popup continua sendo a reserva se a ilha não puder).
    """
    from core.attention import island
    from core.attention.gate import AWAITS_OWNER, RESULT
    from shared.ajustes import ajustes

    espera = estado in ESPERAM_O_DANIEL
    out: dict[str, Any] = {"classe": AWAITS_OWNER if espera else RESULT}
    cfg = ajustes().attention.island
    texto = " ".join(str(linha or "").split())
    if espera and cfg.enabled and texto:
        if len(texto) > cfg.max_chars:
            texto = texto[: cfg.max_chars - 1].rstrip() + "…"
        out["ilha"] = {
            "text": texto,
            "hold_s": island.hold_s(texto, cfg),
            "icon": ICONE_DA_ILHA,
            "title": "Suporte",
            "busy_wait_s": cfg.busy_wait_s,
        }
    return out


async def sessao_do_desktop(db: Any, user_id: Any = None) -> Any | None:
    """A conversa ativa mais recente do desktop (Tauri ou legado), ou ``None``."""
    achadas = []
    for servico in SERVICOS_DO_DESKTOP:
        try:
            s = await db.get_active_session(user_id, service=servico)
        except TypeError:  # dublê de teste sem `service`
            s = await db.get_active_session(user_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[suporte] não achei sessão em %s: %s", servico, exc)
            continue
        if s is not None:
            achadas.append(s)
    if not achadas:
        return None
    return max(achadas, key=lambda s: getattr(s, "last_activity_at", None) or getattr(s, "started_at", None) or datetime.min)


def _info(job: Any) -> dict[str, Any]:
    return dict((job.extra_metadata or {}).get("chamado") or {})


def _linha(job: Any) -> dict[str, Any]:
    info = _info(job)
    spec = job.spec_json or {}
    ficha = info.get("ficha") or {}
    estado = str(info.get("estado") or "")
    revs = info.get("revisoes") or []
    return {
        "id": str(job.id)[:8],
        "assunto": " ".join(str(spec.get("assunto") or "(sem assunto)").split())[:80],
        "classe": str(ficha.get("classe") or ""),
        "regra": str(ficha.get("regra") or ""),
        "estado": estado,
        "proximo_passo": ESPERAM_O_DANIEL.get(estado) or EM_ANDAMENTO.get(estado) or ("encerrado" if estados.terminal(estado) else estado),
        "espera_o_daniel": estado in ESPERAM_O_DANIEL,
        "pr": str(info.get("pr_url") or ""),
        "ultima_revisao": (revs[-1].get("resultado") if revs else ""),
        "voltas": int(info.get("voltas") or 0),
        "recebido_em": job.created_at.isoformat(timespec="minutes") if getattr(job, "created_at", None) else "",
    }


async def listar(db: Any, *, limite: int = 10, abertos: bool = False, user_id: Any = None) -> list[dict[str, Any]]:
    """Os chamados mais recentes primeiro. ``abertos`` deixa de fora os encerrados/resolvidos.

    ``user_id``: só os chamados dele (e os que ainda não têm dono, na fila da triagem).
    """
    jobs = await db.list_agent_jobs(None, kind="chamado", limit=max(limite * 3, 20))
    if user_id is not None:
        jobs = [j for j in jobs or [] if str(getattr(j, "user_id", None) or "") in ("", str(user_id))]
    jobs = sorted(jobs or [], key=lambda j: str(getattr(j, "created_at", "") or ""), reverse=True)
    linhas = [_linha(j) for j in jobs]
    if abertos:
        linhas = [l for l in linhas if not estados.terminal(l["estado"])]
    return linhas[:limite]


async def bloco_para_o_cerebro(db: Any, user_id: Any = None) -> str:
    """O bloco do contexto: chamados abertos, os que esperam o Daniel primeiro. Vazio se nenhum.

    ``user_id``: só os chamados do dono da conversa (os de outro usuário não são assunto dela).
    """
    try:
        abertos = await listar(db, limite=_TETO_BLOCO, abertos=True, user_id=user_id)
    except Exception as exc:  # noqa: BLE001 — contexto extra é best-effort
        logger.debug("[suporte] bloco de chamados indisponível: %s", exc)
        return ""
    if not abertos:
        return ""
    abertos.sort(key=lambda l: not l["espera_o_daniel"])
    linhas = [
        "## CHAMADOS DE SUPORTE ABERTOS (registro do sistema, vale para QUALQUER conversa)",
        "Chegam por e-mail e são triados sozinhos; a ficha de cada um fica no bloco dele no canal #geral. "
        "Quando ele falar de 'chamado', 'o que chegou', 'a triagem', é DISTO. Use `chamado_listar` para o "
        "detalhe; não diga que não sabe de chamado nenhum.",
    ]
    for l in abertos:
        extra = f" · PR {l['pr']}" if l["pr"] else ""
        extra += f" · última revisão: {l['ultima_revisao']}" if l["ultima_revisao"] else ""
        rotulo = f"{l['classe']} {l['regra']}".strip()
        linhas.append(f"- {l['id']} «{l['assunto']}»{' (' + rotulo + ')' if rotulo else ''}: {l['proximo_passo']}{extra}")
    return "\n".join(linhas)
