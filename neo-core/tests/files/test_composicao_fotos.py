"""As fotos que já estão na conversa numa imagem só (session-3cd719f8, 02/12).

"Monta uma imagem com todas elas" depois de 20 fotos entregues: 23 rodadas, as fotos levadas
ao sandbox uma a uma, a busca refeita, uma colagem com 6 das 20 e as vinte soltas na resposta.
Aqui quem junta é o código: a lista vem do livro da busca, e a imagem só sai com todas.
"""
from __future__ import annotations

import io
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from PIL import Image

from core.composition.contract import Contract, Item, Layout
from core.composition.png import TITULO_PX, _celulas, _linhas_do_mosaico, altura_do_mosaico
from core.composition.tools import CompositionToolExecutor, bloco_para_o_cerebro
from core.entrega.turno import ValidationGuard
from core.files.store import FileStore
from core.lote.livro import ENTREGUE, NAO_ENCONTRADO, PENDENTE, Lote
from db.models import ConversationMessage, ConversationSession
from modules.desktop.ai_service import _summarize_tool_call
from shared import ToolCall, ToolResult
from shared.ajustes import Composicao
from test_verified_composition import TestDB, save

CFG = Composicao(enabled=True)
RACAS = ["Vira-lata caramelo", "Shih-tzu", "Poodle", "Lhasa apso", "Pug", "Beagle", "Chihuahua"]


def _foto(i: int, tamanho=(80, 60), *, exif=None) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", tamanho, (40 + 25 * (i % 8), 200 - 20 * (i % 9), (i * 47) % 255)).save(
        buf, format="JPEG", **({"exif": exif} if exif else {}))
    return buf.getvalue()


@pytest_asyncio.fixture
async def env(tmp_path, monkeypatch):
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    db = TestDB(tmp_path / "fotos.db", monkeypatch)
    store = FileStore(db=db, root=str(tmp_path / "blobs"))

    async def sem_quota():
        pass

    monkeypatch.setattr(store, "_assert_quota", sem_quota)
    sessao = await save(db, ConversationSession(user_id=uuid4()))
    jobs: list = []

    async def list_agent_jobs(user_id, limit=50):
        return [j for j in jobs if j.user_id == user_id]

    monkeypatch.setattr(db, "list_agent_jobs", list_agent_jobs, raising=False)
    e = SimpleNamespace(db=db, store=store, sessao=sessao, jobs=jobs)

    async def guardar(i, nome, tamanho=(80, 60), dono=sessao.user_id, exif=None):
        return await store.ingest_bytes(
            _foto(i, tamanho, exif=exif), name=f"{nome}.jpg", mime="image/jpeg", origin="url", retention="perm",
            user_id=dono, session_id=sessao.id,
        )

    async def lote(nomes, *, faltam=(), rodando=(), turno="t1", sessao_id=sessao.id, base=0):
        livro = Lote.de_nomes("imagem", list(nomes))
        for i, item in enumerate(livro.itens):
            if item.nome in rodando:
                continue
            if item.nome in faltam:
                item.estado = NAO_ENCONTRADO
                continue
            # Deitada, em pé e quadrada: o mosaico precisa das três.
            f = await guardar(base + i, item.nome, [(90, 60), (60, 90), (70, 70)][i % 3])
            item.estado, item.resultado = ENTREGUE, {"file_id": str(f.id), "name": f.name}
        assert all(i.estado != PENDENTE for i in livro.itens if i.nome not in rodando)
        jobs.append(SimpleNamespace(
            id=uuid4(), kind="lote", user_id=sessao.user_id, session_id=sessao_id, spec_json={"turn_id": turno},
            created_at=datetime(2026, 12, 2) + timedelta(minutes=len(jobs)), extra_metadata={"lote": livro.to_json()},
        ))
        return livro

    async def chamar(nome="composicao_fotos", texto="monta uma imagem com todas elas", **args):
        turno = await save(db, ConversationMessage(
            session_id=sessao.id, user_id=sessao.user_id, role="user", content=texto))
        ex = CompositionToolExecutor(db=db, store=store, user_id=sessao.user_id, session_id=sessao.id, turn_id=turno.id, cfg=CFG)
        return (await ex.execute_tool_call(ToolCall(name=nome, arguments=args))).result

    async def png(r):
        entrada = await store.get(r["file_id"])
        return Image.open(store.blob_path(entrada.sha256))

    e.guardar, e.lote, e.chamar, e.png = guardar, lote, chamar, png
    return e


@pytest.mark.asyncio
async def test_todas_elas_sai_numa_chamada_com_todas(env):
    await env.lote(RACAS)
    # O modelo preenche todo campo opcional: vazio não pode valer.
    r = await env.chamar(ultima_busca=True, so=[], arquivos=[{"file_id": "", "nome": ""}], colunas=0, largura=0,
                         altura=0, titulo="", fundo="", disposicao="mosaico", sem_rotulos=False, nome_arquivo="")
    assert (r["ok"], r["estado"], r["presentes"], r["faltam"]) == (True, "complete", RACAS, [])
    assert r["name"] == "fotos.png" and len(r["arquivos_usados"]) == len(RACAS)
    assert (await env.png(r)).width == CFG.mosaico_largura
    assert "composicao_ajustar" in await bloco_para_o_cerebro(env.db, env.store, env.sessao.id, env.sessao.user_id)
    entrada = _summarize_tool_call("composicao_fotos", {}, ToolResult(tool_call_id="1", name="composicao_fotos", result=r, execution_time=0.1))
    assert entrada["file_id"] == r["file_id"] and entrada["ok"]


@pytest.mark.asyncio
async def test_as_fotos_soltas_nao_voltam_junto_da_colagem(env):
    from core.lote import recibo

    livro = await env.lote(RACAS)
    guarda = ValidationGuard(3)
    guarda.record("neo_buscar_por_item", SimpleNamespace(error=None, result={"ok": True, "desfecho": recibo.desfecho(livro, "L")}))
    assert guarda.fechar("Pronto.")[0].count("[[IMAGE") == len(RACAS)
    r = await env.chamar(ultima_busca=True)
    guarda.record("composicao_fotos", SimpleNamespace(error=None, result=r))
    texto, _ = guarda.fechar("Pronto.")
    assert texto.count("[[IMAGE") == 1 and r["file_id"] in texto
    # Se ele pediu as duas coisas, o marcador que o modelo escreveu fica.
    solta = f"[[IMAGE:file:{livro.itens[0].resultado['file_id']}|{livro.itens[0].nome}]]"
    assert solta in guarda.fechar(f"Pronto.\n\n{solta}")[0]


def test_zip_das_fotos_nao_as_esconde():
    marcador = "[[IMAGE:file:abc|Pug]]"

    def guarda(saida):
        g = ValidationGuard(3)
        for nome, result in (
            ("neo_buscar_por_item", {"ok": True, "desfecho": {"chave": "l", "partes": [{"texto": marcador}]}}),
            ("file_stage", {"arquivos": [{"file_id": "abc", "path": "/workspace/files/Pug.jpg"}]}),
            ("file_save", {"file_id": "novo", "name": saida}),
        ):
            g.record(nome, SimpleNamespace(error=None, result=result))
        return g.fechar("Pronto.")[0]

    assert marcador in guarda("fotos.zip")
    assert marcador not in guarda("colagem.jpg")


@pytest.mark.asyncio
async def test_so_algumas_e_nome_que_nao_existe_e_recusa(env):
    await env.lote(RACAS, faltam=["Pug"])
    r = await env.chamar(ultima_busca=True, so=["poodle", "shih tzu"])
    assert r["presentes"] == ["Poodle", "Shih-tzu"]
    r = await env.chamar(ultima_busca=True, so=["Poodle", "Pug"])
    assert (r["ok"], r["motivo"]) == (False, "foto_desconhecida") and "Pug" in r["mensagem"] and "Beagle" in r["mensagem"]


@pytest.mark.asyncio
async def test_todas_junta_a_lista_dividida_e_a_retomada(env):
    await env.lote(["Husky"], turno="outro")                                  # outra lista: fica fora
    await env.lote(["Poodle", "Pug"], faltam=["Pug"], turno="t1", base=10)     # a lista passou do teto
    await env.lote(["Beagle"], turno="t1", base=20)                           # e foi dividida no mesmo turno
    await env.lote(["Pug"], turno="t2", base=30)                              # "tenta de novo o que faltou"
    assert (await env.chamar(ultima_busca=True))["presentes"] == ["Poodle", "Pug", "Beagle"]
    # Lista nova que repete um nome que faltou lá atrás não puxa a lista velha.
    await env.lote(["Pug", "Dálmata"], turno="t3", base=40)
    assert (await env.chamar(ultima_busca=True))["presentes"] == ["Pug", "Dálmata"]


@pytest.mark.asyncio
async def test_sem_busca_busca_de_outra_conversa_e_busca_rodando(env):
    assert (await env.chamar(ultima_busca=True))["motivo"] == "sem_busca"
    await env.lote(["Pug"], sessao_id=uuid4())
    assert (await env.chamar(ultima_busca=True))["motivo"] == "sem_busca"
    assert (await env.chamar())["motivo"] == "sem_fotos"
    await env.lote(["Pug", "Beagle"], rodando=["Beagle"], base=3)
    assert (await env.chamar(ultima_busca=True))["motivo"] == "busca_em_andamento"


@pytest.mark.asyncio
async def test_arquivos_avulsos_com_e_sem_nome_e_o_repetido_uma_vez(env):
    a, b = await env.guardar(1, "IMG_0001"), await env.guardar(2, "IMG_0002", dono=None)
    igual = await env.guardar(1, "copia")
    r = await env.chamar(arquivos=[{"file_id": str(a.id), "nome": "Praia"}, {"file_id": str(b.id)},
                                   {"file_id": str(a.id)}, {"file_id": str(igual.id)}])
    assert r["presentes"] == ["Praia", "IMG_0002"] and r["repetidas"] == ["copia"]


@pytest.mark.asyncio
async def test_foto_que_nao_da_recusa_tudo_em_vez_de_sair_com_menos(env):
    a = await env.guardar(1, "boa")
    alheia = await env.guardar(2, "alheia", dono=uuid4())
    texto = await env.store.ingest_bytes(b"nao sou foto", name="nota.txt", mime="text/plain", origin="url",
                                         retention="perm", user_id=env.sessao.user_id, session_id=env.sessao.id)
    for ruim in (str(alheia.id), str(texto.id), str(uuid4()), "file_123"):
        r = await env.chamar(arquivos=[{"file_id": str(a.id)}, {"file_id": ruim}])
        assert (r["ok"], r["motivo"]) == (False, "foto_indisponivel") and "1 de 2" in r["mensagem"]


@pytest.mark.asyncio
async def test_ajustar_o_mosaico_tira_foto_muda_fundo_e_vira_grade(env):
    await env.lote(RACAS)
    primeira = await env.chamar(ultima_busca=True)
    v = await env.chamar("composicao_ajustar", texto="tira o pug e põe fundo preto", remover=["Pug"], fundo="#000000")
    assert v["ok"] and v["layout"]["disposicao"] == "mosaico" and v["layout"]["fundo"] == "#000000"
    r = await env.chamar("composicao_montar")
    assert r["estado"] == "complete" and "Pug" not in r["presentes"] and r["versao_de"] == primeira["file_id"]
    assert (await env.png(r)).convert("RGB").getpixel((2, 2)) == (0, 0, 0)
    v = await env.chamar("composicao_ajustar", disposicao="grade")
    assert v["layout"]["colunas"] == 6 and v["layout"]["largura"] == CFG.default_width and v["layout"]["fundo"] == "#000000"
    assert (await env.chamar("composicao_montar"))["estado"] == "complete"


@pytest.mark.asyncio
async def test_mais_fotos_que_o_teto_de_itens_do_wikidata(env):
    nomes = [f"Estado {i}" for i in range(27)]
    livro = Lote.de_nomes("imagem", nomes)
    for i, item in enumerate(livro.itens):
        f = await env.guardar(i, item.nome, (60 + i, 60))
        item.estado, item.resultado = ENTREGUE, {"file_id": str(f.id)}
    env.jobs.append(SimpleNamespace(id=uuid4(), kind="lote", user_id=env.sessao.user_id, session_id=env.sessao.id,
                                    spec_json={}, created_at=datetime(2026, 12, 2), extra_metadata={"lote": livro.to_json()}))
    r = await env.chamar(ultima_busca=True, sem_rotulos=True)
    assert r["estado"] == "complete" and len(r["presentes"]) == 27 > CFG.max_items


@pytest.mark.asyncio
async def test_foto_de_celular_deitada_no_arquivo_entra_em_pe(env):
    exif = Image.Exif()
    exif[0x0112] = 6
    f = await env.guardar(1, "celular", (4000, 3000), exif=exif)
    r = await env.chamar(arquivos=[{"file_id": str(f.id)}])
    assert r["estado"] == "complete"
    from db.models import ImageComposition

    async with env.db.get_session() as tx:
        from uuid import UUID

        linha = await tx.get(ImageComposition, UUID(r["operation_id"]))
    assert Contract.model_validate(linha.contract).items[0].aspect == pytest.approx(0.75)


# ── a geometria ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("n", [1, 2, 3, 5, 7, 20, 40])
@pytest.mark.parametrize("rotulo", [None, "nome"])
def test_mosaico_cobre_a_largura_sem_sobrepor_nem_cortar(n, rotulo):
    aspectos = [(1.5, 0.67, 1.0, 1.33, 0.75, 2.4)[i % 6] for i in range(n)]
    itens = tuple(Item(id=str(i), name=str(i), caption=rotulo, aspect=a) for i, a in enumerate(aspectos))
    altura = altura_do_mosaico(1800, itens, padding=10, title=True)
    caixas = _celulas(Contract(items=itens, layout=Layout(
        width=1800, height=altura, columns=1, padding=10, title="t", mode="mosaic")))
    assert len(caixas) == n and min(c[0][1] for c in caixas.values()) == TITULO_PX + 10
    linhas: dict[int, list] = {}
    for (caixa, nome), aspecto in zip(caixas.values(), aspectos):
        linhas.setdefault(caixa[3], []).append(caixa)
        assert (nome is None) == (rotulo is None)
        if n > 1:  # a célula tem a proporção da foto: ela aparece inteira e sem tarja
            assert (caixa[2] - caixa[0]) / (caixa[3] - caixa[1]) == pytest.approx(aspecto, rel=0.04)
    for linha in linhas.values():
        linha.sort()
        assert linha[0][0] == 10 and linha[-1][2] == 1790  # sem buraco no fim da última linha
        assert all(a[2] + 20 == b[0] for a, b in zip(linha, linha[1:]))
    assert sum(q for q, _ in _linhas_do_mosaico(aspectos, 1800, 10)) == n


def test_contrato_antigo_continua_valendo():
    antigo = {"items": [{"id": "Q1", "name": "x", "sources": []}], "layout": {"width": 100, "height": 100, "columns": 1}}
    c = Contract.model_validate(antigo)
    assert c.layout.mode == "grid" and c.items[0].aspect is None
