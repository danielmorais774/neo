"""O redator do contato: COMO o Neo diz o que o porteiro decidiu dizer (presence-attention §9, F3).

Duas vias, com a mesma entrada (``Facts``):

- ``template`` — puro, sempre funciona. É o que a F2 já mandava ("Enquanto você
  estava fora: • …"), mais o bom dia, a oferta das notícias, a volta de uma
  rotina e a volta longa (§20.4);
- ``llm`` — UMA chamada barata (slot ``attention_composer`` do painel) que
  escreve 1–3 frases com a voz do Neo, só com os fatos dados. Falhou, demorou mais
  que ``composer_timeout_s``, voltou fora do formato, com marca de texto
  robótico (``composer_banned``, pergunta demais) ou SEM os itens guardados
  (``mentions_items``) → template.

O modelo nunca decide nada aqui: o que entra (itens, notícias, rotina), o modo, a
abertura (``greeting``) e quantas perguntas cabem já vieram do código. Ele recebe
título + linha de cada item — nunca corpo de e-mail nem conversa (§11).

Genérico de propósito (§20.6): nada aqui supõe a vida de uma pessoa específica.
A rotina entra pelo nome que ELA deu (``phrase``, com artigo), nunca por um caso
especial de atividade.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Awaitable, Callable

logger = logging.getLogger(__name__)

FIRST_OF_DAY = "first_of_day"
LONG_RETURN = "long_return"

#: Como abrir o contato (decidido pelo código, §20.4): ``day`` = bom dia pela
#: hora; ``light`` = curta e informal; ``warm`` = ficou bastante tempo fora;
#: ``none`` = sem saudação.
GREETINGS = ("day", "light", "warm", "none")

#: Aberturas do template, por ``greeting``. ``{salute}`` = bom dia/boa tarde/boa
#: noite pela hora. O id vai no ``decision_reason`` (``opener=…``) para a próxima
#: volta não repetir a mesma.
OPENERS: dict[str, dict[str, str]] = {
    "light": {"l1": "E aí!", "l2": "Opa!", "l3": "Oi de novo!", "l4": "Voltou!"},
    "warm": {"w1": "Opa, de volta!", "w2": "{salute}!", "w3": "Que bom que voltou!", "w4": "E aí, de volta!"},
}


@dataclass
class Facts:
    trigger: str
    now_local: datetime
    mode: str = "text"
    items: list[dict[str, Any]] = field(default_factory=list)
    #: A edição de notícias do dia: ``{"topics": 18, "audio_s": 295, "at": "06:02"}``.
    news: dict[str, Any] | None = None
    #: A rotina do dia: ``[{"activity", "phrase", "start", "end", "detail", "kind"}]``.
    routine: list[dict[str, Any]] = field(default_factory=list)
    name: str | None = None
    items_per_contact: int = 3
    #: Como abrir (``GREETINGS``), decidido em ``release.py``.
    greeting: str = "none"
    #: Minutos fora (volta longa), para o redator calibrar o tom.
    away_min: int | None = None
    #: Abertura do template (id de ``OPENERS``), escolhida por ``pick_opener``.
    opener: str | None = None
    #: Os últimos textos que o Neo mandou sozinho: o redator não repete o começo deles.
    recent: list[str] = field(default_factory=list)
    #: Perguntas que cabem no contato; texto do redator com mais que isso é recusado.
    #: ``None`` = o código conta pelos fatos (``questions_allowed``).
    max_questions: int | None = None
    #: O que a pessoa fazia no Mac antes de sair (§20.8): ``{"minutes", "apps": [{"name", "minutes"}]}``.
    before_leave: dict[str, Any] | None = None
    #: O dia de ontem para o bom dia: ``[{"label": "código", "minutes": 300}]``.
    yesterday: list[dict[str, Any]] = field(default_factory=list)
    #: Sessões de agente da volta (§20.5, V3): ``[{"source", "title", "project", "change", "minutes"}]``.
    work: list[dict[str, Any]] = field(default_factory=list)


def _short(text: str, n: int = 140) -> str:
    """Uma linha de até ``n`` caracteres, sem markdown e cortada entre palavras.

    A linha do item é o começo do corpo do resultado, que costuma vir em markdown:
    em 27/11 o bom dia mostrou "* **Líder:** … com **91.3%** de progres…".
    """
    text = re.sub(r"(?m)^\s*(?:[*+\-]|#{1,6}|>)\s+", "", text or "")  # marcador de lista/título/citação
    text = re.sub(r"\*\*|__|`", "", text)  # negrito e código (o "_" de nome de arquivo fica)
    text = " ".join(text.split())
    if len(text) <= n:
        return text
    cut = text[: n - 1]
    if " " in cut[n // 2:]:
        cut = cut[: cut.rindex(" ")]
    return cut.rstrip(" ,;:.-") + "…"


def _salute_word(now_local: datetime) -> str:
    h = now_local.hour
    return "Bom dia" if 5 <= h < 12 else ("Boa tarde" if 12 <= h < 18 else "Boa noite")


def _salute(now_local: datetime, name: str | None) -> str:
    word = _salute_word(now_local)
    return f"{word}, {name}!" if name else f"{word}!"


def pick_opener(greeting: str, recent_ids: list[str], now_local: datetime) -> str | None:
    """A abertura menos usada nos últimos contatos; empate desfeito pelo relógio. Pura.

    Determinística (mesma entrada, mesma saída) e sem repetir em sequência: com
    4 opções por tom, 3 voltas seguidas nunca abrem igual.
    """
    options = list(OPENERS.get(greeting, {}))
    if not options:
        return None
    uses = {k: recent_ids.count(k) for k in options}
    shift = (now_local.toordinal() + now_local.hour) % len(options)
    rotated = options[shift:] + options[:shift]
    last = recent_ids[-1] if recent_ids else None
    return min(rotated, key=lambda k: (uses[k], k == last))


def opener_text(opener: str | None, now_local: datetime) -> str:
    for group in OPENERS.values():
        if opener in group:
            return group[opener].format(salute=_salute_word(now_local))
    return ""


def _hhmm(raw: str) -> str:
    return raw if raw != "24:00" else "meia-noite"


def _news_line(news: dict[str, Any], *, ask: bool = True) -> str:
    bits = []
    if news.get("topics"):
        bits.append(f"{news['topics']} assuntos")
    if news.get("audio_s"):
        minutes = max(1, round(int(news["audio_s"]) / 60))
        bits.append(f"{minutes} min de áudio")
    extra = f" ({', '.join(bits)})" if bits else ""
    if not ask:
        # Já há uma pergunta no contato (a da rotina): a oferta vira afirmação.
        return f"As notícias de hoje já estão prontas{extra}."
    return f"As notícias de hoje estão prontas{extra}. Quer ouvir?"


def _routine_line(routine: list[dict[str, Any]]) -> str:
    parts = []
    for r in routine:
        what = r.get("phrase") or r.get("activity") or "rotina"
        when = f"das {r['start']} às {_hhmm(r['end'])}" if r.get("start") else ""
        detail = f" ({r['detail']})" if r.get("detail") else ""
        parts.append(" ".join(p for p in (what, when) if p) + detail)
    return "Hoje: " + "; ".join(parts) + "."


def _routine_question(item: dict[str, Any], *, lead: bool = True) -> str:
    """"Como foi <phrase>?" — genérico. Sem ``phrase`` (artigo desconhecido), não
    nomeia a rotina: o código não adivinha "o"/"a" (§20.4)."""
    ref = item.get("ref_json") or {}
    phrase = str(ref.get("phrase") or "").strip()
    body = f"como foi {phrase}?" if phrase else "como foi lá?"
    return f"E aí, {body}" if lead else body[:1].upper() + body[1:]


def _header(items: list[dict[str, Any]], trigger: str) -> str:
    reasons = [str(i.get("hold_reason") or "") for i in items]
    sources = {i.get("source") for i in items}
    if any(r == "stealth" for r in reasons):
        return "Enquanto você estava no modo silencioso:"
    if any(r.startswith("window:") for r in reasons):
        return "Acabou o horário sem contato. Enquanto isso:"
    if sources == {"reminder"}:
        return "Você pediu pra eu lembrar:"
    if trigger == "break" or any(r in ("neo_turn", "busy:neo_turn") for r in reasons):
        return "Chegou enquanto eu respondia:"
    if any(r.startswith("presence:busy") or r.startswith("busy") for r in reasons):
        return "Enquanto você estava ocupado:"
    if trigger == FIRST_OF_DAY:
        return "Guardei pra você:"
    return "Enquanto você estava fora:"


def _item_text(it: dict[str, Any]) -> str:
    if it.get("source") == "reminder":
        return _short(it.get("line") or it.get("title"))
    line = _short(it.get("line") or "")
    title = _short(it.get("title") or "Neo", 80)
    return f"{title}: {line}" if line else title


def _dur(minutes: Any) -> str:
    from core.presence.activity import fmt_minutes

    return fmt_minutes(int(minutes or 0))


def _before_leave_line(bl: dict[str, Any]) -> str:
    """O app observado identifica a atividade, mas não prova qual era a tarefa."""
    apps = [a for a in (bl.get("apps") or []) if a.get("name")][:2]
    if not apps:
        return ""
    names = " e ".join(str(a["name"]) for a in apps)
    return f"Antes de sair, você estava usando {names}."


def _resume_question(f: Facts) -> str | None:
    """Só oferece retomada quando há uma única conversa anterior identificada."""
    previous = [w for w in f.work[:2] if w.get("change") == "last_driven"]
    if len(previous) != 1:
        return None
    title = previous[0].get("title")
    if not title:
        return None
    return f"Quer retomar a conversa “{title}”?"


def _work_lines(work: list[dict[str, Any]]) -> str:
    """O lembrete das sessões de agente: o que terminou, o que roda, onde parou (§20.5).

    Sessões no mesmo estado viram UMA frase ("As sessões “A” e “B” ainda tão
    rodando"): repetir "A sessão … ainda tá rodando" duas vezes soava robótico
    (medido no 1º E2E, 26/11). A pergunta fica para o fim do contato.
    """
    groups: dict[str, list[str]] = {}
    for w in work[:2]:
        where = f"“{w['title']}”" + (f" ({w['source']})" if w.get("source") else "")
        groups.setdefault(w["change"], []).append(where)
    parts = []
    for change in ("finished", "running", "last_driven"):
        names = groups.get(change)
        if not names:
            continue
        both = " e ".join(names)
        many = len(names) > 1
        if change == "finished":
            parts.append(f"{'As sessões' if many else 'A sessão'} {both} "
                         f"{'terminaram' if many else 'terminou'} enquanto você tava fora.")
        elif change == "running":
            parts.append(f"{'As sessões' if many else 'A sessão'} {both} "
                         f"ainda {'tão' if many else 'tá'} rodando.")
        else:
            parts.append(f"Você estava na conversa {both}.")
    return " ".join(parts)


def _yesterday_line(rows: list[dict[str, Any]]) -> str:
    parts = [f"{_dur(r['minutes'])} de {r['label']}" for r in rows if r.get("label")]
    return ("Ontem foram " + " e ".join(parts) + ".") if parts else ""


def _long_return(f: Facts, routine_items: list[dict[str, Any]], others: list[dict[str, Any]]) -> tuple[str, str]:
    """A volta longa: abertura + (rotina) + o lembrete do que fazia + o que tem, sem lista (§20.4)."""
    parts: list[str] = []
    opener = opener_text(f.opener, f.now_local)
    if opener:
        parts.append(opener)
    if routine_items:
        parts.append(_routine_question(routine_items[0], lead=not opener))
    ask = ""
    if f.work:
        # Sessão de agente é mais específica que o app: ganha do "antes de sair" (§20.5).
        parts.append(_work_lines(f.work))
        ask = _resume_question(f) or ""
    elif f.before_leave:
        line = _before_leave_line(f.before_leave)
        if line:
            parts.append(line)
    if others:
        first = _item_text(others[0]).rstrip(".")
        rest = len(others) - 1
        tail = f", e mais {rest} coisa{'s' if rest > 1 else ''}" if rest > 0 else ""
        parts.append(f"Enquanto isso: {first}{tail}.")
    # Uma pergunta só, no fim; com a volta da rotina, a pergunta já é a dela.
    if ask and not routine_items and questions_allowed(f):
        parts.append(ask)
    text = " ".join(parts).strip()
    return text, _speakable(text)


def template(f: Facts) -> tuple[str, str]:
    """(texto para o chat, texto para falar). Puro."""
    routine_items = [i for i in f.items if i.get("source") == "routine"]
    others = [i for i in f.items if i.get("source") != "routine"]
    if f.trigger == LONG_RETURN:
        return _long_return(f, routine_items, others)
    head: list[str] = []
    spoken_head: list[str] = []
    if f.trigger == FIRST_OF_DAY:
        head.append(_salute(f.now_local, f.name))
        if f.news:
            head.append(_news_line(f.news, ask=not routine_items))
        if f.routine:
            head.append(_routine_line(f.routine))
        if f.yesterday:
            head.append(_yesterday_line(f.yesterday))
    for r in routine_items[:1]:
        head.append(_routine_question(r))
    spoken_head = list(head)

    lines: list[str] = []
    spoken: list[str] = []
    if others:
        header = _header(others, f.trigger)
        shown = others[: f.items_per_contact]
        lines = [header] + [f"• {_item_text(i)}" for i in shown]
        spoken_items = [_item_text(i).rstrip(".") for i in shown]
        rest = len(others) - len(shown)
        if rest > 0:
            lines.append(f"• e mais {rest} coisa{'s' if rest > 1 else ''}.")
            spoken_items.append(f"e mais {rest} coisa{'s' if rest > 1 else ''}")
        spoken = [header + " " + "; ".join(spoken_items) + "."]

    text = "\n".join([" ".join(head)] + lines if head else lines).strip()
    say = " ".join(spoken_head + spoken).strip()
    return text, _speakable(say)


def _speakable(text: str) -> str:
    """Sem marcação: o TTS leria os símbolos."""
    text = re.sub(r"[*_#`•]+", "", text)
    return " ".join(text.split())


_SYSTEM = (
    "Você é o Neo, o assistente pessoal de quem está lendo, mandando uma mensagem por conta própria. "
    "Fale direto com a pessoa, de 'você', sem supor gênero. Escreva em português do Brasil, em 1 a 3 "
    "frases curtas, tom de alguém próximo, natural, sem markdown, sem listas, sem emoji. Use SÓ os "
    "fatos do JSON: não invente nada, não suponha nada da vida da pessoa além deles, não ofereça nada "
    "que não esteja lá (nada de 'quer que eu…', 'posso…', 'te conto depois'), não diga que fez algo "
    "que os fatos não dizem. Regras:\n"
    "- 'greeting' diz como abrir: 'day' = cumprimente pela hora ('bom dia', 'boa tarde', 'boa noite'); "
    "'light' = abertura curta e informal ('e aí', 'opa'); 'warm' = abertura um pouco mais calorosa; "
    "'none' = não cumprimente. Nunca diga 'bem-vindo de volta' e nunca comente quanto tempo a pessoa "
    "ficou fora;\n"
    "- 'recent' são as últimas mensagens que você mandou sozinho: não comece do mesmo jeito nem repita "
    "a estrutura delas;\n"
    "- 'routine_return' presente: a pessoa voltou dessa rotina. Comece por ela, numa pergunta curta e "
    "natural sobre como foi, usando 'phrase' quando vier ('como foi <phrase>?'); pode citar 'detail' "
    "de passagem; não descreva a rotina de volta;\n"
    "- 'news' presente: diga que as notícias de hoje estão prontas e, se não houver 'routine_return', "
    "TERMINE perguntando se a pessoa quer ouvir (é a pergunta do bom dia);\n"
    "- 'routine' presente: mencione a rotina do dia em poucas palavras;\n"
    "- 'before_leave' presente: é o que a pessoa fazia no Mac antes de sair (app e 'tempo' de uso). "
    "Diga apenas qual app estava usando ('antes de sair, você estava usando o Figma'). O tempo de "
    "uso não ajuda a identificar a tarefa: omita-o. Só conhecer o app não autoriza perguntar se "
    "quer continuar. Não invente projeto, arquivo nem tarefa;\n"
    "- 'work' presente: sessões de agente de código da pessoa (Claude Code, Antigravity). 'finished' = "
    "terminou enquanto ela estava fora; 'running' = ainda está rodando; 'last_driven' = conversa "
    "que ela estava usando. Identifique a conversa pelo título e pelo aplicativo. Não afirme que "
    "continua parada ou intacta, nem invente pendência, resultado ou ponto exato de retomada. "
    "Com 'last_driven', priorize identificar a conversa na própria pergunta para não repetir o título;\n"
    "- 'resume_question' é a pergunta de retomada permitida. Sem 'routine_return', se fizer uma "
    "pergunta na volta longa, termine com esse texto exato, que identifica a conversa. Se for null, "
    "não pergunte sobre retomada. Nunca use 'continuar daí', 'continuar por lá' ou 'vai continuar?';\n"
    "- 'yesterday' presente: uma frase curta sobre ontem com os tempos dados ('ontem foram 5h de "
    "código'); sem elogio nem cobrança;\n"
    "- 'items': diga o fato, direto, do mais importante ao menos ('<tarefa> terminou', '<pessoa> "
    "mandou mensagem'), sem 'chegou uma notificação'; se forem muitos, agrupe ('e mais duas coisas');\n"
    "- 'max_questions' é o número EXATO de perguntas permitidas na mensagem inteira: com 0, nenhuma "
    "frase termina em '?' (nem 'tudo bem?');\n"
    "- use o nome no máximo uma vez, e só se 'name' vier preenchido."
)
_VOICE = (
    " A mensagem vai ser FALADA em voz alta: frases naturais, sem símbolos, sem siglas soletradas, "
    "horas do jeito que se fala ('meio-dia', 'duas da tarde')."
)


def questions_allowed(f: Facts) -> int:
    """Quantas perguntas cabem: só as que os fatos pedem (a da rotina, a oferta das
    notícias no bom dia). Sem nada a perguntar, nenhuma — nem "tudo bem?". Pura."""
    if f.max_questions is not None:
        return f.max_questions
    asks = (any(i.get("source") == "routine" for i in f.items)
            or (f.trigger == FIRST_OF_DAY and bool(f.news))
            or (f.trigger == LONG_RETURN and bool(_resume_question(f))))
    return 1 if asks else 0


def _routine_return(f: Facts) -> dict[str, Any] | None:
    for i in f.items:
        if i.get("source") == "routine":
            ref = i.get("ref_json") or {}
            return {"activity": ref.get("activity") or i.get("title"), "phrase": ref.get("phrase"),
                    "detail": ref.get("detail"), "place": ref.get("place")}
    return None


def _facts_json(f: Facts) -> str:
    others = [i for i in f.items if i.get("source") != "routine"]
    cap = max(f.items_per_contact, 5)
    return json.dumps({
        "trigger": f.trigger,
        # Sem ``away_min``: dado ao redator, ele comentava "faz 55 minutinhos que você
        # saiu" (medido 26/11). O tempo fora só escolhe o ``greeting`` (código).
        "greeting": f.greeting,
        "agora": f.now_local.strftime("%A %H:%M"),
        "name": f.name,
        "news": f.news,
        "routine": f.routine or None,
        "routine_return": _routine_return(f),
        "work": [{"source": w.get("source"), "title": w.get("title"), "project": w.get("project"),
                  "change": w.get("change")} for w in f.work[:2]] or None,
        "before_leave": (
            {"apps": [{"name": a.get("name"), "tempo": _dur(a.get("minutes")), "category": a.get("category")}
                      for a in (f.before_leave.get("apps") or [])[:2]]}
            if f.before_leave and not f.work else None
        ),
        "yesterday": [{"label": r.get("label"), "tempo": _dur(r.get("minutes"))} for r in f.yesterday] or None,
        "items": [
            {"source": i.get("source"), "title": _short(i.get("title") or "", 80),
             "line": _short(i.get("line") or "", 200),
             "detail": (i.get("ref_json") or {}).get("detail"),
             "why_held": i.get("hold_reason")}
            for i in others[:cap]
        ],
        "more_items": max(0, len(others) - cap),
        "resume_question": _resume_question(f) if f.trigger == LONG_RETURN else None,
        "max_questions": questions_allowed(f),
        "recent": [_short(t, 200) for t in f.recent] or None,
    }, ensure_ascii=False)


def _clean(raw: str, *, max_chars: int, banned: tuple[str, ...] = (), max_questions: int | None = None) -> str | None:
    text = (raw or "").strip().strip('"').strip()
    if not text or len(text) > max_chars or "```" in text or text.startswith("{"):
        return None
    low = text.lower()
    if any(b and b.lower() in low for b in banned):
        return None
    if max_questions is not None and text.count("?") > max_questions:
        return None
    text = text[:1].upper() + text[1:]
    return _speakable(text) if text else None


#: Palavras de título que não identificam item nenhum (não servem de prova de que foi citado).
_GENERIC = frozenset({
    "para", "como", "sobre", "pelo", "pela", "com", "aviso", "avisos", "tarefa", "resultado",
    "mensagem", "nova", "novo", "lembrete", "continuacao", "pronto", "pronta", "agora",
})


def _fold(text: str) -> str:
    """Minúsculo e sem acento, para comparar palavra com palavra."""
    nfkd = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in nfkd if not unicodedata.combining(c)).lower()


def _item_keys(item: dict[str, Any]) -> set[str]:
    """Os começos (5 letras) das palavras que identificam o item: do título, ou da linha no lembrete."""
    raw = item.get("line") if item.get("source") == "reminder" else item.get("title")
    words = re.findall(r"[^\W\d_]{4,}", _fold(str(raw or "")))
    return {w[:5] for w in words if w not in _GENERIC}


def mentions_items(text: str, items: list[dict[str, Any]], *, first_n: int = 2) -> bool:
    """O texto cita os primeiros itens guardados? Puro.

    Cada um dos ``first_n`` primeiros itens (fora a volta de rotina, que tem a
    pergunta dela) precisa de pelo menos uma palavra do título no texto. Item
    sem palavra que o identifique não conta. Medido 26/11: com 4 resultados do
    Sistema X guardados, o redator escreveu só "Você tinha parado no Claude Code…".
    """
    folded = _fold(text)
    for it in [i for i in items if i.get("source") != "routine"][:first_n]:
        keys = _item_keys(it)
        if keys and not any(k in folded for k in keys):
            return False
    return True


LLM = Callable[[str, str], Awaitable[str]]


async def compose(f: Facts, *, llm: LLM | None, timeout_s: float, max_chars: int,
                  banned: tuple[str, ...] = ()) -> tuple[str, str, str]:
    """(texto, texto falado, como) — ``como`` = ``llm`` ou ``template[:motivo]``."""
    text, spoken = template(f)
    if llm is None:
        return text, spoken, "template"
    system = _SYSTEM + (_VOICE if f.mode == "voice" else "")
    try:
        raw = await asyncio.wait_for(llm(system, _facts_json(f)), timeout=timeout_s)
    except asyncio.TimeoutError:
        logger.info("[attention] redator passou de %.0f s — template", timeout_s)
        return text, spoken, "template:timeout"
    except Exception as exc:  # noqa: BLE001
        logger.warning("[attention] redator falhou — template: %s", exc)
        return text, spoken, "template:error"
    clean = _clean(raw, max_chars=max_chars, banned=banned, max_questions=questions_allowed(f))
    if clean is None:
        logger.info("[attention] redator devolveu fora do formato — template: %r", (raw or "")[:200])
        return text, spoken, "template:format"
    if not mentions_items(clean, f.items):
        logger.info("[attention] redator deixou os itens de fora — template: %r", clean[:200])
        return text, spoken, "template:items"
    resume_question = _resume_question(f)
    if (f.trigger == LONG_RETURN and _routine_return(f) is None and "?" in clean
            and (not resume_question or not clean.endswith(resume_question))):
        return text, spoken, "template:resume_question"
    return clean, clean, "llm"


def llm_from_router(db: Any, llm_router: Any) -> LLM:
    """O slot ``attention_composer`` do painel, resolvido a CADA contato."""
    from shared import Message, MessageRole

    async def call(system: str, user: str) -> str:
        from modules.model_config import get_model_config

        cfg = await get_model_config(db, "attention_composer")
        provider = llm_router.get_provider(cfg["provider"])
        resp = await provider.complete(
            messages=[Message(role=MessageRole.SYSTEM, content=system),
                      Message(role=MessageRole.USER, content=user)],
            model=cfg.get("model"), temperature=0.5, max_tokens=300, disable_thinking=True,
        )
        return resp.get_content() or ""

    return call
