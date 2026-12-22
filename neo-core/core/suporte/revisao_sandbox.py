"""G7 F2 — o C4 no sandbox: a prova de que o teste novo pega o bug, sem modelo.

C4 do NORMAS.md: "correção de bug vem com teste que falha sem a correção e passa com
ela". Aqui isso é MEDIDO, não opinado:

1. as duas árvores (``main`` e o ``head`` do PR) são baixadas pelo sandbox de uma URL
   assinada e temporária do GitHub — o TOKEN nunca entra no sandbox (repositório privado);
2. ``npm ci`` uma vez (``--ignore-scripts``: nada de script de dependência); a main
   reaproveita o ``node_modules`` quando o ``package-lock.json`` é o mesmo (o S3 já
   barra PR que o muda);
3. os testes novos do PR (arquivos de teste adicionados ou alterados) são copiados para a
   árvore da main e rodados: TÊM de falhar; na árvore do PR TÊM de passar; e a suíte
   inteira do PR roda por último, como evidência do P2 (outras regras intactas);
4. a pasta é apagada no fim, aconteça o que acontecer.

Os comandos são FIXOS aqui, em código. O único texto que vem de fora é o nome dos arquivos
de teste do PR, e só entra depois de passar por uma lista de caracteres seguros e por
``shlex.quote``. Nenhum ``neo_bash`` dirigido por modelo.

Não conseguir provar (rede, npm, prazo) NÃO é reprovar: o item sai ``nao_medido``, com o
motivo, e o chamado decide o que fazer.
"""

from __future__ import annotations

import logging
import re
import shlex
from dataclasses import dataclass
from typing import Any, Protocol

from core.suporte.conferencia import FALHOU, NAO_MEDIDO, OK, Item
from core.suporte.github import GithubIndisponivel, GithubLeitura, PRVisto

logger = logging.getLogger(__name__)

_SEGURO = re.compile(r"^[A-Za-z0-9._@/+-]+$")
_CACHE_NPM = "/workspace/.cache/npm"
_RABO = 1400  # quanto da saída do vitest fica no detalhe


class Sandbox(Protocol):
    async def run(self, command: str, *, cwd: str | None = None, timeout: int | None = None, env: dict[str, str] | None = None) -> Any: ...


@dataclass(frozen=True)
class ProvaC4:
    testes: list[str]
    falhou_na_main: bool
    passou_no_pr: bool
    suite_completa_ok: bool | None  # None = não rodou
    saida_main: str
    saida_pr: str


def arquivos_de_teste_novos(pr: PRVisto, sufixos: tuple[str, ...]) -> list[str]:
    """Arquivos de teste adicionados ou alterados (os apagados não contam)."""
    return [a for a in pr.arquivos if a not in pr.removidos and a.endswith(sufixos)]


def _rabo(texto: str, n: int = _RABO) -> str:
    texto = (texto or "").strip()
    return texto if len(texto) <= n else "…" + texto[-n:]


async def _rodar(sb: Sandbox, comando: str, cwd: str, timeout: int) -> Any:
    return await sb.run(comando, cwd=cwd, timeout=timeout, env={"CI": "1", "npm_config_update_notifier": "false"})


def _saida(r: Any) -> str:
    return (getattr(r, "stdout", "") or "") + ("\n" + r.stderr if getattr(r, "stderr", "") else "")


async def provar_c4(
    pr: PRVisto, leitura: GithubLeitura, sandbox: Sandbox, *,
    sufixos: tuple[str, ...], pasta: str = "/workspace/revisao", timeout_s: int = 300,
) -> Item:
    """O item C4 da conferência. Nunca levanta: o que não deu para provar vira ``nao_medido``."""
    testes = arquivos_de_teste_novos(pr, sufixos)
    if not testes:
        return Item("C4", FALHOU, "correção de bug sem teste novo: o C4 exige um teste que falhe na main e passe no PR")
    estranhos = [t for t in testes if not _SEGURO.match(t) or ".." in t.split("/") or t.startswith("/")]
    if estranhos:
        return Item("C4", NAO_MEDIDO, f"nome de arquivo de teste fora do padrão seguro ({len(estranhos)}); não rodei nada")
    if not re.fullmatch(r"[0-9a-f]{40}", pr.head_sha) or not re.fullmatch(r"[0-9a-f]{40}", pr.base_sha):
        return Item("C4", NAO_MEDIDO, "o PR veio sem sha de base ou de head")

    raiz = f"{pasta.rstrip('/')}/{pr.numero}-{pr.head_sha[:8]}"
    q = shlex.quote
    try:
        prova = await _provar(pr, leitura, sandbox, raiz, testes, timeout_s)
    except _NaoMedido as exc:
        return Item("C4", NAO_MEDIDO, str(exc))
    except GithubIndisponivel as exc:
        return Item("C4", NAO_MEDIDO, f"não consegui o código do PR: {exc}")
    except Exception as exc:  # noqa: BLE001 — a prova não pode derrubar a revisão
        logger.warning("[Revisao] C4 no sandbox falhou: %s", exc, exc_info=True)
        return Item("C4", NAO_MEDIDO, f"o sandbox falhou ({type(exc).__name__}): {str(exc)[:160]}")
    finally:
        try:
            await sandbox.run(f"rm -rf {q(raiz)}", timeout=60)
        except Exception:  # noqa: BLE001
            logger.warning("[Revisao] não consegui apagar %s", raiz)

    nomes = ", ".join(testes)
    if prova.falhou_na_main and prova.passou_no_pr:
        extra = "" if prova.suite_completa_ok in (None, True) else " · MAS a suíte completa do PR falhou (P2)"
        return Item("C4", FALHOU if prova.suite_completa_ok is False else OK,
                    f"{nomes}: falhou na main e passou no PR{extra}" + (f"\n{_rabo(prova.saida_pr)}" if extra else ""))
    if not prova.falhou_na_main:
        return Item("C4", FALHOU, f"{nomes}: o teste novo PASSA na main, então não prova a correção\n{_rabo(prova.saida_main)}")
    return Item("C4", FALHOU, f"{nomes}: o teste novo não passa no PR\n{_rabo(prova.saida_pr)}")


class _NaoMedido(Exception):
    pass


async def _provar(pr: PRVisto, leitura: GithubLeitura, sb: Sandbox, raiz: str, testes: list[str], t: int) -> ProvaC4:
    q = shlex.quote
    url_pr = await leitura.url_do_tarball(pr.head_sha)
    url_main = await leitura.url_do_tarball(pr.base_sha)

    for nome, url in (("pr", url_pr), ("main", url_main)):
        r = await _rodar(
            sb,
            f"mkdir -p {q(raiz)}/{nome} && curl -fsSL -m 120 -o {q(raiz)}/{nome}.tgz {q(url)} "
            f"&& tar xzf {q(raiz)}/{nome}.tgz -C {q(raiz)}/{nome} --strip-components=1",
            "/workspace", t,
        )
        if r.exit_code != 0:
            raise _NaoMedido(f"não consegui baixar o código ({nome}): {_rabo(_saida(r), 200)}")

    npm = f"npm ci --ignore-scripts --no-audit --no-fund --prefer-offline --cache {q(_CACHE_NPM)}"
    r = await _rodar(sb, npm, f"{raiz}/pr", t)
    if r.exit_code != 0:
        raise _NaoMedido(f"npm ci falhou no PR{' (prazo)' if getattr(r, 'timed_out', False) else ''}: {_rabo(_saida(r), 300)}")

    # A main reaproveita o node_modules quando o lock é o mesmo; senão instala o dela.
    mesmo_lock = await _rodar(sb, f"cmp -s {q(raiz)}/main/package-lock.json {q(raiz)}/pr/package-lock.json", "/workspace", 30)
    if mesmo_lock.exit_code == 0:
        r = await _rodar(sb, f"cp -a {q(raiz)}/pr/node_modules {q(raiz)}/main/node_modules", "/workspace", t)
    else:
        r = await _rodar(sb, npm, f"{raiz}/main", t)
    if r.exit_code != 0:
        raise _NaoMedido(f"não montei o node_modules da main: {_rabo(_saida(r), 300)}")

    # Os testes do PR em cima da árvore da main.
    for arq in testes:
        pasta = arq.rsplit("/", 1)[0] if "/" in arq else "."
        r = await _rodar(sb, f"mkdir -p {q(raiz)}/main/{q(pasta)} && cp {q(raiz)}/pr/{q(arq)} {q(raiz)}/main/{q(arq)}", "/workspace", 30)
        if r.exit_code != 0:
            raise _NaoMedido(f"não copiei {arq} para a árvore da main: {_rabo(_saida(r), 200)}")

    alvo = " ".join(q(a) for a in testes)
    vitest = f"npx --no-install vitest run {alvo}"
    na_main = await _rodar(sb, vitest, f"{raiz}/main", t)
    if getattr(na_main, "timed_out", False):
        raise _NaoMedido("o vitest estourou o prazo na main")
    no_pr = await _rodar(sb, vitest, f"{raiz}/pr", t)
    if getattr(no_pr, "timed_out", False):
        raise _NaoMedido("o vitest estourou o prazo no PR")
    # 126/127/137 = o vitest nem rodou (não achado, sem permissão, morto): não é teste falhando.
    for onde, r in (("main", na_main), ("PR", no_pr)):
        if r.exit_code in (126, 127, 137):
            raise _NaoMedido(f"o vitest não rodou na árvore da {onde} (código {r.exit_code}): {_rabo(_saida(r), 200)}")

    suite = None
    if no_pr.exit_code == 0:
        completa = await _rodar(sb, "npm test --silent", f"{raiz}/pr", t)
        suite = None if getattr(completa, "timed_out", False) else completa.exit_code == 0

    return ProvaC4(
        testes=testes,
        falhou_na_main=na_main.exit_code != 0,
        passou_no_pr=no_pr.exit_code == 0,
        suite_completa_ok=suite,
        saida_main=_saida(na_main),
        saida_pr=_saida(no_pr),
    )
