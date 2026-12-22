"""`step_deliver`: a tool que fecha a etapa da filha (§4.5, precursor do `envelope_out`).

Só existe no turno da filha (modo `bot_step`). Grava o envelope; quem fecha a
etapa é o runner, quando nada mais está aberto na filha.
"""

from __future__ import annotations

import logging
import time
from typing import Any
from uuid import UUID

from shared.types import ToolCall, ToolParameter, ToolResult, ToolSchema

from core.bots.self import DELIVER_TOOL
from core.bots.self import envelope, store

logger = logging.getLogger(__name__)

STEP_DELIVER = ToolSchema(
    name=DELIVER_TOOL,
    description=(
        "Entrega o resultado desta tarefa à parte para a conversa que pediu. Chame UMA vez, no "
        "fim, quando o trabalho estiver pronto e conferido (arquivo salvo com file_save). O "
        "usuário vê `conclusion` no balão e ouve no modo de voz; `text` vai íntegro num cartão "
        "logo abaixo. Se não deu para fazer, chame com status='failed' e o motivo."
    ),
    module="bots",
    execution="server-side",
    timeout=20,
    parameters={
        "conclusion": ToolParameter(
            type="string",
            description="Uma ou duas frases: o que foi feito e o resultado. Sem id, caminho ou URL.",
            required=True,
        ),
        "text": ToolParameter(
            type="string",
            description="A resposta formatada (markdown) que o usuário vai ler. Não cole o arquivo inteiro.",
            required=False,
        ),
        "files": ToolParameter(
            type="array",
            description="Os arquivos entregues: [{file_id, name}] com o file_id que o file_save devolveu.",
            required=False,
            items={"type": "object", "properties": {"file_id": {"type": "string"}, "name": {"type": "string"}}},
        ),
        "status": ToolParameter(
            type="string",
            description="done (padrão), partial (parte ficou de fora) ou failed (não deu).",
            required=False,
            enum=list(envelope.STATUSES),
        ),
    },
)

BOT_STEP_TOOLS = (STEP_DELIVER,)
BOT_STEP_TOOL_NAMES = frozenset(t.name for t in BOT_STEP_TOOLS)


class BotStepToolExecutor:
    """O executor das tools da etapa, com a etapa e o usuário do turno."""

    def __init__(self, db: Any, *, step_id: str, user_id: UUID | None, child_session_id: UUID,
                 job_id: str | None, conclusion_max: int, text_max: int) -> None:
        self._db = db
        self._step_id = step_id
        self._user_id = user_id
        self._child = child_session_id
        self._job_id = UUID(job_id) if job_id else None
        self._conclusion_max = conclusion_max
        self._text_max = text_max

    async def execute_tool_call(self, tool_call: ToolCall) -> ToolResult:
        inicio = time.monotonic()
        try:
            resultado = await self._deliver(tool_call.arguments or {})
            erro = None
        except Exception as exc:  # noqa: BLE001
            logger.exception("[delegation] step_deliver falhou")
            resultado, erro = None, str(exc)
        return ToolResult(tool_call_id=tool_call.id, name=tool_call.name, result=resultado, error=erro,
                          execution_time=round(time.monotonic() - inicio, 3))

    async def _deliver(self, args: dict[str, Any]) -> dict[str, Any]:
        answer, erros = envelope.validate(args, conclusion_max=self._conclusion_max, text_max=self._text_max)
        if answer is None:
            return {"ok": False, "error": "; ".join(erros)}
        abertos = await store.open_child_jobs(self._db, self._child, exclude=self._job_id)
        if abertos:
            nomes = ", ".join(j["title"] or j["kind"] for j in abertos[:3])
            return {"ok": False, "error": f"há tarefa em segundo plano aberta ({nomes}): espere o resultado "
                                          "chegar antes de entregar"}
        if answer.files:
            donos = await store.owned_files(self._db, self._user_id, [f["file_id"] for f in answer.files])
            faltam = [f["file_id"] for f in answer.files if f["file_id"] not in donos]
            if faltam:
                return {"ok": False, "error": f"file_id desconhecido: {', '.join(faltam)} (use o que o "
                                              "file_save devolveu)"}
            files = [{"file_id": f["file_id"], "name": f["name"] or str(donos[f["file_id"]]["name"] or "")}
                     for f in answer.files]
            answer = envelope.Answer(conclusion=answer.conclusion, text=answer.text, files=files,
                                     status=answer.status)
        if not await store.record_answer(self._db, self._step_id, answer.as_dict()):
            return {"ok": False, "error": "esta tarefa já foi encerrada"}
        return {"ok": True, "message": "Entrega registrada. Termine o turno com uma frase curta; "
                                       "não repita o texto."}
