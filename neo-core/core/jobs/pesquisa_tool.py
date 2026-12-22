"""A tool ``web_pesquisa``: confere o pedido em código e abre o job de pesquisa.

docs/pesquisa-web-implementacao-plan.md §2.5 (F4). Volta na hora com o
``job_id``; quem pesquisa é o ``runner_pesquisa`` (GPT Researcher no
``neo-research``). O que é decisão fica aqui, no código:

- a pesquisa só abre com o motor de pé (rotas internas, segredo e busca);
- profundidade → prazo, palavras, subconsultas e teto de fontes (``neo.toml``);
- a hora e o fuso do pedido, gravados no ``spec_json`` (o prompt precisa deles,
  e um reatamento não pode trocar "agora" pela hora do reload);
- ``fontes_cadastradas`` sem cadastro é recusado na hora, sem job;
- o mesmo tema já pesquisando na conversa devolve o job que existe: uma
  pesquisa paga, não duas;
- ``recorte=noticias`` grava a janela do dia (início do dia no fuso até agora);
- ``fontes`` (oficiais, acadêmicas) e os nomes do tema que definem "site
  oficial" vão para o ``spec_json``; o retriever os cumpre (preferencia.py).

O motor vai no ``spec_json``: é por ele que o reconcile reata o job.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from core.pesquisa import escolha, preferencia
from db.models.agent_job import AgentJob

logger = logging.getLogger(__name__)

_ATIVOS = ["queued", "running"]
_ETA = {"curta": "cerca de 1 minuto", "completa": "alguns minutos", "profunda": "até meia hora"}


def _texto(args: dict, *nomes: str) -> str:
    for nome in nomes:
        valor = str(args.get(nome) or "").strip()
        if valor:
            return valor
    return ""


def normalizar_pedido(args: dict, aj: Any = None) -> dict:
    """Argumentos da tool → pedido validado. Aceita também ``topic``/``instructions``/
    ``depth``: tarefas já gravadas na agenda mandam esses nomes, e recusar por nome
    de campo seria falhar à toa."""
    profundidade = escolha.normalizar_profundidade(args.get("profundidade") or args.get("depth"))
    recorte = _texto(args, "recorte").lower()
    escopo = _texto(args, "escopo").lower()
    limites = escolha.limites(profundidade, aj)
    min_fontes = None
    try:
        # 0 (ou menos) é "sem mínimo": o cérebro manda `min_fontes: 0` quando o
        # usuário não pediu número nenhum (E2E a6fbe5df), e virava mínimo de 1.
        if args.get("min_fontes") not in (None, "") and int(args["min_fontes"]) > 0:
            min_fontes = min(60, int(args["min_fontes"]))
    except (TypeError, ValueError):
        min_fontes = None
    if min_fontes and min_fontes > limites["fontes_max"]:
        # Pedir 10 fontes numa pesquisa com teto de 8 seria pedir o impossível.
        limites["fontes_max"] = min_fontes
    tema = _texto(args, "tema", "topic")
    fontes = preferencia.normalizar_fontes(args.get("fontes"))
    return {
        "tema": tema,
        "fontes": fontes,
        # Os nomes do tema decidem, em código, o que é "site oficial" (preferencia.py).
        # Vão sempre: sem exigência, o retriever ainda prefere o site do assunto.
        "nomes": list(preferencia.nomes_do_tema(tema)),
        "instrucoes": _texto(args, "instrucoes", "instructions"),
        "recorte": recorte if recorte in escolha.RECORTES else "geral",
        "escopo": escopo if escopo in escolha.ESCOPOS else "web",
        "profundidade": profundidade,
        "min_fontes": min_fontes,
        "limites": limites,
    }


class PesquisaEnqueuer:
    def __init__(self, *, db: Any, job_manager: Any, user_id: Any, session_id: Any, mensagem: str = "") -> None:
        self.mensagem = mensagem
        self.db = db
        self.jm = job_manager
        self.user_id = user_id
        self.session_id = session_id

    async def enqueue(self, args: dict) -> dict:
        if not escolha.pesquisa_disponivel():
            return {"ok": False, "error": "A pesquisa em segundo plano está desligada neste Neo; use web_search."}
        pedido = normalizar_pedido(args or {})
        confirmada = preferencia.exigencia_confirmada(pedido["fontes"], self.mensagem)
        if confirmada != pedido["fontes"]:
            logger.info("[web_pesquisa] fontes=%s sem pedido do usuário na mensagem; uso qualquer", pedido["fontes"])
            pedido["fontes"] = confirmada
        if not pedido["tema"]:
            return {"ok": False, "error": "tema vazio: diga o que pesquisar."}
        item = escolha.item_pontual(pedido["tema"]) if pedido["recorte"] != "noticias" else ""
        if item:
            logger.info("[web_pesquisa] tema=%r é item pontual (%s): recusado, vai por web_search", pedido["tema"], item)
            return {
                "ok": False,
                "error": (
                    f"Isto é ACHAR um item ('{item}'), não pesquisar um assunto: não abri job. "
                    "Faça agora, neste mesmo turno: `web_search` com o nome exato (ex.: 'letra "
                    "<música> <artista>'), `web_fetch` na melhor página e use o que leu na "
                    "tarefa seguinte do pedido (PDF, planilha, arquivo). `web_pesquisa` é para "
                    "comparar, resumir ou explicar um tema com várias fontes."
                ),
            }

        if pedido["escopo"] != "web":
            from core.pesquisa.retriever import hosts_do_cadastro

            try:
                hosts = await hosts_do_cadastro(self.db, self.user_id)
            except Exception as e:  # noqa: BLE001 — sem ler o cadastro, não dá para prometer
                logger.warning("[web_pesquisa] cadastro ilegível: %s", e)
                hosts = []
            if not hosts:
                return {
                    "ok": False,
                    "error": (
                        "Esta conta não tem sites cadastrados para acompanhar, então não há "
                        "'fontes cadastradas' para pesquisar. Diga isso ao usuário e ofereça "
                        "pesquisar na web (escopo='web')."
                    ),
                }
            pedido["hosts_cadastro"] = len(hosts)

        existente = await self._mesma_pesquisa_ativa(pedido)
        if existente is not None:
            return {
                "ok": True,
                "job_id": str(existente.id),
                "ja_existia": True,
                "note": (
                    "Esta pesquisa JÁ está rodando (mesmo tema, nesta conversa): não abri outra. "
                    "Diga ao usuário que o resultado chega quando terminar."
                ),
            }

        spec = {
            "motor": escolha.MOTOR,
            **pedido,
            "agora": escolha.agora_com_fuso(),
            "pedido_em": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        }
        if pedido["recorte"] == "noticias":
            # "Hoje" decidido aqui, uma vez: um reatamento depois da meia-noite não
            # pode trocar a janela do pedido (F6).
            from core.pesquisa.noticias import janela_do_dia

            spec["janela"] = janela_do_dia().para_spec()
        job = await self.db.create_agent_job(AgentJob(
            user_id=self.user_id,
            session_id=self.session_id,
            kind="research",
            title=f"Pesquisa: {pedido['tema'][:200]}",
            spec_json=spec,
            status="queued",
            notify_policy="chat",
        ))
        try:
            from db.models.research_task import ResearchTask

            task = await self.db.create_research_task(ResearchTask(
                job_id=job.id,
                user_id=self.user_id,
                session_id=self.session_id,
                topic=pedido["tema"],
                instructions=pedido["instrucoes"] or None,
                depth=escolha.DEPTH_DA_PROFUNDIDADE[pedido["profundidade"]],
                status="queued",
                model=escolha.MOTOR,
            ))
        except Exception as e:  # noqa: BLE001 — sem a task a aba Pesquisas não mostra nada
            await self.db.update_agent_job(
                job.id,
                status="failed",
                finished_at=datetime.utcnow(),
                result_summary=f"Falha ao criar a research_task: {e}",
                notified_at=datetime.utcnow(),
            )
            return {"ok": False, "error": f"não consegui abrir a pesquisa: {e}"}
        try:
            await self.db.update_agent_job(job.id, spec_json={**spec, "research_task_id": str(task.id)})
        except Exception:  # noqa: BLE001 — o runner acha a task pelo job_id
            pass
        try:
            self.jm.poke()
        except Exception:  # noqa: BLE001
            pass
        eta = _ETA[pedido["profundidade"]]
        return {
            "ok": True,
            "job_id": str(job.id),
            "research_id": str(task.id),
            "profundidade": pedido["profundidade"],
            "eta_hint": eta,
            "note": (
                f"Pesquisa aberta em segundo plano ({eta}). Diga ao usuário, em uma frase, que "
                "está pesquisando e que traz o resultado quando terminar. NÃO espere e NÃO "
                "pesquise o mesmo tema por outra tool."
            ),
        }

    async def _mesma_pesquisa_ativa(self, pedido: dict) -> AgentJob | None:
        """Mesmo tema, escopo e recorte, ainda na fila ou rodando, nesta conversa."""
        try:
            ativos = await self.db.list_agent_jobs(self.user_id, statuses=_ATIVOS, kind="research", limit=20)
        except Exception as e:  # noqa: BLE001 — sem a lista, abre (o serviço é idempotente por id)
            logger.warning("[web_pesquisa] não listei as pesquisas ativas: %s", e)
            return None
        chave = escolha.chave_do_tema(pedido["tema"])
        for job in ativos or []:
            spec = job.spec_json or {}
            if (
                spec.get("motor") == escolha.MOTOR
                and str(job.session_id) == str(self.session_id)
                and escolha.chave_do_tema(str(spec.get("tema") or "")) == chave
                and spec.get("escopo") == pedido["escopo"]
                and spec.get("recorte") == pedido["recorte"]
                and (spec.get("fontes") or "qualquer") == pedido["fontes"]
            ):
                return job
        return None
