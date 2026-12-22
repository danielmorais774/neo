"""G11 — fechar o chamado e avisar a equipe, com o e-mail escrito POR CÓDIGO.

No 2º take (21/11) o Daniel disse "problema foi corrigido, pode avisar por e-mail"
e o cérebro redigiu a mensagem sozinho. Escreveu para o cliente (não para a
equipe) e prometeu o reembolso, que é do suporte (R5). Então o e-mail de
fechamento sai daqui: o texto vem da FICHA gravada, o destino é o alias da
equipe da própria caixa (`caixa+equipe@dominio`), e o modelo só diz "feche".

O que o e-mail afirma é só o que o código sabe: o PR que o coder abriu e que o
Daniel confirmou. Não diz "conferi no site" (isso é o G9, que não existe) nem
"revisado" (G7).
"""

from __future__ import annotations

import re
from datetime import datetime
from email.utils import parseaddr
from typing import Any, Awaitable, Callable

from core.suporte import estados
from db.models.agent_job import AgentJob

#: Estados de onde o Daniel pode dar o chamado por corrigido (há PR de um coder).
COM_CORRECAO = frozenset({
    estados.PR_ABERTO, estados.REVISANDO, estados.AJUSTANDO, estados.VERIFICANDO_PREVIEW,
    estados.AGUARDANDO_DANIEL, estados.AGUARDANDO_MERGE,
})
#: Estados de onde a resposta ao cliente segue para o suporte (não é bug).
COM_RESPOSTA = frozenset({estados.RESPOSTA_PRONTA})

_PR_NUMERO = re.compile(r"/pull/(\d+)")


class FechamentoRecusado(Exception):
    """Não dá para fechar; a mensagem diz ao modelo (e ao Daniel) o porquê."""


def _info(job: AgentJob) -> dict[str, Any]:
    return dict((job.extra_metadata or {}).get("chamado") or {})


def _rotulo(job: AgentJob) -> str:
    return f"{str(job.id)[:8]} ({str((job.spec_json or {}).get('assunto') or '(sem assunto)')[:60]})"


def _linha(texto: Any, teto: int = 400) -> str:
    return " ".join(str(texto or "").split())[:teto]


#: Estados de onde o Daniel pode encerrar SEM e-mail ("descarta", "não é chamado"): os que
#: têm ``daniel_encerrou`` na tabela de ``estados.py``. Sem isto, um ``suspeito`` ou uma
#: ``resposta_pronta`` que não merece resposta ficava no contexto de toda conversa.
ENCERRAVEIS = frozenset({
    estados.FICHA_PRONTA, estados.RESPOSTA_PRONTA, estados.SUSPEITO,
    estados.AGUARDANDO_DANIEL, estados.AGUARDANDO_MERGE,
})


def encerrar_sem_email(chamados: list[AgentJob], ref: str = "") -> tuple[AgentJob, dict[str, Any]]:
    """``(chamado, extra_metadata novo)`` do chamado encerrado sem aviso a ninguém."""
    if (ref or "").strip():
        chamado = escolher_chamado(chamados, ref)
    else:
        candidatos = [c for c in chamados if _info(c).get("estado") in ENCERRAVEIS]
        if not candidatos:
            raise FechamentoRecusado("não há chamado aberto esperando você para encerrar.")
        if len(candidatos) > 1:
            lista = "; ".join(_rotulo(c) for c in candidatos[:5])
            raise FechamentoRecusado(f"há {len(candidatos)} chamados abertos ({lista}). Pergunte ao Daniel qual e passe o id.")
        chamado = candidatos[0]
    info = _info(chamado)
    estado = str(info.get("estado") or "")
    if estado not in ENCERRAVEIS:
        raise FechamentoRecusado(f"o chamado {str(chamado.id)[:8]} está em '{estado}' e não se encerra daí sem e-mail.")
    novo = estados.avancar(estado, "daniel_encerrou", voltas=int(info.get("voltas") or 0)).estado
    quando = datetime.utcnow().isoformat(timespec="seconds")
    meta = dict(chamado.extra_metadata or {})
    meta["chamado"] = {**info, "estado": novo,
                       "historico": list(info.get("historico") or []) + [{"estado": novo, "quando": quando}]}
    return chamado, meta


def fechaveis(chamados: list[AgentJob]) -> list[AgentJob]:
    return [c for c in chamados if _info(c).get("estado") in COM_CORRECAO | COM_RESPOSTA]


def escolher_chamado(chamados: list[AgentJob], ref: str = "") -> AgentJob:
    """O chamado a fechar. Sem referência, só se houver UM que possa ser fechado."""
    ref = (ref or "").strip().lower()
    if ref:
        if len(ref) < 6:
            raise FechamentoRecusado("o id do chamado precisa de pelo menos 6 caracteres.")
        achados = [c for c in chamados if str(c.id).lower().startswith(ref)]
        if not achados:
            raise FechamentoRecusado(f"não achei o chamado '{ref}'.")
        if len(achados) > 1:
            raise FechamentoRecusado(f"'{ref}' casa com mais de um chamado; passe mais caracteres do id.")
        return achados[0]
    candidatos = fechaveis(chamados)
    if not candidatos:
        raise FechamentoRecusado("não há chamado com PR aberto ou resposta pronta para fechar.")
    if len(candidatos) > 1:
        lista = "; ".join(_rotulo(c) for c in candidatos[:5])
        raise FechamentoRecusado(f"há {len(candidatos)} chamados para fechar ({lista}). Pergunte ao Daniel qual e passe o id.")
    return candidatos[0]


def _nome_do_cliente(spec: dict[str, Any]) -> str:
    nome = parseaddr(str(spec.get("de") or ""))[0].strip()
    return _linha(nome, 80) or "o cliente"


def _citar(texto: str) -> str:
    return "\n".join(f'> {l}' if l.strip() else ">" for l in texto.splitlines())


def montar_email(chamado: AgentJob, *, merge_visto_em: str = "") -> tuple[str, str]:
    """``(assunto, corpo)`` do aviso à equipe, só com o que a ficha e o chamado sabem."""
    info, spec = _info(chamado), chamado.spec_json or {}
    estado = str(info.get("estado") or "")
    ficha = info.get("ficha")
    if not isinstance(ficha, dict):
        raise FechamentoRecusado("o chamado não tem ficha gravada.")
    cliente = _nome_do_cliente(spec)
    assunto_original = _linha(spec.get("assunto"), 120) or "(sem assunto)"
    resumo = _linha(ficha.get("resumo"), 300)
    regra = _linha(ficha.get("regra"), 10)
    esperado = _linha(ficha.get("esperado"))
    atual = _linha(ficha.get("atual"))
    resposta = str(ficha.get("resposta_sugerida") or "").strip()
    pedidos = [_linha(p) for p in (ficha.get("pedidos_para_suporte") or []) if _linha(p)]

    if estado in COM_CORRECAO:
        pr = str(info.get("pr_url") or "").strip()
        if not pr:
            raise FechamentoRecusado("o chamado não tem o PR do coder gravado.")
        numero = _PR_NUMERO.search(pr)
        titulo = _linha(ficha.get("titulo") or resumo, 90)
        assunto = f"[Resolvido] {titulo}" + (f" (PR #{numero.group(1)})" if numero else "")
        linhas = [
            "Equipe,",
            "",
            f"O que {cliente} relatou em \"{assunto_original}\" procede: {resumo}",
        ]
        if regra and esperado:
            linhas += ["", f"Regra {regra}: {esperado}"]
        if atual:
            linhas.append(f"O que o site fazia: {atual}")
        linhas += [
            "",
            f"Correção: {pr}",
            (
                f"O GitHub registra o merge desse PR em {_linha(merge_visto_em, 40)}. Este aviso não inclui "
                "conferência automática do site no ar."
                if merge_visto_em
                else "O Daniel confirmou que ela foi publicada. Este aviso não inclui conferência automática do site."
            ),
        ]
        if ficha.get("pedido_de_reembolso"):
            linhas += [
                "",
                "Com vocês: o cliente pediu reembolso/compensação. Pela R5, isso é decisão do suporte; "
                "nada foi prometido a ele.",
            ]
        if pedidos:
            linhas += ["", "Para o suporte:"] + [f"- {p}" for p in pedidos]
        if resposta:
            linhas += ["", "Texto sugerido para o cliente (rascunho, vocês decidem se e como enviar):", _citar(resposta)]
        return assunto, "\n".join(linhas) + "\n"

    if estado in COM_RESPOSTA:
        assunto = f"[Para responder] {assunto_original}"
        linhas = ["Equipe,", "", f"{cliente} escreveu \"{assunto_original}\". {resumo}"]
        if regra and esperado:
            linhas += ["", f"Regra {regra}: {esperado}"]
        if pedidos:
            linhas += ["", "O que precisa de vocês:"] + [f"- {p}" for p in pedidos]
        if resposta:
            linhas += ["", "Texto sugerido para o cliente (rascunho, vocês decidem se e como enviar):", _citar(resposta)]
        linhas += ["", "Nada foi respondido ao cliente."]
        return assunto, "\n".join(linhas) + "\n"

    raise FechamentoRecusado(f"o chamado {_rotulo(chamado)} está em '{estado}': não há o que avisar à equipe.")


def meta_depois_de_fechar(chamado: AgentJob, *, para: str, message_id: str = "") -> dict[str, Any]:
    """O ``extra_metadata`` com o chamado já encerrado e o registro do aviso."""
    info = _info(chamado)
    estado = str(info.get("estado") or "")
    evento = "resposta_enviada" if estado in COM_RESPOSTA else "correcao_confirmada"
    novo = estados.avancar(estado, evento, voltas=int(info.get("voltas") or 0)).estado
    quando = datetime.utcnow().isoformat(timespec="seconds")
    historico = list(info.get("historico") or []) + [{"estado": novo, "quando": quando}]
    meta = dict(chamado.extra_metadata or {})
    meta["chamado"] = {
        **info,
        "estado": novo,
        "historico": historico,
        "equipe_avisada": {"para": para, "quando": quando, "message_id": message_id},
    }
    return meta


def equipe_do_endereco(caixa: str, alias: str = "equipe") -> str:
    """``conta2@example.com`` → ``conta3@example.com`` (cai na mesma caixa)."""
    local, _, dominio = (caixa or "").strip().partition("@")
    if not local or not dominio:
        raise FechamentoRecusado("não sei o endereço da caixa de suporte para montar o da equipe.")
    local = local.split("+", 1)[0]
    return f"{local}+{alias}@{dominio}"


EnviarEquipe = Callable[[str, str], Awaitable[dict[str, Any]]]


def build_enviar_equipe(*, get_store: Callable[[], Any], ajustes: Callable[[], Any]) -> EnviarEquipe:
    """``enviar(assunto, corpo)`` pela caixa de suporte, SEMPRE para o alias da equipe."""

    async def enviar(assunto: str, corpo: str) -> dict[str, Any]:
        from core.mailbox.tools import MailboxToolExecutor

        store = get_store()
        if store is None:
            raise FechamentoRecusado("o cofre de credenciais não está de pé (falta NEO_CRED_KEY).")
        cfg = ajustes().suporte
        caixa = MailboxToolExecutor(store)
        conn, _ = await caixa._smtp(cfg.credencial or None)  # noqa: SLF001 — só para saber a caixa
        para = equipe_do_endereco(conn["address"], cfg.equipe_alias)
        r = await caixa._send({"para": para, "assunto": assunto, "corpo": corpo, "credential": cfg.credencial or None})  # noqa: SLF001
        if not r.get("ok"):
            raise FechamentoRecusado(f"o e-mail não saiu: {r.get('error')}")
        return {"para": para, "message_id": str(r.get("message_id") or "")}

    return enviar
