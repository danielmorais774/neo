"""`playlist_youtube`: a playlist que a extensão toca sozinha (docs/musica-playlist-ext-plan.md).

O que se garante aqui:
  * a lista sai do CADASTRO, por código — link da música, senão o da fila antiga,
    senão a busca (com teto), e o link achado fica gravado;
  * a tool só vai à mesa com o anúncio do desktop, e vai sozinha quando a extensão
    já tem playlist (o "próxima" do turno seguinte);
  * o estado que a extensão devolve volta ao cérebro como passo do turno.

Caso real: session-21a04c95 (23/11) — a fila remontada à mão a cada turno, vigia
num vídeo e handoff tocando outro, "próxima" na guia do vídeo do usuário.
"""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace

import pytest

from core.authority.risk import ATUACAO, FONTE_EXTERNA, classes_of
from core.router.intent_router import SKILL_OWNED_TOOL_PREFIXES
from core.skills.music import playlist_ext as pe
from modules.desktop import ai_service as svc
from modules.desktop.tools import DESKTOP_TOOLS

TOOL = next(t for t in DESKTOP_TOOLS if t.name == "playlist_youtube")
ANUNCIA = {"client_tools": json.dumps(["read_user_file", "playlist_youtube"])}
UID = uuid.uuid4()
PL_ID = str(uuid.uuid4())


def _t(nome):
    return SimpleNamespace(name=nome)


# ── dublês do cadastro e da busca ────────────────────────────────────────────


class Servico:
    """Só o que o montador usa do DatasetService: list_rows e update_row."""

    def __init__(self, tabelas):
        self.tabelas = tabelas
        self.gravados = []

    async def list_rows(self, ds, *, user_id, filtro=None, ordem=None, limite=200, busca=None):
        linhas = list(self.tabelas.get(ds.slug, []))
        for campo, valor in (filtro or {}).items():
            linhas = [x for x in linhas if str(x.get(campo)) == str(valor)]
        if ordem:
            campo = ordem.split()[0]
            linhas.sort(key=lambda x: (x.get(campo) is None, x.get(campo) or 0))
        return {"linhas": linhas}

    async def update_row(self, ds, *, user_id, row_id, campos, actor):
        self.gravados.append((ds.slug, str(row_id), campos))
        return {"ok": True}


class Registro:
    def __init__(self, slugs):
        self.slugs = slugs

    async def get(self, slug, *, user_id):
        return SimpleNamespace(slug=slug) if slug in self.slugs else None


class YouTube:
    is_configured = True

    def __init__(self, achados):
        self.achados = achados
        self.consultas = []

    async def search_video(self, q):
        self.consultas.append(q)
        vid = self.achados.get(q)
        return SimpleNamespace(id=vid, title="Achado " + q, channel="Canal") if vid else None


def _musica(ordem, titulo, artista, link=None, pl=PL_ID):
    return {"id": str(uuid.uuid4()), "ordem": ordem, "titulo": titulo, "artista": artista,
            "link": link, "playlist": pl, "playlist_nome": "Mix do YouTube"}


def _montador(tabelas, achados=None, buscas_max=25):
    servico = Servico(tabelas)
    m = pe.MontadorPlaylist(
        db=object(), registry=Registro(set(tabelas)), user_id=UID,
        youtube=YouTube(achados or {}), buscas_max=buscas_max,
    )
    m._service = servico
    return m, servico


TABELAS = {
    "playlists": [{"id": PL_ID, "nome": "Mix do YouTube", "link": None},
                  {"id": str(uuid.uuid4()), "nome": "Churrasco", "link": None}],
    "musicas": [
        _musica(3, "Six", "All That Remains"),
        _musica(1, "No Matter What", "Papa Roach", link="https://youtu.be/YQ7Bm2r0Tws"),
        _musica(2, "Everything", "Bridge To Grace"),
        _musica(None, "Right Here", "Ashes Remain"),
        _musica(4, "Sumida", "Ninguém"),
    ],
    "fila": [{"musica_titulo": "six", "link": "https://www.youtube.com/watch?v=QjG_Dh8C6vM", "posicao": 5}],
}


# ── montagem ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_tocar_monta_a_lista_pelo_cadastro_na_ordem():
    m, servico = _montador(TABELAS, {"Bridge To Grace Everything": "s0_6K4UQ2oY",
                                     "Ashes Remain Right Here": "RRRRRRRRRRR"})
    r = await m.montar({"acao": "tocar", "playlist": "mix do youtube"})
    assert r.erro is None
    assert r.payload["op"] == "load" and r.payload["nome"] == "Mix do YouTube"
    ids = [i["videoId"] for i in r.payload["itens"]]
    # ordem 1, 2, 3, (4 sem vídeo), e a sem ordem por último
    assert ids == ["YQ7Bm2r0Tws", "s0_6K4UQ2oY", "QjG_Dh8C6vM", "RRRRRRRRRRR"]
    assert r.payload["itens"][0] == {"videoId": "YQ7Bm2r0Tws", "titulo": "No Matter What", "canal": "Papa Roach"}
    assert r.faltaram == ["Ninguém — Sumida"]
    assert "1 do cadastro, 1 da fila antiga, 2 achados na busca" in r.resumo
    # o link achado (fila ou busca) fica GRAVADO na música; o do cadastro não é regravado
    links = {c["link"] for _, _, c in servico.gravados}
    assert links == {"https://www.youtube.com/watch?v=s0_6K4UQ2oY",
                     "https://www.youtube.com/watch?v=QjG_Dh8C6vM",
                     "https://www.youtube.com/watch?v=RRRRRRRRRRR"}


@pytest.mark.asyncio
async def test_busca_respeita_o_teto():
    m, _ = _montador(TABELAS, {"Bridge To Grace Everything": "s0_6K4UQ2oY",
                               "Ashes Remain Right Here": "RRRRRRRRRRR"}, buscas_max=1)
    r = await m.montar({"acao": "tocar", "playlist": "Mix do YouTube"})
    assert len(m._youtube.consultas) == 1
    assert len(r.payload["itens"]) == 3 and len(r.faltaram) == 2


@pytest.mark.asyncio
async def test_playlist_que_nao_existe_diz_quais_existem():
    m, _ = _montador(TABELAS)
    r = await m.montar({"acao": "tocar", "playlist": "Rock dos anos 80"})
    assert r.payload is None
    assert "Rock dos anos 80" in r.erro and "Churrasco" in r.erro and "Mix do YouTube" in r.erro


@pytest.mark.asyncio
async def test_com_uma_playlist_so_minha_playlist_e_ela():
    tabelas = {**TABELAS, "playlists": TABELAS["playlists"][:1]}
    m, _ = _montador(tabelas, {})
    r = await m.montar({"acao": "tocar", "playlist": "minha playlist"})
    assert r.erro is None and r.payload["nome"] == "Mix do YouTube"


@pytest.mark.asyncio
async def test_nome_parcial_unico_vale():
    m, _ = _montador(TABELAS, {})
    r = await m.montar({"acao": "tocar", "playlist": "churras"})
    assert r.erro and "não tem músicas" in r.erro  # achou a Churrasco (vazia)


@pytest.mark.asyncio
async def test_comecar_e_repetir_vao_junto():
    m, _ = _montador(TABELAS, {})
    r = await m.montar({"acao": "tocar", "playlist": "Mix do YouTube", "posicao": 2, "modo": "tudo"})
    assert r.payload["comecarEm"] == 2 and r.payload["repetir"] == "tudo"


@pytest.mark.asyncio
async def test_musicas_avulsas_link_ou_busca():
    m, _ = _montador(TABELAS, {"Daughtry - Home": "HHHHHHHHHHH"})
    r = await m.montar({"acao": "adicionar", "musicas": ["https://youtu.be/AAAAAAAAAAA", "Daughtry - Home", "zzz"],
                        "onde": "proxima"})
    assert r.payload["op"] == "add" and r.payload["onde"] == "proxima"
    assert [i["videoId"] for i in r.payload["itens"]] == ["AAAAAAAAAAA", "HHHHHHHHHHH"]
    assert r.faltaram == ["zzz"]
    r = await m.montar({"acao": "tocar", "musicas": ["https://youtu.be/AAAAAAAAAAA"]})
    assert r.payload["op"] == "load" and r.payload["nome"] == "Pedido do Neo"


@pytest.mark.asyncio
async def test_adicionar_outra_playlist_acrescenta_sem_trocar_a_atual():
    m, _ = _montador(TABELAS, {})
    r = await m.montar({"acao": "adicionar", "playlist": "Mix do YouTube"})
    assert r.payload["op"] == "load" and r.payload["modo"] == "acrescentar" and r.payload["tocar"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("args,payload,erro", [
    ({"acao": "proxima"}, {"op": "next"}, None),
    ({"acao": "anterior"}, {"op": "previous"}, None),
    ({"acao": "pausar"}, {"op": "pause"}, None),
    ({"acao": "continuar"}, {"op": "resume"}, None),
    ({"acao": "estado"}, {"op": "status"}, None),
    ({"acao": "faixa", "posicao": 5}, {"op": "play", "posicao": 5}, None),
    ({"acao": "faixa"}, {"op": "resume"}, None),
    ({"acao": "tirar", "posicao": "2"}, {"op": "remove", "posicao": 2}, None),
    ({"acao": "tirar"}, None, "posição"),
    ({"acao": "mover", "posicao": 4, "para": 1}, {"op": "move", "posicao": 4, "para": 1}, None),
    ({"acao": "mover", "posicao": 4}, None, "para"),
    ({"acao": "repetir", "modo": "uma"}, {"op": "repeat", "modo": "uma"}, None),
    ({"acao": "repetir", "modo": "sempre"}, None, "modo"),
    ({"acao": "limpar"}, {"op": "clear", "parar": False}, None),
    ({"acao": "limpar", "parar": True}, {"op": "clear", "parar": True}, None),
    ({"acao": "dançar"}, None, "desconhecida"),
])
async def test_acoes_simples_viram_o_op_da_extensao(args, payload, erro):
    m, _ = _montador(TABELAS)
    r = await m.montar(args)
    assert r.payload == payload
    assert (erro is None and r.erro is None) or (erro and erro in r.erro)


# ── mesa e catálogo ──────────────────────────────────────────────────────────


def test_schema_risco_e_roteamento():
    assert TOOL.execution == "client-side"
    assert set(TOOL.parameters["acao"].enum) == set(pe.ACOES)
    assert classes_of("playlist_youtube") == frozenset({ATUACAO, FONTE_EXTERNA})
    assert "playlist_youtube".startswith(SKILL_OWNED_TOOL_PREFIXES)
    assert "playlist_youtube" in svc._ALL_ACTUATION_TOOLS


def test_sem_anuncio_sai_da_mesa():
    tools = [_t("data_list"), TOOL]
    assert [t.name for t in svc._gate_local_file_tools(tools, {}, None)] == ["data_list"]
    assert "playlist_youtube" in [t.name for t in svc._gate_local_file_tools(tools, ANUNCIA, None)]
    assert [t.name for t in svc._destravaveis([TOOL], [], set())] == []
    assert svc._destravaveis([TOOL], [], {"playlist_youtube"}) == [TOOL]


def _md(playlist):
    aba = {"tabId": 7, "title": "x"}
    if playlist is not None:
        aba["playlist"] = playlist
    return {**ANUNCIA, "media_context": json.dumps({"browser_tabs": [aba]})}


def test_playlist_na_extensao_poe_a_tool_na_mesa():
    pl = {"nome": "Mix", "estado": "ativa", "posicao": 3, "total": 21,
          "atual": {"titulo": "Six"}, "proximas": []}
    tools, nota = svc._mesa_da_playlist([_t("web_search")], _md(pl))
    assert [t.name for t in tools] == ["web_search", "playlist_youtube"]
    assert "faixa 3 de 21" in nota and "Six" in nota and "playlist_youtube" in nota
    # sem playlist, vazia, ou sem anúncio: nada muda
    assert svc._mesa_da_playlist([_t("x")], _md(None)) == ([_t("x")], None)
    assert svc._mesa_da_playlist([_t("x")], _md({**pl, "total": 0})) == ([_t("x")], None)
    md = _md(pl)
    md.pop("client_tools")
    assert svc._mesa_da_playlist([_t("x")], md) == ([_t("x")], None)
    # já na mesa (skill carregada): não duplica
    tools, _ = svc._mesa_da_playlist([TOOL], _md(pl))
    assert [t.name for t in tools] == ["playlist_youtube"]


# ── volta da extensão ────────────────────────────────────────────────────────


RESULTADO = {
    "type": "result", "success": True, "error": "", "tabId": 7,
    "playlist": {"nome": "Mix do YouTube", "estado": "ativa", "motivo": "", "posicao": 1, "total": 3,
                 "repetir": "nao", "atual": {"titulo": "No Matter What", "videoId": "YQ7Bm2r0Tws"},
                 "proximas": [{"titulo": "Everything"}, {"titulo": "Six"}]},
    "adicionados": 3, "invalidos": 0, "cortados": 0,
}


def test_estado_vira_texto_que_nao_deixa_inventar():
    saida, nota = pe.descrever_resultado(RESULTADO, None)
    assert "faixa 1 de 3" in saida and "No Matter What" in saida and "Everything · Six" in saida
    assert "event_subscribe" in nota
    saida, nota = pe.descrever_resultado({}, "extensão de navegador não conectada")
    assert "não conectada" in saida and "não diga que tocou" in nota


@pytest.mark.asyncio
async def test_resultado_volta_ao_cerebro_com_o_passo_e_o_que_faltou():
    capturado = {}

    async def reenter(session_id, *, user_message, pend, extra_note, slog, trace, steps):
        capturado.update(nota=extra_note, steps=steps)
        yield "resposta"

    service = svc.AIService.__new__(svc.AIService)
    service._reenter_cognitive = reenter
    pend = {"playlist_args": {"_rotulo": "playlist_youtube tocar Mix", "_montagem": "3 de 4 músicas",
                              "_faltaram": ["Ninguém — Sumida"], "acao": "tocar"}}
    saidas = [r async for r in service._resume_after_playlist(
        "sid", success=True, result=json.dumps(RESULTADO), error=None,
        user_message="toca o mix", pend=pend, slog=None, trace=None)]
    assert saidas == ["resposta"]
    passo = capturado["steps"][-1]
    assert passo["command"] == "playlist_youtube tocar Mix" and passo["ok"] is True
    assert "3 de 4 músicas" in passo["output"] and "Sumida" in passo["output"]
    assert "ficaram de fora" in capturado["nota"]


@pytest.mark.asyncio
async def test_recusa_da_extensao_vira_falha_mesmo_com_success_do_desktop():
    capturado = {}

    async def reenter(session_id, *, user_message, pend, extra_note, slog, trace, steps):
        capturado.update(steps=steps)
        yield "x"

    service = svc.AIService.__new__(svc.AIService)
    service._reenter_cognitive = reenter
    recusa = {"success": False, "error": "não há playlist", "playlist": None}
    [r async for r in service._resume_after_playlist(
        "sid", success=True, result=json.dumps(recusa), error=None,
        user_message="próxima", pend={"playlist_args": {"acao": "proxima"}}, slog=None, trace=None)]
    passo = capturado["steps"][-1]
    assert passo["ok"] is False and "não há playlist" in passo["output"]


# ── emissão: o pedido sai montado, ou volta ao cérebro sem ir ao desktop ──────


def _servico_emissor(montagem):
    service = svc.AIService.__new__(svc.AIService)
    service._pending_actuations = {}
    chamadas = {"encerrou": 0, "reenter": None}

    async def montar(args, user_id):
        return montagem

    async def encerrar(user_id, slog):
        chamadas["encerrou"] += 1

    async def reenter(session_id, *, user_message, pend, extra_note, slog, trace, steps):
        chamadas["reenter"] = {"nota": extra_note, "steps": steps}
        yield SimpleNamespace(message="voltou ao cérebro", tool_request=None)

    service._montar_playlist = montar
    service._encerrar_fila_antiga = encerrar
    service._reenter_cognitive = reenter
    return service, chamadas


async def _emitir(service, args):
    car = svc.ClientActuationRequested("playlist_youtube", args, "call-1")
    return [r async for r in service._emit_client_actuation(
        car, session_id=uuid.uuid4(), user_message="toca o mix", user_id=UID,
        metadata=ANUNCIA, trace=None, slog=None, steps=[])]


@pytest.mark.asyncio
async def test_pedido_montado_vai_ao_desktop_e_encerra_a_fila_antiga():
    payload = {"op": "load", "nome": "Mix", "itens": [{"videoId": "AAAAAAAAAAA"}]}
    service, chamadas = _servico_emissor(pe.Montagem(payload=payload, resumo="1 de 1 músicas"))
    saidas = await _emitir(service, {"acao": "tocar", "playlist": "mix"})
    pedido = next(r.tool_request for r in saidas if getattr(r, "tool_request", None))
    assert pedido["tool_name"] == "playlist_youtube"
    assert json.loads(pedido["arguments"])["extensao"] == payload
    assert chamadas["encerrou"] == 1 and chamadas["reenter"] is None
    pend = next(iter(service._pending_actuations.values()))
    assert pend["playlist_args"]["_rotulo"] == "playlist_youtube tocar mix"
    # só o `tocar` encerra a fila antiga
    service, chamadas = _servico_emissor(pe.Montagem(payload={"op": "next"}))
    await _emitir(service, {"acao": "proxima"})
    assert chamadas["encerrou"] == 0


@pytest.mark.asyncio
async def test_falha_de_montagem_volta_ao_cerebro_sem_ir_ao_desktop():
    service, chamadas = _servico_emissor(pe.Montagem(erro="não achei a playlist 'Rock'"))
    saidas = await _emitir(service, {"acao": "tocar", "playlist": "Rock"})
    assert not any(getattr(r, "tool_request", None) for r in saidas)
    assert "não achei a playlist" in chamadas["reenter"]["nota"]
    assert chamadas["reenter"]["steps"][-1]["ok"] is False
    assert chamadas["encerrou"] == 0 and service._pending_actuations == {}


# ── conferência dos links (session-d4d4b105: "Lie to Me" removido do YouTube) ──


class YouTubeQueConfere(YouTube):
    """`videos_tocaveis` devolve só os vivos, com título/canal."""

    def __init__(self, achados, vivos):
        super().__init__(achados)
        self.vivos = vivos  # {id: (titulo, canal)}
        self.conferidos = []

    async def videos_tocaveis(self, ids, *, regiao="BR"):
        self.conferidos.append(list(ids))
        return {i: SimpleNamespace(id=i, title=self.vivos[i][0], channel=self.vivos[i][1])
                for i in ids if i in self.vivos}


def _tabelas_mortas():
    return {
        "playlists": [{"id": PL_ID, "nome": "Mix do YouTube", "link": None}],
        "musicas": [
            _musica(1, "No Matter What", "Papa Roach", link="https://youtu.be/YQ7Bm2r0Tws"),
            _musica(2, "Lie to Me", "12 Stones", link="https://youtu.be/Hh6XlEik1S0"),
            _musica(3, "Six", "All That Remains"),
            _musica(4, "Always", "Bon Jovi"),
        ],
        "fila": [
            {"musica_titulo": "Six", "link": "https://youtu.be/QjG_Dh8C6vM", "posicao": 1},
            # o link que o modelo escolheu para "Always" era de OUTRA banda
            {"musica_titulo": "Always", "link": "https://youtu.be/OUTRABANDA1", "posicao": 2},
        ],
    }


VIVOS = {
    "YQ7Bm2r0Tws": ("Papa Roach - No Matter What (Official Video)", "Papa Roach"),
    "QjG_Dh8C6vM": ("All That Remains - Six", "AllThatRemainsVEVO"),
    "OUTRABANDA1": ("Always", "Blink-182"),
    "NOVOLIE0001": ("12 Stones - Lie To Me (Official Video)", "12 Stones"),
    "BONJOVI0001": ("Bon Jovi - Always", "BonJoviVEVO"),
}


@pytest.mark.asyncio
async def test_link_morto_vai_para_a_busca_e_o_novo_fica_gravado():
    yt = YouTubeQueConfere({"12 Stones Lie to Me": "NOVOLIE0001", "Bon Jovi Always": "BONJOVI0001"}, VIVOS)
    m, servico = _montador(_tabelas_mortas())
    m._youtube = yt
    r = await m.montar({"acao": "tocar", "playlist": "Mix do YouTube"})
    ids = [i["videoId"] for i in r.payload["itens"]]
    assert ids == ["YQ7Bm2r0Tws", "NOVOLIE0001", "QjG_Dh8C6vM", "BONJOVI0001"]
    assert "Hh6XlEik1S0" not in ids and "OUTRABANDA1" not in ids
    # um lote para os candidatos, outro para os achados na busca
    assert len(yt.conferidos) == 2 and len(yt.conferidos[0]) == 4
    assert "1 link(s) que não tocam mais" in r.resumo
    gravados = {c["link"].rsplit("=", 1)[1] for _, _, c in servico.gravados}
    # o morto foi SOBRESCRITO; o do cadastro que estava bom não é regravado
    assert gravados == {"NOVOLIE0001", "QjG_Dh8C6vM", "BONJOVI0001"}


@pytest.mark.asyncio
async def test_vivo_que_nao_e_a_musica_nunca_entra():
    # session-292b3d0b: sem achar na busca, a "reserva" tocou um anime de 3 h no
    # lugar de "Still Worth Fighting For". Sem a música certa, fica de fora.
    yt = YouTubeQueConfere({}, VIVOS)
    m, _ = _montador(_tabelas_mortas(), buscas_max=0)
    m._youtube = yt
    r = await m.montar({"acao": "tocar", "playlist": "Mix do YouTube"})
    ids = [i["videoId"] for i in r.payload["itens"]]
    assert ids == ["YQ7Bm2r0Tws", "QjG_Dh8C6vM"]
    assert r.faltaram == ["12 Stones — Lie to Me", "Bon Jovi — Always"]


@pytest.mark.asyncio
async def test_achado_na_busca_que_nao_toca_aqui_tambem_sai():
    vivos = {k: v for k, v in VIVOS.items() if k != "NOVOLIE0001"}
    yt = YouTubeQueConfere({"12 Stones Lie to Me": "NOVOLIE0001"}, vivos)
    m, _ = _montador(_tabelas_mortas())
    m._youtube = yt
    r = await m.montar({"acao": "tocar", "playlist": "Mix do YouTube"})
    assert "NOVOLIE0001" not in [i["videoId"] for i in r.payload["itens"]]
    assert "12 Stones — Lie to Me" in r.faltaram


@pytest.mark.parametrize("musica,video,bate", [
    ({"titulo": "It's Not Over", "artista": "Daughtry"}, ("Daughtry - It's Not Over (Official Video)", "DaughtryVEVO"), True),
    ({"titulo": "Lie to Me", "artista": "12 Stones"}, ("Papa Roach - Lie To Me", "Papa Roach"), False),
    ({"titulo": "Duality", "artista": "Slipknot"}, ("DUALITY [OFFICIAL VIDEO]", "Slipknot"), True),
    ({"titulo": "Coração", "artista": ""}, ("Coracao (ao vivo)", "x"), True),
    ({"titulo": "Always", "artista": "Bon Jovi"}, ("Always", "Blink-182"), False),
    # o título como o search.list devolve (session-292b3d0b: "It's Not Over" ficou de fora)
    ({"titulo": "It's Not Over", "artista": "Daughtry"}, ("Daughtry - It&#39;s Not Over", "daughtryVEVO"), True),
])
def test_video_bate(musica, video, bate):
    assert pe._video_bate(musica, SimpleNamespace(title=video[0], channel=video[1])) is bate


class YouTubeComLista(YouTubeQueConfere):
    """Busca devolve 5 resultados; o primeiro pode não ser a música."""

    def __init__(self, resultados, vivos):
        super().__init__({}, vivos)
        self.resultados = resultados  # {consulta: [(id, titulo, canal), ...]}

    async def search_videos(self, q, limit=5):
        self.consultas.append(q)
        return [SimpleNamespace(id=i, title=t, channel=c) for i, t, c in self.resultados.get(q, [])][:limit]


@pytest.mark.asyncio
async def test_busca_pula_resultado_que_nao_e_a_musica():
    tabelas = {
        "playlists": [{"id": PL_ID, "nome": "Mix", "link": None}],
        "musicas": [_musica(1, "Still Worth Fighting For", "Tools For Fools"),
                    _musica(2, "Inexistente", "Banda X")],
        "fila": [],
    }
    resultados = {
        "Tools For Fools Still Worth Fighting For": [
            ("ANIME000001", "[FULL ENG DUB] The King's Avatar S1+S2", "Animation DubVerse"),
            ("TFF00000001", "Tools for Fools - Still Worth Fighting For (Lyric Video)", "Tools for Fools"),
        ],
        "Banda X Inexistente": [("OUTRA000001", "Outra coisa", "Outro canal")],
    }
    vivos = {"TFF00000001": ("Tools for Fools - Still Worth Fighting For", "Tools for Fools"),
             "ANIME000001": ("anime", "x"), "OUTRA000001": ("Outra coisa", "Outro canal")}
    m, _ = _montador(tabelas)
    m._youtube = YouTubeComLista(resultados, vivos)
    r = await m.montar({"acao": "tocar", "playlist": "Mix"})
    assert [i["videoId"] for i in r.payload["itens"]] == ["TFF00000001"]
    assert r.faltaram == ["Banda X — Inexistente"]  # nada que bata = fica de fora, não toca qualquer coisa
