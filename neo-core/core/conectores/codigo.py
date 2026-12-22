"""Código público: o repositório oficial, a versão certa e o trecho com permalink.

F10 do plano de pesquisa (docs/pesquisa-web-implementacao-plan.md). "Onde o FastAPI
implementa Depends na 0.115.0?" respondido por busca devolve o blog de alguém, a
branch padrão de hoje (não a versão pedida) ou um fork. Aqui o caminho é código:

1. **Repositório oficial** pelos metadados do pacote (PyPI ``project_urls``, npm
   ``repository``) ou pelo nome dado. A API do GitHub diz se é **fork** (``fork`` e
   ``source``): o trecho sai do oficial, salvo pedido explícito pelo fork.
2. **Referência**: a versão vira candidatos de tag (``0.115.0``, ``v0.115.0``,
   ``pacote-0.115.0``, ``pacote@0.115.0``…) e o ``git ls-remote`` diz qual existe.
   Versão que não existe devolve as tags vizinhas, nunca a branch padrão calada.
3. **Clone raso** nessa referência, no sandbox; o SHA vem do ``git rev-parse``.
4. **Definição** pelo ``git grep`` (o sandbox não tem ``rg``), com padrões de
   definição por linguagem; a ordem (código de produção antes de teste e doc) e o
   fim do bloco (indentação no Python, chaves no resto) são deste módulo.
5. **Permalink** com o SHA, não com o nome da tag (tag pode ser movida).

A busca de código do GitHub não é usada: exige autenticação, só indexa a branch
padrão e tem limite baixo. O clone não depende dela.

Versões: releases do GitHub (API, ou ``releases.atom`` quando a API recusa) e o
registro do pacote, com estável e prévia separadas aqui (flag ``prerelease`` OU o
sufixo da versão), não pelo modelo.

Funções puras no topo (testadas sem rede); HTTP do host no meio; os scripts do
sandbox no fim.
"""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)

# ── repositório ───────────────────────────────────────────────────────────────

_HOSTS = ("github.com", "gitlab.com")
_RE_DONO_NOME = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


@dataclass(frozen=True)
class Repo:
    host: str  # "github.com" | "gitlab.com"
    caminho: str  # "fastapi/fastapi"

    @property
    def url(self) -> str:
        return f"https://{self.host}/{self.caminho}"

    @property
    def clone_url(self) -> str:
        return f"{self.url}.git"


def repo_de(texto: str | None) -> Repo | None:
    """``github.com/x/y``, ``git+https://github.com/x/y.git``, ``github:x/y`` ou ``x/y``."""
    t = (texto or "").strip()
    if not t:
        return None
    if t.startswith("github:"):
        t = t[len("github:"):]
    if _RE_DONO_NOME.match(t):
        return Repo("github.com", t.removesuffix(".git"))
    t = re.sub(r"^git\+", "", t)
    t = re.sub(r"^git@([^:]+):", r"https://\1/", t)
    if t.startswith("git://"):
        t = "https://" + t[len("git://"):]
    if "://" not in t:
        t = "https://" + t
    p = urlparse(t)
    host = (p.hostname or "").lower().removeprefix("www.")
    if host not in _HOSTS:
        return None
    partes = [x for x in p.path.split("/") if x]
    if len(partes) < 2:
        return None
    nome = partes[1].removesuffix(".git")
    if not _RE_DONO_NOME.match(f"{partes[0]}/{nome}"):
        return None
    return Repo(host, f"{partes[0]}/{nome}")


#: Chaves de ``project_urls`` do PyPI, na ordem em que apontam para o código.
_CHAVES_PYPI = ("source", "source code", "sourcecode", "repository", "code", "github", "homepage", "home")


def repo_do_pypi(info: dict[str, Any]) -> Repo | None:
    urls = {str(k).strip().lower(): v for k, v in (info.get("project_urls") or {}).items()}
    for chave in _CHAVES_PYPI:
        r = repo_de(urls.get(chave))
        if r:
            return r
    for v in urls.values():  # outra chave qualquer que aponte para um forge
        r = repo_de(v)
        if r:
            return r
    return repo_de(info.get("home_page"))


def repo_do_npm(doc: dict[str, Any]) -> Repo | None:
    rep = doc.get("repository")
    if isinstance(rep, dict):
        rep = rep.get("url")
    return repo_de(rep) or repo_de(doc.get("homepage"))


# ── versão e referência ──────────────────────────────────────────────────────

_RE_REF_OK = re.compile(r"^[A-Za-z0-9._/@+-]+$")
_RE_SHA = re.compile(r"^[0-9a-f]{40}$")


def ref_valida(ref: str) -> bool:
    return bool(_RE_REF_OK.match(ref)) and not ref.startswith("-") and ".." not in ref


def candidatos_de_tag(versao: str, pacote: str | None) -> list[str]:
    """Nomes de tag em que projetos publicam a versão, do mais comum ao menos."""
    v = versao.strip()
    nu = v[1:] if re.match(r"^[vV]\d", v) else v
    cands = [v, nu, f"v{nu}"]
    if pacote:
        base = pacote.split("/")[-1]
        for p in dict.fromkeys([pacote, base]):
            cands += [f"{p}-{nu}", f"{p}-v{nu}", f"{p}@{nu}", f"{p}/v{nu}", f"{p}/{nu}"]
    cands += [f"release-{nu}", f"release/{nu}", f"rel-{nu}", f"version-{nu}"]
    return list(dict.fromkeys(c for c in cands if ref_valida(c)))


def escolher_ref(
    versao: str | None, pacote: str | None, tags: list[str], heads: list[str], padrao: str | None
) -> tuple[str | None, str]:
    """``(ref, como)``. Sem versão: a branch padrão. Não achou: ``(None, motivo)``."""
    if not versao:
        return (padrao, "branch padrão (nenhuma versão pedida)") if padrao else (None, "sem branch padrão")
    v = versao.strip()
    if _RE_SHA.match(v):
        return v, "commit pedido"
    tags_set, tags_low = set(tags), {t.lower(): t for t in tags}
    for c in candidatos_de_tag(v, pacote):
        if c in tags_set:
            return c, f"tag {c}"
    for c in candidatos_de_tag(v, pacote):
        if c.lower() in tags_low:
            return tags_low[c.lower()], f"tag {tags_low[c.lower()]}"
    if v in heads:
        return v, f"branch {v}"
    return None, f"nenhuma tag nem branch para '{v}'"


def _chave_versao(tag: str) -> tuple[int, ...]:
    m = re.search(r"\d+(?:\.\d+)*", tag)
    return tuple(int(x) for x in m.group(0).split(".")) if m else ()


def sem_prefixo(v: str) -> str:
    """``v4.4.1`` / ``fastapi-0.115.0`` / ``pkg@1.2.3`` → a versão a partir do 1º dígito."""
    m = re.search(r"\d+(?:\.\d+)*.*$", v or "")
    return m.group(0) if m else (v or "")


def chave_de_versao(tag: str) -> tuple[int, Any]:
    """Chave de ordem por VERSÃO (PEP 440 pelo ``packaging``; senão, só os números).

    "Atual" é a maior versão, não a última publicada: projeto com duas linhas
    (RabbitMQ 4.3.x e 4.4.x) solta patch da antiga DEPOIS da nova, e versões do
    mesmo dia empatavam na data (FastAPI 0.164.0 e 0.165.0, 18/11).
    """
    from packaging.version import InvalidVersion, Version

    try:
        return 1, Version(sem_prefixo(tag))
    except InvalidVersion:
        return 0, _chave_versao(tag)


def tags_vizinhas(versao: str, tags: list[str], n: int = 3) -> list[str]:
    """As tags numericamente mais perto da versão pedida (``n`` abaixo e ``n`` acima)."""
    alvo = _chave_versao(versao)
    numeradas = sorted({t for t in tags if _chave_versao(t)}, key=lambda t: (_chave_versao(t), t))
    if not alvo or not numeradas:
        return numeradas[-2 * n:]
    i = 0
    while i < len(numeradas) and _chave_versao(numeradas[i]) < alvo:
        i += 1
    return numeradas[max(0, i - n): i + n]


_PALAVRAS_PREVIA = {
    "a", "b", "c", "rc", "alpha", "beta", "pre", "preview", "dev", "next", "canary", "nightly",
    "snapshot", "insiders", "m", "milestone", "ea", "early", "experimental", "unstable",
}


def eh_previa(versao: str, flag: bool | None = None) -> bool:
    """Prévia pela flag do GitHub OU pelo sufixo (``1.2.0rc1``, ``2.0.0-beta.1``, ``3.0.0-0``).

    ``.post1``, ``+build`` e ``-lts`` são estáveis.
    """
    if flag:
        return True
    v = versao.strip()
    m = re.search(r"\d+(?:\.\d+)*", v)
    if not m:
        return False
    resto = v[m.end():].split("+", 1)[0]
    if re.match(r"^-\d", resto):  # semver: 1.0.0-0
        return True
    return any(p.lower() in _PALAVRAS_PREVIA for p in re.findall(r"[A-Za-z]+", resto))


# ── definição: padrões, ordem e bloco ──────────────────────────────────────────

_RE_IDENT = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")


def simbolo_partes(simbolo: str) -> tuple[str, str | None]:
    """``APIRouter.include_router`` → ``("include_router", "APIRouter")``."""
    partes = [p for p in re.split(r"\.|::|#", (simbolo or "").strip()) if p]
    if not partes or not all(_RE_IDENT.match(p) for p in partes):
        raise ValueError(f"símbolo '{simbolo}' não é um identificador (ex.: Depends, APIRouter.include_router)")
    return partes[-1], (partes[-2] if len(partes) > 1 else None)


def padroes_definicao(nome: str) -> list[str]:
    """Regex ERE (POSIX, sem ``\\b``: o ``git grep -E`` do macOS e do Debian não tem) de definição."""
    n = nome.replace("$", r"\$")
    fim = r"([^A-Za-z0-9_$]|$)"
    palavras = "def|class|function|func|fn|struct|enum|trait|interface|type|const|let|var|val|object|module|record|protocol|macro_rules!"
    return [
        rf"(^|[^A-Za-z0-9_$.])({palavras})[[:space:]]+{n}{fim}",
        rf"^[[:space:]]*func[[:space:]]*\([^)]*\)[[:space:]]*{n}[[:space:]]*[(\[]",
        rf"^(export[[:space:]]+)?{n}[[:space:]]*=[^=]",
        rf"^[[:space:]]+((static|async|public|private|protected|get|set|override)[[:space:]]+)*{n}[[:space:]]*\([^;]*\)[^;]*\{{[[:space:]]*$",
    ]


_RE_TIPO = re.compile(
    r"(?:^|[^A-Za-z0-9_$.])(async\s+def|def|class|function|func|fn|struct|enum|trait|interface|type|const|let|var|val|object|module|record|protocol)\s"
)
_SEGMENTOS_FORA = {
    "test", "tests", "__tests__", "spec", "specs", "testing", "docs", "doc", "docs_src", "documentation",
    "examples", "example", "samples", "sample", "benchmarks", "bench", "fixtures", "vendor", "third_party",
    "node_modules", "dist", "build", "scripts", "e2e",
}


@dataclass
class Achado:
    arquivo: str
    linha: int
    texto: str
    tipo: str = ""
    nota: float = 0.0
    motivos: list[str] = field(default_factory=list)

    @property
    def importa_de(self) -> str | None:
        """O módulo de um ``require('./x')``/``import('./x')`` na linha, se houver."""
        m = _RE_IMPORT_MODULO.search(self.texto)
        return m.group(1) if m else None


#: ``var Router = require('./router')`` casa o padrão de definição, mas só traz o nome
#: de outro arquivo (Express 4.21.0: as duas "definições" de Router eram importações).
_RE_IMPORTACAO = re.compile(r"""\brequire\(\s*['"]|\bimport\(\s*['"]|^\s*import\s|^\s*from\s+\S+\s+import\s""")
_RE_IMPORT_MODULO = re.compile(r"""\b(?:require|import)\(\s*['"]([^'"]+)['"]\s*\)""")
_RE_EXPORTA = r"module\.exports|export\s+default|^\s*exports\."


def candidatos_do_import(arquivo: str, modulo: str) -> list[str]:
    """``lib/express.js`` + ``./router`` → ``lib/router.js``, ``lib/router/index.js``…"""
    import posixpath

    if not modulo.startswith("."):
        return []
    base = posixpath.normpath(posixpath.join(posixpath.dirname(arquivo), modulo))
    if base.startswith(".."):
        return []
    exts = (".js", ".ts", ".mjs", ".cjs", ".jsx", ".tsx")
    return [base, *(base + e for e in exts), *(f"{base}/index{e}" for e in exts)]


def tipo_da_linha(texto: str) -> str:
    if _RE_IMPORTACAO.search(texto):
        return "importação"
    m = _RE_TIPO.search(texto)
    if m:
        return "def" if m.group(1).startswith("async") else m.group(1)
    if "=" in texto:
        return "atribuição"
    return "método"


def ordenar(
    achados: list[Achado], *, pacote: str | None, qualificador_em: set[str] | None = None
) -> list[Achado]:
    """Código de produção antes de teste/doc/exemplo; definição antes de atribuição."""
    base = (pacote or "").split("/")[-1].replace("-", "_").lower()
    for a in achados:
        nota, motivos = 0.0, []
        segs = [s.lower() for s in a.arquivo.split("/")]
        nome_arq = segs[-1]
        if any(s in _SEGMENTOS_FORA for s in segs[:-1]) or re.match(
            r"^(test_.*|.*_test\.[a-z]+|.*\.(test|spec)\.[a-z]+|conftest\.py)$", nome_arq
        ):
            nota += 10
            motivos.append("teste, doc ou exemplo")
        if nome_arq.endswith(".d.ts"):
            nota += 3
            motivos.append("só a declaração de tipo")
        a.tipo = a.tipo or tipo_da_linha(a.texto)
        if a.tipo == "importação":
            nota += 8
            motivos.append("só importa de outro arquivo")
        elif a.tipo == "atribuição":
            nota += 2
        elif a.tipo == "método":
            nota += 1
        if base and segs[0].replace("-", "_") in (base, "src", "lib", "pkg"):
            nota -= 2
        if qualificador_em is not None and a.arquivo in qualificador_em:
            nota -= 5
            motivos.append("no arquivo da classe pedida")
        a.nota, a.motivos = nota, motivos
    vistos: set[tuple[str, int]] = set()
    saida = []
    for a in sorted(achados, key=lambda x: (x.nota, len(x.arquivo), x.arquivo, x.linha)):
        if (a.arquivo, a.linha) not in vistos:
            vistos.add((a.arquivo, a.linha))
            saida.append(a)
    return saida


@dataclass
class _Leitor:
    """Estado que atravessa linhas: string aberta (docstring, template) e comentário de bloco.

    Contar ``(``/``{`` com regex por linha erra quando a docstring tem uma URL com ``#``
    (virava comentário e comia o ``)``: o ``def Depends`` de 58 linhas saía "cortado em
    80"). Aqui só conta o que está FORA de string e de comentário.
    """

    python: bool
    profundidade: int = 0
    string: str | None = None  # o delimitador que fecha: '"""', "'", '`'…
    bloco: bool = False  # dentro de /* ... */
    abriu_chave: bool = False

    def ler(self, ln: str) -> None:
        j, n = 0, len(ln)
        while j < n:
            if self.bloco:
                k = ln.find("*/", j)
                if k < 0:
                    return
                self.bloco, j = False, k + 2
                continue
            if self.string:
                if ln[j] == "\\":
                    j += 2
                    continue
                if ln.startswith(self.string, j):
                    j += len(self.string)
                    self.string = None
                    continue
                j += 1
                continue
            ch = ln[j]
            if (self.python and ch == "#") or (not self.python and ln.startswith("//", j)):
                break
            if not self.python and ln.startswith("/*", j):
                self.bloco, j = True, j + 2
                continue
            if ln.startswith('"""', j) or ln.startswith("'''", j):
                self.string, j = ln[j: j + 3], j + 3
                continue
            if ch in "\"'" or (ch == "`" and not self.python):
                self.string, j = ch, j + 1
                continue
            if ch in "([{":
                self.profundidade += 1
                self.abriu_chave = self.abriu_chave or ch == "{"
            elif ch in ")]}":
                self.profundidade -= 1
            j += 1
        # aspas simples/duplas não atravessam linha (só as triplas e a crase)
        if self.string in ('"', "'"):
            self.string = None


def fim_do_bloco(arquivo: str, linhas: list[str], max_linhas: int) -> tuple[int, bool]:
    """Quantas linhas (a partir da definição) formam o bloco; ``(n, cortado)``."""
    if not linhas:
        return 0, False
    python = arquivo.endswith((".py", ".pyi"))
    leitor = _Leitor(python)
    base = len(linhas[0]) - len(linhas[0].lstrip())
    fim = 0
    for i, ln in enumerate(linhas):
        if python and i > 0 and leitor.string is None and leitor.profundidade <= 0:
            if ln.strip() and len(ln) - len(ln.lstrip()) <= base:
                break
        leitor.ler(ln)
        fim = i + 1
        if not python:
            if leitor.abriu_chave and leitor.profundidade <= 0 and leitor.string is None and not leitor.bloco:
                return fim, False
            if not leitor.abriu_chave and i == 0 and ln.rstrip().endswith(";"):
                return 1, False
        if fim >= max_linhas:
            return max_linhas, fim < len(linhas)
    while python and fim > 1 and not linhas[fim - 1].strip():
        fim -= 1  # as linhas em branco antes da próxima definição não são do bloco
    return fim, False


def permalink(repo: Repo, sha: str, arquivo: str, ini: int, fim: int) -> str:
    trecho = f"L{ini}-L{fim}" if fim > ini else f"L{ini}"
    if repo.host == "gitlab.com":
        return f"{repo.url}/-/blob/{sha}/{arquivo}#{trecho.replace('-L', '-')}"
    return f"{repo.url}/blob/{sha}/{arquivo}#{trecho}"


# ── HTTP do host: registro e GitHub ──────────────────────────────────────────


@dataclass
class Origem:
    """Onde o repositório foi descoberto e o que o registro diz da versão."""

    repo: Repo | None
    via: str
    ultima_no_registro: str | None = None
    versoes_registro: list[dict[str, Any]] = field(default_factory=list)
    erro: str = ""


async def do_pypi(cli: httpx.AsyncClient, pacote: str) -> Origem:
    r = await cli.get(f"https://pypi.org/pypi/{pacote}/json")
    if r.status_code == 404:
        return Origem(None, "pypi", erro=f"'{pacote}' não existe no PyPI")
    r.raise_for_status()
    d = r.json()
    info = d.get("info") or {}
    versoes = []
    for v, arquivos in (d.get("releases") or {}).items():
        datas = [a.get("upload_time_iso_8601") or a.get("upload_time") for a in arquivos or [] if not a.get("yanked")]
        if datas:
            versoes.append({"versao": v, "data": min(x for x in datas if x)[:10]})
    return Origem(repo_do_pypi(info), "pypi", info.get("version"), versoes)


async def do_npm(cli: httpx.AsyncClient, pacote: str) -> Origem:
    r = await cli.get(f"https://registry.npmjs.org/{pacote.replace('/', '%2F')}")
    if r.status_code == 404:
        return Origem(None, "npm", erro=f"'{pacote}' não existe no npm")
    r.raise_for_status()
    d = r.json()
    ultima = (d.get("dist-tags") or {}).get("latest")
    tempos = d.get("time") or {}
    versoes = [{"versao": v, "data": str(tempos.get(v) or "")[:10]} for v in (d.get("versions") or {})]
    doc = (d.get("versions") or {}).get(ultima) or d
    return Origem(repo_do_npm(doc) or repo_do_npm(d), "npm", ultima, versoes)


@dataclass
class InfoGitHub:
    repo: Repo
    oficial: Repo
    eh_fork: bool
    padrao: str | None
    arquivado: bool = False
    conferido: bool = True
    erro: str = ""
    #: Tamanho do repositório com histórico (``size`` da API), em MB; 0 = desconhecido.
    tamanho_mb: int = 0


async def info_github(cli: httpx.AsyncClient, repo: Repo) -> InfoGitHub:
    """Nome canônico (segue renomeação), fork → o oficial (``source``), branch padrão."""
    if repo.host != "github.com":
        return InfoGitHub(repo, repo, False, None, conferido=False, erro="fork só é conferido no GitHub")
    try:
        r = await cli.get(f"https://api.github.com/repos/{repo.caminho}")
        if r.status_code == 404:
            return InfoGitHub(repo, repo, False, None, conferido=False, erro=f"{repo.caminho} não existe no GitHub")
        if r.status_code in (403, 429):
            return InfoGitHub(repo, repo, False, None, conferido=False, erro="API do GitHub no limite: fork não conferido")
        r.raise_for_status()
        d = r.json()
    except (httpx.HTTPError, ValueError) as e:
        return InfoGitHub(repo, repo, False, None, conferido=False, erro=f"{type(e).__name__}")
    canonico = Repo("github.com", d.get("full_name") or repo.caminho)
    eh_fork = bool(d.get("fork"))
    fonte = (d.get("source") or d.get("parent") or {}).get("full_name")
    oficial = Repo("github.com", fonte) if eh_fork and fonte else canonico
    tamanho = int(d.get("size") or 0) // 1024
    if eh_fork and fonte:
        tamanho = int((d.get("source") or d.get("parent") or {}).get("size") or d.get("size") or 0) // 1024
    return InfoGitHub(canonico, oficial, eh_fork, d.get("default_branch"), bool(d.get("archived")), tamanho_mb=tamanho)


def pasta_esparsa(caminho: str | None) -> str | None:
    """A pasta do clone esparso: o próprio ``caminho`` ou, se for arquivo, a pasta dele."""
    import posixpath

    if not caminho:
        return None
    ultimo = caminho.rstrip("/").rsplit("/", 1)[-1]
    if "." in ultimo:
        return posixpath.dirname(caminho.rstrip("/")) or None
    return caminho.rstrip("/")


async def releases_github(cli: httpx.AsyncClient, repo: Repo, n: int) -> tuple[list[dict[str, Any]], str]:
    """``(releases, via)``: API (com a flag ``prerelease``) ou ``releases.atom`` se a API recusar."""
    if repo.host != "github.com":
        return [], ""
    try:
        r = await cli.get(f"https://api.github.com/repos/{repo.caminho}/releases", params={"per_page": n})
        if r.status_code == 200:
            return [
                {
                    "versao": x.get("tag_name") or "",
                    "data": str(x.get("published_at") or x.get("created_at") or "")[:10],
                    "link": x.get("html_url"),
                    "previa": eh_previa(x.get("tag_name") or "", x.get("prerelease")),
                }
                for x in r.json()
                if not x.get("draft")
            ], "api do GitHub"
    except (httpx.HTTPError, ValueError):
        pass
    try:
        r = await cli.get(f"{repo.url}/releases.atom")
        r.raise_for_status()
        return releases_do_atom(r.text)[:n], "releases.atom"
    except (httpx.HTTPError, ET.ParseError):
        return [], ""


def releases_do_atom(xml: str) -> list[dict[str, Any]]:
    ns = {"a": "http://www.w3.org/2005/Atom"}
    saida = []
    for e in ET.fromstring(xml).findall("a:entry", ns):
        link = (e.find("a:link", ns).attrib.get("href", "") if e.find("a:link", ns) is not None else "")
        tag = link.rsplit("/tag/", 1)[-1] if "/tag/" in link else (e.findtext("a:title", "", ns) or "")
        saida.append({
            "versao": tag,
            "data": (e.findtext("a:updated", "", ns) or "")[:10],
            "link": link or None,
            "previa": eh_previa(tag),
        })
    return saida


# ── scripts do sandbox (só biblioteca padrão + git) ───────────────────────────

#: argv[1] = {"url": ..., "timeout": s}. Tags, branches e a branch padrão.
REFS_PY = r"""
import json, subprocess, sys
p = json.loads(sys.argv[1])
def ls(*opcoes, padroes=()):
    # git ls-remote [opções] -- <repositório> [<padrões>]: o padrão vem DEPOIS da URL.
    r = subprocess.run(["git", "ls-remote", *opcoes, "--", p["url"], *padroes], capture_output=True, text=True, timeout=p["timeout"])
    if r.returncode: raise RuntimeError((r.stderr or "").strip()[-200:] or "git ls-remote falhou")
    return r.stdout
try:
    tags = [l.split("refs/tags/", 1)[1] for l in ls("--tags", "--refs").splitlines() if "refs/tags/" in l]
    heads = [l.split("refs/heads/", 1)[1] for l in ls("--heads").splitlines() if "refs/heads/" in l]
    padrao = None
    for l in ls("--symref", padroes=["HEAD"]).splitlines():
        if l.startswith("ref: refs/heads/"): padrao = l.split("refs/heads/", 1)[1].split()[0]
    print(json.dumps({"ok": True, "tags": tags[-5000:], "heads": heads[:500], "padrao": padrao}))
except Exception as e:
    print(json.dumps({"ok": False, "erro": ("%s: %s" % (type(e).__name__, e))[:240]}))
"""

#: argv[1] = {"url","ref","dir","renovar","esparso","padroes","nome","qualificador","caminho","limite","timeout"}
#: Um caminho só para tag, branch e SHA: ``init`` + ``fetch --depth 1 origin <ref>``.
#: Clona raso (reaproveita o clone da mesma referência), devolve o SHA e as linhas de definição.
TRECHO_PY = r"""
import json, os, shutil, subprocess, sys
p = json.loads(sys.argv[1]); d = p["dir"]
def git(*a, cwd=None, t=None):
    r = subprocess.run(["git", *a], capture_output=True, text=True, cwd=cwd, timeout=t or p["timeout"])
    return r
def sair(**k): print(json.dumps(k)); sys.exit(0)
try:
    # Branch anda: o clone de ontem não é o código de hoje. Tag e SHA são fixos e reaproveitam.
    if p.get("renovar"): shutil.rmtree(d, ignore_errors=True)
    if not os.path.isdir(os.path.join(d, ".git")):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d, exist_ok=True)
        # Repositório grande: só os blobs da pasta pedida descem (clone esparso sem blobs).
        esparso = p.get("esparso")
        filtro = ["--filter=blob:none"] if esparso else []
        passos = [["init", "-q"], ["remote", "add", "origin", p["url"]]]
        if esparso: passos.append(["sparse-checkout", "set", "--", esparso])
        passos += [["fetch", "-q", "--depth", "1", "--no-tags", *filtro, "origin", p["ref"]], ["checkout", "-q", "FETCH_HEAD"]]
        for a in passos:
            r = git(*a, cwd=d)
            if r.returncode: sair(ok=False, erro=("git %s: %s" % (a[0], r.stderr.strip()[-200:])))
    sha = git("rev-parse", "HEAD", cwd=d).stdout.strip()
    exclui = [":(exclude)*.md", ":(exclude)*.rst", ":(exclude)*.txt", ":(exclude)*.min.js", ":(exclude)*.map",
              ":(exclude)*.lock", ":(exclude)*.json", ":(exclude)*.html"]
    caminho = [p["caminho"]] if p.get("caminho") else []
    args = ["grep", "-n", "-I", "-E"]
    for rx in p["padroes"]: args += ["-e", rx]
    r = git(*args, "--", *(caminho or ["."]), *exclui, cwd=d, t=60)
    achados = []
    for l in r.stdout.splitlines()[: p["limite"]]:
        arq, _, resto = l.partition(":"); n, _, txt = resto.partition(":")
        if n.isdigit(): achados.append([arq, int(n), txt[:300]])
    ocorrencias = []
    if not achados:
        r = git("grep", "-n", "-I", "-w", "-F", "-e", p["nome"], "--", *(caminho or ["."]), *exclui, cwd=d, t=60)
        for l in r.stdout.splitlines()[:50]:
            arq, _, resto = l.partition(":"); n, _, txt = resto.partition(":")
            if n.isdigit(): ocorrencias.append([arq, int(n), txt[:300]])
    qual = []
    if p.get("qualificador"):
        r = git("grep", "-l", "-I", "-E", "-e", "(class|struct|interface|impl|type)[[:space:]]+%s([^A-Za-z0-9_]|$)" % p["qualificador"], cwd=d, t=60)
        qual = r.stdout.split()
    sair(ok=True, sha=sha, achados=achados, ocorrencias=ocorrencias, qualificador_em=qual)
except subprocess.TimeoutExpired:
    sair(ok=False, erro="tempo esgotado no git")
except Exception as e:
    sair(ok=False, erro=("%s: %s" % (type(e).__name__, e))[:240])
"""

#: argv[1] = {"dir", "candidatos": [...], "rx": ...}. O 1º arquivo que existe e a linha que exporta.
EXPORTA_PY = r"""
import json, os, re, sys
p = json.loads(sys.argv[1]); raiz = os.path.realpath(p["dir"]); rx = re.compile(p["rx"])
for cand in p["candidatos"]:
    caminho = os.path.realpath(os.path.join(raiz, cand))
    if not caminho.startswith(raiz + os.sep) or not os.path.isfile(caminho): continue
    with open(caminho, encoding="utf-8", errors="replace") as f:
        for i, l in enumerate(f, 1):
            if rx.search(l):
                print(json.dumps({"ok": True, "arquivo": cand, "linha": i, "texto": l.rstrip()[:300]})); sys.exit(0)
    print(json.dumps({"ok": True, "arquivo": cand, "linha": None})); sys.exit(0)
print(json.dumps({"ok": False}))
"""

#: argv[1] = {"dir", "pedidos": [[arquivo, linha, n_linhas], ...]}. As linhas a partir da definição.
LINHAS_PY = r"""
import json, os, sys
p = json.loads(sys.argv[1]); out = []
for arq, ini, n in p["pedidos"]:
    caminho = os.path.realpath(os.path.join(p["dir"], arq))
    if not caminho.startswith(os.path.realpath(p["dir"]) + os.sep): out.append([]); continue
    try:
        with open(caminho, encoding="utf-8", errors="replace") as f:
            linhas = f.read().splitlines()
        out.append(linhas[ini - 1: ini - 1 + n])
    except OSError:
        out.append([])
print(json.dumps({"ok": True, "linhas": out}))
"""
