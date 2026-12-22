"""Chaves dos blocos: para qual sessão vai o que o Neo diz sozinho (docs/canais-plan.md §3.3, §4).

Puro e sem LLM. O produtor já sabe o assunto, então não passa pelo roteador (que
é só para a mensagem DELE, na C2): a chave sai do que o produtor tem em mãos.

| assunto | canal | chave |
|---------|-------|-------|
| bom dia | geral | ``day:<dia>`` |
| voltas do dia | geral | ``arrival:<dia>`` (D5) |
| rotina ("como foi o treino?") | geral | ``routine:<entity_id>:<dia>`` (a ``dedup_key`` do item) |
| lembrete | geral | ``reminder:<attention_item_id>`` |
| tarefa agendada | agenda | ``task:<scheduled_task_id>`` |
| chamado de suporte | geral | ``chamado:<job_id>`` (a ficha e tudo o que vem depois dela) |
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

GERAL = "geral"
AGENDA = "agenda"

#: Gatilho do bom dia no porteiro (``core.attention.gatekeeper.FIRST_OF_DAY``).
_FIRST_OF_DAY = "first_of_day"


@dataclass(frozen=True)
class Block:
    """Um bloco de canal: a chave da sessão, o título da lista e as palavras do assunto."""

    channel: str
    key: str
    title: str
    #: Palavras do assunto (regra R3 do roteador, C2). Escritas pelo código.
    keywords: tuple[str, ...] = field(default_factory=tuple)


def _ddmm(day: date) -> str:
    return day.strftime("%d/%m")


def task_block(task_id: Any, name: str) -> Block:
    return Block(AGENDA, f"task:{task_id}", name, keywords=_words(name))


def email_block(mailbox: str, day: date) -> Block:
    title = f"E-mail · {mailbox} · {_ddmm(day)}"
    return Block(GERAL, f"email:{mailbox}:{day.isoformat()}", title, keywords=("e-mail", "vigia"))


def chamado_block(chamado_id: Any, assunto: str) -> Block:
    """O bloco do #geral de um chamado de suporte: a ficha, a revisão, o merge.

    Um chamado é um assunto: tudo o que o suporte diz sobre ele cai no mesmo bloco,
    e não na conversa que estiver aberta (fai_20261209_529d).
    """
    assunto = " ".join(str(assunto or "").split()) or "(sem assunto)"
    return Block(GERAL, f"chamado:{chamado_id}", f"Chamado: {assunto}"[:120],
                 keywords=("chamado", "suporte", *_words(assunto, limit=10)))


def contact_block(trigger: str, items: list[dict[str, Any]], day: date) -> Block:
    """O bloco do #geral onde mora a fala de um contato da atenção.

    - bom dia: ``day:<dia>``, mesmo que traga itens (o assunto é o dia);
    - com uma rotina entre os itens: o bloco dela. A pergunta "como foi?" é o
      assunto principal e é o que a resposta dele vai responder;
    - um lembrete só: o bloco dele;
    - o resto ("enquanto você estava fora", fim do silêncio, fim de janela): um
      bloco por dia, ``arrival:<dia>`` (D5). Duas voltas no mesmo dia caem no
      mesmo bloco.
    """
    if trigger == _FIRST_OF_DAY:
        return Block(GERAL, f"day:{day.isoformat()}", f"Bom dia · {_ddmm(day)}",
                     keywords=("bom dia", "notícias", "noticias"))
    for it in items:
        if it.get("source") == "routine":
            ref = it.get("ref_json") or {}
            activity = str(ref.get("activity") or it.get("title") or "rotina")
            key = str(it.get("dedup_key") or f"routine:{ref.get('entity_id') or activity}:{day.isoformat()}")
            words = _words(" ".join(str(x) for x in (activity, ref.get("detail"), ref.get("place")) if x))
            return Block(GERAL, key, f"{activity} · {_ddmm(day)}", keywords=words)
    if len(items) == 1 and items[0].get("source") == "reminder":
        it = items[0]
        title = str(it.get("title") or it.get("line") or "lembrete")
        return Block(GERAL, f"reminder:{it.get('id')}", f"Lembrete: {title}"[:120], keywords=_words(title))
    words = _words(" ".join(str(i.get("title") or "") for i in items))
    return Block(GERAL, f"arrival:{day.isoformat()}", f"Enquanto você estava fora · {_ddmm(day)}",
                 keywords=words)


#: Palavras que não dizem o assunto. Curta de propósito: a R3 (C2) mede o acerto.
_STOP = frozenset(
    "a o as os um uma uns umas de da do das dos e é em no na nos nas por para pra com sem que se "
    "ao à às seu sua meu minha teu tua isso isto este esta esse essa — - · : ,".split()
)


def _words(text: str, *, limit: int = 12) -> tuple[str, ...]:
    out: list[str] = []
    for raw in (text or "").lower().replace("/", " ").split():
        w = raw.strip(".,;:!?()[]\"'“”«»")
        if len(w) < 3 or w in _STOP or w in out:
            continue
        out.append(w)
        if len(out) >= limit:
            break
    return tuple(out)
