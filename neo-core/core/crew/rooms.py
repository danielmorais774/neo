"""Leitura estruturada do Zion para as salas da Oficina."""
import asyncio
from datetime import datetime, timezone
from typing import Any

from core.zion.cliente import ClienteZion, ZionIndisponivel


def _records(data: Any, key: str) -> list[dict]:
    if not isinstance(data, dict) or not isinstance(data.get(key), list):
        raise ZionIndisponivel("Resposta inesperada do Zion.")
    return [row for row in data[key] if isinstance(row, dict)]


async def domains(client: ClienteZion, skip: list[str]) -> list[dict]:
    result = await client.chamar("domain_list", {})
    return [
        {
            "slug": row["slug"], "name": row["name"],
            "repos": [
                {key: repo.get(key) for key in ("name", "path", "remote")}
                for repo in row["repos"]
                if isinstance(repo, dict) and isinstance(repo.get("path"), str)
            ],
        }
        for row in _records(result, "domains")
        if row.get("status") == "active" and isinstance(row.get("slug"), str)
        and row["slug"] not in skip and isinstance(row.get("name"), str)
        and isinstance(row.get("repos"), list)
    ]


async def panel(client: ClienteZion, domain: str, limit: int) -> dict:
    filters = {
        "plan": ["active"],
        "failure": ["open", "triaged", "in_progress", "regressed"],
        "session": ["paused", "handed_off"],
    }
    results = await asyncio.gather(*(
        client.chamar("memory_search", {
            "domain": domain, "kinds": [kind], "status": statuses,
            "sort": "recent", "limit": limit,
        })
        for kind, statuses in filters.items()
    ))
    sections = {
        kind: [
            {key: row.get(key) for key in ("id", "title", "status")}
            for row in _records(result, "results")
            if row.get("domain") == domain and row.get("kind") == kind
        ]
        for kind, result in zip(filters, results, strict=True)
    }
    plans = await asyncio.gather(*(
        client.chamar("record_get", {"id": row["id"]})
        for row in sections["plan"] if isinstance(row["id"], str)
    ), return_exceptions=True)
    progress = {
        plan["id"]: plan["progress"]
        for plan in plans
        if isinstance(plan, dict) and plan.get("domain") == domain
        and isinstance(plan.get("id"), str) and isinstance(plan.get("progress"), dict)
    }
    for row in sections["plan"]:
        current = progress.get(row["id"], {})
        row["progress"] = current.get("summary")
        row["current_phase"] = current.get("current_phase")
    return sections


async def phase_record(client: ClienteZion, domain: str, plan_id: str, phase_key: str) -> dict:
    plan = await client.chamar("record_get", {"id": plan_id, "full": True})
    if not isinstance(plan, dict) or plan.get("domain") != domain or plan.get("kind") != "plan":
        raise ValueError("O plano não pertence à sala.")
    phases = plan.get("phases")
    matches = [item for item in phases if isinstance(item, dict) and
               str(item.get("key", "")).casefold() == phase_key.casefold()] if isinstance(phases, list) else []
    if len(matches) != 1:
        raise ValueError("A fase do plano não foi encontrada.")
    return matches[0]


def check_lease(task: dict, owner: str | None = None) -> None:
    lease = task.get("lease")
    if not lease:
        return
    try:
        holder = lease["session"]
        until = datetime.fromisoformat(lease["until"])
        if holder != owner and until > datetime.now(timezone.utc):
            raise ValueError(f"Tarefa com lease de {holder} até {until.isoformat()}.")
    except (KeyError, TypeError) as exc:
        raise ZionIndisponivel("Lease inválido no Zion.") from exc


async def phase(client: ClienteZion, domain: str, plan_id: str, phase_key: str) -> dict:
    """Resolve uma fase do plano da sala e a tarefa que pode protegê-la."""
    selected = await phase_record(client, domain, plan_id, phase_key)
    if selected.get("status") not in ("pending", "in_progress"):
        raise ValueError("A fase não está disponível para execução.")
    candidates = []
    offset = 0
    while True:
        tasks = await client.chamar("memory_search", {
            "domain": domain, "kinds": ["task"], "status": ["open", "in_progress", "blocked"],
            "limit": 50, "offset": offset, "sort": "recent",
        })
        page = _records(tasks, "results")
        for item in page:
            if item.get("domain") != domain or not isinstance(item.get("id"), str):
                continue
            detail = await client.chamar("record_get", {"id": item["id"]})
            if (isinstance(detail, dict) and detail.get("domain") == domain
                    and detail.get("plan") == plan_id
                    and str(detail.get("phase", "")).casefold() == phase_key.casefold()):
                candidates.append(detail)
        omitted = tasks.get("omitted", {}).get("results", {}) if isinstance(tasks.get("omitted"), dict) else {}
        next_offset = tasks.get("next_offset")
        if isinstance(next_offset, int) and next_offset > offset:
            offset = next_offset
            continue
        if not page and omitted:
            raise ZionIndisponivel("Paginação inválida do Zion.")
        if len(page) < 50 and not omitted:
            break
        offset += len(page)
    if len(candidates) > 1:
        raise ValueError("Há mais de uma tarefa aberta para esta fase no Zion.")
    return {"plan": plan_id, "phase": selected["key"], "title": selected.get("title", ""),
            "status": selected["status"], "task": candidates[0] if candidates else None}


async def resumable(client: ClienteZion, domain: str, session_id: str, *, require_host: bool = False) -> dict:
    """Confere o domínio e o provider da sessão antes de propor uma retomada."""
    record = await client.chamar("record_get", {"id": session_id, "checkpoints": 1})
    if not isinstance(record, dict) or record.get("domain") != domain or record.get("kind") != "session":
        raise ValueError("A sessão não pertence à sala.")
    host_session = str(record.get("origin", "")).startswith("crew:")
    if require_host and not host_session:
        raise ValueError("A retomada pelo painel exige uma sessão iniciada pela Oficina.")
    if (record.get("status") not in ("paused", "handed_off")
            and not (record.get("status") == "done" and host_session)):
        raise ValueError("A sessão ainda não está disponível para retomada.")
    provider = {"claude_code": "claude", "codex": "codex"}.get(record.get("agent"))
    if not provider or not isinstance(record.get("agent_session_id"), str) or not record["agent_session_id"]:
        raise ValueError("A sessão não tem um provider ACP que possa ser retomado.")
    return {"id": session_id, "provider": provider, "task": record.get("task"),
            "plan": record.get("plan"), "phase": record.get("phase")}
