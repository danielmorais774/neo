"""Endpoint MCP Streamable HTTP, sem sessão adicional ao token da atribuição."""

import asyncio
import hashlib
import json
import re
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from sqlalchemy.exc import ProgrammingError

from core.crew.delegation import AssignmentExpired, Delegation
from core.crew.execution import ExecutionStore, configured_owner
from core.crew import live_folder

_PROTOCOLS = {"2025-03-26", "2025-06-18", "2025-11-25"}
_BEARER = re.compile(r"Bearer ([A-Za-z0-9_-]{43})", re.IGNORECASE)
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Assign(Arguments):
    agent: Literal["@codex"]
    question: ShortText
    request_id: UUID = Field(description="UUID novo por consulta. Repita o UUID para recuperar a mesma consulta.")


class Reply(Arguments):
    answer: ShortText


class Result(Arguments):
    task_id: UUID
    wait_s: int = Field(default=0, ge=0, le=20)


class History(Arguments):
    limit: int = Field(default=20, ge=1, le=50)


class FolderList(Arguments):
    resource: UUID
    dir: str = Field(default="", max_length=1024)
    page: int = Field(default=1, ge=1, le=10_000)


class FolderRead(Arguments):
    resource: UUID
    path: str = Field(min_length=1, max_length=1024)


_TOOLS = {
    "crew_assign": (Assign, "Pede uma consulta somente leitura ao Codex no commit base aprovado."),
    "crew_reply": (Reply, "Registra a resposta da consulta atribuída a você."),
    "crew_result": (Result, "Consulta o resultado. Se terminal for false, pode esperar até 20 segundos por chamada."),
    "crew_history": (History, "Lista as consultas da atribuição e suas respostas confirmadas."),
}

_FOLDER_TOOLS = {
    "crew_folder_list": (FolderList, "Lista os arquivos disponíveis numa pasta ao vivo selecionada."),
    "crew_folder_read": (FolderRead, "Lê a versão atual de um caminho relativo na pasta selecionada."),
}


def unauthorized():
    return Response(status_code=401, headers={"WWW-Authenticate": 'Bearer realm="neo-crew"'})


async def serve(request: Request, db, cfg) -> Response:
    if not cfg.enabled:
        return Response(status_code=404)
    if request.headers.get("origin"):
        return Response(status_code=403)
    match = _BEARER.fullmatch(request.headers.get("authorization", ""))
    if match is None:
        return unauthorized() if cfg.delegation_enabled else Response(status_code=404)
    if db is None:
        return Response(status_code=503)
    if request.method not in ("POST", "DELETE"):
        return Response(status_code=405, headers={"Allow": "POST, DELETE"})

    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 32_768:
            return Response(status_code=413)
        raw.extend(chunk)

    rpc_id = None
    try:
        owner = await configured_owner(db, cfg)
        if owner is None:
            return unauthorized()
        token_hash = hashlib.sha256(match[1].encode()).hexdigest()
        client = Delegation(ExecutionStore(db, owner), cfg, token_hash)
        async with client.store.db.get_session() as session:
            caller = await client.caller(session)
            folder_scope = bool(live_folder.scopes(caller))
        if not folder_scope and not cfg.delegation_enabled:
            return Response(status_code=404)
        available = _FOLDER_TOOLS if folder_scope else _TOOLS
        if request.method == "DELETE":
            await client.close()
            return Response(status_code=204)
        try:
            rpc = json.loads(raw)
        except (ValueError, RecursionError):
            await client.handle(None, None)
            return rpc_error(None, -32700, "JSON inválido")

        if (not isinstance(rpc, dict) or rpc.get("jsonrpc") != "2.0"
                or not isinstance(rpc.get("method"), str)
                or ("id" in rpc and type(rpc["id"]) not in (int, str))):
            await client.handle(None, None)
            return rpc_error(None, -32600, "Mensagem MCP inválida")
        rpc_id = rpc.get("id")
        method = rpc["method"]
        params = rpc.get("params", {})
        if method != "tools/call" or rpc_id is None or not isinstance(params, dict):
            await client.handle(None, None)
        if rpc_id is None:
            return Response(status_code=202)
        if not isinstance(params, dict):
            return rpc_error(rpc_id, -32602, "Parâmetros MCP inválidos")

        if method == "initialize":
            version = params.get("protocolVersion")
            result = {"protocolVersion": version if isinstance(version, str) and version in _PROTOCOLS
                      else "2025-11-25", "capabilities": {"tools": {}},
                      "serverInfo": {"name": "neo-crew", "version": "1"}}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": [
                {"name": name, "description": description, "inputSchema": model.model_json_schema(),
                 "annotations": {"readOnlyHint": folder_scope or name in ("crew_result", "crew_history")}}
                for name, (model, description) in available.items()
            ]}
        elif method == "tools/call":
            name = params.get("name")
            if not isinstance(name, str) or name not in available:
                await client.handle(None, None)
                return rpc_error(rpc_id, -32602, "Ferramenta MCP desconhecida")
            try:
                args = available[name][0].model_validate(params.get("arguments", {}))
            except ValidationError:
                await client.handle(None, None)
                return rpc_error(rpc_id, -32602, "Argumentos inválidos para a ferramenta")
            result = await call_folder(client, args) if folder_scope else await call(client, name, args)
        else:
            return rpc_error(rpc_id, -32601, "Método MCP desconhecido")
    except AssignmentExpired:
        return unauthorized()
    except ProgrammingError as exc:
        if getattr(exc.orig, "sqlstate", None) not in {"42P01", "42703"}:
            raise
        return Response(status_code=503)
    return JSONResponse({"jsonrpc": "2.0", "id": rpc_id, "result": result})


async def call(client, name, args):
    until = monotonic() + getattr(args, "wait_s", 0)
    try:
        while True:
            data = await client.handle(name, args)
            remaining = until - monotonic()
            if remaining <= 0 or data.get("terminal"):
                break
            await asyncio.sleep(min(remaining, client.cfg.poll_interval_s))
    except ValueError as exc:
        return {"isError": True, "content": [{"type": "text", "text": str(exc)}]}

    value = jsonable_encoder(data)
    return {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}],
            "structuredContent": value}


async def call_folder(client, args):
    try:
        if isinstance(args, FolderList):
            data = await live_folder.call(client, "list", args.resource, args.dir, args.page)
        else:
            data = await live_folder.call(client, "read", args.resource, args.path)
    except ValueError as exc:
        return {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
    value = jsonable_encoder(data)
    return {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}],
            "structuredContent": value}


def rpc_error(rpc_id, code, message):
    return JSONResponse({"jsonrpc": "2.0", "id": rpc_id, "error": {"code": code, "message": message}})
