"""Marcador de entrega sem arquivo entregue (session-983aa6ba).

"A grade está pronta: [[IMAGE:file:NA]]": o PNG estava no sandbox e o file_save
nunca rodou. A guarda de alegação confere se o arquivo EXISTE, e existia; o filtro
de saída só reconhecia id com forma de UUID. A classe: marcador que não aponta para
arquivo entregue (placeholder, nome, id inventado, imagem do sandbox não publicada).
No laço, o modelo ganha uma rodada para publicar; na saída, o marcador sai e a
resposta diz que o arquivo não foi entregue (tests/files/test_verified_composition.py).
"""
from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from tests.test_cognitive_fim_das_rodadas import _Executor, _Provider, _Resp, _rodar, _svc
from shared import ToolCall, ToolResult

ENTREGUE = str(uuid4())
ANTIGO = str(uuid4())


class _Catalogo:
    async def get(self, fid):
        return SimpleNamespace(status="available") if fid == ANTIGO else None


@pytest.mark.asyncio
async def test_quais_marcadores_nao_tem_arquivo():
    svc = _svc()
    svc.file_store = _Catalogo()
    files_out = [{"file_id": ENTREGUE, "name": "grade.png", "path": "/workspace/grade.png"}]
    texto = (
        "[[IMAGE:file:NA]] [[IMAGE:file:<file_id>]] "
        f"[[IMAGE:file:{ENTREGUE}|grade]] [[IMAGE:file:{ANTIGO}]] [[IMAGE:file:{uuid4()}]] "
        "[[IMAGE:/workspace/grade.png]] [[IMAGE:/workspace/outra.png]] "
        "[[FILE:/Users/usuario/Downloads/a.pdf]] [[IMAGE:https://exemplo.org/x.png]]"
    )
    ruins = await svc._marcadores_sem_arquivo(texto, files_out)
    assert ruins[:2] == ["[[IMAGE:file:NA]]", "[[IMAGE:file:<file_id>]]"]
    assert len(ruins) == 4 and ruins[-1] == "[[IMAGE:/workspace/outra.png]]"
    assert all(ENTREGUE not in r and ANTIGO not in r for r in ruins)


@pytest.mark.asyncio
async def test_sem_catalogo_uuid_nao_e_acusado():
    svc = _svc()
    assert await svc._marcadores_sem_arquivo(f"[[IMAGE:file:{uuid4()}]]", []) == []
    assert await svc._marcadores_sem_arquivo("[[IMAGE:file:NA]]", []) == ["[[IMAGE:file:NA]]"]


@pytest.mark.asyncio
async def test_laco_da_uma_rodada_para_publicar_o_marcador_sem_arquivo():
    provider = _Provider([
        _Resp(tool_calls=[ToolCall(id="1", name="search_pks", arguments={"query": "grade"})]),
        _Resp(content="A grade está pronta: [[IMAGE:file:NA]]"),
        _Resp(content="Não consegui salvar a grade."),
    ])
    out = await _rodar(_svc(max_rounds=4), provider, _Executor())
    assert out == "Não consegui salvar a grade."
    pedido = provider.rodadas[2][-1].content
    assert pedido.startswith("PARE: sua resposta mostra [[IMAGE:file:NA]]") and "file_save" in pedido


@pytest.mark.asyncio
async def test_id_copiado_errado_e_corrigido_pelo_codigo_sem_rodada_extra():
    """session-9f115264: "7dbf0f0f-…" no lugar de "7dbf0f60-…"."""
    certo = "7dbf0f60-a587-42a9-b189-112c78b98c5e"
    errado = "7dbf0f0f-a587-42a9-b189-112c78b98c5e"

    class _Montagem:
        async def execute_tool_call(self, call):
            return ToolResult(tool_call_id=call.id, name=call.name, execution_time=0.0, result={
                "ok": True, "desfecho": {"chave": "composicao", "partes": [
                    {"texto": "Composição pronta. Os **5 itens** aprovados estão no PNG.", "fatos": ["5"]},
                    {"texto": f"[[IMAGE:file:{certo}]]"}]}})

    svc = _svc(max_rounds=4)
    svc.file_store = _Catalogo()
    provider = _Provider([
        _Resp(tool_calls=[ToolCall(id="1", name="search_pks", arguments={"query": "logos"})]),
        _Resp(content=f"A imagem está pronta, com os cinco logos.\n\n[[IMAGE:file:{errado}]]"),
    ])
    out = await _rodar(svc, provider, _Montagem())
    assert out == f"A imagem está pronta, com os cinco logos.\n\n[[IMAGE:file:{certo}]]"
    assert len(provider.rodadas) == 2


def test_so_id_quase_igual_e_corrigido():
    from core.composition.publication import corrigir_ids_copiados

    outro = str(uuid4())
    texto = f"[[IMAGE:file:{outro}]] [[IMAGE:file:NA]]"
    ruins = [f"[[IMAGE:file:{outro}]]", "[[IMAGE:file:NA]]"]
    assert corrigir_ids_copiados(texto, ruins, [ENTREGUE], 0.85) == (texto, ruins)
    assert corrigir_ids_copiados(texto, ruins, [], 0.85) == (texto, ruins)
