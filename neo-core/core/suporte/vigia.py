"""G1 — o vigia da caixa de suporte: um laço em código, sem LLM.

Mesmo desenho do ``download_watch``: olhar uma caixa de e-mail não é ação, é
espera, e gastar uma chamada de modelo a cada 30 s para descobrir que não chegou
nada seria o pior jeito de esperar. Então quem olha é este código, e o modelo só
entra depois (a triagem, G2), com um e-mail de verdade na mão.

**O que o vigia faz:** a cada varredura lê as mensagens NÃO LIDAS da janela e,
para cada uma que ainda não virou chamado, cria um job ``kind="chamado"``.

**O que ele pula, pelo envelope:** e-mail de envio automático ou em massa
(``envio_automatico`` em ``core/mailbox/client.py``: ``Auto-Submitted``,
``Precedence``, ``List-Unsubscribe``, remetente ``noreply``...). Boas-vindas de
conta, newsletter e aviso de entrega não são chamado, e nem chegam ao modelo
(fai_20261209_529d: um e-mail de boas-vindas virou ficha numa conversa qualquer).
O que passa daqui ainda pode ser descartado pela triagem (``fora_do_escopo``).

**O que ele NÃO faz:**

* não marca nada como lido (a caixa é do suporte, o estado do chamado é nosso);
* não guarda o corpo do e-mail no job, só quem mandou e o assunto, limpos e
  cortados. O corpo é conteúdo de TERCEIRO e só a triagem o lê (§4.2 do doc: o
  e-mail nunca chega ao coder);
* não decide nada sobre o CONTEÚDO. Nem "é spam" nem "é urgente": isso é da
  triagem, que lê o e-mail. O vigia só olha os cabeçalhos.

**Memória do que já foi visto:** os próprios jobs. Cada um guarda a ``chave``
(``caixa:uid``) em ``spec_json``; antes de criar, o vigia lê as chaves dos
chamados existentes (inclusive os terminais). Sobrevive a reinício e não precisa
de tabela nova. Limite conhecido: o UID do IMAP só vale enquanto o UIDVALIDITY
da pasta não muda; numa caixa de demonstração isso não acontece.
"""

from __future__ import annotations

import logging
import re
from email.utils import parseaddr
from typing import Any, Awaitable, Callable

from core.mailbox.client import MailboxError, list_inbox
from db.models.agent_job import AgentJob

logger = logging.getLogger(__name__)

KIND_CHAMADO = "chamado"

#: Quantos chamados antigos o vigia olha para saber o que já foi visto.
_TETO_HISTORICO = 2000
_TETO_REMETENTE = 200
_TETO_ASSUNTO = 200
_TETO_TITULO = 80

_CONTROLE = re.compile(r"[\x00-\x1f\x7f]+")


def _limpo(texto: Any, teto: int) -> str:
    """Uma linha só, sem caractere de controle, cortada. É texto de terceiro."""
    return _CONTROLE.sub(" ", str(texto or "")).strip()[:teto]


def chave_do_email(caixa: str, uid: Any) -> str:
    """A identidade de um e-mail para o vigia: ``caixa:uid``."""
    return f"{str(caixa).strip().lower()}:{str(uid).strip()}"


def job_do_email(caixa: str, uid: str, msg: dict[str, Any], cfg: Any) -> AgentJob:
    """O contrato do chamado consumido pelo runner de suporte."""
    assunto = _limpo(msg.get("assunto"), _TETO_ASSUNTO) or "(sem assunto)"
    return AgentJob(
        kind=KIND_CHAMADO,
        title=f"Chamado: {assunto[:_TETO_TITULO]}",
        spec_json={
            "chave": chave_do_email(caixa, uid),
            "caixa": caixa,
            "uid": uid,
            "de": _limpo(msg.get("de"), _TETO_REMETENTE),
            "assunto": assunto,
            "quando": _limpo(msg.get("quando"), 40),
            "repo_pasta": cfg.repo_pasta,
            "repo_remoto": cfg.repo_remoto,
        },
        status="queued",
        notify_policy="silent",
        progress_note="recebido; aguardando triagem",
    )


def _endereco(remetente: str) -> str:
    return parseaddr(remetente or "")[1].strip().lower()


async def coordenadas_da_caixa(get_store: Callable[[], Any], rotulo: str | None) -> tuple[dict[str, Any], str]:
    """``(coordenadas IMAP, rótulo)`` da caixa, pela mesma resolução das tools de e-mail.

    Cofre, senha de app e IMAP; o segredo nunca sai daqui para o modelo.
    """
    from core.mailbox.tools import MailboxToolExecutor

    return await MailboxToolExecutor(get_store())._mailbox(rotulo or None)  # noqa: SLF001


CoordenadasFn = Callable[[str | None], Awaitable[tuple[dict[str, Any], str]]]


def build_vigia(
    *,
    db: Any,
    get_store: Callable[[], Any],
    ajustes: Callable[[], Any],
    coordenadas: CoordenadasFn | None = None,
    ler_caixa: Callable[..., Awaitable[list[dict[str, Any]]]] = list_inbox,
) -> Callable[[], Awaitable[int]]:
    """Fecha as dependências e devolve ``varrer() -> int`` (chamados abertos).

    ``ajustes`` é lido a CADA varredura, então ligar/desligar o vigia ou trocar
    a caixa no ``neo.toml`` vale sem reiniciar. ``get_store`` é um getter porque
    o cofre pode não existir (sem ``NEO_CRED_KEY``).
    """

    async def _coordenadas(rotulo: str | None) -> tuple[dict[str, Any], str]:
        if coordenadas is not None:
            return await coordenadas(rotulo)
        return await coordenadas_da_caixa(get_store, rotulo)

    # Para não repetir o mesmo erro a cada 30 s no log.
    ultimo_erro: list[str] = [""]
    # E-mails automáticos já anotados no log (a caixa é relida a cada varredura).
    pulados: set[str] = set()

    def _falhou(motivo: str) -> None:
        if motivo != ultimo_erro[0]:
            ultimo_erro[0] = motivo
            logger.warning("[suporte] vigia sem acesso à caixa: %s", motivo)
        else:
            logger.debug("[suporte] vigia ainda sem acesso à caixa: %s", motivo)

    async def varrer() -> int:
        cfg = ajustes().suporte
        if not cfg.habilitado:
            return 0
        try:
            conn, _rotulo = await _coordenadas(cfg.credencial or None)
            mensagens = await ler_caixa(
                **conn,
                minutes=cfg.janela_min,
                limit=25,
                unread_only=True,
            )
        except MailboxError as exc:
            _falhou(str(exc))
            return 0
        except Exception as exc:  # noqa: BLE001 — a varredura nunca derruba o tick
            _falhou(f"{type(exc).__name__}: {exc}")
            return 0
        ultimo_erro[0] = ""

        caixa = str(conn.get("address") or "")
        if not mensagens:
            return 0

        existentes = await db.list_agent_jobs(None, kind=KIND_CHAMADO, limit=_TETO_HISTORICO)
        vistos = {str((j.spec_json or {}).get("chave") or "") for j in existentes or []}

        abertos = 0
        # `list_inbox` devolve as mais novas primeiro; o chamado mais antigo vai
        # na frente da fila.
        for msg in reversed(mensagens):
            if abertos >= cfg.max_por_ciclo:
                break
            uid = str(msg.get("id") or "").strip()
            if not uid:
                continue
            chave = chave_do_email(caixa, uid)
            if chave in vistos:
                continue
            remetente = _limpo(msg.get("de"), _TETO_REMETENTE)
            # Resposta automática nossa, ou o e-mail da própria caixa: sem laço.
            if _endereco(remetente) == caixa.strip().lower():
                continue
            automatico = _limpo(msg.get("automatico"), 120)
            if automatico:
                if chave not in pulados:
                    pulados.add(chave)
                    logger.info("[suporte] e-mail %s não vira chamado: envio automático (%s) — %s",
                                chave, automatico, _limpo(msg.get("assunto"), 80))
                continue
            job = job_do_email(caixa, uid, msg, cfg)
            try:
                await db.create_agent_job(job)
            except Exception as exc:  # noqa: BLE001
                logger.warning("[suporte] não consegui abrir o chamado de %s: %s", chave, exc)
                continue
            vistos.add(chave)
            abertos += 1
            logger.info("[suporte] chamado aberto para %s (job %s)", chave, job.id)
        return abertos

    return varrer
