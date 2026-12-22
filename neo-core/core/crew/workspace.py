"""Catalog and explicit room links for the Oficina workspace."""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from core.crew.execution import SHA, approval_hash
from core.crew.store import TaskConflict


def live_folder_providers(capabilities: dict) -> list[str]:
    if capabilities.get("live_folders") is not True:
        return []
    # Hosts that only advertise the flag support Claude.
    providers = capabilities.get("live_folder_providers", ["claude"])
    if not isinstance(providers, list):
        return []
    return [provider for provider in ("claude", "codex") if provider in providers]


async def resources(store) -> list[dict]:
    return await store._list("""
        SELECT id, kind, name FROM crew_resource
        WHERE user_id = :user_id ORDER BY lower(name), id
    """)


async def room_links(store, room_id, *, session=None) -> list[dict]:
    return await store._list("""
        SELECT link.resource_id, res.kind, res.name, link.alias, link.pre_selecionado, link.revision, link.reader_ids
        FROM crew_room_resource link
        JOIN crew_resource res ON (res.user_id, res.id) = (link.user_id, link.resource_id)
        WHERE link.user_id = :user_id AND link.room_id = :room
        ORDER BY lower(link.alias COLLATE "C"), link.resource_id
    """, room=room_id, session=session)


async def read_selection(store, room_id, ids, *, session=None) -> list[dict]:
    links = {item["resource_id"]: item for item in await room_links(store, room_id, session=session)}
    if any(item not in links or links[item]["kind"] != "git_repo" for item in ids):
        raise TaskConflict("Um dos repositórios selecionados saiu do Workspace da sala.")
    return [{"resource_id": str(item), "alias": links[item]["alias"]} for item in sorted(ids)]


async def live_selection(store, room_id, ids, *, session=None) -> list[dict]:
    links = {item["resource_id"]: item for item in await room_links(store, room_id, session=session)}
    if any(item not in links or links[item]["kind"] != "live_folder" for item in ids):
        raise TaskConflict("Uma pasta selecionada saiu do Workspace da sala.")
    return [{"resource_id": str(item), "alias": links[item]["alias"],
             "reader_ids": sorted(map(str, links[item]["reader_ids"]))} for item in sorted(ids)]


def confirmed_composition(scope, request):
    result = scope.get("workspace")
    if scope.get("workspace_multi_root") is not True or not isinstance(result, dict):
        raise TaskConflict("O Mac não confirmou a composição do Workspace.")
    resources = result.get("resources")
    if (result.get("device_id") != request["device_id"] or not isinstance(resources, list)
            or len(resources) != len(request["resources"])):
        raise TaskConflict("A composição confirmada difere do envio.")
    confirmed = []
    for actual, expected in zip(resources, request["resources"], strict=True):
        if (not isinstance(actual, dict) or any(actual.get(key) != value for key, value in expected.items())
                or not isinstance(actual.get("sha"), str) or not SHA.fullmatch(actual["sha"])):
            raise TaskConflict("O Mac não confirmou a base de um dos recursos.")
        confirmed.append({**expected, "sha": actual["sha"]})
    return {"device_id": request["device_id"], "resources": confirmed}


def task_selection(links, edit_id, read_ids, device, edit_more=()):
    ids = [edit_id, *edit_more, *read_ids]
    if len(ids) != len(set(ids)):
        raise ValueError("Cada repositório precisa ter um único modo de acesso.")
    by_id = {link["resource_id"]: link for link in links if link["kind"] == "git_repo"}
    if any(item not in by_id for item in ids):
        raise TaskConflict("Um dos repositórios selecionados saiu do Workspace da sala.")

    def ref(resource_id):
        return {"resource_id": str(resource_id), "alias": by_id[resource_id]["alias"]}

    return {"device_id": device, "edit": ref(edit_id), "read": [ref(item) for item in sorted(read_ids)],
            **({"edit_more": [ref(item) for item in sorted(edit_more)]} if edit_more else {})}


def edits(composition):
    return [composition["edit"], *composition.get("edit_more", [])]


def confirmed_task(scope, selection):
    from core.crew.execution import valid_external_checks

    if scope.get("workspace_multi_root") is not True:
        raise TaskConflict("O Mac não anunciou suporte a tarefas com Workspace.")
    result = scope.get("task_workspace")
    if (not isinstance(result, dict) or result.get("device_id") != selection["device_id"]
            or not isinstance(result.get("read"), list)
            or not isinstance(result.get("edit_more", []), list)
            or len(result.get("edit_more", [])) != len(selection.get("edit_more", []))):
        raise TaskConflict("O Mac não confirmou o Workspace da tarefa.")
    writing = edits(selection)
    expected = {"device_id": selection["device_id"], "resources": [*writing, *selection["read"]]}
    actual = {"device_id": result["device_id"],
              "resources": [result.get("edit"), *result.get("edit_more", []), *result["read"]]}
    refs = confirmed_composition({"workspace_multi_root": True, "workspace": actual}, expected)["resources"]
    confirmed = {"device_id": result["device_id"], "edit": refs[0], "read": refs[len(writing):]}
    if len(writing) > 1:
        targets, checks = result.get("edit_targets"), result.get("composition_checks")
        if (scope.get("workspace_multi_edit") is not True or not isinstance(targets, list)
                or len(targets) != len(writing)
                or any(not isinstance(target, str) or not target or len(target) > 255 for target in targets)
                or not valid_external_checks(checks)):
            raise TaskConflict("O Mac não confirmou os destinos e os testes da edição coordenada.")
        confirmed.update(edit_more=refs[1:len(writing)], edit_targets=targets, composition_checks=checks)
    return confirmed


def unpin_task(composition):
    def unpin(resource):
        return {key: resource[key] for key in ("resource_id", "alias")}

    return {"device_id": composition["device_id"], "edit": unpin(composition["edit"]),
            "read": [unpin(item) for item in composition["read"]],
            **({"edit_more": [unpin(item) for item in composition["edit_more"]]} if composition.get("edit_more") else {})}


def current_edit_scope(preview, pinned):
    return all(preview.get(key) == pinned.get(key)
               for key in ("edit", "edit_more", "edit_targets", "composition_checks"))


def same_task_selection(selection, composition):
    return selection == unpin_task(composition)


def selection_ids(composition, key):
    return [UUID(item["resource_id"]) for item in composition.get(key, [])]


def valid_deliveries(composition, proof):
    writing = edits(composition)
    delivered = proof.get("deliveries")
    if not isinstance(delivered, list) or len(delivered) != len(writing):
        return False
    for item, base, target in zip(delivered, writing, composition["edit_targets"], strict=True):
        if (not isinstance(item, dict) or item.get("resource_id") != base["resource_id"]
                or item.get("alias") != base["alias"] or item.get("base_sha") != base["sha"]
                or item.get("target") != target or not isinstance(item.get("head_sha"), str)
                or not SHA.fullmatch(item["head_sha"])):
            return False
    return (delivered[0]["head_sha"] == proof.get("head_sha")
            and any(item["head_sha"] != item["base_sha"] for item in delivered))


def tested_composition(composition, candidate, receipt):
    checks = composition["composition_checks"]
    return (isinstance(receipt, dict) and receipt.get("suite_sha") == checks["suite_sha"]
            and type(receipt.get("passed")) is int and receipt["passed"] == checks["count"]
            and receipt.get("deliveries") == candidate.get("deliveries")
            and receipt.get("references") == composition["read"])


async def has_legacy_repo(store, room) -> bool:
    if room["settings"].get("default_repo"):
        return True
    rows = await store._list("""
        SELECT 1 FROM crew_task
        WHERE user_id = :user_id AND room_id = :room AND id = root_id
            AND (requested_repo IS NOT NULL OR approval #>> '{target,repo,name}' IS NOT NULL)
        LIMIT 1
    """, room=room["id"])
    return bool(rows)


def candidates(room, domain):
    if domain is None:
        return {}
    repos = {}
    for item in domain["repos"]:
        name = item.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > 140:
            continue
        repo = {"domain": room["zion_domain"], "name": name, "path": item["path"]}
        repos[approval_hash(repo)] = repo
    return repos


def repo_candidate_ids(capabilities: dict) -> dict:
    candidates = capabilities.get("repo_candidates")
    return candidates if isinstance(candidates, dict) else {}


async def link_repo(
    store, room_id: UUID, resource_id: UUID, alias: str, preselected: bool, *,
    candidate: dict | None, limit: int, register,
) -> dict:
    key = {**store.user, "room": room_id, "resource": resource_id, "alias": alias}
    try:
        async with store.db.get_session() as session:
            settings = await store.lock_room(session, room_id)
            if settings.get("read_only"):
                raise TaskConflict("Esta sala não oferece repositórios.")
            links = await room_links(store, room_id, session=session)
            previous = next((item for item in links if item["resource_id"] == resource_id), None)
            if previous is not None:
                if previous["alias"] != alias or previous["pre_selecionado"] != preselected:
                    raise TaskConflict("O recurso já está vinculado. Edite o vínculo existente.")
                await register(resource_id, candidate, [])
                return previous
            if len(links) >= limit:
                raise TaskConflict(f"A sala aceita até {limit} recursos.")
            if any(item["alias"].casefold() == alias.casefold() for item in links):
                raise TaskConflict("Este alias já está em uso na sala.")

            if candidate is not None:
                await session.execute(text("""
                    INSERT INTO crew_resource (id, user_id, kind, name)
                    VALUES (:resource, :user_id, 'git_repo', :name)
                    ON CONFLICT (id) DO NOTHING
                """), {**key, "name": candidate["name"]})
            resource = (await session.execute(text("""
                SELECT id, kind, name FROM crew_resource
                WHERE user_id = :user_id AND id = :resource AND kind = 'git_repo'
            """), key)).mappings().one_or_none()
            if resource is None:
                raise LookupError("Repositório indisponível no catálogo da conta.")
            if candidate is not None and resource["name"] != candidate["name"]:
                raise TaskConflict("Este identificador já pertence a outro recurso.")
            linked_repos = [item["resource_id"] for item in links if item["kind"] == "git_repo"]
            await register(resource_id, candidate, linked_repos)
            link = (await session.execute(text("""
                INSERT INTO crew_room_resource (user_id, room_id, resource_id, alias, pre_selecionado)
                VALUES (:user_id, :room, :resource, :alias, :preselected)
                RETURNING resource_id, alias, pre_selecionado, revision, reader_ids
            """), {**key, "preselected": preselected})).mappings().one()
            await session.commit()
            return {"kind": resource["kind"], "name": resource["name"], **link}
    except IntegrityError as exc:
        raise TaskConflict("O identificador ou alias já está em uso.") from exc


async def link_folder(store, room_id, resource_id, name, alias, reader_ids, limit, check_origin) -> dict:
    try:
        async with store.db.get_session() as session:
            settings = await store.lock_room(session, room_id)
            roster = await store.room_agents({"settings": settings}, session=session)
            if (not reader_ids or set(reader_ids) - {item["id"] for item in roster if item["enabled"]}):
                raise TaskConflict("Escolha os bots habilitados que podem ler a pasta.")
            links = await room_links(store, room_id, session=session)
            if len(links) >= limit or any(item["alias"].casefold() == alias.casefold() for item in links):
                raise TaskConflict("O alias está em uso ou a sala atingiu o limite de recursos.")
            await check_origin(resource_id)
            params = {**store.user, "room": room_id, "resource": resource_id, "name": name,
                      "alias": alias, "readers": reader_ids}
            await session.execute(text("""
                INSERT INTO crew_resource (id, user_id, kind, name) VALUES (:resource, :user_id, 'live_folder', :name)
            """), params)
            result = (await session.execute(text("""
                INSERT INTO crew_room_resource (user_id, room_id, resource_id, alias, reader_ids)
                VALUES (:user_id, :room, :resource, :alias, CAST(:readers AS uuid[]))
                RETURNING resource_id, alias, reader_ids, revision, pre_selecionado
            """), params)).mappings().one()
            await session.commit()
            return {"kind": "live_folder", "name": name, **result, "available": True}
    except IntegrityError as exc:
        raise TaskConflict("O identificador ou alias já está em uso.") from exc


async def change_link(store, room_id, resource_id, revision, *, alias=None, preselected=None, reader_ids=None) -> dict:
    key = {**store.user, "room": room_id, "resource": resource_id, "revision": revision}
    try:
        async with store.db.get_session() as session:
            settings = await store.lock_room(session, room_id)
            if reader_ids is not None:
                roster = await store.room_agents({"settings": settings}, session=session)
                if set(reader_ids) - {item["id"] for item in roster if item["enabled"]}:
                    raise TaskConflict("Escolha os bots habilitados que podem ler a pasta.")
            if alias is None:
                command = """
                    DELETE FROM crew_room_resource
                    WHERE user_id = :user_id AND room_id = :room AND resource_id = :resource AND revision = :revision
                    RETURNING resource_id, alias, pre_selecionado, revision, reader_ids
                """
            else:
                command = """
                    UPDATE crew_room_resource
                    SET alias = :alias, pre_selecionado = :preselected, revision = revision + 1,
                        reader_ids = COALESCE(CAST(:readers AS uuid[]), reader_ids)
                    WHERE user_id = :user_id AND room_id = :room AND resource_id = :resource AND revision = :revision
                    RETURNING resource_id, alias, pre_selecionado, revision, reader_ids
                """
            link = (await session.execute(
                text(command), {**key, "alias": alias, "preselected": preselected, "readers": reader_ids},
            )).mappings().one_or_none()
            if link is None:
                raise TaskConflict("O vínculo mudou ou já foi removido. Atualize o Workspace.")
            await session.commit()
            return dict(link)
    except IntegrityError as exc:
        raise TaskConflict("Este alias já está em uso na sala.") from exc
