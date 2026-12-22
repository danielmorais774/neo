"""F10 — conector de código público: repositório oficial, versão exata, trecho e versões.

Sem rede: o HTTP (PyPI, npm, GitHub) é gravado; os scripts do sandbox rodam DE VERDADE
contra um repositório git local (o ``git grep -E`` daqui é o mesmo ERE do sandbox).
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest

from core.conectores import codigo as c
from core.conectores import codigo_tool as ct
from core.conectores import tools as T
from shared.ajustes import Conectores

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="sem git")


# ── repositório ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "texto,esperado",
    [
        ("git+https://github.com/expressjs/express.git", ("github.com", "expressjs/express")),
        ("https://github.com/fastapi/fastapi/tree/master/docs", ("github.com", "fastapi/fastapi")),
        ("github:sindresorhus/got", ("github.com", "sindresorhus/got")),
        ("fastapi/fastapi", ("github.com", "fastapi/fastapi")),
        ("git@github.com:psf/requests.git", ("github.com", "psf/requests")),
        ("https://gitlab.com/gitlab-org/gitlab-runner", ("gitlab.com", "gitlab-org/gitlab-runner")),
        ("https://bitbucket.org/a/b", None),
        ("https://fastapi.tiangolo.com/", None),
        ("", None),
    ],
)
def test_repo_de(texto, esperado):
    r = c.repo_de(texto)
    assert (r.host, r.caminho) == esperado if esperado else r is None


def test_repo_do_pypi_prefere_o_codigo_a_documentacao():
    info = {"project_urls": {"Documentation": "https://x.dev", "Source Code": "https://github.com/a/b"}}
    assert c.repo_do_pypi(info).caminho == "a/b"
    assert c.repo_do_pypi({"project_urls": {}, "home_page": "https://github.com/c/d"}).caminho == "c/d"
    assert c.repo_do_pypi({"project_urls": {"Docs": "https://x.dev"}}) is None


# ── referência ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "versao,pacote,tags,heads,esperado",
    [
        ("0.115.0", "fastapi", ["0.114.2", "0.115.0"], [], "0.115.0"),
        ("1.2.3", None, ["v1.2.2", "v1.2.3"], [], "v1.2.3"),
        ("v1.2.3", None, ["1.2.3"], [], "1.2.3"),
        ("4.0.0", "@scope/pkg", ["pkg@4.0.0", "@scope/pkg@3.0.0"], [], "pkg@4.0.0"),
        ("2.0", "requests", ["REQUESTS-2.0"], [], "REQUESTS-2.0"),
        ("next", None, ["1.0.0"], ["main", "next"], "next"),
    ],
)
def test_escolher_ref(versao, pacote, tags, heads, esperado):
    ref, _ = c.escolher_ref(versao, pacote, tags, heads, "main")
    assert ref == esperado


def test_sem_versao_le_a_branch_padrao_e_diz():
    ref, como = c.escolher_ref(None, None, ["1.0"], ["main"], "main")
    assert ref == "main" and "nenhuma versão pedida" in como


def test_versao_inexistente_nao_cai_na_branch_padrao():
    tags = ["0.113.0", "0.114.0", "0.115.0", "0.116.0", "0.117.0", "0.118.0", "0.119.0"]
    ref, como = c.escolher_ref("0.115.5", "fastapi", tags, ["master"], "master")
    assert ref is None and "0.115.5" in como
    assert c.tags_vizinhas("0.115.5", tags) == ["0.113.0", "0.114.0", "0.115.0", "0.116.0", "0.117.0", "0.118.0"]


def test_ref_com_caractere_de_opcao_ou_subida_e_recusada():
    assert not c.ref_valida("--upload-pack=x")
    assert not c.ref_valida("a..b")
    assert not c.ref_valida("v1;rm")
    assert c.ref_valida("release/1.2")


@pytest.mark.parametrize(
    "versao,previa",
    [
        ("1.2.0", False), ("v4.4.1", False), ("1.2.0.post1", False), ("2.0.0+build.5", False),
        ("1.2.0rc1", True), ("2.0.0-beta.1", True), ("3.0.0-0", True), ("0.116.0a1", True),
        ("v5.0.0-next.3", True), ("1.0.0.dev4", True), ("4.0.0-M2", True), ("2.1.0-lts", False),
    ],
)
def test_eh_previa(versao, previa):
    assert c.eh_previa(versao) is previa


def test_flag_prerelease_do_github_vence_o_nome():
    assert c.eh_previa("v2.0.0", True)


# ── versões: a atual é a MAIOR, não a mais recente ────────────────────────────


def _v(versao, data, previa=None):
    return {"versao": versao, "data": data, "previa": c.eh_previa(versao) if previa is None else previa}


def test_patch_da_linha_antiga_publicado_depois_nao_vira_a_versao_atual():
    lista = [_v("v4.3.9", "2026-11-20"), _v("v4.4.1", "2026-11-16"), _v("v4.4.0", "2026-10-19")]
    est, prev = ct.resumo_versoes(lista)
    assert est["versao"] == "v4.4.1" and prev is None


def test_versoes_do_mesmo_dia_desempatam_pela_versao():
    est, _ = ct.resumo_versoes([_v("0.164.0", "2026-11-18"), _v("0.165.0", "2026-11-18")])
    assert est["versao"] == "0.165.0"


def test_previa_so_aparece_se_for_maior_que_a_estavel():
    est, prev = ct.resumo_versoes([_v("2.0.0rc1", "2026-11-01"), _v("1.9.0", "2026-11-10")])
    assert (est["versao"], prev["versao"]) == ("1.9.0", "2.0.0rc1")
    _, prev = ct.resumo_versoes([_v("1.9.0rc2", "2026-10-01"), _v("1.9.0", "2026-11-10")])
    assert prev is None


def test_releases_do_atom():
    xml = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
    <entry><updated>2026-11-16T10:00:00Z</updated><link rel="alternate" href="https://github.com/r/s/releases/tag/v4.4.1"/><title>RabbitMQ 4.4.1</title></entry>
    <entry><updated>2026-11-01T10:00:00Z</updated><link rel="alternate" href="https://github.com/r/s/releases/tag/v4.5.0-beta.1"/><title>4.5.0 beta 1</title></entry>
    </feed>"""
    r = c.releases_do_atom(xml)
    assert [(x["versao"], x["data"], x["previa"]) for x in r] == [
        ("v4.4.1", "2026-11-16", False), ("v4.5.0-beta.1", "2026-11-01", True)
    ]


# ── definição: ordem e fim do bloco ──────────────────────────────────────────


def test_simbolo_qualificado_e_invalido():
    assert c.simbolo_partes("APIRouter.include_router") == ("include_router", "APIRouter")
    assert c.simbolo_partes("tokio::spawn") == ("spawn", "tokio")
    with pytest.raises(ValueError):
        c.simbolo_partes("rm -rf")


def test_codigo_de_producao_antes_de_teste_e_importacao_por_ultimo():
    achados = [
        c.Achado("tests/test_x.py", 3, "def Depends():"),
        c.Achado("lib/app.js", 1, "var Depends = require('./dep')"),
        c.Achado("fastapi/params.py", 760, "class Depends:"),
        c.Achado("docs_src/a.py", 1, "def Depends():"),
    ]
    ordem = [a.arquivo for a in c.ordenar(achados, pacote="fastapi")]
    assert ordem[0] == "fastapi/params.py"
    assert ordem.index("lib/app.js") > 0
    assert {"tests/test_x.py", "docs_src/a.py"} == set(ordem[-2:]) or ordem[-1] == "lib/app.js"
    imp = next(a for a in achados if a.arquivo == "lib/app.js")
    assert imp.tipo == "importação" and imp.importa_de == "./dep"


def test_arquivo_da_classe_pedida_vence():
    achados = [c.Achado("fastapi/applications.py", 1, "    def include_router("),
               c.Achado("fastapi/routing.py", 9, "    def include_router(")]
    ordem = c.ordenar(achados, pacote="fastapi", qualificador_em={"fastapi/routing.py"})
    assert ordem[0].arquivo == "fastapi/routing.py"


def test_candidatos_do_import():
    assert c.candidatos_do_import("lib/express.js", "./router")[:3] == ["lib/router", "lib/router.js", "lib/router.ts"]
    assert "lib/router/index.js" in c.candidatos_do_import("lib/express.js", "./router")
    assert c.candidatos_do_import("lib/a.js", "lodash") == []
    assert c.candidatos_do_import("a.js", "../../fora") == []


_PY_DEPENDS = '''def Depends(  # noqa: N802
    dependency: Annotated[
        Optional[Callable[..., Any]],
        Doc(
            """
            [FastAPI docs for Dependencies](https://fastapi.tiangolo.com/tutorial/dependencies/#x)
            Don't call it (yet.
            """
        ),
    ] = None,
) -> Any:
    """
Docstring sem indentação.
    """
    return params.Depends(dependency=dependency)


def Security():
    pass'''


def test_fim_do_bloco_python_com_docstring_url_com_cerquilha_e_assinatura_longa():
    linhas = _PY_DEPENDS.splitlines()
    n, cortado = c.fim_do_bloco("fastapi/param_functions.py", linhas, 80)
    assert linhas[n - 1].strip().startswith("return params.Depends") and not cortado


def test_fim_do_bloco_metodo_python_indentado():
    linhas = ["    def a(self):", "        x = 1", "", "        return x", "", "    def b(self):"]
    assert c.fim_do_bloco("m.py", linhas, 80) == (4, False)


def test_fim_do_bloco_js_com_chave_em_string_url_e_comentario():
    linhas = [
        "var proto = module.exports = function(options) {",
        "  var s = '}'; // fecha }",
        "  /* um } dentro",
        "     do comentário } */",
        "  var u = \"http://x/{a}\";",
        "  return `template ${'}'}`;",
        "};",
        "proto.x = 1;",
    ]
    assert c.fim_do_bloco("lib/router/index.js", linhas, 80) == (7, False)


def test_fim_do_bloco_uma_linha_e_teto():
    assert c.fim_do_bloco("a.js", ["const X = 5;", "const Y = 6;"], 80) == (1, False)
    longo = ["def f():"] + ["    x = 1"] * 100
    assert c.fim_do_bloco("a.py", longo, 10) == (10, True)


def test_permalink_usa_o_sha():
    sha = "4" * 40
    assert c.permalink(c.Repo("github.com", "a/b"), sha, "x/y.py", 10, 20) == f"https://github.com/a/b/blob/{sha}/x/y.py#L10-L20"
    assert c.permalink(c.Repo("gitlab.com", "a/b"), sha, "y.py", 3, 3) == f"https://gitlab.com/a/b/-/blob/{sha}/y.py#L3"


# ── os padrões ERE no git grep de verdade ──────────────────────────────────────


def _git(cwd, *a):
    subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repo_local(tmp_path: Path) -> Path:
    """Repositório com a definição em várias linguagens, um teste, uma importação e duas tags."""
    r = tmp_path / "origem"
    (r / "pkg").mkdir(parents=True)
    (r / "tests").mkdir()
    (r / "lib" / "router").mkdir(parents=True)
    (r / "pkg" / "params.py").write_text("class Depends:\n    pass\n\n\nasync def Depends2():\n    pass\n")
    (r / "pkg" / "funcs.py").write_text("def Depends(  # noqa\n    x=1,\n) -> int:\n    return x\n\n\ndef outra():\n    pass\n")
    (r / "tests" / "test_dep.py").write_text("def Depends():\n    pass\n")
    (r / "main.go").write_text("package main\n\nfunc (s *Srv) Depends(x int) {\n}\n\ntype Depends struct{}\n")
    (r / "lib.rs").write_text("pub fn Depends<T>(x: T) {\n}\n")
    (r / "lib" / "express.js").write_text("var Router = require('./router');\n")
    (r / "lib" / "router" / "index.js").write_text("// cabeçalho\nvar proto = module.exports = function(options) {\n  return 1;\n};\n")
    (r / "README.md").write_text("def Depends(): exemplo na doc\n")
    _git(r, "init", "-q", "-b", "main")
    _git(r, "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
    _git(r, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "v1")
    _git(r, "tag", "v1.0.0")
    (r / "pkg" / "funcs.py").write_text("# Depends saiu desta versão\n")
    _git(r, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-am", "v2")
    _git(r, "tag", "v2.0.0")
    return r


def test_padroes_acham_definicoes_e_nao_o_readme(repo_local):
    args = ["git", "grep", "-n", "-I", "-E"]
    for rx in c.padroes_definicao("Depends"):
        args += ["-e", rx]
    out = subprocess.run([*args, "v1.0.0", "--", ".", ":(exclude)*.md"], cwd=repo_local, capture_output=True, text=True).stdout
    achou = {ln.split(":")[1] for ln in out.splitlines()}
    assert {"pkg/params.py", "pkg/funcs.py", "tests/test_dep.py", "main.go", "lib.rs"} <= achou
    assert "README.md" not in achou
    assert not any("Depends2" in ln for ln in out.splitlines())  # \b do nome, sem \b do ERE


# ── a tool de ponta a ponta (sandbox local, HTTP gravado) ──────────────────────


class _R:
    def __init__(self, p):
        self.stdout, self.stderr, self.exit_code, self.timed_out = p.stdout, p.stderr, p.returncode, False


class _SandboxLocal:
    def __init__(self, raiz: Path):
        self.workspace_root = str(raiz)
        self.comandos: list[str] = []

    async def run(self, cmd, timeout=None, **kw):
        self.comandos.append(cmd)
        p = await asyncio.to_thread(subprocess.run, ["bash", "-c", cmd], capture_output=True, text=True, timeout=timeout)
        return _R(p)


def _http(monkeypatch, respostas: dict[str, object]):
    def handler(req: httpx.Request) -> httpx.Response:
        for trecho, corpo in respostas.items():
            if trecho in str(req.url):
                return httpx.Response(corpo) if isinstance(corpo, int) else httpx.Response(200, json=corpo)
        return httpx.Response(404)

    real = httpx.AsyncClient
    monkeypatch.setattr(ct.httpx, "AsyncClient", lambda *a, **kw: real(*a, **{**kw, "transport": httpx.MockTransport(handler)}))


@pytest.fixture
def ambiente(monkeypatch, tmp_path, repo_local):
    """O GitHub responde que ``fork/projeto`` é fork de ``oficial/projeto``; os dois apontam para o repo local."""
    monkeypatch.setattr(c.Repo, "clone_url", property(lambda self: str(repo_local)))
    _http(monkeypatch, {
        "pypi.org/pypi/projeto/json": {"info": {"version": "2.0.0", "project_urls": {"Source": "https://github.com/oficial/projeto"}}, "releases": {}},
        "api.github.com/repos/fork/projeto": {"full_name": "fork/projeto", "fork": True, "default_branch": "main",
                                              "source": {"full_name": "oficial/projeto"}},
        "api.github.com/repos/oficial/projeto": {"full_name": "oficial/projeto", "fork": False, "default_branch": "main"},
    })
    return _SandboxLocal(tmp_path / "ws"), Conectores(codigo=True)


@pytest.mark.asyncio
async def test_trecho_da_tag_pedida_com_permalink_pelo_sha(ambiente, repo_local):
    sb, aj = ambiente
    r = await ct.trecho(sb, {"simbolo": "Depends", "pacote": "projeto", "versao": "1.0.0"}, aj, "t")
    sha = subprocess.run(["git", "rev-parse", "v1.0.0^{commit}"], cwd=repo_local, capture_output=True, text=True).stdout.strip()
    assert r["ok"] and r["referencia"] == "tag v1.0.0" and r["sha"] == sha
    primeiro = r["trechos"][0]
    assert primeiro["arquivo"].startswith("pkg/") and "test" not in primeiro["arquivo"]
    assert primeiro["permalink"].startswith(f"https://github.com/oficial/projeto/blob/{sha}/")
    funcs = next(t for t in r["trechos"] if t["arquivo"] == "pkg/funcs.py")
    assert funcs["linhas"] == "1-4" and funcs["trecho"].endswith("return x")
    assert "fork" not in r


@pytest.mark.asyncio
async def test_fork_le_o_oficial_e_avisa(ambiente):
    sb, aj = ambiente
    r = await ct.trecho(sb, {"simbolo": "Depends", "repo": "fork/projeto", "versao": "v1.0.0"}, aj, "t")
    assert r["repo"] == "https://github.com/oficial/projeto"
    assert r["fork"]["lido"] == "oficial/projeto" and "FORK" in r["fork"]["aviso"]
    r = await ct.trecho(sb, {"simbolo": "Depends", "repo": "fork/projeto", "versao": "v1.0.0", "usar_fork": True}, aj, "t")
    assert r["repo"] == "https://github.com/fork/projeto" and r["fork"]["lido"] == "fork/projeto"


@pytest.mark.asyncio
async def test_simbolo_numa_tag_que_nao_e_a_branch_padrao(ambiente):
    """Na v2.0.0 (e na main) o ``def Depends`` de funcs.py saiu; na v1.0.0 ele existe."""
    sb, aj = ambiente
    v1 = await ct.trecho(sb, {"simbolo": "Depends", "pacote": "projeto", "versao": "1.0.0", "caminho": "pkg/funcs.py"}, aj, "t")
    v2 = await ct.trecho(sb, {"simbolo": "Depends", "pacote": "projeto", "versao": "2.0.0", "caminho": "pkg/funcs.py"}, aj, "t")
    assert v1["definicao_achada"] and v1["trechos"][0]["arquivo"] == "pkg/funcs.py"
    assert v2["ok"] and not v2["definicao_achada"]
    assert v2["ocorrencias"] and "não foi achada" in v2["proximo_passo"]


@pytest.mark.asyncio
async def test_versao_que_nao_existe_devolve_vizinhas_e_nao_clona(ambiente):
    sb, aj = ambiente
    r = await ct.trecho(sb, {"simbolo": "Depends", "pacote": "projeto", "versao": "1.5.0"}, aj, "t")
    assert not r["ok"] and r["tags_vizinhas"] == ["v1.0.0", "v2.0.0"] and r["ultima_no_registro"] == "2.0.0"
    assert not any("clone" in cmd for cmd in sb.comandos)


@pytest.mark.asyncio
async def test_sem_versao_le_a_branch_padrao_e_manda_dizer(ambiente):
    sb, aj = ambiente
    r = await ct.trecho(sb, {"simbolo": "Depends", "pacote": "projeto"}, aj, "t")
    assert r["referencia"].startswith("branch padrão") and "branch padrão de hoje" in r["proximo_passo"]


@pytest.mark.asyncio
async def test_importacao_segue_ate_o_que_o_modulo_exporta(ambiente):
    sb, aj = ambiente
    r = await ct.trecho(sb, {"simbolo": "Router", "repo": "oficial/projeto", "versao": "v1.0.0"}, aj, "t")
    t0 = r["trechos"][0]
    assert t0["arquivo"] == "lib/router/index.js" and t0["linhas"] == "2-4" and t0["tipo"] == "export"
    assert "lib/express.js" in t0["observacao"]


@pytest.mark.asyncio
async def test_o_clone_nao_depende_da_busca_de_codigo_do_github(monkeypatch, tmp_path, repo_local):
    """Aceite da F10: busca de código fora do ar (ou sem token) não muda nada."""
    pedidos: list[str] = []
    real = httpx.AsyncClient

    def handler(req):
        pedidos.append(str(req.url))
        if "search/code" in str(req.url):
            return httpx.Response(503)
        return httpx.Response(200, json={"full_name": "oficial/projeto", "fork": False})

    monkeypatch.setattr(ct.httpx, "AsyncClient", lambda *a, **kw: real(*a, **{**kw, "transport": httpx.MockTransport(handler)}))
    monkeypatch.setattr(c.Repo, "clone_url", property(lambda self: str(repo_local)))
    r = await ct.trecho(_SandboxLocal(tmp_path / "ws"), {"simbolo": "Depends", "repo": "oficial/projeto", "versao": "v1.0.0"},
                        Conectores(codigo=True), "t")
    assert r["definicao_achada"]
    assert not any("search" in u for u in pedidos)


@pytest.mark.asyncio
async def test_github_no_limite_segue_sem_conferir_fork_e_diz(monkeypatch, tmp_path, repo_local):
    monkeypatch.setattr(c.Repo, "clone_url", property(lambda self: str(repo_local)))
    _http(monkeypatch, {"api.github.com": 403})
    r = await ct.trecho(_SandboxLocal(tmp_path / "ws"), {"simbolo": "Depends", "repo": "a/b", "versao": "v1.0.0"},
                        Conectores(codigo=True), "t")
    assert r["ok"] and r["fork"] == {"conferido": False, "motivo": "API do GitHub no limite: fork não conferido"}


@pytest.mark.asyncio
async def test_repo_grande_exige_caminho_e_clona_so_a_pasta(monkeypatch, tmp_path, repo_local):
    monkeypatch.setattr(c.Repo, "clone_url", property(lambda self: str(repo_local)))
    _http(monkeypatch, {"api.github.com/repos/big/mono": {"full_name": "big/mono", "fork": False, "size": 5_000_000}})
    sb, aj = _SandboxLocal(tmp_path / "ws"), Conectores(codigo=True, codigo_repo_grande_mb=1500)
    r = await ct.trecho(sb, {"simbolo": "Depends", "repo": "big/mono", "versao": "v1.0.0"}, aj, "t")
    assert not r["ok"] and "grande demais" in r["erro"] and "`caminho`" in r["proximo_passo"]
    r = await ct.trecho(sb, {"simbolo": "Depends", "repo": "big/mono", "versao": "v1.0.0", "caminho": "pkg/funcs.py"}, aj, "t")
    assert r["definicao_achada"] and r["trechos"][0]["arquivo"] == "pkg/funcs.py"
    clone = next((tmp_path / "ws" / "codigo" / "github.com").iterdir())
    assert "~pkg" in clone.name
    assert (clone / "pkg" / "funcs.py").exists() and not (clone / "tests").exists() and not (clone / "lib").exists()


def test_pasta_esparsa():
    assert c.pasta_esparsa("pkg/kubelet") == "pkg/kubelet"
    assert c.pasta_esparsa("pkg/kubelet/kubelet.go") == "pkg/kubelet"
    assert c.pasta_esparsa("main.go") is None
    assert c.pasta_esparsa(None) is None


@pytest.mark.asyncio
async def test_pacote_sem_repositorio_e_entradas_invalidas(monkeypatch, tmp_path):
    _http(monkeypatch, {"pypi.org/pypi/semrepo/json": {"info": {"project_urls": {"Docs": "https://x"}}, "releases": {}}})
    sb, aj = _SandboxLocal(tmp_path), Conectores(codigo=True)
    r = await ct.trecho(sb, {"simbolo": "X", "pacote": "semrepo", "ecossistema": "pypi"}, aj, "t")
    assert not r["ok"] and "não informa o repositório" in r["erro"]
    assert "identificador" in (await ct.trecho(sb, {"simbolo": "$(rm)"}, aj, "t"))["erro"]
    assert "caminho inválido" in (await ct.trecho(sb, {"simbolo": "X", "repo": "a/b", "caminho": "../etc"}, aj, "t"))["erro"]
    assert "sandbox" in (await ct.trecho(None, {"simbolo": "X", "repo": "a/b"}, aj, "t"))["erro"]
    assert not sb.comandos


@pytest.mark.asyncio
async def test_versoes_separa_estavel_e_previa_e_aponta_divergencia(monkeypatch):
    _http(monkeypatch, {
        "pypi.org/pypi/projeto/json": {
            "info": {"version": "2.0.0", "project_urls": {"Source": "https://github.com/oficial/projeto"}},
            "releases": {"1.9.0": [{"upload_time_iso_8601": "2026-10-01T00:00:00Z"}],
                         "2.0.0": [{"upload_time_iso_8601": "2026-11-01T00:00:00Z"}],
                         "2.1.0rc1": [{"upload_time_iso_8601": "2026-11-20T00:00:00Z"}],
                         "1.9.1": [{"upload_time_iso_8601": "2026-11-25T00:00:00Z"}]},
        },
        "api.github.com/repos/oficial/projeto/releases": [
            {"tag_name": "v1.9.1", "published_at": "2026-11-25T00:00:00Z", "prerelease": False, "html_url": "u1"},
            {"tag_name": "v2.1.0", "published_at": "2026-11-20T00:00:00Z", "prerelease": True, "html_url": "u2"},
            {"tag_name": "v2.0.0", "published_at": "2026-11-01T00:00:00Z", "prerelease": False, "html_url": "u3"},
        ],
        "api.github.com/repos/oficial/projeto": {"full_name": "oficial/projeto", "fork": False},
    })
    r = await ct.versoes({"pacote": "projeto"}, Conectores(codigo=True), "t")
    assert r["registro"]["estavel"]["versao"] == "2.0.0"  # não o 1.9.1, publicado depois
    assert r["registro"]["previa_mais_nova"]["versao"] == "2.1.0rc1"
    assert r["releases"]["estavel"]["versao"] == "v2.0.0"
    assert r["releases"]["previa_mais_nova"]["versao"] == "v2.1.0"  # pela flag do GitHub
    assert "divergencia" not in r


# ── flag ──────────────────────────────────────────────────────────────────────


def test_as_tools_de_codigo_so_entram_com_a_flag(monkeypatch):
    monkeypatch.setattr(T, "_aj", lambda: Conectores(codigo=False, openverse=True))
    assert {t.name for t in T.tools_ligadas()} == {"neo_imagem_licenciada"}
    monkeypatch.setattr(T, "_aj", lambda: Conectores(codigo=True))
    assert {t.name for t in T.tools_ligadas()} == {"neo_codigo_trecho", "neo_codigo_versoes"}
