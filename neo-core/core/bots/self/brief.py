"""O briefing: o que a filha recebe do pai (docs/bots-sessao-filha-plan.md §4.2).

"faz um pdf daquela forma que você me disse antes" não serve à filha como está:
ela não tem o "antes". Três camadas, e só a primeira é escrita por modelo:

1. **a tarefa reescrita**: o slot ``delegation_planner`` (chamada pequena, não o
   cérebro) lê o pedido, as falas recentes do pai e os arquivos, e devolve
   ``task`` + ``refs`` (ids das mensagens em que se apoiou) + ``unresolved``;
2. **as fontes, íntegras**: o código anexa o texto literal de cada ``ref`` que
   existe. Se a reescrita resumir mal "a forma que você disse", a filha ainda lê
   a forma original. O modelo escreve, o código entrega;
3. **a guarda**: números com unidade, formato e nomes da mensagem dele precisam
   estar na tarefa; o que faltar vai copiado da mensagem.

``unresolved`` não vazio → o pai pergunta, e a filha não nasce. Tudo aqui é
puro, menos ``write_brief`` (a chamada) e ``llm_for_role``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Awaitable, Callable

from core.bots.self.gate import normalize

logger = logging.getLogger(__name__)

ROLE = "delegation_planner"

LLM = Callable[[str, str, int, float], Awaitable[str]]


@dataclass(frozen=True)
class ParentMessage:
    id: str
    role: str
    text: str
    created_at: datetime | None = None


@dataclass
class Brief:
    task: str = ""
    refs: list[str] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)
    ms: float = 0.0
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and bool(self.task.strip())

    def as_dict(self) -> dict[str, Any]:
        return {"task": self.task, "refs": self.refs, "unresolved": self.unresolved,
                "ms": round(self.ms), "error": self.error}


# ── a guarda (camada 3) ─────────────────────────────────────────────────

_UNIDADES = (
    r"p[aá]ginas?|pags?|palavras?|linhas?|slides?|itens|t[oó]picos?|minutos?|min|segundos?|s|"
    r"colunas?|caracteres|mb|kb|gb|px|%|fotos?|imagens?|perguntas?|quest[oõ]es|partes?|se[cç][oõ]es"
)
_NUMERO_COM_UNIDADE = re.compile(
    rf"(?:\b(?:no m[aá]ximo|no m[ií]nimo|at[eé]|pelo menos|menos de|mais de|cerca de)\s+)?"
    rf"\b\d+(?:[.,]\d+)?\s*(?:{_UNIDADES})\b",
    re.I,
)
_FORMATOS = re.compile(r"\b(pdf|docx?|xlsx?|csv|pptx?|png|jpe?g|svg|mp3|wav|mp4|zip|html|markdown|md)\b", re.I)
_NOME_PROPRIO = re.compile(r"(?<![.!?]\s)(?<!^)\b([A-ZÁÉÍÓÚÂÊÔÃÕÇ][a-záéíóúâêôãõç]{2,}(?:\s+[A-ZÁÉÍÓÚÂÊÔÃÕÇ][a-záéíóúâêôãõç]{2,})*)")


def constraints(text: str) -> list[str]:
    """O que não pode cair na reescrita: números com unidade, formato e nomes próprios."""
    saida: list[str] = []
    vistos: set[str] = set()

    def add(item: str) -> None:
        chave = normalize(item).strip()
        if chave and chave not in vistos:
            vistos.add(chave)
            saida.append(item.strip())

    for m in _NUMERO_COM_UNIDADE.finditer(text or ""):
        add(m.group(0))
    for m in _FORMATOS.finditer(text or ""):
        add(m.group(1).lower())
    for m in _NOME_PROPRIO.finditer(text or ""):
        add(m.group(1))
    return saida


def missing_constraints(task: str, itens: list[str]) -> list[str]:
    """Os itens da guarda que a tarefa reescrita não traz (comparação sem acento e sem caixa)."""
    alvo = normalize(task)
    faltam: list[str] = []
    for item in itens:
        numeros = re.findall(r"\d+(?:[.,]\d+)?", item)
        if numeros:
            # "no máximo 4 páginas" está na tarefa se o número e a unidade estão.
            unidade = normalize(re.sub(r"[\d.,]+", " ", item)).split()
            ok = all(n in alvo for n in numeros) and (not unidade or unidade[-1][:4] in alvo)
        else:
            ok = normalize(item) in alvo
        if not ok:
            faltam.append(item)
    return faltam


# ── o planejador (camada 1) ─────────────────────────────────────────────

PLANNER_SYSTEM = (
    "Você prepara o pedido do usuário para OUTRA sessão do Neo, que vai fazer o trabalho "
    "sem ver esta conversa. Escreva em `task` a tarefa completa, em português, na segunda "
    "pessoa (\"Monte…\"): o objetivo, o formato do entregável, as restrições (números, "
    "páginas, idioma, prazo) e as decisões de conteúdo que o pedido herda da conversa "
    "(\"daquela forma\", \"aquilo que você disse\", \"igual ao de antes\").\n"
    "Em `refs`, os ids (m1, m2…) das mensagens em que você se apoiou. O texto delas vai "
    "ÍNTEGRO junto da tarefa: não copie trechos longos, diga só o que usar de cada uma.\n"
    "Se o pedido aponta para algo que NÃO está nas mensagens abaixo, não invente nem "
    "chute: ponha em `unresolved` uma pergunta curta para o usuário (ex.: \"qual forma: a "
    "do resumo em tópicos ou a do relatório?\"). Pedido que se basta sozinho tem `refs` e "
    "`unresolved` vazios.\n"
    "Responda SÓ o JSON, sem texto em volta: "
    "{\"task\": \"...\", \"refs\": [\"m2\"], \"unresolved\": []}"
)


def planner_prompt(
    text: str,
    window: list[ParentMessage],
    found: list[ParentMessage],
    files: list[dict[str, Any]],
    *,
    max_chars: int,
) -> tuple[str, dict[str, str]]:
    """`(user, mapa m<n> → id real)`. As mensagens vão da mais antiga para a mais nova."""
    mapa: dict[str, str] = {}
    linhas: list[str] = []
    usados = 0
    todas = sorted({m.id: m for m in [*found, *window]}.values(),
                   key=lambda m: m.created_at or datetime.min)
    for i, m in enumerate(todas, start=1):
        chave = f"m{i}"
        mapa[chave] = m.id
        quem = "usuário" if m.role == "user" else "Neo"
        corpo = (m.text or "").strip()
        resto = max(200, max_chars - usados)
        if len(corpo) > resto:
            corpo = corpo[:resto] + " […]"
        usados += len(corpo)
        quando = f" · {m.created_at:%d/%m %H:%M}" if m.created_at else ""
        linhas.append(f"[{chave} · {quem}{quando}]\n{corpo}")
    arquivos = "\n".join(f"- {f.get('name') or '?'} ({f.get('file_id') or '?'})" for f in files[:20])
    user = (
        "## Mensagens desta conversa (as mais recentes e as que citam o assunto)\n"
        + ("\n\n".join(linhas) if linhas else "(nenhuma)")
        + "\n\n## Arquivos desta conversa\n"
        + (arquivos or "(nenhum)")
        + f"\n\n## O pedido do usuário agora\n{text.strip()}"
    )
    return user, mapa


def parse_planner(raw: str, mapa: dict[str, str]) -> Brief:
    """O JSON do planejador → ``Brief``. Ref que não existe no mapa é descartada."""
    corpo = (raw or "").strip()
    m = re.search(r"\{.*\}", corpo, re.S)
    if not m:
        return Brief(error="planejador não devolveu JSON")
    try:
        dados = json.loads(m.group(0))
    except json.JSONDecodeError as exc:
        return Brief(error=f"JSON inválido: {exc}")
    task = str(dados.get("task") or "").strip()
    refs = [mapa[str(r).strip()] for r in (dados.get("refs") or []) if str(r).strip() in mapa]
    unresolved = [str(u).strip() for u in (dados.get("unresolved") or []) if str(u).strip()]
    if not task and not unresolved:
        return Brief(error="tarefa vazia")
    return Brief(task=task, refs=list(dict.fromkeys(refs)), unresolved=unresolved)


async def write_brief(
    llm: LLM,
    *,
    text: str,
    window: list[ParentMessage],
    found: list[ParentMessage],
    files: list[dict[str, Any]],
    timeout_s: float,
    max_chars: int,
) -> Brief:
    """A camada 1. Nunca levanta: erro vira ``Brief.error`` (e o pedido fica no pai)."""
    user, mapa = planner_prompt(text, window, found, files, max_chars=max_chars)
    t0 = time.monotonic()
    try:
        raw = await asyncio.wait_for(llm(PLANNER_SYSTEM, user, 900, 0.2), timeout=timeout_s)
    except asyncio.TimeoutError:
        return Brief(error=f"planejador passou de {timeout_s:.0f}s", ms=(time.monotonic() - t0) * 1000)
    except Exception as exc:  # noqa: BLE001
        return Brief(error=f"planejador falhou: {exc}", ms=(time.monotonic() - t0) * 1000)
    brief = parse_planner(raw, mapa)
    brief.ms = (time.monotonic() - t0) * 1000
    return brief


# ── o que a filha recebe (camadas 1 + 2 + 3) ───────────────────────────


def child_message(
    *,
    text: str,
    brief: Brief,
    quotes: list[ParentMessage],
    missing: list[str],
    files: list[dict[str, Any]],
    ref_max_chars: int,
    workdir: str = "",
) -> str:
    """A 1ª mensagem da sessão filha. O pedido literal vai sempre."""
    partes = [
        "Você está numa sessão À PARTE: outra conversa do Neo recebeu este pedido e passou "
        "o trabalho para cá. Faça tudo aqui e, no fim, entregue com `step_deliver`.",
        f"## Pedido do usuário (literal)\n{text.strip()}",
        f"## Passos para executar o pedido\n{brief.task.strip()}",
        "Confira a entrega final contra o pedido literal, inclusive o que não estiver na ordem dos passos.",
    ]
    if workdir:
        partes.append(f"## Pasta desta tarefa\n`{workdir}`: crie com `mkdir -p` e trabalhe só nela. "
                      "O resto do /workspace é de outros trabalhos.")
    if missing:
        partes.append("## Restrições do pedido original (não podem cair)\n"
                      + "\n".join(f"- {m}" for m in missing))
    if quotes:
        blocos = []
        for q in quotes:
            corpo = (q.text or "").strip()
            if len(corpo) > ref_max_chars:
                corpo = corpo[:ref_max_chars] + " […]"
            quem = "usuário" if q.role == "user" else "Neo"
            quando = f" de {q.created_at:%d/%m %H:%M}" if q.created_at else ""
            blocos.append(f"--- mensagem{quando} ({quem}) ---\n{corpo}")
        partes.append("## Fontes que o pedido cita (texto íntegro da outra conversa)\n" + "\n\n".join(blocos))
    if files:
        partes.append("## Arquivos da outra conversa (pegue com `file_stage` se precisar)\n"
                      + "\n".join(f"- {f.get('name') or '?'} (file_id={f.get('file_id')})" for f in files[:20]))
    return "\n\n".join(partes)


def llm_for_role(db: Any, llm_router: Any, role: str = ROLE) -> LLM:
    """O slot do painel, resolvido a CADA chamada (como o juiz dos canais)."""
    from shared import Message, MessageRole

    async def call(system: str, user: str, max_tokens: int, temperature: float) -> str:
        from modules.model_config import get_model_config

        cfg = await get_model_config(db, role)
        provider = llm_router.get_provider(cfg["provider"])
        resp = await provider.complete(
            messages=[Message(role=MessageRole.SYSTEM, content=system),
                      Message(role=MessageRole.USER, content=user)],
            model=cfg.get("model"), temperature=temperature, max_tokens=max_tokens, disable_thinking=True,
        )
        return resp.get_content() or ""

    return call
