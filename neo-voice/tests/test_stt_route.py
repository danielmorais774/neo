"""Roteamento do STT: a tabela do monitor e o cliente WebSocket do celular.

Rodar:  python3 -m pytest neo-voice/tests/test_stt_route.py -q
"""
import asyncio
import json
import os
import sys

import httpx
import pytest
from websockets.asyncio.server import serve

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "service"))

from engine_monitor import DOWN, UP, EngineHealthMonitor, EngineState  # noqa: E402
from stt_ws import transcribe_ws  # noqa: E402


def _monitor(handler):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    engines = [EngineState("pc", "http://pc:5005", "stt"),
               EngineState("phone", "ws://phone:5007", "stt")]
    return EngineHealthMonitor(client, engines, interval=60, fail_threshold=2)


def test_tabela_pronta_na_primeira_varredura():
    seen = []

    def handler(req):
        seen.append(str(req.url))
        if req.url.host == "pc":
            raise httpx.ConnectTimeout("pc desligado")
        return httpx.Response(200, json={"status": "ok"})

    async def run():
        m = _monitor(handler)
        await m.prime()
        m.start()
        try:
            assert m.status("pc") == DOWN  # nunca respondeu: nao espera o threshold
            assert m.status("phone") == UP
            assert not m.should_try("pc") and m.should_try("phone")
        finally:
            await m.stop()

    asyncio.run(run())
    assert "http://phone:5007/health" in seen  # engine WS: health por HTTP


def test_engine_up_aguenta_um_blip_e_cai_no_segundo():
    alive = {"ok": True}

    def handler(req):
        return httpx.Response(200 if alive["ok"] else 503, json={})

    async def run():
        m = _monitor(handler)
        await m.prime()
        alive["ok"] = False
        await m._sweep()
        assert m.status("pc") == UP
        await m._sweep()
        assert m.status("pc") == DOWN
        alive["ok"] = True
        await m._sweep()
        assert m.status("pc") == UP  # voltou: retoma a prioridade

    asyncio.run(run())


def _ws_call(replies, **kw):
    got = {}

    async def engine(ws):
        got["path"] = ws.request.path
        got["auth"] = ws.request.headers.get("Authorization")
        await ws.send(json.dumps({"type": "ready"}))
        got["pcm"] = await ws.recv()
        got["event"] = json.loads(await ws.recv())["event"]
        for r in replies:
            await ws.send(json.dumps(r))
        await ws.wait_closed()

    async def run():
        async with serve(engine, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            return await transcribe_ws(f"ws://127.0.0.1:{port}", b"\x00\x00" * 16000, 16000, **kw)

    return asyncio.run(run()), got


def test_ws_junta_os_finais_ate_o_end():
    res, got = _ws_call([
        {"type": "partial", "text": "ignorado"},
        {"type": "final", "reason": "max_len", "text": "primeira parte", "infer_ms": 100},
        {"type": "final", "reason": "end", "text": "e a segunda", "infer_ms": 50},
    ], token="segredo")
    assert res["text"] == "primeira parte e a segunda"
    assert res["infer_ms"] == 150 and res["audio_seconds"] == 1.0
    assert got["path"] == "/?sample_rate=16000" and got["auth"] == "Bearer segredo"
    assert got["event"] == "end" and len(got["pcm"]) == 32000


def test_ws_erro_do_engine_levanta():
    with pytest.raises(RuntimeError):
        _ws_call([{"type": "error", "message": "falhou"}])


def test_ws_engine_mudo_estoura_o_prazo():
    with pytest.raises(asyncio.TimeoutError):
        _ws_call([], read_timeout=0.2)
