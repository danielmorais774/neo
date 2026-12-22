"""Render avatars from the account's own File Store."""
import asyncio
import base64
from io import BytesIO
from uuid import UUID

from PIL import Image, ImageOps

from core.files.store import FileStoreError
from shared.ajustes import ajustes


async def load_avatar(file_store, owner: UUID, file_id: UUID) -> str:
    entry = await file_store.get(file_id)
    limits = ajustes().crew
    if (
        entry is None or entry.user_id != owner or entry.status != "available"
        or entry.size_bytes > limits.bot_avatar_max_bytes or not entry.sha256
    ):
        raise ValueError(f"Escolha uma imagem disponível da sua conta com até {limits.bot_avatar_max_bytes:,} bytes.")
    try:
        return await asyncio.to_thread(
            _render, file_store.blob_path(entry.sha256), limits.bot_avatar_max_side, limits.bot_avatar_render_side,
        )
    except (OSError, ValueError, FileStoreError, Image.DecompressionBombError) as exc:
        raise ValueError(f"Escolha uma imagem PNG, JPEG ou WebP de até {limits.bot_avatar_max_side:,} pixels por lado.") from exc


def _render(path, max_side, render_side) -> str:
    with Image.open(path, formats=["PNG", "JPEG", "WEBP"]) as image:
        if max(image.size) > max_side:
            raise ValueError("Imagem acima do limite")
        avatar = ImageOps.fit(ImageOps.exif_transpose(image).convert("RGBA"), (render_side, render_side))
        data = BytesIO()
        avatar.save(data, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(data.getvalue()).decode("ascii")
