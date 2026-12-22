"""SkillsMP discovery and per-bot snapshots of public Agent Skills."""

import asyncio
import hashlib
import json
import os
import re
from time import monotonic
from urllib.parse import quote, unquote, urlsplit

import httpx
import yaml
from sqlalchemy import text

from core.crew.chat import chat_agent
from core.crew.store import TaskConflict

SEARCH_URL = "https://skillsmp.com/api/v1/skills/search"
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SLUG = re.compile(r"[a-zA-Z0-9_.-]+")
PROVIDERS = {"claude", "codex"}
LEGACY_HOST_SKILL_BYTES = 32 * 1024
_popular_lock = asyncio.Lock()
_popular_snapshot: tuple[float, list[dict]] | None = None


class SourceError(ValueError):
    pass


class CatalogUnavailable(RuntimeError):
    pass


def source_urls(url: str) -> tuple[str, str]:
    try:
        parsed = urlsplit(url)
    except ValueError as exc:
        raise SourceError("O endereço da skill no GitHub é inválido.") from exc
    parts = unquote(parsed.path).strip("/").split("/")
    if (
        parsed.scheme != "https" or parsed.netloc.lower() != "github.com" or parsed.query or parsed.fragment
        or len(parts) < 4 or parts[2] not in ("tree", "blob")
        or not all(SLUG.fullmatch(part) for part in parts[:2])
        or any(part in ("", ".", "..") or "\\" in part or any(ord(char) < 32 for char in part) for part in parts)
        or (parts[2] == "blob" and (len(parts) < 5 or parts[-1] != "SKILL.md"))
    ):
        raise SourceError("Escolha uma skill com SKILL.md em um repositório público do GitHub.")
    owner, repo, kind, *path = parts
    repo_path = f"{owner.lower()}/{repo.lower()}"
    if kind == "tree":
        path.append("SKILL.md")
    file_path = "/".join(quote(part, safe="") for part in path)
    return f"https://github.com/{repo_path}/blob/{file_path}", f"https://raw.githubusercontent.com/{repo_path}/{file_path}"


async def _get(url, *, timeout, limit, params=None, headers=None) -> bytes:
    try:
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(follow_redirects=False) as client:
                async with client.stream("GET", url, params=params, headers=headers) as response:
                    response.raise_for_status()
                    body = bytearray()
                    async for chunk in response.aiter_bytes(chunk_size=8192):
                        if len(body) + len(chunk) > limit:
                            raise SourceError(f"O SKILL.md excede o limite de {limit // 1024} KiB da Oficina.")
                        body.extend(chunk)
                    return bytes(body)
    except httpx.HTTPStatusError as exc:
        if url == SEARCH_URL and exc.response.status_code == 429:
            raise CatalogUnavailable("O limite de buscas da SkillsMP foi atingido. Tente novamente mais tarde.") from exc
        if url != SEARCH_URL and exc.response.status_code == 404:
            raise SourceError("O SKILL.md não foi encontrado na origem indicada.") from exc
        raise CatalogUnavailable("A origem da skill está indisponível. Tente novamente.") from exc
    except (httpx.RequestError, TimeoutError) as exc:
        raise CatalogUnavailable("A origem da skill não respondeu a tempo. Tente novamente.") from exc


def _repository(source: str) -> str:
    return "/".join(urlsplit(source).path.split("/")[1:3])


def _positive_int(value) -> int | None:
    return value if type(value) is int and 0 <= value <= 2**53 - 1 else None


async def search(query: str, page: int, cfg, *, popular: bool = False) -> dict:
    if not any(char.isalnum() for char in query):
        raise SourceError("Digite um termo de busca com pelo menos uma letra ou um número.")
    key = os.environ.get("SKILLSMP_API_KEY", "").strip()
    params = {"q": query.strip(), "page": page, "limit": cfg.bot_skill_catalog_page_size,
              "sortBy": "stars" if popular else "relevance"}
    if popular:
        params["language"] = "en"
    try:
        raw = await _get(
            SEARCH_URL, timeout=cfg.bot_skill_timeout_s, limit=256 * 1024,
            params=params,
            headers={"Authorization": f"Bearer {key}"} if key else None,
        )
        data = json.loads(raw)["data"]
        pagination = data["pagination"]
        if not isinstance(data["skills"], list) or type(pagination["page"]) is not int:
            raise TypeError("Invalid catalog response")
    except (KeyError, TypeError, ValueError) as exc:
        raise CatalogUnavailable("A SkillsMP retornou um catálogo indisponível. Tente novamente.") from exc
    entries = {}
    for item in data["skills"]:
        try:
            source, _ = source_urls(item["githubUrl"])
            name = item["name"].strip()[:120]
            description = item["description"].strip()[:500]
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        if name:
            language = item.get("contentLanguage")
            entries[source] = {
                "source_url": source, "name": name, "description": description,
                "repository": _repository(source), "stars": _positive_int(item.get("stars")),
                "updated_at": _positive_int(item.get("updatedAt")),
                "language": language if isinstance(language, str) and re.fullmatch(r"[a-z]{2,3}", language) else None,
            }
    return {"skills": list(entries.values()), "page": pagination["page"], "has_next": pagination.get("hasNext") is True}


async def popular_skills(cfg) -> list[dict]:
    global _popular_snapshot
    async with _popular_lock:
        if _popular_snapshot and monotonic() < _popular_snapshot[0]:
            return _popular_snapshot[1]
        pages = await asyncio.gather(
            *(search(term, 1, cfg, popular=True) for term in cfg.bot_skill_home_queries),
            return_exceptions=True,
        )
        candidates = [skill for page in pages if isinstance(page, dict) for skill in page["skills"]]
        if not candidates and all(isinstance(page, CatalogUnavailable) for page in pages):
            if _popular_snapshot:
                _popular_snapshot = monotonic() + cfg.bot_skill_home_cache_s, _popular_snapshot[1]
                return _popular_snapshot[1]
            raise CatalogUnavailable(str(pages[0]))
        by_repo = {}
        for skill in sorted(candidates, key=lambda item: item["stars"] or 0, reverse=True):
            by_repo.setdefault(skill["repository"], skill)
        popular = list(by_repo.values())[:cfg.bot_skill_catalog_page_size]
        _popular_snapshot = monotonic() + cfg.bot_skill_home_cache_s, popular
        return popular


async def most_installed(store, limit: int) -> list[dict]:
    async with store.db.get_session() as session:
        rows = await session.execute(text("""
            SELECT min(s.name) AS name, min(s.description) AS description, s.source_url, count(*) AS bot_count
            FROM crew_bot_skill s
            JOIN crew_agent a ON (a.user_id, a.id) = (s.user_id, s.bot_id)
            WHERE s.user_id = :user_id AND a.enabled
              AND COALESCE(a.spec->>'chat_provider', a.provider) IN ('claude', 'codex')
            GROUP BY s.source_url
            ORDER BY count(*) DESC, min(s.name), s.source_url
            LIMIT :limit
        """), {**store.user, "limit": limit})
        return [{**row, "repository": _repository(row["source_url"])} for row in rows.mappings()]


def parse_document(raw: bytes) -> dict:
    try:
        lines = raw.decode("utf-8-sig").splitlines()
        end = next(index for index, line in enumerate(lines[1:], 1) if line in ("---", "..."))
        if lines[0] != "---" or end > 100:
            raise ValueError("Invalid frontmatter")
        metadata = yaml.load("\n".join(lines[1:end]), Loader=yaml.BaseLoader)
        name, description = metadata["name"], metadata["description"]
        if not isinstance(name, str) or not NAME.fullmatch(name) or len(name) > 64 or name == "zion":
            raise ValueError("Invalid skill name")
        description = " ".join(description.split())[:1024]
        body = "\n".join(lines[end + 1:]).strip()
        if not description or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in description):
            raise ValueError("Invalid skill description")
        if not body or "\x00" in body:
            raise ValueError("Empty skill or invalid content")
        return {"name": name, "description": description, "body": body}
    except (AttributeError, KeyError, RecursionError, StopIteration, TypeError, ValueError, yaml.YAMLError) as exc:
        raise SourceError("O SKILL.md precisa ter nome, descrição e instruções válidos.") from exc


_SUMMARY = "id, name, description, source_url"


async def _list(session, params):
    rows = await session.execute(text(f"""
        SELECT {_SUMMARY} FROM crew_bot_skill WHERE user_id = :user_id AND bot_id = :bot
        ORDER BY name
    """), params)
    return [dict(row) for row in rows.mappings()]


async def installed(store, bot) -> list[dict]:
    async with store.db.get_session() as session:
        return await _list(session, {**store.user, "bot": bot})


async def documents(session, user, bot) -> list[dict]:
    rows = await session.execute(text("""
        SELECT name, description, body FROM crew_bot_skill WHERE user_id = :user_id AND bot_id = :bot
        ORDER BY name
    """), {**user, "bot": bot})
    return [dict(row) for row in rows.mappings()]


async def _lock_bot(session, params):
    agent = (await session.execute(text("""
        SELECT name, handle, provider, spec FROM crew_agent
        WHERE user_id = :user_id AND id = :bot AND enabled FOR UPDATE
    """), params)).mappings().one_or_none()
    if agent is None or chat_agent(agent)["provider"] not in PROVIDERS:
        raise TaskConflict("O perfil de leitura deste bot mudou. Atualize a Oficina.")


async def install(store, bot, url, cfg) -> list[dict]:
    source, raw_url = source_urls(url)
    current = await installed(store, bot)
    if any(skill["source_url"] == source for skill in current):
        return current
    raw = await _get(raw_url, timeout=cfg.bot_skill_timeout_s, limit=cfg.bot_skill_max_bytes)
    document = parse_document(raw)
    params = {**store.user, "bot": bot, "source": source,
              "id": hashlib.sha256(source.encode()).hexdigest(), **document}
    async with store.db.get_session() as session:
        await _lock_bot(session, params)
        current = await _list(session, params)
        if any(skill["id"] == params["id"] for skill in current):
            return current
        if any(skill["name"] == document["name"] for skill in current):
            raise TaskConflict("Este bot já tem uma skill com esse nome. Remova-a para instalar outra.")
        if len(current) >= cfg.bot_skill_limit:
            raise TaskConflict(f"Este bot tem o limite de {cfg.bot_skill_limit} skills do catálogo.")
        await session.execute(text("""
            INSERT INTO crew_bot_skill (user_id, bot_id, id, name, description, body, source_url)
            VALUES (:user_id, :bot, :id, :name, :description, :body, :source)
        """), params)
        result = await _list(session, params)
        await session.commit()
        return result


async def remove(store, bot, skill_id) -> list[dict]:
    params = {**store.user, "bot": bot, "id": skill_id}
    async with store.db.get_session() as session:
        await _lock_bot(session, params)
        await session.execute(text("""
            DELETE FROM crew_bot_skill WHERE user_id = :user_id AND bot_id = :bot AND id = :id
        """), params)
        result = await _list(session, params)
        await session.commit()
        return result
