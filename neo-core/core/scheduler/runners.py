"""Runners dos disparos agendados (docs/scheduler-plan.md §5 e §6).

Um runner por ação. Todos devolvem o dicionário de estado terminal que o
JobManager persiste — então concorrência, timeout, reconcile de boot e entrega
proativa continuam sendo dele. A agenda não executa nada por fora desse trilho.

Duas coisas aqui merecem atenção porque parecem detalhe e não são:

* **``texto_literal``.** O ProactiveDispatcher redige o aviso com um LLM. Isso é
  ótimo para "o script terminou com exit 1" e péssimo para um alerta de texto
  fixo (que vira paráfrase) ou para a resposta de um turno cognitivo (que já
  saiu com a persona certa e só perderia qualidade sendo reescrita por um
  modelo menor). Quem sabe o texto final põe em ``texto_literal`` e o dispatcher
  entrega como está.
* **O contador da tarefa mora aqui.** O tick dispara e esquece; é o runner que
  vê o desfecho — e portanto é ele quem zera ou incrementa
  ``consecutive_errors`` e arma o disjuntor.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable
from uuid import UUID

from core.authority import turno_de_fundo
from core.scheduler.conditions import fingerprint
from core.scheduler.timing import in_quiet_hours, quiet_hours_end, to_local, to_utc_naive, utcnow
from db.models.agent_job import AgentJob
from db.models.scheduled_task import (
    CREW_ROUTINE_ACTION, CREW_ROUTINE_JOB_KIND, MAX_CONSECUTIVE_ERRORS, ScheduledTask,
)
from shared import ToolCall

logger = logging.getLogger(__name__)

#: Teto absoluto de um turno agendado, mesmo que a tarefa peça mais.
_MAX_TURN_SECONDS = 1800


def build_scheduled_runner(
    *,
    db: Any,
    service: Any,
    ai_service: Any = None,
    memory: Any = None,
) -> Callable[[AgentJob], Awaitable[dict]]:
    """Devolve o runner que o JobManager chama para todo ``scheduled_*``."""

    from core.scheduler.memory import MemoryStore

    # Memória das tarefas (agenda F2): estado e resultados anteriores, guardados pelo código.
    if memory is None and db is not None:
        memory = MemoryStore(db)

    async def run(job: AgentJob) -> dict:
        spec = job.spec_json or {}
        action_kind = str(spec.get("action_kind") or "").strip()
        if job.kind == CREW_ROUTINE_JOB_KIND and action_kind == CREW_ROUTINE_ACTION:
            from core.crew.bot_routines import run_occurrence

            return await run_occurrence(db, job)
        task = await _load_task(db, spec.get("scheduled_task_id"))
        action = dict(spec.get("action") or {})

        try:
            if action_kind == "notify":
                terminal = _run_notify(action)
            elif action_kind == "tool":
                terminal = await _run_tool(job, action, spec, ai_service)
            elif action_kind == "job":
                terminal = await _run_job_action(job, action, ai_service)
            elif action_kind == "prompt":
                terminal = await _run_prompt(job, action, spec, ai_service, db, task, memory=memory)
            else:
                terminal = {
                    "status": "failed",
                    "result_summary": f"Ação agendada desconhecida: {action_kind!r}",
                }
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("[agenda] disparo %s quebrou", job.id)
            terminal = {"status": "failed", "result_summary": f"Erro no disparo: {exc}"}

        terminal = _apply_only_if_changed(terminal, task, spec)
        terminal = _apply_quiet_hours(terminal, spec)
        await _finish_memory(memory, task, job, terminal)
        await _settle_task(db, service, task, terminal, job)
        return terminal

    return run


# ──────────────────────────────────────────────────────────────────────
# Ações
# ──────────────────────────────────────────────────────────────────────

def _run_notify(action: dict) -> dict:
    """Alerta de texto fixo: zero LLM, zero rede, zero surpresa."""
    titulo = str(action.get("titulo") or "").strip()
    corpo = str(action.get("corpo") or "").strip()
    texto = "\n\n".join(p for p in (titulo, corpo) if p) or titulo or corpo
    return {
        "status": "completed",
        "result_summary": texto,
        "extra_metadata_patch": {"texto_literal": texto},
        "_fingerprint_source": texto,
    }


async def _run_tool(job: AgentJob, action: dict, spec: dict, ai_service: Any) -> dict:
    """Uma tool server-side, direto, sem turno cognitivo."""
    if ai_service is None:
        return {"status": "failed", "result_summary": "AIService indisponível para executar a tool."}
    nome = str(action.get("tool") or "").strip()
    argumentos = dict(action.get("arguments") or {})
    if not nome:
        return {"status": "failed", "result_summary": "Disparo de tool sem nome de tool."}

    permitido, motivo = _tool_allowed(nome, spec.get("tool_policy") or {})
    if not permitido:
        return {"status": "failed", "result_summary": motivo}

    executor = ai_service.build_request_executor(
        user_id=job.user_id,
        session_id=job.session_id,
        metadata={"source": "schedule", "unattended": True, "_operation_turn_id": str(job.id)},
        user_message=job.title or "",
    )
    timeout = _timeout_of(spec)
    # Autoridade do turno: este disparo não passa pelo `process_message`, então
    # sem isto rodava como "fora de turno" — e o portão trata fora de turno como
    # permitir. A regra de `unattended` (sem ninguém na frente, saída pede
    # aprovação) não valia justamente no caminho mais desacompanhado que existe.
    # `tool_policy` continua sendo a trava de QUAIS tools; o portão decide se
    # ESTA chamada, neste turno, pode entregar algo a terceiro.
    try:
        with turno_de_fundo({"source": "schedule", "unattended": True}, job.user_id):
            resultado = await asyncio.wait_for(
                executor.execute_tool_call(ToolCall(name=nome, arguments=argumentos)),
                timeout=timeout,
            )
    except asyncio.TimeoutError:
        return {"status": "timeout", "result_summary": f"A tool {nome} passou de {timeout}s."}

    erro = getattr(resultado, "error", None)
    payload = getattr(resultado, "result", resultado)
    if erro:
        return {"status": "failed", "result_summary": f"{nome} falhou: {erro}"}
    return {
        "status": "completed",
        "result_summary": f"{nome} → {_short(payload)}",
        "_fingerprint_source": payload,
    }


async def _run_job_action(job: AgentJob, action: dict, ai_service: Any) -> dict:
    """Enfileira um job pesado (pesquisa, navegador, sandbox) pela tool dele.

    Reusar a tool em vez de montar o ``agent_job`` na mão não é preguiça: é o
    que garante que uma pesquisa agendada nasça com a ``research_task`` junto —
    do contrário o job roda e morre sem ter o que executar.
    """
    from core.scheduler.service import JOB_ACTION_TOOLS

    kind = str(action.get("kind") or "").strip()
    tool = JOB_ACTION_TOOLS.get(kind)
    if not tool:
        return {"status": "failed", "result_summary": f"Tipo de job agendado inválido: {kind!r}"}
    resultado = await _run_tool(
        job,
        {"tool": tool, "arguments": dict(action.get("spec") or {})},
        {"tool_policy": {}},
        ai_service,
    )
    if resultado.get("status") != "completed":
        return resultado
    # O job FILHO é quem avisa quando terminar. Falar duas vezes ("comecei" +
    # "terminei") por uma tarefa que o usuário agendou e já sabe que existe é
    # ruído — e ruído é o que faz agenda ser desligada.
    resultado["notify_policy"] = "silent"
    return resultado


async def _run_prompt(
    job: AgentJob,
    action: dict,
    spec: dict,
    ai_service: Any,
    db: Any,
    task: ScheduledTask | None,
    *,
    memory: Any = None,
) -> dict:
    """Um turno cognitivo completo, como se o usuário tivesse falado — quase.

    O "quase" é o ``metadata`` (§6): ``source=schedule`` tira o turno do afeto e
    da birra, ``unattended`` tira as tools client-side da mesa e devolve um
    CLIENT_TOOL ao cognitivo.
    """
    if ai_service is None:
        return {"status": "failed", "result_summary": "AIService indisponível para o turno."}
    texto = str(action.get("texto") or "").strip()
    if not texto:
        return {"status": "failed", "result_summary": "Disparo de prompt sem texto."}

    metadata = {
        "source": "schedule",
        "unattended": True,
        "client": "neo-scheduler",
        "scheduled_task_id": spec.get("scheduled_task_id"),
    }
    if spec.get("continuation_of"):
        # Continuação de um job que o DANIEL pediu (o `then` dele): no portão, é
        # turno dele, não da agenda. Decisão dele em 02/12: como agenda ("sem
        # ninguém na frente"), o `web_fetch` só lia URL vinda de resultado, e a
        # recuperação da falha parava (E2E 77411fef). `unattended` continua tirando
        # as tools do Mac (pode não haver ninguém no computador) e `source=schedule`
        # continua fora do afeto e da birra. O que o turno LER continua
        # contaminando o turno, como em qualquer turno dele.
        metadata["principal"] = "admin"
        contexto = spec.get("contexto_da_continuacao") or {}
        if contexto.get("pedido"):
            from core.pipeline.types import ContextoDaContinuacao

            metadata["_continuacao_do_job"] = ContextoDaContinuacao(contexto["pedido"], contexto.get("feito"))
    if action.get("modelo"):
        metadata["model"] = action["modelo"]

    # Memória (agenda F2, §3.2–§3.4): quem liga é a regra do código; o turno recebe
    # o bloco montado aqui (estado salvo + últimos resultados), nunca o histórico.
    from core.scheduler.memory import build_memory_block, effective_memory, extract_state, normalize_state

    cfg = _scheduler_cfg()
    anterior = None
    mem_on, mem_why = False, ""
    if memory is not None and task is not None:
        anterior = await memory.load(task.id)
        if anterior is not None:
            mem_on, mem_why = effective_memory(task, anterior.choice)
        if mem_on:
            from core.scheduler.timing import get_tz

            recentes = await memory.recent_results(
                task.id, exclude_job=job.id, k=cfg.memory_recent_results, max_chars=cfg.memory_result_max_chars,
            )
            metadata["schedule_memory"] = True
            metadata["schedule_context"] = build_memory_block(
                task_name=task.name, run_seq=(job.extra_metadata or {}).get("run_seq"), memory=anterior,
                recent=recentes, tz=_tz_or_none(get_tz, task.timezone),
            )

    final: str | None = None
    pendente_cliente: str | None = None
    arquivos: list | None = None

    async def _consumir() -> None:
        nonlocal final, pendente_cliente, arquivos
        # `job.session_id` é a conversa da tarefa, resolvida no `materialize`
        # (`ScheduleService._task_session`). O turno não recebe o histórico dela:
        # `source=schedule` zera o histórico no `process_user_input`.
        async for resp in ai_service.process_user_input(
            user_message=texto,
            session_id=job.session_id,
            user_id=job.user_id,
            service="neo-scheduler",
            metadata=metadata,
        ):
            pedido = getattr(resp, "tool_request", None) or getattr(resp, "command_request", None)
            if pedido and not getattr(resp, "is_final", False):
                pendente_cliente = str((pedido or {}).get("name") or pedido)[:120]
            if getattr(resp, "is_final", False):
                final = resp.message
                # Arquivo entregue por file_save no turno: sem isto o aviso chega ao
                # chat sem o botão de download (o turno não tinha ninguém na frente).
                arquivos = (getattr(resp, "metadata", None) or {}).get("files") or None

    timeout = _timeout_of(spec)
    try:
        await asyncio.wait_for(_consumir(), timeout=timeout)
    except asyncio.TimeoutError:
        return {
            "status": "timeout",
            "result_summary": f"O turno agendado passou de {timeout}s e foi interrompido.",
        }

    if not final:
        motivo = (
            f"O turno pediu atuação na máquina do usuário ({pendente_cliente}) e não havia "
            "ninguém na frente."
            if pendente_cliente
            else "O turno agendado terminou sem resposta final."
        )
        return {"status": "failed", "result_summary": motivo}

    # O que vai ao Daniel sai sem os marcadores; o estado fica para a próxima execução.
    ext = extract_state(final, state_max_chars=cfg.state_max_chars)
    if ext.fake_tools:
        logger.warning(
            "[agenda] '%s': %d tool(s) escrita(s) como texto apagada(s) do aviso (D2)",
            getattr(task, "name", job.title), ext.fake_tools,
        )
    texto = ext.text
    patch: dict[str, Any] = {"texto_literal": texto, **({"files": arquivos} if arquivos else {})}
    terminal: dict[str, Any] = {
        "status": "completed",
        "result_summary": texto,
        # A resposta já saiu com a persona do Neo. Mandar o redator do dispatcher
        # reescrevê-la só a encurtaria e a pioraria.
        "extra_metadata_patch": patch,
        "_fingerprint_source": texto,
    }
    if spec.get("entrega_do_job_fala"):
        await _calar_se_so_relatou(terminal, patch, job, db, memory, final, texto, arquivos)
    if mem_on:
        igual = bool(
            ext.state and anterior is not None and anterior.state.strip()
            and normalize_state(anterior.state) == normalize_state(ext.state)
        )
        terminal["_memory"] = {"state": ext.state, "no_change": ext.no_change, "state_same": igual}
        patch["memory"] = mem_why
        if ext.state is None:
            # O estado anterior fica como está (§3.4); a taxa disto é a medida do §7.
            patch["state_missing"] = True
            logger.info("[agenda] '%s' sem [[STATE]]: o estado anterior fica", task.name)
    if texto != (final or "").strip():
        # O turno gravou a resposta crua na conversa da tarefa: acertar (`_finish_memory`).
        terminal["_reply_clean"] = texto
    return terminal


#: Motivo gravado na resposta calada da continuação (`_calar_se_so_relatou`).
CALADA_ENTREGA_JA_FALOU = "a entrega do job já tinha respondido"


async def _calar_se_so_relatou(
    terminal: dict, patch: dict, job: AgentJob, db: Any, memory: Any,
    final: str, texto: str, arquivos: list | None,
) -> None:
    """Continuação de um job cuja entrega JÁ falou: sem trabalho, ela não fala de novo.

    A entrega do navegador, do Claude Code e do lote vai ao chat mesmo com
    ``then`` (`ENTREGA_FALA_COM_THEN`), e desde as 3 camadas (28/11) já traz a
    conclusão. Um ``then`` que só manda relatar ("informe quantas questões…",
    "resuma o que apareceu na tela") virava um segundo balão com a mesma coisa
    20 s depois: 9 de 9 jobs do navegador com ``then`` desde 29/11. No 8aae58ee
    o segundo ainda contradizia o desfecho conferido (fai_20261203_aj4n).

    A regra é do código, pelo que o turno FEZ, e não pelo texto do ``then``:
    sem arquivo e sem nenhuma tool fora de ``continuacao_tools_sem_trabalho``
    (ler o que o job trouxe, o caderno), a resposta fica gravada na conversa com
    ``silenced`` e não vira balão nem notificação. Calar não apaga: o próximo
    turno a vê no histórico. Na dúvida (resposta não achada), fala, como antes.
    """
    try:
        from shared.ajustes import ajustes

        aj = ajustes().jobs
    except Exception:  # noqa: BLE001 — ajuste ilegível: fala, como antes
        return
    if not aj.continuacao_calada_sem_trabalho or arquivos:
        return
    resposta = await _resposta_do_turno(db, job, final, texto)
    if resposta is None:
        return
    meta = resposta.extra_metadata if isinstance(resposta.extra_metadata, dict) else {}
    if meta.get("files"):
        return
    sem_trabalho = set(aj.continuacao_tools_sem_trabalho)
    usadas = [
        str(e.get("tool") or "").strip()
        for e in (meta.get("tool_trace") or [])
        if isinstance(e, dict)
    ]
    trabalho = [t for t in usadas if t and t not in sem_trabalho]
    if trabalho:
        return
    terminal["notify_policy"] = "silent"
    patch["silenced"] = CALADA_ENTREGA_JA_FALOU
    logger.info(
        "[Jobs] continuação %s calada: a entrega do job %s já respondeu e o turno não fez trabalho (tools: %s)",
        job.id, (job.spec_json or {}).get("continuation_of"), ", ".join(usadas) or "nenhuma",
    )
    if memory is not None and job.session_id is not None:
        await memory.mark_reply(
            job.session_id, job.started_at or job.created_at or utcnow(),
            text_=None, meta={"silenced": CALADA_ENTREGA_JA_FALOU}, message_id=resposta.id,
        )


async def _resposta_do_turno(db: Any, job: AgentJob, final: str, texto: str) -> Any:
    """A mensagem que o turno da continuação gravou, ou ``None`` se não deu para achar.

    Olha o banco, e não o caminho do turno: ele tem uma dezena de lugares que
    gravam a resposta, cada um com o seu ``tool_trace``. É a mesma conferência
    do `_turno_ja_gravou` do dispatcher: o texto igual, gravado depois do início
    do job. A entrega do job (``source=agent_job``) grava na mesma conversa e
    na mesma hora, por isso o texto tem de bater: "a última resposta" não serve.
    """
    if db is None or job.session_id is None:
        return None
    alvos = {t for t in ((final or "").strip(), (texto or "").strip()) if t}
    if not alvos:
        return None
    try:
        recentes = await db.fetch_session_messages(session_id=job.session_id, limit=6, roles=["assistant"])
    except Exception as exc:  # noqa: BLE001 — sem a conferência, fala como antes
        logger.debug("[Jobs] não li a resposta da continuação %s: %s", job.id, exc)
        return None
    desde = _utc_naive(job.started_at)
    for m in reversed(recentes or []):
        meta = m.extra_metadata if isinstance(m.extra_metadata, dict) else {}
        if meta.get("source") == "agent_job":
            continue
        criado = _utc_naive(m.created_at)
        if desde is not None and (criado is None or criado < desde):
            continue
        if str(m.content or "").strip() in alvos:
            return m
    return None


def _utc_naive(quando: datetime | None) -> datetime | None:
    """UTC sem fuso: o banco devolve as duas formas, e comparar as duas quebra."""
    if quando is None or quando.tzinfo is None:
        return quando
    from datetime import timezone

    return quando.astimezone(timezone.utc).replace(tzinfo=None)


# ──────────────────────────────────────────────────────────────────────
# Pós-processamento comum
# ──────────────────────────────────────────────────────────────────────

def _tool_allowed(nome: str, policy: dict) -> tuple[bool, str]:
    deny = {str(x) for x in (policy.get("deny") or [])}
    allow = {str(x) for x in (policy.get("allow") or [])}
    if nome in deny:
        return False, f"A tool {nome} está na lista de bloqueio desta tarefa."
    if allow and nome not in allow:
        return False, f"A tool {nome} não está na lista permitida desta tarefa."
    return True, ""


def _timeout_of(spec: dict) -> int:
    policy = spec.get("tool_policy") or {}
    try:
        segundos = int(policy.get("max_seconds") or 600)
    except (TypeError, ValueError):
        segundos = 600
    return max(30, min(segundos, _MAX_TURN_SECONDS))


def _apply_only_if_changed(terminal: dict, task: ScheduledTask | None, spec: dict) -> dict:
    """Nada mudou → cala a boca (mas registra). Regra no código (§3.5), três sinais:

    - o turno começou com ``[[NO_CHANGE]]`` (o "se nada mudou, diga sem mudanças"
      que ele já escrevia nos prompts, agora como marcador);
    - o estado novo, normalizado, é igual ao anterior;
    - o hash da prosa é igual ao da vez passada (a regra antiga: o LLM reescreve a
      resposta toda vez, então sozinha quase nunca calava).

    Calar não apaga nada: a execução fica na conversa da tarefa com ``silenced``.
    """
    fonte = terminal.pop("_fingerprint_source", None)
    if not spec.get("only_if_changed") or terminal.get("status") != "completed":
        if fonte is not None:
            terminal["_novo_fingerprint"] = fingerprint(fonte)
        return terminal
    novo = fingerprint(fonte)
    terminal["_novo_fingerprint"] = novo
    mem = terminal.get("_memory") or {}
    anterior = spec.get("last_fingerprint")
    motivo = None
    if mem.get("no_change"):
        motivo = "o turno disse que nada mudou"
    elif mem.get("state_same"):
        motivo = "estado igual ao anterior"
    elif anterior and anterior == novo:
        motivo = "resposta igual à anterior"
    if motivo:
        terminal["notify_policy"] = "silent"
        terminal["result_summary"] = f"(sem mudança: {motivo})\n{terminal.get('result_summary', '')}"
        patch = dict(terminal.get("extra_metadata_patch") or {})
        patch["silenced"] = motivo
        terminal["extra_metadata_patch"] = patch
    return terminal


async def _finish_memory(memory: Any, task: ScheduledTask | None, job: AgentJob, terminal: dict) -> None:
    """Grava o estado novo e acerta a resposta que o turno deixou na conversa da tarefa.

    Sempre tira as chaves internas do terminal (o JobManager grava o resto no job).
    """
    mem = terminal.pop("_memory", None)
    limpo = terminal.pop("_reply_clean", None)
    if memory is None or task is None:
        return
    if mem and mem.get("state") and terminal.get("status") == "completed":
        await memory.save_state(task.id, mem["state"], job.id)
    marcas: dict[str, Any] = {}
    silenced = (terminal.get("extra_metadata_patch") or {}).get("silenced")
    if silenced:
        marcas["silenced"] = silenced
    if mem is not None:
        marcas["state_saved"] = bool(mem.get("state"))
    if job.session_id and (limpo is not None or marcas):
        desde = job.started_at or job.created_at or (datetime.utcnow() - timedelta(hours=1))
        await memory.mark_reply(job.session_id, desde, text_=limpo, meta=marcas)


def _scheduler_cfg() -> Any:
    from shared.ajustes import ajustes

    return ajustes().scheduler


def _tz_or_none(get_tz: Any, name: str | None) -> Any:
    try:
        return get_tz(name)
    except Exception:  # noqa: BLE001 — fuso inválido: o bloco sai em UTC
        return None


def _apply_quiet_hours(terminal: dict, spec: dict) -> dict:
    """Silêncio noturno: silenciar, adiar ou forçar (§8.3).

    ``adiar`` não some com o aviso — ele vira um disparo novo marcado para o fim
    do silêncio. É a diferença entre "te aviso às 7h" e "esqueci".
    """
    quiet = spec.get("quiet_hours") or {}
    acao = str(quiet.get("acao") or "").strip()
    if not quiet or not acao or terminal.get("notify_policy") == "silent":
        return terminal
    tz = spec.get("timezone")
    agora_local = to_local(utcnow(), tz)
    if not in_quiet_hours(agora_local, quiet):
        return terminal
    if acao == "forcar":
        return terminal
    if acao == "silenciar":
        terminal["notify_policy"] = "silent"
        terminal["result_summary"] = f"(silenciado: horário de silêncio)\n{terminal.get('result_summary','')}"
        return terminal
    if acao == "adiar":
        fim = quiet_hours_end(agora_local, quiet)
        if fim is not None:
            terminal["notify_policy"] = "silent"
            terminal["_adiar_para"] = to_utc_naive(fim)
    return terminal


async def _settle_task(
    db: Any, service: Any, task: ScheduledTask | None, terminal: dict, job: AgentJob
) -> None:
    """Fecha a conta da tarefa: contadores, disjuntor e o adiamento pendente."""
    adiar_para = terminal.pop("_adiar_para", None)
    novo_fp = terminal.pop("_novo_fingerprint", None)
    patch = terminal.pop("extra_metadata_patch", None)
    if patch:
        terminal["extra_metadata"] = {**(job.extra_metadata or {}), **patch}

    if adiar_para is not None:
        await _agendar_adiamento(db, job, terminal, adiar_para)

    if task is None:
        return

    status = terminal.get("status")
    fields: dict[str, Any] = {
        "last_status": str(status or ""),
        "last_run_at": datetime.utcnow(),
        "last_job_id": job.id,
        "run_count": (task.run_count or 0) + 1,
    }
    if novo_fp:
        fields["last_fingerprint"] = novo_fp

    if status == "completed":
        fields["consecutive_errors"] = 0
    else:
        erros = (task.consecutive_errors or 0) + 1
        fields["consecutive_errors"] = erros
        if erros >= MAX_CONSECUTIVE_ERRORS:
            # Disjuntor: pausa E avisa. Uma agenda que falha em silêncio é pior
            # que não ter agenda — então o disparo que abriu o disjuntor entrega
            # a notícia, mesmo que a política fosse silenciosa.
            fields["enabled"] = False
            fields["paused_reason"] = (
                f"pausada após {erros} falhas seguidas — a última: "
                f"{str(terminal.get('result_summary') or '')[:200]}"
            )
            terminal["notify_policy"] = "chat"
            terminal["result_summary"] = (
                f"⚠️ Desliguei a tarefa \"{task.name}\": {erros} falhas seguidas.\n\n"
                f"{terminal.get('result_summary', '')}"
            )
            terminal.pop("extra_metadata", None)

    # Teto de execuções: chegou no fim, desliga (sem isso, `max_runs` seria só
    # um número bonito na tela).
    if task.max_runs and fields["run_count"] >= task.max_runs:
        fields["enabled"] = False
        fields["paused_reason"] = f"concluída: atingiu o teto de {task.max_runs} execuções"

    try:
        await db.update_scheduled_task(task.id, **fields)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[agenda] não consegui atualizar a tarefa %s: %s", task.id, exc)


async def _agendar_adiamento(db: Any, job: AgentJob, terminal: dict, quando: datetime) -> None:
    """Cria o disparo que entrega o aviso quando o silêncio acabar."""
    texto = str(terminal.get("result_summary") or "").strip()
    if not texto:
        return
    try:
        await db.create_agent_job(
            AgentJob(
                user_id=job.user_id,
                session_id=job.session_id,
                kind="scheduled_notify",
                title=job.title,
                spec_json={
                    **(job.spec_json or {}),
                    "action_kind": "notify",
                    "action": {"titulo": "", "corpo": texto},
                    "quiet_hours": {},  # já foi adiado uma vez; não adia de novo
                    "only_if_changed": False,
                },
                status="queued",
                next_run_at=quando,
                notify_policy="chat",
                extra_metadata={**(job.extra_metadata or {}), "adiado_de": str(job.id)},
            )
        )
        logger.info("[agenda] aviso de %s adiado para %s (horário de silêncio)", job.id, quando)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[agenda] falha ao adiar o aviso de %s: %s", job.id, exc)


# ──────────────────────────────────────────────────────────────────────

async def _load_task(db: Any, task_id: Any) -> ScheduledTask | None:
    if not task_id:
        return None
    try:
        return await db.get_scheduled_task(_as_uuid(task_id))
    except Exception:  # noqa: BLE001
        return None


def _as_uuid(value: Any) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


def _short(value: Any, limit: int = 1500) -> str:
    import json

    if isinstance(value, str):
        texto = value
    else:
        try:
            texto = json.dumps(value, ensure_ascii=False, default=str)
        except Exception:  # noqa: BLE001
            texto = str(value)
    return texto if len(texto) <= limit else texto[:limit] + "…"
