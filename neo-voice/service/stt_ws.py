"""
stt_ws.py -- cliente de um engine de STT que fala WebSocket (Parakeet no celular).

Os engines do PC gamer e do LXC recebem HTTP (POST /transcribe). O do celular
(Termux) so fala WebSocket:

  -> frame binario: PCM int16 mono (?sample_rate=N na URL)
  -> texto: {"event": "end"}
  <- {"type": "ready"} ao conectar; "partial"; "final" (reason end|max_len); "error"

Este modulo traduz isso para o mesmo dict que o engine HTTP devolve, entao a
cascata de STT trata todos os engines do mesmo jeito.
"""
from __future__ import annotations

import json
import asyncio

from websockets.asyncio.client import connect


async def transcribe_ws(url: str, pcm_int16: bytes, sr: int, *, token: str | None = None,
                        connect_timeout: float = 1.5, read_timeout: float = 20.0) -> dict:
    """Transcreve uma fala inteira. Levanta se o engine estiver inacessivel, recusar
    ou nao fechar o texto em `read_timeout` segundos."""
    headers = {"Authorization": f"Bearer {token}"} if token else None
    # proxy=None: engine de rede local nunca passa por proxy do ambiente.
    async with connect(f"{url.rstrip('/')}/?sample_rate={sr}", additional_headers=headers,
                       open_timeout=connect_timeout, close_timeout=1, proxy=None,
                       max_size=1024 * 1024) as ws:

        async def exchange() -> dict:
            await ws.send(pcm_int16)
            await ws.send(json.dumps({"event": "end"}))
            texts, infer_ms = [], 0
            while True:
                msg = json.loads(await ws.recv())
                kind = msg.get("type")
                if kind == "error":
                    raise RuntimeError(f"engine WS recusou: {msg.get('message')}")
                if kind != "final":
                    continue  # ready e parciais do engine nao interessam aqui
                # fala maior que o MAX_UTT_SEC do engine: ele fecha sozinho
                # ("max_len") e o "end" ainda gera um final proprio -> junta todos.
                if (msg.get("text") or "").strip():
                    texts.append(msg["text"].strip())
                infer_ms += msg.get("infer_ms") or 0
                if msg.get("reason") == "end":
                    return {"text": " ".join(texts), "infer_ms": infer_ms,
                            "audio_seconds": round(len(pcm_int16) / 2 / sr, 2),
                            "on_gpu": False}

        return await asyncio.wait_for(exchange(), read_timeout)
