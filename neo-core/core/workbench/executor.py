"""WorkbenchExecutor — module executor (server-side) para as tools ``neo_*``.

Segue o mesmo contrato dos outros executores de módulo (``async def execute(name,
arguments) -> dict``), então plugga direto no ``ToolExecutor`` global via
``register_module_executor("workbench", ...)``. Delega ao :class:`WorkbenchSandbox`.
"""

from __future__ import annotations

import asyncio
import logging
import re
import shlex
import time
from typing import Any, Awaitable, Callable

from core.workbench.outputs import OUTPUTS_DIR, build_preview, detect_kind

from core.workbench.sandbox import (
    SandboxResult,
    WorkbenchSandbox,
    WorkbenchUnavailableError,
)

logger = logging.getLogger(__name__)

# Um comando que está TRABALHANDO (CPU, I/O ou saída mudando) não morre por
# relógio, só por ficar parado. Na sessão c4f3f7de o teto antigo de 120s matou um
# ffmpeg com 89% do vídeo decodificado, duas vezes seguidas.
#
# - O `timeout` que o modelo passa vira a janela SEM PROGRESSO tolerada, presa em
#   [_STALL_MIN, _STALL_MAX] (padrão _STALL_DEFAULT).
# - _FOREGROUND_CEILING é a rede de segurança para laço infinito queimando CPU (que
#   parece progresso). Fica ABAIXO do tool.timeout do schema neo_bash — assim o
#   `timeout` do sandbox (wall = este + 10) mata o processo antes do global executor
#   abortar o execute() por wait_for, evitando processo zumbi no container.
_FOREGROUND_CEILING = 900
_STALL_DEFAULT = 90
_STALL_MIN = 30
_STALL_MAX = 300

# Quanto um comando pode prender o turno antes de virar job — quando existe quem o
# adote (ver `_bash`). "Não matar o que trabalha" sozinho virou "prender a
# conversa": na sessão 45bd5ad0 um OCR de 127 quadros segurou o turno 8 min.
_FOREGROUND_BUDGET = 120

# Teto do `neo_read_file` — o conteúdo entra INTEIRO no contexto do turno e é
# reenviado a cada round seguinte. Na sessão f33632b4 um .txt extraído de PDF
# voltou com 59,5 KB e o prompt chegou a 153 KB. Script e resultado cabem aqui;
# documento grande é trabalho do `deep_read` (docs/deep-read-plan.md §6).
_READ_FILE_MAX_BYTES = 32_000

# `output_query`: até quantas linhas um grep devolve, e o teto de uma consulta.
_GREP_MAX_MATCHES = 200
_QUERY_TIMEOUT = 60
_LINES_RE = re.compile(r"^\s*(\d+)\s*(?:-\s*(\d+))?\s*$")

# Arquivo que o próprio comando grava (sessão 86ed3c9f, 25/11): `curl -o tracker.json;
# head -c 2000` contornou a saída grande, e o modelo explorou o JSON com 14 `python3 -c`
# seguidos (17 rodadas, 34 s). Arquivo grande gravado pelo comando volta com a FORMA.
_WRITTEN_FILE_RE = re.compile(
    r"(?:^|\s)(?:-o|--output|-O|--output-document)(?:\s+|=)(\S+)"
    r"|(?<![0-9&>])>>?\s*(\S+)"
    r"|\btee\s+(?:-a\s+)?(\S+)"
)
#: A partir daqui, o arquivo não cabe inteiro num `neo_read_file` (32 KB).
_WRITTEN_FILE_MIN_BYTES = 32_000
_WRITTEN_FILES_MAX = 2

#: Adota um `neo_bash` que passou do orçamento: recebe a task em curso e devolve o
#: payload que o modelo vê. Quem implementa é o JobToolExecutor, que conhece o
#: usuário e a sessão do turno (este executor é global e não conhece).
Adopter = Callable[..., Awaitable[dict[str, Any]]]


def written_files(command: str, *, cwd: Any = None, resolve: Callable[[str], str]) -> list[str]:
    """Os arquivos que ``command`` grava no workspace (``-o``, ``-O``, ``>``, ``>>``, ``tee``).

    Relativo vale a partir do ``cwd`` (ou da raiz do workspace); o que sai do workspace,
    ``/dev/null`` e variável de shell ficam de fora.
    """
    achados: list[str] = []
    for m in _WRITTEN_FILE_RE.finditer(command or ""):
        bruto = next((g for g in m.groups() if g), "").strip("'\";")
        if not bruto or bruto.startswith(("/dev/", "&", "$")) or bruto in ("-",):
            continue
        base = str(cwd).strip("/") if cwd else ""
        alvo = bruto if bruto.startswith("/") else (f"{base}/{bruto}" if base else bruto)
        try:
            caminho = resolve(alvo)
        except ValueError:
            continue
        if caminho not in achados:
            achados.append(caminho)
    return achados[:_WRITTEN_FILES_MAX]


def _saved_note(result: SandboxResult) -> str:
    tamanho = f"{'mais de ' if result.size_at_least else ''}{result.size_bytes or 0} bytes"
    if result.lines:
        tamanho += f", {result.lines} linhas"
    o_que = {
        "json": "a FORMA do JSON (chaves, tamanhos, campos)",
        "binary": "só o tamanho (é binário)",
    }.get(result.kind or "", "uma prévia (começo e fim)")
    return (
        f"A saída tem {tamanho} e não cabe aqui: está INTEIRA em {result.saved_to}. Abaixo vai só "
        f"{o_que}. Para os dados, chame output_query(output={result.output!r}, …) com jq, grep ou "
        "lines: uma chamada, sem neo_bash. Não conclua nada sobre o que não está aqui."
    )


def _truncation_note(result: SandboxResult) -> str:
    vistos = len((result.stdout or "").encode("utf-8"))
    if result.size_bytes:
        total = f"{'mais de ' if result.size_at_least else ''}{result.size_bytes} bytes"
        inicio = f"A saída tem {total} e só os primeiros ~{vistos} vieram: o resto foi CORTADO."
    else:
        inicio = f"A saída passou do limite e só os primeiros ~{vistos} bytes vieram: o resto foi CORTADO."
    return (
        f"{inicio} Não conclua nada sobre o que não veio. Rode de novo pegando só o que precisa: "
        "JSON com jq (`… | jq 'keys'`, `… | jq '.chave'`), texto com grep/head/tail, ou salve "
        "em arquivo e leia em partes."
    )


class WorkbenchExecutor:
    """Executor das tools do sandbox do Neo."""

    def __init__(self, sandbox: WorkbenchSandbox) -> None:
        self.sandbox = sandbox

    async def execute(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        adopt: Adopter | None = None,
        background_ceiling: int = 1800,
    ) -> dict[str, Any]:
        try:
            if tool_name == "neo_bash":
                return await self._bash(
                    arguments, adopt=adopt, background_ceiling=background_ceiling
                )
            if tool_name == "neo_write_file":
                return await self._write_file(arguments)
            if tool_name == "neo_read_file":
                return await self._read_file(arguments)
            if tool_name == "neo_list_files":
                return await self._list_files(arguments)
            if tool_name == "output_query":
                return await self._output_query(arguments)
            raise ValueError(f"Tool desconhecida no workbench: {tool_name}")
        except WorkbenchUnavailableError as e:
            logger.error("[Workbench] indisponível ao executar %s: %s", tool_name, e)
            return {
                "ok": False,
                "error": "O ambiente de execução do Neo está indisponível no momento.",
                "detail": str(e),
                "unavailable": True,
            }
        except ValueError as e:
            # Erro de caminho fora do workspace / tool inválida — devolve limpo.
            return {"ok": False, "error": str(e)}

    async def _bash(
        self,
        arguments: dict[str, Any],
        *,
        adopt: Adopter | None = None,
        background_ceiling: int = 1800,
    ) -> dict[str, Any]:
        """Roda o comando; com ``adopt``, passa para background se demorar.

        Sem ``adopt`` (executor global, turno sem job manager) o comando fica em
        primeiro plano até ``_FOREGROUND_CEILING``. Com ``adopt``, passados
        ``_FOREGROUND_BUDGET`` segundos ainda trabalhando ele vira job: o turno
        responde na hora e o resultado chega pelo dispatcher. Nos dois casos, quem
        mata antes do teto é só o vigia de travamento.
        """
        command = str(arguments.get("command") or "").strip()
        if not command:
            return {"ok": False, "error": "command vazio."}
        # A página que ele citou vem antes do arquivo do mesmo site (sessão 7f84641b).
        from core.workbench.page_first import page_first

        recusa = page_first(command)
        if recusa is not None:
            logger.info("[Workbench] comando pulou a página citada: %s", recusa["message"][:120])
            return recusa
        cwd = arguments.get("cwd")
        stall = _STALL_DEFAULT
        if arguments.get("timeout") is not None:
            try:
                stall = max(_STALL_MIN, min(int(arguments["timeout"]), _STALL_MAX))
            except (TypeError, ValueError):
                pass
        # O `timeout` do coreutils é fixado na largada e não muda depois. Comando
        # adotável já nasce com o teto do JOB; quem limita o primeiro plano é o
        # orçamento abaixo, não um kill.
        ceiling = int(background_ceiling) if adopt is not None else _FOREGROUND_CEILING
        started = time.monotonic()
        run = asyncio.ensure_future(
            self.sandbox.run(command, cwd=cwd, timeout=ceiling, stall_timeout=stall, spill=True)
        )
        try:
            done, _ = await asyncio.wait(
                {run}, timeout=_FOREGROUND_BUDGET if adopt is not None else None
            )
            if run not in done and adopt is not None:
                elapsed = int(time.monotonic() - started)
                try:
                    return await adopt(run, command=command, cwd=cwd, elapsed_s=elapsed)
                except Exception:  # noqa: BLE001 — sem job, o comando segue em primeiro plano
                    logger.exception("[Workbench] não consegui adotar o comando como job")
                    done, _ = await asyncio.wait(
                        {run}, timeout=max(0, _FOREGROUND_CEILING - elapsed)
                    )
                    if run not in done:
                        run.cancel()
                        return self._payload(
                            SandboxResult(exit_code=137, stdout="", stderr="", timed_out=True),
                            command, stall, _FOREGROUND_CEILING,
                        )
        except asyncio.CancelledError:
            # Turno cancelado ANTES da adoção: o `run` cancelado mata a árvore no
            # container. Depois da adoção quem cuida da task é o JobManager.
            run.cancel()
            raise
        payload = self._payload(run.result(), command, stall, ceiling)
        try:
            return await self._attach_written_files(payload, command, cwd)
        except Exception as e:  # noqa: BLE001 — a forma do arquivo é ajuda, não o resultado
            logger.warning("[Workbench] forma dos arquivos gravados indisponível: %s", e)
            return payload

    async def _attach_written_files(self, payload: dict[str, Any], command: str, cwd: Any) -> dict[str, Any]:
        """Arquivo grande que o comando gravou no workspace → a forma dele, antes da saída."""
        caminhos = written_files(command, cwd=cwd, resolve=self.sandbox.resolve_path)
        if not caminhos or not payload.get("ok"):
            return payload
        res = await self.sandbox._exec(
            ["stat", "-c", "%s\t%n", *caminhos], workdir=self.sandbox.workspace_root, wall_timeout=15,
        )
        from core.workbench.sandbox import _tool_output_cfg

        cfg = _tool_output_cfg()
        arquivos = []
        for linha in (res.stdout or "").splitlines():
            tamanho, _, caminho = linha.partition("\t")
            if not tamanho.isdigit() or int(tamanho) < _WRITTEN_FILE_MIN_BYTES:
                continue
            dados = await self.sandbox.fetch_file(caminho, max_bytes=cfg["capture_max_bytes"])
            if dados is None:
                continue
            previa = build_preview(dados.decode("utf-8", "replace"), ref=caminho, max_bytes=cfg["preview_max_bytes"])
            arquivos.append({
                "path": caminho, "size_bytes": int(tamanho), "kind": previa.kind,
                "lines": previa.lines, "preview": previa.body, "examples": previa.examples,
            })
        if not arquivos:
            return payload
        aviso = (
            "O comando gravou arquivo grande no workspace; a FORMA/prévia está em 'files'. Para os "
            "dados, use output_query(output=<path>, jq|grep|lines): uma chamada por pergunta, sem "
            "python/head/cat no neo_bash."
        )
        novo = {k: payload[k] for k in ("ok", "exit_code") if k in payload}
        novo["files_note"] = aviso
        novo["files"] = arquivos
        novo.update({k: v for k, v in payload.items() if k not in novo})
        return novo

    def _payload(
        self, result: SandboxResult, command: str, stall: int, ceiling: int
    ) -> dict[str, Any]:
        payload = self._result_payload(result, extra={"command": command})
        if result.stalled:
            payload["stalled"] = True
            payload["error"] = (
                f"O comando ficou {stall}s sem nenhum progresso (sem CPU, disco nem "
                "saída) e foi interrompido: parece travado, esperando entrada, rede "
                "ou um lock."
            )
        elif result.timed_out:
            payload["error"] = (
                "O comando ainda estava trabalhando quando bateu o teto de "
                f"{ceiling // 60} min e foi interrompido. Trabalho desse tamanho vai "
                "em neo_bash_background."
            )
        elif result.exit_code == 137:
            payload["error"] = (
                "O processo foi morto (SIGKILL) sem estourar prazo nenhum — o mais "
                "provável é falta de memória no sandbox. Processe em partes menores."
            )
        return payload

    async def _write_file(self, arguments: dict[str, Any]) -> dict[str, Any]:
        path = str(arguments.get("path") or "").strip()
        if not path:
            return {"ok": False, "error": "path vazio."}
        content = arguments.get("content")
        if content is None:
            return {"ok": False, "error": "content ausente."}
        result = await self.sandbox.write_file(path, str(content))
        if not result.ok:
            return {"ok": False, "error": result.stderr or "falha ao escrever", "path": path}
        return {"ok": True, "path": self.sandbox.resolve_path(path), "bytes": len(str(content))}

    async def _read_file(self, arguments: dict[str, Any]) -> dict[str, Any]:
        path = str(arguments.get("path") or "").strip()
        if not path:
            return {"ok": False, "error": "path vazio."}
        result = await self.sandbox.read_file(path, max_bytes=_READ_FILE_MAX_BYTES)
        if not result.ok:
            return {"ok": False, "error": result.stderr or "arquivo não encontrado", "path": path}
        payload = {
            "ok": True,
            "path": self.sandbox.resolve_path(path),
            "content": result.stdout,
            "truncated": result.truncated,
        }
        if result.truncated:
            lidos = len(result.stdout.encode("utf-8"))
            payload["size_bytes"] = result.size_bytes
            # JSON grande: os primeiros 32 KB são um JSON quebrado no meio. Vai a FORMA,
            # e a consulta é pelo próprio caminho (docs/saida-grande-plan.md, F3).
            if result.stdout.lstrip()[:1] in ("{", "["):
                forma = await self._json_file_shape(payload["path"])
                if forma is not None:
                    payload["content"] = forma.body
                    payload["kind"] = "json"
                    payload["examples"] = forma.examples
                    payload["note"] = (
                        f"O arquivo é um JSON de {result.size_bytes} bytes: no lugar do conteúdo vai a "
                        f"FORMA (chaves, tamanhos, campos). Para os dados, chame "
                        f"output_query(output={payload['path']!r}, jq=…): uma chamada, sem neo_bash."
                    )
                    return payload
            payload["note"] = (
                f"O arquivo tem {result.size_bytes} bytes e só os primeiros ~{lidos} vieram. "
                "NÃO trate isto como o arquivo inteiro: busque o que precisa com "
                f"output_query(output={payload['path']!r}, grep='…') ou leia um trecho com "
                f"output_query(output={payload['path']!r}, lines='200-400'). "
                "Se o objetivo é ANALISAR um documento grande (ou vários), não leia em partes: "
                "use deep_read, que lê tudo fora do seu contexto e devolve notas + síntese."
            )
        return payload

    async def _json_file_shape(self, path: str) -> Any:
        from core.workbench.sandbox import _tool_output_cfg

        cfg = _tool_output_cfg()
        try:
            dados = await self.sandbox.fetch_file(path, max_bytes=cfg["capture_max_bytes"])
        except Exception as e:  # noqa: BLE001 — sem a forma, fica o começo + o aviso
            logger.warning("[Workbench] forma do JSON %s indisponível: %s", path, e)
            return None
        if dados is None:
            return None
        texto = dados.decode("utf-8", "replace")
        detectado = detect_kind(texto)
        if detectado[0] != "json":
            return None
        return build_preview(texto, ref=path, max_bytes=cfg["preview_max_bytes"], detected=detectado)

    # ── output_query (docs/saida-grande-plan.md) ───────────────────────────

    def _output_path(self, ref: str) -> str:
        """``20261125-182440-a1b2c3.json`` → em ``/workspace/.outputs``; caminho → no workspace."""
        if "/" not in ref:
            return f"{OUTPUTS_DIR}/{ref}"
        return self.sandbox.resolve_path(ref)

    async def _output_query(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """Consulta direta a uma saída guardada (ou a um arquivo do workspace), numa chamada.

        Um de: ``jq`` (filtro), ``grep`` (regex, sem diferenciar maiúsculas) ou ``lines``
        ("120-180"). Nenhum: a forma/prévia de novo. Os argumentos vão citados para o
        shell; o modelo não monta comando. Resultado grande é guardado de novo, com prévia.
        """
        ref = str(arguments.get("output") or "").strip()
        if not ref:
            return {"ok": False, "error": "output vazio: passe o nome que veio em 'output' (ou um caminho do workspace)."}
        if arguments.get("offset") is not None:
            return {"ok": False, "error": "offset vale só com uma referência saida-servidor:."}
        caminho = self._output_path(ref)
        jq_f = str(arguments.get("jq") or "").strip()
        grep_p = str(arguments.get("grep") or "").strip()
        lines = str(arguments.get("lines") or "").strip()
        if sum(bool(x) for x in (jq_f, grep_p, lines)) > 1:
            return {"ok": False, "error": "Use um só de jq, grep ou lines por chamada."}
        q = shlex.quote
        if not (jq_f or grep_p or lines):
            return await self._output_preview(ref, caminho)
        if jq_f:
            comando, consulta = f"jq {q(jq_f)} {q(caminho)}", {"jq": jq_f}
        elif grep_p:
            comando = f"grep -n -i -E -m {_GREP_MAX_MATCHES} -- {q(grep_p)} {q(caminho)}"
            consulta = {"grep": grep_p}
        else:
            achado = _LINES_RE.match(lines)
            if not achado:
                return {"ok": False, "error": "lines no formato '120-180' (ou '120' para uma linha)."}
            ini = int(achado.group(1))
            fim = int(achado.group(2) or ini)
            if ini < 1 or fim < ini:
                return {"ok": False, "error": "lines: início ≥ 1 e fim ≥ início."}
            comando, consulta = f"sed -n {q(f'{ini},{fim}p')} {q(caminho)}", {"lines": f"{ini}-{fim}"}
        res = await self.sandbox.run(comando, timeout=_QUERY_TIMEOUT, spill=True)
        payload = self._result_payload(res, extra={"output": ref, **consulta})
        if grep_p and res.exit_code == 1 and not res.stdout.strip() and not res.stderr.strip():
            # grep: 1 = nenhuma linha casou. Não é erro.
            payload.update({"ok": True, "vazio": True, "note": f"Nenhuma linha casou com {grep_p!r}."})
        elif res.exit_code != 0:
            detalhe = (res.stderr or res.stdout or "").strip()[:600]
            if "No such file" in detalhe or "Could not open" in detalhe:
                detalhe = f"{ref!r} não existe (as saídas guardadas somem depois de um dia). Rode o comando de novo."
            payload["error"] = detalhe or f"a consulta saiu com código {res.exit_code}"
        return payload

    async def _output_preview(self, ref: str, caminho: str) -> dict[str, Any]:
        from core.workbench.sandbox import _tool_output_cfg

        cfg = _tool_output_cfg()
        dados = await self.sandbox.fetch_file(caminho, max_bytes=cfg["capture_max_bytes"])
        if dados is None:
            return {"ok": False, "error": f"{ref!r} não existe ou passa de {cfg['capture_max_bytes'] // (1024 * 1024)} MB."}
        texto = dados.decode("utf-8", "replace")
        previa = build_preview(texto, ref=ref, max_bytes=cfg["preview_max_bytes"])
        return {
            "ok": True, "output": ref, "kind": previa.kind, "size_bytes": len(dados),
            "lines": previa.lines, "preview": previa.body, "examples": previa.examples,
        }

    async def _list_files(self, arguments: dict[str, Any]) -> dict[str, Any]:
        path = arguments.get("path")
        result = await self.sandbox.list_files(path)
        if not result.ok:
            return {"ok": False, "error": result.stderr or "diretório não encontrado"}
        return {"ok": True, "listing": result.stdout}

    @staticmethod
    def _result_payload(result: SandboxResult, *, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"ok": result.ok, "exit_code": result.exit_code}
        if result.saved_to:
            # Saída grande guardada inteira: o aviso, o endereço e como consultar vêm ANTES
            # da prévia (que é o que vai no `stdout`).
            payload.update({
                "truncated": True, "output": result.output, "saved_to": result.saved_to,
                "size_bytes": result.size_bytes, "lines": result.lines, "kind": result.kind,
                "note": _saved_note(result),
            })
            if result.examples:
                payload["examples"] = result.examples
        elif result.truncated:
            # O aviso vai ANTES da saída: no fim de 60 mil caracteres ("…[saída truncada]")
            # o modelo não lia, e concluía sobre o que nunca viu (Portwatch, 25/11).
            payload["truncated"] = True
            payload["note"] = _truncation_note(result)
            if result.outline:
                payload["json"] = result.outline
        payload["stdout"] = result.stdout
        payload["stderr"] = result.stderr
        if result.timed_out:
            payload["timed_out"] = True
            payload["error"] = "O comando excedeu o tempo limite e foi interrompido."
        if extra:
            payload.update(extra)
        return payload
