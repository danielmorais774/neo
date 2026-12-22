"""Connected devices routes."""

import asyncio
import logging
from datetime import timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query, HTTPException, Request
from pydantic import BaseModel, Field

from db.async_client import AsyncPostgresClient

from core.browser_local.surfaces import get_surface_registry

logger = logging.getLogger(__name__)

router = APIRouter(tags=["devices"])          # HTTP — requer panel JWT
ws_router = APIRouter(tags=["devices-ws"])   # WebSocket — desktop, sem auth

_db: AsyncPostgresClient | None = None


def set_db(db: AsyncPostgresClient) -> None:
    global _db
    _db = db


@router.get("/devices")
async def list_connected_devices(user_id: str | None = None) -> dict:
    """Return list of devices from DB, with real-time online status from WS registry.

    Online/offline is determined by merging the persisted device records with the
    WebSocket registry (authoritative when a device has an active connection,
    otherwise the DB value is trusted). Shared with the `list_connected_devices`
    agent tool via `modules.devices.service.list_devices_with_status`.
    """
    from modules.devices.service import list_devices_with_status

    uid_uuid = None
    if user_id:
        try:
            uid_uuid = UUID(user_id)
        except ValueError:
            pass

    devices = await list_devices_with_status(_db, uid_uuid)
    return {"devices": devices}


@ws_router.get("/devices/resolve")
async def resolve_device_by_hardware_id(
    hardware_id: str,
    token: str,
) -> dict:
    """Resolve o ``device_id`` canônico deste aparelho, pelo hardware_id.

    O desktop chama isto quando perdeu o arquivo do ``device_id`` local mas a
    máquina já foi pareada — para reusar o registro em vez de criar um device
    novo a cada reinstalação.

    **Mudou de lugar em 2026-09-25** (docs/api-auth-plan.md F1). Vivia no router
    do painel, atrás do panel JWT, que o desktop não tem: ou seja, esta rota
    **nunca respondeu** para quem a chama, e o `.ok()?` do Rust engolia o 401 em
    silêncio. Agora a credencial é o token do próprio aparelho, e o ``user_id``
    sai DELE — antes vinha como query param, então bastava declarar o UUID de
    alguém para descobrir os aparelhos dessa pessoa.
    """
    if not _db:
        raise HTTPException(status_code=503, detail="DB unavailable")

    device = await _device_from_token(token)
    uid_uuid = device.user_id

    normalized_hardware_id = hardware_id.strip().upper()
    if not normalized_hardware_id:
        raise HTTPException(status_code=400, detail="hardware_id is required")

    device = await _db.get_device_by_hardware_id(uid_uuid, normalized_hardware_id)
    return {
        "device_id": device.device_id if device else None,
        "found": device is not None,
    }


@router.post("/devices/{device_id}/send-notification")
async def send_test_notification(device_id: str) -> dict:
    """Send a test notification to a device via its active WebSocket connection.

    The device must have an active /ws/devices/notifications/{device_id} connection.
    """
    from core.notifications.device_notif_broadcaster import get_device_notif_broadcaster

    broadcaster = get_device_notif_broadcaster()

    notification = {
        "kind": "test_notification",
        "title": "Test Notification",
        "body": f"This is a test notification sent to device {device_id}",
    }

    sent = await broadcaster.send_notification(device_id, notification)
    if not sent:
        raise HTTPException(status_code=503, detail="Device not connected to notifications WS")

    return {"ok": True, "sent_to": device_id}


@router.post("/debug/test-notification")
async def debug_send_notification(notification: dict) -> dict:
    """Send a full notification payload to a device via WebSocket.

    Accepts the complete notification shape with actions, fields, config, etc.
    Device is identified by 'device_id' in the notification body.
    """
    from core.notifications.device_notif_broadcaster import get_device_notif_broadcaster

    broadcaster = get_device_notif_broadcaster()

    device_id = notification.get("device_id", "test-device")
    sent = await broadcaster.send_notification(device_id, notification)
    if not sent:
        raise HTTPException(status_code=503, detail="Device not connected to notifications WS")

    return {"ok": True, "sent_to": device_id}


class PairingCodeResponse(BaseModel):
    code: str
    expires_in_s: int


class PairRequest(BaseModel):
    """Pedido de pareamento vindo do device (sem JWT — o código É a autorização)."""

    code: str
    device_id: str
    hardware_id: str = ""
    device_type: str = "neo-desktop"
    model: str = "unknown"
    os_platform: str = "unknown"
    os_version: str = "unknown"
    client_version: str = ""
    display_name: str | None = Field(default=None, max_length=64)
    capabilities: dict | None = None


class PairResponse(BaseModel):
    device_id: str
    device_token: str
    user_id: str
    display_name: str | None
    #: Preenchido quando o código veio de um desktop (superfície de navegador).
    host_device_id: str | None = None


class RenameRequest(BaseModel):
    display_name: str | None = Field(default=None, max_length=64)


@router.post("/devices/pairing-code", response_model=PairingCodeResponse)
async def create_pairing_code(user_id: str | None = None) -> PairingCodeResponse:
    """Gera um código de pareamento de 6 dígitos (chamado pelo painel).

    Esta rota está atrás do JWT do painel — é ela que carrega a autoridade de
    dizer "este device passa a ser do usuário X". O device em si não autentica
    nada; ele só apresenta o código.

    ``user_id`` é opcional: com um único usuário cadastrado (o caso real hoje)
    ele é inferido, porque UUID digitado à mão é convite a parear o device na
    conta errada. Com mais de um, passa a ser obrigatório.
    """
    from modules.devices.pairing import generate_pairing_code

    if user_id:
        try:
            uid_uuid = UUID(user_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid user_id")
    else:
        if not _db:
            raise HTTPException(status_code=503, detail="DB unavailable")
        user_ids = await _db.list_user_ids()
        if len(user_ids) != 1:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"{len(user_ids)} usuários cadastrados — informe user_id "
                    "explicitamente."
                ),
            )
        uid_uuid = user_ids[0]

    code, ttl = generate_pairing_code(uid_uuid)
    return PairingCodeResponse(code=code, expires_in_s=ttl)


class ExtensionCodeResponse(BaseModel):
    code: str
    expires_in_s: int
    host_device_id: str


@ws_router.post("/devices/extension-code", response_model=ExtensionCodeResponse)
async def create_extension_code(token: str = Query(...)) -> ExtensionCodeResponse:
    """Código de pareamento para uma SUPERFÍCIE na máquina de quem chamou.

    Autenticada pelo **token do aparelho**, não pelo JWT do painel, e isso é o
    desenho, não conveniência (docs/browser-surface-plan.md §4):

    * a extensão não pode se declarar "do macbook" — se pudesse, o vínculo não
      valeria nada. Quem sabe qual máquina é, e pode provar, é o desktop;
    * a autoridade fica no MÍNIMO necessário. O código do painel
      (``/devices/pairing-code``) liga qualquer aparelho a qualquer conta; este
      só consegue dizer "uma superfície na MINHA máquina, do MEU usuário".

    O ``host_device_id`` sai do token, nunca do corpo do pedido.
    """
    from modules.devices.pairing import generate_pairing_code

    device = await _device_from_token(token)
    code, ttl = generate_pairing_code(device.user_id, host_device_id=device.device_id)
    logger.info(
        "[pair] código de extensão gerado para host=%s (user=%s)",
        device.device_id, device.user_id,
    )
    return ExtensionCodeResponse(
        code=code, expires_in_s=ttl, host_device_id=device.device_id
    )


@ws_router.post("/devices/pair", response_model=PairResponse)
async def pair_device(payload: PairRequest) -> PairResponse:
    """Troca um código de pareamento por um token permanente do device.

    Vive no ``ws_router`` (sem JWT do painel) de propósito: quem chama é o
    desktop, que não tem — e nunca teve — credencial. A autorização é o código
    de uso único, emitido por quem TEM credencial.
    """
    from modules.devices.pairing import consume_pairing_code_full, issue_device_token

    if not _db:
        raise HTTPException(status_code=503, detail="DB unavailable")

    device_id = payload.device_id.strip()
    if not device_id:
        raise HTTPException(status_code=400, detail="device_id is required")

    consumido = consume_pairing_code_full(payload.code)
    if consumido is None:
        raise HTTPException(status_code=403, detail="Código inválido ou expirado")
    user_id, host_device_id = consumido

    token, token_hash = issue_device_token()
    device = await _db.pair_device(
        user_id=user_id,
        device_id=device_id,
        pairing_token_hash=token_hash,
        device_type=payload.device_type,
        model=payload.model,
        hardware_id=payload.hardware_id.strip().upper(),
        os_platform=payload.os_platform,
        os_version=payload.os_version,
        client_version=payload.client_version,
        display_name=payload.display_name,
        capabilities=payload.capabilities,
        # Vem do CÓDIGO (ou seja, de quem provou a máquina), não do corpo.
        host_device_id=host_device_id,
    )

    logger.info("[pair] device %s pareado com user %s", device_id, user_id)
    # O token cru sai daqui e nunca mais: o banco só tem o hash.
    return PairResponse(
        device_id=device.device_id,
        device_token=token,
        user_id=str(device.user_id),
        display_name=device.display_name,
        host_device_id=getattr(device, "host_device_id", None),
    )


@router.patch("/devices/{device_id}")
async def rename_device(device_id: str, payload: RenameRequest) -> dict:
    """Dá (ou tira) o nome humano de um device — "PC da sala"."""
    if not _db:
        raise HTTPException(status_code=503, detail="DB unavailable")

    name = (payload.display_name or "").strip() or None
    device = await _db.set_device_display_name(device_id, name)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    return {"device_id": device.device_id, "display_name": device.display_name}


async def _device_from_token(token: str):
    """Resolve o device dono do token, ou 401. Sem confiar em nada do cliente."""
    from modules.devices.pairing import hash_device_token

    if not _db:
        raise HTTPException(status_code=503, detail="DB unavailable")
    device = await _db.get_device_by_token_hash(hash_device_token(token))
    if device is None:
        raise HTTPException(status_code=401, detail="Token de device inválido")
    return device


@ws_router.get("/devices/wake-word-config")
async def wake_word_config(request: Request) -> dict:
    """Política do detector local; nenhuma amostra de áudio passa por esta rota."""
    from api.auth.principal import DEVICE_TOKEN_HEADER
    from shared.ajustes import ajustes

    token = request.headers.get(DEVICE_TOKEN_HEADER)
    if not token:
        raise HTTPException(status_code=401, detail="Configuração exige o token do aparelho")
    await _device_from_token(token)
    return ajustes().wake_word.model_dump()


@ws_router.get("/devices/mine")
async def list_my_devices(token: str) -> dict:
    """Lista os devices do DONO deste token — a visão que o desktop tem.

    Existe separada de ``GET /devices`` porque aquela está atrás do JWT do
    painel, que o desktop não tem. Aqui a credencial é o token do próprio
    device, e o escopo sai dele: um device só enxerga os irmãos da mesma conta.
    """
    from modules.devices.service import list_devices_with_status

    device = await _device_from_token(token)
    devices = await list_devices_with_status(_db, device.user_id)
    for entry in devices:
        entry["is_current_device"] = entry["device_id"] == device.device_id
    return {"devices": devices}


@ws_router.patch("/devices/mine/{target_device_id}")
async def rename_my_device(target_device_id: str, token: str, payload: RenameRequest) -> dict:
    """Renomeia um device da própria conta, autenticado pelo token do device.

    Deixa o usuário batizar "PC da sala" direto do desktop, sem abrir o painel.
    Só alcança devices do MESMO dono — o token não vira chave da conta alheia.
    """
    device = await _device_from_token(token)
    target = await _db.get_device_by_id(target_device_id)
    if target is None or target.user_id != device.user_id:
        raise HTTPException(status_code=404, detail="Device not found")

    name = (payload.display_name or "").strip() or None
    updated = await _db.set_device_display_name(target_device_id, name)
    return {"device_id": updated.device_id, "display_name": updated.display_name}


async def _remove_device(device_id: str) -> None:
    """Apaga o device e derruba o canal de controle dele.

    A ordem importa: derrubar primeiro deixaria uma janela em que o device
    reconecta (o token ainda vale) antes do DELETE. Apagar primeiro faz a
    reconexão ser recusada com 4401.
    """
    from core.notifications.device_control import get_device_control_broadcaster
    from grpc_server import _devices_ws_registry

    await _db.delete_device(device_id)
    await get_device_control_broadcaster().kick(device_id)
    await _devices_ws_registry.unregister(device_id)
    logger.info("[devices] device removido: %s", device_id)


@router.delete("/devices/{device_id}")
async def delete_device(device_id: str) -> dict:
    """Remove um device (painel). Invalida o token e derruba o canal aberto."""
    if not _db:
        raise HTTPException(status_code=503, detail="DB unavailable")

    device = await _db.get_device_by_id(device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")

    await _remove_device(device_id)
    return {"ok": True, "removed": device_id}


@ws_router.delete("/devices/mine/{target_device_id}")
async def delete_my_device(target_device_id: str, token: str) -> dict:
    """Remove um device da PRÓPRIA conta, autenticado pelo token do device.

    Deixa o usuário tirar um aparelho velho da lista sem abrir o painel. Só
    alcança devices do mesmo dono — o token não vira chave da conta alheia.

    Remover o próprio device é permitido e equivale a DESPAREAR: o token vai
    junto, e o aparelho volta a pedir código.
    """
    device = await _device_from_token(token)
    target = await _db.get_device_by_id(target_device_id)
    if target is None or target.user_id != device.user_id:
        raise HTTPException(status_code=404, detail="Device not found")

    await _remove_device(target_device_id)
    return {
        "ok": True,
        "removed": target_device_id,
        "was_self": target_device_id == device.device_id,
    }


async def _device_ws_authorized(
    websocket: WebSocket, device_id: str, token: str | None
) -> bool:
    """Autoriza um canal ANTIGO (`/online`, `/notifications`) ANTES do handshake.

    Chamar isto antes de ``accept()`` importa: aceitar e só então fechar faz o
    cliente ver um 101 bem-sucedido seguido de um close — indistinguível de uma
    queda de rede, e portanto candidato a retry infinito. Recusando antes, ele
    recebe um erro HTTP e sabe que precisa parear.

    Duas regras diferentes, e a distinção importa (F5, docs/device-control-plan.md §2.4):

    - **token errado → SEMPRE recusa**, com ou sem flag. Credencial inválida
      nunca é "tudo bem"; só a AUSÊNCIA dela é que é negociável.
    - **token ausente** → depende de ``neo_device_auth_required``. Off (padrão):
      aceita e loga WARN, porque esses dois canais nasceram sem auth e virar a
      chave de uma vez derruba o desktop em execução no meio de um save (o core
      roda --reload). On: recusa.

    O canal de CONTROLE não passa por aqui — ele exige token sempre, sem fase
    permissiva, porque é novo e é o único que suspende ou desliga a máquina.
    """
    from shared.config import get_settings

    required = getattr(get_settings(), "neo_device_auth_required", False)

    if not token:
        if required:
            logger.warning("[auth] canal recusado: %s sem token (auth obrigatória)", device_id)
            await websocket.close(code=4401, reason="unpaired")
            return False
        logger.warning(
            "[auth] %s conectou SEM token — aceito pela fase permissiva. "
            "Pareie o dispositivo antes de ligar neo_device_auth_required.",
            device_id,
        )
        return True

    from modules.devices.pairing import hash_device_token

    if not _db:
        await websocket.close(code=1011, reason="DB unavailable")
        return False

    device = await _db.get_device_by_token_hash(hash_device_token(token))
    if device is None or device.device_id != device_id:
        logger.warning("[auth] canal recusado: token inválido para %s", device_id)
        await websocket.close(code=4401, reason="unpaired")
        return False
    return True


@ws_router.websocket("/ws/devices/online")
async def ws_device_online(
    websocket: WebSocket,
    device_id: str = Query(...),
    token: str | None = Query(default=None),
):
    """WebSocket endpoint for device online/offline signaling.

    Connection open = online, disconnection = offline (immediate).
    No heartbeats needed — TCP state is the source of truth.

    ``token`` é o do pareamento — obrigatório só com
    ``neo_device_auth_required`` ligada (ver ``_device_ws_authorized``).
    """
    if not await _device_ws_authorized(websocket, device_id, token):
        return
    await websocket.accept()
    # Late import to avoid circular import issues
    from grpc_server import _devices_ws_registry

    try:
        # Pass the WS connection ID so we can track it in the DB
        await _devices_ws_registry.register(device_id, str(id(websocket)))
        try:
            while True:
                # Wait for any message (or just connection close)
                await websocket.receive_text()
        except WebSocketDisconnect:
            pass
    finally:
        await _devices_ws_registry.unregister(device_id)


@ws_router.websocket("/ws/devices/notifications/{device_id}")
async def ws_device_notifications(
    websocket: WebSocket,
    device_id: str,
    token: str | None = Query(default=None),
    ack: int = Query(default=0),
):
    """WebSocket endpoint for receiving notifications on a device.

    Desktop connects here to receive push notifications from neo-core.
    Uses device_id as the connection key (same as /ws/devices/online).

    Mesma regra de token do ``/online``: recusa token errado sempre, e token
    ausente só quando ``neo_device_auth_required`` está ligada.

    Com ``ack=1`` (o desktop desde 27/11), o aparelho confirma cada notificação
    com ``{"type": "ack", "id": "<id>"}``. O que ele não confirmou volta na
    próxima conexão, se for recente (``core/notifications/device_notif_broadcaster.py``),
    e a confirmação grava o ``delivered_at`` da ``user_notification``.

    O envio e a leitura correm juntos: quem acabar primeiro (o cliente fechou, o
    envio falhou) derruba o outro. Antes, sem leitura, uma conexão morta só era
    percebida no próximo envio, e esse envio se perdia.
    """
    if not await _device_ws_authorized(websocket, device_id, token):
        return
    await websocket.accept()
    from core.notifications.device_notif_broadcaster import get_device_notif_broadcaster

    broadcaster = get_device_notif_broadcaster()
    confirma = ack == 1
    queue = await broadcaster.connect(device_id, ack=confirma)
    if confirma:
        # O que nunca foi entregue (app fechado, reload do core): a lista em memória não tem.
        do_banco = await _nao_entregues(device_id)
        entraram = await broadcaster.add_backlog(device_id, queue, do_banco, compact_mail=True)
        if entraram:
            logger.info("[NotifBroadcaster] %s: %d notificação(ões) não entregue(s) reenviada(s) do banco",
                        device_id, entraram)

    async def enviar() -> None:
        while True:
            await websocket.send_json(await queue.get())

    async def ler() -> None:
        while True:
            msg = await websocket.receive()
            if msg.get("type") == "websocket.disconnect":
                return
            nid = _ack_id(msg.get("text"))
            if nid and await broadcaster.ack(device_id, nid):
                await _marcar_entregue(nid)

    tarefas = [asyncio.create_task(enviar()), asyncio.create_task(ler())]
    try:
        done, _ = await asyncio.wait(tarefas, return_when=asyncio.FIRST_COMPLETED)
        for t in done:
            exc = None if t.cancelled() else t.exception()
            if exc is not None and not isinstance(exc, WebSocketDisconnect):
                logger.info("[NotifBroadcaster] %s: conexão encerrada (%s)", device_id, type(exc).__name__)
    finally:
        for t in tarefas:
            t.cancel()
        await broadcaster.disconnect(device_id, queue)


def _notificacao_da_linha(row: Any) -> dict[str, Any]:
    """A mensagem do WebSocket a partir da linha de ``user_notification`` (o mesmo formato
    que o dispatcher e a liberação montam)."""
    payload = dict(row["payload"] or {})
    criada = row["created_at"]
    msg: dict[str, Any] = {
        "id": str(row["id"]), "user_id": str(row["user_id"]), "mission_id": "", "kind": row["kind"],
        "title": row["title"], "body": row["body"], "description": row["body"], "payload": payload,
        "created_at_unix": int(criada.replace(tzinfo=timezone.utc).timestamp()) if criada else 0,
    }
    if payload.get("actions"):
        msg["actions"] = payload["actions"]
    if payload.get("config"):
        msg["config"] = payload["config"]
    return msg


async def _nao_entregues(device_id: str) -> list[dict[str, Any]]:
    """O que o dono deste aparelho nunca recebeu e ainda é recente, do mais velho ao mais novo.

    ``delivered_at`` vazio e sem ``held_by`` (a segurada pelo portão sai no contato da volta,
    não aqui). Nunca levanta: sem o reenvio, a conexão segue como antes.
    """
    from shared.ajustes import ajustes

    cfg = ajustes().notifications
    if not _db or cfg.replay_db_window_s <= 0:
        return []
    from sqlalchemy import text

    try:
        async with _db.get_session() as session:
            rows = (await session.execute(
                text(
                    "SELECT n.id, n.user_id, n.kind, n.title, n.body, n.payload, n.created_at "
                    "FROM user_notification n JOIN connected_device d ON d.user_id = n.user_id "
                    "WHERE d.device_id = :d AND n.delivered_at IS NULL AND n.held_by IS NULL "
                    "AND n.created_at > (now() AT TIME ZONE 'utc') - make_interval(secs => :w) "
                    "ORDER BY n.created_at DESC LIMIT :lim"
                ),
                {"d": device_id, "w": float(cfg.replay_db_window_s), "lim": cfg.replay_max},
            )).mappings().all()
    except Exception as exc:  # noqa: BLE001
        logger.warning("[NotifBroadcaster] não li as notificações não entregues de %s: %s", device_id, exc)
        return []
    return [_notificacao_da_linha(r) for r in reversed(rows)]


def _ack_id(raw: str | None) -> str:
    """O ``id`` de uma confirmação ``{"type": "ack", "id": …}``; vazio se não for uma."""
    import json

    if not raw:
        return ""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return ""
    if not isinstance(data, dict) or data.get("type") != "ack":
        return ""
    return str(data.get("id") or "").strip()


async def _marcar_entregue(notification_id: str) -> None:
    """O aparelho confirmou: ``delivered_at`` da notificação, se ainda vazio."""
    if not _db:
        return
    try:
        nid = UUID(notification_id)
    except ValueError:
        return  # mensagem sem linha em user_notification (id de outro produtor)
    from sqlalchemy import text

    try:
        async with _db.get_session() as session:
            await session.execute(
                text(
                    "UPDATE user_notification SET delivered_at = (now() AT TIME ZONE 'utc') "
                    "WHERE id = :id AND delivered_at IS NULL"
                ),
                {"id": nid},
            )
            await session.commit()
    except Exception as exc:  # noqa: BLE001 — a marca é diagnóstico; não derruba o canal
        logger.warning("[NotifBroadcaster] delivered_at de %s não gravado: %s", notification_id, exc)


async def _registrar_hello(device_id: str, payload: dict) -> None:
    """Guarda o que a superfície declarou, e grava a capability no banco.

    Duas gravações, de propósito: as **primitivas** ficam em memória (é estado de
    conexão), e a **capability** vai para `connected_device.capabilities` porque é
    ela que a resolução de device lê — sem isso, a superfície não entraria (nem
    seria excluída) das listas de candidatos depois de um restart do core.
    """
    from core.browser_local.surfaces import (
        BROWSER_CAPABILITY,
        PRIMITIVAS_MINIMAS,
        PROVIDER_EXTENSION,
    )

    superficie = payload.get("surface") or {}
    provider = str(superficie.get("provider") or PROVIDER_EXTENSION)
    engine = str(superficie.get("engine") or "")
    primitivas = superficie.get("primitives") or {}

    registro = get_surface_registry().declare(
        device_id, provider=provider, engine=engine, primitives=primitivas
    )

    faltando = [p for p in PRIMITIVAS_MINIMAS if not registro.primitives.get(p)]
    if faltando and provider == PROVIDER_EXTENSION:
        # Não derruba o canal: a superfície ainda serve para empurrar abas, que é
        # leitura. O que ela não vai receber é AÇÃO — e a recusa vem na resolução,
        # com mensagem própria, em vez de uma ação que falha no meio.
        logger.warning(
            "[surface] %s declarou sem %s — não vai receber ação",
            device_id, ", ".join(faltando),
        )

    if not _db:
        return
    try:
        device = await _db.get_connected_device(device_id)
    except Exception:  # noqa: BLE001 — sem o registro, mescla sobre vazio
        device = None
    caps = dict((getattr(device, "capabilities", None) or {}) if device else {})
    caps[BROWSER_CAPABILITY] = bool(registro.primitives.get("eval") or registro.primitives.get("cdp"))
    caps["primitives"] = registro.primitives
    caps["provider"] = provider
    try:
        await _db.set_device_capabilities(device_id, caps)
    except Exception as exc:  # noqa: BLE001 — declaração não pode derrubar o canal
        logger.warning("[surface] não consegui gravar capabilities de %s: %s", device_id, exc)


@ws_router.websocket("/ws/devices/control/{device_id}")
async def ws_device_control(
    websocket: WebSocket,
    device_id: str,
    token: str = Query(...),
):
    """Canal de controle full-duplex de um device (volume, mídia, energia).

    **O token é obrigatório e não tem fase permissiva.** Os canais antigos
    (`/online`, `/notifications`) nasceram sem auth e não podem ser endurecidos
    de um dia para o outro sem derrubar o desktop em execução — mas este é novo,
    não tem cliente antigo para quebrar, e é o único que consegue suspender ou
    desligar a máquina do usuário. Ver docs/device-control-plan.md §2.3.

    O ``device_id`` da URL só vale se o token pertencer a ELE: sem essa
    checagem, um device pareado poderia abrir o canal de outro.
    """
    from core.notifications.device_control import get_device_control_broadcaster
    from modules.devices.pairing import hash_device_token

    if not _db:
        await websocket.close(code=1011, reason="DB unavailable")
        return

    device = await _db.get_device_by_token_hash(hash_device_token(token))
    if device is None or device.device_id != device_id:
        logger.warning("[control] recusado: token inválido para device=%s", device_id)
        # 4401 (fora da faixa reservada) = "pareie de novo", distinto de um
        # erro de rede — o desktop usa isso para não ficar em retry infinito.
        await websocket.close(code=4401, reason="unpaired")
        return

    await websocket.accept()
    broadcaster = get_device_control_broadcaster()

    async def _pump_outbound() -> None:
        """Comandos do core → device."""
        async for command in broadcaster.register(device_id):
            await websocket.send_json(command)

    outbound = asyncio.create_task(_pump_outbound())
    try:
        while True:
            payload = await websocket.receive_json()
            # Duas mensagens NÃO solicitadas cabem neste canal
            # (docs/browser-surface-plan.md §13.2 e §7); todo o resto é resposta
            # correlacionada a um comando nosso.
            tipo = payload.get("type") if isinstance(payload, dict) else None
            if tipo == "hello":
                await _registrar_hello(device_id, payload)
                continue
            if tipo == "tabs":
                get_surface_registry().set_tabs(device_id, payload.get("tabs") or [])
                continue
            await broadcaster.resolve(device_id, payload)
    except WebSocketDisconnect:
        pass
    except Exception as e:  # noqa: BLE001
        logger.warning("[control] erro no canal de %s: %s", device_id, e)
    finally:
        outbound.cancel()
        # A declaração é estado de CONEXÃO: mantê-la depois da queda faria o core
        # prometer uma capacidade que ninguém está segurando.
        get_surface_registry().forget(device_id)
        try:
            await outbound
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
