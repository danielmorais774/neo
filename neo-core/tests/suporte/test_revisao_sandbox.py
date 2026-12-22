"""G7 F2 — o C4 no sandbox, com um sandbox de mentira que responde por comando."""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path

import httpx
import pytest

from core.suporte.conferencia import FALHOU, NAO_MEDIDO, OK
from core.suporte.github import GithubIndisponivel, GithubLeitura, PRVisto
from core.suporte.revisao_sandbox import provar_c4, arquivos_de_teste_novos

FIX = json.loads((Path(__file__).parent / "fixtures" / "pr4.json").read_text())
REMOTO = "github.com/danielmorais774/forno-azul-demo"
SUF = (".test.ts", ".spec.ts")
URL = "https://codeload.github.com/x/y/legacy.tar.gz/abc?token=ASSINADO"
TOKEN = "ghp_SEGREDO_DO_DANIEL"


def _pr() -> PRVisto:
    return PRVisto.de_respostas(FIX["pr"], FIX["files"], FIX["commits"], FIX["runs"], FIX["diff"])


@dataclass
class R:
    exit_code: int = 0
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False


class Sb:
    """Responde por trecho do comando. ``regras``: [(trecho, R)] — a primeira que casa."""

    def __init__(self, regras=()):
        self.regras, self.comandos = list(regras), []

    async def run(self, command, *, cwd=None, timeout=None, env=None):
        self.comandos.append((command, cwd))
        for trecho, r in self.regras:
            if trecho in command:
                return r
        return R()


class Leitura(GithubLeitura):
    def __init__(self, falha=False):
        super().__init__(TOKEN, REMOTO)
        self.falha = falha

    async def url_do_tarball(self, sha):
        if self.falha:
            raise GithubIndisponivel("sem acesso")
        return URL


def _rodar(pr, sb, leitura=None):
    return provar_c4(pr, leitura or Leitura(), sb, sufixos=SUF, pasta="/workspace/revisao", timeout_s=60)


def test_so_conta_teste_adicionado_ou_alterado():
    pr = replace(_pr(), arquivos=["a.test.ts", "b.ts", "c.spec.ts", "src/x.test.ts"], removidos=["c.spec.ts"])
    assert arquivos_de_teste_novos(pr, SUF) == ["a.test.ts", "src/x.test.ts"]


@pytest.mark.asyncio
async def test_pr4_falha_na_main_passa_no_pr_e_limpa_a_pasta():
    sb = Sb([("cmp -s", R(exit_code=0)), ("vitest run", R(exit_code=0)), ("/main", R())])
    # o vitest da main falha; o do PR passa: casa pelo cwd, que está no comando `cd`? usamos cwd.
    async def run(command, *, cwd=None, timeout=None, env=None):
        sb.comandos.append((command, cwd))
        if "vitest run" in command:
            return R(exit_code=1, stdout="Tests  1 failed | 8 passed") if cwd.endswith("/main") else R(exit_code=0)
        return R()
    sb.run = run
    item = await _rodar(_pr(), sb)
    assert item.status == OK and "falhou na main e passou no PR" in item.detalhe
    cmds = [c for c, _ in sb.comandos]
    assert cmds[-1].startswith("rm -rf") and f"{_pr().numero}-{_pr().head_sha[:8]}" in cmds[-1]
    assert any("npm test" in c for c in cmds)  # a suíte completa do PR (P2)
    assert any("--ignore-scripts" in c for c in cmds)
    # o token nunca chega ao sandbox; a URL assinada, sim
    assert not any(TOKEN in c for c in cmds) and any(URL in c for c in cmds)


def _sb_main_passa_pr_roda(exit_main, exit_pr, suite=0):
    sb = Sb()

    async def run(command, *, cwd=None, timeout=None, env=None):
        sb.comandos.append((command, cwd))
        if "vitest run" in command:
            return R(exit_code=exit_main if cwd.endswith("/main") else exit_pr, stdout="saida do vitest")
        if "npm test" in command:
            return R(exit_code=suite)
        return R()
    sb.run = run
    return sb


@pytest.mark.asyncio
async def test_teste_que_passa_na_main_nao_prova_nada():
    item = await _rodar(_pr(), _sb_main_passa_pr_roda(0, 0))
    assert item.status == FALHOU and "PASSA na main" in item.detalhe


@pytest.mark.asyncio
async def test_teste_que_nao_passa_no_pr_reprova():
    item = await _rodar(_pr(), _sb_main_passa_pr_roda(1, 1))
    assert item.status == FALHOU and "não passa no PR" in item.detalhe


@pytest.mark.asyncio
async def test_suite_completa_quebrada_reprova_o_p2():
    item = await _rodar(_pr(), _sb_main_passa_pr_roda(1, 0, suite=1))
    assert item.status == FALHOU and "suíte completa" in item.detalhe


@pytest.mark.asyncio
async def test_sem_teste_novo_reprova_sem_tocar_no_sandbox():
    sb = Sb()
    item = await _rodar(replace(_pr(), arquivos=["src/regras/entrega.ts"]), sb)
    assert item.status == FALHOU and "sem teste novo" in item.detalhe and sb.comandos == []


@pytest.mark.asyncio
async def test_nome_de_arquivo_estranho_nao_roda_nada():
    sb = Sb()
    for nome in ("a b.test.ts", "x;rm -rf /.test.ts", "../fora.test.ts", "$(x).test.ts"):
        item = await _rodar(replace(_pr(), arquivos=[nome]), sb)
        assert item.status == NAO_MEDIDO
    assert sb.comandos == []


@pytest.mark.asyncio
@pytest.mark.parametrize("quebra", ["curl", "npm ci", "cp -a", "mkdir -p"])
async def test_falha_de_infra_vira_nao_medido_e_ainda_limpa(quebra):
    sb = Sb([("rm -rf", R()), (quebra, R(exit_code=1, stderr="deu ruim"))])
    item = await _rodar(_pr(), sb)
    assert item.status == NAO_MEDIDO
    assert sb.comandos[-1][0].startswith("rm -rf")


@pytest.mark.asyncio
async def test_vitest_que_nem_rodou_nao_conta_como_teste_falhando():
    item = await _rodar(_pr(), _sb_main_passa_pr_roda(127, 0))
    assert item.status == NAO_MEDIDO and "não rodou" in item.detalhe


@pytest.mark.asyncio
async def test_prazo_estourado_e_github_fora_viram_nao_medido():
    sb = Sb([("vitest run", R(exit_code=137, timed_out=True))])
    assert (await _rodar(_pr(), sb)).status == NAO_MEDIDO
    assert (await _rodar(_pr(), Sb(), Leitura(falha=True))).status == NAO_MEDIDO


@pytest.mark.asyncio
async def test_excecao_do_sandbox_nao_derruba_a_revisao():
    class Quebrado:
        n = 0

        async def run(self, *a, **k):
            self.n += 1
            raise RuntimeError("container parado")
    item = await _rodar(_pr(), Quebrado())
    assert item.status == NAO_MEDIDO and "RuntimeError" in item.detalhe


# ── a URL do tarball ─────────────────────────────────────────────────────

def _cli(location, status=302):
    return httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(status, headers={"location": location})))


@pytest.mark.asyncio
async def test_url_do_tarball_so_aceita_codeload_https():
    sha = "a" * 40
    async with _cli(URL) as http:
        assert await GithubLeitura("t", REMOTO, http=http).url_do_tarball(sha) == URL
    for ruim in ("https://evil.test/x", "http://codeload.github.com/x", "https://codeload.github.com.evil.test/x"):
        async with _cli(ruim) as http:
            with pytest.raises(GithubIndisponivel):
                await GithubLeitura("t", REMOTO, http=http).url_do_tarball(sha)
    async with _cli("", status=200) as http:
        with pytest.raises(GithubIndisponivel):
            await GithubLeitura("t", REMOTO, http=http).url_do_tarball(sha)
    with pytest.raises(GithubIndisponivel):
        await GithubLeitura("t", REMOTO).url_do_tarball("main; rm -rf /")
