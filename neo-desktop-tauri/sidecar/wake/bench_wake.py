#!/usr/bin/env python3
"""Measure the local acoustic detector on WAVs, using the live thresholds and debounce."""

import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import wave

from neo_wake_capture import FRAME, SAMPLE_RATE, WakeTrigger, limit_onnx_threads
from neo_wake_oww import load_openwakeword
from neo_wake_livekit import load_livekit

import numpy as np


def inputs(args):
    for path in args.positive:
        yield "chamada", path
    for path in args.negative:
        if path.is_dir():
            for wav in sorted(path.rglob("*.wav")):
                yield "ambiente", wav
        else:
            yield "ambiente", path
    for manifest in args.manifest:
        data = json.loads(manifest.read_text())
        if data.get("destination") != args.split:
            raise ValueError(f"{manifest}: destino diferente de {args.split}")
        for sample in data["samples"]:
            category = sample["category"]
            if args.engine == "openwakeword":
                if category == "chamada":
                    continue
                if sample["text"].strip().casefold() == "ei neo":
                    category = "chamada"
            yield category, manifest.parent / sample["file"]


def replay(path, predict, reset, threshold, cooldown, frames, reset_on_detection):
    reset()
    gate = WakeTrigger(threshold, cooldown, frames)
    count = 0
    peak = 0.0
    with wave.open(str(path), "rb") as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, SAMPLE_RATE):
            raise ValueError(f"{path}: esperado WAV PCM 16-bit mono a 16 kHz")
        samples = 0
        while chunk := wav.readframes(FRAME):
            frame = np.frombuffer(chunk, dtype="<i2")
            samples += len(frame)
            if len(frame) < FRAME:
                frame = np.pad(frame, (0, FRAME - len(frame)))
            score = predict(frame)
            peak = max(peak, score)
            if gate.observe(score, samples / SAMPLE_RATE):
                count += 1
                if reset_on_detection:
                    reset()
    return samples / SAMPLE_RATE, count, peak


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", default="livekit", choices=["livekit", "openwakeword"])
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--threshold", type=float, nargs="+", required=True)
    parser.add_argument("--cooldown-ms", type=int, default=3000)
    parser.add_argument("--frames", type=int, default=1)
    parser.add_argument("--split", choices=["calibracao", "validacao"], required=True)
    parser.add_argument("--manifest", type=Path, nargs="+", default=[])
    parser.add_argument("--positive", type=Path, nargs="+", default=[])
    parser.add_argument("--negative", type=Path, nargs="+", default=[])
    args = parser.parse_args()
    files = list(inputs(args))
    if not files:
        parser.error("informe manifestos do painel ou WAVs")
    if len({path.resolve() for _, path in files}) != len(files):
        parser.error("há WAVs repetidos na seleção")
    if not all(0.01 <= threshold <= 1 for threshold in args.threshold):
        parser.error("os limiares precisam estar entre 0,01 e 1")
    if args.cooldown_ms < 0 or args.frames < 1:
        parser.error("cooldown ou quantidade de passos inválida")
    if args.engine == "livekit" and args.frames != 1:
        parser.error("o piloto LiveKit usa um cruzamento de limiar")
    loader = load_livekit if args.engine == "livekit" else load_openwakeword
    if args.engine == "openwakeword":
        limit_onnx_threads()
    _, predict, reset = loader(str(args.model))
    result = {"engine": args.engine, "model_sha256": sha256(args.model.read_bytes()).hexdigest(),
              "split": args.split, "cooldown_ms": args.cooldown_ms, "frames": args.frames, "runs": []}
    for threshold in args.threshold:
        groups = defaultdict(lambda: {"clips": 0, "with_detection": 0, "detections": 0, "seconds": 0.0})
        matches = []
        for category, path in files:
            seconds, count, peak = replay(path, predict, reset, threshold, args.cooldown_ms / 1000,
                                          args.frames, args.engine == "livekit")
            totals = groups[category]
            totals["clips"] += 1
            totals["with_detection"] += bool(count)
            totals["detections"] += count
            totals["seconds"] += seconds
            if count or category == "chamada":
                matches.append({"file": path.name, "category": category, "detections": count, "peak": peak})
        positive = groups.get("chamada")
        background = groups.get("ambiente")
        result["runs"].append({
            "threshold": threshold, "groups": groups,
            "recall": positive["with_detection"] / positive["clips"] if positive else None,
            "background_false_alarms_per_hour": (
                background["detections"] * 3600 / background["seconds"]
                if background and background["seconds"] else None
            ),
            "matches": matches,
        })
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
