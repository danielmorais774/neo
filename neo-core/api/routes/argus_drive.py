"""Route authorized Neo users and devices to the configured Argus Drive host."""

import asyncio
from dataclasses import dataclass
from hashlib import sha256
from hmac import compare_digest
import json
import logging
import os
import re
from secrets import token_hex, token_urlsafe
from time import monotonic
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

from api.auth.principal import DEVICE_TOKEN_HEADER, KIND_USER, Principal, resolve_principal

router = APIRouter(prefix="/api/v1/argus/drive", tags=["argus-drive"])
integrations = APIRouter(prefix="/api/v1/integrations/google", tags=["integrations"])

_SOURCE = re.compile(r"drive-[a-f0-9]{32}")
_COOKIE = "__Secure-argus-drive-consent"
_MAX_REQUEST = 64 * 1024
_MAX_RESPONSE = 2 * 1024 * 1024
_CLIENT_ID = re.compile(r"[A-Za-z0-9_-]{32}")
_CLIENT_VERIFIER = re.compile(r"[A-Za-z0-9_-]{43}")
_CLIENT_TOKEN = re.compile(r"argus_drive_[A-Za-z0-9_-]{43}")
_SESSION_TTL = 900
_PENDING_CAPACITY = 128
_SESSION_CAPACITY = 512


class _PrivateOAuthCallback(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return not any(f"{path}?" in message for path in (
            "/api/v1/argus/drive/callback", "/v1/hosted/callback",
        ))


def protect_callback_logs() -> None:
    for name in ("uvicorn.access", "httpx"):
        logging.getLogger(name).addFilter(_PrivateOAuthCallback())


@dataclass
class _PendingClient:
    challenge: str
    code: str
    expires: float
    owner: UUID | None = None
    attempts: int = 0


_pending_clients: dict[str, _PendingClient] = {}
_client_sessions: dict[bytes, tuple[UUID, float]] = {}


def _prune(now: float) -> None:
    for client_id in [key for key, value in _pending_clients.items() if value.expires <= now]:
        del _pending_clients[client_id]
    for digest in [key for key, (_, expires) in _client_sessions.items() if expires <= now]:
        del _client_sessions[digest]


async def _owner(request: Request, *, browser: bool = False) -> Principal:
    if request.url.query or not (request.headers.get("authorization") or request.headers.get(DEVICE_TOKEN_HEADER)):
        raise HTTPException(401, "Entre no Neo ou use um aparelho pareado.")
    scheme, _, credential = request.headers.get("authorization", "").partition(" ")
    if not browser and scheme.lower() == "bearer" and _CLIENT_TOKEN.fullmatch(credential):
        registered = _client_sessions.get(sha256(credential.encode("ascii")).digest())
        if registered is None or registered[1] <= monotonic():
            raise HTTPException(401, "Entre novamente no Argus.")
        return Principal(kind=KIND_USER, user_id=registered[0])
    principal = await resolve_principal(request)
    if principal.user_id is None or browser and principal.kind != KIND_USER:
        raise HTTPException(403, "Esta ação requer uma conta Neo autenticada.")
    return principal


def _host_settings() -> tuple[str, str]:
    origin = os.environ.get("NEO_ARGUS_ORIGIN", "")
    bearer = os.environ.get("NEO_ARGUS_TOKEN", "")
    if origin or bearer:
        return origin, bearer
    return os.environ.get("NEO_ARGUS_DRIVE_ORIGIN", ""), os.environ.get("NEO_ARGUS_DRIVE_TOKEN", "")


def _configured_host() -> tuple[str, str]:
    origin, bearer = _host_settings()
    origin = origin.rstrip("/")
    try:
        parsed = urlsplit(origin)
        trusted_scheme = parsed.scheme == "https" or (
            parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "::1"}
        )
        if (not trusted_scheme or not parsed.hostname or parsed.username is not None or parsed.path
                or parsed.query or parsed.fragment or not re.fullmatch(r"[A-Za-z0-9._~+/-]{32,512}={0,2}", bearer)):
            raise ValueError("Invalid Argus host configuration")
    except ValueError:
        raise HTTPException(503, "O serviço de conexões OAuth do Google está indisponível.") from None
    return origin, bearer


async def _body(request: Request, limit: int) -> bytes:
    body = bytearray()
    async with asyncio.timeout(5):
        async for chunk in request.stream():
            if len(body) + len(chunk) > limit:
                raise HTTPException(413, "A solicitação excede o limite.")
            body.extend(chunk)
    return bytes(body)


async def _disconnected(request: Request) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def _client_document(request: Request, expected: set[str]) -> dict:
    if (request.url.query or request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json"
            or request.headers.get("content-encoding", "identity").lower() != "identity"):
        raise HTTPException(415, "Envie JSON sem compressão.")
    try:
        content = json.loads(await _body(request, 1024))
    except (ValueError, RecursionError, TimeoutError, ClientDisconnect):
        raise HTTPException(422, "Solicitação de entrada no Argus inválida.") from None
    if not isinstance(content, dict) or content.keys() != expected or any(
        not isinstance(value, str) for value in content.values()
    ):
        raise HTTPException(422, "Solicitação de entrada no Argus inválida.")
    return content


@router.post("/client/start")
async def start_client(request: Request) -> Response:
    _configured_host()
    content = await _client_document(request, {"challenge"})
    if not re.fullmatch(r"[0-9a-f]{64}", content["challenge"]):
        raise HTTPException(422, "Solicitação de entrada no Argus inválida.")
    now = monotonic()
    _prune(now)
    if len(_pending_clients) >= _PENDING_CAPACITY:
        raise HTTPException(429, "Aguarde antes de iniciar outra sessão do Argus.")
    client_id = token_urlsafe(24)
    code = token_hex(4).upper()
    _pending_clients[client_id] = _PendingClient(content["challenge"], code, now + 300)
    return JSONResponse({"client_id": client_id, "verification_code": code}, headers={"Cache-Control": "no-store"})


@router.post("/client/approve")
async def approve_client(request: Request) -> Response:
    principal = await _owner(request, browser=True)
    content = await _client_document(request, {"client_id", "verification_code"})
    now = monotonic()
    _prune(now)
    client_id = content["client_id"]
    pending = _pending_clients.get(client_id) if _CLIENT_ID.fullmatch(client_id) else None
    code = content["verification_code"].strip().upper()
    if pending is None or pending.owner is not None:
        raise HTTPException(409, "Abra uma nova sessão de entrada pelo Argus.")
    if not re.fullmatch(r"[0-9A-F]{8}", code) or not compare_digest(pending.code, code):
        pending.attempts += 1
        if pending.attempts >= 5:
            del _pending_clients[client_id]
        raise HTTPException(403, "O código não corresponde ao que o Argus mostrou.")
    pending.owner = principal.user_id
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post("/client/exchange")
async def exchange_client(request: Request) -> Response:
    content = await _client_document(request, {"client_id", "verifier"})
    now = monotonic()
    _prune(now)
    client_id, verifier = content["client_id"], content["verifier"]
    pending = _pending_clients.get(client_id) if _CLIENT_ID.fullmatch(client_id) else None
    if (pending is None or not _CLIENT_VERIFIER.fullmatch(verifier)
            or not compare_digest(pending.challenge, sha256(verifier.encode("ascii")).hexdigest())):
        raise HTTPException(403, "A sessão de entrada no Argus é inválida ou expirou.")
    if pending.owner is None:
        return Response(status_code=202, headers={"Cache-Control": "no-store", "Retry-After": "2"})
    if len(_client_sessions) >= _SESSION_CAPACITY:
        raise HTTPException(429, "Limite de sessões do Argus atingido.")
    del _pending_clients[client_id]
    token = "argus_drive_" + token_urlsafe(32)
    _client_sessions[sha256(token.encode("ascii")).digest()] = (pending.owner, now + _SESSION_TTL)
    return JSONResponse({"access_token": token, "expires_in": _SESSION_TTL}, headers={"Cache-Control": "no-store"})


@router.delete("/client/session")
async def logout_client(request: Request) -> Response:
    scheme, _, credential = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not _CLIENT_TOKEN.fullmatch(credential):
        raise HTTPException(401, "Entre novamente no Argus.")
    _client_sessions.pop(sha256(credential.encode("ascii")).digest(), None)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


async def _forward(
    request: Request, path: str, *, owner: Principal | None, has_body: bool = False, callback: bool = False,
) -> Response:
    origin, token = _configured_host()
    headers = {"Accept-Encoding": "identity"}
    if owner is not None:
        headers.update({"Authorization": f"Bearer {token}", "X-Argus-Principal": str(owner.user_id)})
    query = ""
    if callback:
        if len(request.url.query) > 8192:
            raise HTTPException(422, "O retorno de autorização é inválido.")
        query = "?" + request.url.query
        browser = request.cookies.get(_COOKIE, "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", browser):
            raise HTTPException(403, "Inicie a autorização no painel deste navegador.")
        headers["Cookie"] = f"{_COOKIE}={browser}"
    payload = None
    if has_body:
        if (request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json"
                or request.headers.get("content-encoding", "identity").lower() != "identity"):
            raise HTTPException(415, "Envie JSON sem compressão.")
        try:
            payload = await _body(request, 1024 if path.endswith("/authorize") else _MAX_REQUEST)
        except TimeoutError:
            raise HTTPException(408, "A solicitação não chegou a tempo.") from None
        except ClientDisconnect:
            raise HTTPException(400, "A solicitação foi cancelada.") from None
        headers["Content-Type"] = "application/json"

    async def upstream() -> Response:
        try:
            async with asyncio.timeout(12), httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
                async with client.stream(request.method, origin + path + query, headers=headers, content=payload,
                                         timeout=11) as response:
                    if response.headers.get("content-encoding", "identity").lower() != "identity":
                        raise HTTPException(502, "Resposta inesperada do serviço de conexões.")
                    content = bytearray()
                    async for chunk in response.aiter_raw():
                        if len(content) + len(chunk) > _MAX_RESPONSE:
                            raise HTTPException(502, "A resposta do serviço de conexões excedeu o limite.")
                        content.extend(chunk)
                    safe = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
                    if response.status_code == 303 and callback:
                        safe["Location"] = response.headers["location"]
                    elif response.status_code != 204:
                        if response.headers.get("content-type", "").split(";", 1)[0] != "application/json":
                            raise HTTPException(502, "Resposta inesperada do serviço de conexões.")
                        safe["Content-Type"] = "application/json"
                    cookie = response.headers.get("set-cookie", "")
                    if (callback or path.endswith("/authorize")) and cookie.startswith(_COOKIE + "="):
                        safe["Set-Cookie"] = cookie
                    return Response(bytes(content), response.status_code, headers=safe)
        except (httpx.HTTPError, TimeoutError, KeyError):
            return Response(
                '{"schema_version":"v1alpha1","error":{"code":"source_unavailable",'
                '"message":"The hosted Drive service is unavailable.","retryable":false}}',
                status_code=503, media_type="application/json", headers={"Cache-Control": "no-store"},
            )

    result = asyncio.create_task(upstream())
    disconnected = asyncio.create_task(_disconnected(request))
    try:
        done, _ = await asyncio.wait((result, disconnected), return_when=asyncio.FIRST_COMPLETED)
        if disconnected in done:
            return Response(status_code=400)
        return result.result()
    finally:
        for task in (result, disconnected):
            if not task.done():
                task.cancel()
        await asyncio.gather(result, disconnected, return_exceptions=True)


@router.get("/sources")
async def sources(request: Request) -> Response:
    return await _forward(request, "/v1/hosted/sources", owner=await _owner(request))


@router.get("/browser")
async def browser(request: Request) -> Response:
    return await _forward(request, "/v1/hosted/browser", owner=await _owner(request))


@integrations.get("/accounts")
async def list_accounts(request: Request) -> Response:
    owner = await _owner(request, browser=True)
    if not any(_host_settings()):
        return JSONResponse({"error": {"code": "integration_not_configured"}}, status_code=503,
                            headers={"Cache-Control": "no-store"})
    return await _forward(request, "/v1/hosted/accounts", owner=owner)


@integrations.post("/authorize")
@router.post("/authorize")
async def authorize(request: Request) -> Response:
    return await _forward(request, "/v1/hosted/authorize", owner=await _owner(request, browser=True), has_body=True)


@router.get("/callback")
async def callback(request: Request) -> Response:
    return await _forward(request, "/v1/hosted/callback", owner=None, callback=True)


@router.delete("/sources/{source}")
async def disconnect(source: str, request: Request) -> Response:
    principal = await _owner(request, browser=True)
    if not _SOURCE.fullmatch(source):
        raise HTTPException(422, "Identificador de conexão inválido.")
    return await _forward(request, f"/v1/hosted/sources/{source}", owner=principal)


@integrations.delete("/accounts/{source}")
async def disconnect_google(source: str, request: Request) -> Response:
    principal = await _owner(request, browser=True)
    if not re.fullmatch(r"(?:drive|gmail)-[a-f0-9]{32}", source):
        raise HTTPException(422, "Identificador de conexão inválido.")
    return await _forward(request, f"/v1/hosted/sources/{source}", owner=principal)


@router.post("/search")
async def search(request: Request) -> Response:
    return await _forward(request, "/v1/search", owner=await _owner(request), has_body=True)


@router.post("/open")
async def open_selected(request: Request) -> Response:
    return await _forward(request, "/v1/open", owner=await _owner(request), has_body=True)
