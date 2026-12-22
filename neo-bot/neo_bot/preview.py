"""Prévia local de voz sem sessão do Core ou execução de tarefas."""

import asyncio
import json
import logging
import os
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from uuid import uuid4

import anyio
import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import Field, StringConstraints, ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import Send

from .app import SYSTEM, Settings, classify
from .preview_trace import LOG_PATH, PreviewTrace, TraceBatch, TraceLink
from .protocol import Evidence, Record, Source, Turn

PORT = 19196
ORIGIN = f"http://127.0.0.1:{PORT}"
PAGE = Path(__file__).with_name("preview.html")
INPUT_CHARS = 12000
PREVIEW_SYSTEM = SYSTEM + (
    "\nNesta prévia, responda diretamente com route=reply a perguntas de conhecimento geral e a pedidos "
    "de texto que cabem na conversa, como explicações históricas, resumos, histórias, traduções e rascunhos. "
    "Uma explicação de conhecimento geral cabe em reply mesmo quando o histórico está vazio. "
    "A quantidade de palavras pedida indica o tamanho da resposta. "
    "Encaminhe pedidos que exigem fontes externas, ferramentas ou ações fora da conversa. "
    "Quando o usuário pedir uma resposta longa, respeite o tamanho solicitado. "
    "Se a fala atual for uma frase interrompida sem pedido identificável, use route=clarify "
    "e convide a pessoa a completar a frase. Só repita a resposta anterior quando a pessoa pedir.\n"
    "Na primeira linha da saída, escreva o JSON compacto da decisão, começando por { e terminando por }. "
    "Use playback com valor keep e target com valor null em todos os cabeçalhos. "
    "Use JSON puro, sem Markdown ou cercas de código. Na linha seguinte escreva somente a resposta "
    "para reply ou clarify, ou um ponto para silent ou delegate. "
    'Exemplo para uma frase incompleta:\n{"playback":"keep","route":"clarify","work":"none","target":null}\n'
    "Pode completar a frase?\n"
    'Exemplo para “Explique a história da imprensa em 200 palavras”: escolha '
    '{"playback":"keep","route":"reply","work":"none","target":null} e escreva a explicação na linha seguinte.'
)
GENERATION_OPTIONS = {
    "system_prompt": PREVIEW_SYSTEM, "prompt_bytes": 36000, "max_tokens": 3072, "output_bytes": 20000, "timeout": 40,
}
InputText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=INPUT_CHARS)]
logger = logging.getLogger(__name__)


class PreviewEvidence(Evidence):
    text: InputText


class PreviewTurn(Record):
    text: InputText
    history: list[PreviewEvidence] = Field(default_factory=list, max_length=6)
    trace: TraceLink | None = None


class PreviewContext(Turn):
    text: InputText


class PreviewStream(StreamingResponse):
    async def stream_response(self, send: Send) -> None:
        try:
            await super().stream_response(send)
        finally:
            with anyio.CancelScope(shield=True):
                await self.body_iterator.aclose()


def create_preview(trace_path: Path | None = None):
    settings = Settings.from_env()
    calls = deque()
    busy = False
    preview_user = uuid4()
    journal = PreviewTrace(trace_path)

    def capacity_available(clock):
        while calls and calls[0] <= clock - 86400:
            calls.popleft()
        return (
            not busy and len(calls) < settings.calls_day
            and sum(t > clock - 3600 for t in calls) < settings.calls_hour
        )

    @asynccontextmanager
    async def lifespan(app):
        try:
            async with httpx.AsyncClient(
                base_url="https://openrouter.ai",
                headers={"Authorization": f"Bearer {settings.provider_key}"},
                timeout=15,
            ) as client:
                app.state.provider = client
                yield
        finally:
            journal.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])

    @app.get("/")
    async def index():
        return FileResponse(PAGE, headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})

    @app.get("/diagnostico")
    async def diagnostics():
        return FileResponse(PAGE.with_name("diagnostics.html"),
                            headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})

    @app.get("/diagnostics/client.js")
    async def trace_script():
        return FileResponse(PAGE.with_name("preview_trace.js"), headers={"Cache-Control": "no-store"})

    @app.get("/diagnostics/events")
    async def read_trace():
        return JSONResponse(
            {"events": list(journal.rows), "log_path": str(journal.path) if journal.path else None},
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/diagnostics/events", status_code=204)
    async def collect_browser_trace(request: Request):
        if request.headers.get("origin") != ORIGIN:
            raise HTTPException(403, "Abra a prévia pelo endereço local.")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 64_000:
                raise HTTPException(413, "Lote de diagnóstico grande demais.")
            body.extend(chunk)
        try:
            batch = TraceBatch.model_validate_json(body)
        except ValidationError:
            raise HTTPException(422, "Lote de diagnóstico inválido.") from None
        journal.browser(batch)

    @app.get("/diagnostics/voice")
    async def voice_status():
        try:
            async with httpx.AsyncClient(timeout=2.5, trust_env=False) as client:
                response = await client.get("http://127.0.0.1:5002/health")
                response.raise_for_status()
                data = response.json()
            engine = data.get("engine") or {}
            phone = data.get("stt_phone") or {}
            return {
                "status": "online", "next_route": (data.get("stt_route") or {}).get("next"),
                "primary_model": engine.get("model"), "primary_status": engine.get("status"),
                "phone_model": phone.get("model"), "phone_status": phone.get("status"),
            }
        except (httpx.HTTPError, ValueError, AttributeError):
            return {"status": "indisponível"}

    @app.post("/turn")
    @app.post("/turn/stream")
    async def preview_turn(body: PreviewTurn, request: Request):
        nonlocal busy
        if request.headers.get("origin") != ORIGIN:
            raise HTTPException(403, "Abra a prévia pelo endereço local.")
        link = body.trace or TraceLink(session_id=preview_user, turn_id=uuid4())
        started = time.monotonic()
        journal.server("servidor.recebeu", link, input_chars=len(body.text), history=len(body.history),
                       model=settings.model, provider=settings.provider)
        if not settings.provider_key:
            journal.server("servidor.recusa", link, status="provider_unconfigured")
            raise HTTPException(503, "A prévia está sem credencial para o modelo.")
        if any(item.author not in ("user", "assistant") for item in body.history):
            raise HTTPException(422, "O histórico da prévia aceita somente mensagens desta conversa.")

        clock = time.monotonic()
        if not capacity_available(clock):
            journal.server("servidor.recusa", link, status="capacity")
            raise HTTPException(429, "A prévia está ocupada ou atingiu o limite de chamadas.")
        now = int(time.time())
        turn = PreviewContext(
            audience="neo-bot/shadow-v1",
            issued_at=now,
            expires_at=now + 30,
            user_id=preview_user,
            device_id="local-voice-preview",
            turn_id=link.turn_id,
            trace_id=link.turn_id,
            conversation_id=uuid4(),
            text=body.text,
            window=Source(status="ok" if body.history else "empty", items=body.history),
            keywords=Source(status="unavailable"),
            pks=Source(status="unavailable"),
        )

        def log_model(event, **details):
            journal.server(event, link, **details)

        async def generate(on_sentence=None):
            try:
                log_model("modelo.enviado")
                result = await classify(app.state.provider, settings, turn, include_reply=True,
                                        on_sentence=on_sentence, on_trace=log_model, **GENERATION_OPTIONS)
            except asyncio.CancelledError:
                log_model("modelo.cancelado", elapsed_ms=round((time.monotonic() - started) * 1000))
                raise
            reply = result.get("reply") or ""
            previous = next((message.text for message in reversed(body.history) if message.author == "assistant"), None)
            log_model("modelo.fim", status=result["status"], elapsed_ms=round((time.monotonic() - started) * 1000),
                      reply_chars=len(reply), repeated_reply=bool(reply and reply == previous))
            return result

        if request.url.path == "/turn":
            calls.append(clock)
            busy = True
            try:
                return await generate()
            finally:
                busy = False

        async def events():
            queue = asyncio.Queue()
            sentence_count = 0

            async def sentence(text):
                nonlocal sentence_count
                sentence_count += 1
                if sentence_count == 1:
                    log_model("modelo.primeira_frase", elapsed_ms=round((time.monotonic() - started) * 1000),
                              chars=len(text))
                await queue.put({"type": "sentence", "text": text})

            async def run():
                nonlocal busy
                clock = time.monotonic()
                if not capacity_available(clock):
                    log_model("servidor.recusa", status="capacity")
                    await queue.put({"type": "done", "status": "capacity"})
                    return
                calls.append(clock)
                busy = True
                try:
                    result = await generate(sentence)
                    await queue.put({"type": "done", **result})
                except Exception:
                    logger.exception("Erro durante a geração da prévia.")
                    log_model("modelo.fim", status="provider_error", elapsed_ms=round((time.monotonic() - started) * 1000))
                    await queue.put({"type": "done", "status": "provider_error"})
                finally:
                    busy = False

            task = asyncio.create_task(run())
            try:
                while True:
                    event = await queue.get()
                    yield json.dumps(event, ensure_ascii=False) + "\n"
                    if event["type"] == "done":
                        break
            finally:
                task.cancel()
                with anyio.CancelScope(shield=True):
                    await asyncio.gather(task, return_exceptions=True)

        return PreviewStream(events(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    return app


if __name__ == "__main__":
    import uvicorn

    if not os.environ.get("OPENROUTER_API_KEY"):
        raise SystemExit("Configure OPENROUTER_API_KEY para iniciar a prévia.")
    uvicorn.run(create_preview(LOG_PATH), host="127.0.0.1", port=PORT, access_log=False)
