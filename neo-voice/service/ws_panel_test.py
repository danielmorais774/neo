"""Replay de WAV pelo mesmo WebSocket do Desktop, sem criar turnos no Core."""

import argparse
import asyncio
import json
import os
import time
from urllib.parse import parse_qsl, urlencode, urlsplit

import numpy as np
import soundfile as sf
import websockets

SAMPLE_RATE = 16000
CHUNK = SAMPLE_RATE // 10


def load_pcm16(path):
    data, rate = sf.read(path, dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    if not len(mono):
        raise ValueError("WAV vazio")
    if rate != SAMPLE_RATE:
        steps = np.arange(round(len(mono) * SAMPLE_RATE / rate)) * rate / SAMPLE_RATE
        mono = np.interp(steps, np.arange(len(mono)), mono)
    return (np.clip(mono, -1, 1) * 32767).astype("<i2")


def transcription_url(url):
    parts = urlsplit(url)
    params = dict(parse_qsl(parts.query))
    params["transcribe_only"] = "1"
    if key := os.environ.get("NEO_STT_APIKEY"):
        params["api_key"] = key
    return parts._replace(query=urlencode(params)).geturl()


async def replay(args):
    pcm = load_pcm16(args.wav)
    # Suficiente para testar abertura e fechamento naturais com a pausa máxima padrão.
    silence = np.zeros(round(SAMPLE_RATE * args.tail), dtype="<i2")
    capture = np.concatenate([pcm, silence])
    finals = 0
    errors = 0
    first_partial = None
    async with websockets.connect(transcription_url(args.url)) as ws:
        started = time.monotonic()
        async def receive():
            nonlocal finals, errors, first_partial
            async for packet in ws:
                event = json.loads(packet)
                event["replay_ms"] = round((time.monotonic() - started) * 1000)
                if event["type"] == "partial" and first_partial is None:
                    first_partial = event["replay_ms"]
                if event["type"] == "final" and event.get("text", "").strip():
                    finals += 1
                if event["type"] == "stt_error":
                    errors += 1
                print(json.dumps(event, ensure_ascii=False), flush=True)

        receiver = asyncio.create_task(receive())
        try:
            for offset in range(0, len(capture), CHUNK):
                await ws.send(capture[offset:offset + CHUNK].tobytes())
                target = started + (offset + CHUNK) / SAMPLE_RATE
                await asyncio.sleep(max(0, target - time.monotonic()))
            if args.flush:
                await ws.send("flush")
            # Continua ouvindo após o primeiro final, inclusive para detectar duplicatas.
            done, _ = await asyncio.wait({receiver}, timeout=args.wait)
            if done:
                receiver.result()
        finally:
            receiver.cancel()
            await asyncio.gather(receiver, return_exceptions=True)
    print(json.dumps({"finals": finals, "errors": errors, "first_partial_ms": first_partial}))
    return 0 if finals == args.expect and not errors else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav")
    parser.add_argument("url", nargs="?", default="ws://127.0.0.1:5002/ws/panel")
    parser.add_argument("--expect", type=int, default=1, help="quantidade esperada de finais com texto")
    parser.add_argument("--tail", type=float, default=2.0, help="segundos de silêncio após o arquivo")
    parser.add_argument("--wait", type=float, default=6.0, help="segundos para coletar finais após a captura")
    parser.add_argument("--flush", action="store_true", help="enviar fechamento manual após o áudio")
    raise SystemExit(asyncio.run(replay(parser.parse_args())))


if __name__ == "__main__":
    main()
