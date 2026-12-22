"""A playlist que a EXTENSÃO toca sozinha (docs/musica-playlist-ext-plan.md §2.5).

O cérebro escolhe a AÇÃO (`tocar`, `proxima`, `tirar`…) e, no `tocar`, o NOME da
playlist. A lista de vídeos sai daqui, por código:

  1. as músicas do cadastro `musicas` daquela playlist, na `ordem`;
  2. o link de cada uma: o dela; senão o da linha da `fila` com o mesmo título
     (a fila antiga guardou links que o cadastro de músicas não tem); senão uma
     busca no YouTube por "artista título" — e o link achado fica GRAVADO na
     música, para a próxima vez não gastar cota;
  3. o pedido pronto no protocolo da extensão (`{"op": "load", "itens": […]}`).

Por que não deixar o modelo montar a lista: na session-21a04c95 ele remontou a
fila à mão a cada turno, trocou artista de música, armou a vigia num vídeo e
mandou tocar outro (o handoff virou busca), e um "próxima" caiu na guia do
vídeo que o usuário estava vendo. Decisão em código, não no LLM.

Depois de entregue, quem decide a próxima faixa é a extensão — sem servidor.
"""

from __future__ import annotations

import html
import logging
import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from typing import Any

from core.datasets.service import DatasetService
from core.skills.music.service import parse_direct_link

logger = logging.getLogger(__name__)

TOOL_NAME = "playlist_youtube"

PLAYLISTS = "playlists"
MUSICAS = "musicas"
FILA = "fila"
_ACTOR = "playlist_youtube"

#: ação da tool → `op` do protocolo da extensão (neo-music-ext/README.md).
OPS: dict[str, str] = {
    "tocar": "load",
    "adicionar": "add",
    "tirar": "remove",
    "faixa": "play",
    "proxima": "next",
    "anterior": "previous",
    "pausar": "pause",
    "continuar": "resume",
    "mover": "move",
    "repetir": "repeat",
    "limpar": "clear",
    "estado": "status",
}
ACOES = frozenset(OPS)

_ESPACOS = re.compile(r"\s+")


def _norm(texto: Any) -> str:
    return _ESPACOS.sub(" ", str(texto or "")).strip().casefold()


def _video_id(link: Any) -> str:
    alvo = parse_direct_link(str(link or ""))
    if alvo and alvo.service == "youtube" and alvo.kind == "video" and alvo.id:
        return alvo.id
    return ""


def _compacto(texto: Any) -> str:
    """Só letras e números, sem acento e sem espaço: "It's Not Over" → "itsnotover".

    Sem espaço de propósito: canal "12StonesVEVO" contém "12stones".
    """
    s = unicodedata.normalize("NFKD", html.unescape(str(texto or "")))
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).casefold()
    return re.sub(r"[^0-9a-z]+", "", s)


def _video_bate(musica: dict[str, Any], video: Any) -> bool:
    """O vídeo é ESTA música? Título no título do vídeo; artista no título ou canal.

    Os links da fila antiga foram escolhidos pelo modelo, faixa a faixa: o de
    "Lie to Me" era do Papa Roach, e a música cadastrada é do 12 Stones.
    """
    titulo = _compacto(musica.get("titulo"))
    if titulo and titulo not in _compacto(getattr(video, "title", "")):
        return False
    artista = _compacto(musica.get("artista"))
    onde = _compacto(getattr(video, "title", "")) + _compacto(getattr(video, "channel", ""))
    return not artista or artista in onde


def _posicao(valor: Any) -> int | None:
    try:
        n = int(valor)
    except (TypeError, ValueError):
        return None
    return n if n >= 1 else None


@dataclass
class Montagem:
    """O que vai para a extensão, ou por que não vai."""

    payload: dict[str, Any] | None = None
    erro: str | None = None
    #: Uma linha para o log e para o cérebro: de onde saiu cada link.
    resumo: str = ""
    faltaram: list[str] = field(default_factory=list)


class MontadorPlaylist:
    """Traduz a chamada do cérebro no pedido da extensão."""

    def __init__(
        self,
        *,
        db: Any,
        registry: Any,
        user_id: uuid.UUID | None,
        youtube: Any = None,
        buscas_max: int = 25,
        itens_max: int = 200,
        regiao: str = "BR",
    ) -> None:
        self._registry = registry
        self._service = DatasetService(db=db, registry=registry) if db is not None and registry is not None else None
        self._uid = user_id
        self._youtube = youtube
        self._buscas_max = max(0, int(buscas_max))
        self._itens_max = max(1, int(itens_max))
        self._buscas = 0
        self._regiao = regiao

    # ── cadastros ───────────────────────────────────────────────────────────

    async def _ds(self, slug: str) -> Any:
        if self._service is None or self._uid is None:
            return None
        return await self._registry.get(slug, user_id=self._uid)

    async def _linhas(self, slug: str, **kw: Any) -> list[dict[str, Any]]:
        ds = await self._ds(slug)
        if ds is None:
            return []
        r = await self._service.list_rows(ds, user_id=self._uid, limite=200, **kw)
        return list(r.get("linhas") or [])

    async def _achar_playlist(self, nome: str) -> tuple[dict[str, Any] | None, list[str]]:
        """(a playlist, os nomes que existem) — nome exato vence; senão o que contém."""
        todas = await self._linhas(PLAYLISTS, ordem="nome asc")
        nomes = [str(p.get("nome") or "") for p in todas]
        alvo = _norm(nome)
        if not todas:
            return None, nomes
        if not alvo:
            return (todas[0], nomes) if len(todas) == 1 else (None, nomes)
        for p in todas:
            if _norm(p.get("nome")) == alvo:
                return p, nomes
        parecidas = [p for p in todas if alvo in _norm(p.get("nome")) or _norm(p.get("nome")) in alvo]
        if len(parecidas) == 1:
            return parecidas[0], nomes
        # Uma playlist salva só: "a minha playlist" é ela (session-21a04c95).
        if len(todas) == 1:
            return todas[0], nomes
        return None, nomes

    async def _musicas_da(self, playlist: dict[str, Any]) -> list[dict[str, Any]]:
        linhas = await self._linhas(MUSICAS, filtro={"playlist": str(playlist.get("id"))}, ordem="ordem asc")
        if not linhas:
            # Música anexada só pelo nome (sem o vínculo de id).
            linhas = await self._linhas(
                MUSICAS, filtro={"playlist_nome": str(playlist.get("nome") or "")}, ordem="ordem asc"
            )
        # `ordem` vazia vai para o fim, mantendo a ordem de cadastro entre elas.
        com = [m for m in linhas if m.get("ordem") is not None]
        sem = [m for m in linhas if m.get("ordem") is None]
        return com + sem

    async def _links_da_fila(self) -> dict[str, str]:
        mapa: dict[str, str] = {}
        for linha in await self._linhas(FILA, ordem="posicao asc"):
            vid = _video_id(linha.get("link"))
            chave = _norm(linha.get("musica_titulo"))
            if vid and chave and chave not in mapa:
                mapa[chave] = vid
        return mapa

    async def _gravar_link(self, musica: dict[str, Any], video_id: str) -> None:
        ds = await self._ds(MUSICAS)
        if ds is None or not musica.get("id"):
            return
        try:
            await self._service.update_row(
                ds, user_id=self._uid, row_id=uuid.UUID(str(musica["id"])),
                campos={"link": f"https://www.youtube.com/watch?v={video_id}", "servico": "youtube"},
                actor=_ACTOR,
            )
        except Exception as e:  # noqa: BLE001 — guardar o link é economia, não requisito
            logger.warning("[playlist] não gravei o link de %s: %s", musica.get("titulo"), e)

    # ── YouTube ─────────────────────────────────────────────────────────────

    async def _conferir(self, ids: list[str]) -> dict[str, Any] | None:
        """{id: vídeo} dos que existem e tocam aqui; None = não deu para conferir."""
        conferir = getattr(self._youtube, "videos_tocaveis", None)
        if conferir is None or not getattr(self._youtube, "is_configured", False):
            return None
        return await conferir(list(ids), regiao=self._regiao)

    async def _buscar(self, consulta: str, musica: dict[str, Any] | None = None) -> tuple[str, str, str]:
        """(videoId, título, canal) pela busca do YouTube, dentro do teto.

        Com ``musica``, vale o primeiro dos 5 resultados que É ela (título e
        artista); nenhum = nada. O primeiro resultado sozinho já trouxe um anime
        de 3 h para "Tools For Fools — Still Worth Fighting For" (23/11).
        """
        if not consulta or self._youtube is None or self._buscas >= self._buscas_max:
            return "", "", ""
        if not getattr(self._youtube, "is_configured", False):
            return "", "", ""
        self._buscas += 1
        try:
            lista = getattr(self._youtube, "search_videos", None)
            if lista is not None:
                resultados = await lista(consulta, 5)
            else:
                um = await self._youtube.search_video(consulta)
                resultados = [um] if um is not None else []
        except Exception as e:  # noqa: BLE001 — uma música sem link não derruba a playlist
            logger.warning("[playlist] busca '%s' falhou: %s", consulta, e)
            return "", "", ""
        for v in resultados:
            if not getattr(v, "id", ""):
                continue
            if musica is None or _video_bate(musica, v):
                return v.id, getattr(v, "title", "") or "", getattr(v, "channel", "") or ""
        return "", "", ""

    async def _item_solto(self, texto: str) -> dict[str, Any] | None:
        """Uma música dita pelo usuário: link direto ou busca."""
        vid = _video_id(texto)
        if vid:
            return {"videoId": vid}
        achado, titulo, canal = await self._buscar(texto)
        if not achado:
            return None
        return {"videoId": achado, "titulo": titulo[:200], "canal": canal[:120]}

    # ── montagem ────────────────────────────────────────────────────────────

    async def _itens_da_playlist(self, nome: str) -> Montagem | tuple[str, list[dict[str, Any]], str, list[str]]:
        playlist, nomes = await self._achar_playlist(nome)
        if playlist is None:
            if not nomes:
                return Montagem(erro="não há nenhuma playlist salva no cadastro `playlists`")
            return Montagem(
                erro=f"não achei a playlist {nome!r}. As salvas são: " + ", ".join(nomes[:20])
            )
        musicas = await self._musicas_da(playlist)
        nome_real = str(playlist.get("nome") or nome)
        if not musicas:
            link = _video_id(playlist.get("link"))
            if link:
                return nome_real, [{"videoId": link, "titulo": nome_real}], "o link da própria playlist", []
            return Montagem(erro=f"a playlist {nome_real!r} não tem músicas cadastradas")

        da_fila = await self._links_da_fila()
        lote = musicas[: self._itens_max]
        # Candidatos de cada música, em ordem de preferência: o link dela, o da fila.
        candidatos: list[list[tuple[str, str]]] = []
        for m in lote:
            c: list[tuple[str, str]] = []
            vid = _video_id(m.get("link"))
            if vid:
                c.append(("cadastro", vid))
            vid_fila = da_fila.get(_norm(m.get("titulo")), "")
            if vid_fila and vid_fila != vid:
                c.append(("fila", vid_fila))
            candidatos.append(c)
        # Um lote só para todos (1 unidade de cota a cada 50).
        vivos = await self._conferir([v for c in candidatos for _, v in c])
        todos = {v for c in candidatos for _, v in c}
        mortos = len(todos - set(vivos)) if vivos is not None else 0

        escolha: list[tuple[str, str] | None] = [None] * len(lote)
        for k, (m, c) in enumerate(zip(lote, candidatos)):
            for origem_c, vid in c:
                if vivos is None:  # sem como conferir: vale o primeiro, como antes
                    escolha[k] = (origem_c, vid)
                    break
                video = vivos.get(vid)
                if video is None:
                    continue
                # Vivo mas NÃO é a música: não entra. Havia uma "reserva" que usava o
                # vídeo vivo quando a busca falhava — e "Still Worth Fighting For"
                # tocou um anime de 3 h (session-292b3d0b).
                if _video_bate(m, video):
                    escolha[k] = (origem_c, vid)
                    break

        achados: dict[int, str] = {}
        for k, m in enumerate(lote):
            if escolha[k] is not None:
                continue
            titulo = str(m.get("titulo") or "").strip()
            artista = str(m.get("artista") or "").strip()
            vid, _, _ = await self._buscar(f"{artista} {titulo}".strip(), m)
            if vid:
                achados[k] = vid
        if achados and vivos is not None:
            vivos_busca = await self._conferir(list(achados.values()))
            if vivos_busca is not None:
                achados = {k: v for k, v in achados.items() if v in vivos_busca}
        for k, vid in achados.items():
            escolha[k] = ("busca", vid)

        itens: list[dict[str, Any]] = []
        faltaram: list[str] = []
        origem = {"cadastro": 0, "fila": 0, "busca": 0}
        for k, m in enumerate(lote):
            titulo = str(m.get("titulo") or "").strip()
            artista = str(m.get("artista") or "").strip()
            rotulo = f"{artista} — {titulo}" if artista else titulo
            e = escolha[k]
            if e is None:
                faltaram.append(rotulo)
                continue
            origem_e, vid = e
            origem[origem_e] += 1
            if vid != _video_id(m.get("link")):
                await self._gravar_link(m, vid)
            itens.append({"videoId": vid, "titulo": titulo[:200], "canal": artista[:120]})
        resumo = (
            f"{len(itens)} de {len(musicas)} músicas — links: {origem['cadastro']} do cadastro, "
            f"{origem['fila']} da fila antiga, {origem['busca']} achados na busca"
        )
        if mortos:
            resumo += f"; {mortos} link(s) que não tocam mais (removido/privado/bloqueado) trocados"
        if faltaram:
            resumo += f"; sem vídeo: {len(faltaram)}"
        return nome_real, itens, resumo, faltaram

    async def montar(self, args: dict[str, Any]) -> Montagem:
        acao = str(args.get("acao") or "").strip()
        if acao not in ACOES:
            return Montagem(erro=f"ação desconhecida: {acao!r}")
        op = OPS[acao]
        payload: dict[str, Any] = {"op": op}
        pos = _posicao(args.get("posicao"))

        if acao in ("tocar", "adicionar"):
            nome = str(args.get("playlist") or "").strip()
            soltas = [str(x).strip() for x in (args.get("musicas") or []) if str(x).strip()]
            if soltas:
                itens: list[dict[str, Any]] = []
                faltaram: list[str] = []
                for texto in soltas[: self._itens_max]:
                    item = await self._item_solto(texto)
                    if item:
                        itens.append(item)
                    else:
                        faltaram.append(texto)
                if not itens:
                    return Montagem(erro="não achei no YouTube: " + "; ".join(faltaram), faltaram=faltaram)
                payload["itens"] = itens
                resumo = f"{len(itens)} música(s) pedida(s)"
                if acao == "tocar":
                    payload.update(op="load", nome=nome[:120] or "Pedido do Neo")
                else:
                    payload["onde"] = "proxima" if args.get("onde") == "proxima" else ("fim" if not pos else pos)
                if faltaram:
                    resumo += f"; sem vídeo: {len(faltaram)}"
                return Montagem(payload=payload, resumo=resumo, faltaram=faltaram)
            if not nome and acao == "adicionar":
                return Montagem(erro="diga quais músicas adicionar (`musicas`) ou de qual playlist (`playlist`)")
            achado = await self._itens_da_playlist(nome)
            if isinstance(achado, Montagem):
                return achado
            nome_real, itens, resumo, faltaram = achado
            if not itens:
                return Montagem(
                    erro=f"nenhuma música da playlist {nome_real!r} tem vídeo (nem na busca)",
                    faltaram=faltaram,
                )
            payload.update(op="load", nome=nome_real, itens=itens)
            if acao == "adicionar":
                payload["modo"] = "acrescentar"
                payload["tocar"] = False
            else:
                if pos:
                    payload["comecarEm"] = pos
                if args.get("modo") in ("nao", "tudo", "uma"):
                    payload["repetir"] = args["modo"]
            return Montagem(payload=payload, resumo=resumo, faltaram=faltaram)

        if acao in ("tirar", "faixa"):
            if not pos:
                if acao == "faixa":
                    payload["op"] = "resume"
                    return Montagem(payload=payload)
                return Montagem(erro="diga a posição da música na playlist (`posicao`, 1 = a primeira)")
            payload["posicao"] = pos
        elif acao == "mover":
            para = _posicao(args.get("para"))
            if not pos or not para:
                return Montagem(erro="mover precisa de `posicao` e `para`")
            payload.update(posicao=pos, para=para)
        elif acao == "repetir":
            modo = args.get("modo")
            if modo not in ("nao", "tudo", "uma"):
                return Montagem(erro="repetir: `modo` é nao, tudo ou uma")
            payload["modo"] = modo
        elif acao == "limpar":
            payload["parar"] = bool(args.get("parar"))
        return Montagem(payload=payload)


def rotulo(args: dict[str, Any]) -> str:
    """O passo como aparece no transcript do turno (e na guarda de repetição)."""
    partes = [TOOL_NAME, str(args.get("acao") or "?")]
    if args.get("playlist"):
        partes.append(str(args["playlist"]))
    if args.get("musicas"):
        partes.append("+".join(str(x) for x in args["musicas"])[:120])
    if args.get("posicao"):
        partes.append(str(args["posicao"]))
    if args.get("para"):
        partes.append(f"→{args['para']}")
    if args.get("modo"):
        partes.append(str(args["modo"]))
    return " ".join(partes)


def descrever_resultado(resultado: dict[str, Any] | None, falha: str | None) -> tuple[str, str]:
    """(saída para o transcript, nota para o cérebro) do que a extensão respondeu."""
    if falha:
        return (
            f"Falhou: {falha}",
            "A extensão do navegador não fez o pedido. Diga isso em uma frase, com o motivo; "
            "não diga que tocou, pulou ou pausou.",
        )
    pl = (resultado or {}).get("playlist") or {}
    if not pl:
        return ("Feito (sem playlist na extensão agora).", "Responda em uma frase.")
    atual = pl.get("atual") or {}
    linhas = [
        f"Playlist {pl.get('nome') or ''!s} — {pl.get('estado')}"
        + (f" ({pl.get('motivo')})" if pl.get("motivo") else "")
        + f", faixa {pl.get('posicao')} de {pl.get('total')}"
        + (f", repetir: {pl.get('repetir')}" if pl.get("repetir") and pl.get("repetir") != "nao" else ""),
    ]
    if atual:
        linhas.append(f"Atual: {atual.get('titulo') or atual.get('videoId')}")
    prox = [p.get("titulo") or p.get("videoId") for p in (pl.get("proximas") or [])]
    if prox:
        linhas.append("A seguir: " + " · ".join(str(p) for p in prox))
    itens = pl.get("itens")
    if isinstance(itens, list) and itens:
        linhas.append(
            "Lista: "
            + " | ".join(
                f"{i.get('posicao')}. {i.get('titulo') or i.get('videoId')} [{i.get('estado')}]" for i in itens[:60]
            )
        )
    if (resultado or {}).get("adicionados") is not None:
        linhas.append(
            f"Entraram {resultado.get('adicionados')}"
            + (f", {resultado.get('invalidos')} inválidos" if resultado.get("invalidos") else "")
            + (f", {resultado.get('cortados')} cortados pelo teto" if resultado.get("cortados") else "")
        )
    nota = (
        "A extensão do navegador respondeu com o estado REAL da playlist (acima). Responda em "
        "uma ou duas frases, curtas, a partir dele. Ela toca a próxima sozinha quando a faixa "
        "acaba — não use event_subscribe nem a fila do cadastro para isso."
    )
    return "\n".join(linhas), nota
