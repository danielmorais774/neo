"""Job `noticias` de ponta a ponta, com peças falsas (docs/noticias-plan.md §9.6)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from core.jobs import runner_noticias
from core.noticias import cadastros as cad_mod
from core.noticias.coleta import Manchete
from modules.web_search.fetch import FetchedPage
from modules.web_search.vias import Leitura, Veredito

AGORA = datetime.now(timezone.utc)


def _fonte(i, categoria, via="auto", ultima=None, intervalo=20):
    return {"id": str(uuid.UUID(int=i)), "nome": f"Fonte{i}", "categoria": categoria, "url": f"https://f{i}.example",
            "feed_url": "", "acesso_via": via, "intervalo_horas": intervalo, "linha_editorial": "",
            "ultima_analise": ultima.isoformat() if ultima else None, "ativa": True}


class _Cadastros:
    """`Cadastros` em memória, com a mesma regra de fontes devidas."""

    def __init__(self, fontes):
        self.fontes = {f["id"]: f for f in fontes}
        self.resumos: list[dict] = []
        self.marcadas: dict[str, dict] = {}

    async def fontes_devidas(self, categorias, *, forcar, agora):
        out = []
        for f in self.fontes.values():
            if f["categoria"] not in categorias:
                continue
            ultima = cad_mod.quando(f.get("ultima_analise"))
            if forcar or ultima is None or agora - ultima >= timedelta(hours=f["intervalo_horas"]):
                out.append(f)
        return out

    async def marcar_fonte(self, fonte_id, campos):
        self.marcadas[fonte_id] = campos

    async def gravar_resumo(self, campos):
        self.resumos.append(campos)
        return str(len(self.resumos))


class _DB:
    def __init__(self):
        self.updates: list[dict] = []

    async def update_agent_job(self, job_id, **campos):
        self.updates.append(campos)


def _montar(monkeypatch, fontes, *, erro_de=None, lidas=None, topicos=None, store=None):
    cad = _Cadastros(fontes)
    monkeypatch.setattr(cad_mod, "Cadastros", lambda **kw: cad)

    async def coletar(fonte, *, desde, limite, hn_pontos_min=100):
        if erro_de and fonte["id"] in erro_de:
            return [], "ValueError: feed HTTP 403"
        return [Manchete(fonte["id"], fonte["nome"], fonte["categoria"], "", ["Senado aprova ajuste fiscal", "Chip novo da Nvidia", "STF julga dosimetria",
                          "Modelo aberto bate recorde"][int(fonte["id"][-1]) % 4],
                         f"{fonte['url']}/n1", AGORA - timedelta(hours=1))], None

    chamadas_leitura = lidas if lidas is not None else []

    async def ler(url, *, override=None, memoria=None, aj=None):
        chamadas_leitura.append((url, override))
        return Leitura(url, "direto", Veredito("completo", "", 500),
                       FetchedPage(title="t", text="corpo " * 500, truncated=False, url=url), [])

    import core.noticias.coleta as coleta_mod
    import modules.web_search.vias as vias_mod

    monkeypatch.setattr(coleta_mod, "coletar_fonte", coletar)
    monkeypatch.setattr(vias_mod, "ler_artigo", ler)
    monkeypatch.setattr(vias_mod, "MemoriaDeVias", lambda db: None)

    async def completar_factory():
        async def completar(sistema, usuario, max_tokens):
            return json.dumps({"topicos": topicos or [{"titulo": "T", "texto": "Fato.", "falado": "Fato.", "itens": [1]}]})
        return completar

    db = _DB()
    run = runner_noticias.build_noticias_runner(
        db=db, llm_router=None, get_dataset_registry=lambda: object(),
        openrouter_key="k" if store else None, get_file_store=lambda: store,
        completar_factory=completar_factory,
    )
    return run, cad, db, chamadas_leitura


def _job(**spec):
    return SimpleNamespace(id=uuid.uuid4(), user_id=uuid.uuid4(), spec_json=spec, extra_metadata={})


@pytest.mark.asyncio
async def test_intervalo_respeitado_e_forcar(monkeypatch):
    fontes = [_fonte(1, "tecnologia", ultima=AGORA - timedelta(hours=2)), _fonte(2, "tecnologia")]
    run, cad, _, _ = _montar(monkeypatch, fontes)

    await run(_job(categorias=["tecnologia"], origem="pedido"))
    assert set(cad.marcadas) == {fontes[1]["id"]}

    cad.marcadas.clear()
    await run(_job(categorias=["tecnologia"], forcar=True, origem="pedido"))
    assert set(cad.marcadas) == {f["id"] for f in fontes}


@pytest.mark.asyncio
async def test_so_manchete_nao_e_lida(monkeypatch):
    lidas: list = []
    fontes = [_fonte(1, "politica", via="so_manchete"), _fonte(2, "politica")]
    run, cad, _, _ = _montar(monkeypatch, fontes, lidas=lidas)

    await run(_job(categorias=["politica"], origem="pedido"))

    assert [u for u, _ in lidas] == ["https://f2.example/n1"]
    assert len(cad.resumos) == 1 and cad.resumos[0]["categoria"] == "politica"


@pytest.mark.asyncio
async def test_agenda_e_calada_e_pedido_entrega_literal(monkeypatch):
    fontes = [_fonte(1, "tecnologia"), _fonte(2, "ia"), _fonte(3, "politica")]
    run, cad, db, _ = _montar(monkeypatch, fontes)

    t = await run(_job(origem="agenda"))
    assert t["status"] == "completed" and t["notify_policy"] == "silent"
    # 3 categorias → 3 linhas + a edição.
    assert sorted(r["categoria"] for r in cad.resumos) == ["edicao", "ia", "politica", "tecnologia"]

    cad.resumos.clear()
    t = await run(_job(categorias=["ia"], forcar=True, origem="pedido"))
    assert "notify_policy" not in t
    assert t["result_summary"].startswith("## Inteligência artificial")
    meta = [u["extra_metadata"] for u in db.updates if "extra_metadata" in u][-1]
    assert meta["texto_literal"] == t["result_summary"]
    assert [r["categoria"] for r in cad.resumos] == ["ia"]


@pytest.mark.asyncio
async def test_erro_de_coleta_nao_marca_ultima_analise(monkeypatch):
    fontes = [_fonte(1, "politica"), _fonte(2, "politica")]
    run, cad, _, _ = _montar(monkeypatch, fontes, erro_de={fontes[0]["id"]})

    await run(_job(categorias=["politica"], origem="pedido"))

    ruim, boa = cad.marcadas[fontes[0]["id"]], cad.marcadas[fontes[1]["id"]]
    assert "ultima_analise" not in ruim and "403" in ruim["ultima_falha"]
    assert "ultima_analise" in boa and boa["acesso_aprendido"].startswith("direto · completo")
    assert "403" in cad.resumos[0]["fontes_falharam"]


@pytest.mark.asyncio
async def test_sem_fonte_devida(monkeypatch):
    fontes = [_fonte(1, "politica", ultima=AGORA)]
    run, cad, _, _ = _montar(monkeypatch, fontes)
    t = await run(_job(categorias=["politica"], origem="pedido"))
    assert "Nenhuma fonte devida" in t["result_summary"] and cad.resumos == []


@pytest.mark.asyncio
async def test_categoria_sem_nada_novo_ainda_tem_linha_e_a_edicao_sai(monkeypatch):
    """22/11: com fontes lidas de manhã, uma categoria vazia sumia e a edição do dia
    não saía — o 'me fala o resumo' não achava o que entregar."""
    fontes = [_fonte(1, "tecnologia"), _fonte(2, "ia"), _fonte(3, "politica")]
    run, cad, _, _ = _montar(monkeypatch, fontes, erro_de={fontes[1]["id"]})

    await run(_job(origem="agenda"))

    por_cat = {r["categoria"]: r for r in cad.resumos}
    assert set(por_cat) == {"tecnologia", "ia", "politica", "edicao"}
    assert "Nada novo" in por_cat["ia"]["resumo"]


@pytest.mark.asyncio
async def test_job_de_entrega_cola_o_texto_literal_e_o_cartao(monkeypatch):
    run, cad, db, lidas = _montar(monkeypatch, [_fonte(1, "politica")])
    arq = [{"file_id": "f1", "name": "noticias-edicao.mp3", "size_bytes": 10}]
    t = await run(_job(entrega={"texto": "## Política\n1. **X** — y", "arquivos": arq}, origem="pedido"))
    assert t == {"status": "completed", "result_summary": "## Política\n1. **X** — y"}
    meta = [u["extra_metadata"] for u in db.updates if "extra_metadata" in u][-1]
    assert meta["texto_literal"] == "## Política\n1. **X** — y" and meta["files"] == arq
    assert lidas == [] and cad.resumos == [] and cad.marcadas == {}  # nada gerado


class _Store:
    def __init__(self):
        self.nomes: list[str] = []

    async def ingest_bytes(self, dados, *, name, **kw):
        self.nomes.append(name)
        return SimpleNamespace(id=uuid.uuid4(), name=name, size_bytes=len(dados))


@pytest.mark.asyncio
async def test_faixas_uma_por_noticia_na_ordem_do_audio(monkeypatch):
    """§15.5: cada notícia do áudio vira uma faixa; infiel não vira faixa."""
    from core.noticias import audio as audio_mod

    async def falar(texto, *, api_key, aj):
        if texto.startswith(("Bom dia", "Boa tarde", "Boa noite", "Os links")):
            n = 10
        else:
            n = 30 if "dois" in texto else 20
        fiel = "três" not in texto
        return audio_mod.Fala(texto, b"\x01\x00" * (24_000 * n), "", fiel, 1.0 if fiel else 0.1)

    async def pcm_para_audio(pcm, *, kbps):
        return b"mp3", "audio/mpeg", "mp3"

    monkeypatch.setattr(audio_mod, "falar", falar)
    monkeypatch.setattr(audio_mod, "pcm_para_audio", pcm_para_audio)
    topicos = [
        {"titulo": "Primeiro", "texto": "a", "falado": "Fato um.", "itens": [1]},
        {"titulo": "Segundo", "texto": "b", "falado": "Fato dois.", "itens": [1]},
        {"titulo": "Terceiro", "texto": "c", "falado": "Fato três.", "itens": [1]},
    ]
    store = _Store()
    fontes = [_fonte(1, "tecnologia"), _fonte(2, "ia"), _fonte(3, "politica")]
    run, cad, _, _ = _montar(monkeypatch, fontes, topicos=topicos, store=store)

    await run(_job(origem="agenda"))

    por_cat = {r["categoria"]: r for r in cad.resumos}
    ed = por_cat["edicao"]["faixas"]
    assert [x["ordem"] for x in ed] == list(range(1, 9))
    assert ed[0]["categoria"] == "abertura" and ed[-1]["categoria"] == "fechamento"
    assert "Terceiro" not in {x["titulo"] for x in ed}  # infiel fica fora
    assert sum(x["segundos"] for x in ed) <= 300
    assert sum(x["segundos"] for x in ed) == pytest.approx(10 + 3 * (20 + 30) + 10)
    for c in ("tecnologia", "ia", "politica"):
        fx = por_cat[c]["faixas"]
        assert [(x["ordem"], x["titulo"]) for x in fx] == [(1, "Primeiro"), (2, "Segundo")]
        assert {x["file_id"] for x in fx} <= {x["file_id"] for x in ed}
    assert any(n.startswith("noticias-tecnologia-01-") for n in store.nomes)
    assert len(set(x["file_id"] for x in ed)) == 8


@pytest.mark.asyncio
async def test_limite_persistente_do_tts_preserva_texto_e_faixas_ja_geradas(monkeypatch):
    from core.noticias import audio as audio_mod

    chamadas = []

    async def falar(texto, *, api_key, aj):
        chamadas.append(texto)
        if len(chamadas) > 1:
            raise audio_mod.ErroHttpTts(402, '{"error":{"metadata":{"reason":"in_flight_budget_exhausted"}}}', None)
        return audio_mod.Fala(texto, b"\x01\x00" * 24_000, fiel=True)

    async def pcm_para_audio(pcm, *, kbps):
        return b"mp3", "audio/mpeg", "mp3"

    monkeypatch.setattr(audio_mod, "falar", falar)
    monkeypatch.setattr(audio_mod, "pcm_para_audio", pcm_para_audio)
    topicos = [
        {"titulo": "Primeiro", "texto": "a", "falado": "Fato um.", "itens": [1]},
        {"titulo": "Segundo", "texto": "b", "falado": "Fato dois.", "itens": [1]},
    ]
    fontes = [_fonte(1, "tecnologia"), _fonte(2, "ia"), _fonte(3, "politica")]
    run, cad, _, _ = _montar(monkeypatch, fontes, topicos=topicos, store=_Store())

    resultado = await run(_job(origem="agenda"))

    assert resultado["status"] == "completed"
    assert len(chamadas) == 2
    edicao = next(r for r in cad.resumos if r["categoria"] == "edicao")
    assert edicao["resumo"].count("**Segundo**") == 3
    assert [faixa["titulo"] for faixa in edicao["faixas"]] == ["Primeiro"]
    assert "6 trecho(s) pendente(s)" in edicao["fontes_falharam"]
