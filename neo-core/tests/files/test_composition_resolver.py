"""F1 da composição como tool do cérebro: resolvedor de nomes e cadeia de mídia.

docs/composicao-como-tool-do-cerebro-plan.md · régua e retrato em docs/composicao-como-tool-do-cerebro-f0.md.
O corpus da F0 é o critério de aceite: o nome próprio resolve o QID certo e a
primeira fonte de mídia é a conferida a olho, com os erros conhecidos nomeados.
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import httpx
import pytest
from PIL import Image
from pydantic import ValidationError

from core.composition import collect as sources
from core.composition.contract import Contract, Item, Layout, MediaRef, Source, entity_url
from core.composition.png import CompositionError, decode_asset
from core.composition.resolver import (
    Candidate, Facts, HttpWikimedia, MemoryCache, PageImage, coherent, media_chain, resolve,
)
from shared.ajustes import Composicao

F0 = Path(__file__).resolve().parents[1] / "replay" / "composition" / "f0"
CORPUS = json.loads((F0 / "corpus.json").read_text())
SNAPSHOT = json.loads((F0 / "wikimedia.json").read_text())
CATEGORIES = {category["id"]: category for category in CORPUS["categorias"]}


class SnapshotWikimedia:
    """Cliente sobre o retrato gravado na F0: nome → candidatos, QID → fatos, página → imagem."""

    def __init__(self):
        self.requests = self.waits = 0
        self.calls: list[str] = []

    async def search(self, names, lang, limit):
        self.calls.append(f"search:{lang}:{len(names)}")
        return {
            name: [Candidate(hit["id"], hit.get("label") or "", hit.get("description") or "")
                   for hit in SNAPSHOT["buscas"].get(f"{lang}|{name}", [])][:limit]
            for name in names
        }

    async def facts(self, qids):
        self.calls.append(f"facts:{len(qids)}")
        out = {}
        for qid in qids:
            data = SNAPSHOT["fatos"].get(qid)
            if not data:
                continue
            base = Facts.from_json(qid, data)
            supers = [
                sup for kind in base.values("P31") if kind in SNAPSHOT["fatos"]
                for sup in Facts.from_json(kind, SNAPSHOT["fatos"][kind]).values("P279")
            ]
            out[qid] = Facts(qid, base.labels, base.descriptions, base.claims, tuple(dict.fromkeys(supers)), base.sitelinks)
        return out

    async def page_images(self, wiki, titles, width):
        self.calls.append(f"pages:{wiki}:{len(titles)}")
        return {
            title: PageImage(value["any"], value["free"], None)
            for title in titles if (value := SNAPSHOT["imagens"].get(f"{wiki}|{title}"))
        }


async def _run(category_id, form="proprio", client=None, cache=None):
    category = CATEGORIES[category_id]
    result = await resolve(
        [item[form] for item in category["itens"]], category["midia"], client or SnapshotWikimedia(), Composicao(), cache,
    )
    return category, result


# ── critério de aceite sobre o corpus ────────────────────────────────────────
@pytest.mark.asyncio
async def test_corpus_nome_proprio_resolve_40_de_41():
    misses, total = [], 0
    for category_id in CATEGORIES:
        category, result = await _run(category_id)
        for item, resolved in zip(category["itens"], result.itens):
            total += 1
            if resolved.qid != item["ouro"]:
                misses.append(item["proprio"])
    # A holding (Natura &Co) é outra entidade: o nome próprio do corpus estava errado de propósito.
    assert total == 41
    assert misses == ["Natura &Co"]


@pytest.mark.asyncio
async def test_corpus_primeira_fonte_e_a_conferida_a_olho():
    misses = []
    for category_id in CATEGORIES:
        category, result = await _run(category_id)
        for item, resolved in zip(category["itens"], result.itens):
            first = resolved.fontes[0].arquivo if resolved.fontes else None
            if first != item["midia_ouro"]:
                misses.append(item["proprio"])
    # Java: o único P154 no Wikidata é o mascote Duke (erro do dado). Natura &Co: entidade errada.
    assert sorted(misses) == ["Java", "Natura &Co"]


@pytest.mark.asyncio
async def test_selecoes_do_incidente_saem_5_de_5_sem_dado_embutido():
    category, result = await _run("selecoes")
    assert [r.qid for r in result.itens] == [item["ouro"] for item in category["itens"]]
    origins = [r.fontes[0].origem for r in result.itens]
    assert origins == ["enwiki_nao_livre", "P154", "enwiki_nao_livre", "enwiki", "enwiki_nao_livre"]
    # Canadá: as duas wikis só têm imagem livre, então ela sai marcada para conferir.
    assert [r.fontes[0].a_conferir for r in result.itens] == [False, False, False, True, False]
    contract = Contract(
        items=tuple(r.item("logo") for r in result.itens),
        layout=Layout(width=1500, height=400, columns=5),
    )
    assert all(source.record_url == entity_url(item.id) for item in contract.items for source in item.sources)


@pytest.mark.asyncio
async def test_nome_curto_de_selecao_resolve_o_pais():
    # Limite medido na F0: por isso a tool pede o nome próprio da entidade.
    _, result = await _run("selecoes", form="curto")
    assert [r.qid for r in result.itens] == ["Q17", "Q155", "Q34", "Q16", "Q258"]


@pytest.mark.asyncio
async def test_logo_de_empresa_nao_usa_a_foto_da_sede():
    _, result = await _run("empresas")
    vale = result.itens[1]
    assert vale.fontes[0].arquivo == "Vale_logo.svg" and vale.fontes[0].origem == "enwiki_nao_livre"
    # A sede continua na cadeia, mas por último e marcada para conferir.
    assert vale.fontes[-1].arquivo == "Skycraper_in_Brazil.jpg" and vale.fontes[-1].a_conferir


@pytest.mark.asyncio
async def test_rank_preferido_na_midia_e_todos_os_valores_no_tipo():
    _, flags = await _run("bandeiras")
    assert flags.itens[3].fontes[0].arquivo == "Flag of France.svg"
    _, languages = await _run("linguagens")
    # O 'preferred' do P31 do Python é um subtipo; contar só ele tiraria o Python da lista.
    assert languages.tipo == "Q9143" and languages.itens[0].qid == "Q28865"


def test_midia_vigente_pelos_qualificadores_de_data_em_qualquer_ordem():
    # Petrobras ao vivo (30/11): quatro P154 'normal' com início/fim; o SPARQL devolve
    # em ordem arbitrária e a escolha caiu no logo de 1958.
    logos = [
        ("normal", "PETROBRÁS LOGO 1.jpg", "1958-01-01T00:00:00Z", "1972-01-01T00:00:00Z"),
        ("normal", "PETROBRAS OLD LOGO.svg", "1972-01-01T00:00:00Z", "1993-01-01T00:00:00Z"),
        ("normal", "Petrobras horizontal logo.svg", "+1994-01-01T00:00:00Z", ""),
        ("normal", "Emblema clássico.png", "1953-01-01T00:00:00Z", "1972-01-01T00:00:00Z"),
    ]
    for order in (logos, logos[::-1], logos[2:] + logos[:2]):
        assert Facts("Q210047", claims={"P154": tuple(order)}).values("P154", best=True)[0] == "Petrobras horizontal logo.svg"
    # Dois vigentes: o início mais recente vem antes; sem data nenhuma, vale a ordem dada.
    current = Facts("Q1", claims={"P154": (("normal", "a.svg", "2001", ""), ("normal", "b.svg", "2019", ""))})
    assert current.values("P154", best=True) == ["b.svg", "a.svg"]
    plain = Facts("Q2", claims={"P154": (("normal", "x.svg"), ("normal", "y.svg"))})
    assert plain.values("P154", best=True) == ["x.svg", "y.svg"]
    roundtrip = Facts.from_json("Q210047", Facts("Q210047", claims={"P154": tuple(logos)}).to_json())
    assert roundtrip.values("P154", best=True)[0] == "Petrobras horizontal logo.svg"


def test_coerencia_precisa_da_superclasse_para_o_kotlin():
    kotlin = Facts("Q3816639", claims={"P31": (("normal", "Q899523"),)}, supertypes=("Q9143",))
    python = Facts("Q28865", claims={"P31": (("normal", "Q9143"),)})
    island = Facts("Q3757", claims={"P31": (("normal", "Q23442"),)})
    java = Facts("Q251", claims={"P31": (("normal", "Q9143"),)})
    facts = {f.qid: f for f in (kotlin, python, island, java)}
    kind, chosen = coherent([["Q28865"], ["Q3757", "Q251"], ["Q3816639"]], facts)
    assert kind == "Q9143" and chosen == ["Q28865", "Q251", "Q3816639"]
    no_super = {**facts, "Q3816639": Facts("Q3816639", claims=kotlin.claims)}
    assert coherent([["Q28865"], ["Q3757", "Q251"], ["Q3816639"]], no_super)[1][2] is None


@pytest.mark.asyncio
async def test_ambiguo_e_nao_encontrado_devolvem_o_que_o_cerebro_precisa():
    class Client(SnapshotWikimedia):
        async def search(self, names, lang, limit):
            data = {
                "Python": [Candidate("Q28865")], "Java": [Candidate("Q251")],
                "Mercúrio": [Candidate("Q308"), Candidate("Q925")], "Xyzzy": [],
            }
            return {name: data.get(name, []) for name in names}

        async def facts(self, qids):
            table = {
                "Q28865": Facts("Q28865", labels={"pt": "Python"}, claims={"P31": (("normal", "Q9143"),)}),
                "Q251": Facts("Q251", labels={"pt": "Java"}, claims={"P31": (("normal", "Q9143"),)}),
                "Q308": Facts("Q308", labels={"pt": "Mercúrio"}, descriptions={"pt": "planeta"},
                              claims={"P31": (("normal", "Q3504248"),)}),
                "Q925": Facts("Q925", labels={"pt": "mercúrio"}, descriptions={"pt": "elemento químico"},
                              claims={"P31": (("normal", "Q11344"),)}),
            }
            return {q: table[q] for q in qids if q in table}

    result = await resolve(["Python", "Java", "Mercúrio", "Xyzzy"], "logo", Client(), Composicao())
    states = [r.estado for r in result.itens]
    assert states == ["resolvido", "resolvido", "ambiguo", "nao_encontrado"]
    assert [c.description for c in result.itens[2].alternativas] == ["planeta", "elemento químico"]
    with pytest.raises(CompositionError, match="unresolved_item"):
        result.itens[2].item("logo")


@pytest.mark.asyncio
async def test_segundo_idioma_so_para_o_nome_que_o_primeiro_nao_achou():
    asked = []

    class Client(SnapshotWikimedia):
        async def search(self, names, lang, limit):
            asked.append((lang, list(names)))
            hits = {("pt", "Brasil"): [Candidate("Q155")], ("en", "Uruguay"): [Candidate("Q77")]}
            return {name: hits.get((lang, name), []) for name in names}

    result = await resolve(["Brasil", "Uruguay"], "flag", Client(), Composicao())
    assert asked == [("pt", ["Brasil", "Uruguay"]), ("en", ["Uruguay"])]
    assert [r.qid for r in result.itens] == ["Q155", "Q77"]


@pytest.mark.asyncio
async def test_cache_evita_a_rede_na_segunda_lista_e_falha_dele_nao_derruba():
    cache = MemoryCache()
    first = SnapshotWikimedia()
    await _run("selecoes", client=first, cache=cache)
    second = SnapshotWikimedia()
    _, result = await _run("selecoes", client=second, cache=cache)
    assert second.calls == [] and result.cache["busca"] == 5 and result.cache["entidade"] > 5

    class Broken:
        async def get_many(self, kind, keys):
            raise RuntimeError("banco fora")

        async def put_many(self, kind, values):
            raise RuntimeError("banco fora")

    _, still = await _run("selecoes", cache=Broken())
    assert [r.qid for r in still.itens] == [item["ouro"] for item in CATEGORIES["selecoes"]["itens"]]


# ── transporte ───────────────────────────────────────────────────────────────
@pytest.fixture(autouse=True)
def _sem_trava_de_host():
    HttpWikimedia.blocked.clear()
    yield
    HttpWikimedia.blocked.clear()


def _client(handler, **overrides):
    cfg = Composicao(**overrides)
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    client = HttpWikimedia(cfg, contact="dono@example.org", transport=httpx.MockTransport(handler), sleep=sleep)
    return client, slept


def _sparql_rows(*rows):
    return httpx.Response(200, json={"results": {"bindings": list(rows)}})


@pytest.mark.asyncio
async def test_busca_por_sparql_numa_requisicao_e_user_agent_com_contato():
    seen = []

    def handler(request):
        seen.append(request)
        uri = lambda q: {"type": "uri", "value": f"http://www.wikidata.org/entity/{q}"}  # noqa: E731
        lit = lambda v: {"type": "literal", "value": str(v)}  # noqa: E731
        return _sparql_rows(
            {"n": lit(0), "ordem": lit(1), "i": uri("Q188712")}, {"n": lit(0), "ordem": lit(0), "i": uri("Q17")},
            {"n": lit(1), "ordem": lit(0), "i": uri("Q155")},
        )

    client, _ = _client(handler)
    found = await client.search(["Japão", "Brasil"], "pt", 7)
    assert {name: [c.qid for c in hits] for name, hits in found.items()} == {"Japão": ["Q17", "Q188712"], "Brasil": ["Q155"]}
    assert len(seen) == 1 and seen[0].method == "POST" and seen[0].url.host == "query.wikidata.org"
    assert "dono@example.org" in seen[0].headers["user-agent"]


@pytest.mark.asyncio
async def test_sparql_fora_cai_na_api_e_erro_com_http_200_espera():
    calls = []

    def handler(request):
        calls.append(request.url.host)
        if request.url.host == "query.wikidata.org":
            return httpx.Response(503)
        if sum(host == "www.wikidata.org" for host in calls) == 1:
            # O MediaWiki manda o limite de taxa com HTTP 200; gravar isso como resposta
            # era "busca sem resultado" (F0 §6).
            return httpx.Response(200, json={"error": {"code": "ratelimited"}}, headers={"retry-after": "1"})
        return httpx.Response(200, json={"search": [{"id": "Q17", "label": "Japão", "description": "país"}]})

    client, slept = _client(handler, wikimedia_tentativas=2)
    found = await client.search(["Japão"], "pt", 7)
    assert [c.qid for c in found["Japão"]] == ["Q17"]
    assert client.fallbacks == ["busca:wikimedia_unavailable"]
    assert slept[-1] == 1.0 and client.waits >= 2


@pytest.mark.asyncio
async def test_sparql_lento_dispara_a_api_em_paralelo_e_vale_a_primeira():
    import asyncio

    async def handler(request):
        if request.url.host == "query.wikidata.org":
            await asyncio.sleep(1.0)
            return _sparql_rows()
        return httpx.Response(200, json={"search": [{"id": "Q17", "label": "Japão"}]})

    client, _ = _client(handler, sparql_recurso_s=0.05)
    started = asyncio.get_running_loop().time()
    found = await client.search(["Japão"], "pt", 7)
    assert [c.qid for c in found["Japão"]] == ["Q17"] and client.fallbacks == ["busca:lento"]
    assert asyncio.get_running_loop().time() - started < 0.8


@pytest.mark.asyncio
async def test_retry_after_acima_do_teto_desiste_e_erro_permanente_nao_espera():
    client, slept = _client(lambda request: httpx.Response(429, headers={"retry-after": "120"}), retry_after_max_s=30)
    with pytest.raises(CompositionError, match="rate_limited") as raised:
        await client._get("https://www.wikidata.org/w/api.php", {})
    # O pedido de espera chega a quem chamou: a tool diz ao cérebro quando tentar de novo.
    assert slept == [] and raised.value.retry_after == 120.0
    HttpWikimedia.blocked.clear()
    client, slept = _client(lambda request: httpx.Response(200, json={"error": {"code": "badvalue"}}))
    with pytest.raises(CompositionError, match="wikimedia_error"):
        await client._get("https://www.wikidata.org/w/api.php", {})
    assert slept == []


@pytest.mark.asyncio
async def test_depois_do_429_nenhum_cliente_insiste_no_mesmo_host_antes_do_prazo():
    sent = []

    def handler(request):
        sent.append(request.url.host)
        return httpx.Response(429, headers={"retry-after": "120"})

    first, _ = _client(handler)
    with pytest.raises(CompositionError, match="rate_limited"):
        await first._get("https://www.wikidata.org/w/api.php", {})
    # Outro cliente do mesmo processo (outro turno) não manda nada para esse host;
    # o outro host segue livre.
    second, _ = _client(handler)
    with pytest.raises(CompositionError, match="rate_limited") as raised:
        await second._get("https://www.wikidata.org/w/api.php", {})
    assert sent == ["www.wikidata.org"] and 100 < raised.value.retry_after <= 120
    with pytest.raises(CompositionError):
        await second._get("https://en.wikipedia.org/w/api.php", {})
    assert sent == ["www.wikidata.org", "en.wikipedia.org"]


@pytest.mark.asyncio
async def test_fatos_por_sparql_decodificam_filepath_rank_sitelink_e_superclasse():
    def handler(request):
        uri = lambda v: {"type": "uri", "value": v}  # noqa: E731
        lit = lambda v, lang=None: {"type": "literal", "value": v, **({"xml:lang": lang} if lang else {})}  # noqa: E731
        q = lambda x: uri(f"http://www.wikidata.org/entity/{x}")  # noqa: E731
        rank = lambda r: uri(f"http://wikiba.se/ontology#{r}Rank")  # noqa: E731
        return _sparql_rows(
            {"i": q("Q142"), "p": lit("P31"), "v": q("Q3624078"), "rank": rank("Normal")},
            {"i": q("Q142"), "p": lit("P41"), "v": uri("http://commons.wikimedia.org/wiki/Special:FilePath/Flag%20of%20France%20%28XII-XIII%29.svg"), "rank": rank("Normal"),
             "start": lit("1101-01-01T00:00:00Z"), "end": lit("1300-01-01T00:00:00Z")},
            {"i": q("Q142"), "p": lit("P41"), "v": uri("http://commons.wikimedia.org/wiki/Special:FilePath/Flag%20of%20France.svg"), "rank": rank("Preferred"),
             "start": lit("2020-07-13T00:00:00Z")},
            {"i": q("Q142"), "p": lit("P279"), "v": q("Q6256")},
            {"i": q("Q142"), "p": lit("ptwiki"), "v": uri("https://pt.wikipedia.org/wiki/Fran%C3%A7a")},
            {"i": q("Q142"), "p": lit("label"), "v": lit("França", "pt"), "lang": lit("pt")},
            {"i": q("Q142"), "p": lit("description"), "v": lit("país", "pt"), "lang": lit("pt")},
        )

    client, _ = _client(handler)
    facts = (await client.facts(["Q142"]))["Q142"]
    assert facts.values("P41", best=True) == ["Flag of France.svg"]
    assert ("normal", "Flag of France (XII-XIII).svg", "1101-01-01T00:00:00Z", "1300-01-01T00:00:00Z") in facts.claims["P41"]
    assert facts.kinds() == ["Q3624078", "Q6256"]
    assert facts.sitelinks == {"ptwiki": "França"} and facts.label() == "França" and facts.description() == "país"


@pytest.mark.asyncio
async def test_fatos_caem_na_entidade_inteira_com_superclasse_dos_tipos():
    def handler(request):
        if request.url.host == "query.wikidata.org":
            raise httpx.ConnectTimeout("lento")
        ids = request.url.params["ids"]
        if ids == "Q170566":
            return httpx.Response(200, json={"entities": {"Q170566": {
                "labels": {"pt": {"value": "Seleção Japonesa de Futebol"}},
                "claims": {"P31": [{"rank": "normal", "mainsnak": {"datavalue": {"value": {"id": "Q135408445"}}}}]},
                "sitelinks": {"enwiki": {"title": "Japan national football team"}, "frwiki": {"title": "x"}},
            }}})
        return httpx.Response(200, json={"entities": {"Q135408445": {"claims": {
            "P279": [{"rank": "normal", "mainsnak": {"datavalue": {"value": {"id": "Q6979593"}}}}],
        }}}})

    client, _ = _client(handler)
    facts = (await client.facts(["Q170566"]))["Q170566"]
    assert client.fallbacks == ["fatos:wikimedia_timeout"]
    assert facts.kinds() == ["Q135408445", "Q6979593"] and facts.sitelinks == {"enwiki": "Japan national football team"}


@pytest.mark.asyncio
async def test_imagem_do_artigo_segue_normalizacao_e_separa_livre_de_nao_livre():
    def handler(request):
        return httpx.Response(200, json={"query": {
            "normalized": [{"from": "Vale_S.A.", "to": "Vale S.A."}],
            "pages": {"1": {"title": "Vale S.A.", "pageimage": "Vale_logo.svg",
                            "thumbnail": {"source": "https://upload.wikimedia.org/x/800px-Vale_logo.svg.png"},
                            "pageprops": {"page_image": "Vale_logo.svg", "page_image_free": "Skycraper_in_Brazil.jpg"}}},
        }})

    client, _ = _client(handler)
    pages = await client.page_images("enwiki", ["Vale_S.A."], 800)
    assert pages["Vale_S.A."] == PageImage("Vale_logo.svg", "Skycraper_in_Brazil.jpg", "https://upload.wikimedia.org/x/800px-Vale_logo.svg.png")
    chain = media_chain(
        Facts("Q583268", sitelinks={"enwiki": "Vale_S.A."}), "logo", {"enwiki": pages}, 800,
    )
    assert [(ref.origem, ref.arquivo, ref.a_conferir) for ref in chain] == [
        ("enwiki_nao_livre", "Vale_logo.svg", False), ("enwiki", "Skycraper_in_Brazil.jpg", True),
    ]
    assert chain[0].url.startswith("https://upload.wikimedia.org/") and chain[1].url.startswith("https://commons.wikimedia.org/w/thumb.php")


# ── contrato e coleta ───────────────────────────────────────────────────────
def _ref(**over):
    return MediaRef(**{"url": "https://commons.wikimedia.org/w/thumb.php?f=x.svg&w=800", "arquivo": "x.svg",
                       "origem": "P154", "livre": True, **over})


def test_midia_resolvida_precisa_da_entidade_do_proprio_item():
    good = Item(id="Q155", name="Brasil", media="flag", sources=(Source(record_url=entity_url("Q155"), media=_ref()),))
    Contract(items=(good,), layout=Layout(width=100, height=100, columns=1))
    swapped = Item(id="Q155", name="Brasil", media="flag", sources=(Source(record_url=entity_url("Q414"), media=_ref()),))
    with pytest.raises(ValidationError, match="entidade do próprio item"):
        Contract(items=(swapped,), layout=Layout(width=100, height=100, columns=1))
    with pytest.raises(ValidationError):
        Source(file_id="00000000-0000-4000-8000-000000000001", media=_ref())
    # Contrato gravado antes da F1 (sem mídia resolvida) continua válido.
    Contract.model_validate({"items": [{"id": "Q155", "name": "Brasil", "media": "flag",
                                        "sources": [{"record_url": entity_url("Q155")}]}],
                             "layout": {"width": 100, "height": 100, "columns": 1}})


def _png(color=(200, 30, 30, 255), fmt="PNG", frames=1):
    buffer = io.BytesIO()
    images = [Image.new("RGBA" if fmt == "PNG" else "RGB", (40, 30), color[: 4 if fmt == "PNG" else 3])]
    images += [Image.new("RGB", (40, 30), (0, 0, 200)) for _ in range(frames - 1)]
    images[0].save(buffer, format=fmt, save_all=frames > 1, append_images=images[1:])
    return buffer.getvalue()


@pytest.mark.asyncio
async def test_coleta_baixa_a_url_resolvida_sem_reler_a_entidade(monkeypatch):
    fetched = []

    async def get(self, url):
        fetched.append(url)
        return sources.Download(_png(), url)

    monkeypatch.setattr(sources.PublicSources, "get", get)
    item = Item(id="Q155", name="Brasil", media="flag", sources=(Source(record_url=entity_url("Q155"), media=_ref()),))
    async with sources.PublicSources(Composicao()) as public:
        asset = await public.asset(item, item.sources[0])
    assert fetched == [_ref().url]
    assert asset.source == entity_url("Q155") and asset.mime == "image/png"


def test_gif_estatico_decodifica_e_animado_e_recusado():
    asset = decode_asset(_png(fmt="GIF"), source="s", url="u", max_bytes=10**6, max_pixels=10**6)
    assert asset.mime == "image/gif"
    with pytest.raises(CompositionError, match="animated_image"):
        decode_asset(_png(fmt="GIF", frames=2), source="s", url="u", max_bytes=10**6, max_pixels=10**6)


# ── Caso 89ff536d (02/12): brasão E bandeira de Portugal numa imagem só ──────────
_BRASAO = Facts("Q200195", labels={"pt": "brasão de armas de Portugal"}, claims={
    "P31": (("normal", "Q1079693"),), "P18": (("normal", "Coat of arms of Portugal.svg"),)})
_BANDEIRA = Facts("Q128812", labels={"pt": "bandeira de Portugal"}, claims={
    "P31": (("normal", "Q1128637"),), "P18": (("normal", "Flag of Portugal (official).svg"),)})


def _cliente(busca, fatos):
    class Client(SnapshotWikimedia):
        async def search(self, names, lang, limit):
            return {name: [Candidate(q) for q in busca.get(name, [])] for name in names}

        async def facts(self, qids):
            return {q: fatos[q] for q in qids if q in fatos}

    return Client()


@pytest.mark.asyncio
async def test_tipos_diferentes_com_candidato_unico_de_nome_exato_resolvem():
    """Antes, a bandeira voltava ambígua com o próprio Q128812 como única alternativa."""
    cliente = _cliente({"Brasão de armas de Portugal": ["Q200195"], "Bandeira de Portugal": ["Q128812"]},
                       {"Q200195": _BRASAO, "Q128812": _BANDEIRA})
    r = await resolve(["Brasão de armas de Portugal", "Bandeira de Portugal"], "image", cliente, Composicao())
    assert [(i.estado, i.qid) for i in r.itens] == [("resolvido", "Q200195"), ("resolvido", "Q128812")]
    assert r.itens[1].fontes[0].arquivo == "Flag of Portugal (official).svg"


@pytest.mark.asyncio
async def test_fora_do_tipo_sem_nome_exato_continua_ambiguo():
    """Um candidato só, mas o nome não é o dele: pode ser outra coisa, pergunta."""
    cliente = _cliente({"Brasão de armas de Portugal": ["Q200195"], "Bandeira lusa": ["Q128812"]},
                       {"Q200195": _BRASAO, "Q128812": _BANDEIRA})
    r = await resolve(["Brasão de armas de Portugal", "Bandeira lusa"], "image", cliente, Composicao())
    assert r.itens[1].estado == "ambiguo"


@pytest.mark.asyncio
async def test_fora_do_tipo_com_varios_candidatos_continua_ambiguo():
    outro = Facts("Q999", labels={"pt": "Bandeira de Portugal"}, claims={"P31": (("normal", "Q7366"),)})
    cliente = _cliente({"Brasão de armas de Portugal": ["Q200195"], "Bandeira de Portugal": ["Q128812", "Q999"]},
                       {"Q200195": _BRASAO, "Q128812": _BANDEIRA, "Q999": outro})
    r = await resolve(["Brasão de armas de Portugal", "Bandeira de Portugal"], "image", cliente, Composicao())
    assert r.itens[1].estado == "ambiguo"


def test_brasao_vem_antes_do_logotipo_do_governo():
    """Com `logo`, Portugal saía com 'Logótipo do Governo Portugal.svg' para quem pediu o brasão."""
    portugal = Facts("Q45", claims={
        "P154": (("normal", "Logótipo do Governo Portugal.svg"),),
        "P94": (("normal", "Coat of arms of Portugal.svg"),),
    })
    assert media_chain(portugal, "coat", {}, 800)[0].arquivo == "Coat of arms of Portugal.svg"
    assert media_chain(portugal, "logo", {}, 800)[0].arquivo == "Logótipo do Governo Portugal.svg"
    clube = Facts("Q1", claims={"P154": (("normal", "Escudo.svg"),)})
    assert media_chain(clube, "coat", {}, 800)[0].arquivo == "Escudo.svg"  # sem P94, o logotipo


def test_tool_aceita_midia_brasao():
    from core.composition.contract import Item
    from core.composition.tools import MIDIA

    assert MIDIA["brasao"] == "coat"
    assert Item(id="Q45", name="Portugal", media="coat").media == "coat"
