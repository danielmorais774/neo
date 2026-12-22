"""O roteador do canal: em qual bloco entra a mensagem DELE (docs/canais-plan.md §5).

Puro: recebe o texto, o canal, os blocos e a evidência (já lidos do banco) e
devolve a rota. Sem LLM e sem embedding. A primeira regra que serve decide, e
todas ficam em ``steps``, que é o "por quê?" do compositor e o diário do turno.

| regra | quando |
|-------|--------|
| R1 você escolheu | "responder aqui"/"Vai para" (``pick``; ``"new"`` = bloco novo) ou, por voz, "sobre o treino, …" |
| R2 responde a uma pergunta do Neo | a última fala do Neo num bloco do canal é pergunta, sem resposta, recente; a mensagem é curta ou começa com sim/não/foi… e não cita outro bloco. Só curta (sem sim/não, fora do bloco em foco) é a R2 **fraca** (``Route.weak``): o juiz confere |
| R3 cita o assunto de um bloco | as palavras de assunto da mensagem que aparecem no bloco (título, palavras do assunto OU qualquer mensagem dele) somam ``subject_min``, pesadas pela raridade, com pelo menos uma âncora (``subject_anchor_min``); prefere o canal atual, depois a maior soma, depois o mais recente; bloco de OUTRO canal vira bloco-ponte (D3) |
| R4 parecida com um bloco | desligada até medir (D2) |
| R5 continua o bloco em foco | ele falou num bloco há pouco e a mensagem é curta. Com palavra de assunto que o bloco em foco não tem, é a R5 **fraca** (``Route.weak``): o juiz confere |
| R6 assunto novo | ``general``: bloco novo; ``schedule``: a tarefa mais recente |

A R3 lê o CORPO do bloco (``Evidence``, montada em ``store.route_evidence`` com
o ``content_tsv`` em português do banco). Antes ela só via ``keywords`` (título
e a 1ª mensagem): "e o ZETTROX?", que estava na resposta do Neo, abria bloco
novo; e "quanto", "algo" e "bom" viravam assunto e puxavam qualquer "quanto
custa…" para o bloco do disco (25/11). O peso é o IDF no histórico dele:
"zettrox" está em 6 de 862 conversas (ln 863/7 = 4,8), "novo" em 307 (1,0).

A R2 fraca existe porque "curta" sozinha não diz que é resposta: o contato da
atenção repete "Quer ouvir?" no bloco do bom dia (7 vezes em 27/11), e por 10 min
"amanhã eu compenso o treino", "liga o ar" ou "me lembra de comprar pão" iam para
lá. A rota continua sendo o bloco da pergunta (é o que vale se o modelo não
responder), mas o juiz é chamado (``judge.needs_judge``).

"Fechado" é derivado (parado há mais de ``block_idle_min``), não uma coluna: o
roteador só precisa saber que bloco velho (mais de ``reopen_max_days``) não
reabre por R2/R5/R6, só por R1 ou R3.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

R1, R2, R3, R4, R5, R6 = "R1", "R2", "R3", "R4", "R5", "R6"

#: ``pick`` que pede bloco novo (o ícone ao lado do "Vai para"), como o ``"new"`` do "mover".
PICK_NEW = "new"


def parse_pick(raw: str | None) -> UUID | str | None:
    """O ``pick`` que vem do desktop: id de bloco, ``PICK_NEW`` ou nada. ``ValueError`` se inválido."""
    raw = (raw or "").strip()
    if not raw:
        return None
    if raw == PICK_NEW:
        return PICK_NEW
    return UUID(raw)

#: Começos de resposta a uma pergunta ("sim", "foi bom", "pode"…): curta ou não, é resposta.
_ANSWER_STARTS = frozenset(
    "sim não nao pode foi claro beleza ok okay blz quero manda bora prefiro talvez depois agora "
    "nunca ainda já ja valeu obrigado obrigada show isso exato certo".split()
)

#: Palavras que não contam como conteúdo (para "mensagem curta") nem como assunto.
_STOP = frozenset(
    "a o as os um uma uns umas de da do das dos e é em no na nos nas por para pra pro com sem que se "
    "ao à às seu sua meu minha teu tua isso isto este esta esse essa ele ela eu tu você voce me te lhe "
    "mas mais muito pouco bem tá ta né ne aí ai lá la aqui ali então entao também tambem só so já ja "
    "vai vou foi era ser estar está esta tem ter".split()
)

_VOICE_PICK = re.compile(r"^\s*sobre\s+(?:o|a|os|as)?\s*([\wÀ-ÿ-]+)\s*[,:]", re.IGNORECASE)


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", (text or "").lower()) if unicodedata.category(c) != "Mn")


_ANSWER_FOLD = frozenset(_fold(w) for w in _ANSWER_STARTS)


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[\wÀ-ÿ]+", _fold(text)) if w]


def _content_words(text: str) -> list[str]:
    stop = {_fold(w) for w in _STOP}
    return [w for w in _words(text) if w not in stop and len(w) > 1]


#: Palavras que nunca dizem o ASSUNTO (R3): ``_STOP`` mais pergunta, enchimento e
#: tempo. "quanto", "algo" e "bom" viraram palavra do assunto dos blocos nascidos
#: de "quanto espaço livre…", "o portwatch mudou algo?" e "bom dia", e puxavam para
#: lá "quanto custa…", "algo novo no email?" e "esse filme é bom?" (25/11). O
#: ``_STOP`` fica como está: ele mede "mensagem curta" (R2, R5), e crescer ele
#: mandaria mais mensagens para o bloco em foco.
_NOT_SUBJECT = frozenset(_fold(w) for w in _STOP | frozenset(
    "quanto quanta quantos quantas quando onde como porque pq qual quais quem algo alguma algum "
    "alguns algumas coisa coisas tipo assim então entao porém porem também tambem apenas mesmo ainda "
    "agora hoje ontem amanhã amanha depois antes sempre nunca vez vezes dia dias bom boa bons boas "
    "oi olá ola opa valeu obrigado obrigada beleza blz certo show legal ok okay sim não nao talvez "
    "mim comigo contigo vc nós nos eles elas dele dela deles delas num numa pelo pela pelos pelas "
    "sobre até ate tudo nada outro outra outros outras cada qualquer".split()
))

_SUBJECT_WORD = re.compile(r"[^\W_]+")
#: Link (com esquema, ``www.`` ou ``dominio.tld/caminho``). O ``content_tsv`` guarda o
#: link do corpo inteiro, como um token só; quebrado em palavras na mensagem, ele só
#: acha palavra comum por acaso: ``?list=`` do YouTube casou com "lista" e, somado a
#: "salva", mandou "salva esse mix <link>" para a ponte do Portwatch (26/11).
_URL = re.compile(r"(?:[a-z][a-z0-9+.-]*://|www\.)\S+|\b[\w-]+(?:\.[\w-]+)+/\S*", re.IGNORECASE)
_SUBJECT_MIN_LEN = 3
_SUBJECT_MAX_TERMS = 10


def subject_terms(text: str) -> dict[str, tuple[str, ...]]:
    """As palavras de ASSUNTO da mensagem: chave sem acento → variantes para o tsquery.

    A variante com acento vai junto porque o stemmer português do Postgres só
    dobra o acento às vezes ("avião" → 'aviã', "aviao" → 'avia'; ver
    ``conversation_recall.build_tsquery``). Número sozinho, palavra curta,
    ``_NOT_SUBJECT`` e link (``_URL``) ficam fora.
    """
    out: dict[str, tuple[str, ...]] = {}
    for raw in _SUBJECT_WORD.findall(_URL.sub(" ", (text or "").lower())):
        key = _fold(raw)
        if len(key) < _SUBJECT_MIN_LEN or key.isdigit() or key in _NOT_SUBJECT or key in out:
            continue
        out[key] = tuple(dict.fromkeys((raw, key)))
        if len(out) >= _SUBJECT_MAX_TERMS:
            break
    return out


@dataclass(frozen=True)
class BlockView:
    """Um bloco como o roteador o vê."""

    session_id: UUID
    channel: str
    key: str | None
    title: str
    keywords: tuple[str, ...]
    last_activity_at: datetime
    #: Última mensagem DELE (o prompt da agenda não conta).
    last_user_at: datetime | None = None
    #: Última fala do Neo e quando.
    last_neo_text: str | None = None
    last_neo_at: datetime | None = None


@dataclass(frozen=True)
class Settings:
    open_question_min: float = 10
    focus_min: float = 3
    short_max_tokens: int = 3
    similarity_enabled: bool = False
    block_idle_min: float = 30
    reopen_max_days: float = 2
    #: R3 lê o corpo do bloco (``Evidence``); ``False`` volta a só ``keywords``.
    body_match: bool = True
    #: Soma dos pesos (IDF) das palavras de assunto que o bloco tem para a R3 mandar.
    subject_min: float = 3.3
    #: Palavra com peso menor que isto não entra na soma: comum demais para dizer o
    #: assunto, e o corpo longo de um bloco tem quase todas.
    subject_term_min: float = 1.5
    #: Pelo menos uma palavra da soma precisa pesar isto: só palavra fraca somada não
    #: diz o assunto ("list" 1,83 + "salva" 1,67 = 3,5 levavam para o Portwatch, 26/11).
    subject_anchor_min: float = 2.5

    @classmethod
    def from_ajustes(cls) -> "Settings":
        from shared.ajustes import ajustes

        c = ajustes().channels
        return cls(open_question_min=c.open_question_min, focus_min=c.focus_min,
                   short_max_tokens=c.short_max_tokens, similarity_enabled=c.similarity_enabled,
                   block_idle_min=c.block_idle_min, reopen_max_days=c.reopen_max_days,
                   body_match=c.body_match, subject_min=c.subject_min, subject_term_min=c.subject_term_min,
                   subject_anchor_min=c.subject_anchor_min)


@dataclass(frozen=True)
class Step:
    rule: str
    matched: bool
    note: str


@dataclass(frozen=True)
class Route:
    rule: str
    channel: str
    #: Bloco de destino; ``None`` = criar (bloco novo ou bloco-ponte).
    session_id: UUID | None
    title: str
    why: str
    steps: tuple[Step, ...] = field(default_factory=tuple)
    #: Bloco de OUTRO canal que a mensagem citou (D3): o turno recebe o contexto dele.
    bridge_to: UUID | None = None
    #: R2 ou R5 fraca: o código só tem a mensagem curta. R2: não começa com
    #: sim/não/pode…, e ele não falou no bloco da pergunta agora há pouco. R5: traz
    #: palavra de assunto que o bloco em foco não tem ("placar do flamengo ontem?" 2 min
    #: depois de falar no bom dia, 27/11). A rota é a do código, mas o juiz confere
    #: (``judge.needs_judge``).
    weak: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule, "channel": self.channel,
            "session_id": str(self.session_id) if self.session_id else None,
            "title": self.title, "why": self.why,
            "bridge_to": str(self.bridge_to) if self.bridge_to else None,
            "weak": self.weak,
            "steps": [{"rule": s.rule, "matched": s.matched, "note": s.note} for s in self.steps],
        }


def is_question(text: str | None) -> bool:
    return bool(text) and text.rstrip().rstrip("*_ ").endswith("?")


def starts_like_answer(text: str) -> bool:
    """Começa com sim/não/pode/foi… (``_ANSWER_STARTS``): é resposta, curta ou não."""
    words = _words(text)
    return bool(words) and words[0] in _ANSWER_FOLD


def is_short(text: str, settings: Settings) -> bool:
    return starts_like_answer(text) or len(_content_words(text)) <= settings.short_max_tokens


def _awaiting(b: BlockView) -> bool:
    """O Neo falou por último neste bloco (sem resposta dele depois)."""
    if b.last_neo_at is None:
        return False
    return b.last_user_at is None or b.last_neo_at > b.last_user_at


def open_question(blocks: list[BlockView], channel: str, now: datetime, settings: Settings) -> BlockView | None:
    """A pergunta do Neo ainda em aberto neste canal (a mais recente). D1: deve haver no máximo uma."""
    limit = now - timedelta(minutes=settings.open_question_min)
    abertas = [b for b in blocks if b.channel == channel and _awaiting(b) and is_question(b.last_neo_text)
               and b.last_neo_at is not None and b.last_neo_at >= limit]
    return max(abertas, key=lambda b: b.last_neo_at, default=None)


@dataclass(frozen=True)
class Evidence:
    """O que a mensagem tem em comum com cada bloco (``store.route_evidence``)."""

    #: Peso de cada palavra de assunto da mensagem (chave sem acento → IDF).
    weight: dict[str, float]
    #: Palavras que aparecem no título ou nas palavras do assunto do bloco.
    head: dict[UUID, frozenset[str]] = field(default_factory=dict)
    #: Palavras que aparecem em alguma mensagem do bloco (dele ou do Neo).
    body: dict[UUID, frozenset[str]] = field(default_factory=dict)


def keyword_evidence(text: str, blocks: list[BlockView], settings: Settings) -> Evidence:
    """Sem o banco (falhou, ou ``body_match`` desligado): só as ``keywords``.

    Cada palavra de assunto da mensagem que está nas ``keywords`` vale
    ``subject_min`` (uma basta, como antes da leitura do corpo). Palavra do
    assunto com duas palavras ("bom dia") é quebrada, como no ``to_tsvector``
    do caminho com banco; "bom" e "dia" não são assunto, de propósito: "bom
    dia" reabriria o bloco do bom dia de ontem.
    """
    terms = subject_terms(text)
    head: dict[UUID, frozenset[str]] = {}
    for b in blocks:
        words = {w for k in b.keywords for w in _words(k)}
        hits = frozenset(t for t in terms if t in words)
        if hits:
            head[b.session_id] = hits
    return Evidence(weight={t: settings.subject_min for t in terms}, head=head)


@dataclass(frozen=True)
class _Hit:
    block: BlockView
    score: float
    head: tuple[str, ...]
    body: tuple[str, ...]
    #: O maior peso entre as palavras da soma (a âncora, ``subject_anchor_min``).
    anchor: float = 0.0

    def words(self) -> str:
        return ", ".join(dict.fromkeys((*self.head, *self.body)))


def _hits(evidence: Evidence, blocks: list[BlockView], floor: float) -> list[_Hit]:
    """A soma dos pesos de cada bloco, só com as palavras de peso ≥ ``floor``.

    Sem o piso, três palavras comuns ("o resumo ficou pronto?": 1,8 + 1,2 + 1,4)
    passavam da ``subject_min`` em qualquer bloco de corpo longo.
    """
    conta = {t for t, w in evidence.weight.items() if w >= floor}
    out = []
    for b in blocks:
        head = tuple(sorted(evidence.head.get(b.session_id, frozenset()) & conta))
        body = tuple(sorted((evidence.body.get(b.session_id, frozenset()) & conta) - set(head)))
        if head or body:
            pesos = [evidence.weight[t] for t in (*head, *body)]
            out.append(_Hit(b, round(sum(pesos), 2), head, body, anchor=max(pesos)))
    return out


def subject_hits(evidence: Evidence, blocks: list[BlockView], settings: Settings) -> tuple[list[_Hit], list[_Hit]]:
    """(todos os blocos com palavra de assunto acima do piso, os que a R3 aceita).

    O segundo grupo é o que a R3 decide. O primeiro (a "quase R3") é o que o juiz
    de contexto leva como candidato mesmo sem chegar à ``subject_min``.
    """
    todos = _hits(evidence, blocks, settings.subject_term_min)
    return todos, [h for h in todos if h.score >= settings.subject_min and h.anchor >= settings.subject_anchor_min]


def new_title(text: str) -> str:
    """As 7 primeiras palavras, sem link ("salva esse mix para mim", não o URL do YouTube)."""
    words = _URL.sub(" ", text or "").split() or (text or "").strip().split()
    title = " ".join(words[:7])
    return (title + ("…" if len(words) > 7 else ""))[:80] or "Conversa"


_new_title = new_title


def route(
    text: str,
    channel: str,
    channel_kind: str,
    blocks: list[BlockView],
    now: datetime,
    *,
    pick: UUID | str | None = None,
    settings: Settings | None = None,
    evidence: Evidence | None = None,
) -> Route:
    """Em qual bloco entra ``text``, mandado no canal ``channel``.

    ``evidence`` é o que o banco achou de cada palavra de assunto (corpo e
    raridade); sem ela, a R3 olha só ``keywords`` (``keyword_evidence``).
    ``pick`` é o bloco escolhido ou ``PICK_NEW`` (bloco novo, só esta mensagem).
    """
    s = settings or Settings()
    steps: list[Step] = []
    here = sorted((b for b in blocks if b.channel == channel), key=lambda b: b.last_activity_at, reverse=True)
    old = now - timedelta(days=s.reopen_max_days)

    def done(rule: str, b: BlockView | None, why: str, *, title: str | None = None,
             bridge_to: UUID | None = None, weak: bool = False) -> Route:
        steps.append(Step(rule, True, why))
        return Route(rule=rule, channel=channel, session_id=b.session_id if b else None,
                     title=title or (b.title if b else _new_title(text)), why=why, steps=tuple(steps),
                     bridge_to=bridge_to, weak=weak)

    # R1 — você escolheu
    if pick == PICK_NEW:
        return done(R1, None, "você pediu um bloco novo")
    if pick is not None:
        chosen = next((b for b in blocks if b.session_id == pick), None)
        if chosen is not None and chosen.channel == channel:
            return done(R1, chosen, f"você escolheu \"{chosen.title}\"")
        steps.append(Step(R1, False, "o bloco escolhido não está neste canal"))
    m = _VOICE_PICK.match(text or "")
    if m:
        palavra = _fold(m.group(1))
        alvo = next((b for b in here if palavra in {_fold(k) for k in b.keywords}), None)
        if alvo is not None:
            return done(R1, alvo, f"você disse \"sobre {m.group(1)}\"")
        steps.append(Step(R1, False, f"\"sobre {m.group(1)}\" não é assunto de nenhum bloco"))
    elif pick is None:
        steps.append(Step(R1, False, "nenhum bloco escolhido"))

    if evidence is None:
        evidence = keyword_evidence(text, blocks, s)
    todos, hits = subject_hits(evidence, blocks, s)
    # O bloco em foco (onde ele falou há até ``focus_min``): a R5, e a R2 certa.
    limit = now - timedelta(minutes=s.focus_min)
    foco = max((b for b in here if b.last_user_at and b.last_user_at >= limit),
               key=lambda b: b.last_user_at, default=None)
    # R2 — responde a uma pergunta do Neo
    pergunta = open_question(blocks, channel, now, s)
    if pergunta is None:
        steps.append(Step(R2, False, "nenhuma pergunta do Neo em aberto neste canal"))
    elif not is_short(text, s):
        steps.append(Step(R2, False, f"a mensagem não parece resposta a \"{pergunta.title}\" (longa)"))
    elif any(h.block.session_id != pergunta.session_id for h in hits):
        outro = next(h for h in hits if h.block.session_id != pergunta.session_id)
        steps.append(Step(R2, False, f"cita outro assunto (\"{outro.block.title}\": {outro.words()})"))
    elif starts_like_answer(text):
        return done(R2, pergunta, f"responde à pergunta do Neo em \"{pergunta.title}\"")
    elif foco is not None and foco.session_id == pergunta.session_id:
        # A R5 levaria para o mesmo bloco ("noticias do dia" 13 s depois do "bom dia", 25/11).
        return done(R2, pergunta, f"responde à pergunta do Neo em \"{pergunta.title}\", onde você falou há pouco")
    else:
        return done(R2, pergunta, f"curta, logo depois da pergunta do Neo em \"{pergunta.title}\"", weak=True)

    # R3 — cita o assunto de um bloco (título, palavras do assunto ou o corpo)
    if hits:
        def rank(h: _Hit) -> tuple[int, float, datetime]:
            return (int(h.block.channel == channel), h.score, h.block.last_activity_at)

        h = max(hits, key=rank)
        b = h.block
        onde = "assunto" if h.head and not h.body else ("conversa" if not h.head else "assunto e conversa")
        why = f"cita \"{h.words()}\" ({onde}, peso {h.score:g}) de \"{b.title}\""
        if b.channel == channel:
            return done(R3, b, why)
        # D3: outro canal → bloco-ponte aqui (achado pela chave `bridge:<id>`).
        ponte = next((x for x in here if x.key == f"bridge:{b.session_id}"), None)
        return done(R3, ponte, f"{why} no #{b.channel}: bloco-ponte aqui", title=f"Sobre: {b.title}",
                    bridge_to=b.session_id)
    if not evidence.weight:
        steps.append(Step(R3, False, "a mensagem não tem palavra de assunto"))
    elif todos:
        perto = max(todos, key=lambda h: (h.score, h.block.last_activity_at))
        falta = (f"{perto.score:g} < {s.subject_min:g}" if perto.score < s.subject_min
                 else f"{perto.score:g}, mas nenhuma palavra chega a {s.subject_anchor_min:g}")
        steps.append(Step(R3, False, f"o mais perto foi \"{perto.block.title}\" ({perto.words()}: peso {falta})"))
    else:
        steps.append(Step(R3, False, "não cita o assunto de nenhum bloco"))

    # R4 — parecença (D2)
    steps.append(Step(R4, False, "desligada até medir o acerto (D2)" if not s.similarity_enabled
                      else "sem embedding no roteador puro"))

    # R5 — continua o bloco em foco
    if foco is None:
        steps.append(Step(R5, False, f"você não falou em nenhum bloco nos últimos {s.focus_min:g} min"))
    elif not is_short(text, s):
        steps.append(Step(R5, False, f"mensagem longa demais para continuar \"{foco.title}\""))
    else:
        termos = {t for t, w in evidence.weight.items() if w >= s.subject_term_min}
        no_foco = evidence.head.get(foco.session_id, frozenset()) | evidence.body.get(foco.session_id, frozenset())
        fora = sorted(termos - no_foco)
        if fora:
            return done(R5, foco, f"curta, logo depois de você falar em \"{foco.title}\" "
                                  f"(\"{', '.join(fora)}\" não aparece lá)", weak=True)
        return done(R5, foco, f"continua \"{foco.title}\", onde você falou há pouco")

    # R6 — assunto novo
    if channel_kind == "schedule":
        recente = next((b for b in here if b.last_activity_at >= old), None) or (here[0] if here else None)
        if recente is not None:
            return done(R6, recente, f"no #{channel} só há blocos de tarefa: a mais recente, \"{recente.title}\"")
    return done(R6, None, "assunto novo: bloco novo")
