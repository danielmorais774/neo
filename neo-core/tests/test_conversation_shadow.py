import hashlib
import hmac
import json
import time
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from core.bots import conversation_shadow
from shared.ajustes import ARQUIVO_PADRAO, ler


@pytest.fixture
def bot(monkeypatch):
    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root / "neo-bot"))
    from neo_bot import app

    return app


def envelope(**overrides):
    now = int(time.time())
    return {**{
        "audience": "neo-bot/shadow-v1", "issued_at": now, "expires_at": now + 30,
        "user_id": str(uuid4()), "device_id": "desktop-test", "turn_id": str(uuid4()),
        "trace_id": str(uuid4()), "conversation_id": str(uuid4()), "text": "Hoje foi puxado.",
        "window": {"status": "empty"}, "keywords": {"status": "empty"}, "pks": {"status": "empty"},
    }, **overrides}


def signed(payload, secret):
    body = json.dumps(payload).encode()
    return {"content": body, "headers": {"X-Neo-Bot-Signature": hmac.new(secret, body, hashlib.sha256).hexdigest()}}


def test_auth_expiry_and_idempotence_in_shadow(bot, monkeypatch):
    secret = b"x" * 32
    model = AsyncMock(return_value={"status": "ok"})
    monkeypatch.setattr(bot, "classify", model)
    path = "/bot/v1/turns/shadow"
    turn = envelope()
    with TestClient(bot.create_app(bot.Settings(secret, "test-key", "test-model", "test-provider"))) as client:
        assert client.post(path, json=turn).status_code == 401
        assert client.post(path, **signed(turn, b"y" * 32)).status_code == 401
        assert client.post(path, **signed(envelope(expires_at=1), secret)).status_code == 401
        assert client.post(path, **signed(envelope(audience="other"), secret)).status_code == 422
        assert client.post(path, **signed(turn, secret)).json()["status"] == "ok"
        assert client.post(path, **signed(turn, secret)).json()["status"] == "duplicate"
    model.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("credential", ["paired", "absent", "revoked"])
async def test_desktop_live_stream_keeps_normal_reply_and_only_offers_paired_identity(monkeypatch, credential):
    import grpc_server
    import neo_desktop_pb2 as wire
    from api.routes import devices
    from shared import IntentType
    from shared.config import get_settings

    device_id = "shadow-desktop-test"
    owner = uuid4()
    receiving = []
    device = SimpleNamespace(device_id=device_id, user_id=owner) if credential == "paired" else None
    db = SimpleNamespace(get_device_by_token_hash=AsyncMock(return_value=device))
    monkeypatch.setattr(devices, "_db", db)
    monkeypatch.setattr(get_settings(), "neo_device_auth_required", False)
    monkeypatch.setenv("NEO_BOT_SHADOW_URL", "http://127.0.0.1:19192")

    class Context:
        aborted = False

        def invocation_metadata(self):
            return [("x-device-token", "test-device-token")] if credential != "absent" else []

        async def abort(self, *_):
            self.aborted = True

    async def source():
        yield wire.DesktopMessage(
            session_id=str(uuid4()), user_id=str(owner), user_input=wire.UserInput(
                message="Hoje foi puxado.",
                metadata={"mode": "live", "device_id": device_id, "client": "neo-desktop-tauri"},
            ),
        )

    async def respond(**kwargs):
        receiving.append(kwargs)
        yield grpc_server.AIServiceResponse(intent=IntentType.DIRECT_RESPONSE, session_id=kwargs["session_id"],
                                           message="Resposta normal do Core.", is_final=True)

    server = grpc_server.NeoDesktopServicer(SimpleNamespace(db=None, process_user_input=respond))
    context = Context()
    events = [item async for item in server.ExecuteTask(source(), context)]
    if credential == "revoked":
        assert context.aborted and not events and not receiving
        return
    assert len(receiving) == 1
    assert receiving[0]["service"] == "neo-desktop-tauri"
    assert receiving[0].get("bot_shadow_device_id") == (device_id if credential == "paired" else None)
    assert any(item.response.message == "Resposta normal do Core." for item in events)


@pytest.mark.asyncio
@pytest.mark.parametrize(("source", "offered"), [("external", True), ("voice", False)])
async def test_ai_service_offers_saved_tauri_text_turn(monkeypatch, source, offered):
    from modules.desktop import ai_service

    class EndBeforeGenerating(Exception):
        pass

    owner, session_id, turn_id = uuid4(), uuid4(), uuid4()
    service = object.__new__(ai_service.AIService)
    service.db = object()
    service.pks = object()
    service.settings = SimpleNamespace()
    service.sessions = SimpleNamespace(
        get_or_create_session=AsyncMock(return_value=SimpleNamespace(id=session_id, user_id=owner, message_count=0)),
        resolve_continuity_context=AsyncMock(return_value={"action": "none"}),
        add_message=AsyncMock(return_value=SimpleNamespace(id=turn_id, embedding=None)),
        get_history=AsyncMock(return_value=[]),
    )
    service._live_sessions = set()
    service._voice_input_sessions = set()
    service._image_capable_sessions = set()
    service._task_chat_context = AsyncMock(return_value=None)
    service._log_presence = AsyncMock()
    service._contexto_do_sistema = AsyncMock(side_effect=EndBeforeGenerating)
    monkeypatch.setattr(ai_service, "get_session_logger", Mock())
    offer = Mock(return_value=uuid4())
    monkeypatch.setattr(conversation_shadow, "offer", offer)

    with pytest.raises(EndBeforeGenerating):
        async for _ in service.process_user_input(
            "Hoje foi puxado.", session_id=session_id, user_id=owner, service="neo-desktop-tauri",
            metadata={"mode": "live", "client": "neo-desktop-tauri", "input_source": source},
            bot_shadow_device_id="desktop-test",
        ):
            pass

    service.sessions.add_message.assert_awaited_once()
    if offered:
        offer.assert_called_once_with(
            service.db, service.pks, user_id=owner, device_id="desktop-test",
            conversation_id=session_id, turn_id=turn_id, channel=None,
            utterance="Hoje foi puxado.", has_attachments=False,
        )
    else:
        offer.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(("output", "status"), [
    ('{"playback":"keep","route":"reply","work":"none","target":null}\nPode falar.', "ok"),
    ('{"playback":"keep","route":"silent","work":"none","target":null}', "invalid_header"),
    ('{"playback":"keep","route":"reply","work":"none","target":null}\n'
     '{"playback":"keep","route":"delegate","work":"create","target":null}', "invalid_header"),
    ('{"playback":"keep","route":"delegate","work":"cancel","target":"T1"}\n.', "invalid_header"),
])
async def test_provider_header_is_fragmented_and_never_returns_reply_text(bot, output, status):
    def handle(request):
        assert json.loads(request.content)["stream"]
        parts = [output[:16], output[16:]]
        packets = [{"choices": [{"delta": {"content": part}, "finish_reason": None}]} for part in parts]
        packets.append({"choices": [{"delta": {}, "finish_reason": "stop"}]})
        stream = "".join(f"data: {json.dumps(packet)}\n\n" for packet in packets) + "data: [DONE]\n\n"
        return httpx.Response(200, text=stream)

    settings = bot.Settings(b"x" * 32, "test-key", "test-model", "test-provider")
    async with httpx.AsyncClient(base_url="https://fake.invalid", transport=httpx.MockTransport(handle)) as client:
        turn = bot.Turn.model_validate(envelope())
        result = await bot.classify(client, settings, turn)
        if status == "ok":
            preview = await bot.classify(client, settings, turn, include_reply=True)
            assert preview["reply"] == "Pode falar."
    assert result["status"] == status
    assert "Pode falar" not in repr(result)


@pytest.mark.asyncio
async def test_preview_asks_for_clarification_when_provider_emits_only_the_sentinel(bot):
    output = '{"playback":"keep","route":"clarify","work":"none","target":null}\n.'
    packet = {"choices": [{"delta": {"content": output}, "finish_reason": "stop"}]}
    stream = f"data: {json.dumps(packet)}\n\ndata: [DONE]\n\n"
    settings = bot.Settings(b"x" * 32, "test-key", "test-model", "test-provider")
    receive = AsyncMock()
    async with httpx.AsyncClient(base_url="https://fake.invalid",
                                 transport=httpx.MockTransport(lambda _: httpx.Response(200, text=stream))) as client:
        result = await bot.classify(client, settings, bot.Turn.model_validate(envelope()),
                                    include_reply=True, on_sentence=receive)
    assert result["decision"]["route"] == "clarify"
    assert result["reply"] == "Pode completar o que você estava dizendo?"
    receive.assert_awaited_once_with(result["reply"])


@pytest.mark.asyncio
async def test_first_sentence_arrives_before_provider_finishes(bot):
    import asyncio

    first_sentence = asyncio.Event()
    finish = asyncio.Event()
    received = []

    class ProviderStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            async def packet(content, reason=None):
                return ("data: " + json.dumps({"choices": [{"delta": {"content": content}, "finish_reason": reason}]}) + "\n\n").encode()
            yield await packet('{"playback":"keep","route":"reply","work":"none","target":null}\nPode falar! ')
            await finish.wait()
            yield await packet("Estou ouvindo.")
            yield await packet("", "stop")
            yield b"data: [DONE]\n\n"

    async def receive(text):
        received.append(text)
        if len(received) == 1:
            first_sentence.set()

    settings = bot.Settings(b"x" * 32, "test-key", "test-model", "test-provider")
    async with httpx.AsyncClient(base_url="https://fake.invalid",
                                 transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=ProviderStream()))) as client:
        task = asyncio.create_task(bot.classify(client, settings, bot.Turn.model_validate(envelope()), on_sentence=receive))
        await asyncio.wait_for(first_sentence.wait(), 1)
        assert not task.done()
        finish.set()
        # A última frase é liberada após o término completo.
        result = await task
    assert result["status"] == "ok"
    assert received == ["Pode falar!", "Estou ouvindo."]


def test_voice_preview_requires_local_origin_and_uses_only_conversation_history(bot, monkeypatch):
    from neo_bot import preview

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    classify = AsyncMock(return_value={"status": "ok", "reply": "Oi!"})
    monkeypatch.setattr(preview, "classify", classify)
    history = [{"id": str(uuid4()), "author": "user", "text": "Mensagem anterior"}]
    with TestClient(preview.create_preview(), base_url=preview.ORIGIN) as client:
        assert client.get("/").status_code == 200
        data = {"text": "Olá", "history": history}
        assert client.post("/turn", json=data).status_code == 403
        assert client.post("/turn", json=data, headers={"Origin": "https://outside.test"}).status_code == 403
        classify.assert_not_awaited()
        response = client.post("/turn", json=data, headers={"Origin": preview.ORIGIN})
        assert response.json()["reply"] == "Oi!"
    turn = classify.await_args.args[2]
    assert classify.await_args.kwargs["include_reply"] is True
    assert turn.window.items[0].text == "Mensagem anterior"
    assert turn.pks.status == turn.keywords.status == "unavailable"


def test_voice_preview_preserves_long_message_and_its_history(bot, monkeypatch):
    from neo_bot import preview

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    classify = AsyncMock(return_value={"status": "ok", "reply": "Recebi."})
    monkeypatch.setattr(preview, "classify", classify)
    passage = " ".join(f"item-{index}" for index in range(1000))
    with TestClient(preview.create_preview(), base_url=preview.ORIGIN,
                    headers={"Origin": preview.ORIGIN}) as client:
        first = client.post("/turn/stream", json={"text": passage})
        assert json.loads(first.text)["status"] == "ok"
        assert classify.await_args.args[2].text == passage
        assert client.post("/turn/stream", json={"text": "x" * (preview.INPUT_CHARS + 1)}).status_code == 422
        followup = client.post("/turn", json={
            "text": "Qual foi o último registro?",
            "history": [{"id": str(uuid4()), "author": "user", "text": passage}],
        })
        assert followup.json()["status"] == "ok"
        turn = classify.await_args.args[2]
        prompt = bot.prompt_for(turn, prompt_bytes=preview.GENERATION_OPTIONS["prompt_bytes"],
                                system_prompt=preview.PREVIEW_SYSTEM)
        assert json.loads(prompt)["fontes"]["window"]["itens"][0]["text"] == passage


def test_voice_preview_persists_browser_and_model_events_under_the_same_turn(bot, monkeypatch, tmp_path):
    from neo_bot import preview

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")

    async def classify(*args, on_trace, on_sentence, **kwargs):
        on_trace("modelo.primeiro_token", elapsed_ms=120)
        await on_sentence("Resposta de teste.")
        return {"status": "ok", "reply": "Resposta de teste."}

    monkeypatch.setattr(preview, "classify", classify)
    path = tmp_path / "preview.ndjson"
    link = {"session_id": str(uuid4()), "turn_id": str(uuid4())}
    batch = {
        "session_id": link["session_id"],
        "events": [{
            "turn_id": link["turn_id"], "event": "stt.final",
            "at_ms": 1000, "clock_ms": 900, "details": {"stt_ms": 130, "asr": "local"},
        }],
    }
    with TestClient(preview.create_preview(path), base_url=preview.ORIGIN) as client:
        assert client.post("/diagnostics/events", json=batch).status_code == 403
        headers = {"Origin": preview.ORIGIN}
        assert client.post("/diagnostics/events", json=batch, headers=headers).status_code == 204
        result = client.post("/turn/stream", json={"text": "Pergunta de teste.", "trace": link}, headers=headers)
        assert result.status_code == 200
        events = client.get("/diagnostics/events").json()["events"]
        assert {row["event"] for row in events} >= {
            "stt.final", "servidor.recebeu", "modelo.primeiro_token", "modelo.primeira_frase", "modelo.fim",
        }
        assert all(row["turn_id"] == link["turn_id"] and row["session_id"] == link["session_id"] for row in events)
    with TestClient(preview.create_preview(path), base_url=preview.ORIGIN) as client:
        assert client.get("/diagnostics/events").json()["events"] == events
    assert "Pergunta de teste." not in path.read_text()
    assert "Resposta de teste." not in path.read_text()


@pytest.mark.asyncio
async def test_core_pks_snapshot_omits_sensitive_fields():
    entity = SimpleNamespace(name="Preferências", sensitivity="private")
    field = SimpleNamespace(id=uuid4(), key="formato", value="tópicos", sensitivity="private")
    secret = SimpleNamespace(id=uuid4(), key="senha", value="valor protegido", sensitivity="private")
    pks = SimpleNamespace(
        retriever=SimpleNamespace(rank_existing_fields=AsyncMock(return_value=[(entity, [secret, field])])),
        context_builder=SimpleNamespace(_format_field_value=lambda _, value: value),
    )
    cfg = ler(ARQUIVO_PADRAO).bot_conversacional.f1
    result = await conversation_shadow._pks(pks, cfg, {"user_id": uuid4(), "text": "Qual formato?"})
    assert [item["text"] for item in result["items"]] == ["Preferências: formato = tópicos"]


@pytest.mark.asyncio
async def test_message_context_uses_persisted_scope_and_reports_sources():
    payload = dict(user_id=uuid4(), conversation_id=uuid4(), turn_id=uuid4(), text="proposta de sexta")
    execute = AsyncMock(return_value=SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: [])))

    @asynccontextmanager
    async def session():
        yield SimpleNamespace(execute=execute)

    snapshot = await conversation_shadow._messages(SimpleNamespace(get_session=session),
                                                     ler(ARQUIVO_PADRAO).bot_conversacional.f1, payload)
    assert snapshot == {"window": {"status": "empty", "items": []}, "keywords": {"status": "empty", "items": []}}
    stmt, args = execute.await_args.args
    assert (args["turn"], args["conversation"], args["owner"]) == (
        payload["turn_id"], payload["conversation_id"], payload["user_id"],
    )
    assert "s.user_id = :owner" in str(stmt)
    assert "m.user_id = :owner" in str(stmt)
