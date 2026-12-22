"""O lote como tarefa: nasce no turno, é gravado item a item e sobrevive ao turno.

O livro mora no ``agent_job`` (``kind="lote"``, ``extra_metadata.lote``), sem tabela nova.
Quem conta o fim é um só: o turno, se ainda espera, ou o dispatcher, se ele já foi embora.
A troca é feita sem ``await`` no meio, então os dois nunca falam do mesmo resultado.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from core.lote import recibo
from core.lote.gerente import executar
from core.lote.livro import ENTREGUE, FALHOU, ItemLote, Lote, dobrar
from db.models.agent_job import AgentJob
from shared.ajustes import ajustes

logger = logging.getLogger(__name__)

KIND = "lote"


async def _lotes(db: Any, session_id: Any, user_id: Any) -> list[tuple[AgentJob, Lote]]:
    """Os lotes desta conversa, do mais novo ao mais velho."""
    jobs = [
        j for j in await db.list_agent_jobs(user_id, limit=50)
        if j.kind == KIND and str(j.session_id) == str(session_id) and (j.extra_metadata or {}).get("lote")
    ]
    jobs.sort(key=lambda j: j.created_at, reverse=True)
    return [(j, Lote.de_json(j.extra_metadata["lote"])) for j in jobs]


async def ultima_busca(db: Any, session_id: Any, user_id: Any) -> list[ItemLote] | None:
    """Os itens da última busca por item, na ordem do pedido. None: nunca houve.

    Uma lista pode ter virado mais de um lote: a que passou do teto e foi dividida no mesmo
    turno, e o "tenta de novo o que faltou". O conjunto que ele vê como "todas elas" é a soma.
    """
    lotes = await _lotes(db, session_id, user_id)
    if not lotes:
        return None

    def da_mesma_lista(velho: tuple[AgentJob, Lote], novo: tuple[AgentJob, Lote]) -> bool:
        turno = (velho[0].spec_json or {}).get("turn_id")
        if turno and turno == (novo[0].spec_json or {}).get("turn_id"):
            return True
        # Retomada só pede o que faltou. Uma lista nova que repete um nome é outra lista.
        return {dobrar(i.nome) for i in novo[1].itens} <= {dobrar(i.nome) for i in velho[1].faltantes}

    juntos, resto = [lotes[0]], lotes[1:]
    while achados := [par for par in resto if any(da_mesma_lista(par, novo) for novo in juntos)]:
        juntos += achados
        ids = {job.id for job, _ in juntos}
        resto = [par for par in resto if par[0].id not in ids]
    juntos.sort(key=lambda par: par[0].created_at)
    itens: dict[str, ItemLote] = {}
    for _, lote in juntos:
        for item in lote.itens:
            chave = dobrar(item.nome)
            if chave not in itens or item.estado == ENTREGUE:
                itens[chave] = item
    return list(itens.values())


@dataclass
class _Espera:
    """O turno que abriu o lote e ainda está na linha."""

    lote: Lote
    fim: asyncio.Future = field(default_factory=lambda: asyncio.get_running_loop().create_future())
    no_turno: bool = True


class ServicoDeLote:
    def __init__(
        self, *, db: Any, jobs: Any, store: Any, web: Any = None, contato: str = "",
        adaptador: Callable[[Lote, AgentJob], Any] | None = None,
    ) -> None:
        self.db, self.jobs, self.store, self.web, self.contato = db, jobs, store, web, contato
        self._adaptador = adaptador or self._adaptador_do_tipo
        self._esperas: dict[str, _Espera] = {}

    # ── abrir e esperar ──────────────────────────────────────────────────────

    async def abrir(self, lote: Lote, *, user_id: Any, session_id: Any, turn_id: Any = None) -> AgentJob:
        """Grava o livro e começa já, fora da fila de três vagas (``JobManager.iniciar``)."""
        agora = datetime.utcnow()
        job = await self.db.create_agent_job(AgentJob(
            user_id=user_id, session_id=session_id, kind=KIND,
            title=f"Buscar {len(lote.itens)} {recibo._NOMES[lote.tipo][1]}"
                  + (f" ({lote.contexto})" if lote.contexto else ""),
            spec_json={"tipo": lote.tipo, "turn_id": str(turn_id or "")},
            extra_metadata={"lote": lote.to_json()},
            status="running", notify_policy="chat", started_at=agora, heartbeat_at=agora,
            timeout_at=agora + timedelta(seconds=ajustes().lote.prazo_total_s),
            progress_note=self._andamento(lote),
        ))
        self._esperas[str(job.id)] = _Espera(lote)
        self.jobs.iniciar(job)
        return job

    async def esperar(self, job: AgentJob, *, ao_andar: Callable[[str], None] | None = None) -> tuple[Lote, bool]:
        """(livro, segue em segundo plano). Espera até ``[lote] prazo_turno_s``."""
        espera = self._esperas[str(job.id)]
        fim = asyncio.get_running_loop().time() + ajustes().lote.prazo_turno_s
        dito = ""
        try:
            while not espera.fim.done():
                resta = fim - asyncio.get_running_loop().time()
                if resta <= 0:
                    break
                if ao_andar and (andamento := self._andamento(espera.lote)) != dito:
                    dito = andamento
                    ao_andar(andamento)
                await asyncio.wait({espera.fim}, timeout=min(1.0, resta))
        finally:
            # Sem `await` entre a pergunta e a resposta: ou o lote já acabou e quem
            # conta é o turno, ou a palavra passa ao job. Vale também se o turno foi
            # cancelado: o trabalho segue e o resultado chega pela tarefa.
            segue = not espera.fim.done()
            espera.no_turno = not segue
        if segue:
            # O turno vai mostrar estes agora; o aviso do fim traz só o resto.
            for item in espera.lote.itens:
                item.mostrado = item.terminal
        return espera.lote, segue

    async def ultimo(self, session_id: Any, user_id: Any, job_id: str = "") -> tuple[AgentJob, Lote] | None:
        """O lote citado, ou o mais recente da conversa (o modelo erra ao copiar UUID)."""
        lotes = await _lotes(self.db, session_id, user_id)
        if not lotes:
            return None
        return next((par for par in lotes if str(par[0].id) == job_id), lotes[0])

    async def ja_entregue(self, session_id: Any, user_id: Any, pedido: Lote) -> tuple[AgentJob, Lote] | None:
        """Um lote desta conversa que já entregou TUDO que ``pedido`` quer, só com esses itens.

        A busca é pela entidade: repetida, devolve as mesmas fotos com outros ids (session-3cd719f8:
        19 de 20 iguais byte a byte, 15 s e as vinte de novo na resposta).
        """
        nomes = [dobrar(i.nome) for i in pedido.itens]
        for job, lote in await _lotes(self.db, session_id, user_id):
            if (lote.tipo, lote.midia) != (pedido.tipo, pedido.midia):
                continue
            if pedido.uso == "comercial" and lote.uso != "comercial":
                continue
            prontos = {dobrar(i.nome): i for i in lote.com(ENTREGUE)}
            if not nomes or not all(n in prontos for n in nomes):
                continue
            itens = [prontos[n] for n in nomes]
            if self.store is not None:
                entradas = [await self.store.get(i.resultado["file_id"]) for i in itens]
                if not all(e is not None and e.status == "available" for e in entradas):
                    continue
            return job, Lote(tipo=lote.tipo, itens=itens, contexto=lote.contexto,
                             contexto_en=lote.contexto_en, uso=lote.uso, midia=lote.midia)
        return None

    # ── o trabalho ───────────────────────────────────────────────────────────

    async def rodar(self, job: AgentJob) -> dict[str, Any]:
        """Runner do ``JobManager``: também reata, depois de um reinício, só o que faltava."""
        espera = self._esperas.get(str(job.id))
        lote = espera.lote if espera else Lote.de_json((job.extra_metadata or {})["lote"])
        trava = asyncio.Lock()

        def metadados(**mais: Any) -> dict[str, Any]:
            return {**(job.extra_metadata or {}), "lote": lote.to_json(), **mais}

        async def gravar(_item: Any) -> None:
            async with trava:
                await self.db.update_agent_job(
                    job.id, extra_metadata=metadados(), progress_note=self._andamento(lote),
                    heartbeat_at=datetime.utcnow(),
                )

        try:
            async with self._adaptador(lote, job) as adaptador:
                await executar(
                    lote, adaptador, ajustes().lote, ao_terminar=gravar, prazo_s=ajustes().lote.prazo_total_s
                )
            no_turno = bool(espera and espera.no_turno)
            novos = [i for i in lote.itens if not i.mostrado]
            extra = {} if no_turno else {"entrega": recibo.entrega_do_job(lote), "files": recibo.arquivos(novos)}
            entregues = len(lote.com(ENTREGUE))
            return {
                "status": "completed" if entregues else "failed",
                "result_summary": self._resumo(lote),
                "progress_note": None, "extra_metadata": metadados(**extra),
                # O turno já conta: o aviso da tarefa seria a mesma coisa outra vez.
                **({"notify_policy": "silent"} if no_turno else {}),
            }
        except BaseException as exc:
            # O turno que espera precisa de um desfecho por item. Só na memória: no banco
            # o livro fica pendente, e é dele que um reinício recomeça.
            for item in lote.itens:
                if not item.terminal:
                    item.estado = FALHOU
                    item.motivo = "cancelado" if isinstance(exc, asyncio.CancelledError) else "erro_interno"
            raise
        finally:
            # Também no erro e no cancelamento: o turno não pode esperar por ninguém.
            if espera and not espera.fim.done():
                espera.fim.set_result(None)
            self._esperas.pop(str(job.id), None)

    @staticmethod
    def _resumo(lote: Lote) -> str:
        """O que o caderno e a continuação leem: com os ids, para ninguém procurar no disco."""
        prontos = lote.com(ENTREGUE)
        texto = f"{len(prontos)} de {len(lote.itens)} entregues"
        if lote.faltantes:
            texto += f"; faltou {', '.join(i.nome for i in lote.faltantes)}"
        if prontos:
            texto += (
                ". Os arquivos JÁ estão no catálogo (para usar no sandbox, file_stage com o file_id; "
                "não existem em /workspace): " + "; ".join(f"{i.nome}={i.resultado['file_id']}" for i in prontos)
            )
        return texto

    @staticmethod
    def _andamento(lote: Lote) -> str:
        prontos = sum(i.terminal for i in lote.itens)
        return f"buscando item por item ({prontos} de {len(lote.itens)})"

    # ── adaptadores ──────────────────────────────────────────────────────────

    def _adaptador_do_tipo(self, lote: Lote, job: AgentJob) -> Any:
        from core.composition.cache import PostgresCache
        from core.lote.imagem import AdaptadorImagem

        comp = ajustes().composicao

        async def guardar(nome: str, dados: bytes, mime: str, origem: dict[str, Any]) -> dict[str, Any]:
            entrada = await self.store.ingest_bytes(
                dados, name=nome, mime=mime, origin="url", retention="perm",
                user_id=job.user_id, session_id=job.session_id,
                # A evidência fica com o arquivo (docs/verificador-entrega-imagens-plan.md).
                source={"lote_id": str(job.id), **origem},
            )
            return {"file_id": str(entrada.id), "name": entrada.name, "size_bytes": entrada.size_bytes}

        return AdaptadorImagem(
            lote=lote, cfg=ajustes().lote, composicao=comp, guardar=guardar, web=self.web,
            cache=PostgresCache(self.db, comp.cache_dias), contato=self.contato,
            openverse_ligado=ajustes().pesquisa.conectores.openverse,
        )
