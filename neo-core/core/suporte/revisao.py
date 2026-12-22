"""G7 F4 — o job ``revisao``: do PR aberto pelo coder ao veredito, tudo orquestrado em código.

Quando o coder termina com PR, ``ciclo.registrar_resultado_do_coder`` enfileira um job
``kind="revisao"`` (um por volta) e o chamado vai a ``revisando``. Este runner:

1. lê o PR, os arquivos, os commits, o diff e o CI no GitHub (token de LEITURA);
2. espera o CI terminar (em código, até ``espera_ci_s``);
3. acha a issue do chamado pelo título (o ``Closes #N`` tem de ser DELA) e confere em código
   C5, C7, C8, S1–S5 (:mod:`conferencia`);
4. prova o C4 no sandbox (:mod:`revisao_sandbox`), a menos que o PR toque dependência,
   deploy ou scripts: aí o código dele nem roda;
5. chama o revisor (:mod:`revisor`, primeiro disponível da lista do ``neo.toml``);
6. o VEREDITO é do código (:func:`revisor.veredito_final`);
7. posta a review no GitHub (token de ESCRITA, corpo montado em código, sem dado de cliente)
   e avisa o chat com um texto também montado em código;
8. move o estado do chamado. Idempotente: o mesmo ``head_sha`` não é revisado duas vezes, e
   um chamado que já saiu de ``revisando`` (o Daniel mergeou) não é tocado.

Falha do NOSSO lado (GitHub fora, token, sandbox, todos os revisores) nunca vira "ajustes":
o chamado vai a ``aguardando_daniel`` com o motivo, e o coder não é incomodado.
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import datetime
from typing import Any, Awaitable, Callable

from core.suporte import estados
from core.suporte.ajuste import AjusteRecusado, enfileirar_ajuste
from core.suporte.conferencia import FALHOU, NAO_MEDIDO, Conferencia, Item, conferir
from core.suporte.github import GithubEscrita, GithubIndisponivel, GithubLeitura, PRVisto
from core.suporte.issue import IssueRecusada, conferir_sem_dado_de_cliente, texto_da_issue
from core.suporte.merge import MergeIndisponivel, api_do_pr
from core.suporte.painel import aviso
from core.suporte.revisao_sandbox import provar_c4
from core.suporte.revisor import (
    Parecer, PedidoDeRevisao, Revisor, RevisorNeo, TodosOsRevisoresFalharam, Veredito,
    revisar_com_reserva, veredito_final,
)
from db.models.agent_job import AgentJob

logger = logging.getLogger(__name__)

KIND_REVISAO = "revisao"
_PR_NUMERO = re.compile(r"/pull/(\d+)")
_PASSO_CI_S = 15
_ROTULO = {"aprovado": "APROVADO", "ajustes": "PEDE AJUSTES", "inconclusivo": "INCONCLUSIVO"}
_ICONE = {"ok": "✅", "falhou": "❌", "suspeito": "⚠️", "pendente": "⏳", "nao_medido": "➖"}


# ── texto, em código ─────────────────────────────────────────────────────

def corpo_da_review(v: Veredito, conf: Conferencia, parecer: Parecer | None, *, volta: int, head_sha: str) -> str:
    """O corpo da review no GitHub. Nada de dado de cliente: só códigos, arquivos e linhas."""
    linhas = [
        f"## Revisão do Neo: {_ROTULO[v.resultado]}",
        f"Revisão automática do Neo (pelo dono do repositório) · commit `{head_sha[:7]}` · volta {volta + 1}"
        + (f" · revisor: `{v.revisor}`" if v.revisor else ""),
        "",
        "### Conferência em código",
    ]
    for i in conf.itens:
        linhas.append(f"- {_ICONE.get(i.status, '•')} **{i}**" if i.status in ("falhou", "suspeito") else f"- {_ICONE.get(i.status, '•')} {i}")
    if parecer is not None:
        linhas += ["", f"### Revisor ({parecer.revisor or 'neo'})"]
        linhas.append(parecer.resumo or "(sem resumo)")
        if parecer.verificacoes:
            linhas.append("")
            linhas += [f"- {'✅' if x.ok else '❌'} **{x.codigo}** — {x.nota or '(sem nota)'}" for x in parecer.verificacoes]
        if parecer.itens:
            linhas.append("")
            linhas += [f"- **{i.codigo}**{' `' + i.arquivo + (':' + str(i.linha) if i.linha else '') + '`' if i.arquivo else ''}: {i.problema}" for i in parecer.itens]
    if v.resultado == "inconclusivo":
        linhas += ["", f"_Inconclusiva: {v.motivo}. O Daniel decide; o coder não foi acionado._"]
    return "\n".join(linhas)


def corpo_publicavel(corpo: str, v: Veredito, remetente: str, nomes: Any) -> str:
    """A review é pública: tira SÓ o trecho com dado de cliente e mantém a análise.

    PR #6 (21/11/2026): o cliente do ensaio era o próprio Daniel, o cabeçalho dizia "em
    nome do Daniel", e a guarda trocou a review INTEIRA por "os detalhes ficaram no chat".
    A explicação tem de estar no GitHub; só se a limpeza não bastar vai o texto curto.
    """
    from core.suporte.triagem import limpar_dado_de_cliente

    try:
        conferir_sem_dado_de_cliente(corpo, remetente, nomes)
        return corpo
    except IssueRecusada:
        pass
    limpo = limpar_dado_de_cliente(corpo, remetente, nomes)
    try:
        conferir_sem_dado_de_cliente(limpo, remetente, nomes)
        return limpo
    except IssueRecusada:
        return f"## Revisão do Neo: {_ROTULO[v.resultado]}\nOs detalhes ficaram no chat do Neo (o texto tinha dado de cliente que não pôde ser limpo)."


def _evento_do_github(resultado: str, modo: str) -> str:
    if modo == "approve":
        return {"aprovado": "APPROVE", "ajustes": "REQUEST_CHANGES"}.get(resultado, "COMMENT")
    return "COMMENT"


def texto_do_aviso(chamado_id: str, numero: int, v: Veredito, estado: str, *, url_da_review: str = "", aviso: str = "", max_voltas: int = 2, voltas: int = 0, teto: bool = False) -> str:
    cab = f"Revisão do PR #{numero} (chamado {chamado_id[:8]}): {_ROTULO[v.resultado]}"
    corpo: list[str] = []
    if v.resultado == "aprovado":
        corpo.append(f"Conferência em código inteira ok e o revisor ({v.revisor}) aprovou. {v.motivo}".strip())
    elif v.resultado == "ajustes":
        corpo.append(f"{v.motivo.capitalize()}:")
        corpo += [f"- {i}" for i in v.itens[:12]]
    else:
        corpo.append(f"Não consegui fechar a revisão: {v.motivo}.")
        corpo += [f"- {i}" for i in v.itens[:8]]
    if url_da_review:
        corpo.append(f"Review no GitHub: {url_da_review}")
    if aviso:
        corpo.append(f"Aviso: {aviso}")
    passos = {
        estados.AGUARDANDO_MERGE: "Estado: aguardando o seu merge. Nada foi publicado.",
        estados.AJUSTANDO: (
            f"Estado: ajustando (volta {voltas + 1} de {max_voltas}). Mandei os itens acima ao coder, na mesma "
            "sessão e na mesma branch; quando ele terminar eu reviso o commit novo sozinho."
        ),
    }
    if estado == estados.AGUARDANDO_DANIEL and v.resultado == "ajustes":
        if teto:
            corpo.append(
                f"Estado: aguardando você. Já foram {max_voltas} voltas de ajuste e o revisor ainda aponta problemas. "
                "Diga 'ajusta mesmo assim' (mando de novo ao coder) ou 'deixa' (encerro o chamado sem mexer no PR)."
            )
        else:
            corpo.append(
                "Estado: aguardando você. Os itens NÃO chegaram ao coder (motivo acima). Resolvido o motivo, "
                "diga 'ajusta mesmo assim' ou 'revisa o PR de novo'."
            )
    elif estado == estados.AGUARDANDO_DANIEL:
        # Inconclusivo é falha NOSSA: não tem teto de voltas nem coder envolvido.
        corpo.append(
            "Estado: aguardando você. Nada foi postado no GitHub e o coder não foi acionado. "
            "Resolvido o motivo acima, peça 'revisa o PR de novo'."
        )
    else:
        corpo.append(passos.get(estado, f"Estado: {estado}."))
    return cab + "\n\n" + "\n".join(corpo)


def numero_do_pr(url: str) -> int:
    m = _PR_NUMERO.search(url or "")
    if not m:
        raise GithubIndisponivel(f"não achei o número do PR em '{url}'.")
    return int(m.group(1))


# ── a issue do chamado ───────────────────────────────────────────────────

async def issue_do_chamado(leitura: GithubLeitura, pr: PRVisto, titulo_esperado: str) -> tuple[int | None, str]:
    """``(número, "")`` da issue que o PR fecha E que é a deste chamado (o título bate).

    O `Closes #N` do PR é texto de agente: sem conferir a issue, ele poderia fechar outra.
    ``(None, motivo)`` quando NÃO deu para ler alguma candidata (token sem Issues: read,
    rede): é falha nossa, e o C8 sai ``nao_medido``, nunca reprovado (PR #6, 21/11/2026:
    o token dava 403 em /issues e o C8 reprovou um PR correto).
    """
    candidatas = [int(n) for n in re.findall(r"(?<![\w])Closes\s+#(\d+)\b", pr.corpo)]
    esperado = " ".join((titulo_esperado or "").split()).lower()
    erro = ""
    for n in dict.fromkeys(candidatas):
        try:
            dado = await leitura.issue(n)
        except GithubIndisponivel as exc:
            erro = str(exc)
            continue
        if dado.get("pull_request"):
            continue  # é um PR, não uma issue
        if " ".join(str(dado.get("title") or "").split()).lower() == esperado:
            return n, ""
    return None, erro


# ── enfileirar ───────────────────────────────────────────────────────────

def novo_job_de_revisao(chamado: AgentJob, *, volta: int) -> AgentJob:
    """O job ``revisao`` de uma volta, no mesmo usuário e sessão do chamado."""
    info = dict((chamado.extra_metadata or {}).get("chamado") or {})
    return AgentJob(
        kind=KIND_REVISAO,
        title=f"Revisão do PR do chamado {str(chamado.id)[:8]}"[:150],
        spec_json={"chamado_id": str(chamado.id), "volta": int(volta), "pr_url": str(info.get("pr_url") or "")},
        user_id=chamado.user_id,
        session_id=chamado.session_id,
        status="queued",
        notify_policy="chat",
        progress_note="revisando",
    )


class RevisaoRecusada(Exception):
    """Não dá para pedir a revisão; a mensagem diz o porquê."""


#: De onde o Daniel pode pedir uma revisão nova.
PODE_REVISAR = frozenset({estados.PR_ABERTO, estados.AJUSTANDO, estados.AGUARDANDO_DANIEL, estados.AGUARDANDO_MERGE})


def escolher_para_revisar(chamados: list[AgentJob], ref: str = "") -> AgentJob:
    """O chamado a revisar de novo. Sem id, só se houver UM com PR que possa ser revisado."""
    ref = (ref or "").strip().lower()

    def _info(j: AgentJob) -> dict[str, Any]:
        return dict((j.extra_metadata or {}).get("chamado") or {})

    if ref:
        achados = [c for c in chamados if str(c.id).lower().startswith(ref)] if len(ref) >= 6 else []
        if len(achados) != 1:
            raise RevisaoRecusada(f"não achei um chamado único com o id '{ref}' (passe ao menos 6 caracteres).")
        return achados[0]
    candidatos = [c for c in chamados if _info(c).get("estado") in PODE_REVISAR and _info(c).get("pr_url")]
    if not candidatos:
        raise RevisaoRecusada("não há chamado com PR que possa ser revisado agora.")
    if len(candidatos) > 1:
        lista = "; ".join(str(c.id)[:8] for c in candidatos[:5])
        raise RevisaoRecusada(f"há {len(candidatos)} chamados com PR ({lista}); pergunte qual e passe o id.")
    return candidatos[0]


def pedir_revisao(chamado: AgentJob) -> tuple[dict[str, Any], AgentJob]:
    """``(extra_metadata novo, job)``: chamado em ``revisando`` e um job que revisa MESMO o commit já revisado."""
    info = dict((chamado.extra_metadata or {}).get("chamado") or {})
    estado = str(info.get("estado") or "")
    if estado == estados.REVISANDO:
        raise RevisaoRecusada("a revisão deste chamado já está rodando.")
    if estado not in PODE_REVISAR or not info.get("pr_url"):
        raise RevisaoRecusada(f"o chamado {str(chamado.id)[:8]} está em '{estado}' e não tem PR para revisar.")
    voltas = int(info.get("voltas") or 0)
    novo = estados.avancar(estado, "daniel_pediu_revisao", voltas=voltas).estado
    historico = list(info.get("historico") or []) + [{"estado": novo, "quando": datetime.utcnow().isoformat(timespec="seconds")}]
    meta = dict(chamado.extra_metadata or {})
    meta["chamado"] = {**info, "estado": novo, "historico": historico}
    meta["chamado"].pop("revisao_erro", None)
    job = novo_job_de_revisao(chamado, volta=voltas)
    job.spec_json = {**job.spec_json, "forcar": True}
    return meta, job


# ── o runner ─────────────────────────────────────────────────────────────

class _Parar(Exception):
    """Falha do nosso lado: vai a ``aguardando_daniel`` com este motivo."""


def build_revisao_runner(
    *,
    db: Any,
    get_store: Callable[[], Any],
    ajustes: Callable[[], Any],
    llm_factory: Callable[[], Awaitable[Any]],
    sandbox: Any = None,
    revisores_extras: dict[str, Revisor] | None = None,
    dormir: Callable[[float], Awaitable[None]] = asyncio.sleep,
    leitura_de: Callable[[str, str], Any] = GithubLeitura,
    escrita_de: Callable[[str, str], Any] = GithubEscrita,
    provar: Callable[..., Awaitable[Item]] = provar_c4,
) -> Callable[[AgentJob], Awaitable[dict]]:
    """Fecha as dependências e devolve ``run_revisao_job(job) -> dict``."""

    async def _token(rotulo: str, para: str) -> str:
        store = get_store()
        if store is None:
            raise _Parar("o cofre não está de pé (falta NEO_CRED_KEY)")
        achado = await store.resolve(rotulo)
        if achado is None:
            raise _Parar(f"não existe a credencial '{rotulo}' no cofre ({para})")
        info, segredo = achado
        if info.kind != "token":
            raise _Parar(f"a credencial '{rotulo}' é do tipo '{info.kind}', e precisa ser 'token'")
        return segredo

    async def _aguardar_ci(leitura: Any, numero: int, pr: PRVisto, cfg: Any, base: dict[str, Any]) -> tuple[PRVisto, Conferencia]:
        esperado = 0
        while True:
            conf = conferir(pr, issue_numero=base["issue_numero"], remetente=base["remetente"], nomes_citados=base["nomes"],
                            arquivos_de_dependencia=cfg.revisao.arquivos_de_dependencia, arquivos_proibidos=cfg.revisao.arquivos_proibidos)
            if not conf.esperando_ci or esperado >= cfg.revisao.espera_ci_s:
                return pr, conf
            await dormir(_PASSO_CI_S)
            esperado += _PASSO_CI_S
            pr = await leitura.ver(numero)

    async def _gravar(chamado: AgentJob, info: dict[str, Any], estado: str) -> None:
        meta = dict(chamado.extra_metadata or {})
        hist = list(info.get("historico") or [])
        if estado != (dict(meta.get("chamado") or {}).get("estado")):
            hist.append({"estado": estado, "quando": datetime.utcnow().isoformat(timespec="seconds")})
        meta["chamado"] = {**info, "estado": estado, "historico": hist}
        await db.update_agent_job(chamado.id, extra_metadata=meta, progress_note=estado)

    async def run_revisao_job(job: AgentJob) -> dict:
        cfg = ajustes().suporte
        spec = job.spec_json or {}
        saida: dict[str, Any] = {"notify_policy": "chat", "exit_code": 0}
        try:
            chamado = await db.get_agent_job(uuid.UUID(str(spec.get("chamado_id"))))
        except Exception:  # noqa: BLE001
            chamado = None
        if chamado is None:
            return {"status": "failed", "result_summary": "Revisão sem chamado: o job não aponta para um chamado existente.", "notify_policy": "silent"}
        # O bloco do chamado no #geral, não a conversa aberta (fai_20261209_529d).
        from core.suporte.painel import sessao_do_chamado

        _dono, bloco = await sessao_do_chamado(db, chamado)
        saida.update(user_id=chamado.user_id, session_id=bloco or chamado.session_id)
        info = dict((chamado.extra_metadata or {}).get("chamado") or {})
        if info.get("estado") != estados.REVISANDO:
            logger.info("[revisao] chamado %s já está em '%s': nada a revisar", chamado.id, info.get("estado"))
            return {**saida, "status": "completed", "result_summary": f"Chamado em '{info.get('estado')}': revisão dispensada.", "notify_policy": "silent"}

        volta = int(spec.get("volta") or 0)
        cid = str(chamado.id)
        try:
            resultado = await _revisar(chamado, info, cfg, volta, bool(spec.get("forcar")))
        except (_Parar, GithubIndisponivel, MergeIndisponivel, IssueRecusada) as exc:
            return await _parar(chamado, info, cfg, saida, f"{exc}", volta)
        except Exception as exc:  # noqa: BLE001 — a revisão nunca some calada
            logger.exception("[revisao] chamado %s quebrou", cid)
            return await _parar(chamado, info, cfg, saida, f"{type(exc).__name__}: {str(exc)[:200]}", volta)
        meta = {"texto_literal": resultado["aviso"], "revisao": resultado["resumo"],
                "aviso": aviso(resultado["estado"], f"Revisão do PR · {resultado['resumo'].get('titulo') or cid[:8]}")}
        return {**saida, "status": "completed", "result_summary": resultado["resumo"]["titulo"],
                "progress_note": resultado["estado"], "extra_metadata": meta}

    async def _parar(chamado: AgentJob, info: dict[str, Any], cfg: Any, saida: dict[str, Any], motivo: str, volta: int) -> dict:
        logger.warning("[revisao] chamado %s parou: %s", chamado.id, motivo)
        passo = estados.avancar(estados.REVISANDO, "revisor_falhou", voltas=int(info.get("voltas") or 0))
        try:
            await _gravar(chamado, {**info, "revisao_erro": motivo[:500]}, passo.estado)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[revisao] não gravei a parada do chamado %s: %s", chamado.id, exc)
        texto = (
            f"Revisão do PR do chamado {str(chamado.id)[:8]} NÃO fechou: {motivo[:300]}\n\n"
            "Nada foi dito ao coder e o PR segue como está. Estado: aguardando você."
        )
        return {**saida, "status": "failed", "result_summary": f"Revisão não fechou: {motivo[:200]}",
                "progress_note": passo.estado,
                "extra_metadata": {"texto_literal": texto,
                                   "aviso": aviso(passo.estado, f"Revisão do PR não fechou · chamado {str(chamado.id)[:8]}")}}

    async def _revisar(chamado: AgentJob, info: dict[str, Any], cfg: Any, volta: int, forcar: bool = False) -> dict[str, Any]:
        rev = cfg.revisao
        pr_url = str(info.get("pr_url") or "")
        if not cfg.github_credencial.strip():
            raise _Parar("`[suporte] github_credencial` (leitura) não está configurada")
        numero = numero_do_pr(pr_url)
        api_do_pr(pr_url, cfg.repo_remoto)  # o PR tem de ser do repositório configurado
        ficha = info.get("ficha")
        if not isinstance(ficha, dict):
            raise _Parar("o chamado não tem ficha gravada")
        remetente = str((chamado.spec_json or {}).get("de") or "")
        titulo, corpo_issue = texto_da_issue(ficha, remetente=remetente)

        leitura = leitura_de(await _token(cfg.github_credencial, "leitura"), cfg.repo_remoto)
        pr = await leitura.ver(numero)
        ja = {r.get("sha"): r for r in info.get("revisoes") or []}
        if pr.head_sha in ja and not forcar:
            # O chamado está em `revisando` (pré-condição do runner) e o commit já foi revisado.
            # Ficar aqui deixava o chamado preso em `revisando` para sempre.
            anterior = ja[pr.head_sha]
            if anterior.get("resultado") == "aprovado":
                passo = estados.avancar(estados.REVISANDO, "revisor_aprovou", voltas=int(info.get("voltas") or 0))
                passo = estados.avancar(passo.estado, "sem_preview", voltas=passo.voltas)
                await _gravar(chamado, info, passo.estado)
                return {"estado": passo.estado,
                        "aviso": f"O PR #{numero} no commit {pr.head_sha[:7]} já foi revisado e aprovado; segue aguardando o seu merge.",
                        "resumo": {"titulo": f"PR #{numero} já revisado neste commit", **anterior}}
            # Pediu ajustes e o commit não mudou: o coder terminou o ajuste SEM empurrar nada.
            raise _Parar(
                f"o coder terminou o ajuste sem commit novo: o PR #{numero} continua no commit "
                f"{pr.head_sha[:7]}, já revisado ({ja[pr.head_sha].get('resultado')}). Veja o relatório dele; "
                "diga 'ajusta mesmo assim', 'revisa o PR de novo' ou 'deixa'"
            )
        if pr.estado != "open":
            raise _Parar(f"o PR #{numero} não está aberto ({'mergeado' if pr.mergeado else pr.estado})")

        issue_numero, erro_issue = await issue_do_chamado(leitura, pr, titulo)
        base = {"issue_numero": issue_numero, "remetente": remetente, "nomes": ficha.get("nomes_citados") or []}
        pr, conf = await _aguardar_ci(leitura, numero, pr, cfg, base)
        if issue_numero is None and erro_issue:
            conf = conf.com(Item("C8", NAO_MEDIDO, f"não consegui ler a issue citada no `Closes #N`: {erro_issue}"))
        elif issue_numero is None:
            conf = conf.com(Item("C8", FALHOU, "o PR não fecha a issue deste chamado: nenhuma `Closes #N` aponta para uma issue com o título dela"))

        # O código do PR só roda no sandbox se ele não mexe em dependência, deploy nem scripts.
        barrado = [i for i in conf.itens if i.codigo in ("S3", "S4") and i.status == FALHOU]
        if barrado:
            conf = conf.com(Item("C4", NAO_MEDIDO, "não rodei o código do PR: ele toca dependência, rede, deploy ou scripts (S3/S4)"))
        elif sandbox is None:
            conf = conf.com(Item("C4", NAO_MEDIDO, "o sandbox não está de pé"))
        else:
            conf = conf.com(await provar(pr, leitura, sandbox, sufixos=tuple(rev.sufixos_de_teste),
                                         pasta=rev.pasta_de_trabalho, timeout_s=rev.sandbox_timeout_s))

        regras_md = await leitura.arquivo(cfg.regras_arquivo, pr.base_sha)
        normas_md = await leitura.arquivo("NORMAS.md", pr.base_sha)
        pedido = PedidoDeRevisao(
            pr_numero=numero, head_sha=pr.head_sha, issue_titulo=titulo, issue_corpo=corpo_issue,
            regras_md=regras_md, normas_md=normas_md, diff=pr.diff[: rev.teto_diff_chars], arquivos=pr.arquivos,
            conferencia=conf, volta=volta, diff_cortado=len(pr.diff) > rev.teto_diff_chars,
        )
        revisores: dict[str, Revisor] = {"neo": RevisorNeo(llm_factory, teto_diff=rev.teto_diff_chars), **(revisores_extras or {})}
        try:
            parecer: Parecer | None = await revisar_com_reserva(revisores, list(rev.revisores), pedido)
        except TodosOsRevisoresFalharam as exc:
            raise _Parar(f"nenhum revisor conseguiu opinar ({exc})") from exc
        v = veredito_final(conf, parecer, diff_cortado=pedido.diff_cortado)

        url_review, aviso = "", ""
        if v.resultado != "inconclusivo" and rev.github_credencial_review.strip():
            corpo = corpo_da_review(v, conf, parecer, volta=volta, head_sha=pr.head_sha)
            corpo = corpo_publicavel(corpo, v, remetente, ficha.get("nomes_citados") or [])
            try:
                escrita = escrita_de(await _token(rev.github_credencial_review, "escrita"), cfg.repo_remoto)
                postada = await escrita.postar_review(numero, pr.head_sha, _evento_do_github(v.resultado, rev.evento_review), corpo)
                url_review = postada.get("html_url", "")
            except (_Parar, GithubIndisponivel) as exc:
                aviso = f"a review não foi postada no GitHub ({exc})"
        elif v.resultado != "inconclusivo":
            aviso = "`github_credencial_review` não está configurada: a review não foi postada no GitHub"

        voltas = int(info.get("voltas") or 0)
        if v.resultado == "aprovado":
            passo = estados.avancar(estados.REVISANDO, "revisor_aprovou", voltas=voltas)
            passo = estados.avancar(passo.estado, "sem_preview", voltas=passo.voltas)
        elif v.resultado == "ajustes":
            passo = estados.avancar(estados.REVISANDO, "revisor_pediu_ajuste", voltas=voltas, max_voltas=cfg.max_voltas_revisao)
        else:
            passo = estados.avancar(estados.REVISANDO, "revisao_inconclusiva", voltas=voltas)

        registro = {"sha": pr.head_sha, "volta": volta, "resultado": v.resultado, "revisor": v.revisor,
                    "review_url": url_review, "quando": datetime.utcnow().isoformat(timespec="seconds")}
        novo = {**info, "voltas": passo.voltas, "revisoes": list(info.get("revisoes") or []) + [registro],
                "issue_numero": issue_numero, "ajustes_pedidos": v.itens if v.resultado == "ajustes" else []}
        novo.pop("revisao_erro", None)
        await _gravar(chamado, novo, passo.estado)
        estado_final = passo.estado
        # G8: dentro do teto, os itens viram um ajuste do coder, por código (core/suporte/ajuste.py).
        if passo.estado == estados.AJUSTANDO:
            try:
                ajuste = await enfileirar_ajuste(
                    db, chamado, novo, v.itens, numero_pr=numero, volta=passo.voltas + 1, max_voltas=cfg.max_voltas_revisao,
                )
                novo = {**novo, "coder_job_id": str(ajuste.id), "ajuste_enviado_em": datetime.utcnow().isoformat(timespec="seconds")}
                await _gravar(chamado, novo, estados.AJUSTANDO)
            except Exception as exc:  # noqa: BLE001 — sem o ajuste o chamado não pode ficar parado em `ajustando`
                estado_final = estados.avancar(estados.AJUSTANDO, "ajuste_nao_enviado").estado
                motivo = str(exc) if isinstance(exc, AjusteRecusado) else f"{type(exc).__name__}: {str(exc)[:160]}"
                novo = {**novo, "revisao_erro": f"o ajuste não foi enviado ao coder: {motivo}"}
                await _gravar(chamado, novo, estado_final)
                aviso = (aviso + "; " if aviso else "") + f"o ajuste NÃO chegou ao coder ({motivo})"
        logger.info("[revisao] chamado %s: PR #%s %s → %s", chamado.id, numero, v.resultado, estado_final)
        return {
            "estado": estado_final,
            "aviso": texto_do_aviso(str(chamado.id), numero, v, estado_final, url_da_review=url_review, aviso=aviso,
                                    max_voltas=cfg.max_voltas_revisao, voltas=passo.voltas, teto=passo.pergunta),
            "resumo": {"titulo": f"PR #{numero}: {_ROTULO[v.resultado].lower()}", **registro},
        }

    return run_revisao_job
