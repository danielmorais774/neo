"""F2 da composição como tool do cérebro: tools, aprovação, versões, retomada e bloco de estado.

docs/composicao-como-tool-do-cerebro-plan.md §4–§5. O estado vem do banco e a decisão
fica no código: aprovação pedida trava a montagem no mesmo turno, versão substituída
é recusada, escolha fora dos candidatos é recusada, falha da Wikimedia nunca pede
detalhes ao usuário e a retomada tenta fontes novas só para quem faltou.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest

from core.composition import collect as sources
from core.composition.png import CompositionError
from core.composition.resolver import Candidate, Facts, MemoryCache, PageImage
from core.composition.tools import COMPOSITION_TOOL_NAMES, CompositionToolExecutor, bloco_para_o_cerebro
from core.files.store import FileStore
from db.models import CompositionVersionMeta, ConversationMessage, ConversationSession
from shared import ToolCall
from shared.ajustes import Composicao
from test_verified_composition import TestDB, make_asset, save

CFG = Composicao(enabled=True, attempt_seconds=1, collection_seconds=5, sources_per_item=2)

#: nome → (QID, rótulo, P31, [arquivos P41 em ordem de cadeia])
WORLD = {
    "Brasil": ("Q155", "Brasil", "Q6256", ["Flag of Brazil.svg"]),
    "Argentina": ("Q414", "Argentina", "Q6256", ["Flag of Argentina.svg"]),
    "Canadá": ("Q16", "Canadá", "Q6256", ["Flag of Canada.svg"]),
    "Uruguai": ("Q77", "Uruguai", "Q6256", ["Flag of Uruguay.svg"]),
}


class FakeWikimedia:
    requests = waits = 0
    fallbacks: list[str] = []

    def __init__(self, world=None, ambiguous=None, error=None, links=None, relations=None, labels=None,
                 links_error=None, sitelinks=None, kinds=None):
        self.world = world or WORLD
        self.ambiguous = ambiguous or {}
        self.error = error
        self.links = links or {}
        #: QID → [(caminho, valor)]: o que o Wikidata diz de cada entidade ligada.
        self.relations = relations or {}
        self.labels = labels or {}
        self.links_error = links_error
        #: QID → {wiki: título}: o artigo do grupo quando não vem lista_fonte.
        self.sitelinks = sitelinks or {}
        #: QID → P31 das ligadas que não estão no mundo (o "pode faltar").
        self.kinds = kinds or {}
        self.hops: list[bool] = []
        self.pages: list[tuple[str, str]] = []
        #: texto → títulos que a busca da wiki devolve.
        self.pages_found: dict[str, list[str]] = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def search(self, names, lang, limit):
        if self.error:
            raise self.error
        out = {}
        for name in names:
            if name in self.ambiguous:
                out[name] = [Candidate(qid) for qid, *_ in self.ambiguous[name]]
            elif name in self.world:
                out[name] = [Candidate(self.world[name][0])]
            else:
                out[name] = []
        return out

    async def facts(self, qids):
        table = {}
        for qid, label, kind, files in self.world.values():
            table[qid] = Facts(qid, labels={"pt": label}, descriptions={"pt": "país"},
                               claims={"P31": (("normal", kind),), "P41": tuple(("normal", f) for f in files)},
                               sitelinks=self.sitelinks.get(qid, {}))
        for options in self.ambiguous.values():
            for qid, label, description, kind, files in options:
                table[qid] = Facts(qid, labels={"pt": label}, descriptions={"pt": description},
                                   claims={"P31": (("normal", kind),), "P41": tuple(("normal", f) for f in files)},
                                   sitelinks=self.sitelinks.get(qid, {}))
        return {qid: table[qid] for qid in qids if qid in table}

    async def page_images(self, wiki, titles, width):
        return {}

    async def page_links(self, wiki, title):
        if self.links_error:
            raise self.links_error
        self.pages.append((wiki, title))
        return self.links.get((wiki, title), [])

    async def search_pages(self, wiki, text, limit):
        self.searched = getattr(self, "searched", []) + [text]
        return list(self.pages_found.get(text, []))[:limit]

    async def links_to(self, qids, values, *, hop=False):
        self.hops.append(hop)
        return [(q, path, v) for q in qids for path, v in self.relations.get(q, [])
                if v in values and len(path) == (2 if hop else 1)]

    async def members(self, qids, kinds, path, values):
        self.kinds_seen = list(kinds)
        self.paths_seen = getattr(self, "paths_seen", []) + [tuple(path)]
        if not path:
            world = {qid: kind for qid, _, kind, _ in self.world.values()}
            return {q: self.labels.get(q, q) for q in qids if (self.kinds.get(q) or world.get(q)) in kinds}
        return {q: self.labels.get(q, q) for q in qids
                if any(p == tuple(path) and v in values for p, v in self.relations.get(q, []))}


class Downloads:
    """Download falso pela URL: cor por arquivo; ``fail`` diz quais URLs falham e até quando."""

    def __init__(self):
        self.calls: list[str] = []
        self.fail: dict[str, int] = {}

    async def get(self, public, url):
        self.calls.append(url)
        if self.fail.get(url, 0) > 0:
            self.fail[url] -= 1
            raise CompositionError("source_unavailable")
        palette = ["green", "blue", "yellow", "red", "purple", "orange", "black", "brown"]
        return sources.Download(make_asset(palette[sum(map(ord, url)) % len(palette)]), url)


@pytest.fixture
def downloads(monkeypatch):
    fake = Downloads()

    async def get(self, url):
        return await fake.get(self, url)

    monkeypatch.setattr(sources.PublicSources, "get", get)
    return fake


@pytest.fixture
def env(tmp_path, monkeypatch):
    db = TestDB(tmp_path / "tools.db", monkeypatch)
    store = FileStore(db=db, root=str(tmp_path / "blobs"))

    async def no_quota():
        pass

    monkeypatch.setattr(store, "_assert_quota", no_quota)
    return SimpleNamespace(db=db, store=store)


async def _session(env):
    owner = uuid4()
    session = await save(env.db, ConversationSession(user_id=owner))
    return session


async def _turn(env, session, text="pedido: Brasil, Argentina, Canadá, Uruguai, Chile e Mercúrio"):
    return await save(env.db, ConversationMessage(session_id=session.id, user_id=session.user_id, role="user", content=text))


def _executor(env, session, turn, client=None, cfg=CFG):
    client = client or FakeWikimedia()
    return CompositionToolExecutor(
        db=env.db, store=env.store, user_id=session.user_id, session_id=session.id, turn_id=turn.id,
        client_factory=lambda: client, cache=MemoryCache(), cfg=cfg,
    )


async def _call(executor, name, **args):
    result = await executor.execute_tool_call(ToolCall(name=name, arguments=args))
    return result.result


# ── o caminho normal ─────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_propor_e_montar_no_mesmo_turno_publica_o_completo(env, downloads, monkeypatch):
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    session = await _session(env)
    turn = await _turn(env, session, "Monta as bandeiras de Brasil, Argentina e Uruguai lado a lado.")
    tools = _executor(env, session, turn)
    proposal = await _call(tools, "composicao_propor", itens=["Brasil", "Argentina", "Uruguai"], midia="bandeira")
    assert proposal["ok"] and proposal["pode_montar"] and "composicao_montar agora" in proposal["proximo"]
    assert [i["qid"] for i in proposal["itens"]] == ["Q155", "Q414", "Q77"]
    assert proposal["layout"] == {"largura": 1500, "altura": 500, "colunas": 3, "fundo": "#ffffff", "titulo": None}
    done = await _call(tools, "composicao_montar")
    assert done["ok"] and done["estado"] == "complete" and done["file_id"]
    assert f"[[IMAGE:file:{done['file_id']}]]" in done["texto_do_estado"] and "3 itens" in done["texto_do_estado"]
    # F4: o laço garante este texto na resposta (core/entrega/turno.py).
    assert done["desfecho"]["chave"] == "composicao" and done["desfecho"]["texto"] == done["texto_do_estado"]
    # Cada trecho leva os seus fatos: a paráfrase com a contagem não repete o trecho.
    assert [p["fatos"] for p in done["desfecho"]["partes"]] == [["3"], []]
    block = await bloco_para_o_cerebro(env.db, env.store, session.id, session.user_id)
    assert "estado complete" in block and done["file_id"] in block and "composicao_ajustar" in block


@pytest.mark.asyncio
async def test_aprovacao_pedida_trava_a_montagem_so_no_mesmo_turno(env, downloads, monkeypatch):
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    session = await _session(env)
    first = await _turn(env, session, "Bandeiras do Brasil e do Canadá. Mostre a lista antes de gerar.")
    proposal = await _call(_executor(env, session, first), "composicao_propor",
                           itens=["Brasil", "Canadá"], midia="bandeira", aguardar_aprovacao=True)
    assert proposal["aguardar_aprovacao"] and "próximo turno" in proposal["proximo"]
    refused = await _call(_executor(env, session, first), "composicao_montar")
    assert refused == {**refused, "ok": False, "motivo": "aguardando_aprovacao", "precisa_do_usuario": True}
    block = await bloco_para_o_cerebro(env.db, env.store, session.id, session.user_id)
    assert "aprovação" in block
    # "sim, pode montar": a frase que a regex antiga recusava. Quem entende é o cérebro;
    # o código só exige que seja outro turno.
    second = await _turn(env, session, "sim, pode montar")
    done = await _call(_executor(env, session, second), "composicao_montar")
    assert done["estado"] == "complete"


@pytest.mark.asyncio
async def test_versao_substituida_e_recusada_e_a_vigente_monta(env, downloads, monkeypatch):
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    session = await _session(env)
    turn = await _turn(env, session)
    tools = _executor(env, session, turn)
    v1 = await _call(tools, "composicao_propor", itens=["Brasil", "Argentina", "Canadá"], midia="bandeira")
    v2 = await _call(tools, "composicao_ajustar", remover=["Canadá"])
    assert v2["versao"] == v1["versao"] + 1 and [i["qid"] for i in v2["itens"]] == ["Q155", "Q414"]
    stale = await _call(tools, "composicao_montar", operation_id=v1["operation_id"])
    assert stale["motivo"] == "versao_substituida" and stale["vigente"] == v2["operation_id"]
    done = await _call(tools, "composicao_montar")
    assert done["estado"] == "complete" and done["operation_id"] == v2["operation_id"]


@pytest.mark.asyncio
async def test_ambiguo_vira_pendente_e_so_aceita_escolha_entre_os_candidatos(env, downloads, monkeypatch):
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    # Nenhum candidato de "Mercúrio" é país: a coerência da lista não decide, vira pendente.
    ambiguous = {"Mercúrio": [("Q308", "Mercúrio", "planeta", "Q634", ["Mercury.svg"]),
                              ("Q925", "mercúrio", "elemento químico", "Q11344", ["Hg.svg"])]}
    client = FakeWikimedia(ambiguous=ambiguous)
    session = await _session(env)
    turn = await _turn(env, session)
    tools = _executor(env, session, turn, client=client)
    proposal = await _call(tools, "composicao_propor", itens=["Brasil", "Mercúrio", "Argentina"], midia="bandeira")
    pend = proposal["pendentes"]
    assert [p["nome"] for p in pend] == ["Mercúrio"] and pend[0]["estado"] == "ambiguo"
    assert {c["descricao"] for c in pend[0]["candidatos"]} == {"planeta", "elemento químico"}
    assert not proposal["pode_montar"]
    blocked = await _call(tools, "composicao_montar")
    assert blocked["motivo"] == "itens_pendentes" and blocked["precisa_do_usuario"]
    wrong = await _call(tools, "composicao_ajustar", escolher=[{"nome": "Mercúrio", "qid": "Q999"}])
    assert wrong["motivo"] == "escolha_fora_dos_candidatos" and not wrong["precisa_do_usuario"]
    fixed = await _call(tools, "composicao_ajustar", escolher=[{"nome": "Mercúrio", "qid": "Q308"}])
    assert fixed["pendentes"] == [] and [i["qid"] for i in fixed["itens"]] == ["Q155", "Q414", "Q308"]
    assert (await _call(tools, "composicao_montar"))["estado"] == "complete"


@pytest.mark.asyncio
async def test_falha_da_ferramenta_nunca_pede_detalhes_ao_usuario(env, downloads, monkeypatch):
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    session = await _session(env)
    turn = await _turn(env, session)
    limited = _executor(env, session, turn, client=FakeWikimedia(error=CompositionError("rate_limited", retry_after=18)))
    result = await _call(limited, "composicao_propor", itens=["Brasil"], midia="bandeira")
    assert result["ok"] is False and result["precisa_do_usuario"] is False and result["tentar_em_s"] == 18
    assert "18 s" in result["mensagem"]

    class Exploding(FakeWikimedia):
        async def facts(self, qids):
            raise RuntimeError("bug")

    broken = await _call(_executor(env, session, turn, client=Exploding()), "composicao_propor",
                         itens=["Brasil"], midia="bandeira")
    assert broken["motivo"] == "falha_interna" and broken["precisa_do_usuario"] is False


@pytest.mark.asyncio
async def test_retomada_prende_os_verificados_e_tenta_fonte_nova_so_no_que_faltou(env, downloads, monkeypatch):
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    world = {
        "Brasil": ("Q155", "Brasil", "Q6256", ["Flag of Brazil.svg"]),
        "Argentina": ("Q414", "Argentina", "Q6256", ["Flag of Argentina.svg"]),
        "Uruguai": ("Q77", "Uruguai", "Q6256", ["U1.svg"]),
    }

    class ThreeSources(FakeWikimedia):
        async def page_images(self, wiki, titles, width):
            return {}

        async def facts(self, qids):
            out = await super().facts(qids)
            if "Q77" in out:
                f = out["Q77"]
                # Uruguai com três fontes na cadeia: P41 + artigos das duas wikis.
                out["Q77"] = Facts(f.qid, f.labels, f.descriptions, f.claims, (), {"enwiki": "Uruguay", "ptwiki": "Uruguai"})
            return out

    client = ThreeSources(world=world)

    async def pages(wiki, titles, width):
        return {"Uruguay": PageImage("U2.svg", "U2.svg", None), "Uruguai": PageImage("U3.svg", "U3.svg", None)}

    client.page_images = pages
    session = await _session(env)
    turn = await _turn(env, session)
    tools = _executor(env, session, turn, client=client)
    proposal = await _call(tools, "composicao_propor", itens=list(world), midia="bandeira")
    uruguai = [i for i in proposal["itens"] if i["qid"] == "Q77"][0]
    assert uruguai["fonte"] == "P41"
    urls = {}
    from core.composition.resolver import commons_thumb

    for name in ("U1.svg", "U2.svg", "U3.svg"):
        urls[name] = commons_thumb(name, CFG.thumbnail_width)
    # Cadeia de bandeira: P41 → ptwiki → enwiki, isto é U1, U3, U2. Falham as duas primeiras.
    downloads.fail = {urls["U1.svg"]: 9, urls["U3.svg"]: 9}
    first = await _call(tools, "composicao_montar")
    assert first["estado"] == "partial" and first["faltam"] == ["Uruguai"] and first["file_id"] is None
    assert first["precisa_do_usuario"] and "tentar_faltantes" in first["mensagem"]
    downloads.calls.clear()
    retry_turn = await _turn(env, session, "tenta de novo o que faltou")
    retry = await _call(_executor(env, session, retry_turn, client=client), "composicao_montar", tentar_faltantes=True)
    assert retry["estado"] == "complete" and retry["versao"] == first["versao"] + 1
    brazil = commons_thumb("Flag of Brazil.svg", CFG.thumbnail_width)
    argentina = commons_thumb("Flag of Argentina.svg", CFG.thumbnail_width)
    # Os verificados voltam presos à URL que venceu; o Uruguai começa na fonte não tentada.
    assert sorted(downloads.calls) == sorted([brazil, argentina, urls["U2.svg"]])


@pytest.mark.asyncio
async def test_faz_igual_com_fundo_preto_e_sem_um_item_aponta_a_versao_anterior(env, downloads, monkeypatch):
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    session = await _session(env)
    turn = await _turn(env, session)
    tools = _executor(env, session, turn)
    await _call(tools, "composicao_propor", itens=["Brasil", "Argentina", "Canadá"], midia="bandeira")
    first = await _call(tools, "composicao_montar")
    later = await _turn(env, session, "Agora faz igual, mas com fundo preto e sem o Canadá.")
    tools = _executor(env, session, later)
    adjusted = await _call(tools, "composicao_ajustar", remover=["Canadá"], fundo="#000000")
    assert adjusted["layout"]["fundo"] == "#000000" and adjusted["layout"]["colunas"] == 2
    second = await _call(tools, "composicao_montar")
    assert second["estado"] == "complete" and second["versao_de"] == first["file_id"]
    nothing = await _call(tools, "composicao_ajustar")
    assert nothing["motivo"] == "nada_mudou"


SUL = ("Q18", "América do Sul", "continente", "Q5107", [])
PAGE = ("ptwiki", "Copa América de 2024")
URL = "https://pt.wikipedia.org/wiki/Copa_Am%C3%A9rica_de_2024"


async def _propor_lista(env, client, itens, filtro):
    session = await _session(env)
    turn = await _turn(env, session)
    return await _call(_executor(env, session, turn, client=client), "composicao_propor",
                       itens=itens, midia="bandeira", lista_fonte=URL, filtro=filtro)


@pytest.mark.asyncio
async def test_lista_fonte_acha_a_relacao_do_filtro_pelos_proprios_itens(env, downloads, monkeypatch):
    """Nenhuma tabela de propriedades: a relação (aqui P30) sai do que os itens têm."""
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    no_sul = [(("P30",), "Q18")]
    client = FakeWikimedia(
        ambiguous={"América do Sul": [SUL]}, links={PAGE: ["Q155", "Q414", "Q298", "Q16"]},
        relations={"Q155": no_sul, "Q414": no_sul, "Q298": no_sul, "Q16": [(("P30",), "Q49")]},
        labels={"Q298": "Chile"},
    )
    result = await _propor_lista(env, client, ["Brasil", "Argentina", "Uruguai"], ["América do Sul"])
    fonte = result["lista_fonte"]
    assert fonte["verificada"] and fonte["fora_da_fonte"] == ["Uruguai"]
    assert fonte["filtro"] == {"conferido": True, "relacao": "P30", "valores": ["América do Sul"],
                               "itens_com_a_relacao": "2/3"}
    # Canadá está na página, mas na América do Norte: não entra como faltando.
    assert fonte["possivelmente_faltando"] == ["Chile"] and fonte["fora_do_filtro"] == ["Uruguai"]
    assert client.hops == [False]
    # As ligadas são filtradas pelo tipo direto dos itens, nunca por uma superclasse larga.
    assert client.kinds_seen == ["Q6256"]


@pytest.mark.asyncio
async def test_lista_fonte_usa_o_salto_quando_a_relacao_direta_nao_existe(env, downloads, monkeypatch):
    """Seleção → país (P17) → continente (P30): a seleção não tem continente próprio."""
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    via_pais = [(("P17", "P30"), "Q18")]
    client = FakeWikimedia(
        ambiguous={"América do Sul": [SUL]}, links={PAGE: ["Q155", "Q414", "Q77", "Q298"]},
        relations={"Q155": via_pais, "Q414": via_pais, "Q77": via_pais, "Q298": via_pais},
        labels={"Q298": "Chile"},
    )
    fonte = (await _propor_lista(env, client, ["Brasil", "Argentina", "Uruguai"], ["América do Sul"]))["lista_fonte"]
    assert fonte["filtro"]["relacao"] == "P17/P30" and fonte["filtro"]["itens_com_a_relacao"] == "3/3"
    assert fonte["possivelmente_faltando"] == ["Chile"] and fonte["fora_do_filtro"] == []
    assert client.hops == [False, True]


@pytest.mark.asyncio
async def test_nome_ambiguo_do_filtro_fica_com_o_candidato_para_o_qual_a_lista_aponta(env, downloads, monkeypatch):
    """"Série A": a busca põe o italiano primeiro; os itens listados apontam o brasileiro."""
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    serie_a = [("Q15804", "Serie A", "liga italiana", "Q15991303", []),
               ("Q206813", "Campeonato Brasileiro Série A", "liga brasileira", "Q15991303", [])]
    na_br = [(("P118",), "Q206813")]
    client = FakeWikimedia(
        ambiguous={"Série A": serie_a}, links={PAGE: ["Q155", "Q414", "Q77", "Q298"]},
        relations={"Q155": na_br, "Q414": na_br, "Q77": [(("P118",), "Q15804")], "Q298": na_br},
        labels={"Q298": "Chile"},
    )
    fonte = (await _propor_lista(env, client, ["Brasil", "Argentina", "Uruguai"], ["Série A"]))["lista_fonte"]
    assert fonte["filtro"]["valores"] == ["Campeonato Brasileiro Série A"] and fonte["filtro"]["relacao"] == "P118"
    assert fonte["fora_do_filtro"] == ["Uruguai"] and fonte["possivelmente_faltando"] == ["Chile"]


@pytest.mark.asyncio
async def test_filtro_que_nao_liga_a_maioria_da_lista_nao_aponta_faltantes(env, downloads, monkeypatch):
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    client = FakeWikimedia(
        ambiguous={"América do Sul": [SUL]}, links={PAGE: ["Q155", "Q414", "Q77", "Q298"]},
        relations={"Q155": [(("P30",), "Q18")], "Q298": [(("P30",), "Q18")]},
    )
    fonte = (await _propor_lista(env, client, ["Brasil", "Argentina", "Uruguai"], ["América do Sul"]))["lista_fonte"]
    assert fonte["filtro"] == {"conferido": False, "itens_com_a_relacao": "1/3"}
    assert "não foi conferido" in fonte["nota"] and "possivelmente_faltando" not in fonte
    assert client.hops == [False, True]


@pytest.mark.asyncio
async def test_falha_na_conferencia_da_lista_nao_derruba_a_proposta(env, downloads, monkeypatch):
    """A conferência é aviso: 429 da Wikipédia não vira falha de propor nem pergunta."""
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    client = FakeWikimedia(links_error=CompositionError("wikimedia_rate_limited", retry_after=18))
    result = await _propor_lista(env, client, ["Brasil", "Argentina"], ["América do Sul"])
    assert result["ok"] and result["operation_id"]
    assert result["lista_fonte"]["verificada"] is False and "wikimedia_rate_limited" in result["lista_fonte"]["nota"]


@pytest.mark.asyncio
async def test_falha_no_filtro_mantem_o_fora_da_fonte(env, downloads, monkeypatch):
    """Prazo estourado em members (medido ao vivo: 1042 ligadas) não apaga o que já foi conferido."""
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    client = FakeWikimedia(
        ambiguous={"América do Sul": [SUL]}, links={PAGE: ["Q155", "Q414"]},
        relations={"Q155": [(("P30",), "Q18")], "Q414": [(("P30",), "Q18")]},
    )

    async def lento(*args, **kwargs):
        raise CompositionError("wikimedia_timeout")

    client.members = lento
    fonte = (await _propor_lista(env, client, ["Brasil", "Argentina", "Uruguai"], ["América do Sul"]))["lista_fonte"]
    assert fonte["verificada"] and fonte["fora_da_fonte"] == ["Uruguai"]
    assert fonte["filtro"] == {"conferido": False, "motivo": "wikimedia_timeout"}
    assert "possivelmente_faltando" not in fonte


@pytest.mark.asyncio
async def test_lista_fonte_fora_da_wikipedia_nao_e_conferida(env, downloads, monkeypatch):
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    session = await _session(env)
    turn = await _turn(env, session)
    other = await _call(_executor(env, session, turn), "composicao_propor", itens=["Brasil"],
                        midia="bandeira", lista_fonte="https://example.org/lista")
    assert other["lista_fonte"]["verificada"] is False


@pytest.mark.asyncio
async def test_desligada_recusa_e_sem_turno_recusa(env, downloads, monkeypatch):
    off = Composicao(enabled=False)
    session = await _session(env)
    turn = await _turn(env, session)
    result = await _call(_executor(env, session, turn, cfg=off), "composicao_propor", itens=["Brasil"], midia="bandeira")
    assert result["motivo"] == "composition_disabled" and result["precisa_do_usuario"] is False
    no_turn = CompositionToolExecutor(db=env.db, store=env.store, user_id=session.user_id, session_id=session.id,
                                      turn_id=None, cfg=CFG)
    assert (await _call(no_turn, "composicao_montar"))["motivo"] == "sem_contexto"


# ── ligação com o laço do cérebro ─────────────────────────────────────────────
def test_montar_vira_arquivo_salvo_no_resumo_do_passo():
    from modules.desktop.ai_service import _summarize_tool_call

    tr = SimpleNamespace(error=None, result={"ok": True, "file_id": "f1", "name": "c.png", "size_bytes": 9,
                                              "versao_de": "f0", "estado": "complete", "faltam": []})
    entry = _summarize_tool_call("composicao_montar", {}, tr)
    assert entry["tool"] == "composicao_montar" and entry["file_id"] == "f1" and entry["versao_de"] == "f0"


@pytest.mark.asyncio
async def test_executor_por_turno_so_pega_as_composicao():
    from modules.desktop.ai_service import AIService

    class Base:
        async def execute_tool_call(self, call):
            return SimpleNamespace(name=call.name, result="base")

    fake = SimpleNamespace(db=object(), file_store=object(), settings=SimpleNamespace(neo_wikimedia_contact=""))
    routed = AIService._with_composition_tools(fake, Base(), user_id=None, session_id=None, turn_id=None)
    assert (await routed.execute_tool_call(ToolCall(name="web_search", arguments={}))).result == "base"
    composed = await routed.execute_tool_call(ToolCall(name="composicao_montar", arguments={}))
    assert composed.result["motivo"] == "sem_contexto"
    assert COMPOSITION_TOOL_NAMES == {"composicao_propor", "composicao_ajustar", "composicao_montar", "composicao_fotos"}


def test_classificador_e_server_tool_nunca_veem_as_composicao():
    # A executora é por turno: no trilho do SERVER_TOOL ela não existe.
    from core.router.intent_router import server_tool_can_run

    assert not any(server_tool_can_run(name, execution="server-side") for name in COMPOSITION_TOOL_NAMES)


def test_skill_so_aparece_com_a_composicao_ligada(monkeypatch):
    from core.skills.library import SkillLibrary
    from shared.config import get_settings

    library = SkillLibrary("skills", get_settings())
    library.load()
    entry = library.get("composicao-imagens")
    assert entry is not None and entry.kind == "tool_backed" and "composicao_montar" in entry.tools
    monkeypatch.setattr("shared.ajustes.ajustes", lambda: SimpleNamespace(composicao=Composicao(enabled=False)))
    assert not library.is_available(entry)
    monkeypatch.setattr("shared.ajustes.ajustes", lambda: SimpleNamespace(composicao=Composicao(enabled=True)))
    assert library.is_available(entry)
    # Num turno, o catálogo segue o mesmo `accepts_new` das tools: quem a tool
    # recusaria não vê a skill.
    from core.authority import TurnAuthority, bind_authority, reset_authority

    dono, outro = uuid4(), uuid4()
    monkeypatch.setattr("shared.ajustes.ajustes", lambda: SimpleNamespace(
        composicao=Composicao(enabled=True, enabled_users=[str(dono)])))
    assert library.is_available(entry)  # fora de turno (painel): só o enabled
    for usuario, visivel in ((dono, True), (outro, False)):
        token = bind_authority(TurnAuthority(user_id=usuario))
        try:
            assert library.is_available(entry) is visivel
        finally:
            reset_authority(token)


# ── geometria e roteamento (E2E de 30/11) ───────────────────────────────────
def test_geometria_so_vale_o_que_o_usuario_disse():
    from core.composition.tools import _geometria_dita, _numeros

    assert _numeros("quero 1500x650, ou 1.200 px") == {1500, 650, 1200}
    args = {"colunas": 4, "largura": 1500, "altura": 250, "fundo": "", "titulo": "", "sem_titulo": True}
    assert _geometria_dita(args, set()) == {"colunas": 4, "sem_titulo": True}
    assert _geometria_dita({"colunas": 0, "largura": 0, "altura": 0}, {0}) == {}
    assert _geometria_dita({"largura": 1500, "altura": 650}, {1500, 650}) == {"largura": 1500, "altura": 650}


@pytest.mark.asyncio
async def test_altura_zero_ou_inventada_fica_com_o_codigo(env, downloads, monkeypatch):
    """session-97979dee: "altura: 0" foi recusada e "altura: 250" deixou cada bandeira com 83 px."""
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    session = await _session(env)
    turn = await _turn(env, session, "Monta uma grade com as bandeiras de Brasil, Argentina e Uruguai, sem título.")
    tools = _executor(env, session, turn)
    zero = await _call(tools, "composicao_propor", itens=["Brasil", "Argentina", "Uruguai"], midia="bandeira",
                       colunas=2, largura=0, altura=0, titulo="")
    assert zero["ok"] and zero["layout"] == {"largura": 1500, "altura": 1500, "colunas": 2,
                                             "fundo": "#ffffff", "titulo": None}
    inventada = await _call(tools, "composicao_propor", itens=["Brasil", "Argentina", "Uruguai"], midia="bandeira",
                            colunas=2, largura=1500, altura=250)
    assert inventada["layout"]["altura"] == 1500  # células quadradas: 2 linhas de 750 px
    dita = await _turn(env, session, "Agora com 900 de altura.")
    ajuste = await _call(_executor(env, session, dita), "composicao_ajustar", altura=900, largura=0)
    assert ajuste["layout"]["altura"] == 900 and ajuste["layout"]["largura"] == 1500


def test_pedido_de_logos_numa_fila_carrega_a_composicao_e_nao_a_playlist(monkeypatch):
    """session-7ec3a2d8: o "fila" da playlists venceu e o cérebro desenhou os logos."""
    from core.skills.library import SkillLibrary
    from shared.config import get_settings

    monkeypatch.setattr("shared.ajustes.ajustes", lambda: SimpleNamespace(composicao=Composicao(enabled=True)))
    library = SkillLibrary("skills", get_settings())
    library.load()
    pedido = "Monta uma imagem com os logos da Petrobras, Vale, Itaú, Embraer e Natura numa fila só, fundo branco, sem título."
    assert library.keyword_match(pedido) == "composicao-imagens"
    assert library.keyword_match("o que tem na minha fila de música?") == "playlists"


# ── "todos de X" sem lista_fonte (reteste de 30/11, bloco E) ───────────────
#: com o Chile, que a conferência aponta e o ajuste põe.
MUNDO_SUL = {**WORLD, "Chile": ("Q298", "Chile", "Q6256", ["Flag of Chile.svg"])}
ARTIGO_SUL = ("ptwiki", "América do Sul")


def _sul(**extra):
    no_sul = [(("P30",), "Q18")]
    return FakeWikimedia(
        world=MUNDO_SUL, ambiguous={"América do Sul": [SUL]}, sitelinks={"Q18": {"ptwiki": "América do Sul"}},
        links={ARTIGO_SUL: ["Q155", "Q414", "Q77", "Q298", "Q16"]},
        relations={"Q155": no_sul, "Q414": no_sul, "Q77": no_sul, "Q298": no_sul, "Q16": [(("P30",), "Q49")]},
        labels={"Q298": "Chile", "Q77": "Uruguai"}, **extra,
    )


@pytest.mark.asyncio
async def test_conjunto_sem_filtro_e_recusado_sem_pedir_nada_ao_usuario(env, downloads, monkeypatch):
    """A lista do "todos de X" é do modelo: sem o grupo, o código não tem o que conferir."""
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    session = await _session(env)
    turn = await _turn(env, session, "Monta uma grade com as bandeiras de todos os países da América do Sul.")
    refused = await _call(_executor(env, session, turn, client=_sul()), "composicao_propor",
                          itens=["Brasil", "Argentina", "Uruguai"], midia="bandeira", lista="conjunto")
    assert refused["ok"] is False and refused["motivo"] == "conjunto_sem_filtro"
    assert refused["precisa_do_usuario"] is False and "filtro" in refused["mensagem"]
    assert await bloco_para_o_cerebro(env.db, env.store, session.id, session.user_id) == ""


@pytest.mark.asyncio
async def test_conjunto_confere_pelo_artigo_do_grupo_e_o_desfecho_diz_o_que_falta(env, downloads, monkeypatch):
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    session = await _session(env)
    turn = await _turn(env, session, "Monta uma grade com as bandeiras de todos os países da América do Sul.")
    client = _sul()
    tools = _executor(env, session, turn, client=client)
    proposal = await _call(tools, "composicao_propor", itens=["Brasil", "Argentina", "Uruguai"], midia="bandeira",
                           lista="conjunto", filtro=["América do Sul"])
    fonte = proposal["lista_fonte"]
    # Sem lista_fonte, o artigo é o do próprio valor do filtro (sitelink de Q18).
    assert client.pages == [ARTIGO_SUL] and fonte["fonte"] == "https://pt.wikipedia.org/wiki/Am%C3%A9rica_do_Sul"
    assert fonte["filtro"]["conferido"] and fonte["filtro"]["relacao"] == "P30"
    assert fonte["possivelmente_faltando"] == ["Chile"] and "_faltando" not in fonte and "_grupo" not in fonte
    assert "podem faltar: Chile" in proposal["proximo"] and proposal["lista"] == {"conferida": True, "pode_faltar": ["Chile"]}
    done = await _call(tools, "composicao_montar")
    assert done["estado"] == "complete"
    assert "A conferência da lista achou 1 que pode faltar: Chile." in done["texto_do_estado"]
    assert {"texto": "A conferência da lista achou 1 que pode faltar: Chile.", "fatos": ["Chile"]} in done["desfecho"]["partes"]
    assert "pode faltar Chile" in await bloco_para_o_cerebro(env.db, env.store, session.id, session.user_id)
    # Com o Chile posto, a lista confere e o desfecho diz isso.
    second = await _turn(env, session, "põe o Chile")
    tools = _executor(env, session, second, client=client)
    ajuste = await _call(tools, "composicao_ajustar", adicionar=["Chile"])
    assert ajuste["lista"] == {"conferida": True, "pode_faltar": []} and "faltar" not in ajuste["proximo"]
    done = await _call(tools, "composicao_montar")
    assert "nenhum item de América do Sul ficou de fora" in done["texto_do_estado"]


@pytest.mark.asyncio
async def test_item_que_o_usuario_tirou_nao_volta_como_faltando(env, downloads, monkeypatch):
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    session = await _session(env)
    turn = await _turn(env, session)
    client = _sul()
    await _call(_executor(env, session, turn, client=client), "composicao_propor", itens=["Brasil", "Argentina", "Chile"],
                midia="bandeira", lista="conjunto", filtro=["América do Sul"])
    second = await _turn(env, session, "tira o Chile")
    tools = _executor(env, session, second, client=client)
    await _call(tools, "composicao_ajustar", remover=["Chile"])
    done = await _call(tools, "composicao_montar")
    # Uruguai a conferência apontou e ninguém tirou; o Chile ele tirou de propósito.
    assert "1 que pode faltar: Uruguai." in done["texto_do_estado"] and "Chile" not in done["texto_do_estado"]


@pytest.mark.asyncio
async def test_grupo_sem_relacao_confere_pelo_tipo_entre_as_ligadas_do_artigo(env, downloads, monkeypatch):
    """ "Todos os clubes do Mundial 2025": o clube não aponta o torneio, o artigo do torneio
    liga os clubes. Sem relação, o filtro é o grupo e vale o tipo das ligadas."""
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    copa = ("Q113", "Copa América de 2024", "torneio", "Q500834", [])
    client = FakeWikimedia(
        world=MUNDO_SUL, ambiguous={"Copa América de 2024": [copa]}, sitelinks={"Q113": {"ptwiki": "Copa América de 2024"}},
        links={PAGE: ["Q155", "Q414", "Q298", "Q113", "Q999"]}, kinds={"Q999": "Q5"}, labels={"Q298": "Chile"},
    )
    result = await _propor_lista_sem_fonte(env, client, ["Brasil", "Argentina", "Uruguai"], ["Copa América de 2024"])
    fonte = result["lista_fonte"]
    assert client.pages == [PAGE] and client.paths_seen == [()]
    assert fonte["filtro"]["conferido"] and fonte["filtro"]["relacao"] == "ligadas pelo artigo do grupo"
    # O torneio e a pessoa (Q999) ligados pelo artigo não são do tipo dos itens.
    assert fonte["possivelmente_faltando"] == ["Chile"] and fonte["fora_da_fonte"] == ["Uruguai"]


async def _propor_lista_sem_fonte(env, client, itens, filtro, cfg=CFG):
    session = await _session(env)
    turn = await _turn(env, session)
    return await _call(_executor(env, session, turn, client=client, cfg=cfg), "composicao_propor",
                       itens=itens, midia="bandeira", lista="conjunto", filtro=filtro)


@pytest.mark.asyncio
async def test_artigo_largo_demais_nao_aponta_faltantes_e_o_desfecho_diz_que_nao_conferiu(env, downloads, monkeypatch):
    estreito = CFG.model_copy(update={"lista_faltando_max": 0})
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=estreito))
    session = await _session(env)
    turn = await _turn(env, session)
    tools = _executor(env, session, turn, client=_sul(), cfg=estreito)
    proposal = await _call(tools, "composicao_propor", itens=["Brasil", "Argentina", "Uruguai"], midia="bandeira",
                           lista="conjunto", filtro=["América do Sul"])
    fonte = proposal["lista_fonte"]
    assert fonte["filtro"]["conferido"] is False and "possivelmente_faltando" not in fonte
    done = await _call(tools, "composicao_montar")
    assert "Não consegui conferir se a lista está completa." in done["texto_do_estado"]


@pytest.mark.asyncio
async def test_lista_nomeada_nao_e_conferida_nem_ganha_linha_no_desfecho(env, downloads, monkeypatch):
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    session = await _session(env)
    turn = await _turn(env, session, "bandeiras de Brasil, Argentina e Uruguai")
    client = _sul()
    tools = _executor(env, session, turn, client=client)
    proposal = await _call(tools, "composicao_propor", itens=["Brasil", "Argentina", "Uruguai"], midia="bandeira",
                           lista="nomeada")
    assert "lista_fonte" not in proposal and client.pages == []
    done = await _call(tools, "composicao_montar")
    assert "lista" not in done["texto_do_estado"].casefold()


@pytest.mark.asyncio
async def test_filtro_em_frase_acha_o_artigo_pela_busca_e_descarta_o_que_nao_liga_os_itens(env, downloads, monkeypatch):
    """session-c7490d7a: "países soberanos da América do Sul" não é entidade; a busca de
    texto acha o artigo, e só vale o que liga a maioria dos itens."""
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    client = _sul()
    frase = "países soberanos da América do Sul"
    lista = ("ptwiki", "Lista de países da América do Sul")
    client.pages_found = {frase: ["Copa América", "Lista de países da América do Sul"]}
    client.links = {("ptwiki", "Copa América"): ["Q16"], lista: ["Q155", "Q414", "Q77", "Q298"]}
    result = await _propor_lista_sem_fonte(env, client, ["Brasil", "Argentina", "Uruguai"], [frase])
    fonte = result["lista_fonte"]
    assert client.pages == [("ptwiki", "Copa América"), lista]
    assert fonte["fonte"].endswith("Lista_de_pa%C3%ADses_da_Am%C3%A9rica_do_Sul")
    assert fonte["filtro"]["conferido"] and fonte["possivelmente_faltando"] == ["Chile"]
    client.links = {("ptwiki", "Copa América"): ["Q16"], lista: ["Q16"]}
    nenhum = await _propor_lista_sem_fonte(env, client, ["Brasil", "Argentina"], [frase])
    assert nenhum["lista_fonte"]["verificada"] is False


@pytest.mark.asyncio
async def test_operation_id_copiado_errado_vale_a_vigente(env, downloads, monkeypatch):
    """session-dda50480: "de6b8e62…" virou "6de8b62e…" e a montagem foi recusada."""
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    session = await _session(env)
    turn = await _turn(env, session)
    tools = _executor(env, session, turn)
    await _call(tools, "composicao_propor", itens=["Brasil", "Argentina"], midia="bandeira", lista="nomeada")
    ajuste = await _call(tools, "composicao_ajustar", operation_id=str(uuid4()), fundo="#000000")
    assert ajuste["ok"] and ajuste["versao"] == 2
    done = await _call(tools, "composicao_montar", operation_id=str(uuid4()))
    assert done["estado"] == "complete" and done["versao"] == 2
    other = await _session(env)
    alheio = await _call(_executor(env, other, await _turn(env, other)), "composicao_montar",
                         operation_id=done["operation_id"])
    assert alheio["motivo"] == "sem_composicao"


@pytest.mark.asyncio
async def test_conjunto_refeito_como_nomeada_no_mesmo_turno_continua_conferido(env, downloads, monkeypatch):
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    session = await _session(env)
    turn = await _turn(env, session, "todos os países da América do Sul")
    client = _sul()
    tools = _executor(env, session, turn, client=client)
    await _call(tools, "composicao_propor", itens=["Brasil", "Argentina", "Uruguai"], midia="bandeira",
                lista="conjunto", filtro=["América do Sul"])
    again = await _call(tools, "composicao_propor", itens=["Brasil", "Argentina", "Uruguai"], midia="bandeira",
                        lista="nomeada", filtro=[])
    assert again["versao"] == 2 and again["lista"] == {"conferida": True, "pode_faltar": ["Chile"]}
    # Outro turno, outro pedido: a declaração é a nova.
    second = await _turn(env, session, "agora só Brasil e Argentina")
    novo = await _call(_executor(env, session, second, client=client), "composicao_propor",
                       itens=["Brasil", "Argentina"], midia="bandeira", lista="nomeada")
    assert "lista" not in novo


# ── a declaração "nomeada" é conferida (reteste de 30/11, b92184d3) ─────────
def test_nomeados_pela_palavra_propria_de_cada_item():
    from core.composition.tools import _nomeados

    selecoes = ["Seleção Japonesa de Futebol", "Seleção Brasileira de Futebol", "Seleção Sueca de Futebol",
                "Seleção Canadense de Futebol", "Seleção Sul-Africana de Futebol"]
    pedido_a = ("Crie uma imagem sem título com os emblemas das seleções masculinas de futebol de Japão, Brasil, "
                "Suécia, Canadá e África do Sul, lado a lado. Mostre a lista antes de gerar.")
    assert len(_nomeados(selecoes, [pedido_a], 0.5)) == 4  # "Japonesa" ↔ "Japão" não casa; 4 de 5 bastam
    clubes = ["Sociedade Esportiva Palmeiras", "Clube de Regatas do Flamengo", "Fluminense Football Club",
              "Botafogo de Futebol e Regatas"]
    pedido_f = "Monta os escudos de todos os clubes brasileiros que jogaram o Mundial de Clubes de 2025, lado a lado, sem título."
    assert _nomeados(clubes, [pedido_f], 0.5) == []
    logos = ["Petrobras", "Vale S.A.", "Itaú Unibanco", "Embraer", "Natura"]
    pedido_d = "Monta uma imagem com os logos da Petrobras, Vale, Itaú, Embraer e Natura numa fila só, fundo branco, sem título."
    assert _nomeados(logos, [pedido_d], 0.5) == logos


@pytest.mark.asyncio
async def test_nomeada_sem_os_nomes_nas_mensagens_e_recusada_e_o_conjunto_passa(env, downloads, monkeypatch):
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    session = await _session(env)
    turn = await _turn(env, session, "Monta uma grade com as bandeiras de todos os países da América do Sul.")
    client = _sul()
    tools = _executor(env, session, turn, client=client)
    refused = await _call(tools, "composicao_propor", itens=["Brasil", "Argentina", "Uruguai"], midia="bandeira",
                          lista="nomeada")
    assert refused["ok"] is False and refused["motivo"] == "lista_nao_nomeada" and refused["precisa_do_usuario"] is False
    assert "0 de 3" in refused["mensagem"] and "conjunto" in refused["mensagem"]
    ok = await _call(tools, "composicao_propor", itens=["Brasil", "Argentina", "Uruguai"], midia="bandeira",
                     lista="conjunto", filtro=["América do Sul"])
    assert ok["lista"] == {"conferida": True, "pode_faltar": ["Chile"]}
    # Nomes escritos numa mensagem anterior da conversa também valem.
    second = await _turn(env, session, "agora só esses dois, de novo")
    named = await _call(_executor(env, session, second, client=client), "composicao_propor",
                        itens=["Brasil", "Argentina"], midia="bandeira", lista="nomeada")
    assert named["ok"] is False  # Brasil e Argentina nunca foram escritos por ele
    third = await _turn(env, session, "faz com Brasil e Argentina")
    assert (await _call(_executor(env, session, third, client=client), "composicao_propor",
                        itens=["Brasil", "Argentina"], midia="bandeira", lista="nomeada"))["ok"]


@pytest.mark.asyncio
async def test_livre_diz_que_a_escolha_foi_do_neo(env, downloads, monkeypatch):
    monkeypatch.setattr("core.composition.tools.ajustes", lambda: SimpleNamespace(composicao=CFG))
    session = await _session(env)
    turn = await _turn(env, session, "Monta as bandeiras de uns três países quaisquer.")
    tools = _executor(env, session, turn)
    proposal = await _call(tools, "composicao_propor", itens=["Brasil", "Argentina", "Uruguai"], midia="bandeira",
                           lista="livre")
    assert proposal["ok"] and "lista" not in proposal
    done = await _call(tools, "composicao_montar")
    assert "Os itens foram escolhidos por mim; a lista não foi conferida." in done["texto_do_estado"]
