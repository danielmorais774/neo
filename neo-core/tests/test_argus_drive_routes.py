from hashlib import sha256
import json
from secrets import token_urlsafe
from uuid import UUID

from fastapi import FastAPI, Response
from fastapi.testclient import TestClient

from api.auth.principal import ANONIMO, KIND_DEVICE, KIND_USER, Principal
from api.routes import argus_drive


def test_catalog_distinguishes_unconfigured_service_from_empty_accounts(monkeypatch):
    for name in ("NEO_ARGUS_ORIGIN", "NEO_ARGUS_TOKEN", "NEO_ARGUS_DRIVE_ORIGIN", "NEO_ARGUS_DRIVE_TOKEN"):
        monkeypatch.delenv(name, raising=False)

    async def principal(request):
        return Principal(kind=KIND_USER, user_id=UUID(int=1))

    monkeypatch.setattr(argus_drive, "resolve_principal", principal)
    app = FastAPI()
    app.include_router(argus_drive.integrations)
    client = TestClient(app)
    url = "/api/v1/integrations/google/accounts"
    assert client.get(url).status_code == 401
    headers = {"Authorization": "Bearer fixture"}
    response = client.get(url, headers=headers)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "integration_not_configured"
    monkeypatch.setenv("NEO_ARGUS_DRIVE_ORIGIN", "https://example.invalid")
    response = client.get(url, headers=headers)
    assert response.status_code == 503
    assert response.json()["detail"] == "O serviço de conexões OAuth do Google está indisponível."

    monkeypatch.setenv("NEO_ARGUS_DRIVE_TOKEN", token_urlsafe(32))
    monkeypatch.setenv("NEO_ARGUS_ORIGIN", "https://new.example.invalid")
    response = client.get(url, headers=headers)
    assert response.status_code == 503
    assert response.json()["detail"] == "O serviço de conexões OAuth do Google está indisponível."


def test_client_browser_approval_uses_verified_owner_and_limits_token_to_drive(monkeypatch):
    owner = UUID("ac705121-689f-4cbb-a67d-32efc064150f")
    forwarded = []
    monkeypatch.setattr(argus_drive, "_pending_clients", {})
    monkeypatch.setattr(argus_drive, "_client_sessions", {})
    monkeypatch.setenv("NEO_ARGUS_ORIGIN", "http://127.0.0.1:8011")
    monkeypatch.setenv("NEO_ARGUS_TOKEN", token_urlsafe(32))

    async def principal(request):
        if request.headers.get("authorization") == "Bearer neo-user-fixture":
            return Principal(kind=KIND_USER, user_id=owner)
        if request.headers.get("x-device-token") == "paired-device-fixture":
            return Principal(kind=KIND_DEVICE, user_id=owner, device_id="fixture")
        return ANONIMO

    async def forward(request, path, *, owner, has_body=False, callback=False):
        forwarded.append((path, owner.user_id))
        return Response(json.dumps({"sources": []}), media_type="application/json")

    monkeypatch.setattr(argus_drive, "resolve_principal", principal)
    monkeypatch.setattr(argus_drive, "_forward", forward)
    app = FastAPI()
    app.include_router(argus_drive.router)
    app.include_router(argus_drive.integrations)
    client = TestClient(app)
    api = "/api/v1/argus/drive"
    verifier = token_urlsafe(32)
    pending = client.post(api + "/client/start", json={"challenge": sha256(verifier.encode()).hexdigest()}).json()
    exchange = {"client_id": pending["client_id"], "verifier": verifier}
    assert client.post(api + "/client/exchange", json=exchange).status_code == 202
    assert client.post(api + "/client/approve", json=pending).status_code == 401
    user_header = {"Authorization": "Bearer neo-user-fixture"}
    wrong = pending | {"verification_code": "00000000" if pending["verification_code"] != "00000000" else "11111111"}
    assert client.post(api + "/client/approve", headers=user_header, json=wrong).status_code == 403
    assert client.post(api + "/client/approve", headers=user_header, json=pending).status_code == 204
    assert client.post(api + "/client/exchange", json=exchange | {"verifier": token_urlsafe(32)}).status_code == 403
    session = client.post(api + "/client/exchange", json=exchange)
    assert session.status_code == 200
    assert client.post(api + "/client/exchange", json=exchange).status_code == 403
    auth = {"Authorization": f"Bearer {session.json()['access_token']}", "X-Argus-Principal": str(UUID(int=1))}
    assert client.get(api + "/sources", headers=auth).status_code == 200
    assert forwarded == [("/v1/hosted/sources", owner)]
    device_header = {"X-Device-Token": "paired-device-fixture", "X-Argus-Principal": str(UUID(int=2))}
    assert client.get(api + "/sources", headers=device_header).status_code == 200
    assert forwarded[-1] == ("/v1/hosted/sources", owner)
    assert client.get(api + "/browser").status_code == 401
    assert client.get(api + "/browser", headers=device_header).status_code == 200
    assert forwarded[-1] == ("/v1/hosted/browser", owner)
    assert client.post(api + "/authorize", headers=device_header, json={}).status_code == 403
    assert client.post(api + "/authorize", headers=auth, json={}).status_code == 403
    catalog = "/api/v1/integrations/google"
    assert client.get(catalog + "/accounts", headers=auth).status_code == 403
    assert client.get(catalog + "/accounts", headers=user_header).status_code == 200
    assert forwarded[-1] == ("/v1/hosted/accounts", owner)
    assert client.delete(catalog + "/accounts/gmail-" + "a" * 32, headers=user_header).status_code == 200
    assert forwarded[-1] == ("/v1/hosted/sources/gmail-" + "a" * 32, owner)
    assert client.delete(api + "/client/session", headers=auth).status_code == 204
    assert client.get(api + "/sources", headers=auth).status_code == 401


def test_conversation_sources_come_from_explicit_user_selectors():
    from modules.desktop.ai_service import _fontes_drive_no_pedido

    assert _fontes_drive_no_pedido("Ache no Google Drive.") == ()
    assert _fontes_drive_no_pedido("Busque no `drive-local:projetos`") == ("drive-local:projetos",)
    assert _fontes_drive_no_pedido(
        "Busque no meu Mac e nas contas `drive-local:a`, `drive-hospedado:drive-b` e `drive-local:a`."
    ) == ("local", "drive-local:a", "drive-hospedado:drive-b")
