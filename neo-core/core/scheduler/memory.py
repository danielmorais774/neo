"""Memória de uma tarefa agendada (docs/agenda-conversa-por-tarefa-plan.md §3.2–§3.5, F2).

O defeito medido (D2): o prompt do Portwatch mandava "compare com a nota do
caderno e registre o novo snapshot", e o modelo escreveu ``[[wm_write …]]`` como
TEXTO, disse que tinha anotado e anunciou o mesmo líder como novidade quatro
vezes. Guardar o estado anterior e entregá-lo ao turno seguinte ficou com o
modelo. Aqui fica com o código:

- **quem liga** é a regra do §3.3 (``effective_memory``), não o modelo;
- o turno recebe um bloco **montado pelo código**: o estado salvo e os K últimos
  resultados (de ``agent_job``, não da conversa), com tamanho fixo;
- o turno termina com ``[[STATE]] … [[/STATE]]`` (foto COMPLETA) e, se nada mudou,
  começa com ``[[NO_CHANGE]]``. O runner tira os marcadores do texto entregue
  (``extract_state``) e grava o estado; sem o bloco, o estado anterior fica.

As colunas (``memory``, ``memory_state*``) são lidas por SQL direto
(``MemoryStore``): sem a migration ``vd5e6f7a8b9c``, a memória só fica desligada.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from core.session.fake_tool_text import strip_fake_tool_text

logger = logging.getLogger(__name__)

STATE_OPEN = "[[STATE]]"
STATE_CLOSE = "[[/STATE]]"
NO_CHANGE = "[[NO_CHANGE]]"

_STATE_RE = re.compile(r"\[\[\s*STATE\s*\]\](.*?)\[\[\s*/\s*STATE\s*\]\]", re.IGNORECASE | re.DOTALL)
_NO_CHANGE_RE = re.compile(r"\[\[\s*NO_CHANGE\s*\]\]", re.IGNORECASE)
#: Tool escrita como texto (D2): `[[wm_write …]]` de uma linha, em bloco, aberto e nunca
#: fechado. As formas moram em `core.session.fake_tool_text`, que também limpa o chat.
#: Um `[[STATE]]` aberto e nunca fechado (resposta cortada): tudo depois dele é estado.
_STATE_OPEN_RE = re.compile(r"\[\[\s*STATE\s*\]\]", re.IGNORECASE)


@dataclass(frozen=True)
class Extracted:
    #: O texto que vai ao Daniel (sem marcadores).
    text: str
    #: O estado novo, ou ``None`` se o turno não mandou.
    state: str | None
    #: O turno começou com ``[[NO_CHANGE]]``.
    no_change: bool
    #: Quantas "tools" escritas como texto foram apagadas (D2: sintoma, não correção).
    fake_tools: int


def extract_state(final: str, *, state_max_chars: int = 4000) -> Extracted:
    """Separa o que o turno escreveu para o Daniel do que escreveu para a próxima execução."""
    raw = final or ""
    no_change = bool(_NO_CHANGE_RE.match(raw.lstrip()))
    blocos = _STATE_RE.findall(raw)
    state: str | None = blocos[-1].strip() if blocos else None
    text = _STATE_RE.sub("", raw)
    if state is None:
        aberto = _STATE_OPEN_RE.search(text)
        if aberto:
            state = text[aberto.end():].strip() or None
            text = text[: aberto.start()]
    limpo, fake = strip_fake_tool_text(text, keep_if_empty=False)
    text = _NO_CHANGE_RE.sub("", limpo or "").strip()
    if state is not None:
        state = state[:state_max_chars].strip() or None
    if not text and no_change:
        text = "Sem mudanças."
    return Extracted(text=text, state=state, no_change=no_change, fake_tools=fake)


#: Data-hora ISO ("2026-11-25T19:08:07.442Z"): é o "atualizado em" da fonte, não o que foi
#: observado. No E2E de 25/11 (tarefa fa32a806, #4) o estado mudou só no `last_updated` do
#: tracker e, sem isto, contaria como mudança.
_ISO_DATETIME_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?"
)


def normalize_state(state: str | None) -> str:
    """Igualdade de estado sem ligar para espaço, caixa, acento, pontuação e data-hora ISO (§3.5)."""
    s = _ISO_DATETIME_RE.sub(" ", state or "")
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = re.sub(r"[^\w%]+", " ", s)
    return " ".join(s.split())


def effective_memory(task: Any, choice: bool) -> tuple[bool, str]:
    """Quem liga a memória é o código, a partir do que está gravado (§3.3).

    - ``once`` ou ação sem turno (``tool``, ``notify``, ``job``): desligada;
    - ``only_if_changed``: ligada (comparar com a execução anterior É a definição);
    - senão, a escolha dele (``memory``).
    """
    if getattr(task, "action_kind", "") != "prompt":
        return False, "é ação sem turno"
    if getattr(task, "schedule_kind", "") == "once":
        return False, "roda uma vez só"
    if getattr(task, "only_if_changed", False):
        return True, "é \"só se mudar\""
    return (True, "você ligou") if choice else (False, "você não ligou")


@dataclass(frozen=True)
class TaskMemory:
    choice: bool
    state: str
    state_at: datetime | None
    state_job_id: UUID | None


@dataclass(frozen=True)
class PastRun:
    seq: int | None
    at: datetime | None
    status: str
    silenced: str | None
    text: str


def _ddmm_hhmm(at: datetime | None, tz: Any) -> str:
    if at is None:
        return "?"
    at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    if tz is not None:
        at = at.astimezone(tz)
    return at.strftime("%d/%m %H:%M")


def build_memory_block(
    *,
    task_name: str,
    run_seq: int | None,
    memory: TaskMemory | None,
    recent: list[PastRun],
    tz: Any = None,
    chat: bool = False,
) -> str:
    """O bloco que o turno com memória recebe (§4.4). É prompt: português, tamanho fixo.

    ``chat=True``: o Daniel está falando na conversa da tarefa (não é execução). O bloco
    é o mesmo, e o fim muda: o estado só é escrito se o turno leu a fonte de novo
    (docs/leitura-de-pagina-render-plan.md G5).
    """
    linhas = ["## Memória desta tarefa (montada pelo código — não use o caderno para isto)"]
    anterior = recent[0].at if recent else None
    if chat:
        cab = (f"Esta é a conversa da tarefa agendada \"{task_name}\": o Daniel está falando com "
               "você agora, não é uma execução.")
    else:
        cab = f"Execução #{run_seq} de \"{task_name}\"." if run_seq else f"Execução de \"{task_name}\"."
    if anterior is not None:
        cab += f" Anterior: {_ddmm_hhmm(anterior, tz)}."
    linhas.append(cab)
    if memory is not None and memory.state.strip():
        linhas.append(f"Estado salvo em {_ddmm_hhmm(memory.state_at, tz)}:")
        linhas.append(memory.state.strip())
    else:
        linhas.append("Não há estado anterior: descreva o estado atual completo e entregue o resumo.")
    if recent:
        linhas.append("Últimos resultados:")
        for r in recent:
            rotulo = f"calado: {r.silenced}" if r.silenced else ("avisado" if r.status == "completed" else r.status)
            seq = f"#{r.seq} " if r.seq else ""
            linhas.append(f"- {seq}{_ddmm_hhmm(r.at, tz)} ({rotulo}): {r.text}")
    if chat:
        linhas.append(
            f"Se nesta resposta você ler a fonte de novo, escreva no fim o estado COMPLETO atual entre "
            f"{STATE_OPEN} e {STATE_CLOSE}, no mesmo formato do estado salvo (some da mensagem ao "
            "Daniel e vira o estado salvo: a próxima execução compara com ele). Só os valores que você "
            "leu agora. Compare com o estado salvo acima, não com o que você lembra. Se só conversou, "
            f"sem ler a fonte, não escreva {STATE_OPEN}."
        )
        return "\n".join(linhas)
    linhas.append(
        f"Ao terminar: escreva o estado COMPLETO atual entre {STATE_OPEN} e {STATE_CLOSE} "
        "(some da mensagem ao Daniel; é a foto inteira, não só o que mudou). Só os valores que "
        "você leu agora, sempre no mesmo formato: nada de 'anterior', 'mudou de' ou horário de "
        "atualização da fonte. Compare com o estado salvo acima, não com o que você lembra. "
        f"Se nada mudou de relevante, comece a resposta com {NO_CHANGE} e não escreva que mudou."
    )
    return "\n".join(linhas)


class MemoryStore:
    """As colunas de memória da tarefa e os resultados anteriores, por SQL direto."""

    def __init__(self, db: Any) -> None:
        self.db = db

    async def load(self, task_id: UUID) -> TaskMemory | None:
        """A memória gravada; ``None`` se não deu para ler (ex.: migration pendente)."""
        from sqlalchemy import text

        try:
            async with self.db.get_session() as session:
                row = (await session.execute(
                    text("SELECT memory, memory_state, memory_state_at, memory_state_job_id "
                         "FROM scheduled_task WHERE id = :id"),
                    {"id": task_id},
                )).first()
        except Exception as exc:  # noqa: BLE001 — sem colunas, sem memória; a tarefa roda
            logger.warning("[agenda] memória da tarefa %s ilegível (migration vd5e6f7a8b9c?): %s", task_id, exc)
            return None
        if row is None:
            return None
        return TaskMemory(choice=bool(row[0]), state=str(row[1] or ""), state_at=row[2], state_job_id=row[3])

    async def recent_results(self, task_id: UUID, *, exclude_job: UUID | None, k: int, max_chars: int) -> list[PastRun]:
        """Os K últimos disparos terminados (o mais recente primeiro), de ``agent_job``."""
        from sqlalchemy import text

        params: dict[str, Any] = {"tid": str(task_id), "k": k}
        extra = ""
        if exclude_job is not None:
            extra = "AND id <> :job "
            params["job"] = exclude_job
        try:
            async with self.db.get_session() as session:
                rows = (await session.execute(
                    text(
                        "SELECT status, notify_policy, finished_at, result_summary, extra_metadata FROM agent_job "
                        "WHERE extra_metadata->>'scheduled_task_id' = :tid "
                        "AND status IN ('completed', 'failed', 'timeout', 'cancelled') "
                        f"{extra}ORDER BY finished_at DESC NULLS LAST LIMIT :k"
                    ),
                    params,
                )).all()
        except Exception as exc:  # noqa: BLE001
            logger.warning("[agenda] resultados anteriores da tarefa %s ilegíveis: %s", task_id, exc)
            return []
        out = []
        for status, policy, finished_at, summary, meta in rows:
            meta = meta if isinstance(meta, dict) else (json.loads(meta) if meta else {})
            texto = str(meta.get("texto_literal") or summary or "").strip()
            silenced = meta.get("silenced") or (
                "sem mudança" if policy == "silent" and str(summary or "").startswith("(sem mudança") else None
            )
            seq = meta.get("run_seq")
            out.append(PastRun(
                seq=int(seq) if isinstance(seq, (int, float, str)) and str(seq).isdigit() else None,
                at=finished_at, status=str(status or ""), silenced=str(silenced) if silenced else None,
                text=" ".join(texto.split())[:max_chars],
            ))
        return out

    async def save_state(self, task_id: UUID, state: str, job_id: UUID | None) -> None:
        from sqlalchemy import text

        try:
            async with self.db.get_session() as session:
                await session.execute(
                    text("UPDATE scheduled_task SET memory_state = :s, memory_state_at = :at, "
                         "memory_state_job_id = :j WHERE id = :id"),
                    {"s": state, "at": datetime.utcnow(), "j": job_id, "id": task_id},
                )
                await session.commit()
        except Exception as exc:  # noqa: BLE001
            logger.warning("[agenda] estado da tarefa %s não gravado: %s", task_id, exc)

    async def mark_reply(
        self, session_id: UUID, since: datetime, *, text_: str | None, meta: dict[str, Any],
        message_id: Any = None,
    ) -> bool:
        """Acerta a resposta que o turno gravou na conversa da tarefa.

        O turno grava a resposta CRUA (com ``[[STATE]]``). Aqui ela vira o texto
        limpo e ganha as marcas (``silenced``, ``state_saved``). Sem isto o bloco do
        estado apareceria na conversa da tarefa e o dispatcher, que compara o
        ``texto_literal`` com o que está gravado, gravaria a resposta de novo.

        ``message_id``: a mensagem exata, quando quem chama já a achou. A
        continuação de um job roda na conversa do pedido, onde a entrega do job
        também grava: lá "a última resposta" pode não ser a do turno.
        """
        from sqlalchemy import text

        try:
            async with self.db.get_session() as session:
                alvo = message_id if message_id is not None else (await session.execute(
                    text("SELECT id FROM conversation_message WHERE session_id = :s AND role = 'assistant' "
                         "AND created_at >= :since ORDER BY created_at DESC LIMIT 1"),
                    {"s": session_id, "since": since},
                )).scalar()
                if alvo is None:
                    return False
                # Metadado `null` do JSON (não o NULL do SQL) passava pelo COALESCE e o `||`
                # virava LISTA: `[null, {"state_saved": false}]` derrubou o #agenda (26/11).
                sets = ["msg_metadata = (CASE WHEN jsonb_typeof(msg_metadata) = 'object' THEN msg_metadata ELSE '{}'::jsonb END) || CAST(:m AS jsonb)"]
                params: dict[str, Any] = {"id": alvo, "m": json.dumps(meta, ensure_ascii=False)}
                if text_ is not None:
                    sets.append("content = :c")
                    params["c"] = text_
                await session.execute(
                    text(f"UPDATE conversation_message SET {', '.join(sets)} WHERE id = :id"), params,
                )
                await session.commit()
                return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("[agenda] resposta do turno na sessão %s não acertada: %s", session_id, exc)
            return False
