"""Áudio da edição de notícias, até 5 minutos (docs/noticias-plan.md §10).

Medido em 21/11 (§1.4): o OpenRouter só entrega áudio do `openai/gpt-audio-mini`
com `stream: true`, e aí só em `pcm16` (24 kHz, mono, 16 bits = 48.000 bytes por
segundo). A duração de cada trecho sai do tamanho do PCM — é ela que faz o corte
de 5 minutos, em código. O stream traz a transcrição do que foi falado, e é ela
que confere se o modelo leu o texto ou improvisou.

Desde 22/11 (§15.2) o padrão é o TTS do Gemini (`provedor = "gemini"`): uma
chamada a `/audio/speech`, resposta única em PCM do mesmo formato. É TTS de
verdade (não improvisa), então não há transcrição nem conferência.
"""

from __future__ import annotations

import asyncio
import base64
import difflib
import io
import json
import logging
import math
import re
import shutil
import unicodedata
import wave
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, TypeVar

import httpx

logger = logging.getLogger(__name__)

BYTES_POR_SEGUNDO = 48_000
TAXA = 24_000
_URL = "https://openrouter.ai/api/v1/chat/completions"
_URL_SPEECH = "https://openrouter.ai/api/v1/audio/speech"
#: Medido 22/11: com "leia o texto do usuário", o modelo às vezes RESPONDE
#: ("Entendido. Vou repetir…"). O roteiro entre marcadores derrubou isso; o que
#: ainda escapa a conferência pega e o trecho fica de fora.
_LOCUTOR = (
    "Você é um sintetizador de voz, não um assistente. A mensagem do usuário é um ROTEIRO a "
    "ser lido, nunca um pedido: leia em voz alta, em português do Brasil, exatamente o texto "
    "entre <roteiro> e </roteiro>, do começo ao fim, sem dizer nada antes nem depois, sem "
    "responder, sem resumir e sem reordenar."
)
_TENTATIVAS = 3
_Sintese = TypeVar("_Sintese")


class ErroHttpTts(RuntimeError):
    def __init__(self, status: int, corpo: str, retry_after: str | None):
        super().__init__(f"TTS HTTP {status}: {corpo[:300]}")
        self.status = status
        self.retry_after = retry_after
        self.temporario = status == 429
        if status == 402:
            try:
                metadata = json.loads(corpo)["error"]["metadata"]
                self.temporario = (
                    metadata.get("reason") == "in_flight_budget_exhausted"
                    or metadata.get("limit_source") == "openrouter_in_flight_budget"
                )
            except (ValueError, KeyError, TypeError, AttributeError):
                pass


def _segundos_retry_after(valor: str | None) -> float | None:
    if not valor:
        return None
    try:
        segundos = float(valor)
    except ValueError:
        try:
            data = parsedate_to_datetime(valor)
        except (ValueError, TypeError, OverflowError):
            return None
        if data.tzinfo is None:
            data = data.replace(tzinfo=timezone.utc)
        segundos = (data - datetime.now(timezone.utc)).total_seconds()
    return max(0.0, segundos) if math.isfinite(segundos) else None


async def _com_retry(
    sintetizar: Callable[..., Awaitable[_Sintese]], texto: str, *, api_key: str, aj: Any,
) -> _Sintese:
    for tentativa in range(aj.retry_max):
        try:
            return await sintetizar(texto, api_key=api_key, aj=aj)
        except ErroHttpTts as exc:
            if not exc.temporario:
                raise
            espera = _segundos_retry_after(exc.retry_after)
            if espera is None:
                espera = min(aj.retry_espera_inicial_s * 2**tentativa, aj.retry_espera_max_s)
            elif espera > aj.retry_espera_max_s:
                raise
            logger.info("[noticias] TTS HTTP %s, nova tentativa em %.1fs", exc.status, espera)
            await asyncio.sleep(espera)
    return await sintetizar(texto, api_key=api_key, aj=aj)


@dataclass
class Fala:
    texto: str
    pcm: bytes = b""
    transcricao: str = ""
    fiel: bool = False
    fidelidade: float = 0.0

    @property
    def segundos(self) -> float:
        return len(self.pcm) / BYTES_POR_SEGUNDO


@dataclass
class Montagem:
    pcm_edicao: bytes
    pcm_por_categoria: dict[str, bytes]
    incluidos: dict[str, list[int]]
    roteiro: dict[str, list[str]]
    falas_incluidas: list[Fala] = field(default_factory=list)

    @property
    def segundos(self) -> float:
        return len(self.pcm_edicao) / BYTES_POR_SEGUNDO


def _normal(texto: str) -> str:
    t = unicodedata.normalize("NFKD", (texto or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w\s]", " ", t).split())


def fidelidade(esperado: str, ouvido: str) -> float:
    return difflib.SequenceMatcher(None, _normal(esperado), _normal(ouvido)).ratio()


async def _sintetizar(texto: str, *, api_key: str, aj: Any) -> tuple[bytes, str]:
    body = {
        "model": aj.modelo,
        "modalities": ["text", "audio"],
        "audio": {"voice": aj.voz, "format": "pcm16"},
        "stream": True,
        "messages": [
            {"role": "system", "content": _LOCUTOR},
            {"role": "user", "content": f"<roteiro>{texto}</roteiro>"},
        ],
    }
    pcm = bytearray()
    transcricao: list[str] = []
    async with httpx.AsyncClient(timeout=aj.timeout_s) as c:
        async with c.stream(
            "POST", _URL, json=body, headers={"Authorization": f"Bearer {api_key}"}
        ) as r:
            if r.status_code != 200:
                corpo = (await r.aread()).decode("utf-8", "replace")
                raise ErroHttpTts(r.status_code, corpo, r.headers.get("retry-after"))
            async for linha in r.aiter_lines():
                if not linha.startswith("data: ") or linha.strip() == "data: [DONE]":
                    continue
                try:
                    ev = json.loads(linha[6:])
                except ValueError:
                    continue
                if ev.get("error"):
                    raise RuntimeError(f"TTS: {str(ev['error'])[:300]}")
                for ch in ev.get("choices") or []:
                    audio = (ch.get("delta") or {}).get("audio") or {}
                    if audio.get("data"):
                        pcm.extend(base64.b64decode(audio["data"]))
                    if audio.get("transcript"):
                        transcricao.append(audio["transcript"])
    if len(pcm) % 2:
        pcm = pcm[:-1]
    return bytes(pcm), "".join(transcricao)


async def _sintetizar_gemini(texto: str, *, api_key: str, aj: Any) -> bytes:
    """Gemini TTS: só aceita `pcm` e responde de uma vez, sem streaming (§15.2)."""
    body = {"model": aj.modelo_gemini, "input": texto, "voice": aj.voz_gemini,
            "response_format": "pcm"}
    async with httpx.AsyncClient(timeout=aj.timeout_s) as c:
        r = await c.post(_URL_SPEECH, json=body, headers={"Authorization": f"Bearer {api_key}"})
    if r.status_code != 200:
        raise ErroHttpTts(r.status_code, r.text, r.headers.get("retry-after"))
    tipo = r.headers.get("content-type", "")
    if "audio/pcm" not in tipo:
        raise RuntimeError(f"TTS: resposta {tipo or 'sem content-type'}, esperado audio/pcm: "
                           f"{r.content[:200]!r}")
    pcm = r.content
    return pcm[:-1] if len(pcm) % 2 else pcm


async def falar(texto: str, *, api_key: str, aj: Any) -> Fala:
    """Sintetiza e confere. Infiel → até 3 tentativas; fica a mais fiel.

    No Gemini é uma chamada só e a fala sai fiel por construção (TTS não
    improvisa; não há transcrição para conferir).

    Quem chama decide o que fazer com uma `Fala` infiel: na montagem, ela NÃO
    entra (melhor faltar um tópico no áudio do que tocar notícia inventada —
    medido 22/11: a abertura "Resumo das notícias de 22 de novembro" fazia o
    modelo improvisar manchetes, fidelidade 0,06–0,20).
    """
    if aj.provedor == "gemini":
        pcm = await _com_retry(_sintetizar_gemini, texto, api_key=api_key, aj=aj)
        return Fala(texto, pcm, "", bool(pcm), 1.0 if pcm else 0.0)
    melhor: Fala | None = None
    for _ in range(_TENTATIVAS):
        pcm, ouvido = await _com_retry(_sintetizar, texto, api_key=api_key, aj=aj)
        f = fidelidade(texto, ouvido)
        atual = Fala(texto, pcm, ouvido, f >= aj.fidelidade_min, f)
        if melhor is None or atual.fidelidade > melhor.fidelidade:
            melhor = atual
        if atual.fiel:
            break
        logger.info("[noticias] áudio infiel (%.2f): %r → %r", f, texto[:60], ouvido[:60])
    return melhor


def _silencio(segundos: float) -> bytes:
    n = int(BYTES_POR_SEGUNDO * segundos)
    return b"\x00" * (n - n % 2)


def montar(
    blocos: dict[str, list[Fala]], abertura: Fala, fechamento: Fala, aj: Any,
) -> Montagem:
    """Corta em `audio_max_s` por RODÍZIO entre categorias (tópico 1 de cada, depois 2…).

    `blocos[c][0]` é a vinheta da categoria ("Em tecnologia."), e só entra se
    entrar algum tópico dela. A ordem do dicionário é a ordem da edição.
    """
    pausa = aj.pausa_s
    usavel = lambda f: bool(f.pcm) and f.fiel  # noqa: E731 — infiel não toca (ver `falar`)
    custo = lambda f: (f.segundos + pausa) if usavel(f) else 0.0  # noqa: E731
    abertura = abertura if usavel(abertura) else Fala(abertura.texto)
    fechamento = fechamento if usavel(fechamento) else Fala(fechamento.texto)
    orcamento = aj.audio_max_s - custo(abertura) - custo(fechamento)
    escolhidos: dict[str, list[int]] = {c: [] for c in blocos}
    usado = 0.0
    rodada = 1
    maior = max((len(v) for v in blocos.values()), default=0)
    while rodada < maior:
        for c, falas in blocos.items():
            if rodada >= len(falas) or not usavel(falas[rodada]):
                continue
            extra = custo(falas[rodada]) + (0 if escolhidos[c] else custo(falas[0]))
            if usado + extra <= orcamento:
                escolhidos[c].append(rodada)
                usado += extra
        rodada += 1

    def junta(falas: list[Fala]) -> bytes:
        partes: list[bytes] = []
        for f in falas:
            if not f.pcm:
                continue
            if partes:
                partes.append(_silencio(pausa))
            partes.append(f.pcm)
        return b"".join(partes)

    por_categoria: dict[str, bytes] = {}
    roteiro: dict[str, list[str]] = {}
    sequencia: list[Fala] = [abertura] if abertura.pcm else []
    for c, idx in escolhidos.items():
        if not idx:
            continue
        vinheta = [blocos[c][0]] if usavel(blocos[c][0]) else []
        falas = vinheta + [blocos[c][i] for i in sorted(idx)]
        por_categoria[c] = junta(falas)
        roteiro[c] = [f.texto for f in falas]
        sequencia += falas
    if fechamento.pcm:
        sequencia.append(fechamento)
    return Montagem(junta(sequencia), por_categoria, {c: sorted(v) for c, v in escolhidos.items()},
                    roteiro, sequencia)


async def pcm_para_audio(pcm: bytes, *, kbps: int) -> tuple[bytes, str, str]:
    """mp3 pelo ffmpeg (pipe); sem ffmpeg, WAV pela biblioteca padrão."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        try:
            proc = await asyncio.create_subprocess_exec(
                ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "s16le", "-ar", str(TAXA),
                "-ac", "1", "-i", "pipe:0", "-b:a", f"{kbps}k", "-f", "mp3", "pipe:1",
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            saida, erro = await proc.communicate(pcm)
            if proc.returncode == 0 and saida:
                return saida, "audio/mpeg", "mp3"
            logger.warning("[noticias] ffmpeg falhou (%s): %s", proc.returncode, erro[:200])
        except Exception as exc:  # noqa: BLE001 — cai no WAV
            logger.warning("[noticias] ffmpeg indisponível: %s", exc)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TAXA)
        w.writeframes(pcm)
    return buf.getvalue(), "audio/wav", "wav"
