"""Stagers — materializam um blob no ambiente onde ele vai ser usado (§4).

``file_stage(file_id, target=...)`` é a "função que traz o arquivo pro ambiente".
A interface nasce plural de propósito: a F1 implementa só ``workbench``, mas
browser-agent (volume de perfil) e gateway (corpo de upload HTTP) entram como
novos Stagers sem mexer na tool nem no store.

O sandbox monta o store **read-only** em ``/files`` — o stage é um `cp` de
`/files/blobs/<sha>` para `/workspace/files/<nome>`, feito DENTRO do sandbox.
O core não precisa escrever no workspace (que monta ro nele), e o sandbox não
consegue corromper o store.
"""

from __future__ import annotations

import logging
import shlex
from pathlib import Path
from typing import Any, Protocol

from db.models.stored_file import StoredFile

logger = logging.getLogger(__name__)

#: Script do perfil de tabela, montado read-only no sandbox (``./neo-core/skills:/skills``).
_TABELA = "/skills/analise-csv/scripts/tabela.py"
_EXTENSOES_DE_TABELA = (".csv", ".tsv", ".tab", ".xlsx", ".xlsm")
_MIMES_DE_TABELA = (
    "text/csv",
    "text/tab-separated-values",
    "application/csv",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel.sheet.macroenabled.12",
)


def e_tabela(entry: Any, name: str) -> bool:
    """CSV/TSV/XLSX pelo nome ou pelo mime: é o que o ``tabela.py`` sabe ler."""
    mime = str(getattr(entry, "mime", "") or "").lower().split(";", 1)[0].strip()
    return name.lower().endswith(_EXTENSOES_DE_TABELA) or mime in _MIMES_DE_TABELA


#: Linha que o sandbox devolve para a cópia que falhou no lote.
_MARCA_DE_FALHA = "__STAGE_FALHOU__"
#: Perfis de tabela num lote: cada um roda um script e ocupa o contexto.
_PERFIS_NO_LOTE = 3


class Stager(Protocol):
    """Materializa ``entry`` no ambiente e devolve a referência utilizável."""

    async def stage(self, entry: StoredFile, blob: Path, *, name: str) -> dict[str, Any]:
        ...


class WorkbenchStager:
    """Copia o blob para ``/workspace/files/<nome>`` via `cp` no sandbox.

    ``store_mount`` é onde o volume do store aparece DENTRO do sandbox (ro).
    """

    def __init__(
        self,
        sandbox: Any,
        *,
        store_mount: str = "/files",
        dest_subdir: str = "files",
        fuso: str | None = None,
    ) -> None:
        self._sandbox = sandbox
        self._store_mount = store_mount.rstrip("/")
        self._dest_subdir = dest_subdir.strip("/")
        #: Fuso do usuário: o perfil mostra a janela das datas no horário dele.
        self._fuso = fuso

    async def stage(self, entry: StoredFile, blob: Path, *, name: str) -> dict[str, Any]:
        # Path do blob na ótica do SANDBOX (não a do core).
        sha = entry.sha256
        src = f"{self._store_mount}/blobs/{sha[:2]}/{sha}"
        dest_dir = f"{self._sandbox.workspace_root}/{self._dest_subdir}"
        dest = f"{dest_dir}/{name}"
        command = f"mkdir -p {shlex.quote(dest_dir)} && cp {shlex.quote(src)} {shlex.quote(dest)}"
        # 300s: um blob de até 500 MB (NEO_FILES_MAX_FILE_MB) em disco lento da VPS.
        result = await self._sandbox.run(command, timeout=300)
        if result.exit_code != 0:
            stderr = (result.stderr or "").strip()[:300]
            raise RuntimeError(
                f"falha ao materializar '{entry.name}' no sandbox (exit {result.exit_code}): {stderr}"
            )
        logger.info("[files] staged %s → %s", entry.id, dest)
        note = (
            f"Arquivo disponível em {dest} dentro do SEU sandbox. Manipule com "
            "neo_bash (ex.: wc -l, python). O conteúdo não passou pelo contexto."
        )
        perfil = await self._perfil_da_tabela(dest) if e_tabela(entry, name) else None
        if perfil:
            note += (
                "\n\nPERFIL DA TABELA (calculado pelo sistema sobre o arquivo; as linhas "
                "não passaram pelo contexto). Para qualquer conta, use o `agrupar` "
                "abaixo em vez de pandas avulso ou de ler linhas:\n" + perfil
            )
        return {"path": dest, "note": note}

    async def stage_many(
        self, itens: list[tuple[StoredFile, str]]
    ) -> tuple[list[tuple[StoredFile, str]], list[tuple[StoredFile, str]], str]:
        """(prontos com o caminho, falhas com o motivo, nota). Uma ida só ao sandbox."""
        dest_dir = f"{self._sandbox.workspace_root}/{self._dest_subdir}"
        linhas = [f"mkdir -p {shlex.quote(dest_dir)}"]
        for i, (entry, name) in enumerate(itens):
            src = f"{self._store_mount}/blobs/{entry.sha256[:2]}/{entry.sha256}"
            linhas.append(f"cp {shlex.quote(src)} {shlex.quote(f'{dest_dir}/{name}')} || echo {_MARCA_DE_FALHA}{i}")
        result = await self._sandbox.run("\n".join(linhas), timeout=300)
        ruins = {
            int(linha[len(_MARCA_DE_FALHA):]) for linha in (result.stdout or "").split()
            if linha.startswith(_MARCA_DE_FALHA) and linha[len(_MARCA_DE_FALHA):].isdigit()
        }
        if result.exit_code != 0:
            ruins = set(range(len(itens)))
        motivo = (result.stderr or "").strip()[:200] or "a cópia falhou"
        prontos = [(entry, f"{dest_dir}/{name}") for i, (entry, name) in enumerate(itens) if i not in ruins]
        falhas = [(entry, motivo) for i, (entry, _) in enumerate(itens) if i in ruins]
        logger.info("[files] staged %d de %d → %s", len(prontos), len(itens), dest_dir)
        nota = (
            f"{len(prontos)} de {len(itens)} arquivos em {dest_dir}/ dentro do SEU sandbox. Processe todos num "
            "script só, com neo_bash. O conteúdo não passou pelo contexto."
        )
        tabelas = [path for entry, path in prontos if e_tabela(entry, path)]
        for path in tabelas[:_PERFIS_NO_LOTE]:
            perfil = await self._perfil_da_tabela(path)
            if perfil:
                nota += f"\n\nPERFIL DE {path} (calculado pelo sistema sobre o arquivo):\n{perfil}"
        if len(tabelas) > _PERFIS_NO_LOTE:
            nota += "\n\nAs outras tabelas vieram sem perfil: peça uma de cada vez com file_id se precisar dele."
        return prontos, falhas, nota

    async def _perfil_da_tabela(self, dest: str) -> str | None:
        """Roda ``tabela.py perfil`` no sandbox. Nunca levanta: sem perfil, o stage vale igual.

        É o reconhecimento que o cérebro fazia à mão numa rodada (``head`` + pandas),
        mas com o que ele errava decidido em código: o fuso provado no arquivo e de
        quando a quando vão as datas (session-8dd37b6c).
        """
        try:
            from shared.ajustes import ajustes

            cfg = ajustes().tabela
        except Exception as exc:  # noqa: BLE001 — ajustes sem a seção: segue sem perfil
            logger.warning("[files] ajustes de tabela indisponíveis: %s", exc)
            return None
        if not cfg.perfil_ao_materializar:
            return None
        command = (
            f"python3 {_TABELA} perfil {shlex.quote(dest)} "
            f"--tempo-max {cfg.perfil_tempo_max_s:g} --max-chars {cfg.perfil_max_chars}"
        )
        if self._fuso:
            command += f" --fuso {shlex.quote(self._fuso)}"
        try:
            result = await self._sandbox.run(command, timeout=int(cfg.perfil_tempo_max_s) + 15)
        except Exception as exc:  # noqa: BLE001 — perfil é extra
            logger.warning("[files] perfil da tabela falhou (%s): %s", dest, exc)
            return None
        if result.exit_code != 0:
            logger.warning(
                "[files] perfil da tabela saiu %s (%s): %.200s",
                result.exit_code, dest, (result.stderr or "").strip(),
            )
            return None
        texto = (result.stdout or "").strip()
        return texto[: cfg.perfil_max_chars + 400] or None
