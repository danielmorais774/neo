"""file_olhar — o cérebro só lê texto; a página renderizada vai para o modelo de visão.

Na session-20cb02b6 o Neo conferiu o .docx por texto extraído e entregou sem ver que
o logo do cabeçalho tinha sumido. A tool tem de: ler só dentro do /workspace, só
imagem, mandar a imagem de fato ao modelo de visão e devolver texto.
"""

from __future__ import annotations

import base64
import random
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image

from db.models.stored_file import StoredFile

from core.files.executor import FilesExecutor
from core.files.store import FileStoreError
from shared.types import MessageRole


class _Store:
    def __init__(self, raiz: Path) -> None:
        self.raiz = raiz
        self.catalogo: dict[str, StoredFile] = {}

    async def get(self, file_id: str):
        return self.catalogo.get(file_id)

    def blob_path(self, sha: str) -> Path:
        return self.raiz / sha

    def resolve_workspace_path(self, path: str) -> Path:
        alvo = (self.raiz / path.removeprefix("/workspace/")).resolve()
        if self.raiz.resolve() not in alvo.parents:
            raise FileStoreError("bad_path", f"caminho fora do workspace: {path!r}")
        return alvo


class _Resp:
    def __init__(self, texto: str) -> None:
        self.texto = texto

    def get_content(self) -> str:
        return self.texto


class _Provider:
    def __init__(self, texto: str) -> None:
        self.texto = texto
        self.chamadas: list[dict] = []

    async def complete(self, **kw):
        self.chamadas.append(kw)
        return _Resp(self.texto)


class _LLM:
    def __init__(self, provider: _Provider) -> None:
        self.provider = provider
        self.modelos: list[str] = []

    def get_provider_for_model(self, modelo: str):
        self.modelos.append(modelo)
        return self.provider


def _pagina(raiz: Path, nome: str = "pagina-1.png") -> str:
    (raiz / "files").mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (15, 15), "white").save(raiz / "files" / nome)
    return f"/workspace/files/{nome}"


@pytest.mark.asyncio
async def test_manda_a_pagina_ao_modelo_de_visao_e_devolve_o_que_ele_viu(tmp_path):
    provider = _Provider("1) logo no topo. 2) Acadêmico: Maria Souza Lima; R.A.: VAZIO.")
    llm = _LLM(provider)
    ex = FilesExecutor(_Store(tmp_path), llm=llm)

    r = await ex.execute("file_olhar", {"imagens": [_pagina(tmp_path)], "pergunta": "o R.A. está preenchido?"})

    assert r["ok"] and "R.A.: VAZIO" in r["o_que_se_ve"]
    chamada = provider.chamadas[0]
    usuario = chamada["messages"][1]
    assert usuario.role == MessageRole.USER and usuario.content == "o R.A. está preenchido?"
    assert usuario.images[0].startswith("data:image/png;base64,")
    assert chamada["disable_thinking"] is True and chamada["model"] == llm.modelos[0]


@pytest.mark.asyncio
async def test_recusa_fora_do_workspace_e_o_que_nao_e_imagem(tmp_path):
    ex = FilesExecutor(_Store(tmp_path), llm=_LLM(_Provider("x")))
    fora = await ex.execute("file_olhar", {"imagens": ["/workspace/../etc/passwd.png"], "pergunta": "?"})
    assert fora["error"] == "bad_path"

    (tmp_path / "files").mkdir(parents=True, exist_ok=True)
    (tmp_path / "files" / "saida.docx").write_bytes(b"PK")
    docx = await ex.execute("file_olhar", {"imagens": ["/workspace/files/saida.docx"], "pergunta": "?"})
    assert docx["error"] == "bad_format" and "renderize" in docx["message"]


@pytest.mark.asyncio
async def test_sem_llm_ou_resposta_vazia_diz_por_que(tmp_path):
    sem = await FilesExecutor(_Store(tmp_path)).execute("file_olhar", {"imagens": ["x.png"], "pergunta": "?"})
    assert sem["error"] == "sem_visao"
    vazia = await FilesExecutor(_Store(tmp_path), llm=_LLM(_Provider(""))).execute(
        "file_olhar", {"imagens": [_pagina(tmp_path)], "pergunta": "?"}
    )
    assert vazia["error"] == "visao_vazia"


@pytest.mark.asyncio
async def test_no_maximo_quatro_imagens_por_chamada(tmp_path):
    provider = _Provider("ok")
    ex = FilesExecutor(_Store(tmp_path), llm=_LLM(provider))
    caminhos = [_pagina(tmp_path, f"pagina-{i}.png") for i in range(6)]
    r = await ex.execute("file_olhar", {"imagens": caminhos, "pergunta": "?"})
    assert r["imagens"] == 4
    assert len(provider.chamadas) == 4
    assert all(len(c["messages"][1].images) == 1 for c in provider.chamadas)
    assert [erro["path"] for erro in r["falhas"]] == caminhos[4:]


@pytest.mark.asyncio
async def test_anexos_com_foto_grande_e_foto_corrompida(tmp_path):
    provider = _Provider("texto lido")
    store = _Store(tmp_path)
    ex = FilesExecutor(store, llm=_LLM(provider))
    dono = uuid4()
    ex.set_context(user_id=dono)

    ids = []
    for i in range(4):
        entrada = StoredFile(
            user_id=dono, origin="upload-desktop", name=f"{i}.png", mime="image/png",
            sha256=str(i) * 64, size_bytes=0,
        )
        file_id = str(entrada.id)
        ids.append(file_id)
        store.catalogo[file_id] = entrada
        blob = store.blob_path(entrada.sha256)
        if i == 3:
            foto = Image.frombytes("RGB", (1600, 1000), random.Random(19).randbytes(1600 * 1000 * 3))
        else:
            foto = Image.new("RGB", (35, 20), "white")
        foto.save(blob, format="PNG")
    assert blob.stat().st_size > 4 * 1024 * 1024

    todas = await ex.execute("file_olhar", {"file_id": ids[0], "file_ids": ids[1:], "pergunta": "Leia."})
    assert todas["ok"]
    assert [a["file_id"] for a in todas["arquivos"]] == ids
    grande = next(c["messages"][1].images[0] for c in provider.chamadas
                  if c["messages"][1].images[0].startswith("data:image/jpeg"))
    assert len(base64.b64decode(grande.split(",", 1)[1])) < 4 * 1024 * 1024

    store.blob_path(store.catalogo[ids[1]].sha256).write_bytes(b"imagem corrompida")
    parcial = await ex.execute("file_olhar", {"file_ids": ids, "pergunta": "Leia."})
    assert not parcial["ok"]
    assert [a["file_id"] for a in parcial["arquivos"]] == [ids[0], *ids[2:]]
    assert [(e["file_id"], e["error"]) for e in parcial["falhas"]] == [(ids[1], "bad_format")]

    ex.set_context(user_id=uuid4())
    alheia = await ex.execute("file_olhar", {"file_id": ids[0], "pergunta": "Leia."})
    assert alheia["error"] == "not_found"
    assert not alheia["arquivos"]
