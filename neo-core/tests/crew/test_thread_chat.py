"""Aceite da F2 por HTTP com o contrato do host simulado."""

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from api.routes import crew, crew_stage
from core.crew import bot_skills, chat_session, execution, live_folder, panel
from core.crew.delegation import Delegation
from core.crew.execution import ExecutionStore
from db.async_client import AsyncPostgresClient
from shared.ajustes import Crew


@pytest_asyncio.fixture
async def office(monkeypatch):
    dsn = os.environ.get("CREW_F1_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_F1_TEST_DSN com Postgres descartável migrado.")
    db = AsyncPostgresClient(dsn)
    store = ExecutionStore(db, uuid4())
    domains = [{"slug": slug, "name": slug, "repos": [{"name": "repo", "path": f"/fixture/{slug}"}]}
               for slug in ("bancada", "outra")]
    await store.sync_rooms(domains, {"bancada", "outra"})
    room, other = await store.rooms()
    bots = {bot["provider"]: bot["id"] for bot in await store.agents()}
    cfg = Crew(enabled=True, active_per_room=4, chat_quote_seen_chars=48)
    host = SimpleNamespace(sha="a" * 40, sessions=True, catalog_skills=False, catalog_skill_max_bytes=None,
                           workspace_sha="b" * 40, live_folders=False)
    app = FastAPI()
    app.include_router(crew.router)
    ctx = crew.Context(store, cfg, None, 10, "mac")
    app.dependency_overrides[crew.context] = lambda: ctx
    app.dependency_overrides[crew_stage._context] = lambda: ctx
    app.state.ai_service = SimpleNamespace(llm=object())

    async def inspect_scope(device, action, args):
        assert (device, action) == ("mac", "crew.panel.inspect")
        scope = {"base_sha": host.sha if args["repo"] else None, "conversation_sessions": host.sessions,
                 "profiles": {provider: "f" * 64 for provider in args["agents"]}, "catalog_skills": host.catalog_skills,
                 "catalog_skill_max_bytes": host.catalog_skill_max_bytes, "live_folders": host.live_folders}
        if hasattr(host, "live_folder_providers"):
            scope["live_folder_providers"] = host.live_folder_providers
        if selection := args.get("workspace"):
            scope.update(workspace_multi_root=True, workspace={
                "device_id": device, "resources": [{**item, "sha": host.workspace_sha} for item in selection["resources"]],
            })
        return scope

    async def summarize(_db, _router, _cfg, _previous, history):
        return str(history)

    async def domain_list(_):
        return domains

    monkeypatch.setattr(panel, "host_request", inspect_scope)
    monkeypatch.setattr(panel, "summarize_chat", summarize)
    monkeypatch.setattr(crew, "_domain_list", domain_list)

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as http:
            path = f"/api/v1/crew/rooms/{room['id']}"
            listed = (await http.get(f"{path}/threads")).json()["threads"]
            default, = [item["id"] for item in listed if item["is_default"]]
            created = await http.post(f"{path}/threads", json={"title": "Diagnóstico"})
            assert created.status_code == 201, created.text
            alternate = created.json()["id"]

            async def send(question, *, thread=default, bot="claude", expected=201, **extra):
                data = {"request": question, "submission_id": str(uuid4()), **extra}
                if thread:
                    data["thread_id"] = thread
                if bot:
                    data["targets"] = [str(bots[bot])]
                response = await http.post(f"{path}/chat", json=data)
                assert response.status_code == expected, response.text
                return response.json()

            async def assignment(task, bot=None):
                children = await store._list("""
                    SELECT id FROM crew_task WHERE user_id = :user_id AND root_id = :root AND id <> root_id
                        AND (CAST(:agent AS uuid) IS NULL OR owner_agent_id = :agent)
                """, root=UUID(task["id"]), agent=bots[bot] if bot else None)
                ids = {child["id"] for child in children}
                row, = [row for row in await store.active() if row["task_id"] in ids]
                return row

            async def claim(task, bot=None, *, blocked=False):
                row = await assignment(task, bot)
                payload = await store.claim(row, cfg)
                if blocked:
                    assert payload is None
                    return
                assert payload is not None
                return {**row, "payload": payload, "status": "starting"}

            async def finish(row, answer="Resposta", *, lost=False):
                step = row["payload"]["step"]
                session = step.get("conversation_session") or {}
                continuous = session.get("mode") in ("open", "resume")
                external_id = session.get("provider_session_id") or f"provider-{row['id']}"
                zion_id = session.get("zion_session_id") or f"ses_20261217_{row['id'].hex[:8]}"
                origin = session.get("origin_assignment_id") or str(row["id"])

                async def zion_call(name, args):
                    assert (name, args["id"]) == ("record_get", zion_id)
                    return {"kind": "session", "domain": room["zion_domain"], "status": "done",
                            "agent": "claude_code" if step["provider"] == "claude" else "codex",
                            "agent_session_id": external_id, "origin": f"crew:{origin}"}

                async def host_status(_device, action, args):
                    assert (action, args["assignment_id"]) == ("crew.status", str(row["id"]))
                    if lost:
                        return {"status": "lost", "last_seq": 1, "events": [{"seq": 1, "kind": "lost"}]}
                    result = {"answer": answer, "provider_session_id": external_id, "zion_session_id": zion_id,
                              "tree_stopped": True, "base_sha": row["base_sha"], "profile": step["profile"]}
                    if workspace := row["payload"]["approval"].get("workspace"):
                        result["workspace"] = workspace["resources"]
                    if continuous or session.get("mode") == "aside":
                        result["conversation_session"] = {
                            "id": session.get("id"), "mode": session["mode"], "workdir": session.get("workdir") or "/fixture/chat",
                            "elapsed_ms": 2700, "usage": {"input_tokens": 16, "cache_read_tokens": 184, "unknown": 42},
                            "reported_cost": {"amount": 0.01, "currency": "USD"},
                        }
                    if session.get("mode") == "aside":
                        result["zion_session_id"] = None
                    return {"status": "panel_answered", "last_seq": 1, "result": result,
                            "events": [{"seq": 1, "kind": "panel_answered"}]}

                monkeypatch.setattr(execution, "host_request", host_status)
                await execution.reconcile(store, row, SimpleNamespace(chamar=zion_call), cfg)

                async def join(prompt, opinions, **kwargs):
                    return "Síntese da Neo" if opinions else f"Resposta Neo a {prompt[-160:]}"

                await panel.advance(store, join)
                return await store.assignment(row["task_id"])

            yield SimpleNamespace(http=http, path=path, store=store, other=other, default=default, alternate=alternate,
                                  bots=bots, send=send, assignment=assignment, claim=claim, finish=finish, host=host,
                                  domains=domains, cfg=cfg)
    finally:
        await db.dispose()


def session_at(row):
    return row["payload"]["step"]["conversation_session"]


@pytest.mark.asyncio
async def test_permission_profile_requires_local_revocation_and_reopens_session(office, monkeypatch):
    b = office
    full_access = True

    async def grant_status(device, action, arguments):
        assert (device, action, arguments) == (
            "mac", "crew.workspace.bot_grant", {"bot": str(b.bots["claude"]), "provider": "claude"},
        )
        return {"full_access": full_access}

    monkeypatch.setattr(crew, "host_request", grant_status)
    first = await b.claim(await b.send("Antes da troca de perfil"))
    await b.finish(first)
    endpoint = f"/api/v1/crew/bots/{b.bots['claude']}/permission-profile"
    assert (await b.http.patch(endpoint, json={"profile": "reviewer", "revision": 0})).status_code == 422
    assert (await b.http.patch(endpoint, json={"profile": "readonly", "revision": 0})).status_code == 409
    full_access = False
    response = await b.http.patch(endpoint, json={"profile": "readonly", "revision": 0})
    assert response.status_code == 200, response.text
    assert response.json()["spec"]["permission_profile"] == "readonly"
    assert (await b.http.patch(endpoint, json={"profile": "writer", "revision": 0})).status_code == 409
    next_turn = await b.claim(await b.send("Depois da troca de perfil"))
    assert session_at(next_turn)["mode"] == "open"
    assert session_at(next_turn)["id"] != session_at(first)["id"]


@pytest.mark.asyncio
async def test_workspace_candidates_need_confirmation_and_legacy_chat_still_dispatches(office, monkeypatch):
    b = office
    linked = {}
    supports_workspace = False

    async def workspace_host(device, action, arguments):
        assert device == arguments["device_id"] == "mac"
        if action == "crew.workspace.status":
            return {"workspace_multi_root": supports_workspace,
                    "available": [key for key in arguments["resource_ids"] if key in linked],
                    "repo_candidates": {key: linked[key] for key in arguments["resource_ids"] if key in linked}}
        assert action == "crew.workspace.register_repo"
        assert arguments["repo"]["path"].startswith("/fixture/")
        linked[arguments["resource_id"]] = execution.approval_hash(arguments["repo"])
        return {"resource_id": arguments["resource_id"], "available": True}

    monkeypatch.setattr(crew, "host_request", workspace_host)
    path = f"{b.path}/workspace"
    old_scope = (await b.http.get(path)).json()
    assert not old_scope["workspace_multi_root"]
    assert old_scope["links"] == old_scope["candidates"] == []
    turn = await b.send("Consulta legada", repo="repo")
    row = await b.claim(turn)
    payload = row["payload"]
    assert payload["repo"]["name"] == "repo"
    assert "workspace" not in payload["step"]
    assert (await b.finish(row))["status"] == "delivered"

    supports_workspace = True
    settings = await b.http.patch(f"{b.path}/settings", json={"default_repo": "repo"})
    assert settings.status_code == 200
    scope = (await b.http.get(path)).json()
    candidate, = scope["candidates"]
    assert candidate["pre_selecionado"] is True
    assert scope["links"] == scope["resources"] == []
    assert "/fixture/" not in str(scope)
    resource_id = str(uuid4())
    body = {"resource_id": resource_id, "alias": "Projeto", "candidate_id": candidate["id"]}
    for _ in range(2):
        registered = await b.http.post(f"{path}/links", json=body)
        assert registered.status_code == 201, registered.text
        assert registered.json()["revision"] == 1
        assert registered.json()["pre_selecionado"] is True
    scope = (await b.http.get(path)).json()
    link, = scope["links"]
    assert link["resource_id"] == resource_id and link["available"]
    assert scope["candidates"] == []
    assert len(linked) == 1
    collision = await b.http.post(f"{path}/links", json={**body, "resource_id": str(uuid4()), "alias": "outro-alias"})
    assert collision.status_code == 409
    assert collision.json()["detail"] == "Este repositório já está vinculado à sala. Edite o vínculo existente."
    assert len(linked) == 1
    other_path = f"/api/v1/crew/rooms/{b.other['id']}/workspace"
    assert (await b.http.patch(f"/api/v1/crew/rooms/{b.other['id']}/settings",
                               json={"default_repo": "repo"})).status_code == 200
    other = await b.http.post(f"{other_path}/links", json={"resource_id": resource_id, "alias": "Referencia"})
    assert other.status_code == 201, other.text
    assert other.json()["resource_id"] == resource_id

    endpoint = f"{path}/links/{resource_id}"
    edit = await b.http.patch(endpoint, json={"revision": 1, "alias": "Renomeado", "pre_selecionado": False})
    assert edit.status_code == 200 and edit.json()["revision"] == 2
    assert (await b.http.get(path)).json()["candidates"] == []
    assert (await b.http.delete(endpoint, params={"revision": 1})).status_code == 409
    assert (await b.http.delete(endpoint, params={"revision": 2})).status_code == 200
    scope = (await b.http.get(path)).json()
    assert scope["links"] == []
    assert scope["candidates"] == [candidate]
    other_scope = (await b.http.get(other_path)).json()
    assert len(other_scope["links"]) == 1
    other_candidate, = other_scope["candidates"]
    assert other_candidate["name"] == candidate["name"] and other_candidate["id"] != candidate["id"]


@pytest.mark.asyncio
async def test_workspace_pins_two_repos_and_reopens_when_a_sha_changes(office, monkeypatch):
    b = office
    for domain in b.domains:
        domain["repos"].append({"name": "biblioteca", "path": f"/fixture/{domain['slug']}/lib"})

    async def workspace_host(device, action, arguments):
        assert device == "mac"
        if action == "crew.workspace.status":
            return {"workspace_multi_root": True, "available": [], "providers": ["claude"]}
        assert action == "crew.workspace.register_repo"
        return {"resource_id": arguments["resource_id"], "available": True}

    monkeypatch.setattr(crew, "host_request", workspace_host)
    settings = await b.http.patch(f"{b.path}/settings", json={"default_repo": "repo"})
    assert settings.status_code == 200
    path = f"{b.path}/workspace"
    choices = (await b.http.get(path)).json()["candidates"]
    ids = []
    for item in choices:
        resource = str(uuid4())
        link = await b.http.post(f"{path}/links", json={"resource_id": resource, "alias": item["name"],
                                                      "candidate_id": item["id"]})
        assert link.status_code == 201, link.text
        ids.append(resource)
    assert len(ids) == 2
    first = await b.claim(await b.send("Leia os dois recursos", workspace=ids))
    assert first["payload"]["repo"] is None
    composition = first["payload"]["approval"]["workspace"]["resources"]
    assert {item["alias"] for item in composition} == {"repo", "biblioteca"}
    assert {item["sha"] for item in composition} == {"b" * 40}
    assert (await b.finish(first))["status"] == "delivered"
    same = await b.claim(await b.send("Continue nos mesmos recursos", workspace=list(reversed(ids))))
    assert session_at(same)["mode"] == "resume"
    assert session_at(same)["id"] == session_at(first)["id"]
    assert (await b.finish(same))["status"] == "delivered"

    b.host.workspace_sha = "c" * 40
    updated = await b.send("Confira as versões novas", workspace=ids)
    changed = await b.claim(updated)
    assert session_at(changed)["mode"] == "open"
    assert session_at(changed)["id"] != session_at(first)["id"]
    progress = (await b.http.get(f"/api/v1/crew/tasks/{updated['id']}/execution")).json()["panel"]
    assert len(progress["workspace"]) == 2
    assert {item["sha"] for item in progress["workspace"]} == {"c" * 40}


@pytest.mark.asyncio
async def test_task_workspace_pins_grant_and_requires_review_if_edit_base_advances(office, monkeypatch):
    b = office
    base = "a" * 40

    async def host_request(device, action, arguments):
        assert device == "mac"
        if action == "crew.workspace.status":
            return {"workspace_multi_root": True, "available": []}
        if action == "crew.workspace.register_repo":
            return {"resource_id": arguments["resource_id"], "available": True}
        assert action == "crew.workspace.inspect_task"
        return {"workspace_multi_root": True,
                "task_workspace": {"device_id": device, "edit": {**arguments["selection"]["edit"], "sha": base}, "read": []},
                "approval": {"base_sha": base, "profile": "f" * 64}}

    monkeypatch.setattr(crew, "host_request", host_request)
    monkeypatch.setattr(execution, "host_request", host_request)
    monkeypatch.setattr(execution, "get_device_control_broadcaster",
                        lambda: SimpleNamespace(is_connected=lambda _: True))
    await b.http.patch(f"{b.path}/settings", json={"default_repo": "repo"})
    path = f"{b.path}/workspace"
    candidate, = (await b.http.get(path)).json()["candidates"]
    resource = str(uuid4())
    linked = await b.http.post(f"{path}/links", json={
        "resource_id": resource, "alias": "repo", "candidate_id": candidate["id"],
    })
    assert linked.status_code == 201
    proposed = await b.http.post(f"{b.path}/tasks", json={
        "submission_id": str(uuid4()), "agent_id": str(b.bots["claude"]), "request": "Edite o README",
    })
    assert proposed.status_code == 201, proposed.text
    item = proposed.json()
    task = f"/api/v1/crew/tasks/{item['id']}"
    body = {"revision": item["revision"], "workspace": {"edit": resource, "read": []}}
    preview = await b.http.post(f"{task}/preview", json=body)
    assert preview.status_code == 200, preview.text
    assert preview.json()["workspace"]["edit"]["sha"] == base
    approved = await b.http.post(f"{task}/approve", json={**body, "fingerprint": preview.json()["fingerprint"]})
    assert approved.status_code == 202, approved.text
    row, = [row for row in await b.store.active() if str(row["task_id"]) == item["id"]]
    assert row["payload"]["workspace_grant"]["task_workspace"] == row["payload"]["task_workspace"]
    assert "path" not in row["payload"]["repo"]
    base = "b" * 40
    await execution.cycle(b.store, b.cfg, None)
    result = (await b.http.get(f"{task}/execution")).json()["assignment"]
    assert result["status"] == "failed" and result["result"]["workspace_stale"]
    reopened = await b.http.post(f"{task}/review-workspace", json={"revision": item["revision"]})
    assert reopened.status_code == 200, reopened.text
    new_body = {**body, "revision": reopened.json()["revision"]}
    current = await b.http.post(f"{task}/preview", json=new_body)
    assert current.status_code == 200 and current.json()["base_sha"] == base
    accepted = await b.http.post(f"{task}/approve", json={**new_body, "fingerprint": current.json()["fingerprint"]})
    assert accepted.status_code == 202, accepted.text
    retried, = [row for row in await b.store.active() if str(row["task_id"]) == item["id"]]
    claimed = await b.store.claim(retried, b.cfg)
    assert claimed["task_workspace"]["edit"]["sha"] == base


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["claude", "codex"])
async def test_live_folder_scope_is_checked_on_every_read_and_receipts_omit_content(office, monkeypatch, provider):
    b = office
    resource = uuid4()
    content = "versão 1"
    offline = False
    if provider == "claude":
        second = await b.store.create_bot("Leitor da bancada", "claude", "", {})
        b.bots["second"] = second["id"]
    reader = "second" if provider == "claude" else "codex"
    room_id = UUID(b.path.rsplit("/", 1)[1])
    await b.store.set_room_agents(room_id, list(b.bots.values()), 10)

    async def host_request(device, action, arguments):
        assert device == "mac"
        if action == "crew.workspace.status":
            return {"workspace_multi_root": True, "live_folders": True, "available": [str(resource)],
                    **({"live_folder_providers": b.host.live_folder_providers}
                       if hasattr(b.host, "live_folder_providers") else {})}
        assert action == "crew.workspace.folder" and arguments["resource_id"] == str(resource)
        if offline:
            raise execution.DeviceOffline()
        return {"text": content, "sha256": hashlib.sha256(content.encode()).hexdigest(),
                "mtime": "2026-12-19T19:00:00Z"}

    monkeypatch.setattr(crew, "host_request", host_request)
    monkeypatch.setattr(live_folder, "host_request", host_request)
    b.host.live_folders = True
    route = f"{b.path}/workspace"
    folder = await b.http.post(f"{route}/folders", json={
        "resource_id": str(resource), "alias": "contratos", "name": "Contratos",
        "reader_ids": [str(b.bots["claude"]), str(b.bots[reader])],
    })
    assert folder.status_code == 201, folder.text
    if provider == "codex":
        assert (await b.http.get(route)).json()["live_folder_providers"] == ["claude"]
        await b.send("Leia o contrato", bot="codex", live_folders=[str(resource)], expected=409)
        b.host.live_folder_providers = ["claude", "codex"]
        assert (await b.http.get(route)).json()["live_folder_providers"] == ["claude", "codex"]
    turn = await b.send("Leiam o contrato", bot=None, live_folders=[str(resource)],
                        targets=[str(b.bots["claude"]), str(b.bots[reader])])
    row = await b.assignment(turn, "claude")
    token_hash = "1" * 64
    claimed = await b.store.claim(row, b.cfg, token_hash=token_hash)
    assert claimed["approval"]["live_folders"] == [{"resource_id": str(resource), "alias": "contratos"}]
    client = Delegation(b.store, b.cfg, token_hash)
    first = await live_folder.call(client, "read", resource, "contrato.md")
    assert first["text"] == "versão 1"
    other_token_hash = "2" * 64
    other = await b.assignment(turn, reader)
    other_claim = await b.store.claim(other, b.cfg, token_hash=other_token_hash)
    assert other_claim["step"]["provider"] == provider
    assert other_claim["approval"]["live_folders"] == claimed["approval"]["live_folders"]
    other_client = Delegation(b.store, b.cfg, other_token_hash)
    shared = await live_folder.call(other_client, "read", resource, "contrato.md")
    assert shared["sha256"] == first["sha256"]
    content = "versão 2"
    reread = await live_folder.call(client, "read", resource, "contrato.md")
    assert reread["text"] == "versão 2" and reread["sha256"] != first["sha256"]
    view = (await b.http.get(f"/api/v1/crew/tasks/{turn['id']}/execution")).json()["panel"]
    assert len(view["folder_reads"]) == 3
    assert not any("text" in receipt for receipt in view["folder_reads"])
    changed = await b.http.patch(f"{route}/links/{resource}", json={
        "revision": 1, "alias": "contratos", "pre_selecionado": False, "reader_ids": [str(b.bots[reader])],
    })
    assert changed.status_code == 200
    with pytest.raises(ValueError, match="permissão"):
        await live_folder.call(client, "read", resource, "contrato.md")
    offline = True
    with pytest.raises(ValueError, match="Mac offline"):
        await live_folder.call(other_client, "read", resource, "contrato.md")
    offline = False
    assert (await live_folder.call(other_client, "read", resource, "contrato.md"))["sha256"] == reread["sha256"]


@pytest.mark.asyncio
async def test_bot_skill_install_and_removal_change_only_that_bots_next_session(office, monkeypatch):
    b = office
    b.host.catalog_skills = True
    b.host.catalog_skill_max_bytes = 64 * 1024
    path = f"/api/v1/crew/bots/{b.bots['claude']}/skills"
    source = "https://github.com/example/editor/tree/main/skills/editor"
    body = ("Check the outline.\n" * 1900).strip()

    async def download(url, **kwargs):
        assert url == "https://raw.githubusercontent.com/example/editor/main/skills/editor/SKILL.md"
        assert 32 * 1024 < len(body.encode()) < kwargs["limit"]
        return f"---\nname: editor\ndescription: Review an outline.\nallowed-tools: Bash\n---\n{body}".encode()

    monkeypatch.setattr(bot_skills, "_get", download)
    first = await b.claim(await b.send("Primeira pergunta"))
    assert "catalog_skills" not in first["payload"]["step"]
    await b.finish(first)
    installed = await b.http.post(path, json={"source_url": source})
    assert installed.status_code == 200, installed.text
    skill, = installed.json()["skills"]
    assert "body" not in skill
    assert (await b.http.post(path, json={"source_url": source})).json() == installed.json()
    assert (await b.http.get(path)).json() == installed.json()
    assert await bot_skills.most_installed(b.store, 4) == [
        {"name": skill["name"], "description": skill["description"], "source_url": skill["source_url"],
         "repository": "example/editor", "bot_count": 1}
    ]

    second = await b.claim(await b.send("Pergunta com skill"))
    assert session_at(second)["mode"] == "open"
    assert session_at(first)["id"] != session_at(second)["id"]
    assert second["payload"]["step"]["catalog_skills"] == [
        {"name": "editor", "description": "Review an outline.", "body": body}
    ]
    await b.finish(second)

    same = await b.claim(await b.send("Mesma skill"))
    assert session_at(same)["mode"] == "resume"
    assert session_at(same)["id"] == session_at(second)["id"]
    await b.finish(same)

    other = await b.claim(await b.send("Pergunta ao outro bot", bot="codex"), "codex")
    assert "catalog_skills" not in other["payload"]["step"]
    await b.finish(other)

    assert (await b.http.delete(f"{path}/{skill['id']}")).json() == {"skills": []}
    assert (await b.http.delete(f"{path}/{skill['id']}")).json() == {"skills": []}
    fourth = await b.claim(await b.send("Depois de remover"))
    assert session_at(fourth)["mode"] == "open" and session_at(fourth)["id"] != session_at(second)["id"]
    assert "catalog_skills" not in fourth["payload"]["step"]


@pytest.mark.asyncio
async def test_chat_reports_the_quota_holding_an_answer_in_the_queue(office):
    b = office
    task = await b.send("Pergunta para o Codex", bot="codex")
    assignment = await b.assignment(task, "codex")
    now = datetime.now(timezone.utc)
    reset = now + timedelta(minutes=45)
    sample = {"epoch": now.timestamp(), "meters": [{"used_pct": 85, "resets_at": reset.isoformat()}]}
    await b.store.observe_quota(assignment["account_id"], sample)
    await b.claim(task, "codex", blocked=True)

    path = f"/api/v1/crew/tasks/{task['id']}/execution"
    answer, = (await b.http.get(path)).json()["panel"]["answers"]
    assert answer["status"] == "queued"
    assert answer["quota"] == {"kind": "threshold", "used_pct": 85, "threshold_pct": 85, "auto_resume": True,
                               "recheck_at": None, "can_retry": False, "estimated": False,
                               "hold_until": reset.isoformat().replace("+00:00", "Z")}

    decision = {"revision": 1, "child_id": answer["child_id"], "auto_resume": False}
    quota_path = f"/api/v1/crew/tasks/{task['id']}/quota_resume"
    assert (await b.http.post(quota_path, json={**decision, "auto_resume": "false"})).status_code == 422
    assert (await b.http.post(quota_path, json={**decision, "retry_now": True})).status_code == 409
    assert (await b.http.post(quota_path, json=decision)).status_code == 200

    sample["meters"][0]["used_pct"] = 56
    await b.store.observe_quota(assignment["account_id"], sample)
    await b.claim(task, "codex", blocked=True)
    answer, = (await b.http.get(path)).json()["panel"]["answers"]
    assert answer["quota"]["can_retry"]
    assert (await b.http.post(quota_path, json={**decision, "retry_now": True})).status_code == 200
    await b.claim(task, "codex")
    answer, = (await b.http.get(path)).json()["panel"]["answers"]
    assert "quota" not in answer


@pytest.mark.asyncio
@pytest.mark.parametrize("auto_resume", [False, True])
async def test_codex_quota_refusal_retries_the_same_message_once(office, monkeypatch, auto_resume):
    b = office
    original = await b.send("Mensagem original para o Codex", bot="codex")
    row = await b.claim(original, "codex")
    reset = datetime.now(timezone.utc) + timedelta(hours=1)

    async def refused(_device, action, args):
        assert (action, args["assignment_id"]) == ("crew.status", str(row["id"]))
        return {"status": "partial", "last_seq": 1, "events": [{"seq": 1, "kind": "partial"}],
                "result": {"quota_exhausted": True, "quota_resets_at": reset.isoformat()}}

    monkeypatch.setattr(execution, "host_request", refused)
    cfg = Crew(enabled=True)
    await execution.reconcile(b.store, row, None, cfg)
    await execution.reconcile(b.store, row, None, cfg)
    retry = await b.assignment(original, "codex")
    assert retry["task_id"] == row["task_id"] and retry["id"] != row["id"] and retry["attempt"] == 2

    path = f"/api/v1/crew/tasks/{original['id']}"
    answer, = (await b.http.get(f"{path}/execution")).json()["panel"]["answers"]
    assert answer["quota"]["kind"] == "exhausted" and not answer["quota"]["auto_resume"]
    await b.claim(original, "codex", blocked=True)
    decision = {"revision": 1, "child_id": answer["child_id"], "auto_resume": auto_resume}
    if auto_resume:
        assert (await b.http.post(f"{path}/quota_resume", json=decision)).status_code == 200
        await b.claim(original, "codex", blocked=True)

    class AfterRenewal(datetime):
        @classmethod
        def now(cls, tz=None):
            return reset + timedelta(seconds=1)

    monkeypatch.setattr(execution, "datetime", AfterRenewal)
    monkeypatch.setattr(panel, "datetime", AfterRenewal)
    if not auto_resume:
        await b.claim(original, "codex", blocked=True)
        assert (await b.http.post(f"{path}/quota_resume", json={**decision, "retry_now": True})).status_code == 200
    claimed = await b.claim(original, "codex")
    assert "Mensagem original para o Codex" in claimed["payload"]["request"]
    assert session_at(claimed)["mode"] == "open"
    assert (await b.finish(claimed))["status"] == "delivered"
    answer, = (await b.http.get(f"{path}/execution")).json()["panel"]["answers"]
    assert not answer.get("quota") and answer["answer"] == "Resposta"


@pytest.mark.asyncio
async def test_api_scopes_tasks_stages_and_history_to_the_selected_conversation(office):
    b = office
    renamed = await b.http.patch(f"{b.path}/threads/{b.alternate}", json={"title": "Geral"})
    assert renamed.status_code == 200 and not renamed.json()["is_default"]
    body = {"agent_id": str(b.bots["claude"]), "request": "Corrija", "submission_id": str(uuid4())}
    first = await b.http.post(f"{b.path}/tasks", json=body)
    assert first.status_code == 201
    repeated = await b.http.post(f"{b.path}/tasks", json={**body, "thread_id": b.alternate})
    assert repeated.status_code == 409
    stage = await b.http.post(f"{b.path}/stages", json={
        "title": "Etapa B", "carta": {"objetivo": "Conferir o isolamento"}, "thread_id": b.alternate,
    })
    assert stage.status_code == 201 and stage.json()["thread_id"] == b.alternate
    assert (await b.http.get(f"{b.path}/stages")).json() == {"stages": []}
    assert (await b.http.get(f"{b.path}/stages", params={"thread_id": b.alternate})).json()["stages"][0]["id"] == stage.json()["id"]
    b_path = f"/api/v1/crew/rooms/{b.other['id']}"
    assert (await b.http.get(f"{b_path}/tasks", params={"thread_id": b.alternate})).status_code == 404

    task = await b.send("Pergunta B", thread=b.alternate)
    history = await b.http.post(f"{b.path}/history", json={"action": "delete"})
    assert history.status_code == 200
    assert (await b.http.get(f"{b.path}/tasks")).json()["tasks"] == [first.json()]
    assert (await b.http.get(f"{b.path}/tasks", params={"thread_id": b.alternate})).json()["tasks"][0]["id"] == task["id"]
    assert (await b.http.post(f"{b.path}/history", json={"action": "delete", "thread_id": b.alternate})).status_code == 409


@pytest.mark.asyncio
async def test_same_bot_resumes_in_a_b_a_and_late_answers_survive_the_cursor(office):
    b = office
    a1 = await b.send("Marcador exclusivo A", repo="repo")
    first = await b.claim(a1)
    assert session_at(first)["mode"] == "open"
    waiting = await b.send("Segunda pergunta de A", repo="repo")
    await b.claim(waiting, blocked=True)
    b1 = await b.send("Marcador exclusivo B", thread=b.alternate, repo="repo")
    alternate = await b.claim(b1)
    assert session_at(alternate)["mode"] == "open"
    assert session_at(alternate)["id"] != session_at(first)["id"]
    assert "Marcador exclusivo A" not in alternate["payload"]["request"]
    assert (await b.finish(alternate))["status"] == "delivered"
    result = await b.finish(first, "Resposta inaugural A")
    assert result["status"] == "delivered"
    receipt = result["result"]["conversation_session"]
    assert receipt["elapsed_ms"] == 2700 and receipt["usage"] == {"input_tokens": 16, "cache_read_tokens": 184}
    assert receipt["reported_cost"] == {"amount": 0.01, "currency": "USD"}
    execution_status = (await b.http.get(f"/api/v1/crew/tasks/{a1['id']}/execution")).json()["panel"]
    assert "workdir" not in execution_status["answers"][0]["conversation_session"]

    # A consulta de Codex começa antes da segunda entrega de Claude e termina depois dela.
    late = await b.send("Consulta ao Codex", bot="codex")
    codex = await b.claim(late)
    b.host.sha = "b" * 40
    # A segunda pergunta já estava na fila com a base anterior.
    second = await b.claim(waiting)
    continuity = session_at(second)
    assert continuity["mode"] == "resume" and continuity["id"] == session_at(first)["id"]
    assert continuity["provider_session_id"] and continuity["workdir"] == "/fixture/chat"
    packet = second["payload"]["request"]
    assert "Segunda pergunta de A" in packet and "Consulta ao Codex" not in packet
    assert "Marcador exclusivo A" not in packet and "Marcador exclusivo B" not in packet
    assert (await b.finish(second, "Segunda resposta A"))["status"] == "delivered"
    assert (await b.finish(codex, "Parecer tardio de Codex"))["status"] == "delivered"

    a3 = await b.send("Terceira pergunta de A", repo="repo")
    third = await b.claim(a3)
    assert session_at(third)["id"] == continuity["id"]
    assert (session_at(third)["previous_base_sha"], third["base_sha"]) == ("a" * 40, "b" * 40)
    assert "Parecer tardio de Codex" in third["payload"]["request"]
    assert (await b.finish(third, lost=True))["status"] == "partial"
    notices = (await b.http.get(f"{b.path}/threads/{b.default}/notices")).json()["notices"]
    assert len(notices) == 1 and notices[0]["root_id"] == a3["id"]
    assert (await b.http.get(f"{b.path}/threads/{b.alternate}/notices")).json() == {"notices": []}
    a4 = await b.send("Volta após perda", repo="repo")
    reopened = await b.claim(a4)
    assert session_at(reopened)["mode"] == "open" and session_at(reopened)["id"] != continuity["id"]
    assert "Marcador exclusivo B" not in reopened["payload"]["request"]


@pytest.mark.asyncio
async def test_conversation_activity_tracks_only_its_visible_deliveries(office):
    b = office

    async def activity():
        response = await b.http.get(f"{b.path}/threads")
        assert response.status_code == 200, response.text
        return {row["id"]: row for row in response.json()["threads"]}

    main = await b.send("Trabalho em Geral")
    running = await activity()
    assert running[b.default]["in_progress"] is True
    assert running[b.default]["last_reply_at"] is None
    assert running[b.alternate]["in_progress"] is False

    row = await b.claim(main)
    await b.finish(row, "Resposta de Geral")
    tasks = (await b.http.get(f"{b.path}/tasks")).json()["tasks"]
    finished = await activity()
    assert finished[b.default]["in_progress"] is False
    assert finished[b.default]["last_reply_at"] == tasks[0]["finished_at"]
    assert finished[b.alternate]["last_reply_at"] is None

    aside = await b.send("Dúvida avulsa", bot=None, aside_of=str(row["task_id"]))
    await b.finish(await b.claim(aside), "Resposta avulsa")
    assert (await activity())[b.default]["last_reply_at"] == finished[b.default]["last_reply_at"]
    promoted = await b.http.post(f"{b.path}/asides/{aside['id']}/promote", json={"thread_id": b.default})
    assert promoted.status_code == 200
    assert (await activity())[b.default]["last_reply_at"] > finished[b.default]["last_reply_at"]

    cleared = await b.http.post(f"{b.path}/history", json={"action": "delete", "thread_id": b.default})
    assert cleared.status_code == 200
    assert (await activity())[b.default]["last_reply_at"] is None


@pytest.mark.asyncio
async def test_reply_uses_the_database_and_an_aside_is_visible_only_after_promotion(office):
    b = office
    main = await b.send("Primeira pergunta")
    row = await b.claim(main)
    whole = "Texto fiel do banco " + ("a" * 80) + " FIM DA CITAÇÃO"
    await b.finish(row, whole)
    reference = str(row["task_id"])
    await b.send("Escolha inválida", thread=b.alternate, bot=None, reply_to=reference, expected=404)
    followup = await b.send("Explique aquela conclusão", bot=None, reply_to=reference, quoted_text="TEXTO FORJADO")
    assert followup["reply_preview"] == {"name": "Claude", "text": whole}
    continuous = await b.claim(followup)
    prompt = continuous["payload"]["request"]
    assert "Texto fiel do banco" in prompt and "FIM DA CITAÇÃO" not in prompt and "TEXTO FORJADO" not in prompt
    assert continuous["payload"]["step"]["provider"] == "claude"
    aside = await b.send("DÚVIDA ISOLADA", bot=None, aside_of=reference)
    isolated = await b.claim(aside)
    assert session_at(isolated) == {"mode": "aside"}
    assert "FIM DA CITAÇÃO" in isolated["payload"]["request"]
    await b.finish(isolated, "Resposta da dúvida avulsa")
    await b.finish(continuous)
    assert [task["id"] for task in (await b.http.get(f"{b.path}/asides", params={"aside_of": reference})).json()["asides"]] == [
        aside["id"],
    ]
    tasks = (await b.http.get(f"{b.path}/tasks")).json()["tasks"]
    assert aside["id"] not in {task["id"] for task in tasks}
    turn = next(task for task in tasks if task["id"] == followup["id"])
    assert turn["reply_preview"] == followup["reply_preview"]
    all_asides = await b.http.get(f"{b.path}/asides", params={"thread_id": b.default})
    assert [task["id"] for task in all_asides.json()["asides"]] == [aside["id"]]
    other_asides = await b.http.get(f"{b.path}/asides", params={"thread_id": b.alternate})
    assert other_asides.json() == {"asides": []}

    before = await b.send("Continue antes da promoção")
    before_row = await b.claim(before)
    assert "DÚVIDA ISOLADA" not in before_row["payload"]["request"]
    await b.finish(before_row)
    url = f"{b.path}/asides/{aside['id']}/promote"
    promoted = await b.http.post(url, json={})
    assert promoted.status_code == 200, promoted.text
    assert (await b.http.post(url, json={})).json() == promoted.json()
    after = await b.send("Continue após a promoção")
    after_row = await b.claim(after)
    assert after_row["payload"]["request"].count("DÚVIDA ISOLADA") == 1
    await b.finish(after_row)
    again = await b.send("Mais um turno")
    again_row = await b.claim(again)
    assert "DÚVIDA ISOLADA" not in again_row["payload"]["request"]
    await b.finish(again_row)

    compact = await b.http.post(f"{b.path}/history", json={"action": "compact"})
    assert compact.status_code == 200 and "DÚVIDA ISOLADA" in compact.json()["settings"]["chat_context"]["summary"]
    reply = await b.send("@codex Confira a conclusão", bot=None, reply_to=reference)
    codex = await b.claim(reply)
    assert codex["payload"]["step"]["provider"] == "codex"
    assert session_at(codex)["mode"] == "open" and "FIM DA CITAÇÃO" in codex["payload"]["request"]


@pytest.mark.asyncio
@pytest.mark.parametrize("resume", [False, True], ids=["initial-history", "live-updates"])
async def test_reply_recovers_tail_of_a_message_truncated_in_history(office, resume):
    b = office
    if resume:
        initial = await b.claim(await b.send("Abra a sessão", bot="codex"))
        await b.finish(initial)

    source_task = await b.send("Escreva uma resposta longa")
    source = await b.claim(source_task)
    prefix = "Trecho longo da resposta. "
    marker = "FIM DA MENSAGEM CITADA"
    limit = max(b.cfg.chat_history_chars, b.cfg.event_text_max_chars)
    answer = (prefix * (limit // len(prefix) + 1)) + marker
    await b.finish(source, answer)
    execution_view = (await b.http.get(f"/api/v1/crew/tasks/{source_task['id']}/execution")).json()
    stored, = execution_view["panel"]["answers"]
    assert stored["answer"] == answer

    unquoted = await b.claim(await b.send("Qual é o final?", bot="codex"))
    assert session_at(unquoted)["mode"] == ("resume" if resume else "open")
    assert prefix in unquoted["payload"]["request"]
    assert marker not in unquoted["payload"]["request"]
    await b.finish(unquoted)

    reply = await b.send("@codex Qual é o final?", bot=None, reply_to=str(source["task_id"]))
    quoted = await b.claim(reply)
    assert session_at(quoted)["mode"] == "resume"
    assert session_at(quoted)["id"] == session_at(unquoted)["id"]
    assert answer in quoted["payload"]["request"]


@pytest.mark.asyncio
async def test_reply_to_old_name_still_targets_the_original_bot(office):
    b = office
    first = await b.send("Pergunta original")
    row = await b.claim(first)
    await b.finish(row, "Resposta original")
    reference = str(row["task_id"])

    renamed = await b.http.patch(f"/api/v1/crew/bots/{b.bots['claude']}", json={
        "name": "Relator Diário", "revision": 0,
    })
    assert renamed.status_code == 200, renamed.text
    first_run = (await b.http.get(f"/api/v1/crew/tasks/{first['id']}/execution")).json()["panel"]
    assert [(answer["agent_id"], answer["name"]) for answer in first_run["answers"]] == [(str(b.bots["claude"]), "Claude")]
    replacement = await b.store.create_bot("Claude", "neo", "", {})
    await b.store.set_room_agents(row["room_id"], [*b.bots.values(), replacement["id"]], 8)

    old_reply = await b.send("Continue a resposta", bot=None, reply_to=reference)
    original = await b.claim(old_reply)
    assert original["agent_id"] == b.bots["claude"]
    assert old_reply["reply_preview"] == {"name": "Claude", "text": "Resposta original"}
    await b.finish(original)

    new_mention = await b.send("@relator-diario Pode explicar?", bot=None, reply_to=reference)
    assert (await b.claim(new_mention))["agent_id"] == b.bots["claude"]
    reused = await b.send("@claude Pode explicar?", bot=None, reply_to=reference)
    assert reused["owner_agent_id"] == str(replacement["id"])


@pytest.mark.asyncio
async def test_compaction_keeps_later_messages_and_excludes_unpromoted_asides(office, monkeypatch):
    import asyncio

    b = office
    first = await b.send("Histórico original")
    row = await b.claim(first)
    await b.finish(row)
    aside = await b.send("Dúvida avulsa que fica de fora", bot=None, aside_of=str(row["task_id"]))
    await b.finish(await b.claim(aside), "Resposta avulsa que fica de fora")
    entered, finish_summary = asyncio.Event(), asyncio.Event()

    async def summarize(_db, _router, _cfg, _previous, history):
        assert "Histórico original" in str(history)
        assert "fica de fora" not in str(history)
        entered.set()
        await finish_summary.wait()
        return "Resumo congelado"

    monkeypatch.setattr(panel, "summarize_chat", summarize)
    compact = asyncio.create_task(b.http.post(f"{b.path}/history", json={"action": "compact"}))
    await asyncio.wait_for(entered.wait(), timeout=5)
    try:
        later = await b.send("Enviado depois do corte")
        await b.finish(await b.claim(later))
    finally:
        finish_summary.set()
    result = await compact
    assert result.status_code == 200
    following = await b.claim(await b.send("Veja o estado"))
    assert session_at(following)["mode"] == "open"
    prompt = following["payload"]["request"]
    assert "Enviado depois do corte" in prompt and "Resumo congelado" in prompt
    assert "Histórico original" not in prompt and "fica de fora" not in prompt


@pytest.mark.asyncio
async def test_worker_only_sends_the_session_extension_to_a_capable_host(office, monkeypatch):
    b = office
    replies = []

    async def start(_device, action, payload):
        assert action == "crew.panel.start"
        assert "chat_delivery" not in payload and "access_context" not in payload["step"]
        replies.append(payload)
        return {"accepted": True}

    monkeypatch.setattr(execution, "host_request", start)
    monkeypatch.setattr(execution, "get_device_control_broadcaster",
                        lambda: SimpleNamespace(is_connected=lambda _: True))
    capable = await b.send("Conversa com host capaz")
    await execution.cycle(b.store, Crew(enabled=True), None)
    dispatch, = replies
    assert dispatch["step"]["conversation_session"]["mode"] == "open"
    row, = await b.store.active()
    assert row["payload"]["chat_delivery"]["through"] >= 1
    await b.finish(row)
    assert (await b.http.get(f"/api/v1/crew/tasks/{capable['id']}/execution")).json()["panel"]["status"] == "delivered"

    b.host.sessions = False
    monkeypatch.setattr(execution, "host_request", start)
    await b.send("Conversa com host antigo")
    await execution.cycle(b.store, Crew(enabled=True), None)
    assert len(replies) == 2 and "conversation_session" not in replies[1]["step"]


@pytest.mark.asyncio
async def test_profile_edit_ends_the_active_session(office):
    b = office
    first = await b.claim(await b.send("Perfil original"))
    await b.finish(first)
    await b.store.update_bot(b.bots["claude"], 0, "Claude", {"instructions": "Perfil atualizado"})
    second = await b.claim(await b.send("Novo perfil"))
    assert session_at(second)["mode"] == "open" and session_at(second)["id"] != session_at(first)["id"]
    assert "Perfil atualizado" in second["payload"]["request"]
    old, = await b.store._list("""
        SELECT status, end_reason FROM crew_thread_session
        WHERE user_id = :user_id AND id = :id
    """, id=UUID(session_at(first)["id"]))
    assert old == {"status": "ended", "end_reason": "bot_profile_changed"}



@pytest.mark.asyncio
async def test_host_cleanup_waits_for_a_matching_receipt_and_retries(office):
    from sqlalchemy import text

    b = office
    row = await b.claim(await b.send("Sessão para encerrar"))
    await b.finish(row)
    receipt = session_at(row)
    reset = await b.http.post(f"{b.path}/history", json={"action": "new"})
    assert reset.status_code == 200, reset.text
    requests = []
    cfg = Crew(enabled=True)
    devices = SimpleNamespace(is_connected=lambda _: True)

    async def send(device, action, args):
        assert (device, action, args["domain"]) == ("mac", "crew.panel.close", "bancada")
        assert args["key"] == {field: receipt[field] for field in ("id", "thread_id", "agent_id")}
        requests.append(args)
        return {"closed": True, "id": receipt["id"] if len(requests) == 2 else str(uuid4())}

    async def state():
        row, = await b.store._list("""
            SELECT host_close_attempted_at, host_closed_at, status FROM crew_thread_session
            WHERE user_id = :user_id AND id = :id
        """, id=UUID(receipt["id"]))
        return row

    await chat_session.cleanup(b.store, cfg, send, devices)
    first = await state()
    assert first["host_close_attempted_at"] and first["host_closed_at"] is None and first["status"] == "ended"
    await chat_session.cleanup(b.store, cfg, send, devices)
    assert len(requests) == 1

    async with b.store.db.get_session() as session:
        await session.execute(text("""
            UPDATE crew_thread_session SET host_close_attempted_at = now() - interval '1 hour'
            WHERE user_id = :user_id AND id = :id
        """), {**b.store.user, "id": UUID(receipt["id"])})
        await session.commit()
    await chat_session.cleanup(b.store, cfg, send, devices)
    assert len(requests) == 2 and (await state())["host_closed_at"]
    await chat_session.cleanup(b.store, cfg, send, devices)
    assert len(requests) == 2


@pytest.mark.asyncio
async def test_coordinated_workspace_reapproves_a_changed_secondary_and_records_partial_integration(office, monkeypatch):
    b = office
    primary, secondary = str(uuid4()), str(uuid4())
    base, other_base = "a" * 40, "b" * 40
    checks = {"suite_sha": "d" * 64, "count": 1}
    merges = 0
    states = {}

    async def domains(_):
        return [{"slug": "bancada", "name": "Bancada", "repos": [
            {"name": "repo", "path": "/fixture/bancada"},
            {"name": "library", "path": "/fixture/library"},
        ]}]

    async def host_request(device, action, data):
        nonlocal merges
        assert device == "mac"
        if action == "crew.workspace.status":
            return {"workspace_multi_root": True, "workspace_multi_edit": True, "available": []}
        if action == "crew.workspace.register_repo":
            return {"resource_id": data["resource_id"], "available": True}
        if action == "crew.workspace.inspect_task":
            selected = data["selection"]
            return {"workspace_multi_root": True, "workspace_multi_edit": True,
                    "task_workspace": {**selected, "edit": {**selected["edit"], "sha": base},
                                       "edit_more": [{**selected["edit_more"][0], "sha": other_base}],
                                       "edit_targets": ["main", "main"], "composition_checks": checks},
                    "approval": {"base_sha": base, "profile": "f" * 64, "reviewer": "e" * 64, "target": "main"}}
        if action == "crew.status":
            return states[data["assignment_id"]]
        assert action == "crew.merge"
        assert data["heads"] == {primary: "1" * 40, secondary: "2" * 40}
        merges += 1
        if merges == 1:
            return {"integrated": {primary: "3" * 40}, "errors": {secondary: "Checkout com alterações locais"}}
        return {"integrated": {primary: "3" * 40, secondary: "4" * 40}, "errors": {}}

    monkeypatch.setattr(crew, "_domain_list", domains)
    monkeypatch.setattr(crew, "host_request", host_request)
    monkeypatch.setattr(execution, "host_request", host_request)
    monkeypatch.setattr(execution, "get_device_control_broadcaster", lambda: SimpleNamespace(is_connected=lambda _: True))
    await b.http.patch(f"{b.path}/settings", json={"default_repo": "repo"})
    path = f"{b.path}/workspace"
    catalog = (await b.http.get(path)).json()
    assert catalog["workspace_multi_edit"]
    for name, alias, resource in (("repo", "app", primary), ("library", "lib", secondary)):
        candidate = next(item for item in catalog["candidates"] if item["name"] == name)
        linked = await b.http.post(f"{path}/links", json={
            "resource_id": resource, "alias": alias, "candidate_id": candidate["id"],
        })
        assert linked.status_code == 201, linked.text

    proposed = await b.http.post(f"{b.path}/tasks", json={
        "submission_id": str(uuid4()), "agent_id": str(b.bots["claude"]),
        "request": "Edite e revise os dois repositórios", "recipe": "build_review",
    })
    assert proposed.status_code == 201, proposed.text
    item = proposed.json()
    route = f"/api/v1/crew/tasks/{item['id']}"
    body = {"revision": item["revision"], "workspace": {"edit": primary, "edit_more": [secondary]}}

    async def approve():
        preview = await b.http.post(f"{route}/preview", json=body)
        assert preview.status_code == 200, preview.text
        assert preview.json()["workspace"]["edit_more"][0]["sha"] == other_base
        approved = await b.http.post(f"{route}/approve", json={**body, "fingerprint": preview.json()["fingerprint"]})
        assert approved.status_code == 202, approved.text

    await approve()
    other_base = "c" * 40
    await execution.cycle(b.store, b.cfg, None)
    refused = (await b.http.get(f"{route}/execution")).json()["assignment"]
    assert refused["status"] == "failed" and refused["result"]["workspace_stale"]

    reopened = await b.http.post(f"{route}/review-workspace", json={"revision": body["revision"]})
    assert reopened.status_code == 200, reopened.text
    body["revision"] = reopened.json()["revision"]
    await approve()
    row, = [row for row in await b.store.active() if str(row["task_id"]) == item["id"]]
    claimed = await b.store.claim(row, b.cfg)
    scope = claimed["task_workspace"]
    assert claimed["workspace_grant"]["task_workspace"] == scope
    deliveries = [
        {"resource_id": ref["resource_id"], "alias": ref["alias"], "base_sha": ref["sha"],
         "head_sha": digit * 40, "target": "main"}
        for ref, digit in zip([scope["edit"], *scope["edit_more"]], ("1", "2"), strict=True)
    ]
    proof = {"deliveries": deliveries, "worktree": "/fixture/worktrees/app",
             "head_sha": "1" * 40, "base_sha": base, "branch": f"oficina/{item['id']}",
             "provider_session_id": "writer", "zion_session_id": "ses_20261219_writer",
             "checkpoint_at": datetime.now(timezone.utc).isoformat(), "tree_stopped": True, "git_diff_check": True}

    class Zion:
        async def chamar(self, tool, arguments):
            assert tool == "record_get"
            if arguments["id"] == proof["zion_session_id"]:
                return {"domain": "bancada", "agent": "claude_code", "agent_session_id": "writer",
                        "origin": f"crew:{item['id']}", "status": "done",
                        "checkpoints": [{"type": "semantic", "at": proof["checkpoint_at"],
                                         "done": ["editou"], "verify": ["conferiu"]}]}
            return {"domain": "bancada", "agent": "codex", "agent_session_id": "reviewer",
                    "origin": f"crew:{review_row['id']}", "status": "done",
                    "reviews_session": proof["zion_session_id"]}

    zion = Zion()
    started = next(item for item in await b.store.active() if item["id"] == row["id"])
    states[str(row["id"])] = {"status": "candidate", "result": proof, "last_seq": started["last_seq"], "events": []}
    await execution.reconcile(b.store, started, zion, b.cfg)
    review_row, = [row for row in await b.store.active() if str(row["task_id"]) == item["id"]]
    review_payload = await b.store.claim(review_row, b.cfg)
    assert review_payload["step"]["candidate"]["deliveries"] == deliveries
    review = {"verdict_json": json.dumps({"verdict": "approve", "head_sha": "1" * 40, "changes": []}),
              "tree_stopped": True, "provider_session_id": "reviewer", "zion_session_id": "ses_20261219_reviewer",
              "composition_test": {**checks, "passed": 1, "deliveries": deliveries, "references": []}}
    started = next(item for item in await b.store.active() if item["id"] == review_row["id"])
    states[str(review_row["id"])] = {"status": "reviewed", "result": review, "last_seq": started["last_seq"], "events": []}
    await execution.reconcile(b.store, started, zion, b.cfg)
    merge = {"revision": body["revision"], "head_sha": "1" * 40, "heads": {primary: "1" * 40, secondary: "2" * 40}}
    wrong = await b.http.post(f"{route}/merge", json={**merge, "heads": {primary: "1" * 40}})
    assert wrong.status_code == 409 and merges == 0
    partial = await b.http.post(f"{route}/merge", json=merge)
    assert partial.status_code == 200, partial.text
    assert partial.json()["integration"]["state"] == "partial"
    saved = (await b.http.get(f"{route}/execution")).json()["assignment"]
    assert saved["result"]["integration"]["integrated"] == {primary: "3" * 40}
    complete = await b.http.post(f"{route}/merge", json=merge)
    assert complete.status_code == 200, complete.text
    assert complete.json()["integration"]["state"] == "integrated"
    assert (await b.http.post(f"{route}/merge", json=merge)).json() == complete.json()
    assert merges == 2
