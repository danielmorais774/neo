"""``POST /render``: a página depois do JavaScript, sem LLM e sem sessão.

docs/leitura-de-pagina-render-plan.md (G1). O ``web_fetch`` do neo-core lê o HTML
que o servidor manda; página que monta os dados por JavaScript chega como casca
(títulos sem números). Aqui o Chromium abre a página pelo protocolo de depuração
(CDP), espera a rede parar e devolve o DOM. Quem extrai o texto é o neo-core.

Por que CDP e não ``--dump-dom``: medido em 26/11, o ``--dump-dom`` com tempo virtual
tirava a foto no meio da animação do placar do PortWatch ("66.6 %" e "91.4 %" no lugar
de 91.5). Com o CDP dá para (1) esperar a rede ficar parada, (2) adiantar o relógio que
o ``requestAnimationFrame`` entrega, para animação de número nascer no valor final, e
(3) conferir que o texto parou de mudar antes de ler.

Cada render é um Chromium com perfil temporário (sem cookie, sem sessão de ninguém) e
morre no fim. O neo-core confere o host antes de pedir; a checagem daqui é a segunda camada.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import itertools
import json
import logging
import os
import signal
import socket
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

import websockets

logger = logging.getLogger("neo-browser-agent.render")

CHROMIUM = os.environ.get("NEO_BROWSER_CHROMIUM", "/usr/bin/chromium")
#: Renders ao mesmo tempo. O container tem 1,5 GB e divide o Chromium com o browser-use.
MAX_CONCURRENT = int(os.environ.get("NEO_RENDER_MAX_CONCURRENT", "2"))

#: Injetado antes de qualquer script da página: o horário que o requestAnimationFrame
#: entrega vem 10 mil segundos à frente, então animação que calcula o progresso por ele
#: (o contador do PortWatch: 1,6 s de 0 até o valor) termina no primeiro quadro.
_ADIANTA_ANIMACAO = """
(() => {
  const ADIANTE = 1e7;
  const raf = window.requestAnimationFrame.bind(window);
  window.requestAnimationFrame = (cb) => raf((t) => cb(t + ADIANTE));
})();
"""
#: Depois da rede parada, até quantas vezes conferir que o texto parou de mudar.
#: Relógio na página (contagem regressiva) nunca para: por isso é um teto, não "até parar".
_ESTAVEL_PASSOS = 2
_ESTAVEL_INTERVALO_S = 0.5

_sem = asyncio.Semaphore(MAX_CONCURRENT)


class RenderError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _ip_privado(ip: str) -> bool:
    end = ipaddress.ip_address(ip.split("%")[0])
    return any((end.is_private, end.is_loopback, end.is_link_local, end.is_reserved,
                end.is_multicast, end.is_unspecified))


async def _checar_url(url: str) -> None:
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise RenderError("bad_url", "Só URL http(s) com host.")
    try:
        infos = await asyncio.to_thread(socket.getaddrinfo, p.hostname, None)
    except socket.gaierror as e:
        raise RenderError("fetch_failed", f"Host não resolve: {e}") from e
    if any(_ip_privado(i[4][0]) for i in infos):
        raise RenderError("blocked_private", f"Host '{p.hostname}' resolve para IP privado.")


def _comando(perfil: str, lang: str) -> list[str]:
    return [
        CHROMIUM, "--headless=new", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage",
        "--no-first-run", "--disable-extensions", "--disable-sync", "--disable-default-apps",
        "--disable-background-networking", "--disable-component-update", "--mute-audio",
        "--hide-scrollbars", "--force-prefers-reduced-motion", f"--user-data-dir={perfil}",
        f"--accept-lang={lang}", "--remote-debugging-port=0", "--window-size=1366,900", "about:blank",
    ]


async def _endereco_cdp(perfil: str, proc: asyncio.subprocess.Process, prazo: float) -> str:
    """O websocket do navegador, que o Chromium escreve em ``DevToolsActivePort``."""
    arq = Path(perfil) / "DevToolsActivePort"
    while time.monotonic() < prazo:
        if proc.returncode is not None:
            raise RenderError("fetch_failed", f"O Chromium saiu com {proc.returncode} ao abrir.")
        if arq.exists():
            linhas = arq.read_text().split()
            if len(linhas) >= 2:
                return f"ws://127.0.0.1:{linhas[0]}{linhas[1]}"
        await asyncio.sleep(0.05)
    raise RenderError("timeout", "O Chromium não abriu a porta de depuração a tempo.")


class _Cdp:
    """Cliente CDP mínimo: comandos com resposta e uma fila de eventos."""

    def __init__(self, ws) -> None:
        self.ws = ws
        self._ids = itertools.count(1)
        self._pendentes: dict[int, asyncio.Future] = {}
        self.eventos: asyncio.Queue = asyncio.Queue()
        self._leitor = asyncio.create_task(self._ler())

    async def _ler(self) -> None:
        try:
            async for bruto in self.ws:
                msg = json.loads(bruto)
                if "id" in msg and msg["id"] in self._pendentes:
                    fut = self._pendentes.pop(msg["id"])
                    if not fut.done():
                        fut.set_result(msg)
                elif "method" in msg:
                    self.eventos.put_nowait(msg)
        except websockets.ConnectionClosed:
            pass
        finally:
            for fut in self._pendentes.values():
                if not fut.done():
                    fut.set_exception(RenderError("fetch_failed", "O Chromium fechou a conexão."))

    async def call(self, method: str, params: dict | None = None, session: str | None = None) -> dict:
        i = next(self._ids)
        fut = asyncio.get_running_loop().create_future()
        self._pendentes[i] = fut
        msg = {"id": i, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        await self.ws.send(json.dumps(msg))
        resp = await fut
        if "error" in resp:
            raise RenderError("fetch_failed", f"CDP {method}: {resp['error'].get('message')}")
        return resp.get("result") or {}

    async def fechar(self) -> None:
        self._leitor.cancel()
        with contextlib.suppress(Exception):
            await self.ws.close()


async def _esperar_rede(cdp: _Cdp, sessao: str, prazo: float) -> None:
    """Até o ``networkIdle`` da página (ou o ``load`` + rede quase parada), sem passar do prazo."""
    carregou = quase = False
    while True:
        falta = prazo - time.monotonic()
        if falta <= 0:
            return
        try:
            ev = await asyncio.wait_for(cdp.eventos.get(), timeout=falta)
        except asyncio.TimeoutError:
            return
        if ev.get("sessionId") != sessao or ev.get("method") != "Page.lifecycleEvent":
            continue
        nome = (ev.get("params") or {}).get("name")
        if nome == "networkIdle":
            return
        carregou = carregou or nome == "load"
        quase = quase or nome == "networkAlmostIdle"
        if carregou and quase:
            # Página com conexão sempre aberta (analytics, socket) nunca chega ao
            # networkIdle: com o load e a rede quase parada, mais 1 s e basta.
            prazo = min(prazo, time.monotonic() + 1.0)


async def _texto(cdp: _Cdp, sessao: str) -> str:
    r = await cdp.call("Runtime.evaluate", {
        "expression": "document.body ? document.body.innerText : ''", "returnByValue": True,
    }, sessao)
    return str((r.get("result") or {}).get("value") or "")


async def _renderizar(url: str, perfil: str, proc, wait_ms: int, prazo: float) -> str:
    ws_url = await _endereco_cdp(perfil, proc, min(prazo, time.monotonic() + 10))
    async with websockets.connect(ws_url, max_size=64 * 1024 * 1024, open_timeout=10) as ws:
        cdp = _Cdp(ws)
        try:
            alvo = await cdp.call("Target.createTarget", {"url": "about:blank"})
            sessao = (await cdp.call(
                "Target.attachToTarget", {"targetId": alvo["targetId"], "flatten": True},
            ))["sessionId"]
            await cdp.call("Page.enable", {}, sessao)
            await cdp.call("Page.setLifecycleEventsEnabled", {"enabled": True}, sessao)
            await cdp.call("Page.addScriptToEvaluateOnNewDocument", {"source": _ADIANTA_ANIMACAO}, sessao)
            await cdp.call("Emulation.setEmulatedMedia", {
                "features": [{"name": "prefers-reduced-motion", "value": "reduce"}],
            }, sessao)
            nav = await cdp.call("Page.navigate", {"url": url}, sessao)
            if nav.get("errorText"):
                raise RenderError("fetch_failed", f"A página não abriu: {nav['errorText']}")
            await _esperar_rede(cdp, sessao, min(prazo, time.monotonic() + wait_ms / 1000))
            antes = await _texto(cdp, sessao)
            for _ in range(_ESTAVEL_PASSOS):
                if time.monotonic() + _ESTAVEL_INTERVALO_S > prazo:
                    break
                await asyncio.sleep(_ESTAVEL_INTERVALO_S)
                agora = await _texto(cdp, sessao)
                if agora == antes:
                    break
                antes = agora
            r = await cdp.call("Runtime.evaluate", {
                "expression": "document.documentElement.outerHTML", "returnByValue": True,
            }, sessao)
            return str((r.get("result") or {}).get("value") or "")
        finally:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(cdp.call("Browser.close"), timeout=2)
            await cdp.fechar()


def _matar(proc) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)


async def render(url: str, *, wait_ms: int, timeout_s: float, max_bytes: int, lang: str) -> dict:
    """``{"html", "bytes", "truncated", "elapsed_ms"}`` ou ``RenderError``."""
    await _checar_url(url)
    async with _sem:
        t0 = time.monotonic()
        prazo = t0 + timeout_s
        # `ignore_cleanup_errors`: medido em 26/11, um Chromium morto no prazo deixa filho
        # escrevendo no perfil por um instante, e o rmtree falhava com "Directory not empty".
        with tempfile.TemporaryDirectory(prefix="render-", ignore_cleanup_errors=True) as perfil:
            proc = await asyncio.create_subprocess_exec(
                *_comando(perfil, lang),
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,
            )
            try:
                html = await asyncio.wait_for(
                    _renderizar(url, perfil, proc, wait_ms, prazo), timeout=timeout_s,
                )
            except asyncio.TimeoutError as e:
                raise RenderError("timeout", f"O render passou de {timeout_s:.0f}s.") from e
            except (OSError, websockets.WebSocketException) as e:
                raise RenderError("fetch_failed", f"Falha no Chromium: {e}") from e
            finally:
                _matar(proc)
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(proc.wait(), timeout=5)
        ms = int((time.monotonic() - t0) * 1000)
    bruto = html.encode("utf-8", errors="replace")
    truncado = len(bruto) > max_bytes
    if truncado:
        html = bruto[:max_bytes].decode("utf-8", errors="ignore")
    if not html.strip():
        raise RenderError("fetch_failed", "O Chromium não devolveu DOM.")
    logger.info("render %s: %d bytes em %d ms", urlparse(url).hostname, len(bruto), ms)
    return {"html": html, "bytes": len(bruto), "truncated": truncado, "elapsed_ms": ms}
