#!/usr/bin/env python3
"""Meça o player da notch com uma fixture PCM local ou com o Voice existente."""

import argparse
import asyncio
import json
import sys
import wave
from pathlib import Path

from websockets.asyncio.server import serve

from bench_live_turns import percentiles


async def measure(args, url):
    trials = []
    for n in range(1, args.repeat + 1):
        process = await asyncio.create_subprocess_exec(
            str(args.native.resolve()), "--bench-playback", url, args.backend, args.text, str(args.gain),
            stdout=asyncio.subprocess.PIPE,
        )
        try:
            stdout, _ = await asyncio.wait_for(process.communicate(), timeout=35)
        except TimeoutError:
            process.kill()
            await process.wait()
            stdout = b""
        events = [json.loads(line) for line in stdout.splitlines()]
        for event in events:
            print(json.dumps(event, ensure_ascii=False), flush=True)
        stages = {event["stage"]: event for event in events if event.get("type") == "notch_live_bench"}
        if process.returncode or "tts_first_render" not in stages:
            print(json.dumps(dict(event="playback_trial", n=n, status="no_render", exit=process.returncode)), flush=True)
            continue
        requested = stages["tts_requested"]["mac_uptime_ms"]
        queued = stages["tts_first_pcm_queued"]["mac_uptime_ms"]
        rendered = stages["tts_first_render"]["render_uptime_ms"]
        metadata = stages.get("tts_first_chunk_metadata", {})
        trial = dict(event="playback_trial", n=n, status="ok", source=metadata.get("source"),
                     server_first_pcm_ms=metadata.get("first_ms"), request_to_pcm_ms=round(queued - requested, 1),
                     pcm_to_render_ms=round(rendered - queued, 1), request_to_render_ms=round(rendered - requested, 1))
        trials.append(trial)
        print(json.dumps(trial), flush=True)
    stages = ("server_first_pcm_ms", "request_to_pcm_ms", "pcm_to_render_ms", "request_to_render_ms")
    print(json.dumps(dict(event="playback_summary", n=args.repeat, rendered=len(trials), **{
        field: percentiles(t[field] for t in trials if t[field] is not None) for field in stages
    })))
    return len(trials) == args.repeat


async def run(args):
    if args.url:
        return await measure(args, args.url)
    with wave.open(str(args.wav), "rb") as wav:
        if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
            raise ValueError("Use WAV PCM int16 mono para a fixture de playback.")
        rate = wav.getframerate()
        pcm = bytes(rate * 2 // 10) + wav.readframes(wav.getnframes())
    chunk = (rate // 20) * 2

    async def handle(ws):
        await ws.recv()
        await ws.send(json.dumps({"type": "start", "sr": rate}))
        await ws.send(json.dumps({"type": "chunk", "sr": rate, "idx": 0, "source": "fixture"}))
        for start in range(0, len(pcm), chunk):
            await ws.send(pcm[start:start + chunk])
            await asyncio.sleep(.025)
        await ws.send(json.dumps({"type": "done"}))

    async with serve(handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        return await measure(args, f"ws://127.0.0.1:{port}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("native", type=Path, help="Binário Swift compilado com NEO_NOTCH_PLAYBACK_BENCH.")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--wav", type=Path)
    target.add_argument("--url", help="URL base do Voice, sem /ws/tts.")
    parser.add_argument("--backend", default="coqui")
    parser.add_argument("--text", default="O prazo da proposta termina na sexta.")
    parser.add_argument("--gain", type=float, default=.075)
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    if args.repeat < 1 or not 0 < args.gain <= 1:
        parser.error("Use --repeat positivo e --gain entre 0 e 1, excluindo zero.")
    try:
        return 0 if asyncio.run(run(args)) else 1
    except (ValueError, OSError, wave.Error) as exc:
        print(f"Falha no replay do player ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
