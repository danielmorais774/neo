"""O adaptador de foto: o que prova que a imagem é do item (docs/busca-por-item-plan.md §4.5)."""
import io
from types import SimpleNamespace

import pytest
from PIL import Image

from core.composition.collect import Download
from core.composition.contract import MediaRef
from core.composition.png import CompositionError
from core.composition.resolver import Candidate, Resolution, Resolved
from core.conectores import openverse
from core.lote import imagem as mod
from core.lote.gerente import FonteFora, NaoAchou, Pausa, Transitorio
from core.lote.imagem import AdaptadorImagem, cita_so, decidir
from core.lote.livro import Lote
from shared.ajustes import Ajustes

RACAS = ["Shih-tzu", "Lulu da Pomerânia", "Pastor-alemão", "Poodle"]


def foto(cor="red", lado=400):
    saida = io.BytesIO()
    Image.new("RGB", (lado, lado), cor).save(saida, "JPEG")
    return saida.getvalue()


class Publico:
    def __init__(self, respostas):
        self.respostas, self.pedidas = respostas, []

    async def get(self, url):
        self.pedidas.append(url)
        valor = self.respostas.get(url, CompositionError("source_unavailable"))
        if isinstance(valor, Exception):
            raise valor
        return Download(valor, url)


class Web:
    def __init__(self, resultados=(), erro=None):
        self.resultados, self.erro, self.consultas = resultados, erro, []

    async def search(self, consulta, **kw):
        self.consultas.append((consulta, kw["category"]))
        return {"error": self.erro} if self.erro else {"results": list(self.resultados)}


def ref(arquivo, *, livre=True, a_conferir=False):
    return MediaRef(url=f"https://c/{arquivo}", arquivo=arquivo, origem="P18", livre=livre, a_conferir=a_conferir)


def adaptador(respostas=None, web=None, nomes=RACAS, uso="qualquer", contexto="raça de cachorro"):
    salvos = []

    async def guardar(nome, dados, mime, origem):
        salvos.append((nome, mime, origem))
        return {"file_id": f"id{len(salvos)}", "name": nome, "size_bytes": len(dados)}

    ad = AdaptadorImagem(
        lote=Lote.de_nomes("imagem", nomes, contexto=contexto, contexto_en="dog breed", uso=uso), cfg=Ajustes().lote,
        composicao=Ajustes().composicao, guardar=guardar, web=web,
        wikimedia=SimpleNamespace(), publico=Publico(respostas or {}),
    )
    ad.salvos = salvos
    return ad


@pytest.mark.parametrize("titulo, nome, vale", [
    ("Cachorro mistura de shih-tzu com Lulu da Pomerânia?", "Shih-tzu", False),  # o caso da c3659794
    ("Shih Tzu filhote", "Shih-tzu", True),
    ("Filhotes de shih-tzus", "Shih-tzu", True),
    ("Dois poodles no parque", "Poodle", True),
    ("alarm-clock-check", "Poodle", False),
    ("Pastor alemão capa preta", "Pastor-alemão", True),
    ("Pastor belga", "Pastor-alemão", False),
])
def test_titulo_prova_um_item_so(titulo, nome, vale):
    assert cita_so(titulo, nome, [r for r in RACAS if r != nome]) is vale


def test_nome_curto_dentro_do_longo_nao_e_outro_item():
    assert cita_so("Spitz alemão anão", "Spitz alemão", ["Spitz"])
    assert cita_so("Spitz japonês", "Spitz", ["Spitz alemão"])
    assert not cita_so("Spitz alemão", "Spitz", ["Spitz alemão"])


CAPITAL, MONUMENTO, RACA = "capital do Nordeste brasileiro", "monumento landmark", "raça de cachorro dog breed"


@pytest.mark.parametrize("caso, contexto, escolhido, candidatos, pelo_tipo, fica", [
    # candidatos: {qid: (descrição, notoriedade)}
    ("boxer", RACA, None, {"Q1": ("praticante de boxe", 100), "Q2": ("raça de cães", 70)}, True, "Q2"),
    ("border collie", RACA, "Q1", {"Q1": ("cão de pastoreio", 70), "Q2": ("filme", 2)}, True, "Q1"),
    ("Kansas, a banda", "banda de rock", "Q1", {"Q1": ("banda de rock", 45), "Q2": ("estado dos EUA", 250)}, True, "Q1"),
    ("Natal, a cidade", "cidade city", "Q1", {"Q1": ("município do Brasil", 100), "Q2": ("feriado", 220)}, True, "Q1"),
    ("Natal, sem a lista", "cidade city", "Q2", {"Q1": ("município do Brasil", 100), "Q2": ("feriado", 220)}, False, None),
    ("São Luís, sem a lista", CAPITAL, "Q2",
     {"Q1": ("município brasileiro, capital do Maranhão", 90), "Q2": ("cidade do Missouri", 150)}, False, "Q1"),
    ("Cristo Redentor", MONUMENTO, "Q1", {"Q1": ("estátua no Rio de Janeiro", 120), "Q2": ("monumento", 2)}, True, "Q1"),
    ("Torre Eiffel, o quadro", MONUMENTO, "Q2", {"Q1": ("torre de ferro em Paris", 200), "Q2": ("pintura", 3)}, True, "Q1"),
    ("Coliseu", "", None, {"Q1": ("anfiteatro em Roma", 170), "Q2": ("casa de shows", 12)}, True, "Q1"),
    ("Mercúrio", MONUMENTO, "Q3",
     {"Q1": ("planeta", 250), "Q2": ("elemento químico", 200), "Q3": ("pintura", 2)}, True, None),
    ("ninguém é conhecido", "", None, {"Q1": ("a", 9), "Q2": ("b", 1)}, True, None),
])
def test_decisao_combina_tipo_contexto_e_notoriedade(caso, contexto, escolhido, candidatos, pelo_tipo, fica):
    item = Resolved(
        caso, "resolvido" if escolhido else "ambiguo", escolhido, descricao=candidatos[escolhido][0] if escolhido else "",
        alternativas=[Candidate(q, q, d) for q, (d, _) in candidatos.items() if q != escolhido],
    )
    cfg, notas = Ajustes().lote, {q: n for q, (_, n) in candidatos.items()}
    sem_nota = decidir(item, contexto, None, cfg, pelo_tipo=pelo_tipo)
    assert sem_nota in (None, fica)  # sem a notoriedade, ou acerta ou se abstém
    assert (sem_nota or decidir(item, contexto, notas, cfg, pelo_tipo=pelo_tipo)) == fica


@pytest.mark.asyncio
async def test_grupo_limitado_pede_pausa_em_vez_de_ir_um_a_um(monkeypatch):
    async def limitado(nomes, *a, **k):
        raise CompositionError("rate_limited", retry_after=7)

    monkeypatch.setattr(mod, "resolve", limitado)
    with pytest.raises(Pausa) as pausa:
        await adaptador().preparar(RACAS)
    assert pausa.value.segundos == 7


@pytest.mark.asyncio
async def test_lista_mista_nao_entrega_o_quadro_no_lugar_da_torre(monkeypatch):
    async def resolver(nomes, *a, **k):
        return Resolution([
            Resolved("Torre Eiffel", "resolvido", "Q3", "A Torre Eiffel", "pintura de Seurat", fontes=[ref("quadro.jpg")],
                     alternativas=[Candidate("Q1", "Torre Eiffel", "torre de ferro em Paris")]),
            Resolved("Mercúrio", "resolvido", "Q4", "Mercúrio", "pintura", fontes=[ref("pintura.jpg")],
                     alternativas=[Candidate("Q5", "Mercúrio", "planeta"), Candidate("Q6", "Mercúrio", "elemento químico")]),
        ], "Q3305213", 1, 0, [], {}, {})

    async def por_id(escolhas, *a, **k):
        return [Resolved(n, "resolvido", q, n, "torre", fontes=[ref("torre.jpg")]) for n, q in escolhas]

    async def notoriedade(qids):
        return {"Q1": 200, "Q3": 3, "Q4": 1, "Q5": 250, "Q6": 180}

    monkeypatch.setattr(mod, "resolve", resolver)
    monkeypatch.setattr(mod, "resolve_entities", por_id)
    ad = adaptador({"https://c/torre.jpg": foto()}, nomes=["Torre Eiffel", "Mercúrio"], contexto="monumento")
    ad._wikimedia = SimpleNamespace(notoriedade=notoriedade)

    async def sem_credito(_):
        pass

    ad._buscar_creditos = sem_credito
    await ad.preparar(["Torre Eiffel", "Mercúrio"])
    await ad.tentar("wikidata", "Torre Eiffel", frozenset())
    assert ad._publico.pedidas == ["https://c/torre.jpg"]
    with pytest.raises(NaoAchou, match="ambiguo"):
        await ad.tentar("wikidata", "Mercúrio", frozenset())


def test_etiqueta_prova_o_contexto_mas_nao_o_nome():
    # Ao vivo em 02/12: a praça do Pátio do Colégio saiu como "Bandeira de São Paulo".
    ad = adaptador(nomes=["Bandeira de São Paulo"], contexto="estado brasileiro")
    assert not ad._do_item("São Paulo City started here", "Bandeira de São Paulo", "bandeira estado brazil")
    assert ad._do_item("Bandeira de São Paulo", "Bandeira de São Paulo", "estado brazil")


@pytest.mark.asyncio
async def test_simbolo_nao_aceita_a_imagem_do_artigo():
    ad = adaptador(nomes=["Ceará", "Bahia"], contexto="estado do Brasil")
    ad.lote.midia = "bandeira"
    ad._midia, ad._palavras_da_midia = mod.MIDIAS["bandeira"]
    ad._entidades["ceara"] = Resolved("Ceará", "resolvido", "Q1", "Ceará", fontes=[ref("praia.jpg", a_conferir=True)])
    with pytest.raises(NaoAchou):
        await ad.tentar("wikidata", "Ceará", frozenset())
    assert ad._consulta("Ceará", "estado do Brasil") == "bandeira Ceará estado do Brasil"
    assert not ad._do_item("Ceará, estado do Brasil", "Ceará") and ad._do_item("Bandeira do Ceará, estado do Brasil", "Ceará")


@pytest.mark.parametrize("titulo, nome, vale", [
    ("Rottweiler Waffelstrickmütze – Warm Gefütterte", "Rottweiler", False),  # gorro de marca, ao vivo em 02/12
    ("Rottweiler: conheça a raça", "Rottweiler", True),
    ("Rottweiler dog portrait", "Rottweiler", True),
])
def test_titulo_precisa_falar_do_contexto(titulo, nome, vale):
    assert adaptador(nomes=["Rottweiler", "Poodle"])._do_item(titulo, nome) is vale


@pytest.mark.asyncio
async def test_ambiguo_de_verdade_mostra_as_opcoes():
    ad = adaptador(nomes=["Mercúrio"], contexto="", web=Web([{"title": "Mercúrio", "media_url": "https://w/1.jpg"}]))
    ad.lote.contexto_en = ""
    ad._entidades["mercurio"] = Resolved("Mercúrio", "ambiguo", alternativas=[
        Candidate("Q1", "Mercúrio", "planeta"), Candidate("Q2", "Mercúrio", "elemento químico")])
    for fonte in ("wikidata", "web"):
        with pytest.raises(NaoAchou, match="ambiguo") as erro:
            await ad.tentar(fonte, "Mercúrio", frozenset())
        assert erro.value.detalhe == "Mercúrio (planeta); Mercúrio (elemento químico)"


@pytest.mark.asyncio
async def test_foto_da_entidade_com_credito(monkeypatch):
    async def resolver(nomes, *a, **k):
        return Resolution([Resolved(n, "resolvido", f"Q{i}", n, "raça", fontes=[ref(f"{i}.jpg")])
                           for i, n in enumerate(nomes)], "Q38672", 1, 0, [], {}, {})

    monkeypatch.setattr(mod, "resolve", resolver)
    ad = adaptador({"https://c/0.jpg": foto()})

    async def creditos(arquivos):
        ad._creditos["0.jpg"] = {"licenca": "CC BY 4.0", "autor": "Ana", "pagina": "https://commons/0", "licenca_url": ""}

    ad._buscar_creditos = creditos
    await ad.preparar(RACAS)
    achado = await ad.tentar("wikidata", "Shih-tzu", frozenset())
    dado = await achado.guardar()
    assert dado["identidade"] == "entidade" and dado["licenca"] == "CC BY 4.0" and dado["licenca_conferida"]
    assert "Ana" in dado["atribuicao"] and ad.salvos[0][:2] == ("Shih-tzu.jpg", "image/jpeg")
    with pytest.raises(NaoAchou, match="arquivo_repetido"):
        await ad.tentar("wikidata", "Shih-tzu", frozenset({achado.chave}))


@pytest.mark.asyncio
async def test_grupo_nao_resolvido_tenta_o_item_sozinho(monkeypatch):
    pedidos = []

    async def resolver(nomes, *a, **k):
        pedidos.append(list(nomes))
        if len(nomes) > 1:
            raise CompositionError("resolution_timeout")
        return Resolution([Resolved(nomes[0], "nao_encontrado")], None, 1, 0, [], {}, {})

    monkeypatch.setattr(mod, "resolve", resolver)
    ad = adaptador()
    await ad.preparar(RACAS)
    with pytest.raises(NaoAchou, match="nao_encontrado"):
        await ad.tentar("wikidata", "Poodle", frozenset())
    assert pedidos == [RACAS, RACAS, ["Poodle"]]  # o grupo tem uma segunda chance antes


@pytest.mark.asyncio
async def test_erro_que_passa_e_erro_do_arquivo_sao_diferentes():
    ad = adaptador({"https://c/a.jpg": CompositionError("source_timeout"), "https://c/b.jpg": b"<html>",
                    "https://c/m.jpg": foto(lado=80), "https://c/q.jpg": CompositionError("rate_limited")})
    for nome, arquivo in (("Poodle", "a.jpg"), ("Shih-tzu", "b.jpg"), ("Pastor-alemão", "m.jpg"), ("Lulu da Pomerânia", "q.jpg")):
        ad._entidades[mod.dobrar(nome)] = Resolved(nome, "resolvido", "Q1", nome, fontes=[ref(arquivo)])
    for nome, erro, motivo in (
        ("Poodle", Transitorio, "source_timeout"), ("Shih-tzu", NaoAchou, "invalid_image"),
        ("Pastor-alemão", NaoAchou, "imagem_pequena"), ("Lulu da Pomerânia", Pausa, "rate_limited"),
    ):
        with pytest.raises(erro, match=motivo):
            await ad.tentar("wikidata", nome, frozenset())


@pytest.mark.asyncio
async def test_web_so_aceita_titulo_do_item_e_marca_licenca_nao_conferida():
    web = Web([
        {"title": "Mistura de shih-tzu com Lulu da Pomerânia", "media_url": "https://w/1.jpg", "url": "p1"},
        {"title": "alarm-clock-check", "media_url": "https://w/2.svg", "url": "p2"},
        {"title": "Shih Tzu: tudo sobre a raça", "media_url": "https://w/3.jpg", "url": "p3"},
    ])
    ad = adaptador({"https://w/3.jpg": foto()}, web=web)
    dado = await (await ad.tentar("web", "Shih-tzu", frozenset())).guardar()
    assert ad._publico.pedidas == ["https://w/3.jpg"] and web.consultas == [("Shih-tzu raça de cachorro", "images")]
    assert dado["identidade"] == "titulo" and dado["licenca_conferida"] is False and dado["pagina"] == "p3"


@pytest.mark.asyncio
async def test_uso_comercial_tira_a_web_e_a_midia_restrita():
    ad = adaptador(web=Web(), uso="comercial")
    assert ad.fontes == ("wikidata", "openverse")
    ad._entidades["poodle"] = Resolved("Poodle", "resolvido", "Q1", "Poodle", fontes=[ref("r.jpg", livre=False)])
    with pytest.raises(NaoAchou):
        await ad.tentar("wikidata", "Poodle", frozenset())


@pytest.mark.asyncio
async def test_cota_do_openverse_tira_a_fonte_e_queda_repete(monkeypatch):
    respostas = iter([([], 0, openverse.SEM_COTA), ([], 0, "ConnectTimeout: x")])

    async def buscar(*a, **k):
        return next(respostas)

    monkeypatch.setattr(openverse, "buscar", buscar)
    ad = adaptador()
    with pytest.raises(FonteFora, match="cota"):
        await ad.tentar("openverse", "Poodle", frozenset())
    with pytest.raises(Transitorio):
        await ad.tentar("openverse", "Poodle", frozenset())
