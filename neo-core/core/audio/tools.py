"""A tool ``neo_audio_obter``: um áudio como ARQUIVO, sem travar a tarefa.

E2E 57c8cd12 (01/12): "quero o hino nacional da Espanha em MP3". A busca só trazia
página de player, o cérebro foi ao YouTube (o único que barra o IP do sandbox),
o ``neo_video_candidatos`` perguntou "qual destes?" e o download no sandbox
morreu no "confirm you're not a bot". No meio de uma tarefa (montar uma faixa,
cortar um trecho), isso para tudo por um insumo.

Aqui o caminho inteiro é código e roda no sandbox, pelas fontes que respondem
ao IP da VPS (medido em 01/12): Wikimedia Commons (API, arquivo direto com
licença), Internet Archive (``advancedsearch`` + ``metadata``, MP3 direto) e
SoundCloud (yt-dlp, MP3 em ~4 s). A nota (``core.audio.escolha``) escolhe sem
perguntar; se o download do 1º falha, vai o 2º. O ffmpeg converte para o
formato pedido e o ffprobe confere a duração antes de dizer "pronto".

O prefixo ``neo_`` deixa a tool só para o cérebro, como a ``neo_video_candidatos``.
"""

from __future__ import annotations

import json
import logging
import shlex
from typing import Any

from shared import ToolParameter, ToolSchema

from core.audio import escolha
from core.video.escolha import duracao_legivel

logger = logging.getLogger(__name__)

TOOL_NAME = "neo_audio_obter"

FORMATOS = ("mp3", "ogg", "wav", "m4a", "flac", "opus")

AUDIO_TOOLS: list[ToolSchema] = [
    ToolSchema(
        # Literal: tests/authority/test_risk_cobre_o_registry.py varre o fonte.
        name="neo_audio_obter",
        description=(
            "Consegue um ÁUDIO como arquivo no sandbox (música, hino, trilha, som, efeito): "
            "procura no Wikimedia Commons, no Internet Archive e no SoundCloud, escolhe a "
            "gravação pela nota (sem perguntar), baixa, converte para o formato pedido "
            "(mp3 por padrão) e confere a duração. Devolve o caminho em /workspace. Use "
            "SEMPRE que precisar de um áudio como arquivo, inclusive no meio de uma tarefa, "
            "em vez de yt-dlp do YouTube (que barra o sandbox). Para entregar ao Daniel, "
            "depois chame `file_save` no caminho."
        ),
        module="audio",
        execution="server-side",
        timeout=240,
        parameters={
            "consulta": ToolParameter(
                type="string",
                description=(
                    "O nome da obra como aparece nos acervos, de preferência no idioma "
                    "original (ex.: 'Marcha Real'). Sem 'baixa', 'mp3' etc."
                ),
                required=True,
            ),
            "alternativas": ToolParameter(
                type="array",
                items={"type": "string"},
                description=(
                    "Outros nomes da mesma obra, em outros idiomas (ex.: ['Himno Nacional "
                    "de España', 'Spanish national anthem']). Até 2."
                ),
                required=False,
            ),
            "formato": ToolParameter(
                type="string",
                description="Formato do arquivo final (padrão: mp3).",
                enum=list(FORMATOS),
                required=False,
            ),
        },
    ),
]

AUDIO_TOOL_NAMES = frozenset(t.name for t in AUDIO_TOOLS)

#: Busca nas três fontes, em paralelo, no sandbox. Só biblioteca padrão + yt-dlp.
#: argv[1] = {"consultas": [...], "fontes": [...], "por_fonte": n, "ua": str, "timeout": s}
_BUSCA_PY = r"""
import concurrent.futures as cf, json, os, re, subprocess, sys, unicodedata, urllib.parse, urllib.request
p = json.loads(sys.argv[1]); UA = p["ua"]; T = p["timeout"]; N = p["por_fonte"]
def norm(s):
    s = "".join(c for c in unicodedata.normalize("NFD", str(s or "").lower()) if unicodedata.category(c) != "Mn")
    return re.findall(r"[a-z0-9]+", s)
def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=T) as r:
        return json.load(r)
def texto(v):
    if isinstance(v, list): v = ", ".join(map(str, v))
    return re.sub(r"<[^>]+>", "", str(v or "")).strip()
def commons(q):
    qs = urllib.parse.urlencode({"action": "query", "generator": "search", "gsrsearch": q + " filetype:audio",
        "gsrnamespace": 6, "gsrlimit": N, "prop": "imageinfo", "iiprop": "url|mime|size|extmetadata",
        "iiextmetadatafilter": "LicenseShortName|Artist", "format": "json"})
    pags = sorted((get("https://commons.wikimedia.org/w/api.php?" + qs).get("query") or {}).get("pages", {}).values(),
                  key=lambda x: x.get("index", 0))
    out = []
    for pg in pags:
        ii = (pg.get("imageinfo") or [{}])[0]; em = ii.get("extmetadata") or {}
        titulo = pg.get("title", "").split(":", 1)[-1].rsplit(".", 1)[0]
        out.append({"fonte": "commons", "titulo": titulo, "pagina": ii.get("descriptionurl"), "arquivo": ii.get("url"),
                    "licenca": texto((em.get("LicenseShortName") or {}).get("value")),
                    "autor": texto((em.get("Artist") or {}).get("value"))[:120]})
    return out
def archive(q):
    qs = urllib.parse.urlencode([("q", "(%s) AND mediatype:audio" % q), ("fl[]", "identifier"), ("fl[]", "title"),
        ("fl[]", "downloads"), ("fl[]", "creator"), ("fl[]", "licenseurl"), ("rows", N), ("sort[]", "downloads desc"),
        ("output", "json")])
    docs = get("https://archive.org/advancedsearch.php?" + qs)["response"]["docs"][:4]
    termos = [t for t in norm(q) if len(t) >= 3]
    def arquivos(doc):
        ident = doc["identifier"]; md = get("https://archive.org/metadata/" + urllib.parse.quote(ident))
        album = texto(doc.get("title")); por_nome = {}
        for f in md.get("files") or []:
            nome = f.get("name", "")
            base, _, ext = nome.rpartition(".")
            if ext.lower() not in ("mp3", "ogg", "flac", "wav", "m4a"): continue
            if base in por_nome and por_nome[base]["arquivo"].lower().endswith(".mp3"): continue
            por_nome[base] = {"fonte": "archive", "titulo": texto(f.get("title")) or base.rsplit("/", 1)[-1],
                "album": album, "autor": texto(f.get("creator") or doc.get("creator"))[:120],
                "pagina": "https://archive.org/details/" + ident,
                "arquivo": "https://archive.org/download/%s/%s" % (ident, urllib.parse.quote(nome)),
                "duracao_s": f.get("length"), "popularidade": doc.get("downloads"), "licenca": texto(doc.get("licenseurl"))}
        itens = list(por_nome.values())
        # Coletânea (hinos do mundo): só as faixas cujo nome cita o pedido.
        if len(itens) > 3:
            casam = [i for i in itens if any(t in " ".join(norm(i["titulo"])) for t in termos)]
            itens = casam or itens[:3]
        return itens[:8]
    def seguro(doc):
        try: return arquivos(doc)
        except Exception: return []  # um item ilegível não derruba os outros
    out = []
    with cf.ThreadPoolExecutor(4) as ex:
        for lst in ex.map(seguro, docs):
            out += lst
    return out
def soundcloud(q):
    r = subprocess.run(["yt-dlp", "--no-warnings", "--flat-playlist", "--print",
        "%(.{title,uploader,duration,view_count,webpage_url})j", "scsearch%d:%s" % (N, q)],
        capture_output=True, text=True, timeout=T + 15)
    out = []
    for linha in r.stdout.splitlines():
        try: d = json.loads(linha)
        except ValueError: continue
        out.append({"fonte": "soundcloud", "titulo": d.get("title"), "autor": d.get("uploader"),
                    "pagina": d.get("webpage_url"), "duracao_s": d.get("duration"), "popularidade": d.get("view_count")})
    if not out and r.returncode: raise RuntimeError((r.stderr or "")[-200:])
    return out
FONTES = {"commons": commons, "archive": archive, "soundcloud": soundcloud}
tarefas = [(f, q) for q in p["consultas"] for f in p["fontes"] if f in FONTES]
cands, estado = [], {f: {"n": 0, "erros": []} for f in p["fontes"]}
with cf.ThreadPoolExecutor(min(9, len(tarefas) or 1)) as ex:
    futs = {ex.submit(FONTES[f], q): f for f, q in tarefas}
    for fut in cf.as_completed(futs):
        f = futs[fut]
        try:
            lst = fut.result(); cands += lst; estado[f]["n"] += len(lst)
        except Exception as e:
            estado[f]["erros"].append(("%s: %s" % (type(e).__name__, e))[:160])
print(json.dumps({"candidatos": cands[:90], "fontes": estado}, ensure_ascii=False))
"""

#: Baixa UM candidato, converte e confere. argv[1] = {"cand": {...}, "formato", "destino", "ua", "max_bytes"}.
_BAIXA_PY = r"""
import json, os, shutil, subprocess, sys, tempfile, urllib.request
p = json.loads(sys.argv[1]); c = p["cand"]; fmt = p["formato"]; destino = p["destino"]
SAIDA = ["-ar", str(p.get("taxa_hz") or 44100), "-ac", str(p.get("canais") or 2)]
CODEC = {"mp3": ["-codec:a", "libmp3lame", "-q:a", "2"], "ogg": ["-codec:a", "libvorbis", "-q:a", "5"],
         "wav": ["-codec:a", "pcm_s16le"], "m4a": ["-codec:a", "aac", "-b:a", "192k"],
         "flac": ["-codec:a", "flac"], "opus": ["-codec:a", "libopus", "-b:a", "128k"]}
def sair(**kw):
    print(json.dumps(kw, ensure_ascii=False)); sys.exit(0)
tmp = tempfile.mkdtemp(prefix="audio-", dir=os.path.dirname(destino))
try:
    if c.get("arquivo"):
        ext = c["arquivo"].split("?")[0].rsplit(".", 1)[-1].lower()[:5] or "bin"
        origem = os.path.join(tmp, "origem." + ext); total = 0
        req = urllib.request.Request(c["arquivo"], headers={"User-Agent": p["ua"]})
        with urllib.request.urlopen(req, timeout=60) as r, open(origem, "wb") as f:
            tipo = (r.headers.get("Content-Type") or "").lower()
            if "html" in tipo: sair(ok=False, erro="o link serve uma página, não o áudio")
            while True:
                bloco = r.read(1 << 16)
                if not bloco: break
                total += len(bloco)
                if total > p["max_bytes"]: sair(ok=False, erro="arquivo maior que o limite")
                f.write(bloco)
    else:
        r = subprocess.run(["yt-dlp", "--no-warnings", "--no-playlist", "-f", "bestaudio/best",
                            "-o", os.path.join(tmp, "origem.%(ext)s"), c["pagina"]],
                           capture_output=True, text=True, timeout=150)
        feitos = [x for x in os.listdir(tmp) if x.startswith("origem.")]
        if r.returncode or not feitos: sair(ok=False, erro=(r.stderr or r.stdout or "yt-dlp sem arquivo")[-240:])
        origem = os.path.join(tmp, feitos[0])
    parcial = destino + ".parcial." + fmt
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", origem, "-vn", "-map_metadata", "-1"] + SAIDA + CODEC[fmt] + [parcial],
                       capture_output=True, text=True, timeout=180)
    if r.returncode or not os.path.exists(parcial): sair(ok=False, erro="ffmpeg: " + (r.stderr or "")[-240:])
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,format_name", "-of", "json", parcial],
                       capture_output=True, text=True, timeout=30)
    fmt_lido = json.loads(r.stdout or "{}").get("format") or {}
    dur = float(fmt_lido.get("duration") or 0)
    if dur < 1: os.remove(parcial); sair(ok=False, erro="o arquivo convertido não tem áudio")
    os.replace(parcial, destino)
    sair(ok=True, caminho=destino, duracao_s=round(dur, 1), bytes=os.path.getsize(destino),
         formato_lido=fmt_lido.get("format_name"))
except Exception as e:
    sair(ok=False, erro=("%s: %s" % (type(e).__name__, e))[:240])
finally:
    shutil.rmtree(tmp, ignore_errors=True)
"""


def _ajustes() -> Any:
    from shared.ajustes import ajustes

    return ajustes().audio


def _ultima_linha_json(saida: str) -> dict[str, Any]:
    for linha in reversed((saida or "").strip().splitlines()):
        linha = linha.strip()
        if linha.startswith("{"):
            try:
                return json.loads(linha)
            except json.JSONDecodeError:
                return {}
    return {}


class AudioExecutor:
    """Executor de módulo (``execute(nome, args) -> dict``) do ``ToolExecutor`` global."""

    def __init__(self, *, sandbox: Any) -> None:
        self.sandbox = sandbox

    async def execute(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool_name != TOOL_NAME:
            raise ValueError(f"tool desconhecida no módulo audio: {tool_name}")
        args = arguments or {}
        consulta = str(args.get("consulta") or "").strip()
        if not consulta:
            return {"ok": False, "erro": "passe 'consulta' (o nome da obra)."}
        alternativas = args.get("alternativas") or []
        if isinstance(alternativas, str):
            alternativas = [alternativas]
        formato = str(args.get("formato") or "mp3").strip().lower().lstrip(".")
        if formato not in FORMATOS:
            formato = "mp3"
        return await self.obter(consulta, [str(a) for a in alternativas], formato)

    async def obter(self, consulta: str, alternativas: list[str], formato: str) -> dict[str, Any]:
        aj = _ajustes()
        consultas = list(dict.fromkeys(q.strip() for q in [consulta, *alternativas] if q and q.strip()))
        consultas = consultas[: aj.consultas_max]
        candidatos, fontes = await self._buscar(consultas, aj)
        pontuados = escolha.pontuar(consultas, candidatos, aj)
        elegiveis = [p for p in pontuados if p.elegivel]
        procurado = self._procurado(fontes)
        tentativas: list[dict[str, str]] = []
        for p in elegiveis[: aj.tentativas]:
            feito = await self._baixar(p.candidato, formato, aj)
            if feito.get("ok"):
                return self._pronto(p, feito, formato, elegiveis, procurado, tentativas)
            tentativas.append({"gravacao": p.candidato.resumo(), "erro": str(feito.get("erro") or "?")[:200]})
            logger.info("[audio] '%s' falhou: %s", p.candidato.resumo(), feito.get("erro"))
        return self._falhou(consultas, pontuados, procurado, tentativas)

    # ── sandbox ──────────────────────────────────────────────────────────────

    async def _buscar(self, consultas: list[str], aj: Any) -> tuple[list[escolha.Candidato], dict]:
        from modules.web_search.fetch import wikimedia_user_agent

        pedido = json.dumps({
            "consultas": consultas, "fontes": list(aj.fontes), "por_fonte": aj.por_fonte,
            "ua": wikimedia_user_agent(), "timeout": aj.fonte_timeout_s,
        })
        r = await self.sandbox.run(
            'export PATH="$HOME/.local/bin:$PATH"; '
            f"python3 -c {shlex.quote(_BUSCA_PY)} {shlex.quote(pedido)}",
            timeout=aj.busca_timeout_s,
        )
        dado = _ultima_linha_json(r.stdout or "")
        if not dado:
            detalhe = (r.stderr or r.stdout or "").strip()[-200:]
            return [], {f: {"n": 0, "erros": [detalhe or f"saída {r.exit_code}"]} for f in aj.fontes}
        candidatos = [c for c in (escolha.Candidato.de_dict(d) for d in dado.get("candidatos") or []) if c]
        return candidatos, dado.get("fontes") or {}

    async def _baixar(self, c: escolha.Candidato, formato: str, aj: Any) -> dict[str, Any]:
        from modules.web_search.fetch import wikimedia_user_agent

        raiz = getattr(self.sandbox, "workspace_root", "/workspace").rstrip("/")
        pasta = f"{raiz}/{aj.pasta.strip('/')}"
        destino = await self._livre(pasta, escolha.nome_de_arquivo(c.titulo, formato))
        pedido = json.dumps({
            "cand": {"arquivo": c.arquivo, "pagina": c.pagina}, "formato": formato,
            "destino": destino, "ua": wikimedia_user_agent(), "max_bytes": aj.max_mb * 1024 * 1024,
            "taxa_hz": aj.taxa_hz, "canais": aj.canais,
        })
        r = await self.sandbox.run(
            f'export PATH="$HOME/.local/bin:$PATH"; mkdir -p {shlex.quote(pasta)} && '
            f"python3 -c {shlex.quote(_BAIXA_PY)} {shlex.quote(pedido)}",
            timeout=aj.baixar_timeout_s,
        )
        dado = _ultima_linha_json(r.stdout or "")
        if not dado:
            motivo = "tempo esgotado" if getattr(r, "timed_out", False) else (r.stderr or r.stdout or "")[-200:]
            return {"ok": False, "erro": motivo or f"saída {r.exit_code}"}
        return dado

    async def _livre(self, pasta: str, nome: str) -> str:
        """Caminho que não sobrescreve um arquivo que já está lá (``-2``, ``-3``…)."""
        base, _, ext = nome.rpartition(".")
        r = await self.sandbox.run(f"ls -1 {shlex.quote(pasta)} 2>/dev/null", timeout=15)
        existentes = set((r.stdout or "").split())
        candidato, i = nome, 2
        while candidato in existentes:
            candidato, i = f"{base}-{i}.{ext}", i + 1
        return f"{pasta}/{candidato}"

    # ── respostas ────────────────────────────────────────────────────────────

    @staticmethod
    def _procurado(fontes: dict) -> dict[str, str]:
        saida = {}
        for f, est in (fontes or {}).items():
            nome = escolha.FONTES_LEGIVEIS.get(f, f)
            erros = [e for e in (est or {}).get("erros") or [] if e]
            n = int((est or {}).get("n") or 0)
            saida[nome] = f"{n} resultado(s)" + (f"; falhou: {erros[0]}" if erros and not n else "")
        return saida

    @staticmethod
    def _pronto(
        p: escolha.Pontuado, feito: dict, formato: str, elegiveis: list[escolha.Pontuado],
        procurado: dict, tentativas: list[dict],
    ) -> dict[str, Any]:
        c = p.candidato
        outras = [q.candidato.resumo() for q in elegiveis if q is not p][:3]
        resultado = {
            "ok": True,
            "arquivo": feito["caminho"],
            "formato": formato,
            "duracao": duracao_legivel(feito.get("duracao_s")),
            "tamanho_kb": int((feito.get("bytes") or 0) / 1024),
            "gravacao": c.titulo,
            "autor": c.autor or None,
            "fonte": escolha.FONTES_LEGIVEIS[c.fonte],
            "pagina": c.pagina or c.arquivo,
            "licenca": c.licenca or None,
            "como": "escolhida pela nota (título, fonte e popularidade), sem perguntar",
            "outras_opcoes": outras,
            "procurado_em": procurado,
            "proximo_passo": (
                "O arquivo está pronto e conferido no sandbox. Numa tarefa, use o caminho direto. "
                "Todo arquivo desta tool sai na mesma taxa e canais ([audio] taxa_hz/canais). Para "
                "juntar com áudio de OUTRA origem, reencode (`-c:a libmp3lame -ar 44100 -ac 2`): "
                "`-c copy` entre taxas diferentes sai fora do tom. "
                "Para entregar ao Daniel: `file_save` neste caminho. Diga em meia frase qual "
                "gravação foi e de onde; se ele quiser outra, as opções estão em outras_opcoes."
            ),
        }
        if tentativas:
            resultado["antes_falharam"] = tentativas
        return {k: v for k, v in resultado.items() if v not in (None, [], {})}

    @staticmethod
    def _falhou(
        consultas: list[str], pontuados: list[escolha.Pontuado], procurado: dict, tentativas: list[dict],
    ) -> dict[str, Any]:
        perto = [
            {"gravacao": p.candidato.resumo(), "fora_porque": "; ".join(p.motivos) or "—"}
            for p in pontuados[:3]
        ]
        return {
            "ok": False,
            "erro": (
                "nenhuma gravação baixável" if not tentativas
                else f"as {len(tentativas)} gravações escolhidas falharam no download"
            ),
            "consultas": consultas,
            "procurado_em": procurado,
            "tentativas": tentativas,
            "mais_perto": perto,
            "proximo_passo": (
                "Não invente um arquivo. Tente UMA vez com outro nome da obra (idioma original, "
                "título oficial) em `alternativas`. Se ainda assim não houver, diga ao Daniel onde "
                "procurou e siga a tarefa sem este áudio, dizendo o que ficou faltando."
            ),
        }
