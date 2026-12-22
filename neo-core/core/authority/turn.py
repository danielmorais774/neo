"""Autoridade do turno: quem pediu, o que entrou de fora, o que já foi visto.

Mesmo desenho do :mod:`core.liveness`: o objeto é instalado no início do turno
e as camadas de baixo escrevem nele sem recebê-lo por parâmetro. A diferença é
que este objeto é LIDO por quem decide (o portão), então ele nunca pode ser
escrito pelo modelo — só por código que sabe de onde a informação veio.

Três coisas moram aqui:

1. **Principal** — quem originou a intenção deste turno. ``admin`` é você;
   ``externo`` é um texto que chegou de fora (remetente de e-mail, contato do
   WhatsApp); ``agenda`` é um disparo sem ninguém na frente.
2. **Contaminação** — se conteúdo de terceiro entrou no contexto. Contaminado
   não quer dizer proibido: quer dizer que saída passa pelo portão.
3. **Procedência de URL** — as URLs que apareceram em RESULTADO de tool neste
   turno. É o que transforma a regra de prompt "só use URL que você viu num
   resultado" (``modules/desktop/ai_service.py``) numa verificação.

Fora de um turno (job em background, boot) não há objeto instalado e as funções
de módulo viram no-op — ninguém quebra por causa disso.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import Any

from core.authority.risk import classes_of, FONTE_EXTERNA

logger = logging.getLogger(__name__)

PRINCIPAL_ADMIN = "admin"
#: Prefixo das fontes de contaminação que voltaram pelo índice de contexto.
FONTE_INDICE = "indice"
PRINCIPAL_EXTERNO = "externo"
PRINCIPAL_AGENDA = "agenda"

#: URL dentro de um texto qualquer. Para de propósito nos caracteres que
#: costumam FECHAR a URL em prosa/JSON/markdown — senão `(https://x)` entraria
#: com o parêntese e nunca casaria com a URL que o modelo escreve depois.
_URL_RE = re.compile(r"https?://[^\s\"'<>)\]}\\]+", re.IGNORECASE)

#: Tetos: um resultado de tool pode ser enorme (deep_read, web_fetch) e isto
#: roda no caminho quente de todo turno.
_MAX_SCAN_CHARS = 300_000
_MAX_URLS = 2_000

#: Pontuação que gruda no fim de URL em texto corrido.
_TRAILING = ".,;:!?'\"”’)]}"

#: Até quantos segmentos uma URL vista serve de base para a forma curta. Ver
#: `url_is_short_form`: é o teto que mantém pequeno o número de trechos possíveis.
_MAX_SEGMENTOS_BASE = 12


def canonical_url(url: str) -> str:
    """Forma comparável de uma URL: esquema/host minúsculos, sem lixo no fim.

    Caminho e query ficam como estão — CDN de loja assina a query, e ignorá-la
    deixaria `?d=<segredo>` passar por ser "a mesma URL".
    """
    bruta = (url or "").strip().rstrip(_TRAILING)
    if not bruta:
        return ""
    try:
        esquema, resto = bruta.split("://", 1)
    except ValueError:
        return bruta
    host, _, cauda = resto.partition("/")
    canonica = f"{esquema.lower()}://{host.lower()}"
    return f"{canonica}/{cauda}" if cauda else canonica


#: Domínio solto no texto ("portwatch-vi.xyz", "g1.globo.com"). E-mail fica de fora pelo "@".
_HOST_RE = re.compile(
    r"(?<![@\w.-])((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24})(?![\w-])", re.IGNORECASE,
)


def host_of(url: str) -> str:
    """O host de uma URL (ou de um domínio solto), minúsculo e sem "www."."""
    bruta = (url or "").strip().rstrip(_TRAILING)
    if "://" in bruta:
        bruta = bruta.split("://", 1)[1]
    host = bruta.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0].split("@")[-1].split(":", 1)[0]
    host = host.lower().rstrip(".")
    return host[4:] if host.startswith("www.") else host


def cited_hosts(text: str) -> set[str]:
    """Os sites que um texto cita: hosts das URLs e domínios soltos."""
    texto = _as_text(text)
    hosts = {host_of(u) for u in _URL_RE.findall(texto)}
    sem_urls = _URL_RE.sub(" ", texto)
    hosts |= {host_of(m.group(1)) for m in _HOST_RE.finditer(sem_urls)}
    return {h for h in hosts if "." in h}


def same_site(host: str, cited: str) -> bool:
    """``host`` é o site citado ou um subdomínio dele (``data.x.com`` × ``x.com``)."""
    return bool(host) and (host == cited or host.endswith("." + cited))


def _as_text(value: Any) -> str:
    if isinstance(value, str):
        return value[:_MAX_SCAN_CHARS]
    try:
        return str(value)[:_MAX_SCAN_CHARS]
    except Exception:  # noqa: BLE001 — resultado exótico não derruba o turno
        return ""


@dataclass
class TurnAuthority:
    """O que se sabe sobre a autoridade deste turno."""

    principal: str = PRINCIPAL_ADMIN
    #: Quem é o externo (endereço, jid, domínio) — vai no card de aprovação.
    principal_ref: str | None = None
    #: Dono do turno. É por ele que o portão acha as liberações aprovadas — e
    #: vem do turno, nunca de argumento escrito pelo modelo.
    user_id: Any = None
    #: A conversa deste turno. Uma liberação só cobre chamadas da conversa onde foi
    #: pedida (fai_20261121_rmr5: uma de 03/10 cobriu um e-mail de outra conversa).
    session_id: Any = None
    tainted: bool = False
    #: De onde veio a contaminação, em ordem ("web_fetch:loja.com.br").
    taint_sources: list[str] = field(default_factory=list)
    #: URLs vistas em resultado de tool (já canônicas).
    seen_urls: set[str] = field(default_factory=set)
    #: ``tool_call.id`` já avaliados pelo portão. O trilho cognitivo delega ao
    #: global para parte das tools, então a MESMA chamada passaria duas vezes e
    #: o relatório da sombra contaria o dobro. Deduplicar por id (e não por
    #: nome) preserva a contagem de duas chamadas iguais no mesmo turno.
    gated_calls: set[str] = field(default_factory=set)
    #: Há um lote de chamadas rodando (ver :func:`lote_de_chamadas`). A
    #: contaminação que chega DENTRO dele fica em ``contaminacao_do_lote`` e só
    #: vale quando o lote fecha.
    em_lote: bool = False
    contaminacao_do_lote: list[str] = field(default_factory=list)
    #: O que ELE escreveu neste turno (a mensagem, ou o texto da tarefa agendada).
    #: Quem lê: a trava de comando no texto da tarefa (`core/scheduler/executor.py`).
    user_text: str = ""
    #: Sites que ele citou (de URL ou domínio solto, "portwatch-vi.xyz"), sem "www.".
    cited_hosts: set[str] = field(default_factory=set)
    #: Sites cuja página o turno já pediu ao `web_fetch` (deu certo ou não).
    pages_read: set[str] = field(default_factory=set)
    #: Sites em que o "leia a página primeiro" já foi dito (uma vez só por turno).
    page_first_warned: set[str] = field(default_factory=set)

    # ── escrita (só código, nunca o modelo) ──────────────────────────────

    def taint(self, source: str) -> None:
        if self.em_lote:
            if source not in self.contaminacao_do_lote:
                self.contaminacao_do_lote.append(source)
            return
        self.tainted = True
        if source and source not in self.taint_sources:
            self.taint_sources.append(source)

    def abrir_lote(self) -> bool:
        """Começa um lote; False se já havia um aberto (aninhar não reabre)."""
        if self.em_lote:
            return False
        self.em_lote = True
        return True

    def fechar_lote(self) -> None:
        """Fecha o lote e aplica a contaminação que chegou durante ele."""
        self.em_lote = False
        pendentes, self.contaminacao_do_lote = self.contaminacao_do_lote, []
        for fonte in pendentes:
            self.taint(fonte)

    def note_tool_result(self, tool_name: str, result: Any) -> None:
        """Registra o que um resultado de tool trouxe para o turno.

        Duas coisas de uma vez, porque as duas dependem do mesmo texto: a
        contaminação (se a tool é fonte externa) e as URLs de procedência (de
        QUALQUER tool — a foto do anúncio chega pelo ``meli_product``).
        """
        texto = _as_text(result)
        if FONTE_EXTERNA in classes_of(tool_name):
            self.taint(tool_name)
        self._note_urls(texto)

    def note_recalled(self, origem: str, texto: str) -> None:
        """Texto de terceiro que o índice devolveu ao prompt, tratado como o resultado
        da tool que o trouxe: contamina o turno e dá procedência às URLs dele."""
        self.taint(f"{FONTE_INDICE}:{origem}")
        self._note_urls(_as_text(texto))

    def _note_urls(self, texto: str) -> None:
        for bruta in _URL_RE.findall(texto):
            if len(self.seen_urls) >= _MAX_URLS:
                return
            canonica = canonical_url(bruta)
            if canonica:
                self.seen_urls.add(canonica)

    def note_user_text(self, text: str) -> None:
        """URL que VOCÊ escreveu tem procedência — é um pedido seu.

        Guarda também o texto e os sites citados (docs/leitura-de-pagina-render-plan.md §11).
        """
        texto = _as_text(text)
        if texto:
            self.user_text = f"{self.user_text}\n{texto}".strip()[:_MAX_SCAN_CHARS]
            novos = cited_hosts(texto)
            self.cited_hosts |= novos
            # Site citado como domínio solto ("no PortWatch (portwatch-vi.xyz)"): a página
            # INICIAL dele tem procedência, como a URL escrita. Só a raiz, sem caminho nem
            # query, então nada sai dentro da URL. Sem isto o `web_fetch` da tarefa agendada
            # (sessão 94ed4321, 26/11) era barrado e o turno pedia aprovação ao Daniel.
            for host in sorted(novos):
                if len(self.seen_urls) >= _MAX_URLS:
                    break
                self.seen_urls.update(
                    canonical_url(f"{esquema}://{pre}{host}")
                    for esquema in ("https", "http") for pre in ("", "www.")
                )
        for bruta in _URL_RE.findall(texto):
            if len(self.seen_urls) >= _MAX_URLS:
                return
            canonica = canonical_url(bruta)
            if canonica:
                self.seen_urls.add(canonica)

    def note_page_read(self, url: str) -> None:
        """O turno pediu esta página ao `web_fetch`."""
        host = host_of(url)
        if host:
            self.pages_read.add(host)

    # ── leitura ──────────────────────────────────────────────────────────

    def url_has_provenance(self, url: str) -> bool:
        """Esta URL apareceu num resultado de tool (ou na sua mensagem)?"""
        canonica = canonical_url(url)
        return bool(canonica) and canonica in self.seen_urls

    def url_is_short_form(self, url: str) -> bool:
        """Esta URL é um TRECHO do caminho de uma URL vista, sem nada de novo?

        Loja publica `/Nome-do-Produto/dp/B083LGFDGJ/ref=x?tag=y` e o modelo, com
        razão, encurta para `/dp/B083LGFDGJ`: nada ali é novo, e a recusa só atrapalha.

        A regra é estreita de propósito, porque esta trava existe contra dado saindo
        DENTRO da URL (`docs/release-request-plan.md` §12.3):

        * mesmo esquema e mesmo host, sem query nem fragmento;
        * trecho CONTÍGUO de UMA URL vista. Subsequência abriria o canal que a trava
          fecha: uma página publicaria um link com o alfabeto repetido em segmentos, e
          qualquer texto seria subsequência dele. Misturar URLs daria o mesmo;
        * a base tem no máximo `_MAX_SEGMENTOS_BASE` segmentos, senão um caminho enorme
          montado para conter toda combinação curta traria o mesmo canal de volta. Com
          o teto são menos de 80 trechos por URL, menos escolhas do que as 2.000 URLs
          exatas que uma página já pode oferecer hoje;
        * pelo menos 2 segmentos: um só não identifica nada.

        Fica de fora de `url_has_provenance` para valer só no `web_fetch`.
        """
        canonica = canonical_url(url)
        if "://" not in canonica or "?" in canonica or "#" in canonica:
            return False
        esquema, resto = canonica.split("://", 1)
        host, _, cauda = resto.partition("/")
        pedido = [p for p in cauda.split("/") if p]
        tamanho = len(pedido)
        if tamanho < 2:
            return False
        prefixo = f"{esquema}://{host}/"
        for vista in self.seen_urls:
            if not vista.startswith(prefixo):
                continue
            caminho = re.split(r"[?#]", vista[len(prefixo):], maxsplit=1)[0]
            partes = [p for p in caminho.split("/") if p]
            if len(partes) > _MAX_SEGMENTOS_BASE:
                continue
            if any(partes[i:i + tamanho] == pedido for i in range(len(partes) - tamanho + 1)):
                return True
        return False

    @property
    def from_external(self) -> bool:
        return self.principal == PRINCIPAL_EXTERNO

    @property
    def unattended(self) -> bool:
        return self.principal == PRINCIPAL_AGENDA

    def summary(self) -> str:
        """Uma linha para log/card."""
        partes = [f"principal={self.principal}"]
        if self.principal_ref:
            partes.append(f"ref={self.principal_ref}")
        partes.append(f"contaminado={'sim' if self.tainted else 'não'}")
        if self.taint_sources:
            partes.append(f"fontes={','.join(self.taint_sources[:5])}")
        return " ".join(partes)


_current: ContextVar[TurnAuthority | None] = ContextVar("neo_turn_authority", default=None)


def principal_from_metadata(metadata: dict[str, Any] | None) -> tuple[str, str | None]:
    """Deriva o principal do metadata do turno. Nunca lê nada escrito pelo LLM.

    - ``principal``/``principal_ref`` explícitos: quem sabe a origem declara
      (é como o pipeline do WhatsApp e o leitor de e-mail vão marcar ``externo``).
    - ``source=schedule`` ou ``unattended``: disparo da agenda.
    - resto: você, falando por um cliente seu.
    """
    meta = metadata or {}
    declarado = str(meta.get("principal") or "").strip().lower()
    if declarado in (PRINCIPAL_ADMIN, PRINCIPAL_EXTERNO, PRINCIPAL_AGENDA):
        ref = meta.get("principal_ref")
        return declarado, (str(ref) if ref else None)
    if str(meta.get("source") or "").strip().lower() == "schedule" or meta.get("unattended"):
        return PRINCIPAL_AGENDA, None
    return PRINCIPAL_ADMIN, None


def bind_authority(authority: TurnAuthority) -> Token:
    """Instala a autoridade no contexto atual (e nas tasks criadas a partir dele)."""
    return _current.set(authority)


def current_authority() -> TurnAuthority | None:
    return _current.get()


def reset_authority(token: Token) -> None:
    """Desinstala a autoridade (par do :func:`bind_authority`)."""
    try:
        _current.reset(token)
    except ValueError:  # pragma: no cover - token de outro contexto
        _current.set(None)


@contextmanager
def turno_de_fundo(
    metadata: dict[str, Any] | None = None, user_id: Any = None
) -> Iterator[TurnAuthority | None]:
    """Autoridade para um disparo que NÃO passa pelo ``process_message``.

    A agenda com ação ``tool`` (``core/scheduler/runners.py``) e a condição de
    uma tarefa (``core/scheduler/tick.py``) chamam o executor direto, sem turno
    cognitivo. Sem isto rodavam como "fora de turno", que o portão trata como
    permitir: a regra de ``unattended`` (disparo sem ninguém na frente pede
    aprovação) nunca valia para o caminho mais desacompanhado que existe.

    Respeita autoridade já instalada — aninhar não reclassifica um turno seu.
    """
    if current_authority() is not None:
        yield current_authority()
        return
    principal, ref = principal_from_metadata(metadata)
    autoridade = TurnAuthority(principal=principal, principal_ref=ref, user_id=user_id)
    token = bind_authority(autoridade)
    try:
        yield autoridade
    finally:
        reset_authority(token)


@contextmanager
def lote_de_chamadas() -> Iterator[None]:
    """As chamadas de tool que o modelo mandou NA MESMA resposta.

    O modelo decide o lote inteiro de uma vez, antes de ver qualquer resultado
    dele. Se a 1ª chamada lê conteúdo de terceiro, esse conteúdo não pode ter
    influenciado a 2ª, então ela não deve ser julgada como "decidida depois de
    ler terceiro". Sem isto, na session-3229310a o `web_fetch` da lista de área
    da Wikipédia, mandado junto com o da lista de população, foi barrado por
    "URL sem procedência" e o modelo foi para o `curl` no sandbox.

    A contaminação que chega durante o lote vale assim que ele fecha, inclusive
    se uma chamada levantar exceção. As URLs vistas nos resultados entram na
    hora, como sempre. Fora de turno, ou com um lote já aberto, não faz nada.
    """
    autoridade = _current.get()
    if autoridade is None or not autoridade.abrir_lote():
        yield
        return
    try:
        yield
    finally:
        autoridade.fechar_lote()


def note_recalled_content(trechos: Iterable[tuple[str, str]]) -> None:
    """Texto de terceiro que o índice pôs no prompt, como ``(origem, texto)``.

    A tool que o leu (``file_read``, ``deep_read``, a tarefa do navegador) contaminou o
    turno em que rodou e deu procedência às URLs do resultado. Sem isto, o mesmo texto
    voltava limpo num turno seguinte: o portão não sabia que o turno leu texto de
    terceiro e o aprendizado automático (PKS, preferências) gravava como se fosse dele.
    """
    authority = _current.get()
    if authority is None:
        return
    for origem, texto in trechos:
        authority.note_recalled(origem, texto)


def recalled_content_in_turn() -> bool:
    """O índice pôs texto de terceiro no prompt deste turno?"""
    authority = _current.get()
    return authority is not None and any(
        str(fonte).split(":", 1)[0] == FONTE_INDICE for fonte in authority.taint_sources
    )


def contamination_sources() -> str:
    """Fontes de terceiro do turno em curso, ou "" quando ele é limpo ou não há turno."""
    authority = _current.get()
    if authority is None or not authority.tainted:
        return ""
    return ", ".join(authority.taint_sources[:3]) or "conteúdo externo"


def note_tool_result(tool_name: str, result: Any) -> None:
    """Registra resultado de tool no turno em curso, se houver um."""
    authority = _current.get()
    if authority is None:
        return
    try:
        authority.note_tool_result(tool_name, result)
    except Exception:  # noqa: BLE001 — observabilidade não derruba turno
        logger.exception("[authority] falha ao registrar resultado de %s", tool_name)
