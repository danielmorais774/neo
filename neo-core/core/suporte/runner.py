"""G3 — o runner do job ``kind="chamado"``: do e-mail novo à ficha entregue.

O vigia (G1) abriu o job com o ``uid`` do e-mail. Aqui, em ordem:

1. lê o e-mail inteiro na caixa (o corpo só entra AGORA, nunca no job);
2. lê o ``REGRAS.md`` do repositório;
3. triagem (G2): o modelo classifica, o código decide;
4. a máquina de estados (``estados.py``) diz onde o chamado para;
5. entrega a ficha no bloco DO CHAMADO no #geral (``chamado:<id>``), em texto
   montado POR CÓDIGO (``texto_literal``, sem redator): o modelo escreveu a ficha,
   mas não reescreve o aviso que o Daniel lê. O aviso sai por popup e pela ilha da
   notch (``painel.aviso``), nunca na conversa que estiver aberta (fai_20261209_529d).

Hoje o chamado para em ``ficha_pronta`` (bug), ``resposta_pronta`` (não é bug ou
falta informação) ou ``suspeito``, à espera do Daniel. O que não é chamado
(``fora_do_escopo``: boas-vindas, propaganda) vai a ``descartado`` em silêncio: sem
bloco, sem ficha, sem aviso; fica só o job, com o motivo. Quem anda dali em diante
é G4 a G11. O job termina ``completed`` e o estado vive em
``extra_metadata["chamado"]``; ``chamado`` é um job que reata (um reinício no
meio refaz a triagem, que não tem efeito colateral).

Falha (caixa, regras, modelo) também AVISA no chat, com o motivo: um chamado que
some calado é pior que um que falha alto.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any, Awaitable, Callable

from core.mailbox.client import MailboxError, get_message
from core.suporte import estados
from core.suporte.painel import aviso
from core.suporte.regras import RegrasIndisponiveis, ler_regras, ler_regras_do_mac, ler_regras_do_zion
from core.suporte.triagem import Ficha, ModeloJson, TriagemInvalida, triar
from core.suporte.vigia import coordenadas_da_caixa
from db.models.agent_job import AgentJob

logger = logging.getLogger(__name__)

_ROTULO_CLASSE = {
    "bug": "Bug",
    "nao_e_bug": "Não é bug",
    "falta_informacao": "Falta informação",
    "suspeito": "SUSPEITO",
}

_LINHA_DA_ILHA = {
    estados.FICHA_PRONTA: "Chamado novo · {classe}: {assunto}",
    estados.RESPOSTA_PRONTA: "Chamado novo · {classe}: {assunto}",
    estados.SUSPEITO: "E-mail suspeito no suporte: {assunto}",
    estados.TRIAGEM_FALHOU: "Chamado não triado: {assunto}",
}

_PROXIMO_PASSO = {
    estados.FICHA_PRONTA: (
        "Estado: ficha pronta. Falta a sua decisão: diga 'abre a correção' para o coder publicar a "
        "issue e abrir o PR (o merge continua sendo seu)."
    ),
    estados.RESPOSTA_PRONTA: (
        "Estado: resposta pronta para o suporte. O envio ainda é manual: nada foi mandado ao cliente."
    ),
    estados.SUSPEITO: "Estado: suspeito. Não responda. Nenhum agente foi chamado e nada foi aberto.",
}


def _linha(texto: Any, teto: int = 300) -> str:
    return " ".join(str(texto or "").split())[:teto]


def texto_do_aviso(spec: dict[str, Any], ficha: Ficha, estado: str, chamado_id: str = "") -> str:
    """O aviso do chat, em código. O corpo do e-mail NÃO entra."""
    cabecalho = [
        f"Chamado novo: {_linha(spec.get('assunto'), 120) or '(sem assunto)'}",
        *([f"Id do chamado: {chamado_id[:8]}"] if chamado_id else []),
        f"De: {_linha(spec.get('de'), 120)}",
    ]
    classe = _ROTULO_CLASSE.get(ficha.classe, ficha.classe)
    cabecalho.append(f"Classe: {classe}" + (f" ({ficha.regra})" if ficha.regra else ""))
    corpo: list[str] = [f"Resumo: {ficha.resumo}"]

    if ficha.classe == "suspeito":
        corpo.append("Por que é suspeito:")
        corpo += [f"- {m}" for m in ficha.motivos_suspeita]
    else:
        if ficha.reproducao:
            corpo.append("Como reproduzir:")
            corpo += [f"{i}. {p}" for i, p in enumerate(ficha.reproducao, 1)]
        if ficha.esperado:
            corpo.append(f"Pela regra: {ficha.esperado}")
        if ficha.atual:
            corpo.append(f"No site: {ficha.atual}")
        if ficha.pedido_de_reembolso:
            corpo.append(
                "O cliente pede reembolso. Isso é decisão do suporte (R5): não vai para o código "
                "e ninguém promete nada ao cliente antes."
            )
        if ficha.pedidos_para_suporte:
            corpo.append("Para o suporte:")
            corpo += [f"- {p}" for p in ficha.pedidos_para_suporte]
        if ficha.resposta_sugerida:
            corpo.append("Rascunho de resposta ao cliente (para o suporte enviar):")
            corpo.append("> " + ficha.resposta_sugerida.replace("\n", "\n> "))
        if ficha.sugestao_de_melhoria:
            corpo.append(f"Sugestão de melhoria: {ficha.sugestao_de_melhoria}")
    if ficha.avisos:
        corpo += [f"Aviso: {a}" for a in ficha.avisos]
    corpo.append(_PROXIMO_PASSO.get(estado, f"Estado: {estado}."))
    return "\n".join(cabecalho) + "\n\n" + "\n".join(corpo)


def linha_da_ilha(spec: dict[str, Any], estado: str, ficha: Ficha | None = None) -> str:
    """Uma linha para a ilha da notch: o que chegou e o que é. Sem corpo do e-mail."""
    classe = ""
    if ficha is not None:
        classe = _ROTULO_CLASSE.get(ficha.classe, ficha.classe) + (f" ({ficha.regra})" if ficha.regra else "")
    assunto = (ficha.titulo if ficha is not None and ficha.titulo else "") or spec.get("assunto")
    modelo = _LINHA_DA_ILHA.get(estado, "Chamado: {assunto}")
    return modelo.format(classe=classe, assunto=_linha(assunto, 90) or "(sem assunto)")


def texto_da_falha(spec: dict[str, Any], motivo: str) -> str:
    return (
        f"Chamado não triado: {_linha(spec.get('assunto'), 120) or '(sem assunto)'}\n"
        f"De: {_linha(spec.get('de'), 120)}\n\n"
        f"Motivo: {_linha(motivo, 400)}\n"
        "O e-mail continua na caixa; nada foi aberto nem respondido."
    )


def build_chamado_runner(
    *,
    db: Any,
    get_store: Callable[[], Any],
    ajustes: Callable[[], Any],
    llm_factory: Callable[[], Awaitable[ModeloJson]],
    ler_mensagem: Callable[..., Awaitable[dict[str, Any] | None]] = get_message,
    regras: Callable[[Any], Awaitable[str]] | None = None,
    coordenadas: Callable[[str | None], Awaitable[tuple[dict[str, Any], str]]] | None = None,
) -> Callable[[AgentJob], Awaitable[dict]]:
    """Fecha as dependências e devolve ``run_chamado_job(job) -> dict``."""

    async def _conexao(rotulo: str | None) -> dict[str, Any]:
        if coordenadas is not None:
            conn, _ = await coordenadas(rotulo)
        else:
            conn, _ = await coordenadas_da_caixa(get_store, rotulo)
        return conn

    async def _ler_regras(cfg: Any) -> str:
        """A fonte vem do `[suporte] regras_fonte`; `regras` é a costura dos testes."""
        if regras is not None:
            return await regras(cfg)
        if cfg.regras_fonte == "github":
            return await ler_regras(remoto=cfg.repo_remoto, branch=cfg.repo_branch, arquivo=cfg.regras_arquivo)
        if cfg.regras_fonte == "zion":
            try:
                return await ler_regras_do_zion(registro_id=cfg.regras_zion_id)
            except RegrasIndisponiveis as exc_zion:
                # O Mac é a reserva, e ela é DITA no log: trocar de fonte calado
                # esconderia um espelho quebrado ou desatualizado.
                logger.warning("[suporte] regras pelo Zion falharam (%s); tentando o Mac", exc_zion)
                try:
                    return await ler_regras_do_mac(db=db, pasta=cfg.repo_pasta, arquivo=cfg.regras_arquivo)
                except RegrasIndisponiveis as exc_mac:
                    raise RegrasIndisponiveis(f"Zion: {exc_zion} | Mac: {exc_mac}") from exc_mac
        return await ler_regras_do_mac(db=db, pasta=cfg.repo_pasta, arquivo=cfg.regras_arquivo)

    async def _destino(job: AgentJob) -> dict[str, Any]:
        """Dono e sessão do aviso: o bloco ``chamado:<id>`` no #geral (core/suporte/painel.py).

        Só é chamado quando HÁ aviso: o e-mail descartado não abre bloco. Sem bloco, o
        aviso sai sem conversa (popup e ilha), e nunca na conversa que estiver aberta.
        """
        from core.suporte.painel import sessao_do_chamado

        dono, sid = await sessao_do_chamado(db, job)
        achado: dict[str, Any] = {}
        if dono is not None and job.user_id is None:
            achado["user_id"] = dono
        if sid is not None:
            achado["session_id"] = sid
        return achado

    def _meta(job: AgentJob, **chamado: Any) -> dict[str, Any]:
        atual = dict(job.extra_metadata or {})
        antigo = dict(atual.get("chamado") or {})
        historico = list(antigo.get("historico") or [])
        if chamado.get("estado") and chamado["estado"] != antigo.get("estado"):
            historico.append({"estado": chamado["estado"], "quando": datetime.utcnow().isoformat(timespec="seconds")})
        atual["chamado"] = {**antigo, **chamado, "historico": historico}
        return atual

    async def _falhar(job: AgentJob, spec: dict[str, Any], motivo: str) -> dict:
        logger.warning("[suporte] chamado %s não triado: %s", job.id, motivo)
        passo = estados.avancar(estados.TRIANDO, "triagem_falhou")
        meta = _meta(job, estado=passo.estado, erro=_linha(motivo, 500))
        meta["texto_literal"] = texto_da_falha(spec, motivo)
        meta["aviso"] = aviso(passo.estado, linha_da_ilha(spec, passo.estado))
        destino = await _destino(job)
        return {
            "status": "failed",
            "result_summary": f"Chamado não triado: {_linha(motivo, 300)}",
            "notify_policy": "chat",
            "progress_note": passo.estado,
            "extra_metadata": meta,
            **destino,
        }

    async def run_chamado_job(job: AgentJob) -> dict:
        spec = job.spec_json or {}
        config = ajustes()
        cfg = config.suporte
        epoch = (job.extra_metadata or {}).get("email_watch_uidvalidity")
        if epoch is not None and (not config.email_watch.enabled or config.email_watch.mode != "on"):
            return {"status": "cancelled", "notify_policy": "silent",
                    "result_summary": "O vigia está em sombra ou desligado."}
        uid = str(spec.get("uid") or "").strip()
        rotulo = cfg.credencial or None
        if not uid:
            return await _falhar(job, spec, "o job não tem o id do e-mail")

        passo = estados.avancar(estados.RECEBIDO, "iniciar_triagem")
        try:
            await db.update_agent_job(
                job.id, progress_note=passo.estado, extra_metadata=_meta(job, estado=passo.estado)
            )
        except Exception as exc:  # noqa: BLE001 — o andamento é conveniência
            logger.debug("[suporte] andamento do chamado não gravou: %s", exc)

        try:
            if epoch is None:
                conn = await _conexao(rotulo)
                mensagem = await ler_mensagem(**conn, uid=uid)
            else:
                from core.mailbox.tools import MailboxToolExecutor

                conn, _ = await MailboxToolExecutor(get_store()).mailbox_for_address(spec["caixa"])
                mensagem = await ler_mensagem(**conn, uid=uid, expected_epoch=epoch)
        except MailboxError as exc:
            return await _falhar(job, spec, f"não consegui ler o e-mail: {exc}")
        if not mensagem:
            return await _falhar(job, spec, "o e-mail não está mais na caixa")

        try:
            texto_regras = await _ler_regras(cfg)
        except RegrasIndisponiveis as exc:
            return await _falhar(job, spec, f"não consegui ler as regras: {exc}")

        try:
            llm = await llm_factory()
            ficha = await asyncio.wait_for(
                triar(
                    llm,
                    de=str(mensagem.get("de") or spec.get("de") or ""),
                    assunto=str(mensagem.get("assunto") or spec.get("assunto") or ""),
                    texto=str(mensagem.get("texto") or ""),
                    regras_md=texto_regras,
                ),
                timeout=cfg.triagem_timeout_s,
            )
        except TriagemInvalida as exc:
            return await _falhar(job, spec, str(exc))
        except asyncio.TimeoutError:
            return await _falhar(job, spec, f"a triagem passou de {cfg.triagem_timeout_s}s")
        except Exception as exc:  # noqa: BLE001 — provedor fora do ar, chave, rede
            return await _falhar(job, spec, f"a triagem falhou: {type(exc).__name__}: {exc}")

        if mensagem.get("anexos"):
            ficha.avisos.append("o e-mail tem anexos; a triagem não os leu")
        if mensagem.get("truncado"):
            ficha.avisos.append("o e-mail é longo e foi lido só até o limite")

        passo = estados.avancar(estados.TRIANDO, estados.evento_da_triagem(ficha.classe))
        meta = _meta(job, estado=passo.estado, voltas=0, ficha=ficha.to_dict())
        if passo.estado == estados.DESCARTADO:
            motivo = _linha(ficha.motivo_fora_do_escopo, 120) or "não é pedido ao suporte"
            logger.info("[suporte] chamado %s descartado na triagem: %s — %s",
                        job.id, motivo, _linha(spec.get("assunto"), 80))
            return {
                "status": "completed",
                "result_summary": f"Descartado na triagem: {motivo}",
                "notify_policy": "silent",
                "progress_note": passo.estado,
                "exit_code": 0,
                "extra_metadata": meta,
            }
        meta["texto_literal"] = texto_do_aviso(spec, ficha, passo.estado, str(job.id))
        meta["aviso"] = aviso(passo.estado, linha_da_ilha(spec, passo.estado, ficha))
        destino = await _destino(job)
        logger.info("[suporte] chamado %s triado: %s → %s", job.id, ficha.classe, passo.estado)
        return {
            "status": "completed",
            "result_summary": f"Chamado triado como {_ROTULO_CLASSE.get(ficha.classe, ficha.classe)}: {_linha(ficha.resumo, 200)}",
            "notify_policy": "chat",
            "progress_note": passo.estado,
            "exit_code": 0,
            "extra_metadata": meta,
            **destino,
        }

    return run_chamado_job
