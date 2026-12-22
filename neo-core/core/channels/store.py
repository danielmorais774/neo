"""Canais e blocos no banco (docs/canais-plan.md §3, §8).

Um canal agrega sessões de um tipo; cada sessão dele é um bloco
(``conversation_session.channel_id`` + ``session_key``). SQL direto, como a fila
de atenção: o model ``ConversationSession`` não conhece estas colunas, então
nada do que já lê sessão depende da migration ``ub3c4d5e6f7a``.

- ``session_for``: acha ou cria o bloco de uma chave. É por onde todo produtor
  (contato da atenção, conversa de tarefa) chega a um canal.
- ``attach``: põe uma sessão que já existe num bloco (a conversa da tarefa que a
  F1 da agenda criou antes dos canais).
- ``list_channels`` / ``list_blocks``: o que a API de §8 devolve.
- ``create_channel`` / ``rename_channel`` / ``delete_channel``: canal que ELE
  criou no desktop (§8.1). Apagar é esconder (``kind = 'deleted'``).
- ``delete_block``: remove um bloco da vista e do roteador (§8.2), também
  escondendo (``session_metadata.deleted_at``).

Os canais padrão (``geral``, ``agenda``) são semeados por usuário no primeiro uso.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from core.channels.keys import AGENDA, GERAL, Block

logger = logging.getLogger(__name__)

#: Serviço das sessões de bloco do #geral. Fora da lista de conversas do desktop.
CHANNEL_SERVICE = "neo-channel"

GENERAL = "general"
SCHEDULE = "schedule"
#: Canal apagado por ele: some de toda leitura, e os blocos ficam no banco.
DELETED = "deleted"


@dataclass(frozen=True)
class ChannelSpec:
    slug: str
    name: str
    #: ``general`` abre bloco novo sozinho; ``schedule`` só tem blocos de tarefa.
    kind: str
    #: O Live pode abrir neste canal (C4).
    live: bool
    position: int


DEFAULT_CHANNELS: tuple[ChannelSpec, ...] = (
    ChannelSpec(GERAL, "geral", GENERAL, True, 0),
    ChannelSpec(AGENDA, "agenda", SCHEDULE, False, 1),
)


NAME_MAX = 32

#: Slugs que são trecho fixo das rotas de ``/api/v1/channels``.
_RESERVED_SLUGS = frozenset({"messages", "stats"})


class ChannelError(ValueError):
    """Nome de canal que não serve."""


class ChannelExistsError(ChannelError):
    """Já há um canal com esse nome."""


class ChannelNotFoundError(ChannelError):
    """Não há canal vivo com esse slug."""


class ChannelBusyError(ChannelError):
    """Há trabalho que ainda vai escrever num bloco do canal."""


def channel_slug(name: str) -> str:
    """``"Casa & Obras"`` → ``"casa-obras"``: sem acento, minúsculas, hífen."""
    plain = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")


def _name_and_slug(name: str) -> tuple[str, str]:
    """O nome limpo e o slug dele; ``ChannelError`` se o nome não serve."""
    name = " ".join((name or "").split()).lstrip("#").strip()
    slug = channel_slug(name)
    if not slug:
        raise ChannelError("o nome precisa ter pelo menos uma letra ou número")
    if len(name) > NAME_MAX:
        raise ChannelError(f"o nome tem no máximo {NAME_MAX} caracteres")
    if slug in _RESERVED_SLUGS:
        raise ChannelError(f"\"{name}\" é um nome reservado")
    return name, slug


class BlockNotFoundError(ValueError):
    """Não há bloco visível com esse id para este dono."""


class BlockBusyError(ValueError):
    """Há trabalho que ainda vai escrever no bloco."""


class ChannelStore:
    def __init__(self, db: Any) -> None:
        self.db = db

    async def ensure(self, user_id: UUID) -> dict[str, UUID]:
        """Semeia os canais padrão do usuário (idempotente) e devolve ``slug → id``."""
        from sqlalchemy import text

        async with self.db.get_session() as session:
            for spec in DEFAULT_CHANNELS:
                await session.execute(
                    text(
                        "INSERT INTO channel (id, user_id, slug, name, kind, live, position, created_at) "
                        "VALUES (:id, :u, :slug, :name, :kind, :live, :pos, now()) "
                        "ON CONFLICT (user_id, slug) DO NOTHING"
                    ),
                    {"id": uuid4(), "u": user_id, "slug": spec.slug, "name": spec.name, "kind": spec.kind,
                     "live": spec.live, "pos": spec.position},
                )
            rows = (await session.execute(
                text("SELECT slug, id FROM channel WHERE user_id = :u AND kind <> 'deleted'"), {"u": user_id},
            )).all()
            await session.commit()
        return {r[0]: r[1] for r in rows}

    async def _channel_id(self, user_id: UUID, slug: str) -> UUID:
        ids = await self.ensure(user_id)
        if slug not in ids:
            raise ValueError(f"canal desconhecido: {slug!r}")
        return ids[slug]

    async def create_channel(self, user_id: UUID, name: str) -> dict[str, Any]:
        """Canal novo do usuário: ``general`` (blocos por assunto), sem Live, no fim da lista."""
        from sqlalchemy import text

        name, slug = _name_and_slug(name)
        await self.ensure(user_id)  # os padrão ficam antes na ordem
        async with self.db.get_session() as session:
            row = (await session.execute(
                text(
                    "INSERT INTO channel (id, user_id, slug, name, kind, live, position, created_at) "
                    "SELECT :id, :u, :slug, :name, :kind, false, COALESCE(MAX(position), -1) + 1, now() "
                    "FROM channel WHERE user_id = :u "
                    "ON CONFLICT (user_id, slug) DO NOTHING RETURNING position"
                ),
                {"id": uuid4(), "u": user_id, "slug": slug, "name": name, "kind": GENERAL},
            )).first()
            await session.commit()
        if row is None:
            raise ChannelExistsError(f"já existe o canal #{slug}")
        logger.info("[channels] canal novo #%s (%s)", slug, name)
        return {"slug": slug, "name": name, "kind": GENERAL, "live": False, "position": row[0],
                "blocks": 0, "last_activity_at": None}

    async def _own_channel(self, user_id: UUID, slug: str) -> tuple[UUID, dict[str, UUID]]:
        """O id de um canal que ele pode mudar, e o mapa ``slug → id`` dos vivos.

        Os padrão ficam de fora: o contato, a agenda e a wake word os procuram
        pelo slug, e ``ensure`` os semearia de novo.
        """
        if slug in {spec.slug for spec in DEFAULT_CHANNELS}:
            raise ChannelError(f"o canal #{slug} é do Neo: não dá para renomear nem apagar")
        ids = await self.ensure(user_id)
        if slug not in ids:
            raise ChannelNotFoundError(f"canal desconhecido: {slug!r}")
        return ids[slug], ids

    async def rename_channel(self, user_id: UUID, slug: str, name: str) -> dict[str, Any]:
        """Troca o nome e o slug; os blocos seguem ligados pelo id do canal."""
        from sqlalchemy import text

        name, new_slug = _name_and_slug(name)
        channel_id, ids = await self._own_channel(user_id, slug)
        if new_slug != slug and new_slug in ids:
            raise ChannelExistsError(f"já existe o canal #{new_slug}")
        async with self.db.get_session() as session:
            await session.execute(
                text("UPDATE channel SET name = :name, slug = :slug WHERE id = :id"),
                {"name": name, "slug": new_slug, "id": channel_id},
            )
            await session.commit()
        logger.info("[channels] canal #%s renomeado para #%s (%s)", slug, new_slug, name)
        return {"slug": new_slug, "name": name, "previous_slug": slug}

    async def delete_channel(self, user_id: UUID, slug: str) -> dict[str, Any]:
        """Esconde o canal (``kind = 'deleted'``); blocos e mensagens ficam no banco.

        O slug ganha um sufixo com ``~`` (que ``channel_slug`` nunca gera), para o
        nome poder ser usado de novo. Recusa com trabalho aberto num bloco: o
        resultado cairia num lugar que ele não vê.
        """
        from sqlalchemy import text

        channel_id, _ = await self._own_channel(user_id, slug)
        async with self.db.get_session() as session:
            blocks = [r[0] for r in (await session.execute(
                text("SELECT id FROM conversation_session WHERE channel_id = :c"), {"c": channel_id},
            )).all()]
        for sid in blocks:
            aberto = await self.db.count_open_work_for_session(sid)
            if aberto["jobs"] or aberto["agendas"]:
                raise ChannelBusyError(
                    f"o canal #{slug} tem tarefa em andamento num bloco. Espere terminar ou cancele antes de apagar."
                )
        async with self.db.get_session() as session:
            await session.execute(
                text("UPDATE channel SET kind = :kind, slug = :slug, live = false WHERE id = :id"),
                {"kind": DELETED, "slug": f"{slug}~{uuid4().hex[:6]}", "id": channel_id},
            )
            await session.commit()
        logger.info("[channels] canal #%s apagado (escondido, %d bloco(s) mantido(s))", slug, len(blocks))
        return {"deleted": True, "slug": slug, "blocks": len(blocks)}

    async def delete_block(self, user_id: UUID, session_id: UUID) -> dict[str, Any]:
        """Remove um bloco: some do canal e do roteador; sessão e mensagens ficam no banco.

        A chave ganha um sufixo com ``~``: o produtor dessa chave (bom dia do dia,
        tarefa, ponte) abre um bloco novo em vez de escrever no escondido. Recusa
        com job aberto ou tarefa ligada, como o "Apagar" de uma conversa.
        """
        from sqlalchemy import text

        async with self.db.get_session() as session:
            row = (await session.execute(
                text("SELECT s.session_key FROM conversation_session s JOIN channel c ON c.id = s.channel_id "
                     "WHERE s.id = :id AND c.user_id = :u AND c.kind <> 'deleted' "
                     "AND s.session_metadata->>'deleted_at' IS NULL"),
                {"id": session_id, "u": user_id},
            )).first()
        if row is None:
            raise BlockNotFoundError("bloco não encontrado")
        aberto = await self.db.count_open_work_for_session(session_id)
        if aberto["agendas"]:
            raise BlockBusyError("este bloco é de uma tarefa agendada ligada. Pause ou apague a tarefa antes.")
        if aberto["jobs"]:
            raise BlockBusyError("há tarefa em andamento neste bloco. Espere terminar ou cancele antes de remover.")
        key = f"{row[0][:190]}~{uuid4().hex[:6]}" if row[0] else None
        async with self.db.get_session() as session:
            await session.execute(
                text("UPDATE conversation_session SET status = 'closed', ended_at = now(), session_key = :k, "
                     "session_metadata = COALESCE(session_metadata, '{}'::jsonb) || CAST(:m AS jsonb) "
                     "WHERE id = :id"),
                {"id": session_id, "k": key,
                 "m": json.dumps({"deleted_at": datetime.utcnow().isoformat()})},
            )
            await session.commit()
        logger.info("[channels] bloco %s (%s) removido (escondido)", session_id, row[0])
        return {"deleted": True, "session_id": str(session_id)}

    async def session_for(
        self,
        user_id: UUID,
        block: Block,
        *,
        metadata: dict[str, Any] | None = None,
        service: str = CHANNEL_SERVICE,
    ) -> UUID:
        """O id da sessão do bloco ``block``: a que já existe, ou uma nova.

        Bloco encerrado volta a ficar ativo: quem chama vai escrever nele
        (§6, "reabre quando um produtor manda mensagem"). As palavras novas do
        assunto se somam às que o bloco já tinha.
        """
        from sqlalchemy import text

        channel_id = await self._channel_id(user_id, block.channel)
        meta = {**(metadata or {}), "title": block.title, "keywords": list(block.keywords)}
        async with self.db.get_session() as session:
            row = (await session.execute(
                text("SELECT id, status, session_metadata FROM conversation_session "
                     "WHERE channel_id = :c AND session_key = :k"),
                {"c": channel_id, "k": block.key},
            )).first()
            if row is not None:
                sid, status, old = row[0], row[1], dict(row[2] or {})
                words = list(dict.fromkeys([*(old.get("keywords") or []), *block.keywords]))
                await session.execute(
                    text("UPDATE conversation_session SET status = 'active', ended_at = NULL, "
                         "session_metadata = COALESCE(session_metadata, '{}'::jsonb) || CAST(:m AS jsonb) "
                         "WHERE id = :id"),
                    {"id": sid, "m": json.dumps({"keywords": words}, ensure_ascii=False)},
                )
                await session.commit()
                if status != "active":
                    logger.info("[channels] bloco %s (%s) reaberto", block.key, sid)
                return sid

            new_id = uuid4()
            created = (await session.execute(
                text(
                    "INSERT INTO conversation_session (id, user_id, service, status, message_count, started_at, "
                    "last_activity_at, session_metadata, channel_id, session_key) "
                    "VALUES (:id, :u, :svc, 'active', 0, now(), now(), CAST(:m AS jsonb), :c, :k) "
                    "ON CONFLICT (channel_id, session_key) WHERE session_key IS NOT NULL DO NOTHING "
                    "RETURNING id"
                ),
                {"id": new_id, "u": user_id, "svc": service, "m": json.dumps(meta, ensure_ascii=False),
                 "c": channel_id, "k": block.key},
            )).first()
            if created is None:  # outro produtor criou no mesmo instante
                created = (await session.execute(
                    text("SELECT id FROM conversation_session WHERE channel_id = :c AND session_key = :k"),
                    {"c": channel_id, "k": block.key},
                )).first()
            await session.commit()
        logger.info("[channels] bloco novo #%s %s → %s", block.channel, block.key, created[0])
        return created[0]

    async def attach(self, user_id: UUID, session_id: UUID, block: Block) -> UUID:
        """Põe a sessão ``session_id`` no bloco ``block`` e devolve o id do bloco.

        Se o canal já tem um bloco com essa chave (outra sessão), é ele que vale e a
        sessão passada fica como está: uma chave, um bloco.
        """
        from sqlalchemy import text

        channel_id = await self._channel_id(user_id, block.channel)
        async with self.db.get_session() as session:
            row = (await session.execute(
                text("SELECT id FROM conversation_session WHERE channel_id = :c AND session_key = :k"),
                {"c": channel_id, "k": block.key},
            )).first()
            if row is not None:
                return row[0]
            meta = {"title": block.title, "keywords": list(block.keywords)}
            await session.execute(
                text("UPDATE conversation_session SET channel_id = :c, session_key = :k, "
                     "session_metadata = COALESCE(session_metadata, '{}'::jsonb) || CAST(:m AS jsonb) "
                     "WHERE id = :id AND channel_id IS NULL"),
                {"c": channel_id, "k": block.key, "id": session_id, "m": json.dumps(meta, ensure_ascii=False)},
            )
            await session.commit()
        logger.info("[channels] sessão %s entrou no bloco #%s %s", session_id, block.channel, block.key)
        return session_id

    async def channel_kind(self, user_id: UUID, slug: str) -> str:
        from sqlalchemy import text

        await self._channel_id(user_id, slug)
        async with self.db.get_session() as session:
            kind = (await session.execute(
                text("SELECT kind FROM channel WHERE user_id = :u AND slug = :s"), {"u": user_id, "s": slug},
            )).scalar()
        return str(kind or GENERAL)

    async def new_block(self, user_id: UUID, slug: str, *, title: str, keywords: tuple[str, ...] = ()) -> UUID:
        """Bloco de um assunto novo que ELE abriu (R6): sem chave, achado depois pelo roteador."""
        from sqlalchemy import text

        channel_id = await self._channel_id(user_id, slug)
        meta = {"title": title, "keywords": list(keywords)}
        new_id = uuid4()
        async with self.db.get_session() as session:
            await session.execute(
                text(
                    "INSERT INTO conversation_session (id, user_id, service, status, message_count, started_at, "
                    "last_activity_at, session_metadata, channel_id, session_key) "
                    "VALUES (:id, :u, :svc, 'active', 0, now(), now(), CAST(:m AS jsonb), :c, NULL)"
                ),
                {"id": new_id, "u": user_id, "svc": CHANNEL_SERVICE, "m": json.dumps(meta, ensure_ascii=False),
                 "c": channel_id},
            )
            await session.commit()
        logger.info("[channels] bloco novo #%s \"%s\" → %s", slug, title, new_id)
        return new_id

    async def add_keywords(self, session_id: UUID, words: tuple[str, ...]) -> None:
        """O "mover" ensina: as palavras da mensagem passam a ser assunto do bloco (R3)."""
        from sqlalchemy import text

        if not words:
            return
        async with self.db.get_session() as session:
            old = (await session.execute(
                text("SELECT session_metadata FROM conversation_session WHERE id = :id"), {"id": session_id},
            )).scalar()
            merged = list(dict.fromkeys([*((old or {}).get("keywords") or []), *words]))[:40]
            await session.execute(
                text("UPDATE conversation_session SET session_metadata = "
                     "COALESCE(session_metadata, '{}'::jsonb) || CAST(:m AS jsonb) WHERE id = :id"),
                {"id": session_id, "m": json.dumps({"keywords": merged}, ensure_ascii=False)},
            )
            await session.commit()

    async def recent_results(self, session_id: UUID, n: int = 3, max_chars: int = 600) -> list[dict[str, Any]]:
        """As últimas falas do Neo num bloco (o contexto do bloco-ponte, D3)."""
        from sqlalchemy import text

        async with self.db.get_session() as session:
            rows = (await session.execute(
                text("SELECT content, created_at FROM conversation_message WHERE session_id = :id "
                     "AND role = 'assistant' AND content <> '' ORDER BY created_at DESC LIMIT :n"),
                {"id": session_id, "n": n},
            )).all()
        return [{"content": (r[0] or "")[:max_chars], "created_at": _iso(r[1])} for r in reversed(rows)]

    async def move_message(self, user_id: UUID, message_id: UUID, target: UUID | str) -> dict[str, Any]:
        """Leva a mensagem DELE e a resposta do Neo a ela para outro bloco (ou um novo).

        Conta como correção do roteador (``msg_metadata.channel_route.moved``, a
        medida da C5) e ensina as palavras da mensagem ao bloco de destino.
        """
        from sqlalchemy import text

        from core.channels.router import subject_terms

        async with self.db.get_session() as session:
            msg = (await session.execute(
                text("SELECT m.id, m.session_id, m.role, m.content, m.created_at, m.msg_metadata, "
                     "s.user_id, s.channel_id, c.slug FROM conversation_message m "
                     "JOIN conversation_session s ON s.id = m.session_id "
                     "LEFT JOIN channel c ON c.id = s.channel_id WHERE m.id = :id"),
                {"id": message_id},
            )).mappings().first()
        if msg is None or msg["user_id"] != user_id:
            raise MoveError("mensagem não encontrada")
        if msg["channel_id"] is None:
            raise MoveError("só mensagem de canal pode ser movida")
        if msg["role"] != "user":
            raise MoveError("só a mensagem dele se move (a resposta vai junto)")

        words = tuple(subject_terms(msg["content"]))[:8]
        if target == "new":
            words_title = " ".join((msg["content"] or "").split()[:7])
            target_id = await self.new_block(user_id, msg["slug"], title=words_title or "Conversa", keywords=words)
        else:
            target_id = target if isinstance(target, UUID) else UUID(str(target))
            async with self.db.get_session() as session:
                ok = (await session.execute(
                    text("SELECT 1 FROM conversation_session s JOIN channel c ON c.id = s.channel_id "
                         "WHERE s.id = :t AND c.user_id = :u AND c.kind <> 'deleted' "
                         "AND s.session_metadata->>'deleted_at' IS NULL"),
                    {"t": target_id, "u": user_id},
                )).first()
            if not ok:
                raise MoveError("bloco de destino não encontrado")
        source_id = msg["session_id"]
        if target_id == source_id:
            raise MoveError("a mensagem já está nesse bloco")

        async with self.db.get_session() as session:
            # A resposta: o que o Neo disse depois dela, até a próxima mensagem dele.
            nxt = (await session.execute(
                text("SELECT MIN(created_at) FROM conversation_message WHERE session_id = :s "
                     "AND role = 'user' AND created_at > :t"),
                {"s": source_id, "t": msg["created_at"]},
            )).scalar()
            ids = [r[0] for r in (await session.execute(
                text("SELECT id FROM conversation_message WHERE session_id = :s AND created_at >= :t "
                     + ("AND created_at < :n " if nxt else "")
                     + "ORDER BY created_at"),
                {"s": source_id, "t": msg["created_at"], **({"n": nxt} if nxt else {})},
            )).all()]
            route_meta = dict((msg["msg_metadata"] or {}).get("channel_route") or {})
            route_meta.update({"moved": True, "moved_from": str(source_id), "moved_to": str(target_id),
                               "moved_at": datetime.utcnow().isoformat()})
            await session.execute(
                text("UPDATE conversation_message SET session_id = :t WHERE id = ANY(:ids)"),
                {"t": target_id, "ids": ids},
            )
            await session.execute(
                text("UPDATE conversation_message_chunk SET session_id = :t WHERE message_id = ANY(:ids)"),
                {"t": target_id, "ids": ids},
            )
            await session.execute(
                # `null` do JSON vira objeto antes do `||` (senão o resultado é lista).
                text("UPDATE conversation_message SET msg_metadata = (CASE WHEN jsonb_typeof(msg_metadata) = 'object' THEN msg_metadata ELSE '{}'::jsonb END) "
                     "|| CAST(:m AS jsonb) WHERE id = :id"),
                {"id": message_id, "m": json.dumps({"channel_route": route_meta}, ensure_ascii=False)},
            )
            for sid in (source_id, target_id):
                await session.execute(
                    text("UPDATE conversation_session SET message_count = "
                         "(SELECT COUNT(*) FROM conversation_message WHERE session_id = :s), "
                         "last_activity_at = GREATEST(last_activity_at, COALESCE("
                         "(SELECT MAX(created_at) FROM conversation_message WHERE session_id = :s), last_activity_at)) "
                         "WHERE id = :s"),
                    {"s": sid},
                )
            await session.commit()
        await self.add_keywords(target_id, words)
        logger.info("[channels] mensagem %s movida %s → %s (%d mensagem(ns))", message_id, source_id, target_id,
                    len(ids))
        return {"moved": [str(i) for i in ids], "from": str(source_id), "to": str(target_id)}

    async def route_stats(self, user_id: UUID, *, days: float = 7) -> dict[str, Any]:
        """A medida da C5: quantas mensagens o roteador mandou, por regra, e quantas foram movidas."""
        from sqlalchemy import text

        async with self.db.get_session() as session:
            rows = (await session.execute(
                text(
                    "SELECT m.msg_metadata->'channel_route'->>'rule' AS rule, "
                    "       COUNT(*) AS routed, "
                    "       COUNT(*) FILTER (WHERE (m.msg_metadata->'channel_route'->>'moved')::boolean) AS moved "
                    "FROM conversation_message m WHERE m.user_id = :u AND m.role = 'user' "
                    "AND m.msg_metadata ? 'channel_route' "
                    "AND m.created_at > now() - make_interval(days => :d) GROUP BY 1 ORDER BY 1"
                ),
                {"u": user_id, "d": int(max(1, days))},
            )).mappings().all()
            # A sombra do juiz de contexto (J2): o voto gravado em cada mensagem roteada.
            votos = (await session.execute(
                text(
                    "SELECT m.msg_metadata->'channel_route'->>'rule' AS rule, "
                    "       m.msg_metadata->'channel_route'->'judge' AS judge, "
                    "       m.msg_metadata->'channel_route'->>'moved_to' AS moved_to, "
                    "       NOT EXISTS (SELECT 1 FROM conversation_message p WHERE p.session_id = m.session_id "
                    "                   AND p.created_at < m.created_at) AS first "
                    "FROM conversation_message m WHERE m.user_id = :u AND m.role = 'user' "
                    "AND m.msg_metadata->'channel_route' ? 'judge' "
                    "AND m.created_at > now() - make_interval(days => :d)"
                ),
                {"u": user_id, "d": int(max(1, days))},
            )).mappings().all()
        by_rule = {r["rule"]: {"routed": int(r["routed"]), "moved": int(r["moved"])} for r in rows}
        routed = sum(v["routed"] for v in by_rule.values())
        moved = sum(v["moved"] for v in by_rule.values())
        judge = judge_stats([{**dict(v), "judge": v["judge"] if isinstance(v["judge"], dict)
                              else (json.loads(v["judge"]) if v["judge"] else None)} for v in votos])
        return {"days": days, "routed": routed, "moved": moved,
                "accuracy": round(1 - moved / routed, 3) if routed else None, "by_rule": by_rule,
                "judge": judge}

    async def block_of(self, session_id: UUID) -> tuple[str | None, str | None]:
        """``(slug do canal, chave)`` da sessão; ``(None, None)`` fora de canal."""
        from sqlalchemy import text

        async with self.db.get_session() as session:
            row = (await session.execute(
                text("SELECT c.slug, s.session_key FROM conversation_session s "
                     "JOIN channel c ON c.id = s.channel_id WHERE s.id = :id"),
                {"id": session_id},
            )).first()
        return (row[0], row[1]) if row else (None, None)

    async def list_channels(self, user_id: UUID) -> list[dict[str, Any]]:
        from sqlalchemy import text

        await self.ensure(user_id)
        async with self.db.get_session() as session:
            rows = (await session.execute(
                text(
                    "SELECT c.slug, c.name, c.kind, c.live, c.position, "
                    "       COUNT(s.id) FILTER (WHERE s.message_count > 0) AS blocks, "
                    "       MAX(s.last_activity_at) FILTER (WHERE s.message_count > 0) AS last_activity_at "
                    "FROM channel c LEFT JOIN conversation_session s ON s.channel_id = c.id "
                    "AND s.session_metadata->>'deleted_at' IS NULL "
                    "WHERE c.user_id = :u AND c.kind <> 'deleted' GROUP BY c.id ORDER BY c.position, c.slug"
                ),
                {"u": user_id},
            )).mappings().all()
        return [
            {"slug": r["slug"], "name": r["name"], "kind": r["kind"], "live": r["live"],
             "position": r["position"], "blocks": int(r["blocks"] or 0),
             "last_activity_at": _iso(r["last_activity_at"])}
            for r in rows
        ]

    async def list_blocks(
        self,
        user_id: UUID,
        slug: str,
        *,
        before: datetime | None = None,
        limit: int = 20,
        messages: int = 3,
    ) -> list[dict[str, Any]]:
        """Os blocos de um canal, o mais recente primeiro, cada um com as últimas mensagens.

        Bloco sem mensagem nenhuma fica de fora (como na lista de conversas). No
        #agenda, cada bloco traz a tarefa dele (quando roda, se está ligada, o
        último resultado).
        """
        from sqlalchemy import text

        channel_id = await self._channel_id(user_id, slug)
        params: dict[str, Any] = {"c": channel_id, "lim": limit, "msgs": messages}
        before_sql = ""
        if before is not None:
            before_sql = "AND s.last_activity_at < :before "
            params["before"] = before
        async with self.db.get_session() as session:
            rows = (await session.execute(
                text(
                    "SELECT s.id, s.session_key, s.status, s.message_count, s.last_activity_at, s.started_at, "
                    "       s.session_metadata, s.topic_summary, "
                    "       t.id AS task_id, t.name AS task_name, t.enabled AS task_enabled, "
                    "       t.next_run_at AS task_next_run_at, t.last_status AS task_last_status, "
                    "       t.only_if_changed AS task_only_if_changed, t.run_count AS task_run_count, "
                    "       t.action_kind AS task_action_kind, t.schedule_kind AS task_schedule_kind, "
                    "       t.memory AS task_memory, t.memory_state AS task_memory_state, "
                    "       t.memory_state_at AS task_memory_state_at "
                    "FROM conversation_session s "
                    "LEFT JOIN scheduled_task t ON t.session_id = s.id "
                    "WHERE s.channel_id = :c AND s.message_count > 0 "
                    f"AND s.session_metadata->>'deleted_at' IS NULL {before_sql}"
                    "ORDER BY s.last_activity_at DESC LIMIT :lim"
                ),
                params,
            )).mappings().all()
            ids = [r["id"] for r in rows]
            recent: dict[UUID, list[dict[str, Any]]] = {i: [] for i in ids}
            if ids and messages > 0:
                msgs = (await session.execute(
                    text(
                        "SELECT session_id, id, role, content, created_at, msg_metadata FROM ("
                        "  SELECT m.*, ROW_NUMBER() OVER (PARTITION BY m.session_id ORDER BY m.created_at DESC) AS n "
                        "  FROM conversation_message m WHERE m.session_id = ANY(:ids) "
                        "  AND m.role IN ('user', 'assistant') AND m.content <> ''"
                        ") x WHERE n <= :msgs ORDER BY created_at"
                    ),
                    {"ids": ids, "msgs": messages},
                )).mappings().all()
                for m in msgs:
                    # Metadado que não é objeto (lista de um `||` antigo) não derruba o canal.
                    meta = m["msg_metadata"] if isinstance(m["msg_metadata"], dict) else {}
                    recent[m["session_id"]].append({
                        "id": str(m["id"]), "role": m["role"], "content": m["content"],
                        "created_at": _iso(m["created_at"]),
                        # O prompt da agenda não é dele: o desktop esconde (como no histórico).
                        "source": meta.get("source"),
                        # Mensagem dele: a regra que a trouxe para cá e se ele a moveu (C2).
                        "rule": (meta.get("channel_route") or {}).get("rule"),
                        "moved": bool((meta.get("channel_route") or {}).get("moved")),
                        # Fala da atenção: o gatilho e as conversas donas do que foi segurado (D5).
                        "trigger": meta.get("attention_trigger"),
                        "links": meta.get("attention_links") or [],
                        "input_source": meta.get("input_source"),
                        # Execução da agenda que ficou calada, e por quê (agenda F2/F3).
                        "silenced": meta.get("silenced") or None,
                        # Arquivo entregue (file_save, repasse da tarefa à parte): o botão de
                        # baixar. Mesma forma do histórico do chat (`_files_payload`).
                        "files": [
                            {"id": f.get("file_id"), "name": f.get("name"), "sizeBytes": f.get("size_bytes")}
                            for f in (meta.get("files") or []) if isinstance(f, dict) and f.get("file_id")
                        ],
                    })
        out = []
        for r in rows:
            meta = r["session_metadata"] or {}
            block: dict[str, Any] = {
                "session_id": str(r["id"]), "key": r["session_key"], "status": r["status"],
                "title": meta.get("title") or meta.get("task_name") or r["topic_summary"] or None,
                "keywords": meta.get("keywords") or [],
                "message_count": r["message_count"],
                "started_at": _iso(r["started_at"]), "last_activity_at": _iso(r["last_activity_at"]),
                "messages": recent.get(r["id"], []),
            }
            if r["task_id"] is not None:
                from types import SimpleNamespace

                from core.scheduler.memory import effective_memory

                ligada, motivo = effective_memory(SimpleNamespace(
                    action_kind=r["task_action_kind"], schedule_kind=r["task_schedule_kind"],
                    only_if_changed=r["task_only_if_changed"],
                ), bool(r["task_memory"]))
                block["task"] = {
                    "id": str(r["task_id"]), "name": r["task_name"], "enabled": r["task_enabled"],
                    "next_run_at": _iso(r["task_next_run_at"]), "last_status": r["task_last_status"],
                    "only_if_changed": r["task_only_if_changed"], "run_count": r["task_run_count"],
                    # A memória que vale e o estado que a próxima execução vai receber (agenda F2).
                    "memory": ligada, "memory_reason": motivo,
                    "memory_state": (r["task_memory_state"] or "") if ligada else "",
                    "memory_state_at": _iso(r["task_memory_state_at"]) if ligada else None,
                }
            out.append(block)
        return out


class MoveError(ValueError):
    """Pedido de "mover" que não dá para cumprir (mensagem ou bloco de outro dono, etc.)."""


async def route_candidates(db: Any, user_id: UUID, *, days: float = 30, limit: int = 80) -> list[Any]:
    """Os blocos de todos os canais do usuário que o roteador considera (C2).

    Para cada bloco: a última mensagem DELE (o prompt da agenda, ``source=schedule``,
    não conta) e a última fala do Neo. É o que as regras R2 (pergunta em aberto) e
    R5 (foco) precisam.
    """
    from sqlalchemy import text

    from core.channels.router import BlockView

    async with db.get_session() as session:
        rows = (await session.execute(
            text(
                "SELECT s.id, c.slug, s.session_key, s.session_metadata, s.last_activity_at, "
                "       lu.created_at AS last_user_at, la.content AS last_neo_text, la.created_at AS last_neo_at "
                "FROM conversation_session s JOIN channel c ON c.id = s.channel_id "
                "LEFT JOIN LATERAL (SELECT m.created_at FROM conversation_message m "
                "   WHERE m.session_id = s.id AND m.role = 'user' "
                "   AND COALESCE(m.msg_metadata->>'source', '') <> 'schedule' "
                "   ORDER BY m.created_at DESC LIMIT 1) lu ON true "
                "LEFT JOIN LATERAL (SELECT m.content, m.created_at FROM conversation_message m "
                "   WHERE m.session_id = s.id AND m.role = 'assistant' AND m.content <> '' "
                "   ORDER BY m.created_at DESC LIMIT 1) la ON true "
                "WHERE c.user_id = :u AND c.kind <> 'deleted' "
                "AND s.session_metadata->>'deleted_at' IS NULL "
                "AND s.last_activity_at > now() - make_interval(days => :d) "
                "ORDER BY s.last_activity_at DESC LIMIT :lim"
            ),
            {"u": user_id, "d": int(max(1, days)), "lim": limit},
        )).mappings().all()
    out = []
    for r in rows:
        meta = r["session_metadata"] or {}
        out.append(BlockView(
            session_id=r["id"], channel=r["slug"], key=r["session_key"],
            title=str(meta.get("title") or meta.get("task_name") or "Conversa"),
            keywords=tuple(str(k) for k in (meta.get("keywords") or [])),
            last_activity_at=_utc(r["last_activity_at"]), last_user_at=_utc(r["last_user_at"]),
            last_neo_text=r["last_neo_text"], last_neo_at=_utc(r["last_neo_at"]),
        ))
    return out


_SAVE_VOTE_SQL = """
UPDATE conversation_message
SET msg_metadata = jsonb_set(msg_metadata, '{channel_route,judge}', CAST(:v AS jsonb), true)
WHERE session_id = :s AND role = 'user' AND jsonb_typeof(msg_metadata) = 'object'
  AND msg_metadata->'channel_route'->>'route_id' = :rid
"""


async def save_route_vote(db: Any, session_id: UUID, route_id: str, vote: dict[str, Any], *,
                          wait_s: float) -> bool:
    """Grava o voto do juiz (sombra, J2) em ``msg_metadata.channel_route.judge`` da mensagem dele.

    A mensagem é salva pelo turno em paralelo com o voto: se ela ainda não está no
    banco, tenta de novo a cada segundo até ``wait_s``. ``False`` se não achou.
    """
    import asyncio
    import time

    from sqlalchemy import text

    fim = time.monotonic() + max(0.0, wait_s)
    params = {"s": session_id, "rid": route_id, "v": json.dumps(vote, ensure_ascii=False, default=str)}
    while True:
        try:
            async with db.get_session() as session:
                n = (await session.execute(text(_SAVE_VOTE_SQL), params)).rowcount
                await session.commit()
        except Exception as exc:  # noqa: BLE001 — a medida não pode derrubar nada
            logger.warning("[channels] voto do juiz não gravado: %s", exc)
            return False
        if n:
            return True
        if time.monotonic() >= fim:
            logger.info("[channels] voto do juiz sem a mensagem %s (route_id %s)", session_id, route_id)
            return False
        await asyncio.sleep(1.0)


async def last_message(db: Any, user_id: UUID, slug: str) -> tuple[UUID, str] | None:
    """``(id, role)`` da última mensagem do canal (em bloco não removido); ``None`` se não há.

    O prompt da agenda (``source=schedule``) não conta: não é ele falando, e uma
    execução sem resposta deixaria o canal parecendo "esperando o Neo" para sempre.
    """
    from sqlalchemy import text

    async with db.get_session() as session:
        row = (await session.execute(
            text("SELECT m.id, m.role FROM conversation_message m "
                 "JOIN conversation_session s ON s.id = m.session_id JOIN channel c ON c.id = s.channel_id "
                 "WHERE c.user_id = :u AND c.slug = :slug AND c.kind <> 'deleted' "
                 "AND s.session_metadata->>'deleted_at' IS NULL AND m.content <> '' "
                 "AND NOT (m.role = 'user' AND COALESCE(m.msg_metadata->>'source', '') = 'schedule') "
                 "ORDER BY m.created_at DESC LIMIT 1"),
            {"u": user_id, "slug": slug},
        )).first()
    return (row[0], row[1]) if row else None


def judge_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """A medida da sombra (J2): o modelo × o código, e o que ele dizia das mensagens movidas.

    ``rows``: ``{rule, judge, moved_to, first}`` de cada mensagem roteada com voto
    (``first`` = ela abriu o bloco onde está). "Certo na movida" = o modelo
    apontava para onde ele moveu a mensagem.
    """
    votos = [r for r in rows if isinstance(r.get("judge"), dict) and "dest" in r["judge"]]
    erros = [r for r in rows if isinstance(r.get("judge"), dict) and r["judge"].get("error")]
    ms = sorted(float(r["judge"]["ms"]) for r in votos if r["judge"].get("ms") is not None)
    by_rule: dict[str, dict[str, int]] = {}
    movidas = acertou = 0
    for r in votos:
        j = r["judge"]
        g = by_rule.setdefault(r["rule"] or "?", {"votes": 0, "agree": 0, "would_change": 0})
        g["votes"] += 1
        g["agree"] += j.get("dest") == j.get("code")
        g["would_change"] += bool(j.get("accepted"))
        if r.get("moved_to"):
            movidas += 1
            acertou += j.get("dest") == r["moved_to"] or (j.get("dest") == "novo" and bool(r.get("first")))
    return {
        "votes": len(votos), "errors": len(erros), "by_rule": by_rule,
        "moved": movidas, "moved_model_right": acertou,
        "ms_p50": ms[len(ms) // 2] if ms else None,
        "ms_p95": ms[min(len(ms) - 1, int(0.95 * len(ms)))] if ms else None,
    }


_BLOCK_MESSAGES_SQL = """
SELECT x.session_id, x.role, x.content, x.created_at
FROM unnest(CAST(:sids AS uuid[])) AS s(id)
CROSS JOIN LATERAL (
    SELECT m.session_id, m.role, m.content, m.created_at FROM conversation_message m
    WHERE m.session_id = s.id AND m.role IN ('user', 'assistant') AND m.content <> ''
      AND NOT (m.role = 'user' AND COALESCE(m.msg_metadata->>'source', '') = 'schedule')
      AND NOT (m.role = 'assistant' AND m.content LIKE ANY(CAST(:skip AS text[])))
    ORDER BY m.created_at DESC LIMIT :n
) x
"""


async def block_messages(db: Any, session_ids: list[UUID], *, per_block: int) -> dict[UUID, list[dict[str, Any]]]:
    """As últimas ``per_block`` mensagens de cada bloco, em ordem cronológica (juiz de contexto, §5).

    Uma query (``LATERAL … LIMIT`` por bloco). Fica de fora o que não diz o
    assunto: o prompt da agenda (``source=schedule``, o texto da tarefa repetido a
    cada disparo) e a resposta de turno que falhou (``judge.FAILED_TURN_PREFIXES``).
    ``{}`` quando o banco falha: o juiz não é chamado e vale a rota do código.
    """
    from sqlalchemy import text

    from core.channels.judge import FAILED_TURN_PREFIXES

    if not session_ids:
        return {}
    params = {"sids": list(session_ids), "n": int(max(1, per_block)),
              "skip": [p.replace("%", r"\%").replace("_", r"\_") + "%" for p in FAILED_TURN_PREFIXES]}
    try:
        async with db.get_session() as session:
            rows = (await session.execute(text(_BLOCK_MESSAGES_SQL), params)).mappings().all()
    except Exception as exc:  # noqa: BLE001 — sem as mensagens, o juiz não decide
        logger.warning("[channels] mensagens dos blocos indisponíveis: %s", exc)
        return {}
    out: dict[UUID, list[dict[str, Any]]] = {}
    for r in sorted(rows, key=lambda r: r["created_at"]):
        out.setdefault(r["session_id"], []).append(
            {"role": r["role"], "content": r["content"], "created_at": _utc(r["created_at"])})
    return out


_EVIDENCE_SQL = """
WITH t AS (
    SELECT k, to_tsquery('portuguese', q) AS tq
    FROM unnest(CAST(:keys AS text[]), CAST(:qs AS text[])) AS x(k, q)
), b AS (
    SELECT sid, head FROM unnest(CAST(:sids AS uuid[]), CAST(:heads AS text[])) AS y(sid, head)
)
SELECT 'n' AS kind, NULL::text AS k, NULL::uuid AS sid,
       (SELECT count(DISTINCT session_id) FROM conversation_message WHERE user_id = :u) AS v
UNION ALL
SELECT 'df', t.k, NULL::uuid,
       (SELECT count(DISTINCT m.session_id) FROM conversation_message m
        WHERE m.user_id = :u AND m.content_tsv @@ t.tq)
FROM t
UNION ALL
SELECT 'head', t.k, b.sid, 1 FROM t JOIN b ON to_tsvector('portuguese', b.head) @@ t.tq
UNION ALL
SELECT 'body', t.k, m.session_id, count(*) FROM t
JOIN conversation_message m ON m.session_id = ANY(CAST(:sids AS uuid[])) AND m.content_tsv @@ t.tq
GROUP BY t.k, m.session_id
"""


async def route_evidence(db: Any, user_id: UUID, text_in: str, blocks: list[Any]) -> Any | None:
    """O que cada palavra de assunto da mensagem tem com cada bloco (R3, ``router.Evidence``).

    Uma query: o peso de cada palavra (IDF nas conversas dele, ``ln((N+1)/(df+1))``),
    e em que blocos ela aparece, no título/palavras do assunto (``head``) ou em
    alguma mensagem (``body``). Casa pelo ``content_tsv`` em português, então
    "mudanças" acha "mudou" e "ocupando" acha "ocupado". ``None`` quando o banco
    falha: o roteador cai nas ``keywords``.
    """
    import math

    from sqlalchemy import text

    from core.channels.router import Evidence, subject_terms

    terms = subject_terms(text_in)
    if not terms or not blocks:
        return Evidence(weight={k: 0.0 for k in terms})
    keys = list(terms)
    params = {
        "u": user_id, "keys": keys, "qs": [" | ".join(v) for v in terms.values()],
        "sids": [b.session_id for b in blocks],
        "heads": [" ".join([b.title, *b.keywords]) for b in blocks],
    }
    try:
        async with db.get_session() as session:
            rows = (await session.execute(text(_EVIDENCE_SQL), params)).all()
    except Exception as exc:  # noqa: BLE001 — sem a leitura, o roteador usa as keywords
        logger.warning("[channels] evidência do corpo indisponível: %s", exc)
        return None
    n, df = 0, {}
    head: dict[UUID, set[str]] = {}
    body: dict[UUID, set[str]] = {}
    for kind, k, sid, v in rows:
        if kind == "n":
            n = int(v or 0)
        elif kind == "df":
            df[k] = int(v or 0)
        elif kind == "head":
            head.setdefault(sid, set()).add(k)
        elif kind == "body":
            body.setdefault(sid, set()).add(k)
    weight = {k: round(math.log((n + 1) / (df.get(k, 0) + 1)), 2) for k in keys}
    return Evidence(weight=weight, head={s: frozenset(v) for s, v in head.items()},
                    body={s: frozenset(v) for s, v in body.items()})


def _utc(value: datetime | None) -> datetime | None:
    """As colunas são ``timestamp without time zone`` em UTC; o roteador compara com ``now`` em UTC."""
    from datetime import timezone

    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None
