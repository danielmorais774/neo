"""G10 — o vigia do merge: em código, sem LLM, com o token só de leitura do cofre.

A cada varredura olha o PR de cada chamado em ``pr_aberto``. Visto o merge, manda
o e-mail à equipe (G11, por código) e avisa o chat. PR fechado SEM merge devolve o
chamado à ``ficha_pronta`` (o Daniel decide de novo). Nunca decide nada sobre o
conteúdo do PR e nunca escreve no GitHub: o token é de leitura.

O token só viaja para ``api.github.com`` e só para o repositório configurado em
``[suporte] repo_remoto``: a URL do PR vem do relatório do coder, que é texto de
agente, e não pode escolher para onde o token vai.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime
from typing import Any, Awaitable, Callable

import httpx

from core.suporte import estados
from core.suporte.fechar import (
    COM_CORRECAO, FechamentoRecusado, meta_depois_de_fechar, montar_email,
)

logger = logging.getLogger(__name__)

_PR = re.compile(r"^https://github\.com/([\w.-]+)/([\w.-]+)/pull/(\d+)/?$")
_REMOTO = re.compile(r"^(?:https?://)?(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", re.I)


class MergeIndisponivel(Exception):
    """Não deu para consultar o PR (token, rede, repositório)."""


def api_do_pr(pr_url: str, repo_remoto: str) -> str:
    """A URL da API para o PR, só se ele for do repositório configurado."""
    pr = _PR.match((pr_url or "").strip())
    rem = _REMOTO.match((repo_remoto or "").strip())
    if not pr or not rem:
        raise MergeIndisponivel(f"PR ou repositório em formato inesperado ('{pr_url}', '{repo_remoto}').")
    if (pr.group(1).lower(), pr.group(2).lower()) != (rem.group(1).lower(), rem.group(2).lower()):
        raise MergeIndisponivel("o PR não é do repositório configurado; o token não vai para lá.")
    return f"https://api.github.com/repos/{pr.group(1)}/{pr.group(2)}/pulls/{pr.group(3)}"


async def consultar_pr(url: str, token: str, *, cliente: httpx.AsyncClient | None = None) -> dict[str, Any]:
    """``{"estado": "aberto"|"mergeado"|"fechado", "merged_at": str}``."""
    cab = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    try:
        if cliente is not None:
            resp = await cliente.get(url, headers=cab, timeout=10)
        else:
            async with httpx.AsyncClient(follow_redirects=False) as http:
                resp = await http.get(url, headers=cab, timeout=10)
    except httpx.HTTPError as exc:
        raise MergeIndisponivel(f"não falei com o GitHub: {exc}") from exc
    if resp.status_code in (401, 403):
        raise MergeIndisponivel(f"o GitHub recusou o token ({resp.status_code}).")
    if resp.status_code == 404:
        raise MergeIndisponivel("o GitHub devolveu 404: o token não enxerga o repositório ou o PR não existe.")
    if resp.status_code != 200:
        raise MergeIndisponivel(f"o GitHub respondeu {resp.status_code}.")
    d = resp.json()
    if d.get("merged_at"):
        return {"estado": "mergeado", "merged_at": str(d["merged_at"])}
    return {"estado": "fechado" if d.get("state") == "closed" else "aberto", "merged_at": ""}


ConsultarFn = Callable[[str, str], Awaitable[dict[str, Any]]]


def build_vigia_de_merge(
    *,
    db: Any,
    get_store: Callable[[], Any],
    ajustes: Callable[[], Any],
    enviar_equipe: Callable[[str, str], Awaitable[dict[str, Any]]],
    avisar: Callable[[Any, str], Awaitable[None]],
    consultar: ConsultarFn = consultar_pr,
) -> Callable[[], Awaitable[int]]:
    """Devolve ``varrer() -> int`` (chamados que mudaram de estado)."""
    ultimo_erro: list[str] = [""]

    def _falhou(motivo: str) -> None:
        if motivo != ultimo_erro[0]:
            ultimo_erro[0] = motivo
            logger.warning("[suporte] vigia do merge: %s", motivo)

    async def _token(rotulo: str) -> str:
        store = get_store()
        if store is None:
            raise MergeIndisponivel("o cofre não está de pé (falta NEO_CRED_KEY).")
        achado = await store.resolve(rotulo)
        if achado is None:
            raise MergeIndisponivel(f"não existe a credencial '{rotulo}' no cofre.")
        info, segredo = achado
        if info.kind != "token":
            raise MergeIndisponivel(f"a credencial '{rotulo}' é do tipo '{info.kind}', e precisa ser 'token'.")
        return segredo

    async def _gravar(chamado: Any, meta: dict[str, Any]) -> None:
        await db.update_agent_job(chamado.id, extra_metadata=meta, progress_note=meta["chamado"]["estado"])

    async def _um(chamado: Any, cfg: Any, token: str) -> bool:
        info = dict((chamado.extra_metadata or {}).get("chamado") or {})
        if info.get("estado") not in COM_CORRECAO or not info.get("pr_url"):
            return False
        visto = await consultar(api_do_pr(str(info["pr_url"]), cfg.repo_remoto), token)
        if visto["estado"] == "aberto":
            return False
        if visto["estado"] == "fechado":
            meta = dict(chamado.extra_metadata or {})
            novo = estados.avancar(str(info["estado"]), "pr_fechado_sem_merge").estado
            hist = list(info.get("historico") or []) + [{"estado": novo, "quando": datetime.utcnow().isoformat(timespec="seconds")}]
            meta["chamado"] = {**info, "estado": novo, "historico": hist, "coder_erro": "o PR foi fechado sem merge"}
            await _gravar(chamado, meta)
            await avisar(chamado, f"O PR do chamado {str(chamado.id)[:8]} foi fechado sem merge ({info['pr_url']}). O chamado voltou a 'ficha pronta'; diga se quer abrir a correção de novo.")
            return True
        # Mergeado: o e-mail à equipe sai ANTES de gravar `resolvido`; se não sair, tenta na próxima varredura.
        assunto, corpo = montar_email(chamado, merge_visto_em=visto["merged_at"])
        enviado = await enviar_equipe(assunto, corpo)
        meta = meta_depois_de_fechar(chamado, para=enviado["para"], message_id=enviado.get("message_id", ""))
        meta["chamado"]["merge_visto_em"] = visto["merged_at"]
        try:
            await _gravar(chamado, meta)
        except Exception as exc:  # noqa: BLE001 — o e-mail JÁ saiu; sem o registro ele sairia de novo
            logger.error("[suporte] e-mail à equipe saiu mas o chamado %s não gravou: %s", chamado.id, exc)
        await avisar(
            chamado,
            f"Merge visto no PR do chamado {str(chamado.id)[:8]} ({info['pr_url']}). Avisei a equipe de suporte "
            f"({enviado['para']}): assunto \"{assunto}\". O reembolso, se houver, ficou com eles. "
            "Não conferi o site no ar.",
        )
        return True

    async def varrer() -> int:
        cfg = ajustes().suporte
        if not cfg.habilitado or not (cfg.github_credencial or "").strip():
            return 0
        try:
            chamados = await db.list_agent_jobs(None, kind="chamado", limit=50)
        except Exception as exc:  # noqa: BLE001
            _falhou(f"banco: {exc}")
            return 0
        pendentes = [c for c in chamados if ((c.extra_metadata or {}).get("chamado") or {}).get("estado") in COM_CORRECAO]
        if not pendentes:
            return 0
        try:
            token = await _token(cfg.github_credencial)
        except MergeIndisponivel as exc:
            _falhou(str(exc))
            return 0
        mudou = 0
        for c in pendentes:
            try:
                mudou += 1 if await _um(c, cfg, token) else 0
            except (MergeIndisponivel, FechamentoRecusado, estados.TransicaoInvalida) as exc:
                _falhou(f"chamado {str(c.id)[:8]}: {exc}")
            except Exception as exc:  # noqa: BLE001 — um chamado ruim não trava os outros
                _falhou(f"chamado {str(c.id)[:8]}: {type(exc).__name__}: {exc}")
        if mudou:
            ultimo_erro[0] = ""
        return mudou

    return varrer


def build_avisar_no_chat(db: Any) -> Callable[[Any, str], Awaitable[None]]:
    """Publica um texto no bloco do chamado no #geral (o mesmo caminho do aviso de liberação)."""

    async def avisar(chamado: Any, texto: str) -> None:
        if chamado.user_id is None:
            logger.warning("[suporte] chamado %s sem dono: aviso só no log: %s", chamado.id, texto)
            return
        from core.release.notify import _push

        from core.suporte.painel import sessao_do_chamado

        # O bloco do chamado, não a conversa aberta (fai_20261209_529d).
        _dono, sid = await sessao_do_chamado(db, chamado)
        payload: dict[str, Any] = {"session_id": str(sid) if sid else "", "text": texto}
        if sid is not None:
            try:
                await db.save_message(session_id=sid, role="assistant", content=texto, user_id=chamado.user_id,
                                      metadata={"source": "suporte", "chamado_id": str(chamado.id)})
            except Exception:  # noqa: BLE001 — o popup ainda sai
                logger.warning("[suporte] aviso do chamado %s não gravado no bloco", chamado.id)
            payload["channel"] = "geral"
            payload["actions"] = [{"action_type": "open_channel", "label": "Abrir no canal",
                                   "payload": {"channel": "geral", "session_id": str(sid)}}]
        try:
            notif = await db.create_notification(
                user_id=chamado.user_id, mission_id=None, kind="chat_message",
                title="Suporte", body=texto, payload=payload,
            )
            await _push(db, chamado.user_id, {
                "id": str(notif.id), "user_id": str(chamado.user_id), "kind": "chat_message",
                "title": "Suporte", "body": texto, "description": texto, "payload": payload,
                "created_at_unix": int(notif.created_at.timestamp()) if notif.created_at else 0,
                **({"actions": payload["actions"]} if payload.get("actions") else {}),
            }, notification_class="result")
        except Exception:  # noqa: BLE001 — o aviso é conveniência
            logger.exception("[suporte] falha ao avisar o chat do chamado %s", chamado.id)

    return avisar
