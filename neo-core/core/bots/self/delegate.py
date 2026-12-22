"""O lado do pai: porta → briefing → etapa (ou pergunta). §4.1, passos 3 a 5.

Chamado pelo turno de canal depois do classificador. Devolve um ``Plan`` que o
`ai_service` executa como mais um ramo do despacho (o fim do turno, o diário e o
trace continuam os mesmos). Nunca levanta: qualquer erro devolve ``None`` e o
turno segue no pai como hoje.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from core.bots.self import brief as briefing
from core.bots.self import store
from core.bots.self.gate import Gate, should_delegate

logger = logging.getLogger(__name__)


@dataclass
class Plan:
    gate: Gate
    title: str
    text: str
    brief: briefing.Brief | None = None
    child_message: str = ""
    missing: list[str] = field(default_factory=list)
    quote_ids: list[str] = field(default_factory=list)
    #: Pergunta ao usuário quando o briefing não resolveu o "antes" (a filha não nasce).
    ask: str | None = None
    #: `shadow` sem "à parte": só mede.
    measure_only: bool = False
    #: A pasta do /workspace desta tarefa (escolhida pelo código, não pelo modelo).
    workdir: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"gate": self.gate.as_dict(), "title": self.title,
                "brief": self.brief.as_dict() if self.brief else None,
                "missing": self.missing, "refs": self.quote_ids, "ask": self.ask,
                "measure_only": self.measure_only}


def title_of(text: str, max_chars: int = 60) -> str:
    """O título da faixa e da sessão filha: o começo do pedido, cortado na palavra."""
    limpo = re.sub(r"\s+", " ", (text or "").strip())
    if len(limpo) <= max_chars:
        return limpo
    corte = limpo[:max_chars].rsplit(" ", 1)[0]
    return corte + "…"


#: "à parte, monta um pdf…": o prefixo força a delegação, como o "sobre o treino, …"
#: da R1 escolhe o bloco. Vale para texto e voz, antes do ícone do compositor (S2).
_PREFIXO = re.compile(r"^\s*(?:à|a)\s+parte\s*[,:;—–-]\s*", re.I)


#: Fora do nome da pasta: verbo de pedido, artigo e preposição ("monta um pdf sobre a…").
_VAZIAS = frozenset({
    "monta", "montar", "faz", "faca", "fazer", "cria", "criar", "gera", "gerar", "escreve", "uma", "uns",
    "umas", "sobre", "para", "pra", "com", "nos", "nas", "das", "dos", "que", "maximo", "minimo", "ate",
    "pelo", "pela", "mim", "meu", "minha", "esse", "essa", "isso", "parte",
})


def workdir_of(title: str) -> str:
    """`/workspace/a-parte/<aaaammdd>-<assunto>-<id>`: a filha trabalha só ali (S1, 28/11).

    Sem isto a 1949fccc listou o /workspace, achou a pasta de um trabalho antigo
    sobre o mesmo assunto e passou 6 rodadas lendo o que já existia.
    """
    import unicodedata
    from datetime import datetime
    from uuid import uuid4

    base = unicodedata.normalize("NFKD", title or "")
    base = "".join(c for c in base if not unicodedata.combining(c)).lower()
    palavras = [w for w in re.findall(r"[a-z0-9]+", base) if len(w) > 2 and w not in _VAZIAS]
    slug = "-".join(palavras)[:40].strip("-") or "tarefa"
    return f"/workspace/a-parte/{datetime.now():%Y%m%d}-{slug}-{uuid4().hex[:6]}"


def pick_of(metadata: dict[str, Any] | None, text: str = "") -> str | None:
    p = str((metadata or {}).get("delegate_pick") or "").strip().lower()
    if p in ("force", "never"):
        return p
    return "force" if _PREFIXO.match(text or "") else None


def strip_prefix(text: str) -> str:
    """O pedido sem o "à parte," (o que a filha e o título recebem)."""
    return _PREFIXO.sub("", text or "", count=1).strip() or (text or "")


async def prepare(
    *,
    db: Any,
    llm: briefing.LLM,
    cfg: Any,
    user_id: UUID | None,
    parent_session_id: UUID,
    message_id: UUID | None,
    text: str,
    decision: Any,
    metadata: dict[str, Any] | None,
) -> Plan | None:
    """`None` = fica no pai sem mais nada. `Plan.measure_only` = fica no pai, mas mediu."""
    try:
        pick = pick_of(metadata, text)
        text = strip_prefix(text) if pick == "force" else text
        gate = should_delegate(
            intent=getattr(getattr(decision, "intent", None), "value", getattr(decision, "intent", None)),
            onde=getattr(decision, "onde", None),
            tool_name=getattr(decision, "tool_name", None),
            skill_hint=getattr(decision, "skill_hint", None),
            text=text, pick=pick, cfg=cfg,
        )
        if not gate.delegate:
            await store.mark_user_message(db, message_id, "delegate", {"mode": cfg.mode, **gate.as_dict()})
            return None
        medir = cfg.mode == "shadow" and pick != "force"
        # A sombra não consulta as tabelas novas: mede antes da migration.
        if not medir and await store.running_count(db, user_id) >= cfg.max_running_per_user:
            gate = Gate(False, f"já há {cfg.max_running_per_user} tarefa(s) à parte rodando")
            await store.mark_user_message(db, message_id, "delegate", {"mode": cfg.mode, **gate.as_dict()})
            return None
        janela = await store.parent_window(db, parent_session_id, limit=cfg.parent_context_messages,
                                           exclude_id=message_id)
        achadas = await store.parent_search(db, parent_session_id, text, limit=cfg.parent_search_messages,
                                            exclude_ids={m.id for m in janela} | ({str(message_id)} if message_id else set()))
        arquivos = await store.parent_files(db, parent_session_id)
        b = await briefing.write_brief(llm, text=text, window=janela, found=achadas, files=arquivos,
                                       timeout_s=cfg.brief_timeout_s, max_chars=cfg.parent_context_max_chars)
        plan = Plan(gate=gate, title=title_of(text), text=text, brief=b)
        if b.ok or b.unresolved:
            plan.missing = briefing.missing_constraints(b.task, briefing.constraints(text)) if b.task else []
            plan.quote_ids = list(b.refs)
        if b.unresolved and not medir:
            plan.ask = b.unresolved[0]
        elif b.ok and not medir:
            fontes = await store.messages_by_ids(db, plan.quote_ids)
            plan.workdir = workdir_of(plan.title)
            plan.child_message = briefing.child_message(
                text=text, brief=b, quotes=fontes, missing=plan.missing, files=arquivos,
                ref_max_chars=cfg.brief_ref_max_chars, workdir=plan.workdir,
            )
        plan.measure_only = medir or not (plan.ask or plan.child_message)
        await store.mark_user_message(db, message_id, "delegate", {"mode": cfg.mode, **plan.as_dict()})
        return plan
    except Exception as exc:  # noqa: BLE001 — a delegação nunca derruba o turno
        logger.warning("[delegation] preparo falhou, o turno segue no pai: %s", exc)
        return None


async def start(db: Any, plan: Plan, *, user_id: UUID | None, parent_session_id: UUID,
                message_id: UUID | None, model: str | None, channel: str | None) -> store.Created:
    """Cria a corrida, a etapa, a sessão filha e o job (o job é quem roda)."""
    return await store.create(
        db, user_id=user_id, parent_session_id=parent_session_id, origin_message_id=message_id,
        text=plan.text, title=plan.title,
        brief_input={"text": plan.text, "task": plan.brief.task if plan.brief else "",
                     "refs": plan.quote_ids, "missing": plan.missing, "workdir": plan.workdir,
                     "brief_ms": round(plan.brief.ms) if plan.brief else None},
        child_message=plan.child_message, kit=plan.gate.kit or "document", model=model, channel=channel,
    )


def started_reply(title: str) -> str:
    """A resposta do pai ao abrir a filha. Título cortado já termina em "…": sem ponto a mais."""
    fim = "" if title.rstrip().endswith(("…", ".", "!", "?")) else "."
    return f"Vou fazer à parte: {title}{fim} Te entrego aqui quando ficar pronto."
ASK_REPLY = "Antes de começar: {question}"
