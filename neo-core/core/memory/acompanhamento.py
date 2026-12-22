"""Avisos publicados após uma consulta de e-mail feita no chat."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import text

from core.email_watch.island import NOTICE_KIND
from core.email_watch.reference import (
    notice_email_reference,
    notice_label,
    same_email_series,
    sender_address,
    subject_key,
)
from core.mailbox.client import recover_reference_headers
from core.mailbox.tools import MailboxToolExecutor
from core.memory.consulta_anterior import ConsultaAnterior, versoes_no_texto
from shared.ajustes import IndiceDeContexto

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Aviso:
    id: UUID
    data: datetime
    email: dict[str, Any]
    destinos: tuple[str, ...]
    legado: bool


async def _publicados(
    db: Any, dono: UUID, sessao: UUID, desde: datetime, agora: datetime, mailbox: str,
) -> list[Aviso]:
    async with db.get_session() as conn:
        rows = (await conn.execute(text("""
            SELECT cm.id, cm.created_at, j.spec_json, j.extra_metadata->>'texto_literal' AS literal
            FROM agent_job j
            JOIN conversation_message cm ON cm.msg_metadata->>'job_id' = CAST(j.id AS text)
            JOIN conversation_session cs ON cs.id = cm.session_id
            WHERE j.user_id = :dono AND j.kind = :kind AND j.status = 'completed'
              AND cs.user_id = :dono AND COALESCE(cm.user_id, cs.user_id) = :dono
              AND cm.session_id <> :sessao AND (cs.session_metadata->>'deleted_at') IS NULL
              AND cm.role = 'assistant' AND cm.msg_metadata->>'source' = 'agent_job'
              AND cm.msg_metadata->>'kind' = :kind AND cm.msg_metadata->>'silenced' IS NULL
              AND cm.created_at > :desde AND cm.created_at <= :agora
              AND (j.spec_json->'email_reference' IS NOT NULL OR starts_with(lower(cs.session_key), :bloco_email))
            ORDER BY cm.created_at, cm.id
        """), {"dono": dono, "kind": NOTICE_KIND, "sessao": sessao, "desde": desde, "agora": agora,
               "bloco_email": f"email:{mailbox.casefold()}:"})).mappings().all()
    avisos = []
    for row in rows:
        spec = row["spec_json"]
        if isinstance(spec, dict) and (email := notice_email_reference(spec, row["literal"])):
            where = spec.get("where")
            destinos = tuple(where) if isinstance(where, list) else ()
            avisos.append(Aviso(row["id"], row["created_at"], email, destinos, "email_reference" not in spec))
    return avisos


async def _cabecalhos(
    credenciais: Any, email: dict[str, Any], avisos: list[Aviso], ancora_at: datetime, desde: datetime,
    cfg: IndiceDeContexto,
) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
    if credenciais is None or not email.get("mailbox") or (email.get("headers") and not any(a.legado for a in avisos)):
        return email, {}
    try:
        async with asyncio.timeout(cfg.recall_acompanhamento_prazo_s):
            conn, _ = await MailboxToolExecutor(credenciais).mailbox_for_address(email["mailbox"], touch=False)
            return await recover_reference_headers(
                **conn, anchor=email, subjects={subject_key(a.email) for a in avisos if a.legado},
                anchor_at=ancora_at, since=desde, limit=cfg.recall_acompanhamento_cabecalhos_max,
            )
    except Exception as exc:
        logger.info("[Consulta anterior] cabeçalhos de e-mail indisponíveis (%s)", type(exc).__name__)
        return email, {}


def _confirmado(aviso: Aviso, email: dict[str, Any], legados: dict[str, list[dict[str, Any]]]) -> bool:
    if not aviso.legado:
        return same_email_series(email, aviso.email)
    candidatos = [ref for ref in legados.get(subject_key(aviso.email), ()) if ref["received_at"] <= aviso.data]
    # Mesmo remetente e assunto podem ocorrer em mais de uma lista. Só use a
    # correspondência quando os cabeçalhos encontrados concordarem sobre a série.
    return bool(candidatos) and all(same_email_series(email, candidato) for candidato in candidatos)


async def montar_acompanhamento(
    db: Any, dono: UUID, consulta: ConsultaAnterior, cfg: IndiceDeContexto, *, credenciais: Any = None,
    agora: datetime | None = None,
) -> None:
    if not consulta.ancora or not consulta.email:
        return
    email = consulta.email
    sender = sender_address(email)
    if not sender:
        return
    agora = agora or datetime.utcnow()
    ancora_at = consulta.ancora.created_at
    desde = max(ancora_at, agora - timedelta(days=cfg.recall_acompanhamento_dias))
    avisos = [aviso for aviso in await _publicados(db, dono, consulta.sessao, ancora_at, agora, email["mailbox"])
              if sender_address(aviso.email) == sender]
    if not avisos:
        return
    # Só procure cabeçalhos de avisos que cabem no recorte. Os avisos antigos
    # já estruturados podem ser contados mesmo quando a janela corta a exibição.
    na_janela = [aviso for aviso in avisos if aviso.data >= desde]
    email, legados = await _cabecalhos(credenciais, email, na_janela, ancora_at, desde, cfg)
    unicos = {}
    for aviso in avisos:
        if _confirmado(aviso, email, legados):
            unicos.setdefault(subject_key(aviso.email), aviso)
    conferidos = list(unicos.values())
    if not conferidos:
        return

    recentes = [aviso for aviso in conferidos if aviso.data >= desde]
    mostrados = recentes[-cfg.recall_acompanhamento_itens:]
    linhas = [
        "O Core acrescenta à resposta a lista dos avisos e onde foram publicados. "
        "Os itens citam o assunto do e-mail. Para destacar o que mudou, abra a página ou o e-mail da release "
        "e cite o conteúdo lido. Sem essa fonte, ofereça um resumo em outra consulta. "
        "A publicação por si só não confirma que o usuário viu o aviso."
    ]
    por_origem: dict[str, list[str]] = {}
    cortes = []
    if desde > ancora_at:
        linhas.append(f"A janela do acompanhamento cobre os últimos {cfg.recall_acompanhamento_dias} dias.")
    fora_da_janela = len(conferidos) - len(recentes)
    if fora_da_janela:
        cortes.append(f"{fora_da_janela} item(ns) confirmado(s) ficaram de fora pelo limite de data.")
    for aviso in mostrados:
        assunto = " ".join(aviso.email["subject"].split())
        origem = notice_label(aviso.destinos)
        linhas.append(f"- {aviso.data.isoformat()} UTC · {origem} · mensagem {aviso.id} · "
                      f"assunto do e-mail {assunto!r}")
        versoes = versoes_no_texto(assunto)
        item = f"v{next(iter(versoes))}" if len(versoes) == 1 else re.sub(r"([\\`*_\[\]<>~|])", r"\\\1", assunto)
        por_origem.setdefault(origem, []).append(item)
    omitidos = len(recentes) - len(mostrados)
    if omitidos:
        cortes.append(f"{omitidos} item(ns) confirmado(s) ficaram de fora pelo limite de itens.")
    linhas.extend(cortes)

    consulta.avisos = [a.id for a in mostrados]
    contestadas = versoes_no_texto(consulta.contestado) - versoes_no_texto(consulta.trecho)
    if contestadas:
        fontes_contestadas: dict[str, str] = {}
        for aviso in recentes:
            if correspondentes := contestadas & versoes_no_texto(aviso.email["subject"]):
                linhas.append(f"Ao corrigir a resposta anterior, explique que a versão contestada aparece no aviso "
                              f"{aviso.id}, {notice_label(aviso.destinos)}. A consulta conjunta é a do bloco anterior.")
                for versao in correspondentes:
                    fontes_contestadas.setdefault(versao, notice_label(aviso.destinos))
                if aviso.id not in consulta.avisos:
                    consulta.avisos.append(aviso.id)
        if len(fontes_contestadas) == 1:
            versao, origem = next(iter(fontes_contestadas.items()))
            consulta.aviso_da_versao_contestada = f"A v{versao} aparece em um aviso ({origem})."
    consulta.acompanhamento = "\n".join(linhas)
    resumo = [f"{origem} — {', '.join(itens)}." for origem, itens in por_origem.items()]
    consulta.resumo_acompanhamento = "\n\n".join(["**Avisos desde a consulta**", *resumo, *cortes])
