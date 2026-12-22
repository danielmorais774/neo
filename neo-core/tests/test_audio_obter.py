"""neo_audio_obter — áudio como arquivo sem travar a tarefa (E2E 57c8cd12, 01/12).

Sem rede: o sandbox é um fake que devolve a saída dos scripts de busca e download.
"""

import json

import pytest

from core.audio import escolha
from core.audio.tools import AUDIO_TOOLS, AudioExecutor
from shared.ajustes import Audio


class _R:
    def __init__(self, stdout="", stderr="", exit_code=0, timed_out=False):
        self.stdout, self.stderr, self.exit_code, self.timed_out = stdout, stderr, exit_code, timed_out


class _Sandbox:
    workspace_root = "/workspace"

    def __init__(self, busca: dict, downloads: list[dict]):
        self.busca = busca
        self.downloads = list(downloads)
        self.comandos: list[str] = []
        self.baixados: list[dict] = []

    async def run(self, comando, *, timeout=None, **kw):
        self.comandos.append(comando)
        if comando.startswith("ls -1"):
            return _R("")
        if "_BUSCA" in comando or "commons.wikimedia.org/w/api.php" in comando:
            return _R(json.dumps(self.busca))
        if "ffmpeg" in comando:
            import shlex

            pedido = json.loads(shlex.split(comando)[-1])
            self.baixados.append(pedido)
            return _R(json.dumps(self.downloads.pop(0)))
        return _R("", "comando inesperado", 1)


HINO = [
    {"fonte": "soundcloud", "titulo": "Marcha Real - Himno Nacional (FUNK REMIX)", "pagina": "https://soundcloud.com/x/funk",
     "duracao_s": 120, "popularidade": 90000},
    {"fonte": "commons", "titulo": "Marcha Real by US Navy Band", "pagina": "https://commons.wikimedia.org/wiki/File:M.ogg",
     "arquivo": "https://upload.wikimedia.org/m.ogg", "licenca": "Public domain"},
    {"fonte": "archive", "titulo": "MARCHA REAL ESPAÑOLA (Spanish National Anthem)", "album": "Marcha Real",
     "pagina": "https://archive.org/details/mr", "arquivo": "https://archive.org/download/mr/mr.mp3",
     "duracao_s": "184.45", "popularidade": 2033},
    {"fonte": "soundcloud", "titulo": "Hino Nacional Brasileiro", "pagina": "https://soundcloud.com/x/br"},
]


def test_nota_escolhe_acervo_e_descarta_derivado_e_fora_do_tema():
    cands = [escolha.Candidato.de_dict(d) for d in HINO]
    p = escolha.pontuar(["Marcha Real", "Himno Nacional de España"], cands, Audio())
    assert p[0].candidato.fonte == "commons" and p[0].elegivel
    por_titulo = {x.candidato.titulo: x for x in p}
    assert not por_titulo["Marcha Real - Himno Nacional (FUNK REMIX)"].elegivel  # derivado
    assert not por_titulo["Hino Nacional Brasileiro"].elegivel  # outro hino


def test_derivado_pedido_concorre():
    c = escolha.Candidato.de_dict({"fonte": "soundcloud", "titulo": "Marcha Real remix", "pagina": "https://s/x"})
    assert escolha.pontuar(["Marcha Real remix"], [c], Audio())[0].elegivel


def test_duracao_e_nome():
    assert escolha._segundos("3:04") == 184 and escolha._segundos("184.45") == 184.45
    assert escolha.nome_de_arquivo("Marcha Real (1915)", "mp3") == "marcha-real-1915.mp3"


@pytest.mark.asyncio
async def test_baixa_o_escolhido_sem_perguntar():
    sb = _Sandbox({"candidatos": HINO, "fontes": {"commons": {"n": 1}, "archive": {"n": 1}, "soundcloud": {"n": 2}}},
                  [{"ok": True, "caminho": "/workspace/audio/marcha-real-1915.mp3", "duracao_s": 83.2, "bytes": 1_400_000}])
    out = await AudioExecutor(sandbox=sb).execute(
        "neo_audio_obter", {"consulta": "Marcha Real", "alternativas": ["Himno Nacional de España"]}
    )
    assert out["ok"] is True
    assert out["arquivo"] == "/workspace/audio/marcha-real-1915.mp3"
    assert out["fonte"] == "Wikimedia Commons" and out["licenca"] == "Public domain"
    assert out["duracao"] == "1:23"
    assert "perguntar" not in json.dumps(out).replace("sem perguntar", "")
    assert sb.baixados[0]["cand"]["arquivo"] == "https://upload.wikimedia.org/m.ogg"
    assert sb.baixados[0]["formato"] == "mp3"


@pytest.mark.asyncio
async def test_download_que_falha_passa_para_o_proximo():
    sb = _Sandbox({"candidatos": HINO, "fontes": {}},
                  [{"ok": False, "erro": "HTTP 429"},
                   {"ok": True, "caminho": "/workspace/audio/x.mp3", "duracao_s": 184.4, "bytes": 4_300_000}])
    out = await AudioExecutor(sandbox=sb).execute("neo_audio_obter", {"consulta": "Marcha Real", "formato": "mp3"})
    assert out["ok"] and out["fonte"] == "Internet Archive"
    assert out["antes_falharam"][0]["erro"] == "HTTP 429"


@pytest.mark.asyncio
async def test_nada_baixavel_diz_onde_procurou_e_nao_inventa():
    sb = _Sandbox({"candidatos": [HINO[3]], "fontes": {"commons": {"n": 0, "erros": ["HTTPError: 429"]},
                                                       "soundcloud": {"n": 1}}}, [])
    out = await AudioExecutor(sandbox=sb).execute("neo_audio_obter", {"consulta": "Marcha Real"})
    assert out["ok"] is False
    assert out["procurado_em"]["Wikimedia Commons"].startswith("0 resultado(s); falhou: HTTPError: 429")
    assert out["mais_perto"][0]["gravacao"].startswith("Hino Nacional Brasileiro")
    assert "Não invente" in out["proximo_passo"]
    assert not sb.baixados


@pytest.mark.asyncio
async def test_formato_desconhecido_vira_mp3():
    sb = _Sandbox({"candidatos": HINO[1:2], "fontes": {}},
                  [{"ok": True, "caminho": "/workspace/audio/a.mp3", "duracao_s": 10, "bytes": 1}])
    await AudioExecutor(sandbox=sb).execute("neo_audio_obter", {"consulta": "Marcha Real", "formato": "aiff"})
    assert sb.baixados[0]["formato"] == "mp3"


def test_schema_alternativas_tem_items():
    assert AUDIO_TOOLS[0].parameters["alternativas"].items == {"type": "string"}


# ── trava do YouTube no sandbox ─────────────────────────────────────────────
def test_youtube_no_sandbox_audio_video_e_mac():
    from modules.desktop.ai_service import _aviso_youtube_no_sandbox, _youtube_no_sandbox

    url = "https://www.youtube.com/watch?v=H28h3HaiMXA"
    bg = {"command": f"yt-dlp -f bestaudio --extract-audio --audio-format mp3 '{url}'"}
    assert _youtube_no_sandbox("neo_bash_background", bg) == "audio"
    assert _youtube_no_sandbox("neo_bash", {"command": f"yt-dlp -f mp4 '{url}'"}) == "video"
    assert _youtube_no_sandbox("run_command", bg) is None  # no Mac roda
    assert _youtube_no_sandbox("neo_bash", {"command": "yt-dlp --flat-playlist 'ytsearch8:hino'"}) is None
    assert _youtube_no_sandbox("neo_bash", {"command": "yt-dlp -x 'https://soundcloud.com/a/b'"}) is None

    class _T:
        def __init__(self, n):
            self.name = n

    assert "neo_audio_obter" in _aviso_youtube_no_sandbox("audio", [_T("neo_audio_obter"), _T("run_command")])
    assert "run_command" in _aviso_youtube_no_sandbox("video", [_T("neo_audio_obter"), _T("run_command")])


# ── E2E 3f90129b: cover de banda e montagem fora do tom ─────────────────────
def test_cover_de_banda_perde_para_a_gravacao_da_obra():
    cands = [escolha.Candidato.de_dict(d) for d in [
        {"fonte": "archive", "titulo": "Tapones De Punta - Himno Nacional Argentino",
         "pagina": "https://archive.org/details/t", "arquivo": "https://a/t.mp3", "popularidade": 16548},
        {"fonte": "archive", "titulo": "Outro", "pagina": "https://archive.org/details/o",
         "arquivo": "https://a/o.mp3", "popularidade": 900},
        {"fonte": "commons", "titulo": "Himno Nacional Argentino instrumental",
         "pagina": "https://c/h", "arquivo": "https://u/h.ogg"},
    ]]
    p = escolha.pontuar(["Himno Nacional Argentino"], cands, Audio())
    assert p[0].candidato.titulo == "Himno Nacional Argentino instrumental"


def test_gravacao_historica_perde_quando_o_pedido_nao_cita_ano():
    desc = frozenset(Audio().descritores)
    assert escolha.historica(["Marcha Real"], "Marcha Real (1915)", 1960)
    assert not escolha.historica(["Marcha Real 1915"], "Marcha Real (1915)", 1960)
    assert not escolha.historica(["God Save the King"], "God Save The King (Charnwood 2022)", 1960)
    assert escolha.fidelidade(["Himno Nacional Argentino"], "Tapones De Punta - Himno Nacional Argentino", desc) == 0.6
    assert escolha.fidelidade(["Marcha Real"], "Marcha Real-Royal March by US Navy Band", desc) < 1


@pytest.mark.asyncio
async def test_saida_tem_taxa_e_canais_fixos():
    sb = _Sandbox({"candidatos": HINO[1:2], "fontes": {}},
                  [{"ok": True, "caminho": "/workspace/audio/a.mp3", "duracao_s": 10, "bytes": 1}])
    out = await AudioExecutor(sandbox=sb).execute("neo_audio_obter", {"consulta": "Marcha Real"})
    assert sb.baixados[0]["taxa_hz"] == 44100 and sb.baixados[0]["canais"] == 2
    assert "-c copy" in out["proximo_passo"]
