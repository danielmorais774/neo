"""Adaptador de foto: Wikidata/Commons → Openverse → busca de imagens.

O que prova que a foto é do item:

- ``wikidata``: a imagem é da própria entidade (P18, ou P41/P94/P154 no símbolo) ou do
  artigo dela. O nome vira entidade pelo resolvedor da composição, que desempata pelo tipo
  da lista inteira. Numa lista mista esse tipo engana ("Torre Eiffel" virou o quadro do
  Seurat), então a escolha é conferida pelo contexto e pela notoriedade.
- ``openverse`` e ``web``: o título cita o item, nenhum outro da lista, e fala do contexto.
  Na c3659794 a busca trouxe "Cachorro mistura de shih-tzu com Lulu da Pomerânia?", que
  passaria como foto das duas raças. Sem o contexto, o teste ao vivo de 02/12 aceitou um
  gorro da marca Rottweiler e a "Igreja São Luís Gonzaga" como a cidade.

A busca de imagens não traz licença: o item sai marcado ``licenca_conferida=False`` (D2 do
plano), e num pedido de uso comercial essa fonte nem entra na escada.
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Iterable
from typing import Any

import httpx

from core.composition.collect import PublicSources
from core.composition.png import CompositionError, decode_asset
from core.composition.resolver import Candidate, HttpWikimedia, Resolved, resolve, resolve_entities
from core.conectores import openverse
from core.lote.gerente import Achado, FonteFora, NaoAchou, Pausa, Transitorio
from core.lote.livro import dobrar
from modules.web_search.fetch import wikimedia_user_agent

logger = logging.getLogger(__name__)

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}
#: Códigos do baixador que passam com o tempo. Os outros são do arquivo: próximo candidato.
_PASSA = frozenset({"source_timeout", "source_unavailable", "resolution_timeout", "wikimedia_timeout",
                    "wikimedia_unavailable", "wikimedia_error", "wikimedia_invalid_response"})
#: ``midia`` da tool → mídia do resolvedor, e as palavras que o título precisa ter.
MIDIAS = {
    "foto": ("image", ""), "bandeira": ("flag", "bandeira flag"),
    "brasao": ("coat", "brasao coat arms crest"), "logo": ("logo", "logo logotipo escudo emblema emblem badge"),
}
#: Artigos e preposições não identificam ninguém.
_VAZIAS = frozenset("de da do das dos e o a os as um uma the of and".split())


def _termos(nome: str) -> list[str]:
    return [t for t in dobrar(nome).split() if t not in _VAZIAS]


def cita(texto: str, nome: str) -> bool:
    """Toda palavra própria de ``nome`` aparece em ``texto`` (plural simples vale)."""
    palavras, termos = set(dobrar(texto).split()), _termos(nome)
    return bool(termos) and all(t in palavras or f"{t}s" in palavras for t in termos)


def cita_so(texto: str, nome: str, lista: Iterable[str]) -> bool:
    """O título é deste item e de nenhum outro da lista.

    "Pastor alemão" não conta como outro item em "Pastor alemão capa preta": o nome mais
    curto está dentro do mais longo, e o texto não cita dois bichos.
    """
    if not cita(texto, nome):
        return False
    proprios = set(_termos(nome))
    return not any(cita(texto, outro) for outro in lista if not set(_termos(outro)) <= proprios)


def _raizes(texto: str) -> set[str]:
    """Começo das palavras longas: "cidades" e "cidade" falam da mesma coisa."""
    return {t[:5] for t in _termos(texto) if len(t) >= 3}


def decidir(item: Resolved, contexto: str, notas: dict[str, int] | None, cfg: Any, *, pelo_tipo: bool = True) -> str | None:
    """O QID que vale para o nome, ou None se a disputa é real.

    Três sinais, e nenhum decide sozinho (erros vistos ao vivo em 02/12):

    - o **tipo da lista** (``item.qid``, do resolvedor) acerta a cidade de Natal entre
      capitais, mas numa lista mista escolheu o quadro "A Torre Eiffel";
    - o **contexto** separa o boxer cachorro do lutador, mas "monumento" puxou uma réplica
      obscura no lugar do Cristo Redentor;
    - a **notoriedade** acha o Coliseu de Roma, mas preferiria o feriado à cidade de Natal.

    ``notas=None`` só responde o que não precisa dela. ``pelo_tipo=False``: o nome foi
    resolvido sozinho, então ``item.qid`` é só o primeiro da busca.
    """
    alvo = _raizes(contexto)
    escolhido = item.qid if pelo_tipo else None
    falas = {c.qid: len(alvo & _raizes(c.description or "")) for c in item.alternativas}
    if item.qid:
        falas[item.qid] = len(alvo & _raizes(item.descricao))
    if escolhido and falas[escolhido]:
        return escolhido
    if notas is None or not falas:
        return None
    topo = max(notas.get(q, 0) for q in falas)
    conhecidas = [q for q in falas if topo and notas.get(q, 0) * cfg.notoriedade_razao >= topo]
    do_contexto = sorted((q for q in conhecidas if falas[q]), key=lambda q: -falas[q])
    if do_contexto and (len(do_contexto) == 1 or falas[do_contexto[0]] > falas[do_contexto[1]]):
        return do_contexto[0]
    if escolhido in conhecidas:
        return escolhido
    return conhecidas[0] if len(conhecidas) == 1 and topo >= cfg.notoriedade_min else None


def _texto(valor: Any) -> str:
    """Campo do ``extmetadata`` do Commons: vem em HTML."""
    return " ".join(re.sub(r"<[^>]+>", " ", str((valor or {}).get("value") or "")).split())[:200]


class AdaptadorImagem:
    """Uma instância por lote. Use como ``async with``: abre e fecha os clientes HTTP."""

    def __init__(
        self, *, lote: Any, cfg: Any, composicao: Any, guardar: Any, web: Any = None, cache: Any = None,
        contato: str = "", openverse_ligado: bool = True, wikimedia: Any = None, publico: Any = None,
    ) -> None:
        self.lote, self.cfg, self.comp = lote, cfg, composicao
        #: ``async (nome, bytes, mime, origem) -> {"file_id", "name", "size_bytes"}``
        self._guardar = guardar
        self.web, self.cache = web, cache
        self._wikimedia = wikimedia or HttpWikimedia(composicao, contact=contato)
        self._publico = publico or PublicSources(composicao)
        self._ua = wikimedia_user_agent(contato or None)
        self._nomes = [i.nome for i in lote.itens]
        self._midia, self._palavras_da_midia = MIDIAS[lote.midia]
        self._entidades: dict[str, Resolved] = {}
        self._tipo: str | None = None
        self._creditos: dict[str, dict[str, Any]] = {}
        self.fontes = ("wikidata",) + (("openverse",) if openverse_ligado else ()) + (
            ("web",) if web is not None and lote.uso != "comercial" else ()
        )

    async def __aenter__(self) -> "AdaptadorImagem":
        await self._wikimedia.__aenter__()
        await self._publico.__aenter__()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self._publico.__aexit__(*exc)
        await self._wikimedia.__aexit__(*exc)

    def limite(self, fonte: str) -> int:
        return self.cfg.concorrencia_openverse if fonte == "openverse" else self.cfg.concorrencia

    def retomar(self, fonte: str) -> None:
        # O baixador guarda o host que deu 429 até o fim da operação dele.
        self._publico._rate_limited.clear()

    def _pausa(self, exc: CompositionError) -> Pausa:
        return Pausa("rate_limited", exc.retry_after or self.cfg.pausa_s)

    # ── grupo ────────────────────────────────────────────────────────────────

    async def preparar(self, nomes: list[str]) -> None:
        """Resolve o grupo de uma vez e busca os créditos dos arquivos do Commons.

        O grupo é refeito inteiro quando a Wikimedia pede para esperar: resolvido um a um,
        "São Luís" virou St. Louis, porque não há lista para dizer de que tipo se trata.
        """
        for ultima in (False, True):
            try:
                await self._resolver(nomes)
                break
            except CompositionError as exc:
                logger.info("[lote] grupo de %d não resolvido: %s", len(nomes), exc.code)
                if exc.code == "rate_limited":
                    raise self._pausa(exc) from exc
                if ultima:
                    return  # cada item tenta sozinho em `_da_entidade`, ou desce a escada
        livres = [r.arquivo for n in nomes if (e := self._entidades.get(dobrar(n))) for r in e.fontes if r.livre]
        await self._buscar_creditos(livres)

    async def _resolver(self, nomes: list[str]) -> None:
        pelo_tipo = len(nomes) > 1 or self._tipo is not None
        feito = await resolve(nomes, self._midia, self._wikimedia, self.comp, self.cache, kind_hint=self._tipo)
        if len(nomes) > 1:
            self._tipo = self._tipo or feito.tipo
        contexto = f"{self.lote.contexto} {self.lote.contexto_en}"
        resolvidas = {dobrar(i.nome): i for i in feito.itens}
        conferir = [i for i in feito.itens if i.estado != "nao_encontrado" and (i.alternativas or not i.qid)]
        certos = {i.nome: decidir(i, contexto, None, self.cfg, pelo_tipo=pelo_tipo) for i in conferir}
        disputa = [i for i in conferir if not certos[i.nome]]
        for inicio in range(0, len(disputa), 12):
            parte = disputa[inicio:inicio + 12]  # até 4 entidades por nome, 50 por chamada
            notas = await self._wikimedia.notoriedade(
                list(dict.fromkeys(q for i in parte for q in (i.qid, *(c.qid for c in i.alternativas)) if q))
            )
            for item in parte:
                certos[item.nome] = decidir(item, contexto, notas, self.cfg, pelo_tipo=pelo_tipo)
                if item.estado == "resolvido" and not certos[item.nome]:
                    # O tipo da lista escolheu uma coisa obscura, e ninguém domina o nome.
                    obscura = Candidate(item.qid or "", item.rotulo, item.descricao)
                    resolvidas[dobrar(item.nome)] = Resolved(
                        item.nome, "ambiguo", alternativas=[*item.alternativas, obscura]
                    )
        trocas = [(i.nome, certos[i.nome]) for i in conferir if certos[i.nome] and certos[i.nome] != i.qid]
        if trocas:
            logger.info("[lote] entidade trocada pela conferência: %s", trocas)
            for item in await resolve_entities(trocas, self._midia, self._wikimedia, self.comp, self.cache):
                resolvidas[dobrar(item.nome)] = item
        # Só agora: uma escolha sem conferência não pode ficar valendo se a consulta cair.
        self._entidades.update(resolvidas)

    async def _buscar_creditos(self, arquivos: list[str]) -> None:
        """Licença e autor no Commons, até 50 por chamada. Sem resposta, a foto sai sem autor."""
        faltam = list(dict.fromkeys(a for a in arquivos if a not in self._creditos))[:50]
        if not faltam:
            return
        params = {
            "action": "query", "format": "json", "formatversion": "2", "prop": "imageinfo",
            "iiprop": "extmetadata|url", "iiextmetadatafilter": "LicenseShortName|LicenseUrl|Artist",
            "titles": "|".join(f"File:{a}" for a in faltam),
        }
        try:
            async with httpx.AsyncClient(
                timeout=self.comp.attempt_seconds, headers={"User-Agent": self._ua}, trust_env=False
            ) as cli:
                resposta = await cli.get(COMMONS_API, params=params)
            resposta.raise_for_status()
            dados = resposta.json().get("query") or {}
        except (httpx.HTTPError, ValueError) as exc:
            logger.info("[lote] créditos do Commons indisponíveis: %s", exc)
            return
        # O Commons devolve o título normalizado ("_" vira espaço).
        pedido = {f"File:{a}".replace("_", " "): a for a in faltam}
        for pagina in dados.get("pages") or []:
            arquivo = pedido.get(str(pagina.get("title") or ""))
            info = (pagina.get("imageinfo") or [None])[0]
            if arquivo and info:
                meta = info.get("extmetadata") or {}
                self._creditos[arquivo] = {
                    "licenca": _texto(meta.get("LicenseShortName")), "licenca_url": _texto(meta.get("LicenseUrl")),
                    "autor": _texto(meta.get("Artist")), "pagina": info.get("descriptionurl") or "",
                }

    # ── um item ──────────────────────────────────────────────────────────────

    async def tentar(self, fonte: str, nome: str, usadas: frozenset[str]) -> Achado:
        busca = {"wikidata": self._da_entidade, "openverse": self._do_openverse, "web": self._da_web}[fonte]
        candidatos = await busca(nome)
        if not candidatos:
            self._se_ambiguo(nome)
            raise NaoAchou("sem_candidato")
        passa = recusa = ""
        for url, origem in candidatos[: self.cfg.downloads_por_fonte]:
            try:
                baixado = await self._publico.get(url)
                foto = await asyncio.to_thread(
                    decode_asset, baixado.body, source=origem.get("pagina") or url, url=baixado.url,
                    max_bytes=self.comp.max_media_bytes, max_pixels=self.comp.max_pixels,
                )
            except CompositionError as exc:
                if exc.code == "rate_limited" and fonte == "wikidata":
                    raise self._pausa(exc) from exc
                if exc.code in _PASSA or exc.code == "rate_limited":
                    passa = exc.code
                else:
                    recusa = exc.code
                continue
            if min(foto.size) < self.cfg.imagem_lado_min:
                recusa = "imagem_pequena"
                continue
            if foto.pixel_sha256 in usadas:
                recusa = "arquivo_repetido"
                continue
            origem = {**origem, "fonte": fonte, "url": baixado.url, "largura": foto.size[0], "altura": foto.size[1]}
            arquivo = f"{nome}.{_EXT.get(foto.mime, 'img')}"
            return Achado(
                chave=foto.pixel_sha256,
                guardar=lambda: self._salvar(arquivo, baixado.body, foto.mime, origem),
            )
        if passa:
            raise Transitorio(passa)
        raise NaoAchou(recusa or "sem_candidato")

    async def _salvar(self, arquivo: str, dados: bytes, mime: str, origem: dict[str, Any]) -> dict[str, Any]:
        return {**await self._guardar(arquivo, dados, mime, origem), **origem}

    async def _da_entidade(self, nome: str) -> list[tuple[str, dict[str, Any]]]:
        if dobrar(nome) not in self._entidades:
            try:
                await self._resolver([nome])
            except CompositionError as exc:
                if exc.code == "rate_limited":
                    raise self._pausa(exc) from exc
                raise Transitorio(exc.code) from exc
        self._se_ambiguo(nome)
        entidade = self._entidades.get(dobrar(nome))
        if entidade is None or entidade.estado != "resolvido":
            raise NaoAchou("nao_encontrado")
        saida = []
        for ref in entidade.fontes:
            if not ref.livre and self.lote.uso == "comercial":
                continue
            if ref.a_conferir and self._midia != "image":
                continue  # a imagem do artigo do estado é uma paisagem, não a bandeira
            credito = self._creditos.get(ref.arquivo, {})
            licenca = credito.get("licenca") or ("livre (Wikimedia Commons)" if ref.livre else "uso restrito")
            pagina = credito.get("pagina") or f"https://www.wikidata.org/wiki/{entidade.qid}"
            saida.append((ref.url, {
                "identidade": "artigo" if ref.a_conferir else "entidade", "qid": entidade.qid,
                "rotulo": entidade.rotulo, "pagina": pagina, "licenca": licenca, "licenca_conferida": ref.livre,
                "atribuicao": openverse.atribuicao(
                    ref.arquivo, credito.get("autor") or "", licenca, credito.get("licenca_url") or "", pagina
                ),
            }))
        return saida

    def _se_ambiguo(self, nome: str) -> None:
        entidade = self._entidades.get(dobrar(nome))
        if entidade is not None and entidade.estado == "ambiguo":
            opcoes = "; ".join(f"{c.label} ({c.description[:60]})" for c in entidade.alternativas[:3])
            raise NaoAchou("ambiguo", opcoes)

    def _consulta(self, nome: str, contexto: str, *, en: bool = False) -> str:
        """"bandeira Ceará estado do Brasil": a mídia pedida, o item e o contexto."""
        palavras = self._palavras_da_midia.split()
        return " ".join(f"{(palavras[1] if en else palavras[0]) if palavras else ''} {nome} {contexto}".split())

    def _do_item(self, titulo: str, nome: str, etiquetas: str = "") -> bool:
        """O título cita o item (pelo nome da lista ou pelo rótulo da entidade). O contexto pode
        estar no título ou nas etiquetas; o nome, só no título."""
        entidade = self._entidades.get(dobrar(nome))
        if self._palavras_da_midia and not _raizes(self._palavras_da_midia) & _raizes(titulo):
            return False
        contexto = _raizes(f"{self.lote.contexto} {self.lote.contexto_en}") - _raizes(nome)
        if contexto and not contexto & _raizes(f"{titulo} {etiquetas}"):
            return False
        if not contexto and entidade is not None and entidade.estado == "ambiguo":
            return False  # o nome serve para várias coisas: citá-lo não prova nada
        nomes = [nome] + ([entidade.rotulo] if entidade and entidade.estado == "resolvido" and entidade.rotulo else [])
        outros = [n for n in self._nomes if dobrar(n) != dobrar(nome)]
        return any(cita_so(titulo, n, outros) for n in nomes)

    async def _do_openverse(self, nome: str) -> list[tuple[str, dict[str, Any]]]:
        itens, _, erro = await openverse.buscar(
            # O catálogo é quase todo em inglês.
            self._consulta(nome, self.lote.contexto_en or self.lote.contexto, en=True), uso=self.lote.uso, n=self.cfg.candidatos,
            prazo_s=self.cfg.tentativa_s, user_agent=self._ua,
        )
        if erro:
            raise FonteFora("cota") if erro == openverse.SEM_COTA else Transitorio(erro)
        return [
            (i["arquivo"], {
                "identidade": "titulo", "titulo": i.get("titulo", ""), "pagina": i.get("pagina", ""),
                "licenca": i["licenca"], "licenca_conferida": True, "atribuicao": i["atribuicao"],
            })
            for i in itens if self._do_item(i.get("titulo", ""), nome, i.get("etiquetas", ""))
        ]

    async def _da_web(self, nome: str) -> list[tuple[str, dict[str, Any]]]:
        resposta = await self.web.search(
            self._consulta(nome, self.lote.contexto), category="images", n=self.cfg.candidatos
        )
        if resposta.get("error"):
            raise Transitorio(str(resposta["error"]))
        return [
            (r["media_url"], {
                "identidade": "titulo", "titulo": r.get("title", ""), "pagina": r.get("url", ""),
                "licenca": "", "licenca_conferida": False, "atribuicao": "",
            })
            for r in resposta.get("results") or []
            if r.get("media_url") and self._do_item(r.get("title", ""), nome)
        ]
