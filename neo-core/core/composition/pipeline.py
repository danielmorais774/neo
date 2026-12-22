"""Executa o contrato e valida os bytes antes de solicitar publicação."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from hashlib import sha256
from time import perf_counter

from PIL import Image

from .collect import collect
from .contract import Contract
from .png import Asset, CompositionError, Receipt, _apply, encode, render, slots, validate


@dataclass(frozen=True)
class Output:
    result: dict
    data: bytes | None


def _compose(contract, assets, cfg, operation_id, version):
    canvas, placements = render(contract, assets, max_pixels=cfg.max_pixels)
    png = encode(canvas)
    receipt = Receipt(
        operation_id=str(operation_id), version=version, sha256=sha256(png).hexdigest(),
        width=canvas.width, height=canvas.height, placements=placements,
    )
    validate(
        png, receipt, contract, assets, operation_id=str(operation_id), version=version,
        max_bytes=cfg.max_png_bytes, max_pixels=cfg.max_pixels,
    )
    return png, receipt


async def execute(contract: Contract, cfg, acquire, *, operation_id, version: int) -> Output:
    start = perf_counter()
    attempts = 0
    positions = slots(contract, max_pixels=cfg.max_pixels)

    def visible(item_id: str, asset: Asset):
        left, top, right, bottom = positions[item_id]
        cell = Image.new("RGBA", (right - left, bottom - top), contract.layout.background)
        _apply(cell, asset, (0, 0, cell.width, cell.height), item_id)

    async def counted(item, source):
        nonlocal attempts
        attempts += 1
        return await acquire(item, source)

    assets, failures = await collect(contract, cfg, counted, visible)
    collected = perf_counter()
    present = [item.name for item in contract.items if item.id in assets]
    missing = [item.name for item in contract.items if item.id not in assets]
    result = {
        "state": "blocked", "present": present, "missing": missing,
        "failures": {key: codes for key, codes in failures.items() if codes},
        "attempts": attempts,
        "collection_ms": round((collected - start) * 1000, 1),
    }
    if not assets:
        return Output(result, None)
    try:
        png, receipt = await asyncio.to_thread(_compose, contract, assets, cfg, operation_id, version)
    except CompositionError as exc:
        return Output({**result, "reason": exc.code}, None)
    result.update(
        state=("partial" if missing else "complete"),
        receipt=receipt.model_dump(mode="json"),
        render_ms=round((perf_counter() - collected) * 1000, 1),
    )
    return Output(result, png if not missing or contract.allow_partial else None)
