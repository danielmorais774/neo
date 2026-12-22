#!/usr/bin/env python3
"""Replay WAVs anotados via /ws/panel e escreva o diário JSONL da F0."""

import argparse
import asyncio
import hashlib
import json
import math
import os
import re
import sys
import time
import tomllib
import wave
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlencode, urlsplit, urlunsplit
from uuid import uuid4

from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

RATE = 16000
CONFIG = Path(__file__).resolve().parents[2] / "neo-core/config/neo.toml"
SERVICE = Path(__file__).resolve().parents[1] / "service"
TIMINGS = ("endpoint_audio_ms", "end_to_endpoint_ms", "end_to_final_ms", "smart_turn_ms", "stt_ms", "correction_ms")


def words(text):
    return re.findall(r"\w+", text.casefold())


def terms_present(actual, required):
    padded = f" {' '.join(actual)} "
    return all(f" {' '.join(words(term))} " in padded for term in required)


def percentiles(values):
    ordered = sorted(values)
    n = len(ordered)
    if not n:
        return None
    return {"n": n, "p50": ordered[math.ceil(n * .50) - 1], "p95": ordered[math.ceil(n * .95) - 1]}


def load_case(manifest, case):
    file = manifest.parent / case["wav"]
    with wave.open(str(file), "rb") as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, RATE):
            raise ValueError(f"{case['id']}: use WAV PCM int16 mono, 16 kHz.")
        pcm = wav.readframes(wav.getnframes())
    previous_end = 0
    for turn in case["turns"]:
        if not previous_end <= turn["start_ms"] < turn["end_ms"] <= len(pcm) * 500 / RATE or not words(turn["text"]):
            raise ValueError(f"{case['id']}: marque os limites e o texto de cada fala.")
        previous_end = turn["end_ms"]
    return pcm, hashlib.sha256(file.read_bytes()).hexdigest()


def score(events, expected, keep_text):
    coverage = [0] * len(expected)
    for event in events:
        actual = words(event["text"] if keep_text else event.pop("text"))
        start = event["speech_start_sample"] * 1000 / RATE
        end = event["last_speech_sample"] * 1000 / RATE
        matches = [i for i, t in enumerate(expected) if start < t["end_ms"] and end > t["start_ms"]]
        event.update(matches=matches, produced_text=bool(actual))
        if actual:
            for index in matches:
                coverage[index] += 1
        if len(matches) != 1:
            continue
        turn = expected[matches[0]]
        endpoint_audio = event["sample"] * 1000 / RATE
        event["early_close"] = endpoint_audio < turn["end_ms"]
        event["last_word_ok"] = bool(actual) and actual[-1] == words(turn["text"])[-1]
        event["terms_ok"] = terms_present(actual, turn.get("required", []))
        event["verbatim"] = actual == words(turn["text"])
        if event["reason"] != "flush" and not event["early_close"]:
            event["endpoint_audio_ms"] = round(endpoint_audio - turn["end_ms"], 1)
            event["end_to_endpoint_ms"] = round(event["endpoint_ms"] - turn["end_ms"], 1)
            final_metric = "end_to_final_ms" if actual else "end_to_empty_or_error_ms"
            event[final_metric] = round(event["final_ms"] - turn["end_ms"], 1)
    return {"expected_turns": len(coverage), "missing_turns": coverage.count(0),
            "split_turns": sum(count > 1 for count in coverage)}


async def replay(url, key, mode, delay, pcm, cfg, *, require_model, partials):
    query = {"transcribe_only": "1", "bench_turn": mode}
    if not partials:
        query["bench_partials"] = "0"
    if delay is not None:
        query["silence_ms"] = delay
    if mode == "smart_turn":
        query["max_pause_ms"] = cfg["pausa_maxima_ms"]
    target = urlunsplit(url._replace(query=urlencode(query)))
    headers = {"X-API-Key": key} if key else None
    audio = pcm + bytes(RATE * 2 * cfg["cauda_replay_ms"] // 1000)
    frame = RATE * 2 * cfg["quadro_replay_ms"] // 1000
    opened = time.perf_counter()
    async with asyncio.timeout(cfg["timeout_replay_s"]):
        async with connect(target, additional_headers=headers, proxy=None) as ws:
            ready = json.loads(await ws.recv())
            connection_ms = round((time.perf_counter() - opened) * 1000, 1)
            if ready.pop("type", None) != "bench_ready":
                raise ValueError("O Voice não respondeu ao protocolo de bancada.")
            if require_model and ready["turn_detection"] == "smart_turn" and not ready["smart_turn_sha256"]:
                raise ValueError("O Voice não carregou o modelo Smart Turn.")
            began = time.perf_counter()

            async def send():
                for offset in range(0, len(audio), frame):
                    chunk = audio[offset:offset + frame]
                    deadline = began + (offset + len(chunk)) / (2 * RATE)
                    await asyncio.sleep(max(0, deadline - time.perf_counter()))
                    await ws.send(chunk)
                await ws.send("flush_with_ack")

            sender = asyncio.create_task(send())
            events = {}
            partial_count = 0
            try:
                while True:
                    event = json.loads(await ws.recv())
                    elapsed = round((time.perf_counter() - began) * 1000, 1)
                    kind = event.pop("type")
                    if kind == "flush_done":
                        await sender
                        break
                    if kind == "partial":
                        partial_count += 1
                    if kind == "endpoint":
                        events[event["utterance_id"]] = dict(event, endpoint_ms=elapsed)
                    if kind in {"final", "stt_error"}:
                        events[event["utterance_id"]].update(
                            final_ms=elapsed, outcome=event.get("dropped") or kind, text=event.get("text", ""),
                            **{name: event.get(name) for name in (
                                "stt_ms", "stt_cost_usd", "correction_ms", "asr_engine", "asr_model", "asr_provider",
                            )},
                        )
            finally:
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)
    return ready, connection_ms, partial_count, list(events.values())


def summarize(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["requested_profile"], row["scenario"]].append(row)
    for (profile, scenario), group in groups.items():
        turns = [turn for row in group for turn in row["turns"]]
        timing = {}
        for name in TIMINGS:
            stats = percentiles(t[name] for t in turns if t.get(name) is not None)
            if stats:
                timing[name] = stats
        costs = [t["stt_cost_usd"] for t in turns if t["stt_cost_usd"] is not None]
        yield {
            "event": "summary", "requested_profile": profile, "scenario": scenario, "runs": len(group),
            "partials": sum(row["partials"] for row in group),
            **{name: sum(row[name] for row in group) for name in ("expected_turns", "missing_turns", "split_turns")},
            "fused_turns": sum(len(t["matches"]) > 1 for t in turns),
            "unexpected_turns": sum(not t["matches"] and t["produced_text"] for t in turns),
            "early_closes": sum(t.get("early_close", False) for t in turns),
            "flush_closes": sum(t["reason"] == "flush" for t in turns),
            "fallback_closes": sum(t["reason"] == "silence_fallback" for t in turns),
            "last_word_losses": sum(t.get("last_word_ok") is False for t in turns),
            "required_term_losses": sum(t.get("terms_ok") is False for t in turns),
            "stt_errors": sum(t["outcome"] == "stt_error" for t in turns), "timing_ms": timing,
            "stt_cost_usd": sum(costs) if costs else None, "stt_cost_n": len(costs),
        }


async def run(args):
    url = urlsplit(args.url)
    if url.scheme not in {"ws", "wss"} or not url.hostname or url.username or url.query or url.fragment:
        raise ValueError("Informe a URL de /ws/panel sem credenciais nem parâmetros.")
    with CONFIG.open("rb") as file:
        cfg = tomllib.load(file)["bot_conversacional"]["f0"]
    profiles = [("current", None), ("silence", cfg["silencio_base_ms"])]
    if not args.baseline_only:
        profiles.extend(("smart_turn", delay) for delay in cfg["smart_turn_ms"])
    cases = json.loads(args.manifest.read_text(encoding="utf-8"))
    if not cases or len({case["id"] for case in cases}) != len(cases):
        raise ValueError("O manifesto precisa ter casos com IDs únicos.")
    rows = []
    for case_index, case in enumerate(cases):
        pcm, digest = load_case(args.manifest, case)
        for repetition in range(args.repeat):
            offset = (case_index + repetition) % len(profiles)
            for mode, delay in profiles[offset:] + profiles[:offset]:
                ready, connection_ms, partial_count, turns = await replay(
                    url, os.environ.get("NEO_STT_APIKEY"), mode, delay, pcm, cfg,
                    require_model=not args.allow_fallback, partials=not args.without_partials,
                )
                summary = score(turns, case["turns"], args.keep_text)
                row = dict(event="replay", trace_id=uuid4().hex, case=case["id"], scenario=case["scenario"],
                           site=args.site, surface="ws-panel-replay", transport=url.scheme, profile=ready,
                           requested_profile=f"{mode}-{delay}" if delay is not None else mode,
                           repetition=repetition + 1, audio_sha256=digest, connect_and_ready_ms=connection_ms,
                           partials=partial_count, turns=turns, **summary)
                rows.append(row)
                print(json.dumps(row, ensure_ascii=False), flush=True)
    for summary in summarize(rows):
        print(json.dumps(summary, ensure_ascii=False))


async def phone_incremental(url, token, pcm, cfg):
    headers = {"Authorization": f"Bearer {token}"} if token else None
    frame = RATE * 2 * cfg["quadro_replay_ms"] // 1000
    connected = time.perf_counter()
    async with asyncio.timeout(cfg["timeout_replay_s"]):
        async with connect(f"{url.rstrip('/')}/?sample_rate={RATE}", additional_headers=headers, proxy=None) as ws:
            ready = json.loads(await ws.recv())
            if ready.get("type") != "ready":
                raise ValueError("O motor de STT não confirmou abertura do stream.")
            began = time.perf_counter()
            end_sent = None

            async def send():
                nonlocal end_sent
                for offset in range(0, len(pcm), frame):
                    chunk = pcm[offset:offset + frame]
                    deadline = began + (offset + len(chunk)) / (2 * RATE)
                    await asyncio.sleep(max(0, deadline - time.perf_counter()))
                    await ws.send(chunk)
                end_sent = time.perf_counter()
                await ws.send(json.dumps({"event": "end"}))

            sender = asyncio.create_task(send())
            first_partial = None
            infer_ms = 0
            texts = []
            try:
                while True:
                    event = json.loads(await ws.recv())
                    now = time.perf_counter()
                    kind = event.get("type")
                    text = (event.get("text") or "").strip()
                    if kind == "error":
                        raise ValueError("O motor recusou o replay incremental.")
                    if kind == "partial" and text and first_partial is None:
                        first_partial = round((now - began) * 1000, 1)
                    if kind == "final":
                        if text:
                            texts.append(text)
                        infer_ms += event.get("infer_ms") or 0
                        if event.get("reason") == "end":
                            if end_sent is None:
                                raise ValueError("O motor encerrou antes do marcador de fim.")
                            final_ms = round((now - end_sent) * 1000, 1)
                            return {"text": " ".join(texts), "infer_ms": infer_ms, "final_ms": final_ms,
                                    "first_partial_ms": first_partial,
                                    "connection_ms": round((began - connected) * 1000, 1)}
            finally:
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)


async def compare_phone(args):
    from dotenv import load_dotenv

    load_dotenv(args.env_file)
    url = os.environ.get("NEO_STT_PHONE_URL")
    if not url:
        raise ValueError("Configure NEO_STT_PHONE_URL para comparar o mesmo motor nos dois modos.")
    token = os.environ.get("NEO_STT_PHONE_TOKEN")
    # O lote usa exatamente o cliente de produção do Voice para o mesmo motor.
    sys.path.insert(0, str(SERVICE))
    from stt_ws import transcribe_ws

    with CONFIG.open("rb") as file:
        cfg = tomllib.load(file)["bot_conversacional"]["f0"]
    cases = json.loads(args.manifest.read_text(encoding="utf-8"))
    if not cases or any(len(case["turns"]) != 1 for case in cases):
        raise ValueError("O comparador de STT precisa de WAVs com exatamente uma fala anotada por caso.")
    grouped = defaultdict(list)
    for repetition in range(args.repeat):
        for case in cases:
            pcm, digest = load_case(args.manifest, case)
            turn = case["turns"][0]
            reference = words(turn["text"])
            for mode in (("batch", "incremental") if repetition % 2 == 0 else ("incremental", "batch")):
                if mode == "incremental":
                    result = await phone_incremental(url, token, pcm, cfg)
                else:
                    began = time.perf_counter()
                    result = await transcribe_ws(url, pcm, RATE, token=token, read_timeout=cfg["timeout_replay_s"])
                    result["final_ms"] = round((time.perf_counter() - began) * 1000, 1)
                actual = words(result["text"] if args.keep_text else result.pop("text"))
                row = dict(event="asr_compare", trace_id=uuid4().hex, case=case["id"], site=args.site,
                           audio_sha256=digest, mode=mode, repetition=repetition + 1,
                           verbatim=actual == reference, last_word_ok=bool(actual) and actual[-1] == reference[-1],
                           terms_ok=terms_present(actual, turn.get("required", [])), **result)
                grouped[case["id"], mode].append(row)
                print(json.dumps(row, ensure_ascii=False), flush=True)
    for (case_id, mode), rows in grouped.items():
        print(json.dumps(dict(event="asr_summary", case=case_id, mode=mode, site=args.site, n=len(rows),
                              verbatim=sum(row["verbatim"] for row in rows), terms_ok=sum(row["terms_ok"] for row in rows),
                              final_ms=percentiles(row["final_ms"] for row in rows),
                              first_partial_ms=percentiles(row["first_partial_ms"] for row in rows
                                                           if row.get("first_partial_ms") is not None)),
                         ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--url")
    target.add_argument("--phone-compare", action="store_true", help="Compara lote e incremental no STT do celular.")
    parser.add_argument("--env-file", type=Path, default=SERVICE / ".env", help="Configuração do motor do celular.")
    parser.add_argument("--site", required=True, help="Rótulo do host e percurso.")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--baseline-only", action="store_true")
    parser.add_argument("--without-partials", action="store_true", help="Mede o STT sem pedidos de legenda parcial.")
    parser.add_argument("--allow-fallback", action="store_true")
    parser.add_argument("--keep-text", action="store_true")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat deve ser positivo")
    try:
        asyncio.run(compare_phone(args) if args.phone_compare else run(args))
    except (ValueError, KeyError, OSError, WebSocketException, RuntimeError) as exc:
        print(f"Replay interrompido ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
