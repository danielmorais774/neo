"""Runner dos jobs ``research``: o GPT Researcher no neo-research.

docs/pesquisa-web-implementacao-plan.md §2.5 (F4). O trabalho roda FORA do
neo-core (contêiner ``neo-research``, um processo por pesquisa, idempotente pelo
id do job), e por isso o job sobrevive a um ``.py`` salvo:

- **reatamento:** no boot o reconcile devolve o job para a fila
  (``job_reatavel``) e este runner faz ``GET`` ANTES de qualquer ``POST``. A
  pesquisa que já está no serviço é acompanhada, nunca aberta de novo;
- **desligamento não é cancelamento:** o ``stop()`` do JobManager cancela as
  tasks no reload. Só quando o banco diz ``cancelled`` (o ``cancel_job`` grava
  antes de cancelar a task) o runner manda ``DELETE``; no reload a pesquisa
  segue no serviço e é reatada;
- **prazo:** contado do ``inicio`` que o serviço gravou (sobrevive ao reload).
  Passou: ``DELETE`` (o processo morre e o gasto para) e desfecho ``timeout``,
  sem entrega tardia;
- **429** do serviço é "espere a vez", não erro (até ``espera_vez_max_s``);
- **serviço fora** por mais de ``servico_fora_max_s`` vira ``failed`` com o motivo.

Antes da entrega, o relatório passa pela conferência em código
(``core/pesquisa/conferencia.py``): link que não está no diário sai, a lista de
fontes é a do diário, subconsulta sem fonte vira lacuna dita e os números são
conferidos contra o texto das fontes (em sombra: só mede).

A entrega vai em camadas (core/jobs/camadas.py): uma linha de conclusão e o
relatório conferido no cartão. Nenhum redator reescreve o relatório.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import unicodedata
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from core.pesquisa.conferencia import conferir_entrega, host, url_canonica
from db.models.agent_job import AgentJob

logger = logging.getLogger(__name__)

#: Estados finais do serviço (docker/neo-research/servico/app.py).
TERMINAIS_SERVICO = frozenset({"concluida", "falhou", "cancelada", "vencida", "interrompida"})
#: Folga sobre o prazo: o serviço mata o processo no prazo dele; o runner só
#: age se o serviço não tiver dito nada até aqui.
_FOLGA_PRAZO_S = 30.0
_FASES = {"buscando": ("searching", "buscando e lendo fontes"), "escrevendo": ("synthesizing", "escrevendo o relatório")}


class ServicoFora(Exception):
    """O neo-research não respondeu (rede, contêiner parado)."""


class ClienteServico:
    """HTTP do neo-research. Trocado por um falso nos testes."""

    def __init__(self, base_url: str, token: str, timeout: float = 15.0) -> None:
        self.base = base_url.rstrip("/")
        self.cabecalho = {"Authorization": f"Bearer {token}"}
        self.timeout = timeout

    async def _pedir(self, metodo: str, caminho: str, **kw: Any) -> tuple[int, dict]:
        import httpx

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                r = await client.request(metodo, f"{self.base}{caminho}", headers=self.cabecalho, **kw)
        except httpx.HTTPError as e:
            raise ServicoFora(f"{type(e).__name__}: {e}") from e
        try:
            corpo = r.json()
        except ValueError:
            corpo = {"detail": r.text[:500]}
        return r.status_code, corpo if isinstance(corpo, dict) else {"dados": corpo}

    async def ler(self, pid: str) -> tuple[int, dict]:
        return await self._pedir("GET", f"/v1/pesquisas/{pid}")

    async def criar(self, corpo: dict) -> tuple[int, dict]:
        return await self._pedir("POST", "/v1/pesquisas", json=corpo)

    async def cancelar(self, pid: str) -> tuple[int, dict]:
        return await self._pedir("DELETE", f"/v1/pesquisas/{pid}")


def _slug(texto: str, max_len: int = 40) -> str:
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    texto = re.sub(r"[^a-zA-Z0-9]+", "-", texto).strip("-").lower()
    return texto[:max_len].rstrip("-") or "pesquisa"


def _instante(iso: Any) -> float | None:
    """ISO do serviço (UTC) → epoch; ``None`` se não der para ler."""
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


_LINK_MD = re.compile(r"\[([^\]]*)\]\((?:[^()\s]|\([^()\s]*\))+\)")
_URL_SOLTA = re.compile(r"https?://\S+")


def palavras_visiveis(texto: str) -> int:
    """Palavras que o leitor vê: o texto do link conta, o endereço não."""
    return len(_URL_SOLTA.sub(" ", _LINK_MD.sub(r"\1", texto or "")).split())


def cortar_relatorio(texto: str, max_palavras: int) -> tuple[str, bool]:
    """Relatório até ``max_palavras`` visíveis inteiro; acima, até o último
    parágrafo que cabe (nunca no meio de um parágrafo)."""
    texto = (texto or "").strip()
    if palavras_visiveis(texto) <= max_palavras:
        return texto, False
    blocos = texto.split("\n\n")
    saida: list[str] = []
    total = 0
    for bloco in blocos:
        n = palavras_visiveis(bloco)
        if saida and total + n > max_palavras:
            break
        saida.append(bloco)
        total += n
    return "\n\n".join(saida).rstrip(), True


def titulo_curto(tema: str, maximo: int = 90) -> str:
    """O tema para a linha de conclusão: o cérebro escreve temas longos ("Comparação
    entre Kafka e RabbitMQ: arquitetura, modelo, retenção, …"); vale o que vem antes
    dos dois-pontos, e no máximo ``maximo`` caracteres."""
    t = " ".join((tema or "").split())
    antes = t.split(":", 1)[0].strip()
    if len(antes) >= 10:
        t = antes
    return t if len(t) <= maximo else t[: maximo - 1].rstrip() + "…"


def corpo_do_servico(job: AgentJob, spec: dict) -> dict:
    """O pedido ao neo-research, montado do ``spec_json`` que a tool gravou."""
    from core.pesquisa.escolha import MODO_DO_ESCOPO
    from core.pesquisa.prompts import prompt_relatorio

    limites = spec.get("limites") or {}
    return {
        "id": str(job.id),
        "consulta": spec.get("tema") or "",
        "prompt_relatorio": prompt_relatorio(
            spec.get("tema") or "",
            palavras_max=int(limites.get("palavras") or 400),
            agora=str(spec.get("agora") or ""),
            recorte=spec.get("recorte") or "geral",
            escopo=spec.get("escopo") or "web",
            instrucoes=spec.get("instrucoes") or "",
            min_fontes=spec.get("min_fontes"),
            fontes=spec.get("fontes") or "qualquer",
        ),
        "tipo": "research_report",
        "fontes": spec.get("fontes") or "qualquer",
        "palavras": int(limites.get("palavras") or 400),
        "tokens_redacao": int(limites.get("tokens_redacao") or 12000),
        "subconsultas": int(limites.get("subconsultas") or 3),
        "resultados_por_subconsulta": int(limites.get("resultados_por_subconsulta") or 3),
        "prazo_s": int(limites.get("prazo_s") or 180),
        "modo": MODO_DO_ESCOPO.get(spec.get("escopo") or "web", "web"),
        "recorte": spec.get("recorte") or "geral",
        "idioma": "portuguese",
    }


def build_pesquisa_runner(
    *,
    db: Any,
    sandbox: Any = None,
    cliente: Any = None,
    ajustes_fn: Callable[[], Any] | None = None,
    dormir: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    relogio: Callable[[], float] = time.time,
    diario_fn: Callable[[str], Any] | None = None,
    llm_router: Any = None,
    web_search: Any = None,
    fontes_fn: Callable[[Any], Awaitable[list[dict]]] | None = None,
    coletar_fn: Callable[..., Awaitable[Any]] | None = None,
    ler_fn: Callable[[str], Awaitable[Any]] | None = None,
    completar_fn: Callable[[str, str, int], Awaitable[str]] | None = None,
) -> Callable[[AgentJob], Awaitable[dict]]:
    """Fecha as dependências e devolve ``run(job) -> dict`` (estado terminal).

    Os últimos seis só servem a pesquisa de notícias (F6), que não passa pelo
    neo-research: ``llm_router`` e ``web_search`` são os do bootstrap; os ``*_fn``
    trocam rede e LLM nos testes.
    """

    def _aj() -> Any:
        if ajustes_fn is not None:
            return ajustes_fn()
        from shared.ajustes import ajustes

        return ajustes().pesquisa

    def _cliente(aj: Any) -> Any:
        if cliente is not None:
            return cliente
        from shared.config import get_settings

        return ClienteServico(aj.servico_url, get_settings().neo_research_token or "")

    def _diario(pid: str) -> Any:
        if diario_fn is not None:
            return diario_fn(pid)
        from core.pesquisa.diario import Diario

        return Diario(pid)

    async def _task(job: AgentJob, **campos: Any) -> None:
        try:
            task = await db.get_research_task_by_job(job.id)
            if task is not None:
                await db.update_research_task(task.id, **campos)
        except Exception as e:  # noqa: BLE001 — a aba é observabilidade, não fundação
            logger.warning("[Pesquisa %s] research_task não atualizou: %s", job.id, e)

    async def _nota(job: AgentJob, nota: str) -> None:
        try:
            await db.update_agent_job(job.id, progress_note=nota[:500], heartbeat_at=datetime.utcnow())
        except Exception:  # noqa: BLE001
            pass

    async def _cancelada_pelo_usuario(job: AgentJob) -> bool:
        try:
            atual = await db.get_agent_job(job.id)
        except Exception:  # noqa: BLE001
            return False
        return atual is not None and atual.status == "cancelled"

    async def _abrir_ou_reatar(job: AgentJob, spec: dict, svc: Any, aj: Any) -> dict:
        """``GET`` primeiro: existe → reata. 404 → ``POST``, esperando a vez no 429."""
        pid = str(job.id)
        fora_desde: float | None = None
        espera_desde: float | None = None
        while True:
            try:
                codigo, estado = await svc.ler(pid)
                if codigo == 200 and estado.get("status"):
                    return {**estado, "_reatada": True}
                if codigo != 404:
                    raise ServicoFora(f"GET respondeu {codigo}: {estado.get('detail')}")
                codigo, estado = await svc.criar(corpo_do_servico(job, spec))
            except ServicoFora as e:
                fora_desde = fora_desde or relogio()
                if relogio() - fora_desde > aj.servico_fora_max_s:
                    raise
                logger.info("[Pesquisa %s] serviço fora (%s); tentando de novo", pid, e)
                await dormir(aj.consulta_intervalo_s)
                continue
            fora_desde = None
            if codigo in (200, 202):
                return estado
            if codigo == 429:
                espera_desde = espera_desde or relogio()
                if relogio() - espera_desde > aj.espera_vez_max_s:
                    return {"status": "falhou", "erro": f"o serviço ficou ocupado por mais de {aj.espera_vez_max_s} s"}
                await _nota(job, "na fila: outra pesquisa está rodando")
                await dormir(aj.consulta_intervalo_s)
                continue
            return {"status": "falhou", "erro": f"o serviço recusou a pesquisa ({codigo}): {estado.get('detail')}"}

    async def run(job: AgentJob) -> dict:
        spec = dict(job.spec_json or {})
        pid = str(job.id)
        if spec.get("motor") != "gptr":
            # Job aberto no motor antigo (removido) e ainda na fila na virada.
            motivo = "foi aberta no motor de pesquisa antigo, que saiu; peça a pesquisa de novo"
            await _task(job, status="failed", finished_at=datetime.utcnow(), error=motivo)
            return {"status": "failed", "result_summary": f"Esta pesquisa {motivo}."}
        aj = _aj()
        diario = _diario(pid)
        prazo_s = float((spec.get("limites") or {}).get("prazo_s") or aj.prazo_curta_s)
        tema = str(spec.get("tema") or job.title or "").strip()
        if spec.get("recorte") == "noticias":
            # Lista de notícias conferida item a item: o código acha, data e monta; o
            # GPT Researcher (prosa) não entra (F6).
            return await _run_noticias(job, spec, aj, diario, prazo_s, tema)
        svc = _cliente(aj)

        try:
            estado = await _abrir_ou_reatar(job, spec, svc, aj)
            reatada = bool(estado.pop("_reatada", False))
            if reatada:
                diario.trace("runner: pesquisa já estava no serviço; reatada (GET antes de POST)")
            inicio = _instante(estado.get("inicio")) or relogio()
            limite = inicio + prazo_s + _FOLGA_PRAZO_S
            try:
                await db.update_agent_job(
                    job.id,
                    timeout_at=datetime.utcfromtimestamp(limite),
                    heartbeat_at=datetime.utcnow(),
                )
            except Exception:  # noqa: BLE001
                pass
            if not reatada:
                await _task(job, started_at=datetime.utcnow(), status="searching")

            fase_vista = ""
            fora_desde: float | None = None
            while estado.get("status") not in TERMINAIS_SERVICO:
                if relogio() > limite:
                    await _apagar(svc, pid)
                    estado = {"status": "vencida", "erro": f"passou do prazo de {int(prazo_s)} s"}
                    break
                ultimo = estado.get("ultimo_evento") or {}
                fase = str(ultimo.get("fase") or "") if ultimo.get("evento") == "neo_fase" else fase_vista
                fase = fase or "buscando"
                try:
                    lidas = diario.fontes_entregues()
                except Exception:  # noqa: BLE001
                    lidas = 0
                status_task, texto = _FASES.get(fase, _FASES["buscando"])
                nota = f"{texto} ({lidas} fonte(s) lida(s))"
                if fase != fase_vista:
                    await _task(job, status=status_task)
                    fase_vista = fase
                await _nota(job, nota)
                await dormir(aj.consulta_intervalo_s)
                try:
                    codigo, novo = await svc.ler(pid)
                except ServicoFora as e:
                    fora_desde = fora_desde or relogio()
                    if relogio() - fora_desde > aj.servico_fora_max_s:
                        raise
                    logger.info("[Pesquisa %s] serviço não respondeu (%s)", pid, e)
                    continue
                fora_desde = None
                if codigo == 404:
                    estado = {"status": "falhou", "erro": "a pesquisa sumiu do serviço (404)"}
                    break
                if codigo == 200:
                    estado = novo
        except asyncio.CancelledError:
            # Desligamento (reload) ou cancelamento? O banco decide: o `cancel_job`
            # grava `cancelled` ANTES de cancelar a task. No reload, a pesquisa
            # continua no serviço e o reconcile a devolve para a fila.
            if await asyncio.shield(_cancelada_pelo_usuario(job)):
                await asyncio.shield(_apagar(svc, pid))
                await asyncio.shield(_task(job, status="cancelled", finished_at=datetime.utcnow()))
                diario.trace("runner: cancelada pelo usuário; DELETE no serviço")
            else:
                diario.trace("runner: neo-core desligando; a pesquisa segue no serviço para ser reatada")
            raise
        except ServicoFora as e:
            await _task(job, status="failed", finished_at=datetime.utcnow(), error=f"serviço fora: {e}")
            return {
                "status": "failed",
                "result_summary": (
                    f'A pesquisa sobre "{tema}" falhou: o serviço de pesquisa não respondeu por mais de '
                    f"{aj.servico_fora_max_s} s ({e})."
                ),
            }

        return await _desfecho(job, spec, estado, diario, aj, tema)

    async def _completar_redator() -> Callable[[str, str, int], Awaitable[str]]:
        """Uma chamada do papel ``pesquisa_redator`` (o mesmo do painel), sem tools."""
        if completar_fn is not None:
            return completar_fn
        from modules.model_config import get_model_config
        from shared import Message, MessageRole

        modelo = str((await get_model_config(db, "pesquisa_redator"))["model"])
        provider = llm_router.get_provider_for_model(modelo)

        async def completar(sistema: str, usuario: str, max_tokens: int) -> str:
            msgs = [Message(role=MessageRole.SYSTEM, content=sistema), Message(role=MessageRole.USER, content=usuario)]
            resp = await provider.complete(
                messages=msgs, model=modelo, temperature=0.2, max_tokens=max_tokens,
                response_format={"type": "json_object"},
            )
            texto = resp.get_content() or ""
            if not texto.strip():
                # DeepSeek gasta o orçamento raciocinando e volta vazio: o proxy dobra o teto.
                resp = await provider.complete(
                    messages=msgs, model=modelo, temperature=0.2, max_tokens=max_tokens * 2,
                    response_format={"type": "json_object"},
                )
                texto = resp.get_content() or ""
            return texto

        return completar

    async def _noticias(job: AgentJob, spec: dict, aj: Any, diario: Any, janela: Any, tema: str) -> dict:
        """Coleta → leitura → redator → relatório. Devolve o ``estado`` que ``_desfecho`` entrega."""
        from core.pesquisa import noticias as nt

        escopo = spec.get("escopo") or "web"
        pronta = diario.coleta_pronta()
        if pronta is not None:
            diario.trace("runner: a coleta de notícias já estava pronta; reatando no redator")
            falhas, busca_falhou = list(pronta.get("falhas") or []), bool(pronta.get("busca_falhou"))
        else:
            candidatas: list = []
            falhas, busca_falhou = [], False
            if escopo in ("fontes_cadastradas", "fontes_e_web"):
                if fontes_fn is not None:
                    fontes = await fontes_fn(job.user_id)
                else:
                    from core.pesquisa.retriever import fontes_do_cadastro

                    fontes = await fontes_do_cadastro(db, job.user_id)
                coletar = coletar_fn
                if coletar is None:
                    from core.noticias.coleta import coletar_fonte as coletar
                achadas, falhas = await nt.candidatas_do_cadastro(
                    fontes, janela=janela, tema=tema, aj=aj, diario=diario, coletar=coletar)
                candidatas += achadas
            if escopo in ("web", "fontes_e_web"):
                if web_search is None:
                    busca_falhou = True
                    diario.trace("busca web desligada neste Neo")
                else:
                    achadas, busca_falhou = await nt.candidatas_da_busca(
                        web_search, tema, janela=janela, aj=aj, diario=diario)
                    candidatas += achadas
            ordenadas = nt.ordenar(candidatas)
            await _nota(job, f"lendo {min(len(ordenadas), aj.noticias_leituras_max)} notícia(s) de {len(ordenadas)} achada(s)")
            ler = ler_fn
            if ler is None:
                from modules.web_search.vias import MemoriaDeVias, ler_artigo

                memoria = MemoriaDeVias(db)
                ler = lambda url: ler_artigo(url, memoria=memoria)  # noqa: E731
            lidas = await nt.ler_e_registrar(ordenadas, ler=ler, diario=diario, aj=aj, tema=tema)
            diario.marcar_coleta(lidas, falhas, busca_falhou)

        fontes_lidas = diario.fontes()
        await _task(job, status="synthesizing")
        await _nota(job, f"escrevendo a lista ({len(fontes_lidas)} fonte(s) lida(s))")
        completar = await _completar_redator() if fontes_lidas else None
        itens, redator_falhou = await nt.redigir(
            completar=completar, fontes=fontes_lidas, textos=diario.textos(), tema=tema,
            instrucoes=str(spec.get("instrucoes") or ""), janela=janela, aj=aj, diario=diario)
        relatorio = nt.renderizar(itens, fontes_lidas, tema=tema, janela=janela)

        fatos: list[str] = []
        if falhas:
            fatos.append(f"{len(falhas)} fonte(s) cadastrada(s) não respondeu(ram): {', '.join(falhas[:6])}.")
        if busca_falhou:
            fatos.append("A busca de notícias não respondeu, então a lista vem só do que as outras fontes deram.")
        if redator_falhou:
            fatos.append("Não consegui resumir as notícias: a lista traz só o título de cada fonte.")
        # Manchete que achei na janela e cuja página não abriu (Google News pede JavaScript):
        # ficou de fora, e isso se diz (E2E 51a849f4: 4 sumiram sem aviso).
        sem_abrir = len(diario.urls_que_falharam())
        if sem_abrir:
            fatos.append(f"{sem_abrir} matéria(s) achada(s) hoje não abriram e ficaram de fora da lista.")
        parcial = len(itens) < int(aj.noticias_itens_max)
        if parcial:
            fatos.append(
                f"Achei {len(itens)} notícia(s) publicada(s) {janela.legenda()}; o pedido era de até "
                f"{aj.noticias_itens_max}. Notícia sem data ou de antes dessa janela ficou de fora."
            )
        return {"status": "concluida", "relatorio": relatorio, "fatos_extra": fatos, "parcial": parcial}

    async def _run_noticias(job: AgentJob, spec: dict, aj: Any, diario: Any, prazo_s: float, tema: str) -> dict:
        from core.pesquisa import noticias as nt

        janela = nt.Janela.de_spec(spec.get("janela")) or nt.janela_do_dia()
        inicio = relogio()
        await _task(job, started_at=datetime.utcnow(), status="searching")
        await _nota(job, f"buscando notícias de hoje ({janela.legenda()})")
        try:
            await db.update_agent_job(
                job.id, timeout_at=datetime.utcfromtimestamp(inicio + prazo_s + _FOLGA_PRAZO_S),
                heartbeat_at=datetime.utcnow())
        except Exception:  # noqa: BLE001
            pass
        try:
            estado = await asyncio.wait_for(_noticias(job, spec, aj, diario, janela, tema), timeout=prazo_s)
        except asyncio.TimeoutError:
            estado = {"status": "vencida", "erro": f"passou do prazo de {int(prazo_s)} s"}
        except asyncio.CancelledError:
            if await asyncio.shield(_cancelada_pelo_usuario(job)):
                await asyncio.shield(_task(job, status="cancelled", finished_at=datetime.utcnow()))
                diario.trace("runner: cancelada pelo usuário")
            else:
                diario.trace("runner: neo-core desligando; a coleta fica no diário e o job é reatado")
            raise
        except Exception as e:  # noqa: BLE001 — desfecho dito, nunca sumido
            logger.exception("[Pesquisa %s] pesquisa de notícias falhou", job.id)
            estado = {"status": "falhou", "erro": f"{type(e).__name__}: {str(e)[:300]}"}
        estado["inicio"] = datetime.fromtimestamp(inicio, timezone.utc).isoformat()
        estado["fim"] = datetime.fromtimestamp(relogio(), timezone.utc).isoformat()
        return await _desfecho(job, spec, estado, diario, aj, tema)

    async def _desfecho(job: AgentJob, spec: dict, estado: dict, diario: Any, aj: Any, tema: str) -> dict:
        status = estado.get("status")
        motivo = str(estado.get("erro") or "").strip()
        relatorio = str(estado.get("relatorio") or "").strip()
        stats = _stats(diario, spec, estado)

        if await _cancelada_pelo_usuario(job):
            # Cancelada enquanto o runner não estava olhando (no meio de um reload):
            # o `_settle` gravaria `completed` por cima do `cancelled`.
            await _task(job, status="cancelled", finished_at=datetime.utcnow(), stats_json=stats)
            return {"status": "cancelled", "result_summary": "Pesquisa cancelada pelo usuário.", "notify_policy": "silent"}

        if status == "vencida":
            await _task(job, status="timeout", finished_at=datetime.utcnow(), error=motivo, stats_json=stats)
            return {
                "status": "timeout",
                "result_summary": f'A pesquisa sobre "{tema}" passou do prazo e foi interrompida ({motivo}).',
            }
        if status != "concluida" or not relatorio:
            if status == "concluida":
                motivo = "o serviço terminou sem relatório"
            elif status == "interrompida":
                motivo = motivo or "o serviço de pesquisa reiniciou no meio"
            elif status == "cancelada":
                motivo = motivo or "a pesquisa foi cancelada no serviço"
            motivo = motivo or f"estado {status!r}"
            await _task(job, status="failed", finished_at=datetime.utcnow(), error=motivo[:2000], stats_json=stats)
            return {"status": "failed", "result_summary": f'A pesquisa sobre "{tema}" falhou: {motivo[:1500]}'}

        entrega = _conferir(diario, spec, aj, relatorio)
        conferencia = entrega.para_registro() if entrega else {"falhou": True}
        if entrega:
            relatorio = entrega.relatorio.strip() or relatorio
        citadas = {url_canonica(u) for u in entrega.fontes_citadas} if entrega else set()
        fontes = _fontes(diario)
        for f in fontes:
            f["citada"] = url_canonica(f["url"]) in citadas
        stats["numeros_taxa"] = entrega.numeros.taxa if entrega else None
        report_path = await _copiar_no_workspace(job, tema, relatorio)
        await _task(
            job,
            status="completed",
            finished_at=datetime.utcnow(),
            report_markdown=relatorio,
            report_path=report_path,
            sources_json=fontes,
            stats_json=stats,
            quality_json={"conferencia": conferencia, "parcial": bool(estado.get("parcial"))},
            backend="neo",
        )

        no_chat, cortado = cortar_relatorio(relatorio, aj.entrega_integral_max_palavras)
        if cortado:
            no_chat += "\n\n_(O relatório continua: o texto completo está na aba Pesquisas.)_"
        fatos: list[str] = []
        exigencia = spec.get("fontes") or "qualquer"
        preferidas = sum(1 for f in fontes if f.get("preferida"))
        if exigencia != "qualquer" and fontes and not preferidas:
            # Dito pelo código, fora do texto do modelo: o pedido não foi cumprido.
            nome = {"oficiais": "oficial", "academicas": "acadêmica"}[exigencia]
            fatos.append(
                f"Não achei nenhuma fonte {nome} para este tema: o relatório usa {len(fontes)} "
                "fonte(s) de terceiros."
            )
        fatos += list(estado.get("fatos_extra") or [])
        if entrega:
            fatos += entrega.fatos()
        else:
            fatos.append("Não consegui conferir os links deste relatório contra as páginas lidas.")
        meta = dict(job.extra_metadata or {})
        meta["pesquisa"] = {
            "motor": "gptr", "fontes_lidas": len(fontes), "fontes_preferidas": preferidas,
            "exigencia": exigencia, "cortado_no_chat": cortado,
            "parcial": bool((entrega and entrega.parcial) or estado.get("parcial")),
        }
        meta["entrega"] = {
            "conclusao": f"Pesquisa pronta: {titulo_curto(tema).rstrip('.…')}." if tema else "Pesquisa pronta.",
            "relatorio": no_chat,
            "fatos": fatos,
            "bastidores": [f"Diário da pesquisa: logs/pesquisa/{job.id}/"],
            "fecho": no_chat,
            "literal": True,
        }
        return {
            "status": "completed",
            "result_summary": relatorio[:6000],
            "extra_metadata": meta,
        }

    def _conferir(diario: Any, spec: dict, aj: Any, relatorio: str) -> Any:
        """Conferência do relatório; ``None`` se ela própria quebrar (dito na entrega:
        uma pesquisa paga não se perde por defeito da conferência)."""
        try:
            linhas = diario.fontes()
            vistos = [f[c] for f in linhas for c in ("url", "url_busca") if f.get(c)]
            entrega = conferir_entrega(
                relatorio,
                vistos=vistos,
                textos=diario.textos(),
                lacunas=diario.consultas_sem_fonte(),
                buscas_falhas=diario.consultas_que_falharam(),
                min_fontes=spec.get("min_fontes"),
                # Lista curta de notícias não é "relatório sem corpo": quem diz que
                # faltou item é o redator (itens < noticias_itens_max).
                corpo_min_palavras=0 if spec.get("recorte") == "noticias" else aj.conferencia_corpo_min_palavras,
            )
            n = entrega.numeros
            diario.trace(
                f"conferência: {entrega.links_citados} link(s), {len(entrega.links_removidos)} fora do diário; "
                f"números {n.conferidos}/{n.total} ({n.sem_texto} sem texto); parcial={entrega.parcial}"
            )
            return entrega
        except Exception:  # noqa: BLE001
            logger.exception("[Pesquisa %s] a conferência quebrou", diario.job_id if hasattr(diario, "job_id") else "?")
            return None

    def _fontes(diario: Any) -> list[dict]:
        try:
            linhas = diario.fontes()
        except Exception:  # noqa: BLE001
            return []
        saida, vistas = [], set()
        for f in linhas:
            url = f.get("url")
            if not url or url in vistas:
                continue
            vistas.add(url)
            saida.append({
                "n": len(saida) + 1,
                "title": f.get("title") or "",
                "url": url,
                "host": host(url),
                "published_at": f.get("publicado_em") or f.get("published_at"),
                "preferida": bool(f.get("preferida")),
            })
        return saida

    def _stats(diario: Any, spec: dict, estado: dict) -> dict:
        try:
            chamadas = diario.chamadas_llm()
        except Exception:  # noqa: BLE001
            chamadas = []
        inicio, fim = _instante(estado.get("inicio")), _instante(estado.get("fim"))
        return {
            "motor": "gptr",
            "profundidade": spec.get("profundidade"),
            "recorte": spec.get("recorte"),
            "escopo": spec.get("escopo"),
            "duracao_s": round(fim - inicio, 1) if inicio and fim else None,
            "fontes": spec.get("fontes") or "qualquer",
            "fontes_preferidas": sum(1 for f in _fontes(diario) if f.get("preferida")),
            "chamadas_llm": len(chamadas),
            "tokens_entrada": sum(int(c.get("entrada") or 0) for c in chamadas),
            "tokens_saida": sum(int(c.get("saida") or 0) for c in chamadas),
            "modelos": sorted({c.get("modelo") for c in chamadas if c.get("modelo")}),
            "status_servico": estado.get("status"),
            **({"redator": "neo", "janela": spec.get("janela")} if spec.get("recorte") == "noticias" else {}),
        }

    async def _copiar_no_workspace(job: AgentJob, tema: str, relatorio: str) -> str | None:
        if sandbox is None:
            return None
        try:
            rel = f"research/{_slug(tema)}-{str(job.id)[:8]}.md"
            res = await sandbox.write_file(rel, relatorio)
            if getattr(res, "ok", False):
                return f"/workspace/{rel}"
        except Exception as e:  # noqa: BLE001 — sandbox fora não falha a pesquisa
            logger.warning("[Pesquisa %s] cópia no workspace falhou: %s", job.id, e)
        return None

    return run


async def _apagar(svc: Any, pid: str) -> None:
    """``DELETE`` no serviço: mata o processo e o gasto para. Nunca levanta."""
    try:
        await svc.cancelar(pid)
    except Exception as e:  # noqa: BLE001
        logger.warning("[Pesquisa %s] DELETE no serviço falhou: %s", pid, e)
