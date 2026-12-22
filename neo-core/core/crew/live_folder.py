"""Assignment-scoped live file reads. Persist receipts without the file body."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import text

from core.crew.execution import HASH, TaskConflict, host_request
from core.notifications.device_control import DeviceOffline, DeviceTimeout
from shared.ajustes import ajustes


def scopes(caller):
    return {item["resource_id"]: item["alias"]
            for item in caller["payload"].get("approval", {}).get("live_folders", [])}


async def authorize(store, session, caller, resource_id):
    alias = scopes(caller).get(str(resource_id))
    if not alias:
        raise TaskConflict("Esta pasta não entrou na seleção do bot neste turno.")
    row = (await session.execute(text("""
        SELECT 1
        FROM crew_room_resource link
        JOIN crew_resource resource ON (resource.user_id, resource.id) = (link.user_id, link.resource_id)
        JOIN crew_room room ON (room.user_id, room.id) = (link.user_id, link.room_id)
        JOIN crew_agent bot ON bot.user_id = link.user_id AND bot.id = :bot
        JOIN crew_room_member member ON (member.user_id, member.room_id, member.agent_id) =
            (link.user_id, link.room_id, bot.id)
        WHERE link.user_id = :user_id AND link.room_id = :room AND link.resource_id = :resource
            AND resource.kind = 'live_folder' AND link.alias = :alias AND :bot = ANY(link.reader_ids)
            AND room.archived_at IS NULL AND bot.enabled
            AND NOT COALESCE(room.settings->'bot_publications' ? CAST(:bot AS text), false)
            AND (room.settings->'bot_ids' IS NULL OR room.settings->'bot_ids' ? CAST(:bot AS text))
    """), {**store.user, "room": caller["room_id"], "bot": caller["agent_id"],
           "resource": resource_id, "alias": alias})).first()
    if row is None:
        raise TaskConflict("O vínculo da pasta ou a permissão do bot foi removido.")
    return alias


async def _fetch(caller, resource_id, operation, path, page):
    cfg = ajustes().crew_workspace
    request = ({"operation": "read", "path": path, "max_bytes": cfg.live_file_max_bytes}
               if operation == "read" else {"operation": "list", "path": path, "page": page,
                                            "page_size": cfg.live_page_size, "max_entries": cfg.live_directory_max_entries})
    try:
        result = await host_request(caller["device_id"], "crew.workspace.folder", {
            "resource_id": str(resource_id), "device_id": caller["device_id"], "request": request,
        })
    except (DeviceOffline, DeviceTimeout) as exc:
        raise TaskConflict("Mac offline. A pasta ao vivo está indisponível.") from exc
    if operation == "list":
        if not isinstance(result.get("entries"), list) or len(result["entries"]) > cfg.live_page_size:
            raise TaskConflict("O Mac não confirmou a listagem da pasta.")
        return result
    if (not isinstance(result.get("text"), str) or len(result["text"].encode()) > cfg.live_file_max_bytes
            or not HASH.fullmatch(str(result.get("sha256", "")))):
        raise TaskConflict("O Mac não confirmou o conteúdo da pasta.")
    try:
        mtime = datetime.fromisoformat(result["mtime"])
    except (ValueError, KeyError, TypeError) as exc:
        raise TaskConflict("O Mac não confirmou a versão do arquivo.") from exc
    if mtime.tzinfo is None:
        raise TaskConflict("O Mac não confirmou a versão do arquivo.")
    return {"text": result["text"], "sha256": result["sha256"], "mtime": mtime}


async def _receipt(store, session, caller, resource_id, alias, path, result):
    count = (await session.execute(text("""
        SELECT count(*) FROM crew_folder_read WHERE user_id = :user_id AND assignment_id = :assignment
    """), {**store.user, "assignment": caller["assignment"]})).scalar_one()
    if count >= ajustes().crew_workspace.live_read_limit:
        raise TaskConflict("O turno atingiu o limite de leituras de pastas.")
    saved = (await session.execute(text("""
        INSERT INTO crew_folder_read (id, user_id, assignment_id, resource_id, alias, path, sha256, mtime)
        VALUES (:id, :user_id, :assignment, :resource, :alias, :path, :sha, :mtime)
        RETURNING id, resource_id, alias, path, sha256, mtime, read_at
    """), {**store.user, "id": uuid4(), "assignment": caller["assignment"], "resource": resource_id,
           "alias": alias, "path": path, "sha": result["sha256"], "mtime": result["mtime"]})).mappings().one()
    return dict(saved)


async def call(client, operation, resource_id, path, page=1):
    store = client.store
    async with store.db.get_session() as session:
        caller = await client.caller(session)
        await authorize(store, session, caller, resource_id)
    result = await _fetch(caller, resource_id, operation, path, page)
    async with store.db.get_session() as session:
        current = await client.caller(session)
        alias = await authorize(store, session, current, resource_id)
        if operation == "list":
            return {"resource_id": str(resource_id), "alias": alias, "path": path, **result}
        receipt = await _receipt(store, session, current, resource_id, alias, path, result)
        await session.commit()
        return {**receipt, "text": result["text"]}


async def activity(store, session, root):
    return await store._list("""
        SELECT log.id, log.resource_id, log.alias, log.path, log.sha256, log.mtime, log.read_at, agent.name AS bot
        FROM crew_folder_read log
        JOIN crew_assignment a ON (a.user_id, a.id) = (log.user_id, log.assignment_id)
        JOIN crew_task child ON (child.user_id, child.id) = (a.user_id, a.task_id)
        JOIN crew_agent agent ON (agent.user_id, agent.id) = (a.user_id, a.agent_id)
        WHERE log.user_id = :user_id AND child.root_id = :root ORDER BY log.read_at, log.id
    """, root=root, session=session)


async def reread(store, root, receipt_id, device_id):
    async with store.db.get_session() as session:
        chosen = (await session.execute(text("""
            SELECT log.resource_id, log.path, a.id AS assignment, a.payload, a.agent_id, a.device_id, child.room_id
            FROM crew_folder_read log
            JOIN crew_assignment a ON (a.user_id, a.id) = (log.user_id, log.assignment_id)
            JOIN crew_task child ON (child.user_id, child.id) = (a.user_id, a.task_id)
            WHERE log.user_id = :user_id AND child.root_id = :root AND log.id = :receipt AND a.device_id = :device
        """), {**store.user, "root": root, "receipt": receipt_id, "device": device_id})).mappings().one_or_none()
        if chosen is None:
            raise LookupError("Leitura indisponível para este turno e Mac.")
        await authorize(store, session, chosen, chosen["resource_id"])
    result = await _fetch(chosen, chosen["resource_id"], "read", chosen["path"], 1)
    async with store.db.get_session() as session:
        await session.execute(text("""
            SELECT id FROM crew_assignment WHERE user_id = :user_id AND id = :id FOR UPDATE
        """), {**store.user, "id": chosen["assignment"]})
        alias = await authorize(store, session, chosen, chosen["resource_id"])
        receipt = await _receipt(store, session, chosen, chosen["resource_id"], alias, chosen["path"], result)
        await session.commit()
        return {**receipt, "text": result["text"]}
