"""De onde a triagem lê o REGRAS.md: a fonte única, direto do repositório.

Sem cópia no Neo: se a regra mudar no repositório, a próxima triagem já lê a
nova. Hoje lê pelo ``raw.githubusercontent.com`` (repositório PÚBLICO). Um
repositório privado devolve 404 aqui, e o erro diz isso em vez de parecer que o
arquivo não existe.
"""

from __future__ import annotations

import hashlib
import re
import time
from typing import Any

import httpx

#: dono/repo do GitHub, sem espaço nem barra extra (nada de montar URL de qualquer coisa).
_REMOTO = re.compile(r"^(?:https?://)?(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", re.I)
_RAMO = re.compile(r"^[\w./-]{1,80}$")
_ARQUIVO = re.compile(r"^[\w./-]{1,120}$")
_TETO_BYTES = 64_000
_VALIDADE_S = 300.0

_cache: dict[str, tuple[float, str]] = {}


class RegrasIndisponiveis(Exception):
    """Não deu para ler as regras; a mensagem diz o que fazer."""


def url_das_regras(remoto: str, branch: str, arquivo: str) -> str:
    achou = _REMOTO.match((remoto or "").strip())
    if not achou:
        raise RegrasIndisponiveis(f"`[suporte] repo_remoto` ('{remoto}') não é github.com/dono/repo.")
    if not _RAMO.match(branch or "") or ".." in branch:
        raise RegrasIndisponiveis(f"branch inválida: '{branch}'.")
    if not _ARQUIVO.match(arquivo or "") or ".." in arquivo or arquivo.startswith("/"):
        raise RegrasIndisponiveis(f"arquivo inválido: '{arquivo}'.")
    dono, repo = achou.groups()
    return f"https://raw.githubusercontent.com/{dono}/{repo}/{branch}/{arquivo}"


async def ler_regras(
    *,
    remoto: str,
    branch: str = "main",
    arquivo: str = "REGRAS.md",
    cliente: httpx.AsyncClient | None = None,
    timeout_s: float = 8.0,
    agora: Any = time.monotonic,
) -> str:
    url = url_das_regras(remoto, branch, arquivo)
    guardado = _cache.get(url)
    if guardado and agora() - guardado[0] < _VALIDADE_S:
        return guardado[1]
    try:
        if cliente is not None:
            resp = await cliente.get(url, timeout=timeout_s)
        else:
            async with httpx.AsyncClient(follow_redirects=False) as http:
                resp = await http.get(url, timeout=timeout_s)
    except httpx.HTTPError as exc:
        raise RegrasIndisponiveis(f"não consegui falar com o GitHub: {exc}") from exc
    if resp.status_code == 404:
        raise RegrasIndisponiveis(
            f"{url} deu 404. Se o repositório for PRIVADO, o raw público não o enxerga: "
            "torne-o público ou dê outra fonte às regras."
        )
    if resp.status_code != 200:
        raise RegrasIndisponiveis(f"{url} respondeu {resp.status_code}.")
    texto = resp.text[:_TETO_BYTES]
    if "R1" not in texto:
        raise RegrasIndisponiveis(f"{url} não parece um REGRAS.md (sem a regra R1).")
    _cache[url] = (agora(), texto)
    return texto


def esquecer_cache() -> None:
    _cache.clear()


async def ler_regras_do_mac(
    *,
    db: Any,
    pasta: str,
    arquivo: str = "REGRAS.md",
    broadcaster: Any = None,
) -> str:
    """O REGRAS.md direto da pasta do repositório no Mac do Daniel.

    Serve a repositório PRIVADO (o raw do GitHub não o enxerga) e lê sempre o
    arquivo de agora, sem cópia no servidor. Pelo canal do desktop (``claude.collect``,
    o mesmo que traz arquivos de texto de uma tarefa): ele só lê dentro da pasta,
    dentro do home e fora das pastas sensíveis.
    """
    if not (pasta or "").strip():
        raise RegrasIndisponiveis("`[suporte] repo_pasta` não está configurada no neo.toml.")
    if not _ARQUIVO.match(arquivo or "") or ".." in arquivo or arquivo.startswith("/"):
        raise RegrasIndisponiveis(f"arquivo inválido: '{arquivo}'.")
    from core.claude_code.corpo import CorpoIndisponivel
    from core.claude_code.corpo_local import CorpoLocal

    if broadcaster is None:
        from core.notifications.device_control import get_device_control_broadcaster

        broadcaster = get_device_control_broadcaster()
    try:
        registros = await db.get_connected_devices(None)
    except Exception as exc:  # noqa: BLE001
        raise RegrasIndisponiveis(f"não consegui listar os computadores do Neo: {exc}") from exc
    macs = [
        r for r in registros
        if str(getattr(r, "os_platform", "") or "").lower() in ("macos", "darwin")
        and broadcaster.is_connected(r.device_id)
    ]
    if not macs:
        raise RegrasIndisponiveis(
            f"o desktop do Neo não está aberto no Mac, e o {arquivo} está lá ({pasta}). Abra o app e tente de novo."
        )
    if len(macs) > 1:
        raise RegrasIndisponiveis("há mais de um Mac conectado; não sei de qual ler as regras.")
    try:
        achados = await CorpoLocal(broadcaster, macs[0].device_id).recolher(pasta, [arquivo])
    except CorpoIndisponivel as exc:
        raise RegrasIndisponiveis(f"o Mac não leu o {arquivo}: {exc}") from exc
    texto = next((str(a.get("conteudo") or "") for a in achados if a.get("conteudo")), "")
    if not texto:
        raise RegrasIndisponiveis(f"o {arquivo} não existe em {pasta} (ou não é texto).")
    if "R1" not in texto:
        raise RegrasIndisponiveis(f"o {arquivo} de {pasta} não parece um REGRAS.md (sem a regra R1).")
    return texto[:_TETO_BYTES]


_INICIO = "===REGRAS-INICIO==="
_FIM = "===REGRAS-FIM==="
_SHA = re.compile(r"sha256[^:\n]*:\s*([0-9a-f]{64})", re.I)


def extrair_regras_do_registro(body: str) -> str:
    """O texto entre os marcadores do registro do Zion, conferido pelo sha256 do cabeçalho.

    O registro é um ESPELHO do arquivo do repositório. Se alguém o editou à mão e o
    hash não bate, a triagem recusa: regra de negócio errada é pior que regra nenhuma.
    """
    texto = str(body or "")
    ini, fim = texto.find(_INICIO), texto.find(_FIM)
    if ini < 0 or fim <= ini:
        raise RegrasIndisponiveis("o registro do Zion não tem os marcadores do REGRAS.md.")
    regras = texto[ini + len(_INICIO) : fim].strip()
    declarado = _SHA.search(texto[:ini])
    if not declarado:
        raise RegrasIndisponiveis("o registro do Zion não declara o sha256 do REGRAS.md.")
    real = hashlib.sha256(regras.encode("utf-8")).hexdigest()
    if real != declarado.group(1).lower():
        raise RegrasIndisponiveis(
            "o texto do registro do Zion não bate com o sha256 declarado (alguém o editou sem "
            "atualizar o hash)."
        )
    if "R1" not in regras:
        raise RegrasIndisponiveis("o registro do Zion não parece um REGRAS.md (sem a regra R1).")
    return regras[:_TETO_BYTES]


async def ler_regras_do_zion(*, registro_id: str, cliente: Any = None) -> str:
    """O REGRAS.md pelo espelho no Zion. Não depende do desktop nem do GitHub."""
    ident = (registro_id or "").strip()
    if not ident:
        raise RegrasIndisponiveis("`[suporte] regras_zion_id` não está configurado no neo.toml.")
    from core.zion.cliente import ClienteZion, ZionIndisponivel, ZionRecusou

    if cliente is None:
        from shared.ajustes import ajustes

        cfg = ajustes().zion
        cliente = ClienteZion(cfg.url, timeout_s=cfg.timeout_s)
    try:
        registro = await cliente.chamar("record_get", {"id": ident, "full": True})
    except (ZionIndisponivel, ZionRecusou) as exc:
        raise RegrasIndisponiveis(f"o Zion não respondeu: {exc}") from exc
    if not isinstance(registro, dict) or "body" not in registro:
        motivo = registro.get("message") if isinstance(registro, dict) else ""
        raise RegrasIndisponiveis(f"o Zion não achou o registro {ident}. {motivo or ''}".strip())
    if registro.get("status") not in (None, "active") or registro.get("superseded_by"):
        raise RegrasIndisponiveis(f"o registro {ident} do Zion foi substituído ou arquivado.")
    return extrair_regras_do_registro(str(registro.get("body") or ""))
