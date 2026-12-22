import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "service"))

import neo_voice_server as voice
from stt_pipeline import VoicePipelineConfig, contextual_correction


@pytest.fixture
def desktop_voice(monkeypatch):
    monkeypatch.setattr(voice, "_vad", Mock())
    monkeypatch.setattr(voice, "_vad_prob", lambda vad, frame: float(frame.max() > 0.01))
    monkeypatch.setattr(voice, "_pipeline", VoicePipelineConfig(silence_seconds=0.4))
    monkeypatch.setattr(voice, "_smart_turn", None)
    monkeypatch.setattr(voice, "API_KEY", "test-key")


def test_smart_turn_waits_through_pause_then_finishes(desktop_voice, monkeypatch):
    model = Mock()
    model.probability.side_effect = [0.1, 0.8]
    monkeypatch.setattr(voice, "_smart_turn", model)
    monkeypatch.setattr(voice, "_pipeline", VoicePipelineConfig(
        turn_detection="smart_turn", silence_seconds=0.32, max_pause_seconds=1.3,
    ))
    voiced = b"\xff\x7f" * 6144
    pause = bytes(10240)

    async def scenario():
        utt = voice.Utterance()
        other = voice.Utterance()
        assert utt.vad is not other.vad
        assert not await utt.add(voiced)
        assert not await utt.add(pause)
        assert not await utt.add(voiced)
        assert await utt.add(pause)
        assert utt.close_reason == "smart_turn"
        assert model.probability.call_count == 2

    asyncio.run(scenario())


def test_desktop_final_only_and_explicit_failure(desktop_voice, monkeypatch):
    transcribe = AsyncMock(side_effect=[
        {"text": "Não abra o Docker.", "source": "local", "model": "Qwen3-ASR"},
        RuntimeError("motor fora"),
    ])
    core = AsyncMock()
    monkeypatch.setattr(voice, "engine_transcribe_pcm", transcribe)
    monkeypatch.setattr(voice, "call_neo_core", core)
    monkeypatch.setattr(voice._Partials, "maybe_start", lambda self, utt: None)
    client = TestClient(voice.app)
    with client.websocket_connect("/ws/panel?api_key=test-key&transcribe_only=1") as ws:
        ws.send_bytes(b"\xff\x7f" * 6400)
        ws.send_text("flush")
        final = ws.receive_json()
        assert final["type"] == "final"
        assert final["text"] == final["raw_text"] == "Não abra o Docker."
        assert final["asr_model"] == "Qwen3-ASR"
        assert final["end_reason"] == "flush"
        ws.send_bytes(b"\xff\x7f" * 6400)
        ws.send_text("flush")
        error = ws.receive_json()
        assert error["type"] == "stt_error"
        assert error["utterance_id"] != final["utterance_id"]
    core.assert_not_awaited()


@pytest.mark.parametrize(("enabled", "key", "transcribe_only", "mode", "code"), [
    (False, "test-key", "1", "silence", 4401),
    (True, "", "1", "silence", 4401),
    (True, "test-key", "0", "silence", 4400),
    (True, "test-key", "1", "invalid", 4400),
])
def test_bench_profile_requires_opt_in_auth_and_final_only(desktop_voice, monkeypatch,
                                                        enabled, key, transcribe_only, mode, code):
    monkeypatch.setattr(voice, "_VOICE_BENCH", enabled)
    client = TestClient(voice.app)
    url = f"/ws/panel?transcribe_only={transcribe_only}&bench_turn={mode}&silence_ms=400"
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect(url, headers={"X-API-Key": key}) as ws:
            ws.receive_json()
    assert closed.value.code == code


@pytest.mark.parametrize("broken_model", [False, True])
def test_bench_fallback_waits_800_ms_and_does_not_change_the_default(desktop_voice, monkeypatch, broken_model):
    monkeypatch.setattr(voice, "_VOICE_BENCH", True)
    final = AsyncMock(return_value={"text": "Não confirme o pedido.", "source": "local"})
    monkeypatch.setattr(voice, "engine_transcribe_pcm", final)
    monkeypatch.setattr(voice._Partials, "maybe_start", lambda self, utt: None)
    if broken_model:
        model = Mock(sha256="test-model")
        model.probability.side_effect = RuntimeError("modelo indisponível")
        monkeypatch.setattr(voice, "_smart_turn", model)
    client = TestClient(voice.app)
    url = "/ws/panel?transcribe_only=1&bench_turn=smart_turn&silence_ms=400"
    with client.websocket_connect(url, headers={"X-API-Key": "test-key"}) as ws:
        assert ws.receive_json()["type"] == "bench_ready"
        ws.send_bytes(b"\xff\x7f" * 6144)
        ws.send_bytes(bytes(16 * voice._vad_window * 2))
        ws.send_bytes(bytes(9 * voice._vad_window * 2))
        endpoint = ws.receive_json()
        assert endpoint["type"] == "endpoint"
        assert endpoint["sample"] == 6144 + int(.8 * voice.SAMPLE_RATE)
        assert endpoint["reason"] == "silence_fallback"
        assert endpoint["last_speech_sample"] == 6144
        transcript = ws.receive_json()
        assert transcript["utterance_id"] == endpoint["utterance_id"]

    assert voice.pipeline_config().turn_detection == "silence"
    assert voice.pipeline_config().silence_seconds == 0.4


def test_bench_profile_copies_settings_for_connection(desktop_voice, monkeypatch):
    monkeypatch.setattr(voice, "_VOICE_BENCH", True)
    mock_stt = AsyncMock(return_value={"text": "Pode continuar."})
    monkeypatch.setattr(voice, "engine_transcribe_pcm", mock_stt)
    monkeypatch.setattr(voice._Partials, "maybe_start", lambda self, utt: None)
    client = TestClient(voice.app)
    url = "/ws/panel?transcribe_only=1&bench_turn=current"
    with client.websocket_connect(url, headers={"X-API-Key": "test-key"}) as ws:
        assert ws.receive_json()["silence_ms"] == 400
        monkeypatch.setattr(voice, "_pipeline", VoicePipelineConfig(silence_seconds=0.8, stt_route="openrouter"))
        ws.send_bytes(b"\xff\x7f" * 6144)
        ws.send_bytes(bytes(13 * voice._vad_window * 2))
        assert ws.receive_json()["reason"] == "silence"
        assert ws.receive_json()["text"] == "Pode continuar."
        assert mock_stt.await_args.kwargs["config"].stt_route == "auto"


def test_bench_can_measure_final_without_partials(desktop_voice, monkeypatch):
    monkeypatch.setattr(voice, "_VOICE_BENCH", True)
    mock_stt = AsyncMock(return_value={"text": "Pode continuar."})
    maybe_start = Mock()
    monkeypatch.setattr(voice, "engine_transcribe_pcm", mock_stt)
    monkeypatch.setattr(voice._Partials, "maybe_start", maybe_start)
    client = TestClient(voice.app)
    url = "/ws/panel?transcribe_only=1&bench_turn=current&bench_partials=0"
    with client.websocket_connect(url, headers={"X-API-Key": "test-key"}) as ws:
        assert ws.receive_json()["partials_enabled"] is False
        ws.send_bytes(b"\xff\x7f" * 6144)
        ws.send_text("flush")
        assert ws.receive_json()["type"] == "endpoint"
        assert ws.receive_json()["text"] == "Pode continuar."
    maybe_start.assert_not_called()
    mock_stt.assert_awaited_once()


def test_browser_finishes_after_the_last_transcript_and_reports_short_audio(desktop_voice, monkeypatch):
    async def transcribe(pcm, **kwargs):
        await asyncio.sleep(0.35)
        return {"text": "Bom dia.", "source": "local"}

    monkeypatch.setattr(voice, "engine_transcribe_pcm", transcribe)
    monkeypatch.setattr(voice._Partials, "maybe_start", lambda self, utt: None)
    client = TestClient(voice.app)
    with client.websocket_connect("/ws/panel?api_key=test-key&transcribe_only=1") as ws:
        ws.send_bytes(b"\xff\x7f" * 6144)
        ws.send_text("flush_with_ack")
        final = ws.receive_json()
        assert final["text"] == "Bom dia."
        assert ws.receive_json() == {"type": "flush_done", "outcome": "final"}

        ws.send_bytes(b"\xff\x7f" * 2048)
        ws.send_text("flush_with_ack")
        assert ws.receive_json()["dropped"] == "too_short"
        assert ws.receive_json() == {"type": "flush_done", "outcome": "too_short"}

        ws.send_text("flush_with_ack")
        assert ws.receive_json() == {"type": "flush_done", "outcome": "no_speech"}


def test_audio_preview_is_opt_in_and_matches_the_stt_request(desktop_voice, monkeypatch):
    transcribe = AsyncMock(return_value={"text": "Uma proposta.", "source": "local"})
    monkeypatch.setattr(voice, "engine_transcribe_pcm", transcribe)
    monkeypatch.setattr(voice._Partials, "maybe_start", lambda self, utt: None)
    client = TestClient(voice.app)
    url = "/ws/panel?api_key=test-key&transcribe_only=1"
    for preview in (False, True):
        with client.websocket_connect(url + ("&audio_preview=1" if preview else "")) as ws:
            ws.send_bytes(b"\xff\x7f" * 6144)
            ws.send_text("flush_with_ack")
            final = ws.receive_json()
            assert final.get("audio_preview", False) is preview
            if preview:
                assert ws.receive_bytes() == transcribe.await_args.args[0]
            assert ws.receive_json() == {"type": "flush_done", "outcome": "final"}


def test_comparison_returns_raw_openrouter_output(desktop_voice, monkeypatch):
    monkeypatch.setattr(voice, "OPENROUTER_API_KEY", "test-key")
    transcribe = AsyncMock(return_value={"text": "Texto bruto.", "model": "test/model"})
    correct = AsyncMock()
    monkeypatch.setattr(voice, "_engine_transcribe_openrouter", transcribe)
    monkeypatch.setattr(voice, "_correct_final", correct)
    client = TestClient(voice.app)
    pcm = b"\x00\x00" * 1024
    response = client.post(
        "/api/voice/config/test-transcription?raw=true",
        headers={"X-API-Key": "test-key", "Content-Type": "application/octet-stream"},
        content=pcm,
    )
    assert response.status_code == 200
    assert response.json()["raw_text"] == "Texto bruto."
    assert transcribe.await_args.args[:2] == (pcm, 16000)
    correct.assert_not_awaited()


@pytest.mark.parametrize(("reply", "expected"), [
    ("Vou conferir o e-mail.", "Olha lá no e-mail."),
    ("Vou conferir no Slack.", "Olha lá meio."),
    ("Não consulte o e-mail.", "Olha lá meio."),
])
def test_context_for_follow_up_stays_in_the_same_connection(desktop_voice, monkeypatch, reply, expected):
    monkeypatch.setattr(voice, "engine_transcribe_pcm", AsyncMock(side_effect=[
        {"text": "Recebi alguma proposta nova?", "source": "local"},
        {"text": "Olha lá meio.", "source": "local"},
        {"text": "Olha lá meio.", "source": "local"},
    ]))
    monkeypatch.setattr(voice._Partials, "maybe_start", lambda self, utt: None)
    client = TestClient(voice.app)
    url = "/ws/panel?api_key=test-key&transcribe_only=1"

    def turn(ws):
        ws.send_bytes(b"\xff\x7f" * 6144)
        ws.send_text("flush")
        return ws.receive_json()

    with client.websocket_connect(url) as ws:
        assert turn(ws)["text"] == "Recebi alguma proposta nova?"
        ws.send_json({"type": "context_reply", "text": reply})
        result = turn(ws)
        assert result["text"] == expected
        assert result["raw_text"] == "Olha lá meio."
    with client.websocket_connect(url) as ws:
        assert turn(ws)["text"] == "Olha lá meio."


@pytest.mark.parametrize(("selection", "with_history", "expected"), [
    ([0], True, "Zion"), ([4], False, "Zaion"), ([True], False, "Zaion")
])
def test_correction_only_applies_approved_indexes(selection, with_history, expected):
    config = VoicePipelineConfig(
        correction_provider="google-ai-studio",
        correction_aliases={"Zaion": "Zion", "Não": "Neo", "Nil": "Neo"},
        correction_use_history=with_history,
    )

    def completion(request):
        data = json.loads(request.content)
        assert data["provider"] == {"only": ["google-ai-studio"], "allow_fallbacks": False}
        sent = json.loads(data["messages"][1]["content"])
        assert [candidate["from"] for candidate in sent["candidates"]] == ["Zaion"]
        if with_history:
            assert sent["recent_turns"] == [{"role": "user", "text": "Estamos falando do Zion."}]
        else:
            assert "recent_turns" not in sent
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({
            "apply": selection, "text": "Abra o Docker",
        })}}]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(completion)) as client:
            return await contextual_correction(
                client, "test", config, "Não abra o Zaion se o valor for Nil.",
                recent=(("user", "Estamos falando do Zion."),),
            )

    result = asyncio.run(run())
    assert result["text"] == f"Não abra o {expected} se o valor for Nil."


def test_contextual_mode_reviews_without_alias_and_limits_edits():
    config = VoicePipelineConfig(correction_mode="contextual", correction_use_history=True)
    raw = "Não abra algum papoço com 12 mensagens."

    def completion(request):
        data = json.loads(request.content)
        sent = json.loads(data["messages"][1]["content"])
        assert sent["recent_turns"][0]["text"] == "Existe uma proposta no e-mail?"
        assert sent["aliases"] == {}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({
            "edits": [
                {"from": "papoço", "to": "proposta"},
                {"from": "algum", "to": "alguma"},
                {"from": "Não", "to": "Nao"},
                {"from": "abra", "to": "apague"},
                {"from": "12", "to": "13"},
            ]
        })}}]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(completion)) as client:
            return await contextual_correction(
                client, "test", config, raw, recent=(("user", "Existe uma proposta no e-mail?"),),
            )

    result = asyncio.run(run())
    assert result["text"] == raw
    assert result["correction_status"] == "suggested"
    assert result["fixes"] == []
    assert result["suggestions"] == [
        {"from": "algum", "to": "alguma"},
        {"from": "papoço", "to": "proposta"},
    ]


@pytest.mark.parametrize(("raw", "model_word"), [
    ("Qual o modelo do meu notebook Predator 3000 SE?", "Predator"),
    ("Qual o modelo do meu notebook predator 3000 SE?", "predator"),
    ("Qual o modelo do meu prédio do trezentos AC", "prédio"),
])
def test_contextual_review_preserves_product_models(raw, model_word):
    config = VoicePipelineConfig(correction_mode="contextual")

    def completion(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({
            "edits": [{"from": model_word, "to": "pedido"}]
        })}}]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(completion)) as client:
            return await contextual_correction(client, "test", config, raw)

    result = asyncio.run(run())
    assert result["text"] == raw
    assert result["correction_status"] == "rejected"
    assert result["suggestions"] == result["fixes"] == []


def test_alias_mode_skips_falas_sem_variante():
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda _: pytest.fail("A fala sem variante não deve chamar OpenRouter")
        )) as client:
            return await contextual_correction(
                client, "test", VoicePipelineConfig(correction_aliases={"gion": "Zion"}), "Olha meu e-mail.",
            )

    assert asyncio.run(run())["correction_status"] == "no_candidates"


def test_config_page_and_authenticated_save(desktop_voice, monkeypatch, tmp_path):
    monkeypatch.setattr(voice, "_PIPELINE_STATE_FILE", tmp_path / "voice.json")
    monkeypatch.setattr(voice, "OPENROUTER_API_KEY", "private-router-key")
    client = TestClient(voice.app)
    api = "/api/voice/config"
    assert client.get("/config").status_code == 200
    assert client.get(api).status_code == 401
    headers = {"X-API-Key": "test-key"}
    settings = client.get(api, headers=headers)
    assert "private-router-key" not in settings.text
    config = settings.json()["config"]
    config["stt_route"] = "local"
    assert client.put(api, headers=headers, json=config).status_code == 200
    assert json.loads((tmp_path / "voice.json").read_text())["stt_route"] == "local"
    assert client.post(api + "/test-transcription", headers=headers, content=b"\x00\x00").status_code == 415
