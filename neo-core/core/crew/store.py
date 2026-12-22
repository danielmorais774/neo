"""Persistência da Oficina, sempre dentro do usuário autenticado."""
import json
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text

from core.crew import direct_conversations, threads
from core.crew.chat import chat_agent
from core.crew.recipes import validate_steps

_ROSTER = (
    ("claude", "Claude", "coder", "writer"),
    ("codex", "Codex", "reviewer", "reviewer"),
    ("neo", "Neo", "coordinator", "readonly"),
)
_TASK_FIELDS = "id, room_id, owner_agent_id, recipe, title, request, status, created_at, revision, requested_repo"
_AGENT_FIELDS = "id, handle, name, provider, enabled, spec"
ROOM_CHAT = """recipe = 'panel' AND approval ? 'chat' AND approval->>'direct_bot' IS NULL"""
DIRECT_DOMAIN = "~direct"


class TaskConflict(ValueError):
    pass


class CrewStore:
    def __init__(self, db: Any, user_id: UUID) -> None:
        self.db = db
        self.user = {"user_id": user_id}

    async def sync_rooms(self, domains: list[dict], git_domains: set[str]) -> None:
        async with self.db.get_session() as session:
            for handle, name, role, profile in _ROSTER:
                spec = {
                    "spec_version": 1, "role": role, "permission_profile": profile,
                    "model": None, "effort": None, "account_selector": {"mode": "fixed"},
                    "mcp": [], "skills": [], "max_turns": None, "timeout_s": None,
                }
                await session.execute(text("""
                    INSERT INTO crew_agent (id, user_id, handle, name, provider, spec)
                    VALUES (:id, :user_id, :handle, :name, :handle, CAST(:spec AS jsonb))
                    ON CONFLICT (user_id, handle) DO NOTHING
                """), {**self.user, "id": uuid4(), "handle": handle, "name": name,
                       "spec": json.dumps(spec)})
            for provider in ("claude", "codex"):
                await session.execute(text("""
                    INSERT INTO crew_account (id, user_id, provider, label)
                    VALUES (:id, :user_id, :provider, 'Padrão')
                    ON CONFLICT (user_id, provider, host, label) DO NOTHING
                """), {**self.user, "id": uuid4(), "provider": provider})
            for name in ("zion", "neo-crew"):
                await session.execute(text("""
                    INSERT INTO crew_mcp_server (id, user_id, name, transport, endpoint, enabled)
                    VALUES (:id, :user_id, :name, 'http', :endpoint, :enabled)
                    ON CONFLICT (user_id, name) DO NOTHING
                """), {**self.user, "id": uuid4(), "name": name,
                       "endpoint": "/api/v1/crew/mcp" if name == "neo-crew" else None,
                       "enabled": name == "neo-crew"})

            for domain in sorted(domains, key=lambda item: item["slug"]):
                slug = domain["slug"]
                room_id = (await session.execute(text("""
                    INSERT INTO crew_room (id, user_id, slug, name, zion_domain, settings)
                    VALUES (:id, :user_id, :slug, :name, :slug, CAST(:settings AS jsonb))
                    ON CONFLICT (user_id, zion_domain) WHERE archived_at IS NULL DO UPDATE
                    SET name = COALESCE(crew_room.settings->>'display_name', excluded.name),
                        settings = CASE WHEN CAST(:has_git AS boolean)
                                   THEN crew_room.settings || excluded.settings
                                   ELSE crew_room.settings END
                    RETURNING id
                """), {**self.user, "id": uuid4(), "slug": slug, "name": domain["name"],
                       "has_git": slug in git_domains,
                       "settings": json.dumps({"read_only": slug not in git_domains})})).scalar_one()
                if slug != DIRECT_DOMAIN:
                    await threads.provision_default(session, self.user, room_id)
                await session.execute(text("""
                    INSERT INTO crew_room_member (user_id, room_id, agent_id)
                    SELECT user_id, :room_id, id FROM crew_agent
                    WHERE user_id = :user_id AND NOT (spec ? 'chat_instructions')
                    ON CONFLICT DO NOTHING
                """), {**self.user, "room_id": room_id})
            await session.commit()

    async def rooms(self) -> list[dict]:
        return await self._list("""
            SELECT id, slug, name, zion_domain, settings FROM crew_room
            WHERE user_id = :user_id AND archived_at IS NULL AND zion_domain <> :direct ORDER BY position, slug
        """, direct=DIRECT_DOMAIN)

    async def room(self, room_id: UUID, *, session=None) -> dict | None:
        rows = await self._list("""
            SELECT id, slug, name, zion_domain, settings FROM crew_room
            WHERE user_id = :user_id AND id = :room_id AND archived_at IS NULL AND zion_domain <> :direct
        """, room_id=room_id, direct=DIRECT_DOMAIN, session=session)
        return rows[0] if rows else None

    async def direct_room(self) -> dict | None:
        rows = await self._list("""
            SELECT id, slug, name, zion_domain, settings FROM crew_room
            WHERE user_id = :user_id AND zion_domain = :direct AND archived_at IS NULL
        """, direct=DIRECT_DOMAIN)
        return rows[0] if rows else None

    async def start_direct_room(self) -> dict:
        room = await self.direct_room()
        if room is None:
            await self.sync_rooms([{"slug": DIRECT_DOMAIN, "name": "Conversas diretas"}], set())
            room = await self.direct_room()
        return room

    async def room_agents(self, room: dict, *, session=None) -> list[dict]:
        from core.crew.bot_routines import room_roster

        return room_roster(room["settings"], await self.agents(session=session))

    async def set_room_agents(self, room_id: UUID, agents: list[UUID], max_readers: int) -> dict:
        return await self.set_room_settings(room_id, {}, max_readers, agents=agents)

    async def set_room_settings(
        self, room_id: UUID, patch: dict, max_readers: int, *, agents: list[UUID] | None = None,
        routing_revision: int | None = None,
    ) -> dict:
        from core.crew.bot_routines import room_roster
        from core.crew.execution import RESERVED
        from core.crew.planner import coordinator

        async with self.db.get_session() as session:
            settings = await self.lock_room(session, room_id)
            revision = settings.get("routing_revision", 0)
            if routing_revision is not None and routing_revision != revision:
                raise TaskConflict("A configuração de bots da sala mudou. Atualize a Oficina antes de salvar.")
            current = settings.get("planner_id")
            next_planner = patch.get("planner_id", current)
            if current and (next_planner != current
                            or (agents is not None and current not in {str(agent) for agent in agents})):
                busy = (await session.execute(text("""
                    SELECT 1 FROM crew_task t
                    WHERE t.user_id = :user_id AND t.room_id = :room AND t.recipe = 'planejador'
                        AND t.id = t.root_id AND (
                            (t.finished_at IS NULL AND t.status <> 'paused')
                            OR EXISTS (
                                SELECT 1 FROM crew_task child JOIN crew_assignment a
                                    ON (a.user_id, a.task_id) = (child.user_id, child.id)
                                WHERE child.user_id = t.user_id AND child.root_id = t.id
                                    AND a.status = ANY(CAST(:reserved AS text[]))
                            )
                            OR EXISTS (
                                SELECT 1 FROM crew_planner_record r
                                WHERE (r.user_id, r.root_id) = (t.user_id, t.id) AND r.status = 'pendente'
                            )
                        )
                    LIMIT 1
                """), {**self.user, "room": room_id, "reserved": list(RESERVED)})).first()
                if busy:
                    raise TaskConflict("Pause ou encerre os trabalhos do Coordenador e aguarde o Mac confirmar antes de trocar o cargo.")
            available = None
            if agents is not None:
                available = await self.agents(session=session)
                chosen = set(agents)
                eligible = {agent["id"] for agent in available if agent["enabled"]}
                if not chosen <= eligible or len(chosen) != len(agents):
                    raise ValueError("Selecione bots disponíveis da sua Oficina.")
                patch = {**patch, "bot_ids": [str(agent) for agent in agents]}
                roster = room_roster({**settings, **patch}, available)
                if sum(agent["provider"] != "neo" for agent in roster) > max_readers:
                    raise ValueError(f"Escolha até {max_readers} bots de leitura por sala.")
            proposed = {**settings, **patch}
            if proposed.get("coordinator_routing") and not next_planner:
                raise ValueError("Escolha um Coordenador para ativar o roteamento por mensagem.")
            if next_planner and (agents is not None or {"planner_id", "coordinator_routing"} & patch.keys()):
                if available is None:
                    available = await self.agents(session=session)
                coordinator(room_roster(proposed, available), next_planner)
            if (proposed.get("planner_id") != current
                    or bool(proposed.get("coordinator_routing")) != bool(settings.get("coordinator_routing"))
                    or any(bool(proposed.get(key)) != bool(settings.get(key))
                           for key in ("coordinator_review_required", "coordinator_tests_optional"))
                    or proposed.get("bot_ids") != settings.get("bot_ids")):
                patch = {**patch, "routing_revision": revision + 1}
            updated = await self.update_room_settings(session, room_id, patch)
            await session.commit()
            return updated

    async def update_room_settings(self, session, room_id: UUID, patch: dict) -> dict:
        updated = (await session.execute(text("""
            UPDATE crew_room SET settings = settings || CAST(:patch AS jsonb),
                name = COALESCE(:name, name)
            WHERE user_id = :user_id AND id = :room AND archived_at IS NULL AND zion_domain <> :direct
            RETURNING id, slug, name, zion_domain, settings
        """), {**self.user, "room": room_id, "direct": DIRECT_DOMAIN,
               "patch": json.dumps(patch), "name": patch.get("display_name")})).mappings().one_or_none()
        if updated is None:
            raise TaskConflict("Sala indisponível.")
        return dict(updated)

    async def lock_room(self, session, room_id: UUID) -> dict:
        row = (await session.execute(text("""
            SELECT settings FROM crew_room
            WHERE user_id = :user_id AND id = :room AND archived_at IS NULL AND zion_domain <> :direct
            FOR UPDATE
        """), {**self.user, "room": room_id, "direct": DIRECT_DOMAIN})).scalar_one_or_none()
        if row is None:
            raise TaskConflict("Sala indisponível.")
        return row

    async def agents(self, *, session=None) -> list[dict]:
        return await self._list(f"""
            SELECT {_AGENT_FIELDS} FROM crew_agent
            WHERE user_id = :user_id ORDER BY handle
        """, session=session)

    async def agent(self, bot_id: UUID) -> dict | None:
        rows = await self._list(f"""
            SELECT {_AGENT_FIELDS} FROM crew_agent
            WHERE user_id = :user_id AND id = :bot_id
        """, bot_id=bot_id)
        return rows[0] if rows else None

    async def create_bot(self, name: str, provider: str, instructions: str, profile: dict, access: dict | None = None) -> dict:
        bot_id = uuid4()
        spec = {"spec_version": 1, "role": "assistant", "permission_profile": "readonly",
                "chat_instructions": instructions, "profile": profile, "profile_revision": 1}
        if access is not None:
            spec["access"] = access
        async with self.db.get_session() as session:
            if file_id := profile.get("avatar_file_id"):
                await self._retain_bot_avatar(session, file_id)
            bot = (await session.execute(text(f"""
                INSERT INTO crew_agent (id, user_id, handle, name, provider, spec)
                VALUES (:id, :user_id, :handle, :name, :provider, CAST(:spec AS jsonb))
                RETURNING {_AGENT_FIELDS}
            """), {**self.user, "id": bot_id, "handle": f"bot-{bot_id.hex}", "name": name,
                   "provider": provider, "spec": json.dumps(spec)})).mappings().one()
            await session.commit()
            return dict(bot)

    async def set_permission_profile(self, bot_id: UUID, revision: int, profile: str, provider: str) -> dict:
        params = {**self.user, "id": bot_id}
        async with self.db.get_session() as session:
            agent = (await session.execute(text(f"""
                SELECT {_AGENT_FIELDS} FROM crew_agent
                WHERE user_id = :user_id AND id = :id AND enabled FOR NO KEY UPDATE
            """), params)).mappings().one_or_none()
            if agent is None:
                raise LookupError("Bot indisponível.")
            spec = agent["spec"]
            if spec.get("profile_revision", 0) != revision or chat_agent(agent)["provider"] != provider:
                raise TaskConflict("O perfil mudou. Atualize a Oficina.")
            if profile == "writer" and provider not in ("claude", "codex"):
                raise TaskConflict("Dev local está disponível para bots Claude e Codex da Oficina.")
            if spec.get("permission_profile", "readonly") == profile:
                return dict(agent)
            patch = {"permission_profile": profile, "profile_revision": revision + 1}
            bot = (await session.execute(text(f"""
                UPDATE crew_agent SET spec = spec || CAST(:patch AS jsonb)
                WHERE user_id = :user_id AND id = :id
                RETURNING {_AGENT_FIELDS}
            """), {**params, "patch": json.dumps(patch)})).mappings().one()
            await threads.end_sessions(session, self.user, agent_id=bot_id, reason="bot_permission_changed")
            await session.commit()
            return dict(bot)

    async def update_bot(
        self, bot_id: UUID, revision: int, name: str, profile: dict, access: dict | None = None,
        *, provider: str | None = None, max_readers: int | None = None,
    ) -> dict | None:
        params = {**self.user, "id": bot_id}
        async with self.db.get_session() as session:
            room_settings = []
            if provider in ("claude", "codex") and max_readers is not None:
                # Room membership and publication edits take the room lock first too.
                room_settings = (await session.execute(text("""
                    SELECT settings FROM crew_room
                    WHERE user_id = :user_id AND archived_at IS NULL AND zion_domain <> :direct
                    ORDER BY id FOR UPDATE
                """), {**params, "direct": DIRECT_DOMAIN})).scalars().all()
            agent = (await session.execute(text("""
                SELECT name, handle, provider, spec FROM crew_agent
                WHERE user_id = :user_id AND id = :id FOR NO KEY UPDATE
            """), params)).mappings().one_or_none()
            if agent is None:
                return None
            spec = agent["spec"]
            if spec.get("profile_revision", 0) != revision:
                raise TaskConflict("O perfil mudou em outro dispositivo. Atualize a Oficina e tente novamente.")
            current_provider = chat_agent(agent)["provider"]
            if provider is not None and provider != current_provider:
                profile = {"models": None, **profile}
                if current_provider == "neo" and max_readers is not None:
                    key = str(bot_id)
                    if any(settings.get("planner_id") == key for settings in room_settings):
                        raise TaskConflict("Troque o Coordenador nas salas deste bot antes de mudar seu cérebro.")
                    affected = [settings for settings in room_settings
                                if key not in (settings.get("bot_publications") or {})
                                and (key in settings["bot_ids"] if settings.get("bot_ids") is not None
                                     else "chat_instructions" not in spec)]
                    if affected:
                        from core.crew.bot_routines import room_roster

                        agents = [{**item, "spec": {**item["spec"], "chat_provider": provider}} if item["id"] == bot_id else item
                                  for item in await self.agents(session=session)]
                        if any(sum(item["provider"] != "neo" for item in room_roster(settings, agents)) > max_readers
                               for settings in affected):
                            raise TaskConflict(f"Uma sala deste bot já tem o limite de {max_readers} bots de leitura.")
            file_id = profile.get("avatar_file_id")
            if file_id and file_id != spec.get("profile", {}).get("avatar_file_id"):
                await self._retain_bot_avatar(session, file_id)

            profile = {"instructions": spec.get("chat_instructions", ""), **spec.get("profile", {}), **profile}
            patch = {"profile": profile, "profile_revision": revision + 1}
            if access is not None:
                patch["access"] = access
            if "chat_instructions" in spec:
                patch["chat_instructions"] = profile["instructions"]
            elif provider is not None:
                # The provisioned provider still owns the agent's execution role.
                patch["chat_provider"] = provider
                provider = None
            bot = (await session.execute(text(f"""
                UPDATE crew_agent SET name = :name, provider = COALESCE(:provider, provider),
                    spec = (spec - 'chat_alias') || CAST(:patch AS jsonb)
                WHERE user_id = :user_id AND id = :id
                RETURNING {_AGENT_FIELDS}
            """), {**params, "name": name, "provider": provider, "patch": json.dumps(patch)})).mappings().one()
            await threads.end_sessions(session, self.user, agent_id=bot_id, reason="bot_profile_changed")
            await session.commit()
            return dict(bot)

    async def _retain_bot_avatar(self, session, file_id: str) -> None:
        saved = await session.execute(text("""
            UPDATE stored_file SET retention = 'perm', expires_at = NULL
            WHERE id = CAST(:id AS uuid) AND user_id = :user_id AND status = 'available'
                AND (expires_at IS NULL OR expires_at > now())
        """), {**self.user, "id": file_id})
        if not saved.rowcount:
            raise TaskConflict("A imagem do bot deixou de estar disponível.")

    async def accounts(self) -> list[dict]:
        return await self._list("""
            SELECT id, provider, host, label, status, quota, checked_at FROM crew_account
            WHERE user_id = :user_id ORDER BY provider, label
        """)

    async def tasks(
        self, room_id: UUID, bot_id: UUID | None = None, *, thread_id: UUID | None = None,
        direct_conversation_id: UUID | None = None,
    ) -> list[dict]:
        async with self.db.get_session() as session:
            if direct_conversation_id is not None:
                direct = await direct_conversations.get(session, self.user, direct_conversation_id)
                if thread_id is not None or (direct["room_id"], direct["bot_id"]) != (room_id, bot_id):
                    raise LookupError("Conversa direta não encontrada para este bot e contexto.")
            elif bot_id is None:
                thread = await threads.resolve(session, self.user, room_id, thread_id, required=thread_id is not None)
                if thread is None:
                    return []
                thread_id = thread["id"]
            elif thread_id is not None:
                raise LookupError("Conversas diretas não pertencem ao histórico da sala.")
            else:
                direct_conversation_id = await direct_conversations.resolve_default(session, self.user, room_id, bot_id)
                if direct_conversation_id is None:
                    return []
            rows = await self._list(f"""
                SELECT {_TASK_FIELDS}, approval->'relay' AS relay, reply_to, finished_at,
                    approval->'reply_preview' AS reply_preview,
                    CASE WHEN aside_promoted_at IS NOT NULL THEN aside_of END AS aside_of,
                    (recipe = 'panel' AND approval ? 'chat') AS room_message
                FROM crew_task t
                WHERE user_id = :user_id AND room_id = :room_id AND {threads.TIMELINE_TASKS}
                    AND approval->>'direct_bot' IS NOT DISTINCT FROM CAST(:bot AS text)
                    AND thread_id IS NOT DISTINCT FROM CAST(:thread AS uuid)
                    AND direct_conversation_id IS NOT DISTINCT FROM CAST(:direct_conversation AS uuid)
                ORDER BY {threads.TIMELINE_ORDER} LIMIT {threads.TIMELINE_LIMIT}
            """, session=session, room_id=room_id, bot=str(bot_id) if bot_id else None, thread=thread_id,
                direct_conversation=direct_conversation_id)
        for row in rows:
            for key in ("relay", "reply_to", "aside_of", "reply_preview", "finished_at", "room_message"):
                if not row[key]:
                    row.pop(key)
        return rows

    async def _list(self, sql: str, *, session=None, **params: Any) -> list[dict]:
        if session is None:
            async with self.db.get_session() as connection:
                return await self._list(sql, session=connection, **params)
        result = await session.execute(text(sql), {**self.user, **params})
        return [dict(row) for row in result.mappings()]

    async def propose(
        self,
        room: dict,
        *,
        agent_id: UUID,
        submission_id: UUID,
        request: str,
        trust: str,
        max_tasks: int,
        recipe: str = "solo",
        zion_refs: list | None = None,
        support_review: bool = False,
        requested_repo: str | None = None,
        origin: str = "desktop",
        thread_id: UUID | None = None,
    ) -> tuple[dict, bool]:
        refs = zion_refs or []
        if support_review and (trust != "external" or recipe != "build_review" or refs or not requested_repo):
            raise ValueError("Chamados externos exigem repositório fixo, revisão local e execução sem Zion.")
        if origin not in ("desktop", "desktop_message", "claude_task", "claude_reply", "claude_enviar"):
            raise ValueError("Origem da proposta inválida.")
        origin = "support" if support_review else origin
        task_id = uuid4()
        params = {
            **self.user, "room_id": room["id"], "agent_id": agent_id, "task_id": task_id,
            "submission_id": submission_id, "request": request, "recipe": recipe,
            "title": request.splitlines()[0][:120],
            "refs": json.dumps(refs),
            "origin": origin, "trust": trust, "requested_repo": requested_repo,
        }
        async with self.db.get_session() as session:
            if origin == "desktop_message":
                settings = await self.lock_room(session, room["id"])
                if settings != room["settings"]:
                    raise TaskConflict("A configuração da sala mudou. Envie a mensagem novamente.")
            if recipe == "resume" and refs:
                inherited = await threads.resume_thread(session, self.user, room["id"], refs[0])
                if inherited is not None:
                    if thread_id is not None and thread_id != inherited:
                        raise TaskConflict("A sessão pertence a outra conversa.")
                    thread_id = inherited
            thread = await threads.resolve(session, self.user, room["id"], thread_id)
            params["thread"] = thread["id"]
            members = await self.members(session, room["id"], room["settings"].get("read_only", False))
            steps = [agent_id]
            if recipe in ("build_review", "plan_phase"):
                reviewer = next((agent for agent in members if agent.provider == "codex"), None)
                writer = next((agent for agent in members if agent.id == agent_id and agent.provider == "claude"), None)
                if writer is None or reviewer is None:
                    raise ValueError("Esta receita exige Claude e Codex habilitados na sala.")
                steps.append(reviewer.id)
            validate_steps(steps, {agent.id for agent in members}, trust, max_tasks,
                           allow_external=support_review)
            params["thread_seq"] = await threads.next_seq(session, self.user, room["id"], thread["id"])
            inserted = (await session.execute(text(f"""
                INSERT INTO crew_task (id, user_id, room_id, root_id, submission_id, recipe,
                                       owner_agent_id, title, request, origin, trust, zion_refs, requested_repo,
                                       thread_id, thread_seq)
                VALUES (:task_id, :user_id, :room_id, :task_id, :submission_id, :recipe,
                        :agent_id, :title, :request, :origin, :trust, CAST(:refs AS jsonb), :requested_repo,
                        :thread, :thread_seq)
                ON CONFLICT (user_id, submission_id) DO NOTHING RETURNING {_TASK_FIELDS}
            """), params)).mappings().one_or_none()
            if inserted is not None:
                await session.commit()
                return dict(inserted), True

            existing = (await session.execute(text(f"""
                SELECT {_TASK_FIELDS}, zion_refs, origin, trust, thread_id FROM crew_task
                WHERE user_id = :user_id AND submission_id = :submission_id
            """), params)).mappings().one()
            if (existing["room_id"], existing["owner_agent_id"], existing["request"], existing["recipe"],
                    existing["zion_refs"], existing["origin"], existing["trust"], existing["requested_repo"]) != (
                room["id"], agent_id, request, recipe, refs, origin, trust, requested_repo,
            ):
                raise TaskConflict("Este identificador já pertence a outro pedido.")
            if existing["thread_id"] != thread["id"]:
                raise TaskConflict("Este identificador já pertence a outra conversa.")
            return {
                key: value for key, value in existing.items()
                if key not in ("zion_refs", "origin", "trust", "thread_id")
            }, False

    async def members(self, session, room_id: UUID, read_only: bool = False):
        return (await session.execute(text("""
            SELECT a.id, a.provider, a.handle, a.spec->>'permission_profile' AS permission_profile
            FROM crew_room_member m JOIN crew_agent a
                ON a.user_id = m.user_id AND a.id = m.agent_id
            WHERE m.user_id = :user_id AND m.room_id = :room_id AND a.enabled
                AND NOT (a.spec ? 'chat_instructions')
                AND (NOT :read_only OR a.spec->>'permission_profile' = 'readonly')
        """), {**self.user, "room_id": room_id, "read_only": read_only})).all()
