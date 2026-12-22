"""Replay offline da falha. O renderizador antigo reproduz os passos do script
gerado no incidente. A publicação passa pela tool de arquivos do core."""
import io
import json
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
from uuid import uuid4

import pytest
from PIL import Image, ImageDraw

from core.files.executor import FilesExecutor


CASE = json.loads(
    (Path(__file__).parents[1] / "replay/composition/clubes-2025.json").read_text()
)


@pytest.mark.asyncio
async def test_replay_publicacao_anterior(capsys):
    started = perf_counter()
    approved = CASE["approved"]
    canvas = Image.new("RGB", (1500, 650), "white")
    draw = ImageDraw.Draw(canvas)
    downloads = 0
    for index, entity in enumerate(approved):
        downloads += 1
        response = CASE["thumbnail_responses"][entity]
        assert response["http"] == 200
        if response["thumbnail"]:
            draw.rectangle((500 * index + 100, 150, 500 * index + 400, 450), fill="green")
    render = perf_counter()
    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG")
    png = buffer.getvalue()
    path = "/workspace/escudos.png"

    class Catalog:
        async def harvest(self, actual_path, **kwargs):
            assert actual_path == path
            return SimpleNamespace(id=uuid4(), name="escudos.png", size_bytes=len(png), retention="perm")

    receipt = await FilesExecutor(Catalog()).execute("file_save", {"path": path})
    assert receipt["file_id"]
    with Image.open(io.BytesIO(png)) as output:
        filled = [
            len(output.crop((x, 0, x + 500, 650)).getcolors()) > 1
            for x in range(0, 1500, 500)
        ]
    assert filled == [False, True, False]
    with capsys.disabled():
        print(
            f"Replay legado: publicado, cobertura={sum(filled)}/{len(approved)}, "
            f"downloads sintéticos={downloads}, publicações=1, "
            f"coleta simulada+render={(render-started)*1000:.1f} ms, "
            f"encode+publicação+inspeção={(perf_counter()-render)*1000:.1f} ms"
        )


def test_replay_separa_selecao_da_lista_aprovada():
    entries = CASE["edition_entries"]
    selected = [entity for entity, country in entries if country in CASE["countries"]]
    empty = [country for country in CASE["countries"] if all(row[1] != country for row in entries)]
    assert selected == CASE["expected_selection"]
    assert empty == CASE["expected_empty_countries"]
    assert set(selected).difference(CASE["approved"]) == {"botafogo", "flamengo", "palmeiras"}
