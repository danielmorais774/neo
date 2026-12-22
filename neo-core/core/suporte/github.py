"""G7 — o cliente de LEITURA do GitHub para a revisão do PR.

Só lê: PR, arquivos, commits, diff e o CI (workflow runs do commit). O token vem do
cofre (tipo ``token``, Contents/Pull requests/Actions: read) e só viaja para
``api.github.com`` e só para o repositório de ``[suporte] repo_remoto``: o número do PR
vem do relatório do coder, que é texto de agente, e não escolhe para onde o token vai.

O CI sai de ``/actions/runs?head_sha=``: um token fine-grained não tem a permissão
Checks, então ``/check-runs`` dá 403 (medido em 21/11/2026).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import httpx

_REMOTO = re.compile(r"^(?:https?://)?(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", re.I)
_API = "https://api.github.com"
_POR_PAGINA = 100
_MAX_PAGINAS = 10


class GithubIndisponivel(Exception):
    """Não deu para ler do GitHub (token, rede, repositório, resposta estranha)."""


@dataclass(frozen=True)
class PRVisto:
    """Tudo que a conferência e o revisor precisam do PR, numa foto só."""

    numero: int
    titulo: str
    corpo: str
    autor: str
    estado: str  # "open" | "closed"
    mergeado: bool
    head_sha: str
    head_ref: str
    base_sha: str
    base_ref: str
    arquivos: list[str] = field(default_factory=list)
    removidos: list[str] = field(default_factory=list)  # os apagados pelo PR (também estão em `arquivos`)
    commits: list[dict[str, Any]] = field(default_factory=list)  # {sha, mensagem, merge}
    runs: list[dict[str, Any]] = field(default_factory=list)  # workflow runs do head_sha
    diff: str = ""

    @classmethod
    def de_respostas(
        cls, pr: dict[str, Any], arquivos: list[dict[str, Any]], commits: list[dict[str, Any]],
        runs: dict[str, Any] | list[dict[str, Any]], diff: str,
    ) -> "PRVisto":
        """Monta a foto a partir das respostas cruas da API (e das fixtures dos testes)."""
        lista_runs = runs.get("workflow_runs", []) if isinstance(runs, dict) else list(runs or [])
        return cls(
            numero=int(pr["number"]),
            titulo=str(pr.get("title") or ""),
            corpo=str(pr.get("body") or ""),
            autor=str((pr.get("user") or {}).get("login") or ""),
            estado=str(pr.get("state") or ""),
            mergeado=bool(pr.get("merged") or pr.get("merged_at")),
            head_sha=str((pr.get("head") or {}).get("sha") or ""),
            head_ref=str((pr.get("head") or {}).get("ref") or ""),
            base_sha=str((pr.get("base") or {}).get("sha") or ""),
            base_ref=str((pr.get("base") or {}).get("ref") or ""),
            arquivos=[str(f["filename"]) for f in arquivos if f.get("filename")],
            removidos=[str(f["filename"]) for f in arquivos if f.get("filename") and f.get("status") == "removed"],
            commits=[
                {
                    "sha": str(c.get("sha") or ""),
                    "mensagem": str((c.get("commit") or {}).get("message") or ""),
                    "merge": len(c.get("parents") or []) > 1,
                }
                for c in commits
            ],
            runs=[dict(r) for r in lista_runs],
            diff=diff or "",
        )


def dono_e_repo(repo_remoto: str) -> tuple[str, str]:
    m = _REMOTO.match((repo_remoto or "").strip())
    if not m:
        raise GithubIndisponivel(f"`[suporte] repo_remoto` ('{repo_remoto}') não é github.com/dono/repo.")
    return m.group(1), m.group(2)


class GithubLeitura:
    """Lê um repositório fixo. Nada aqui escreve."""

    def __init__(self, token: str, repo_remoto: str, *, http: httpx.AsyncClient | None = None, timeout: float = 20.0) -> None:
        self._dono, self._repo = dono_e_repo(repo_remoto)
        self._token = token
        self._http = http
        self._timeout = timeout

    @property
    def repo(self) -> str:
        return f"{self._dono}/{self._repo}"

    def _cab(self, accept: str = "application/vnd.github+json") -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}", "Accept": accept, "X-GitHub-Api-Version": "2022-11-28"}

    async def _get(self, caminho: str, *, accept: str = "application/vnd.github+json") -> httpx.Response:
        url = f"{_API}/repos/{self._dono}/{self._repo}{caminho}"
        try:
            if self._http is not None:
                resp = await self._http.get(url, headers=self._cab(accept), timeout=self._timeout)
            else:
                async with httpx.AsyncClient(follow_redirects=False) as http:
                    resp = await http.get(url, headers=self._cab(accept), timeout=self._timeout)
        except httpx.HTTPError as exc:
            raise GithubIndisponivel(f"não falei com o GitHub: {exc}") from exc
        if resp.status_code in (401, 403):
            raise GithubIndisponivel(
                f"o GitHub recusou o token em {caminho.split('?')[0]} ({resp.status_code}): falta permissão de leitura."
            )
        if resp.status_code == 404:
            raise GithubIndisponivel(f"o GitHub devolveu 404 em {caminho.split('?')[0]}: o token não enxerga ou não existe.")
        if resp.status_code != 200:
            raise GithubIndisponivel(f"o GitHub respondeu {resp.status_code} em {caminho.split('?')[0]}.")
        return resp

    async def _json(self, caminho: str) -> Any:
        try:
            return (await self._get(caminho)).json()
        except ValueError as exc:
            raise GithubIndisponivel(f"resposta do GitHub sem JSON em {caminho.split('?')[0]}.") from exc

    async def _paginado(self, caminho: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for pagina in range(1, _MAX_PAGINAS + 1):
            lote = await self._json(f"{caminho}?per_page={_POR_PAGINA}&page={pagina}")
            if not isinstance(lote, list):
                raise GithubIndisponivel(f"resposta inesperada em {caminho}.")
            out.extend(lote)
            if len(lote) < _POR_PAGINA:
                break
        return out

    async def pr(self, numero: int) -> dict[str, Any]:
        return await self._json(f"/pulls/{int(numero)}")

    async def issue(self, numero: int) -> dict[str, Any]:
        """``{number, title, body, state, pull_request?}``: a issue (ou PR) de número ``numero``."""
        return await self._json(f"/issues/{int(numero)}")

    async def arquivo(self, caminho: str, ref: str) -> str:
        """O texto de um arquivo do repositório num commit (``ref`` = sha). Só leitura."""
        if not re.fullmatch(r"[0-9a-f]{40}", ref or "") or not re.fullmatch(r"[\w.\-/]+", caminho or "") or ".." in caminho:
            raise GithubIndisponivel(f"caminho ou commit inválido para ler arquivo: {caminho!r}@{ref!r}")
        resp = await self._get(f"/contents/{caminho}?ref={ref}", accept="application/vnd.github.raw+json")
        return resp.text

    async def url_do_tarball(self, sha: str) -> str:
        """A URL TEMPORÁRIA e assinada do tarball de um commit (``codeload.github.com``).

        O repositório do cenário é privado: o neo-core pede o tarball com o token e fica
        só com o redirecionamento, que já traz uma assinatura de poucos minutos. É essa
        URL, e nunca o token, que vai ao sandbox. Só se aceita ``https://codeload.github.com``.
        """
        if not re.fullmatch(r"[0-9a-f]{40}", sha or ""):
            raise GithubIndisponivel(f"sha inválido para o tarball: {sha!r}")
        url = f"{_API}/repos/{self._dono}/{self._repo}/tarball/{sha}"
        try:
            if self._http is not None:
                resp = await self._http.get(url, headers=self._cab(), timeout=self._timeout)
            else:
                async with httpx.AsyncClient(follow_redirects=False) as http:
                    resp = await http.get(url, headers=self._cab(), timeout=self._timeout)
        except httpx.HTTPError as exc:
            raise GithubIndisponivel(f"não falei com o GitHub: {exc}") from exc
        alvo = resp.headers.get("location", "")
        if resp.status_code not in (301, 302, 307) or not alvo:
            raise GithubIndisponivel(f"o GitHub não deu o tarball de {sha[:7]} ({resp.status_code}).")
        u = httpx.URL(alvo)
        if u.scheme != "https" or u.host != "codeload.github.com":
            raise GithubIndisponivel("o tarball veio de um endereço inesperado; não vai ao sandbox.")
        return alvo

    async def ver(self, numero: int) -> PRVisto:
        """PR, arquivos, commits, diff e CI do head. Levanta :class:`GithubIndisponivel`."""
        n = int(numero)
        pr = await self.pr(n)
        head = str((pr.get("head") or {}).get("sha") or "")
        if not head:
            raise GithubIndisponivel("o PR veio sem head.sha.")
        arquivos = await self._paginado(f"/pulls/{n}/files")
        commits = await self._paginado(f"/pulls/{n}/commits")
        runs = await self._json(f"/actions/runs?head_sha={head}")
        diff = (await self._get(f"/pulls/{n}", accept="application/vnd.github.v3.diff")).text
        return PRVisto.de_respostas(pr, arquivos, commits, runs, diff)


class GithubEscrita:
    """Só posta a review do PR, com o token de ESCRITA (Pull requests: write).

    Mesma trava do cliente de leitura: só o repositório configurado. O corpo vem montado
    em código (``core.suporte.revisao.corpo_da_review``); o modelo não escreve no GitHub.
    """

    _EVENTOS = {"COMMENT", "APPROVE", "REQUEST_CHANGES"}

    def __init__(self, token: str, repo_remoto: str, *, http: httpx.AsyncClient | None = None, timeout: float = 20.0) -> None:
        self._dono, self._repo = dono_e_repo(repo_remoto)
        self._token = token
        self._http = http
        self._timeout = timeout

    async def postar_review(self, numero: int, head_sha: str, evento: str, corpo: str) -> dict[str, Any]:
        """``{id, html_url}`` da review. Levanta :class:`GithubIndisponivel`."""
        if evento not in self._EVENTOS:
            raise GithubIndisponivel(f"evento de review inválido: {evento!r}")
        if not re.fullmatch(r"[0-9a-f]{40}", head_sha or ""):
            raise GithubIndisponivel("sha do head inválido para a review.")
        url = f"{_API}/repos/{self._dono}/{self._repo}/pulls/{int(numero)}/reviews"
        cab = {"Authorization": f"Bearer {self._token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        # commit_id: a review vale para ESTE commit; se o coder empurrou outro no meio, o GitHub a marca desatualizada.
        corpo_json = {"commit_id": head_sha, "event": evento, "body": corpo[:60_000]}
        try:
            if self._http is not None:
                resp = await self._http.post(url, headers=cab, json=corpo_json, timeout=self._timeout)
            else:
                async with httpx.AsyncClient(follow_redirects=False) as http:
                    resp = await http.post(url, headers=cab, json=corpo_json, timeout=self._timeout)
        except httpx.HTTPError as exc:
            raise GithubIndisponivel(f"não falei com o GitHub: {exc}") from exc
        if resp.status_code in (401, 403, 404):
            raise GithubIndisponivel(f"o GitHub recusou a review ({resp.status_code}): falta Pull requests: write ou o PR não existe.")
        if resp.status_code == 422:
            raise GithubIndisponivel(f"o GitHub não aceitou a review (422): {resp.text[:200]}")
        if resp.status_code not in (200, 201):
            raise GithubIndisponivel(f"o GitHub respondeu {resp.status_code} à review.")
        d = resp.json()
        return {"id": d.get("id"), "html_url": str(d.get("html_url") or "")}
