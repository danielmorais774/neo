"""Áudio da edição: corte de 5 minutos em código, conferência pela transcrição (§10)."""

from __future__ import annotations

import base64
import io
import json
import shutil
import wave
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import pytest

from core.noticias import audio
from core.noticias.audio import BYTES_POR_SEGUNDO, Fala, fidelidade, montar, pcm_para_audio
from shared.ajustes import NoticiasTts

AJ = NoticiasTts()
AJ_GPT = NoticiasTts(provedor="gpt-audio")


def _fala(segundos: float, texto="x") -> Fala:
    n = int(BYTES_POR_SEGUNDO * segundos)
    return Fala(texto, b"\x01\x00" * (n // 2), texto, True, 1.0)


def test_fidelidade():
    assert fidelidade("Bom dia, Daniel.", "Bom dia, Daniel.") == 1.0
    assert fidelidade("O Senado aprovou o texto-base.", "o senado aprovou o texto base") > 0.95
    assert fidelidade("O Senado aprovou o texto-base.", "Claro! Posso ajudar com isso.") < 0.6


def test_edicao_nunca_passa_de_5_minutos_e_reveza_categorias():
    blocos = {c: [_fala(1, f"vinheta {c}")] + [_fala(20, f"{c} {i}") for i in range(1, 7)]
              for c in ("tecnologia", "ia", "politica")}
    m = montar(blocos, _fala(4), _fala(3), AJ)
    assert m.segundos <= AJ.audio_max_s
    assert all(m.incluidos[c] for c in blocos)  # todas as categorias entram
    # Rodízio: nenhuma categoria tem 2 tópicos a mais que outra.
    tamanhos = [len(v) for v in m.incluidos.values()]
    assert max(tamanhos) - min(tamanhos) <= 1
    assert m.roteiro["tecnologia"][0] == "vinheta tecnologia"


def test_topico_gigante_fica_de_fora_e_os_outros_entram():
    blocos = {"politica": [_fala(1), _fala(400, "gigante"), _fala(10, "normal")]}
    m = montar(blocos, _fala(2), _fala(2), AJ)
    assert m.incluidos["politica"] == [2]
    assert "gigante" not in m.roteiro["politica"]


def test_categoria_sem_topico_nao_tem_vinheta():
    blocos = {"ia": [_fala(1, "vinheta ia"), _fala(500)], "politica": [_fala(1, "vinheta pol"), _fala(10)]}
    m = montar(blocos, _fala(2), _fala(2), AJ)
    assert "ia" not in m.pcm_por_categoria
    assert "vinheta ia" not in [f.texto for f in m.falas_incluidas]


def test_trecho_que_falhou_nao_entra():
    blocos = {"politica": [_fala(1), Fala("falhou"), _fala(10, "ok")]}
    m = montar(blocos, _fala(2), _fala(2), AJ)
    assert m.incluidos["politica"] == [2]


@pytest.mark.asyncio
async def test_sem_ffmpeg_vira_wav(monkeypatch):
    monkeypatch.setattr(audio.shutil, "which", lambda _: None)
    dados, mime, ext = await pcm_para_audio(_fala(1).pcm, kbps=64)
    assert (mime, ext) == ("audio/wav", "wav")
    with wave.open(io.BytesIO(dados)) as w:
        assert w.getframerate() == 24_000 and w.getnchannels() == 1


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="sem ffmpeg nesta máquina")
@pytest.mark.asyncio
async def test_com_ffmpeg_vira_mp3():
    dados, mime, ext = await pcm_para_audio(_fala(2).pcm, kbps=64)
    assert (mime, ext) == ("audio/mpeg", "mp3")
    assert dados[:3] == b"ID3" or dados[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2")


def _sse(eventos: list[dict]) -> list[str]:
    return [": OPENROUTER PROCESSING"] + [f"data: {json.dumps(e)}" for e in eventos] + ["data: [DONE]"]


class _Stream:
    def __init__(self, linhas):
        self.status_code = 200
        self._linhas = linhas

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def aiter_lines(self):
        for l in self._linhas:
            yield l


def _cliente(roteiros: list[list[str]]):
    class _C:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def stream(self, *a, **k):
            return _Stream(roteiros.pop(0))

    return _C


def _evento(pcm: bytes = b"", transcricao: str = "") -> dict:
    a = {}
    if pcm:
        a["data"] = base64.b64encode(pcm).decode()
    if transcricao:
        a["transcript"] = transcricao
    return {"choices": [{"delta": {"audio": a}}]}


@pytest.mark.asyncio
async def test_falar_junta_o_pcm_e_confere(monkeypatch):
    monkeypatch.setattr(audio.httpx, "AsyncClient", _cliente([
        _sse([_evento(b"\x01\x00" * 10, "Bom dia"), _evento(b"\x02\x00" * 10, ", Daniel.")]),
    ]))
    f = await audio.falar("Bom dia, Daniel.", api_key="k", aj=AJ_GPT)
    assert len(f.pcm) == 40 and f.transcricao == "Bom dia, Daniel." and f.fiel


@pytest.mark.asyncio
async def test_falar_infiel_tenta_tres_vezes_e_fica_a_melhor(monkeypatch):
    monkeypatch.setattr(audio.httpx, "AsyncClient", _cliente([
        _sse([_evento(b"\x01\x00" * 4, "Claro, posso ajudar!")]),
        _sse([_evento(b"\x01\x00" * 4, "O Senado aprovou o texto")]),
        _sse([_evento(b"\x01\x00" * 4, "Entendido. Vou ler.")]),
    ]))
    f = await audio.falar("O Senado aprovou o texto-base.", api_key="k", aj=AJ_GPT)
    assert f.transcricao == "O Senado aprovou o texto"
    assert f.fidelidade > 0.8


def _infiel(segundos: float, texto="x") -> Fala:
    f = _fala(segundos, texto)
    f.fiel, f.fidelidade = False, 0.1
    return f


def test_topico_infiel_nao_toca():
    """22/11: o modelo respondeu em vez de ler. Melhor faltar o tópico no áudio."""
    blocos = {"politica": [_fala(1, "vinheta"), _infiel(10, "inventado"), _fala(10, "ok")]}
    m = montar(blocos, _fala(2), _fala(2), AJ)
    assert m.incluidos["politica"] == [2]
    assert "inventado" not in [f.texto for f in m.falas_incluidas]


def test_abertura_infiel_fica_de_fora_e_o_resto_toca():
    """22/11: 'Resumo das notícias de 22 de novembro' virou manchetes inventadas."""
    blocos = {"ia": [_fala(1, "vinheta"), _fala(10, "t1")]}
    m = montar(blocos, _infiel(5, "abertura"), _fala(2, "fecho"), AJ)
    textos = [f.texto for f in m.falas_incluidas]
    assert "abertura" not in textos and textos == ["vinheta", "t1", "fecho"]
    assert abs(m.segundos - (1 + 10 + 2 + 2 * AJ.pausa_s)) < 0.01


# --- Gemini TTS (§15.4) ------------------------------------------------------


class _Resp:
    def __init__(self, status: int, content: bytes, tipo: str, retry_after: str | None = None):
        self.status_code = status
        self.content = content
        self.headers = {"content-type": tipo}
        if retry_after is not None:
            self.headers["retry-after"] = retry_after
        self.text = content.decode("utf-8", "replace")


def _cliente_post(resps: list[_Resp], chamadas: list[tuple]):
    class _C:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, **k):
            chamadas.append((url, k.get("json")))
            return resps.pop(0)

        def stream(self, *a, **k):  # o caminho do gpt-audio NÃO pode ser usado
            raise AssertionError("Gemini não deveria chamar /chat/completions")

    return _C


def test_padrao_e_o_gemini():
    assert AJ.provedor == "gemini"
    assert AJ.modelo_gemini == "google/gemini-3.8-flash-lite-tts"


@pytest.mark.asyncio
async def test_gemini_uma_chamada_pcm_fiel(monkeypatch):
    chamadas: list[tuple] = []
    monkeypatch.setattr(audio.httpx, "AsyncClient", _cliente_post(
        [_Resp(200, b"\x01\x00" * 10 + b"\x07", "audio/pcm;rate=24000;channels=1")], chamadas))
    f = await audio.falar("Bom dia, Daniel.", api_key="k", aj=AJ)
    assert len(f.pcm) == 20 and f.fiel and f.fidelidade == 1.0  # byte ímpar cortado
    assert len(chamadas) == 1
    url, corpo = chamadas[0]
    assert url.endswith("/audio/speech")
    assert corpo == {"model": AJ.modelo_gemini, "input": "Bom dia, Daniel.",
                     "voice": AJ.voz_gemini, "response_format": "pcm"}


@pytest.mark.asyncio
async def test_gemini_http_400_vira_erro(monkeypatch):
    monkeypatch.setattr(audio.httpx, "AsyncClient", _cliente_post(
        [_Resp(400, b'{"error":"Gemini TTS only supports response_format=pcm"}', "application/json")], []))
    with pytest.raises(RuntimeError, match="TTS HTTP 400"):
        await audio.falar("x", api_key="k", aj=AJ)


@pytest.mark.asyncio
async def test_gemini_repete_limites_temporarios_respeitando_retry_after(monkeypatch):
    chamadas = []
    esperas = []

    async def dormir(segundos):
        esperas.append(segundos)

    monkeypatch.setattr(audio.asyncio, "sleep", dormir)
    monkeypatch.setattr(audio.httpx, "AsyncClient", _cliente_post([
        _Resp(402, b'{"error":{"metadata":{"reason":"in_flight_budget_exhausted"}}}', "application/json", "7"),
        _Resp(429, b"{}", "application/json"),
        _Resp(200, b"\x01\x00", "audio/pcm"),
    ], chamadas))

    resultado = await audio.falar("x", api_key="k", aj=AJ)

    assert resultado.fiel
    assert esperas == [7, 2 * AJ.retry_espera_inicial_s]
    assert len(chamadas) == 3
    assert chamadas[0] == chamadas[1] == chamadas[2]


@pytest.mark.parametrize(("status", "motivo", "retry_after", "chamadas_esperadas"), [
    (402, "insufficient_credits", None, 1),
    (402, "in_flight_budget_exhausted", "31", 1),
    (402, "in_flight_budget_exhausted", None, 3),
])
@pytest.mark.asyncio
async def test_gemini_limita_as_tentativas(monkeypatch, status, motivo, retry_after, chamadas_esperadas):
    chamadas = []
    esperas = []

    async def dormir(segundos):
        esperas.append(segundos)

    monkeypatch.setattr(audio.asyncio, "sleep", dormir)
    corpo = json.dumps({"error": {"metadata": {"reason": motivo}}}).encode()
    resposta = _Resp(status, corpo, "application/json", retry_after)
    monkeypatch.setattr(audio.httpx, "AsyncClient", _cliente_post([resposta] * chamadas_esperadas, chamadas))

    with pytest.raises(audio.ErroHttpTts):
        await audio.falar("x", api_key="k", aj=AJ)

    assert len(chamadas) == chamadas_esperadas
    assert len(esperas) == chamadas_esperadas - 1


def test_retry_after_aceita_data_http():
    daqui_a_dez_segundos = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=10), usegmt=True)
    assert audio._segundos_retry_after(daqui_a_dez_segundos) == pytest.approx(10, abs=2)


@pytest.mark.asyncio
async def test_gemini_resposta_que_nao_e_audio_vira_erro(monkeypatch):
    monkeypatch.setattr(audio.httpx, "AsyncClient", _cliente_post(
        [_Resp(200, b'{"ok":true}', "application/json")], []))
    with pytest.raises(RuntimeError, match="audio/pcm"):
        await audio.falar("x", api_key="k", aj=AJ)
