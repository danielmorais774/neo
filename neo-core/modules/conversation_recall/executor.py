"""Executor da tool `conversation_recall`.

Contrato padrão de módulo (``execute(tool_name, arguments)``) com
``set_context(user_id, session_id)`` por request, no molde de
``modules/pks_search``.

Além de buscar, guarda o CURSOR da busca na sessão
(``conversation_session.extra_metadata["recall"]``, mesmo mecanismo do
``active_skill``): é ele que faz o "não foi isso, foi antes ainda" continuar de
onde parou em vez de recomeçar. Ver docs/conversation-recall-plan.md §4/F4.
"""

from __future__ import annotations

import hashlib
import json

import logging
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from core.memory.conversation_recall import ConversationRecallSearch, RecallResult
from modules.conversation_recall.render import render_recall_block, render_recall_summary

logger = logging.getLogger(__name__)

# Por quantos turnos sem uso o cursor de recall continua vivo na sessão.
CURSOR_TTL_TURNS = 3


def _as_bool(raw: Any) -> bool:
    """`completo` chega como bool, "true" ou 1 dependendo do provider."""
    if isinstance(raw, bool):
        return raw
    if raw is None:
        return False
    return str(raw).strip().lower() in ("true", "1", "sim", "yes")


def parse_before(raw: Any) -> datetime | None:
    """Lê o ``before`` que o modelo mandou (ISO-8601), tolerante a lixo.

    O modelo às vezes devolve "2026-08-01T19:00:40Z" ou com offset; o banco
    guarda naive-UTC, então normaliza para naive.
    """
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        parsed = datetime.fromisoformat(text)
    except ValueError:
        logger.warning("[Recall] `before` inválido: %r — ignorado", raw)
        return None
    if parsed.tzinfo is not None:
        from datetime import timezone

        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


class ConversationRecallExecutor:
    """Executa `conversation_recall` contra o arquivo de conversas do usuário."""

    def __init__(self, db: Any, embeddings: Any = None, indice: Any = None) -> None:
        self._db = db
        self._search = ConversationRecallSearch(db=db, embeddings=embeddings, indice=indice)
        self._user_id: UUID | None = None
        self._session_id: UUID | None = None
        self._history_ids: tuple[UUID, ...] = ()
        # O executor nasce a cada turno (CognitiveReadExecutor), então isto conta
        # as páginas de continuação DESTE turno. Ver `_teto_de_paginas`.
        self._paginas_no_turno = 0
        self._proximas_before: set[datetime] = set()
        self._restantes: int | None = None
        self._parada_marcada = False

    def set_context(
        self, user_id: UUID | None, session_id: UUID | None = None,
        history_ids: list[str] | None = None,
    ) -> None:
        self._user_id = user_id
        self._session_id = session_id
        self._history_ids = tuple(UUID(str(mid)) for mid in (history_ids or []))

    async def execute(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool_name != "conversation_recall":
            raise ValueError(f"Unknown conversation_recall tool: {tool_name}")
        if not self._user_id:
            raise ValueError("conversation_recall requer um usuário identificado.")

        query = str(arguments.get("query") or "").strip()
        if not query:
            raise ValueError("conversation_recall requer 'query' não-vazia.")
        before = parse_before(arguments.get("before"))
        completo = _as_bool(arguments.get("completo"))
        conversa = str(arguments.get("conversa") or "").strip() or None
        token = str(arguments.get("cursor") or "").strip()

        if self._teto_de_paginas(token, before, conversa):
            await self._marcar_parada_no_teto()
            return self.to_payload(RecallResult(
                query=query, terms=[], total_sessions=self._restantes or 0,
                error="teto_de_paginas_no_turno",
            ))

        from shared.config import get_settings

        settings = get_settings()
        current_before: datetime | None = None
        sessoes_ja_exibidas: tuple[UUID, ...] = ()
        if token:
            anterior = await self._ler_cursor_vetorial(token, query) if not (conversa or arguments.get("before")) else None
            if anterior is None:
                return self.to_payload(RecallResult(query=query, terms=[], error="cursor_vetorial_indisponivel"))
            cursor, sessoes_ja_exibidas = anterior
            query = cursor["query"]
            before = parse_before(cursor.get("before"))
            current_before = parse_before(cursor.get("current_before"))
            anteriores = (UUID(mid) for mid in cursor.get("history_ids", []))
            self._history_ids = tuple(dict.fromkeys((*self._history_ids, *anteriores)))
        elif getattr(settings, "conversation_recall_include_current_session", True):
            current_before = await self._current_turn_cutoff()
        result = await self._search.search(
            user_id=self._user_id,
            query=query,
            before=before,
            exclude_session_id=self._session_id,
            current_session_before=current_before,
            excluded_message_ids=self._history_ids,
            limit_sessions=getattr(settings, "conversation_recall_sessions_per_page", 3),
            per_session=(
                # Focar numa conversa só faz sentido se vier MAIS do que veio
                # antes — senão a segunda chamada devolve os mesmos trechos.
                getattr(settings, "conversation_recall_excerpts_focused", 12)
                if conversa
                else getattr(settings, "conversation_recall_excerpts_per_session", 4)
            ),
            full_excerpts=completo,
            only_session=conversa,
            sessoes_ja_exibidas=sessoes_ja_exibidas,
        )
        if not conversa and not result.error:
            salvo = await self._save_cursor(
                result, before, current_before, sessoes_ja_exibidas, token or None,
            )
            if token and not salvo:
                return self.to_payload(RecallResult(query=query, terms=[], error="cursor_vetorial_indisponivel"))
            if result.next_before is not None:
                self._proximas_before.add(result.next_before)
            self._restantes = max(result.total_sessions - len(result.window), 0)
        return self.to_payload(result, current_session_id=self._session_id)

    def _teto_de_paginas(self, token: str, before: datetime | None, conversa: str | None) -> bool:
        """A continuação passa do teto de páginas deste turno?

        Falha fai_20261205_jzy6: depois de "não era essa conversa, procura outra",
        o modelo encadeou o cursor da página 2 até a 9 no mesmo turno (9 rodadas,
        34 s) procurando um assunto que não aparecia, sem perguntar nada. Continuação
        é a chamada com ``cursor`` (trilho vetorial) ou com o ``before`` que este
        turno devolveu como próxima página (trilho por palavra). Uma busca nova, ou
        focada numa conversa, não conta. Passado o teto, a chamada não busca e não
        gasta o cursor salvo: a próxima mensagem do usuário continua dali.
        """
        if conversa:
            return False
        if not (token or (before is not None and before in self._proximas_before)):
            return False
        from shared.ajustes import ajustes

        teto = ajustes().indice.recall_paginas_por_turno
        if self._paginas_no_turno >= teto:
            logger.info("[Recall] teto de %d página(s) por turno: continuação recusada", teto)
            return True
        self._paginas_no_turno += 1
        return False

    async def _marcar_parada_no_teto(self) -> None:
        """Marca no cursor salvo que o turno parou no teto com página por abrir.

        A resposta oferece seguir, e o "pode continuar" do turno seguinte não casa
        com os gatilhos de rejeição ("não era essa"). Com a marca, o
        ``ai_service`` reconhece o pedido e entrega o cursor ao modelo. A marca
        vale um turno: o desconto de turnos do cursor a tira.
        """
        if self._session_id is None or self._parada_marcada:
            return
        try:
            sess = await self._db.get_conversation_session(self._session_id)
            cursor = dict(((getattr(sess, "extra_metadata", None) or {}).get("recall")) or {}) if sess else {}
            if not (cursor.get("next_cursor") or cursor.get("next_before")):
                return
            self._parada_marcada = bool(await self._db.merge_session_metadata(
                self._session_id, {"recall": {**cursor, "parou_no_teto": True}},
                user_id=self._user_id, expected={"recall": cursor},
            ))
        except Exception as e:  # noqa: BLE001 — cursor nunca derruba o turno
            logger.warning("[Recall] marca do teto no cursor falhou: %s", e)

    async def _current_turn_cutoff(self) -> datetime | None:
        """Instante da mensagem que abriu o turno de agora.

        Tudo da sessão atual que for ANTERIOR a isso pode ser pesquisado; a
        pergunta de agora fica de fora, que é o que evitava a circularidade
        quando a solução era banir a sessão inteira.

        A mensagem do usuário já foi gravada quando o cognitivo chega aqui, então
        o `max(created_at)` da sessão É o turno atual. Best-effort: sem o corte,
        cai no comportamento antigo (sessão atual inteira fora).
        """
        if self._session_id is None:
            return None
        try:
            from sqlalchemy import text

            async with self._db.get_session() as db:
                res = await db.execute(
                    text(
                        "SELECT max(created_at) AS ts FROM conversation_message "
                        "WHERE session_id = :sid"
                    ),
                    {"sid": str(self._session_id)},
                )
                row = res.fetchone()
                return row[0] if row else None
        except Exception as e:  # noqa: BLE001 — nunca derruba a busca
            logger.warning("[Recall] corte do turno atual indisponível: %s", e)
            return None

    # ── payload ───────────────────────────────────────────────────────

    def to_payload(
        self, result: RecallResult, current_session_id: Any = None
    ) -> dict[str, Any]:
        """Resultado da tool.

        ``bloco`` é o corpo que o loop cognitivo injeta como SYSTEM (fora do
        histórico); ``resumo`` é o que fica no slot de resultado de tool. O
        resto é metadado para o log e para o cursor.
        """
        tem_mais = result.has_more and (result.track != "indice_vetor" or bool(result.next_cursor))
        trechos = sorted({
            (str(sessao.session_id), trecho.created_at.isoformat(), trecho.role, trecho.content)
            for sessao in result.window for trecho in sessao.excerpts
        })
        assinatura = hashlib.sha256(json.dumps(trechos, ensure_ascii=False).encode()).hexdigest()
        return {
            "assinatura_acertos": None if result.error else assinatura,
            "resumo": render_recall_summary(result),
            "bloco": render_recall_block(
                result, current_session_id=current_session_id
            ),
            "encontrou": result.found,
            "total_conversas": result.total_sessions,
            "total_mensagens": result.total_messages,
            "termos": result.terms,
            "trilho": result.track,
            "tem_mais": tem_mais,
            "proxima_busca_before": (
                result.next_before.isoformat() if result.next_before else None
            ),
            "proxima_busca_cursor": result.next_cursor,
            "erro": result.error,
        }

    # ── cursor ────────────────────────────────────────────────────────

    async def _ler_cursor_vetorial(
        self, token: str, query: str,
    ) -> tuple[dict[str, Any], tuple[UUID, ...]] | None:
        if self._session_id is None:
            return None
        try:
            sess = await self._db.get_conversation_session(self._session_id)
            if sess is None or sess.user_id != self._user_id:
                return None
            cursor = (sess.extra_metadata or {}).get("recall") or {}
            if (
                cursor.get("next_cursor") != token or int(cursor.get("turns_left") or 0) <= 0
                or " ".join(cursor["query"].casefold().split()) != " ".join(query.casefold().split())
            ):
                return None
            vistas = tuple(dict.fromkeys(UUID(sid) for sid in cursor["seen_sessions"]))
            return (cursor, vistas) if vistas else None
        except Exception as exc:
            logger.warning("[Recall] leitura da página vetorial falhou: %s", type(exc).__name__)
            return None

    async def _save_cursor(
        self, result: RecallResult, before: datetime | None, current_before: datetime | None,
        sessoes_ja_exibidas: tuple[UUID, ...], anterior: str | None,
    ) -> bool:
        """Persiste onde esta busca parou, para o "foi antes ainda" continuar.

        Best-effort: falhar aqui não pode derrubar o turno — no pior caso a
        próxima página recomeça do topo.
        """
        if self._session_id is None:
            return False
        novo = uuid4().hex if result.track == "indice_vetor" and result.has_more and result.window else None
        vistas = dict.fromkeys((*sessoes_ja_exibidas, *(s.session_id for s in result.window)))
        cursor = {
            "query": result.query,
            "terms": result.terms,
            "before": before.isoformat() if before else None,
            "current_before": current_before.isoformat() if current_before else None,
            "history_ids": [str(mid) for mid in self._history_ids],
            "next_before": result.next_before.isoformat() if result.next_before else None,
            "next_cursor": novo,
            "has_more": result.has_more,
            "seen_sessions": [str(s) for s in vistas],
            "turns_left": CURSOR_TTL_TURNS,
        }
        esperado = {"recall": {"next_cursor": anterior}} if anterior else None
        try:
            salvo = await self._db.merge_session_metadata(
                self._session_id, {"recall": cursor}, user_id=self._user_id, expected=esperado,
            )
            if salvo:
                result.next_cursor = novo
            return salvo
        except Exception as e:  # noqa: BLE001 — cursor nunca derruba o turno
            logger.warning("[Recall] persistência do cursor falhou: %s", e)
            return False
