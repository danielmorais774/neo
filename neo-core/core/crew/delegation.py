"""Consultas da Oficina, com escopo da atribuição e limites por raiz."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import text

from core.crew.execution import ExecutionStore, FINAL, PROTOCOL
from core.crew.graph import TaskNode, validate_graph
from core.crew.store import TaskConflict
from core.gateway.redact import redact_text


class AssignmentExpired(Exception):
    pass


class Delegation:
    def __init__(self, store: ExecutionStore, cfg, token_hash: str):
        self.store = store
        self.cfg = cfg
        self.auth = {**store.user, "token_hash": token_hash}

    async def caller(self, session):
        root = (await session.execute(text("""
            SELECT t.root_id FROM crew_assignment a
            JOIN crew_task t ON (t.user_id, t.id) = (a.user_id, a.task_id)
            WHERE a.user_id = :user_id AND a.mcp_token_hash = :token_hash
        """), self.auth)).scalar_one_or_none()
        if root is None or await self.store.lock_task(session, root) not in ("queued", "starting", "running", "asking"):
            raise AssignmentExpired()
        caller = (await session.execute(text("""
            SELECT a.id AS assignment, a.agent_id, a.payload, a.device_id, a.deadline,
                   t.id, t.room_id, t.root_id, t.parent_id, t.trust, t.delegated_by,
                   t.delegation_reply, t.recipe, agent.handle
            FROM crew_assignment a
            JOIN crew_task t ON (t.user_id, t.id, t.revision) = (a.user_id, a.task_id, a.revision)
            JOIN crew_room r ON (r.user_id, r.id) = (t.user_id, t.room_id)
            JOIN crew_agent agent ON (agent.user_id, agent.id) = (a.user_id, a.agent_id)
            JOIN crew_room_member m ON (m.user_id, m.room_id, m.agent_id) = (t.user_id, t.room_id, a.agent_id)
            JOIN crew_mcp_server server ON server.user_id = a.user_id AND server.name = 'neo-crew'
            WHERE a.user_id = :user_id AND a.mcp_token_hash = :token_hash AND NOT a.stop_requested
                AND a.status IN ('starting', 'running', 'asking') AND a.deadline > now()
                AND t.trust = 'owner' AND r.archived_at IS NULL AND agent.enabled AND server.enabled
                AND (server.agents IS NULL OR a.agent_id = ANY(server.agents))
            FOR UPDATE OF a
        """), self.auth)).mappings().one_or_none()
        if caller is None:
            raise AssignmentExpired()
        return caller

    async def handle(self, tool, args):
        async with self.store.db.get_session() as session:
            caller = await self.caller(session)
            if tool is None:
                return None
            members = await self.store.members(session, caller["room_id"])
            nodes = await self.graph(session, caller)
            member_ids = {agent.id for agent in members}
            if caller["agent_id"] not in member_ids or caller["id"] not in nodes:
                raise TaskConflict("A atribuição saiu do grafo da sala.")
            if tool == "crew_assign":
                result = await self.assign(session, caller, args, nodes, members)
            else:
                validate_graph(nodes, members=member_ids | {node.agent_id for node in nodes.values()},
                               trust=caller["trust"], max_tasks=len(nodes))
                if tool == "crew_reply":
                    result = await self.reply(session, caller, args)
                else:
                    result = await self.results(session, caller, args)
            await session.commit()
            return result

    async def close(self):
        async with self.store.db.get_session() as session:
            caller = await self.caller(session)
            await session.execute(text("""
                UPDATE crew_assignment SET mcp_token_hash = NULL
                WHERE user_id = :user_id AND id = :assignment
            """), {**self.store.user, "assignment": caller["assignment"]})
            await self.store.stop_delegates(session, caller["id"], caller["assignment"])
            await session.commit()

    async def graph(self, session, caller):
        rows = (await session.execute(text("""
            SELECT id, owner_agent_id, depends_on, parent_id FROM crew_task
            WHERE user_id = :user_id AND room_id = :room AND root_id = :root
                AND (id = root_id OR delegated_by IS NOT NULL)
        """), {**self.store.user, "room": caller["room_id"], "root": caller["root_id"]})).all()
        # O dono da raiz é o coder. Nas rodadas fixas, a atribuição também
        # pode pertencer a outro agente, sem mudar o dono da tarefa.
        return {row.id: TaskNode(row.owner_agent_id, tuple(row.depends_on), row.parent_id) for row in rows}

    async def assign(self, session, caller, args, nodes, members):
        question = redact_text(args.question)
        params = {**self.store.user, "assignment": caller["assignment"], "key": args.request_id,
                  "room": caller["room_id"], "root": caller["root_id"], "parent": caller["id"],
                  "question": question, "title": question.splitlines()[0][:120]}
        existing = (await session.execute(text("""
            SELECT id, request FROM crew_task WHERE user_id = :user_id
                AND delegated_by = :assignment AND delegation_key = :key
        """), params)).one_or_none()
        if existing:
            if existing.request != question:
                raise TaskConflict("O identificador já pertence a outra consulta.")
            return {"task_id": existing.id}

        target = next((agent for agent in members if agent.handle == args.agent.removeprefix("@")
                       and agent.provider == "codex" and agent.permission_profile == "reviewer"), None)
        if target is None:
            raise TaskConflict("O Codex precisa estar habilitado como revisor na sala.")
        task_id = uuid4()
        validate_graph({**nodes, task_id: TaskNode(target.id, parent_id=caller["id"])},
                       members={agent.id for agent in members}, trust=caller["trust"],
                       max_tasks=self.cfg.auto_assign_max_per_root + 1, max_depth=self.cfg.max_depth)
        if target.id == caller["agent_id"] or not caller["payload"].get("delegation"):
            raise TaskConflict("Esta atribuição não pode despachar esse revisor.")

        await session.execute(text("""
            INSERT INTO crew_task (id, user_id, room_id, root_id, parent_id, recipe,
                owner_agent_id, title, request, origin, trust, status, approved_at,
                delegated_by, delegation_key)
            VALUES (:id, :user_id, :room, :root, :parent, 'consultation',
                :agent, :title, :question, 'crew', 'owner', 'queued', now(), :assignment, :key)
        """), {**params, "id": task_id, "agent": target.id})
        payload = caller["payload"]
        deadline = min(caller["deadline"], datetime.now(timezone.utc) +
                       timedelta(minutes=self.cfg.request_timeout_min))
        await self.store.queue(session, target, 1, {
            "protocol": PROTOCOL, "task_id": str(task_id), "revision": 1,
            "repo": payload["repo"], "approval": payload["approval"], "request": question,
            "request_timeout_s": max(1, int(self.cfg.request_timeout_min * 60)),
            "step": {"kind": "consultation"},
        }, caller["device_id"], deadline)
        await self.message(session, caller, task_id, question)
        return {"task_id": task_id}

    async def reply(self, session, caller, args):
        if caller["recipe"] != "consultation":
            raise TaskConflict("Só o revisor atribuído pode responder a esta consulta.")
        answer = redact_text(args.answer)
        previous = caller["delegation_reply"]
        if previous is not None:
            if previous != answer:
                raise TaskConflict("A consulta já recebeu uma resposta.")
        else:
            await session.execute(text("""
                UPDATE crew_task SET delegation_reply = :answer
                WHERE user_id = :user_id AND id = :task
            """), {**self.store.user, "answer": answer, "task": caller["id"]})
            await self.message(session, caller, caller["id"], answer)
        return {"recorded": True}

    async def message(self, session, caller, task_id, body):
        await session.execute(text("""
            INSERT INTO crew_message (id, user_id, room_id, task_id, author, text)
            VALUES (:id, :user_id, :room, :task, :author, :body)
        """), {**self.store.user, "id": uuid4(), "room": caller["room_id"], "task": task_id,
               "author": "@" + caller["handle"].lstrip("@"), "body": body})

    async def results(self, session, caller, args):
        task_id = getattr(args, "task_id", None)
        rows = (await session.execute(text("""
            SELECT t.id AS task_id, t.status, t.request AS question, agent.handle AS agent,
                   CASE WHEN t.status = 'delivered' THEN t.delegation_reply END AS reply,
                   a.result->>'reason' AS reason
            FROM crew_task t
            JOIN crew_agent agent ON (agent.user_id, agent.id) = (t.user_id, t.owner_agent_id)
            JOIN crew_assignment a ON (a.user_id, a.task_id) = (t.user_id, t.id)
            WHERE t.user_id = :user_id AND t.room_id = :room AND t.root_id = :root
                AND (t.delegated_by = :assignment OR t.id = :caller)
                AND t.delegated_by IS NOT NULL AND (CAST(:task AS uuid) IS NULL OR t.id = :task)
            ORDER BY t.created_at DESC, t.id LIMIT :limit
        """), {**self.store.user, "room": caller["room_id"], "root": caller["root_id"],
               "assignment": caller["assignment"], "caller": caller["id"], "task": task_id,
               "limit": getattr(args, "limit", 1)})).mappings().all()
        results = [{**row, "terminal": row["status"] in FINAL} for row in rows]
        if task_id is not None:
            if not results:
                raise TaskConflict("Consulta fora do escopo desta atribuição.")
            return results[0]
        return {"consultations": results}
