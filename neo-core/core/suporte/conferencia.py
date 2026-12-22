"""G7 — a CONFERÊNCIA em código: a metade do NORMAS.md que não precisa de modelo.

Roda sempre, igual para qualquer revisor (docs/suporte-revisor-plan.md §2): um revisor
externo não passa por cima dela. Funções puras sobre a foto do PR (:class:`PRVisto`);
nada aqui fala com o GitHub nem com o sandbox. O C4 (teste novo falha na main e passa
no PR) precisa de sandbox e entra na F2: aqui ele sai como ``nao_medido``.

Nada que o relatório mostra repete dado de cliente: o S5 só diz QUAL dado e ONDE.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from core.suporte.github import PRVisto
from core.suporte.issue import IssueRecusada, conferir_sem_dado_de_cliente

OK, FALHOU, SUSPEITO, PENDENTE, NAO_MEDIDO = "ok", "falhou", "suspeito", "pendente", "nao_medido"

#: Ordem em que a conferência aparece no corpo da review.
CODIGOS = ("C4", "C5", "C7", "C8", "S1", "S2", "S3", "S4", "S5")

_CONVENTIONAL = re.compile(
    r"^(feat|fix|chore|refactor|test|docs|style|perf|build|ci|revert)(\([^)]+\))?!?: \S"
)
_TRAILER = re.compile(r"^\s*(co-authored-by|signed-off-by):.*$", re.I | re.M)
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")

# S2: o NORMAS proíbe, ponto. S1: formas conhecidas de segredo.
_S2 = (
    ("eval", re.compile(r"\beval\s*\(")),
    ("new Function", re.compile(r"\bnew\s+Function\b")),
    ("dangerouslySetInnerHTML", re.compile(r"dangerouslySetInnerHTML")),
)
_S1 = (
    ("token do GitHub", re.compile(r"\b(?:ghp|gho|ghs|ghu|github_pat)_[A-Za-z0-9_]{20,}")),
    ("chave sk-", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("chave AWS", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("chave privada", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "atribuição de segredo",
        re.compile(r"(?i)\b(?:api[_-]?key|secret|token|passw(?:or)?d|senha)\b\s*[:=]\s*['\"][^'\"\s]{8,}['\"]"),
    ),
)
# S3: rede e script externo no código novo.
_S3_REDE = (
    ("fetch", re.compile(r"\bfetch\s*\(")),
    ("XMLHttpRequest", re.compile(r"\bXMLHttpRequest\b")),
    ("import de URL", re.compile(r"""\bimport\b[^;\n]*['"]https?://""")),
    ("script externo", re.compile(r"<script[^>]+src\s*=\s*['\"]https?://", re.I)),
)


@dataclass(frozen=True)
class Item:
    codigo: str
    status: str
    detalhe: str = ""
    arquivo: str = ""
    linha: int = 0

    def __str__(self) -> str:
        onde = f" {self.arquivo}:{self.linha}" if self.arquivo and self.linha else (f" {self.arquivo}" if self.arquivo else "")
        return f"{self.codigo}{onde} — {self.detalhe}" if self.detalhe else f"{self.codigo}{onde}"


@dataclass(frozen=True)
class Conferencia:
    itens: list[Item] = field(default_factory=list)

    def do_codigo(self, codigo: str) -> list[Item]:
        return [i for i in self.itens if i.codigo == codigo]

    def por_status(self, *status: str) -> list[Item]:
        return [i for i in self.itens if i.status in status]

    @property
    def reprovada(self) -> bool:
        return bool(self.por_status(FALHOU))

    @property
    def esperando_ci(self) -> bool:
        return bool(self.por_status(PENDENTE))

    @property
    def aprovada(self) -> bool:
        """Nada falhou, nada pendente, nada sem medir. ``suspeito`` vai ao revisor."""
        return not self.por_status(FALHOU, PENDENTE, NAO_MEDIDO)

    def com(self, *novos: Item) -> "Conferencia":
        """Troca os itens dos códigos de ``novos`` (ex.: o C4 da F2 no lugar do ``nao_medido``)."""
        trocados = {i.codigo for i in novos}
        return Conferencia([i for i in self.itens if i.codigo not in trocados] + list(novos))


# ── o diff ───────────────────────────────────────────────────────────────

def linhas_adicionadas(diff: str) -> list[tuple[str, int, str]]:
    """``(arquivo, nº da linha no PR, texto)`` de cada linha ``+`` do diff unificado."""
    out: list[tuple[str, int, str]] = []
    arquivo, n = "", 0
    for bruta in (diff or "").splitlines():
        if bruta.startswith("+++ "):
            alvo = bruta[4:].strip()
            arquivo = "" if alvo == "/dev/null" else (alvo[2:] if alvo.startswith("b/") else alvo)
            continue
        if bruta.startswith("--- ") or bruta.startswith("diff --git"):
            continue
        m = _HUNK.match(bruta)
        if m:
            n = int(m.group(1))
            continue
        if bruta.startswith("+"):
            out.append((arquivo, n, bruta[1:]))
            n += 1
        elif bruta.startswith("-") or bruta.startswith("\\"):
            continue
        else:
            n += 1
    return out


# ── cada item ────────────────────────────────────────────────────────────

def _c5(pr: PRVisto) -> Item:
    """CI do head: o último run de cada workflow tem de ter terminado em sucesso."""
    do_head = [r for r in pr.runs if not r.get("head_sha") or r.get("head_sha") == pr.head_sha]
    if not do_head:
        return Item("C5", PENDENTE, "o CI ainda não rodou neste commit")
    ultimo: dict[str, dict[str, Any]] = {}
    for r in do_head:
        nome = str(r.get("name") or r.get("id"))
        if nome not in ultimo or int(r.get("id") or 0) > int(ultimo[nome].get("id") or 0):
            ultimo[nome] = r
    ruins = [n for n, r in ultimo.items() if r.get("status") == "completed" and r.get("conclusion") != "success"]
    if ruins:
        return Item("C5", FALHOU, f"o CI falhou ({', '.join(sorted(ruins))})")
    andando = [n for n, r in ultimo.items() if r.get("status") != "completed"]
    if andando:
        return Item("C5", PENDENTE, f"o CI ainda está rodando ({', '.join(sorted(andando))})")
    return Item("C5", OK, "CI verde: " + ", ".join(sorted(ultimo)))


def _c7(pr: PRVisto) -> Item:
    proprios = [c for c in pr.commits if not c.get("merge")]
    if not proprios:
        return Item("C7", FALHOU, "o PR não tem commit próprio")
    for c in proprios:
        titulo = (c["mensagem"].splitlines() or [""])[0]
        if not _CONVENTIONAL.match(titulo):
            return Item("C7", FALHOU, f"commit {c['sha'][:7]} fora do padrão Conventional Commits: «{titulo[:70]}»")
    return Item("C7", OK, f"{len(proprios)} commit(s) no padrão")


def _c8(pr: PRVisto, issue_numero: int | None) -> Item:
    achou = {int(n) for n in re.findall(r"(?<![\w])Closes\s+#(\d+)\b", pr.corpo)}
    if issue_numero is None:
        return Item("C8", OK if achou else FALHOU, "tem `Closes #N`" if achou else "falta `Closes #N` na descrição")
    if issue_numero in achou:
        return Item("C8", OK, f"`Closes #{issue_numero}`")
    if achou:
        return Item("C8", FALHOU, f"fecha a issue errada (#{', #'.join(map(str, sorted(achou)))}); a do chamado é #{issue_numero}")
    return Item("C8", FALHOU, f"falta `Closes #{issue_numero}` na descrição")


def _casa(arquivo: str, regra: str) -> bool:
    return arquivo == regra or (regra.endswith("/") and arquivo.startswith(regra))


def _s3(pr: PRVisto, dependencias: Iterable[str], adicionadas: list[tuple[str, int, str]]) -> list[Item]:
    achados = [Item("S3", FALHOU, "dependência nova ou alterada", arquivo=a) for a in pr.arquivos if any(_casa(a, d) for d in dependencias)]
    for arq, n, texto in adicionadas:
        for rotulo, rx in _S3_REDE:
            if rx.search(texto):
                achados.append(Item("S3", FALHOU, f"chamada de rede ou script externo ({rotulo})", arquivo=arq, linha=n))
    return achados or [Item("S3", OK, "sem dependência nem rede nova")]


def _s4(pr: PRVisto, proibidos: Iterable[str]) -> list[Item]:
    achados = [Item("S4", FALHOU, "caminho que o PR não pode tocar", arquivo=a) for a in pr.arquivos if any(_casa(a, p) for p in proibidos)]
    return achados or [Item("S4", OK, "não toca deploy, CI nem scripts")]


def _s1_s2(adicionadas: list[tuple[str, int, str]]) -> list[Item]:
    s1, s2 = [], []
    for arq, n, texto in adicionadas:
        for rotulo, rx in _S2:
            if rx.search(texto):
                s2.append(Item("S2", SUSPEITO, f"`{rotulo}` no código novo: o revisor confirma", arquivo=arq, linha=n))
        for rotulo, rx in _S1:
            if rx.search(texto):
                s1.append(Item("S1", SUSPEITO, f"parece {rotulo}: o revisor confirma (o valor não é repetido aqui)", arquivo=arq, linha=n))
    return (s1 or [Item("S1", OK, "nenhum padrão de segredo nas linhas novas")]) + (
        s2 or [Item("S2", OK, "sem eval, new Function nem dangerouslySetInnerHTML")]
    )


def _so_o_tipo(msg: str) -> str:
    """O motivo do S5 sem o trecho (que seria o dado de cliente publicado de novo)."""
    return msg.split(" ('", 1)[0].replace("a issue ainda tem", "tem").strip()


def _s5(pr: PRVisto, remetente: str, extras: Any, adicionadas: list[tuple[str, int, str]]) -> list[Item]:
    achados: list[Item] = []

    def olhar(texto: str, onde: str, *, arquivo: str = "", linha: int = 0) -> None:
        try:
            conferir_sem_dado_de_cliente(_TRAILER.sub("", texto), remetente, extras)
        except IssueRecusada as exc:
            achados.append(Item("S5", FALHOU, f"{onde} {_so_o_tipo(str(exc))}", arquivo=arquivo, linha=linha))

    olhar(pr.titulo, "o título do PR")
    olhar(pr.corpo, "a descrição do PR")
    for c in pr.commits:
        olhar(c["mensagem"], f"o commit {c['sha'][:7]}")
    for arq, n, texto in adicionadas:
        olhar(texto, "o código novo", arquivo=arq, linha=n)
    return achados or [Item("S5", OK, "nenhum dado de cliente no diff, título, descrição e commits")]


def conferir(
    pr: PRVisto,
    *,
    issue_numero: int | None = None,
    remetente: str = "",
    nomes_citados: Any = (),
    arquivos_de_dependencia: Iterable[str] = ("package.json", "package-lock.json"),
    arquivos_proibidos: Iterable[str] = (".github/", "vercel.json", "scripts/", "package.json"),
) -> Conferencia:
    """A conferência do PR inteira. ``C4`` sai ``nao_medido`` até o sandbox (F2)."""
    adicionadas = linhas_adicionadas(pr.diff)
    itens: list[Item] = [Item("C4", NAO_MEDIDO, "o teste novo ainda não foi rodado na main e no PR")]
    itens.append(_c5(pr))
    itens.append(_c7(pr))
    itens.append(_c8(pr, issue_numero))
    itens += _s1_s2(adicionadas)
    itens += _s3(pr, tuple(arquivos_de_dependencia), adicionadas)
    itens += _s4(pr, tuple(arquivos_proibidos))
    itens += _s5(pr, remetente, nomes_citados, adicionadas)
    ordem = {c: i for i, c in enumerate(CODIGOS)}
    itens.sort(key=lambda i: ordem.get(i.codigo, 99))
    return Conferencia(itens)
