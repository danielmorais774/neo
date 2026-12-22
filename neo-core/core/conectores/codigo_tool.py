"""As tools ``neo_codigo_trecho`` e ``neo_codigo_versoes`` (F10, conector de software).

Orquestra o que ``core.conectores.codigo`` sabe fazer: registro → repositório
oficial → referência → clone raso no sandbox → definição → permalink. Cada passo
que falha diz qual foi e o que fazer, sem cair calado na branch padrão.
"""

from __future__ import annotations

import json
import logging
import re
import shlex
from typing import Any

import httpx

from core.conectores import codigo as c

logger = logging.getLogger(__name__)

_RE_PACOTE = re.compile(r"^(@[a-z0-9._-]+/)?[A-Za-z0-9._-]+$")


def _json_final(saida: str) -> dict[str, Any]:
    for linha in reversed((saida or "").strip().splitlines()):
        linha = linha.strip()
        if linha.startswith("{"):
            try:
                return json.loads(linha)
            except json.JSONDecodeError:
                return {}
    return {}


async def _rodar(sandbox: Any, script: str, pedido: dict[str, Any], timeout: int) -> dict[str, Any]:
    r = await sandbox.run(f"python3 -c {shlex.quote(script)} {shlex.quote(json.dumps(pedido))}", timeout=timeout)
    dado = _json_final(r.stdout or "")
    if dado:
        return dado
    motivo = "tempo esgotado" if getattr(r, "timed_out", False) else (r.stderr or r.stdout or "").strip()[-200:]
    return {"ok": False, "erro": motivo or f"saída {getattr(r, 'exit_code', '?')}"}


def _cliente(aj: Any, ua: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=aj.prazo_s, follow_redirects=True,
        headers={"User-Agent": ua, "Accept": "application/json, application/atom+xml;q=0.9"},
    )


async def _origem(
    cli: httpx.AsyncClient, pacote: str, ecossistema: str, repo_txt: str
) -> tuple[c.Origem | None, c.Repo | None, str]:
    """``(origem do registro, repositório, erro)``. O ``repo`` dado vence o do registro."""
    repo = None
    if repo_txt:
        repo = c.repo_de(repo_txt)
        if repo is None:
            return None, None, f"'{repo_txt}' não é um repositório do GitHub ou do GitLab"
    origem = None
    if pacote:
        if not _RE_PACOTE.match(pacote):
            return None, None, f"'{pacote}' não é um nome de pacote"
        erros = []
        for eco in ([ecossistema] if ecossistema in ("pypi", "npm") else ["pypi", "npm"]):
            try:
                o = await (c.do_pypi(cli, pacote) if eco == "pypi" else c.do_npm(cli, pacote))
            except (httpx.HTTPError, ValueError) as e:
                erros.append(f"{eco}: {type(e).__name__}")
                continue
            if o.erro:
                erros.append(o.erro)
                continue
            origem = o
            if o.repo:
                break
        if origem is None:
            return None, repo, "; ".join(erros) or f"'{pacote}' não encontrado"
        if repo is None:
            repo = origem.repo
        if repo is None:
            return origem, None, f"o {origem.via} de '{pacote}' não informa o repositório do código"
    if repo is None:
        return None, None, "passe `pacote` (PyPI/npm) ou `repo`"
    return origem, repo, ""


def _fork(gh: c.InfoGitHub, usar_fork: bool) -> dict[str, Any] | None:
    if not gh.conferido:
        return {"conferido": False, "motivo": gh.erro}
    if not gh.eh_fork:
        return None
    return {
        "pedido": gh.repo.caminho,
        "oficial": gh.oficial.caminho,
        "lido": gh.repo.caminho if usar_fork else gh.oficial.caminho,
        "aviso": (
            f"{gh.repo.caminho} é FORK de {gh.oficial.caminho}"
            + ("; li o fork, como pedido." if usar_fork else "; li o OFICIAL.")
        ),
    }


# ── neo_codigo_trecho ───────────────────────────────────────────────────────


async def trecho(sandbox: Any, args: dict[str, Any], aj: Any, ua: str) -> dict[str, Any]:
    try:
        nome, qualificador = c.simbolo_partes(str(args.get("simbolo") or ""))
    except ValueError as e:
        return {"ok": False, "erro": str(e)}
    if sandbox is None:
        return {"ok": False, "erro": "o sandbox (workbench) está desligado: não há onde clonar"}
    pacote = str(args.get("pacote") or "").strip()
    versao = str(args.get("versao") or "").strip() or None
    caminho = str(args.get("caminho") or "").strip().strip("/") or None
    if caminho and (".." in caminho.split("/") or caminho.startswith("-")):
        return {"ok": False, "erro": "caminho inválido"}
    if versao and not c.ref_valida(versao):
        return {"ok": False, "erro": f"versão '{versao}' tem caracteres que não existem em tag"}
    usar_fork = bool(args.get("usar_fork"))

    async with _cliente(aj, ua) as cli:
        origem, repo, erro = await _origem(
            cli, pacote, str(args.get("ecossistema") or ""), str(args.get("repo") or "").strip()
        )
        if erro:
            return {"ok": False, "erro": erro, "proximo_passo": "Corrija o pacote ou passe o `repo` e chame de novo."}
        gh = await c.info_github(cli, repo)
    alvo = gh.repo if usar_fork else gh.oficial
    fork = _fork(gh, usar_fork)

    refs = await _rodar(sandbox, c.REFS_PY, {"url": alvo.clone_url, "timeout": aj.codigo_refs_timeout_s},
                        aj.codigo_refs_timeout_s + 10)
    if not refs.get("ok"):
        return {"ok": False, "erro": f"não consegui listar as versões de {alvo.url}: {refs.get('erro')}"}
    ref, como = c.escolher_ref(versao, pacote or None, refs.get("tags") or [], refs.get("heads") or [],
                               refs.get("padrao") or gh.padrao)
    if ref is None:
        saida = {
            "ok": False,
            "erro": f"{alvo.caminho}: {como}",
            "tags_vizinhas": c.tags_vizinhas(versao or "", refs.get("tags") or []),
            "proximo_passo": (
                "Não leia outra versão no lugar desta sem dizer. Diga que a versão pedida não existe no "
                "repositório e ofereça as vizinhas."
            ),
        }
        if origem and origem.ultima_no_registro:
            saida["ultima_no_registro"] = origem.ultima_no_registro
        return saida

    esparso = None
    if gh.tamanho_mb > aj.codigo_repo_grande_mb:
        esparso = c.pasta_esparsa(caminho)
        if not esparso:
            return {
                "ok": False,
                "erro": (
                    f"{alvo.caminho} tem ~{gh.tamanho_mb} MB: grande demais para clonar inteiro "
                    f"(limite {aj.codigo_repo_grande_mb} MB)"
                ),
                "proximo_passo": (
                    "Chame de novo com `caminho` = a pasta onde o símbolo deve estar (ex.: 'pkg/kubelet'). "
                    "Se não souber a pasta, use web_search para descobrir e volte aqui."
                ),
            }

    raiz = getattr(sandbox, "workspace_root", "/workspace").rstrip("/")
    nome_pasta = f"{alvo.caminho.replace('/', '__')}@{ref}" + (f"~{esparso}" if esparso else "")
    pasta = f"{raiz}/{aj.codigo_pasta.strip('/')}/{alvo.host}/{re.sub(r'[^A-Za-z0-9._@~-]', '_', nome_pasta)}"
    eh_tag = como.startswith("tag ") or como == "commit pedido"
    feito = await _rodar(sandbox, c.TRECHO_PY, {
        "url": alvo.clone_url, "ref": ref, "dir": pasta, "renovar": not eh_tag, "esparso": esparso,
        "padroes": c.padroes_definicao(nome), "nome": nome, "qualificador": qualificador,
        "caminho": caminho, "limite": aj.codigo_achados_max, "timeout": aj.codigo_clone_timeout_s,
    }, aj.codigo_clone_timeout_s + 90)
    if not feito.get("ok"):
        return {"ok": False, "erro": f"clone/procura em {alvo.caminho} ({como}) falhou: {feito.get('erro')}"}
    sha = feito["sha"]

    base = {
        "repo": alvo.url,
        "referencia": como,
        "sha": sha,
        "versao_pedida": versao,
    }
    if fork:
        base["fork"] = fork
    if gh.arquivado:
        base["aviso_arquivado"] = "o repositório está ARQUIVADO (sem manutenção)"
    if origem and origem.ultima_no_registro and versao is None:
        base["ultima_no_registro"] = origem.ultima_no_registro

    achados = [c.Achado(a, int(n), t) for a, n, t in feito.get("achados") or []]
    qual_em = set(feito.get("qualificador_em") or []) if qualificador else None
    ordenados = c.ordenar(achados, pacote=pacote or alvo.caminho.split("/")[-1], qualificador_em=qual_em)

    if not ordenados:
        ocorr = feito.get("ocorrencias") or []
        return {
            "ok": True, **base, "definicao_achada": False,
            "ocorrencias": [
                {"onde": f"{a}:{n}", "linha": t.strip()[:200], "permalink": c.permalink(alvo, sha, a, n, n)}
                for a, n, t in ocorr[: aj.codigo_trechos_max * 2]
            ],
            "proximo_passo": (
                "A DEFINIÇÃO não foi achada nesta versão; isto são só lugares onde o nome aparece. Diga isso. "
                "Se o nome estiver errado ou for de outro pacote, tente de novo com o nome certo."
            ),
        }

    # Só importações (``var Router = require('./router')``): a definição é o que o
    # arquivo importado exporta. Segue o caminho relativo em código.
    if ordenados[0].tipo == "importação" and ordenados[0].importa_de:
        cands = c.candidatos_do_import(ordenados[0].arquivo, ordenados[0].importa_de)
        if cands:
            exp = await _rodar(sandbox, c.EXPORTA_PY, {"dir": pasta, "candidatos": cands, "rx": c._RE_EXPORTA}, 30)
            if exp.get("ok") and exp.get("linha"):
                ordenados.insert(0, c.Achado(
                    exp["arquivo"], int(exp["linha"]), exp.get("texto") or "", tipo="export",
                    motivos=[f"é o que {ordenados[0].arquivo} importa como {nome}"],
                ))
    definicoes = [a for a in ordenados if a.tipo != "importação"]
    escolhidos = (definicoes or ordenados)[: aj.codigo_trechos_max]
    ordenados = escolhidos + [a for a in ordenados if a not in escolhidos]
    linhas = await _rodar(sandbox, c.LINHAS_PY, {
        "dir": pasta, "pedidos": [[a.arquivo, a.linha, aj.codigo_trecho_linhas_max + 1] for a in escolhidos],
    }, 30)
    trechos = []
    for a, ls in zip(escolhidos, linhas.get("linhas") or [[] for _ in escolhidos]):
        n, cortado = c.fim_do_bloco(a.arquivo, ls, aj.codigo_trecho_linhas_max)
        n = max(n, 1)
        fim = a.linha + n - 1
        item = {
            "arquivo": a.arquivo,
            "linhas": f"{a.linha}-{fim}",
            "tipo": a.tipo,
            "trecho": "\n".join(ls[:n]) if ls else a.texto,
            "permalink": c.permalink(alvo, sha, a.arquivo, a.linha, fim),
        }
        if cortado:
            item["cortado"] = f"o bloco passa de {aj.codigo_trecho_linhas_max} linhas: o permalink mostra o resto"
        if a.motivos:
            item["observacao"] = ", ".join(a.motivos)
        trechos.append(item)
    resposta = {"ok": True, **base, "definicao_achada": True, "trechos": trechos}
    outros = ordenados[aj.codigo_trechos_max: aj.codigo_trechos_max + 5]
    if outros:
        resposta["outras_definicoes"] = [
            {"onde": f"{a.arquivo}:{a.linha}", "permalink": c.permalink(alvo, sha, a.arquivo, a.linha, a.linha)}
            for a in outros
        ]
    resposta["proximo_passo"] = (
        "Mostre o trecho como veio (ou a parte que responde à pergunta) com o `permalink`, e diga a "
        "versão/referência lida. O permalink usa o SHA: não troque pelo nome da tag nem pela branch. "
        + ("Diga que o repositório pedido é fork e qual é o oficial. " if fork and fork.get("oficial") else "")
        + ("Nenhuma versão foi pedida: diga que é a branch padrão de hoje. " if versao is None else "")
    ).strip()
    return resposta


# ── neo_codigo_versoes ──────────────────────────────────────────────────────


def por_versao(lista: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Da maior versão para a menor (não por data: ver ``codigo.chave_de_versao``)."""
    return sorted(lista, key=lambda x: c.chave_de_versao(x["versao"]), reverse=True)


def resumo_versoes(lista: list[dict[str, Any]]) -> tuple[dict | None, dict | None]:
    """``(maior estável, maior prévia ACIMA dela)``. Prévia abaixo da estável não é notícia."""
    ordem = por_versao(lista)
    estavel = next((x for x in ordem if not x["previa"]), None)
    previa = next((x for x in ordem if x["previa"]), None)
    if previa and estavel and c.chave_de_versao(previa["versao"]) <= c.chave_de_versao(estavel["versao"]):
        previa = None
    return estavel, previa


async def versoes(args: dict[str, Any], aj: Any, ua: str) -> dict[str, Any]:
    pacote = str(args.get("pacote") or "").strip()
    n = aj.codigo_versoes_max
    async with _cliente(aj, ua) as cli:
        origem, repo, erro = await _origem(
            cli, pacote, str(args.get("ecossistema") or ""), str(args.get("repo") or "").strip()
        )
        if erro and not origem:
            return {"ok": False, "erro": erro}
        gh = await c.info_github(cli, repo) if repo else None
        alvo = gh.oficial if gh else None
        releases, via = await c.releases_github(cli, alvo, n * 2) if alvo else ([], "")

    releases = por_versao(releases)
    registro = []
    if origem:
        registro = por_versao([{**v, "previa": c.eh_previa(v["versao"])} for v in origem.versoes_registro])
    if not releases and not registro:
        return {
            "ok": False,
            "erro": "nem o repositório nem o registro devolveram versões",
            "repo": alvo.url if alvo else None,
            "proximo_passo": "Não diga a versão de memória. Diga que não deu para conferir agora.",
        }

    resposta: dict[str, Any] = {"ok": True, "repo": alvo.url if alvo else None}
    fork = _fork(gh, False) if gh else None
    if fork:
        resposta["fork"] = fork
    if releases:
        est, prev = resumo_versoes(releases)
        resposta["releases"] = {
            "fonte": f"releases de {alvo.caminho} ({via})",
            "estavel": est,
            "previa_mais_nova": prev,
            "ultimas": releases[:n],
        }
    if registro:
        est, prev = resumo_versoes(registro)
        resposta["registro"] = {
            "fonte": f"{origem.via} ({pacote})",
            "estavel": est,
            "previa_mais_nova": prev,
            "ultimas": registro[:n],
        }
    r_est = (resposta.get("releases") or {}).get("estavel")
    g_est = (resposta.get("registro") or {}).get("estavel")
    if r_est and g_est and c.chave_de_versao(r_est["versao"]) != c.chave_de_versao(g_est["versao"]):
        resposta["divergencia"] = (
            f"a última release do repositório é {r_est['versao']} e a do {origem.via} é {g_est['versao']}: "
            "diga as duas (o pacote publicado é o que se instala)"
        )
    resposta["proximo_passo"] = (
        "Diga a ESTÁVEL como a versão atual, com a data; cite a prévia só se for mais nova e diga que é "
        "prévia. Não chame prévia (beta, rc, dev) de versão atual."
    )
    return resposta
