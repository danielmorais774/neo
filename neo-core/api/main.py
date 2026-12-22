"""Main FastAPI application for Neo Core 2."""

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from typing import AsyncIterator

from api.access_log import protect_access_logs

# Configure logging early so all loggers (including modules) respect LOG_LEVEL
_log_level = os.environ.get("LOG_LEVEL", "INFO").upper()

# App logs (/app/logs/app.log) are written by the container entrypoint, which tees
# uvicorn's stdout+stderr into that file (see entrypoint-dev.sh, `> >(tee ...) 2>&1`).
# We must NOT also attach a FileHandler to the same path: root's StreamHandler
# already reaches app.log via stderr→tee, so a second FileHandler wrote every
# `logger.*` line TWICE into app.log (while bare `print()`s appeared once). Keeping
# a single writer (the tee) gives one clean copy — and `docker logs` still shows it.
_logs_dir = os.environ.get("SESSION_LOGS_DIR", "/app/logs")
try:
    os.makedirs(_logs_dir, exist_ok=True)
except Exception as e:
    print(f"⚠️  Could not create logs dir {_logs_dir}: {e}")

# Configure root logger. Its StreamHandler goes to stderr, which the entrypoint
# tees into app.log (uvicorn's own loggers already emit there the same way).
logging.basicConfig(
    level=getattr(logging, _log_level, logging.INFO),
    format="%(levelname)s:     %(name)s - %(message)s",
    force=True,
)
protect_access_logs()
# Silence noisy third-party loggers
for _noisy in ("pymongo", "grpc", "grpc._cython", "httpcore", "httpx", "hpack"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.routes import affect, auth, context, desktop, health, debug, quick_help, session_logs, knowledge_graph, whatsapp, missions, devices, app_logs, intent_config, llm_catalog, model_config, voice_config, file_edit_config, claude_code_config, transcricao_config, spotify, skills, research, pesquisa_interna, files, connections, datasets, events, schedules, release, noticias, presence, attention, channels, crew
from api.auth import assert_secret_configured, auth_mode, require_owner, require_principal
from api.security import require_panel_jwt
from core import (
    AgentExecutor,
    ContextCompactor,
    EmbeddingService,
    HybridMemorySearch,
    IntentRouter,
    LLMRouter,
    PersistentSessionManager,
    PreferenceExtractor,
    TokenCounter,
    ToolExecutor,
    ToolRegistry,
)
from core.agent.context_selector import PromptContextSelector
from core.memory import SessionManager
from core.pks import PKSService
from core.skills.skill_executor import SkillExecutor
from core.skills.whatsapp_messaging.pipeline import WhatsAppMessagingPipeline
from core.notifications import NotificationBroker
from db import AsyncPostgresClient
from modules.desktop import AIService, DesktopService, DESKTOP_TOOLS
from api.routes.devices import ws_router as devices_ws_router
from api.routes import argus_drive, email_watch
from modules.weather import WEATHER_TOOLS, WeatherExecutor
from modules.devices import DEVICE_CONTROL_TOOLS, DEVICES_TOOLS, DevicesExecutor
from modules.voice import VOICE_TOOLS, VoiceExecutor
from modules.config import CONFIG_TOOLS, ConfigExecutor, build_default_registry
from observability.logger import ObservabilityLogger, set_obs
from shared.config import Settings, get_settings

logger = logging.getLogger(__name__)

# Instâncias globais
_tool_registry: ToolRegistry | None = None
_tool_executor: ToolExecutor | None = None
_llm_router: LLMRouter | None = None
_agent_executor: AgentExecutor | None = None
_session_manager: SessionManager | None = None
_desktop_service: DesktopService | None = None
_ai_service: AIService | None = None
_db: AsyncPostgresClient | None = None
_notification_broker: NotificationBroker | None = None
_skill_executor: SkillExecutor | None = None


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Lifecycle manager - inicializa e limpa recursos."""
    global _tool_registry, _tool_executor, _llm_router, _agent_executor
    global _session_manager, _desktop_service, _ai_service, _db
    global _notification_broker, _skill_executor

    settings = get_settings()
    print(f"🚀 Initializing Neo Core 2 v2.1.0...")

    # ── Database (async) ──────────────────────────────────────────
    _db = AsyncPostgresClient(settings.database_url)
    if settings.neo_environment == "development":
        from sqlalchemy import text

        async with _db.get_session() as session:
            is_dev = await session.scalar(
                text("SELECT current_schema() = :schema AND current_user = :schema"),
                {"schema": settings.database_schema},
            )
        if not is_dev:
            await _db.dispose()
            raise RuntimeError("O Core Dev precisa conectar com a role e o schema neo_dev.")
    print(f"✅ Async database pool ready")

    # ── Observability (MongoDB, fire-and-forget) ──────────────────
    obs = ObservabilityLogger()
    await obs.connect()  # gracefully no-ops if mongo unavailable
    set_obs(obs)

    # ── Intelligence layer ────────────────────────────────────────
    token_counter = TokenCounter()
    context_compactor = ContextCompactor(llm_router=None, token_counter=token_counter)  # wired below after LLMRouter

    # ── Core components ───────────────────────────────────────────
    _tool_registry = ToolRegistry()
    _tool_executor = ToolExecutor(_tool_registry, db=_db)
    from core.workbench.saidas_servidor import limpar_saidas_expiradas

    _saidas_gc_task = asyncio.create_task(limpar_saidas_expiradas(_db), name="limpar-saidas-expiradas")
    _llm_router = LLMRouter()
    app.state.crew_llm_router = _llm_router
    # Catálogo de providers/modelos (painel → Providers): troca a semente pelo
    # banco e remonta os providers com as chaves gravadas lá. Nunca levanta —
    # sem as tabelas, segue com a semente (o mesmo catálogo de antes do CRUD).
    from modules.llm_catalog.store import refresh as refresh_llm_catalog

    _catalog = await refresh_llm_catalog(_db, _llm_router)
    print(f"✅ LLM catalog: {_catalog.source} ({len(_catalog.providers)} providers, {len(_catalog.models)} models)")
    _session_manager = SessionManager()  # legacy in-memory (used by DesktopService)

    # Wire LLM into compactor after LLMRouter is ready
    context_compactor.llm_router = _llm_router

    _agent_executor = AgentExecutor(
        llm_router=_llm_router,
        tool_registry=_tool_registry,
        tool_executor=_tool_executor,
        token_counter=token_counter,
        compactor=context_compactor,
        # Lê o role "cognitive" (aba Modelos do painel) a cada turno.
        db=_db,
    )

    # ── Register tools ────────────────────────────────────────────
    _tool_registry.register_many(DESKTOP_TOOLS)      # client-side
    _tool_registry.register_many(WEATHER_TOOLS)       # server-side
    _tool_registry.register_many(DEVICES_TOOLS)       # server-side
    # device_control / device_power (docs/device-control-plan.md). Registradas
    # sempre; quem decide se o cérebro as VÊ são as flags neo_device_control_enabled
    # e neo_device_power_enabled em cognitive_tools_for.
    _tool_registry.register_many(DEVICE_CONTROL_TOOLS)  # server-side
    from modules.pks_search import PKS_SEARCH_TOOLS, PKSSearchExecutor
    _tool_registry.register_many(PKS_SEARCH_TOOLS)    # server-side

    # Register server-side module executors
    weather_executor = WeatherExecutor()
    _tool_executor.register_module_executor("weather", weather_executor)

    # Web search (camada 1 — docs/web-search-deep-research-plan.md): busca inline
    # do cognitivo (SearXNG self-host + fallback ddgs). Leitura global, como weather.
    _web_search_executor = None
    if settings.web_search_enabled:
        from modules.web_search import WEB_SEARCH_TOOLS, WebSearchExecutor

        _web_search_executor = WebSearchExecutor(
            searxng_url=settings.searxng_url,
            backends_order=settings.web_search_backends,
            cache_ttl=settings.web_search_cache_ttl,
            fetch_max_chars=settings.web_fetch_max_chars,
        )
        _tool_registry.register_many(WEB_SEARCH_TOOLS)
        _tool_executor.register_module_executor("web_search", _web_search_executor)
        app.state.web_search_executor = _web_search_executor
        print(f"✅ Web search wired (backends={settings.web_search_backends})")

    # Cofre Fernet: só existe com NEO_CRED_KEY. build_credential_store importa
    # `cryptography` LÁ DENTRO — sem chave, a lib nem é tocada e o broker recusa
    # 'fernet://' com mensagem clara (só 'env://' funciona).
    #
    # Fica FORA do bloco do gateway de propósito: o cofre passou a ter três
    # consumidores (gateway, tools de email e credenciais do browser), e amarrá-lo
    # a NEO_GATEWAY_ENABLED faria o email do Neo sumir ao desligar o gateway.
    from core.credentials import build_credential_store

    _cred_store = build_credential_store(db=_db, key=settings.neo_cred_key)
    app.state.credential_store = _cred_store

    # Cofre visível ao cérebro (catálogo SEM segredo) + caixa de email do Neo.
    # Registry e executor no MESMO lugar: registrar a tool sem executor faz o
    # roteador oferecer algo que morre na hora de rodar (lição das job tools).
    if _cred_store is not None:
        from core.credentials.tools import VAULT_TOOLS, VaultToolExecutor
        from core.mailbox import EMAIL_SEND_TOOLS, EMAIL_TOOLS, MailboxToolExecutor

        _tool_registry.register_many(VAULT_TOOLS)
        _tool_executor.register_module_executor("vault", VaultToolExecutor(_cred_store))
        _email_tools = list(EMAIL_TOOLS)
        if settings.neo_email_send_enabled:
            _email_tools += EMAIL_SEND_TOOLS
        _tool_registry.register_many(_email_tools)
        # O catálogo nasce mais abaixo no boot: o `email_anexo` o resolve na hora.
        _tool_executor.register_module_executor(
            "email",
            MailboxToolExecutor(
                _cred_store, get_file_store=lambda: getattr(app.state, "file_store", None)
            ),
        )
        _nomes = "/".join(t.name for t in _email_tools)
        print(f"✅ Cofre wired (vault_list + {_nomes})")

    # Memória de trabalho do Daniel (Zion, docs/zion-integracao-plan.md §7).
    # Registry e executor sempre juntos, sempre registrados: quem decide se as
    # tools aparecem é o `[zion] consulta_habilitada` do neo.toml, lido a cada
    # turno (vale sem reiniciar). Desligada, o roteador, o SERVER_TOOL e o
    # cérebro não as veem (`core.zion.visivel`), e o executor recusa.
    from core.zion import ZION_TOOLS, ZionToolExecutor, consulta_ligada

    _tool_registry.register_many(ZION_TOOLS)
    _tool_executor.register_module_executor("zion", ZionToolExecutor())
    print(
        "✅ Zion wired (zion_overview/zion_search/zion_get; consulta "
        f"{'ligada' if consulta_ligada() else 'desligada no neo.toml'})"
    )

    # Service Gateway (docs/service-gateway-dsl-plan.md): HTTP arbitrário para
    # serviços cadastrados (HA, GitHub, …) sem o LLM ver credencial. Registry
    # (db + seed das envs), política deny>confirm>allow, broker env://.
    if settings.neo_gateway_enabled:
        from core.gateway import build_gateway_service
        from modules.services import SERVICE_TOOLS, ServicesExecutor

        _gateway_service = build_gateway_service(
            db=_db, settings=settings, fernet_store=_cred_store
        )
        _tool_registry.register_many(SERVICE_TOOLS)
        _tool_executor.register_module_executor("services", ServicesExecutor(_gateway_service))
        connections.set_context(
            gateway=_gateway_service,
            registry=_gateway_service.registry,
            cred_store=_cred_store,
            db=_db,
        )
        app.state.gateway_service = _gateway_service
        app.state.credential_store = _cred_store
        # Oficina (P6 do Planejador): conta = conexão do gateway com credencial do Cofre. A Oficina só vê o nome
        # e o estado; a verificação passa pelo mesmo pipeline do gateway.
        from core.crew.planner_guard import GatewayAccess, set_probe

        set_probe(GatewayAccess(_gateway_service, _cred_store))
        print(
            "✅ Service Gateway wired (tools service_*; cofre: "
            f"{'ON' if _cred_store else 'OFF — sem NEO_CRED_KEY'})"
        )

    # Default devices executor (no user scoping) — per-user scoping is injected
    # per-request via DevicesContextExecutor in AIService._handle_server_tool.
    devices_executor = DevicesExecutor(db=_db)
    _tool_executor.register_module_executor("devices", devices_executor)

    # Voice (TTS) introspection — server-side, READ-ONLY (voice_list/voice_get).
    # Default (no user scoping); per-request user scoping via set_context in AIService.
    _tool_registry.register_many(VOICE_TOOLS)
    voice_executor = VoiceExecutor(db=_db)
    _tool_executor.register_module_executor("voice", voice_executor)

    # Generic config — server-side. Registry-driven settings (TTS voice/engine, …);
    # config_set persists the active voice into the same row voice reads (Pattern A).
    # Per-request user scoping via set_context in AIService (like voice/devices).
    _tool_registry.register_many(CONFIG_TOOLS)
    config_executor = ConfigExecutor(db=_db, registry=build_default_registry())
    _tool_executor.register_module_executor("config", config_executor)

    # Workbench — o sandbox de execução do próprio Neo (a "bash do Neo").
    # Server-side: o neo-core roda comandos no container irmão via docker exec.
    _workbench_sandbox = None
    _job_manager = None
    _faxina_task = None
    _attention_task = None
    _observed_task = None
    if settings.workbench_enabled:
        from core.workbench import WORKBENCH_TOOLS, WorkbenchExecutor, WorkbenchSandbox

        _workbench_sandbox = WorkbenchSandbox(
            container=settings.workbench_container,
            workspace_root=settings.workbench_workspace_root,
            docker_socket=settings.workbench_docker_socket,
            default_timeout=settings.workbench_default_timeout,
            max_output_bytes=settings.workbench_max_output_bytes,
        )
        _tool_registry.register_many(WORKBENCH_TOOLS)
        _tool_executor.register_module_executor(
            "workbench", WorkbenchExecutor(_workbench_sandbox)
        )
        app.state.workbench_sandbox = _workbench_sandbox
        print(f"✅ Workbench sandbox wired (container={settings.workbench_container})")

        # Transcrição (docs/transcricao-groq.md): o sandbox tira o áudio e o core
        # manda ao Groq com a chave do painel. A tool fica no registry sempre;
        # quem a põe no toolset do cérebro é `_agent_action_tools`, só com chave.
        from core.transcricao import TRANSCRICAO_TOOLS, TranscricaoExecutor

        _tool_registry.register_many(TRANSCRICAO_TOOLS)
        _tool_executor.register_module_executor(
            "transcricao",
            TranscricaoExecutor(
                sandbox=_workbench_sandbox,
                db=_db,
                workspace_local=settings.workbench_workspace_root,
                get_file_store=lambda: getattr(app.state, "file_store", None),
            ),
        )

        # Vídeo do YouTube por nome: escolher pelos dados (e quadros) antes de
        # baixar. A busca e as grades de quadros rodam no sandbox; a visão, aqui.
        from core.video import VIDEO_TOOLS, VideoExecutor

        _tool_registry.register_many(VIDEO_TOOLS)
        _tool_executor.register_module_executor(
            "video",
            VideoExecutor(
                sandbox=_workbench_sandbox,
                llm=_llm_router,
                workspace_local=settings.workbench_workspace_root,
            ),
        )

        # Áudio como arquivo (core/audio): busca, escolha, download e conversão no
        # sandbox, sem perguntar e sem YouTube (docs/audio-obter.md).
        from core.audio import AUDIO_TOOLS, AudioExecutor

        _tool_registry.register_many(AUDIO_TOOLS)
        _tool_executor.register_module_executor("audio", AudioExecutor(sandbox=_workbench_sandbox))

        # Conectores da pesquisa (F10): Openverse, dados oficiais BCB/IBGE e código
        # público (este clona no sandbox). Sempre
        # registrados; quem decide se o cérebro os vê é a flag de cada um em
        # `[pesquisa.conectores]` (core/conectores/tools.py).
        from core.conectores import CONECTORES_TOOLS, ConectoresExecutor

        _tool_registry.register_many(CONECTORES_TOOLS)
        _tool_executor.register_module_executor("conectores", ConectoresExecutor(sandbox=_workbench_sandbox))

        # Faxina do /workspace: nada mais apagava o que o Neo baixa ou gera ali.
        # Regras e liga/desliga em `[faxina]` no neo.toml (core/workbench/faxina.py).
        from core.workbench.faxina import faxina_loop

        _faxina_task = asyncio.create_task(
            faxina_loop(_workbench_sandbox), name="faxina-workspace"
        )
        app.state.faxina_task = _faxina_task

        # Background jobs (workbench). Tools registered for LLM/router visibility;
        # neo_bash_background/job_* dispatch through a per-request JobToolExecutor,
        # not the global one. The manager loop is started later (after the dispatcher
        # is wired), so boot-reconcile notifications can be delivered.
        if settings.neo_scheduler_enabled:
            # Agenda (docs/scheduler-plan.md): as tools entram no registry para
            # aparecerem no catálogo, mas quem as EXECUTA é o seam por-request
            # (_with_schedule_tools) — igual às job tools. O prefixo `schedule_`
            # já está na lista gated do intent_router: só o cognitivo aciona.
            from core.scheduler import SCHEDULE_TOOLS

            _tool_registry.register_many(SCHEDULE_TOOLS)
            print(f"✅ Agenda: {len(SCHEDULE_TOOLS)} tools schedule_* registradas")

        if settings.jobs_enabled:
            from core.jobs import JOB_TOOLS, JobManager

            # As tools do Claude entram sempre: quem liga e desliga é a chave do
            # neo-panel (core/claude_code/chave.py), conferida por quem as lista
            # (classificador, agente do SERVER_TOOL, cérebro) e por quem executa.
            _tool_registry.register_many(JOB_TOOLS)
            from core.jobs import NOTICIAS_TOOLS

            _tool_registry.register_many(NOTICIAS_TOOLS)
            # Pesquisa em segundo plano (kind=research): GPT Researcher no
            # neo-research (docs/pesquisa-web-implementacao-plan.md §2.5).
            from core.jobs.runner_pesquisa import build_pesquisa_runner

            _research_runner = build_pesquisa_runner(
                db=_db, sandbox=_workbench_sandbox, llm_router=_llm_router, web_search=_web_search_executor
            )
            # Runner de browser_task (kind=browser) — delega ao container
            # neo-browser-agent (docs/browser-agent-plan.md).
            _browser_runner = None
            if settings.browser_agent_enabled:
                from core.jobs import build_browser_runner

                _browser_runner = build_browser_runner(
                    db=_db,
                    base_url=settings.browser_agent_url,
                    timeout_s=settings.browser_task_timeout,
                    # GETTER: o File Store nasce mais abaixo neste mesmo bootstrap
                    # (o JobManager vem antes), então quem resolve é o runner, na
                    # hora de guardar o print. Store off = task sem print, só isso.
                    get_file_store=lambda: getattr(app.state, "file_store", None),
                    # Mesmo motivo do getter acima: o cofre nasce antes, mas o
                    # runner só precisa dele na hora de decifrar a credencial.
                    get_credential_store=lambda: getattr(app.state, "credential_store", None),
                    default_screenshots=settings.browser_screenshots_default,
                    max_screenshots=settings.browser_max_screenshots,
                    trace_dir=settings.browser_trace_dir,
                )
                print(f"✅ Browser runner wired (url={settings.browser_agent_url})")
            # Runner do navegador LOCAL (kind=browser_local) — dirige o navegador
            # da máquina do usuário pelo canal de devices (docs/browser-local-plan.md).
            _browser_local_runner = None
            if settings.browser_local_enabled:
                from core.jobs import build_browser_local_runner

                _browser_local_runner = build_browser_local_runner(
                    db=_db,
                    llm_router=_llm_router,
                    model=settings.browser_local_model,
                    max_steps=settings.browser_local_max_steps,
                    job_timeout_s=settings.browser_local_job_timeout,
                    blocked_domains=tuple(
                        d.strip()
                        for d in settings.browser_local_blocked_domains.split(",")
                        if d.strip()
                    ),
                    confirm_sensitive=settings.browser_local_confirm_sensitive,
                    # Mesmo getter do irmão: o File Store nasce depois do JobManager.
                    get_file_store=lambda: getattr(app.state, "file_store", None),
                    max_screenshots=settings.browser_local_max_screenshots,
                    trace_dir=settings.browser_local_trace_dir,
                    # Mesmo padrão do File Store: o PKS nasce DEPOIS do
                    # JobManager, então entra por getter tardio. Sem ele o
                    # `«pks:campo»` não resolve (e não vira valor por acidente).
                    get_pks_service=lambda: getattr(app.state, "pks_service", None),
                    # O caderno também nasce depois: o progresso ao vivo da tarefa
                    # é escrito nele enquanto o job roda.
                    get_working_memory=lambda: getattr(app.state, "working_memory", None),
                    # O cofre: conta nova que o agente cria tem a senha gerada e
                    # guardada aqui, sem passar pelo modelo (F5).
                    get_credential_store=lambda: getattr(app.state, "credential_store", None),
                    # O olho do driver. None = modo texto (o comportamento antigo).
                    vision_model=(
                        settings.browser_local_vision_model
                        if settings.browser_local_vision
                        else None
                    ),
                )
                _vision = (
                    settings.browser_local_vision_model
                    if settings.browser_local_vision
                    else "off"
                )
                print(
                    f"✅ Browser LOCAL runner wired (model={settings.browser_local_model}, "
                    f"visão={_vision})"
                )
            # Vigia de download: laço em código, sem LLM no meio. Só existe se o
            # navegador local existe — é ele quem enfileira o job.
            _download_watch_runner = None
            if settings.browser_local_enabled:
                from core.jobs import build_download_watch_runner

                _download_watch_runner = build_download_watch_runner(db=_db)
                print("✅ Download watch runner wired")
            # Leitura delegada (docs/deep-read-plan.md): subagentes leem documentos
            # no sandbox e escrevem notas + síntese fora do contexto do cérebro.
            _deep_read_runner = None
            if settings.deep_read_enabled and _workbench_sandbox is not None:
                from core.jobs import build_deep_read_runner

                _deep_read_runner = build_deep_read_runner(
                    db=_db,
                    llm_router=_llm_router,
                    sandbox=_workbench_sandbox,
                    # Getters: File Store e caderno nascem mais abaixo neste boot.
                    get_file_store=lambda: getattr(app.state, "file_store", None),
                    get_working_memory=lambda: getattr(app.state, "working_memory", None),
                    timeout_s=settings.deep_read_timeout,
                    doc_concurrency=settings.deep_read_doc_concurrency,
                    llm_concurrency=settings.deep_read_llm_concurrency,
                    chunk_chars=settings.deep_read_chunk_chars,
                    max_parts_per_doc=settings.deep_read_max_parts_per_doc,
                )
                print("✅ Deep read runner wired (leitura delegada de documentos)")
            # Resumo de notícias (docs/noticias-plan.md): o registry de cadastros e
            # o File Store nascem mais abaixo neste boot — por isso os getters.
            _noticias_runner = None
            if settings.noticias_enabled:
                from core.jobs import build_noticias_runner

                _noticias_runner = build_noticias_runner(
                    db=_db,
                    llm_router=_llm_router,
                    get_file_store=lambda: getattr(app.state, "file_store", None),
                    get_dataset_registry=lambda: getattr(app.state, "dataset_registry", None),
                    openrouter_key=settings.openrouter_api_key,
                )
                print("✅ Noticias runner wired (resumo de notícias)")
            # Claude Code delegado (docs/claude-code-delegation-plan.md): o
            # orquestrador é um só; o corpo (Mac do usuário) vem do spec do job.
            # Montado SEMPRE: a chave do neo-panel liga sem reiniciar, e o
            # CLAUDE_CODE_ENABLED do .env virou só o padrão dela.
            from core.claude_code import Limites
            from core.jobs import build_claude_runner

            _claude_runner = build_claude_runner(
                db=_db,
                llm_router=_llm_router,
                get_file_store=lambda: getattr(app.state, "file_store", None),
                modelo_padrao=settings.claude_code_model,
                max_turnos=settings.claude_code_max_turns,
                diario_dir=settings.claude_code_trace_dir,
                modo_permissao=settings.claude_code_permission_mode,
                limites=Limites(
                    rodada_s=float(settings.claude_code_round_timeout),
                    parado_s=float(settings.claude_code_stall_timeout),
                    fora_do_ar_s=float(settings.claude_code_offline_timeout),
                ),
            )
            print(f"✅ Claude Code runner wired (modelo={settings.claude_code_model})")
            # A volta de um pedido entregue numa sessão do Claude do Daniel
            # (docs/ambiente-de-trabalho-plan.md §9.4). Só pergunta ao Mac.
            from core.jobs import build_claude_sessao_runner

            _claude_sessao_runner = build_claude_sessao_runner()
            # Chamado de suporte por e-mail (G3): lê o e-mail e as regras, tria e
            # entrega a ficha. Montado SEMPRE; quem enfileira é o vigia, que só
            # age com `[suporte] habilitado = true`.
            from core.suporte import build_chamado_runner
            from core.suporte.fechar import build_enviar_equipe
            from core.suporte.llm import fabrica as _fabrica_triagem
            from shared.ajustes import ajustes as _ajustes_chamado

            _chamado_runner = build_chamado_runner(
                db=_db,
                get_store=lambda: getattr(app.state, "credential_store", None),
                ajustes=_ajustes_chamado,
                llm_factory=_fabrica_triagem(db=_db, llm_router=_llm_router),
            )
            # Revisão do PR do coder (G7): conferência em código + revisor trocável
            # (docs/suporte-revisor-plan.md). Só roda para um chamado em `revisando`.
            from core.suporte.revisao import build_revisao_runner

            _revisao_runner = build_revisao_runner(
                db=_db,
                get_store=lambda: getattr(app.state, "credential_store", None),
                ajustes=_ajustes_chamado,
                llm_factory=_fabrica_triagem(db=_db, llm_router=_llm_router, papel="revisao"),
                sandbox=_workbench_sandbox,
            )
            _job_manager = JobManager(
                db=_db,
                sandbox=_workbench_sandbox,
                max_concurrent=settings.job_max_concurrent,
                tick_interval=settings.job_tick_interval,
                default_timeout=settings.job_default_timeout,
                workspace_root=settings.workbench_workspace_root,
                research_runner=_research_runner,
                browser_runner=_browser_runner,
                browser_local_runner=_browser_local_runner,
                download_watch_runner=_download_watch_runner,
                deep_read_runner=_deep_read_runner,
                noticias_runner=_noticias_runner,
                claude_runner=_claude_runner,
                claude_sessao_runner=_claude_sessao_runner,
                chamado_runner=_chamado_runner,
                revisao_runner=_revisao_runner,
                chamado_enviar_equipe=build_enviar_equipe(
                    get_store=lambda: getattr(app.state, "credential_store", None),
                    ajustes=_ajustes_chamado,
                ),
            )
            app.state.job_manager = _job_manager
            print("✅ JobManager created (background jobs)")

    # File Store (docs/file-store-plan.md): entrada/catálogo de arquivos. Depende
    # do sandbox para o file_stage (materializa o blob em /workspace/files via cp
    # no workbench) — sem workbench, file_stage recusa e o resto segue funcionando.
    _file_store = None
    _files_gc_task = None
    if settings.neo_files_enabled:
        from core.files import CUPOM_TOOLS, FILE_TOOLS, FilesExecutor, build_file_store, gc_loop

        _file_store = build_file_store(db=_db, settings=settings, sandbox=_workbench_sandbox)
        _file_store.ensure_dirs()
        _tool_registry.register_many(FILE_TOOLS)
        # conferir_cupom: gated pela skill nota-fiscal (fora do read set default).
        _tool_registry.register_many(CUPOM_TOOLS)
        # Composição de imagens (docs/composicao-como-tool-do-cerebro-plan.md): gated
        # pela skill composicao-imagens; o executor é por requisição (precisa do
        # usuário, da conversa e da mensagem do turno), ligado no laço cognitivo.
        from core.composition.tools import COMPOSITION_TOOLS

        _tool_registry.register_many(COMPOSITION_TOOLS)
        _tool_executor.register_module_executor("files", FilesExecutor(_file_store, llm=_llm_router, db=_db))
        files.set_store(_file_store)
        app.state.file_store = _file_store
        _files_gc_task = asyncio.create_task(gc_loop(_file_store, settings.neo_files_gc_interval_s))
        app.state.files_gc_task = _files_gc_task
        print(f"✅ File Store wired (root={settings.neo_files_root}, tools file_*)")

    # Modo Birra (docs/modo-birra-plan.md §3.3): o sweeper desfaz os atos no
    # prazo. Roda uma varredura já no start — o core recarrega a cada save, e um
    # ato pendente de antes do reload precisa ser recuperado, senão a luz fica
    # apagada. Sobe junto com a flag; sem ela não há ato para desfazer.
    _birra_sweeper_task = None
    if settings.neo_birra_enabled:
        from core.agent.birra.revert import sweeper_loop
        from core.agent.birra.store import BirraStore

        def _ha_adapter_factory():
            from core.skills.home_assistant.adapter import HomeAssistantAdapter

            return HomeAssistantAdapter()

        _birra_sweeper_task = asyncio.create_task(
            sweeper_loop(BirraStore(_db), _ha_adapter_factory)
        )
        app.state.birra_sweeper_task = _birra_sweeper_task
        print("✅ Modo Birra: sweeper de reversão ativo")

    # Register whatsapp_messaging tools in the global registry (for discovery / routing)
    from core.skills.whatsapp_messaging.tools import WHATSAPP_MESSAGING_TOOLS
    _tool_registry.register_many(WHATSAPP_MESSAGING_TOOLS)

    # Register home_assistant tools in the global registry (for discovery / routing)
    from core.skills.home_assistant.tools import HOME_ASSISTANT_TOOLS
    _tool_registry.register_many(HOME_ASSISTANT_TOOLS)

    # Import skill manifests to register them in SkillManifest registry
    from core.skills.whatsapp_messaging import whatsapp_messaging_manifest  # noqa: F401
    from core.skills.home_assistant import home_assistant_manifest  # noqa: F401
    from core.skills.music import music_manifest  # noqa: F401

    # ── Cadastros generativos (docs/datasets-crud-plan.md) ────────
    # Tabelas criadas em RUNTIME no schema neo_data, seis tools genéricas
    # parametrizadas por slug e um instalador que roda uma vez por skill.
    # Flag OFF = nada disto existe para o cliente (rollback = desligar).
    _dataset_registry = None
    _skill_installer = None
    if settings.neo_datasets_enabled:
        from core.datasets import DatasetRegistry
        from core.skills.installer import SkillInstaller
        from modules.datasets import ALL_DATASET_TOOLS, DatasetsExecutor

        _dataset_registry = DatasetRegistry(db=_db)
        # Registradas no registry global para DESPACHAR; ficam fora do read set
        # do cognitivo — quem as destrava é o skill_read (tool gating).
        _tool_registry.register_many(ALL_DATASET_TOOLS)
        _tool_executor.register_module_executor(
            "datasets", DatasetsExecutor(db=_db, registry=_dataset_registry)
        )
        app.state.dataset_registry = _dataset_registry
        print(f"✅ Datasets wired ({len(ALL_DATASET_TOOLS)} tools data_*, schema {settings.datasets_schema})")

    # ── Agregador de tools (docs/datasets-crud-plan.md §2) ────────
    # Espelha TUDO que foi registrado até aqui e dá endereço único a cada tool,
    # venha ela de modules/*, do gerador de cadastros ou de uma skill instalada.
    # É o que `SkillLibrary.tools_for` consulta para o gating.
    from core.tools.aggregator import get_aggregator

    _aggregator = get_aggregator()
    _mirrored = _aggregator.mirror_registry(_tool_registry)
    if _dataset_registry is not None:
        from modules.datasets import ALL_DATASET_TOOLS as _DS_TOOLS

        _aggregator.bind_many(
            _DS_TOOLS, origin="dataset", source="core/datasets", tags=["cadastro", "crud"],
            replace=True,
        )
    if settings.neo_tool_index_enabled:
        from modules.tool_index import TOOL_INDEX_TOOLS, ToolIndexExecutor

        _tool_registry.register_many(TOOL_INDEX_TOOLS)
        _tool_index_executor = ToolIndexExecutor(aggregator=_aggregator)
        # O dispatcher é o executor GLOBAL aqui; no caminho cognitivo o
        # CognitiveReadExecutor injeta a si mesmo, para que tool_run alcance os
        # executores user-scoped (senão fin_*/data_* voltariam vazias).
        _tool_index_executor.set_dispatcher(_tool_executor.execute_tool_call)
        _tool_executor.register_module_executor("tool_index", _tool_index_executor)
        _aggregator.bind_many(
            TOOL_INDEX_TOOLS, origin="core", source="modules/tool_index", tags=["meta"],
            replace=True,
        )
    app.state.tool_aggregator = _aggregator
    print(f"✅ Tool aggregator ready ({_mirrored} espelhadas · {_aggregator.stats()})")

    # ── Skills Library — skills declarativas SKILL.md ─────────────
    # Catálogo de 1 linha/skill no prompt cognitivo + corpo sob demanda via
    # skill_read (progressive disclosure). Ver docs/skills-library-plan.md.
    _skill_library = None
    _email_watch_editor = None
    if settings.skills_library_enabled:
        from core.email_watch.edit import TOOLS as email_watch_tools, RuleEditor
        from core.skills.library import SkillLibrary
        from modules.skills_library import SKILLS_LIBRARY_TOOLS, SkillsLibraryExecutor

        _skill_library = SkillLibrary(
            root=settings.skills_library_path,
            settings=settings,
            tool_registry=_tool_registry,
        )
        _tool_registry.register_many(SKILLS_LIBRARY_TOOLS)
        _tool_executor.register_module_executor(
            "skills_library", SkillsLibraryExecutor(_skill_library, _dataset_registry)
        )
        _email_watch_editor = RuleEditor(
            _skill_library, lambda: getattr(app.state, "credential_store", None), _db,
        )
        _tool_registry.register_many(email_watch_tools)
        _tool_executor.register_module_executor("email_watch", _email_watch_editor)

        # Tools "gated" por skill (tool_backed): registradas no executor/registry
        # globais para despachar, mas FORA do read set default — o cognitivo só
        # as vê depois de skill_read (tool gating no _run_cognitive_tool_loop).
        from modules.sqlro import SQLRO_TOOLS, SqlRoExecutor

        _tool_registry.register_many(SQLRO_TOOLS)
        _tool_executor.register_module_executor("sqlro", SqlRoExecutor(settings))

        # Finanças pessoais (skill 'financas'): tools fin_* gated e user-scoped.
        # O executor global fica SEM usuário (recusa educadamente); o cognitivo
        # cria um executor fresco por request no CognitiveReadExecutor.
        from modules.finance import FINANCE_TOOLS, FinanceExecutor

        _tool_registry.register_many(FINANCE_TOOLS)
        _tool_executor.register_module_executor("finance", FinanceExecutor(db=_db))

        # Contato e fila de atenção (presence-attention F2): gated pela skill
        # `contato`, user-scoped como as fin_* (o global, sem usuário, recusa).
        from modules.attention import ALL_ATTENTION_TOOLS, AttentionToolExecutor

        _tool_registry.register_many(ALL_ATTENTION_TOOLS)
        _tool_executor.register_module_executor("attention", AttentionToolExecutor(db=_db))

        # load() só DEPOIS de registrar as tools gated: ele valida `tools:` do
        # frontmatter contra o registry e avisaria "tools não registradas" para
        # toda skill tool_backed (falso alarme que já custou um diagnóstico).
        _skill_library.load()
        app.state.skill_library = _skill_library
        # As tools gated (sql_*, fin_*) foram registradas ACIMA do load — o
        # agregador precisa de uma segunda passada para indexá-las.
        _aggregator.mirror_registry(_tool_registry)
        if _dataset_registry is not None:
            try:
                _known = await _dataset_registry.all()
                _skill_library.set_known_datasets([d.slug for d in _known])
                _skill_installer = SkillInstaller(
                    db=_db,
                    library=_skill_library,
                    dataset_registry=_dataset_registry,
                    aggregator=_aggregator,
                    settings=settings,
                )
                app.state.skill_installer = _skill_installer
                print(f"✅ Skill installer ready ({len(_known)} cadastro(s) conhecido(s))")
            except Exception as _exc:  # noqa: BLE001 — cadastro fora do ar não derruba o boot
                print(f"⚠️  Datasets indisponíveis no boot ({_exc}) — gate de datasets fica aberto")
        print(
            f"✅ Skills library ready ({len(_skill_library.all())} skill(s) "
            f"from {settings.skills_library_path})"
        )

    # ── New AI pipeline ───────────────────────────────────────────
    embedding_service = EmbeddingService()
    # Pre-warm embedding model so the first user request doesn't pay the cold-start cost (~8s)
    try:
        import asyncio as _asyncio
        import time as _time
        _t0_warmup = _time.monotonic()
        await embedding_service.embed("warmup")
        print(f"✅ Embedding model warm ({((_time.monotonic() - _t0_warmup) * 1000):.0f}ms)")
    except Exception as _e:
        print(f"⚠️  Embedding warm-up failed (will load on first request): {_e}")
    hybrid_search = HybridMemorySearch(db=_db, embedding_service=embedding_service, settings=settings)
    persistent_session = PersistentSessionManager(
        db=_db,
        embedding_service=embedding_service,
        hybrid_search=hybrid_search,
        token_counter=token_counter,
    )
    intent_router = IntentRouter(
        llm_router=_llm_router, tool_registry=_tool_registry, db=_db,
        skill_library=_skill_library,
    )
    preference_extractor = PreferenceExtractor(llm_router=_llm_router, db=_db)

    # ── Personal Knowledge Store ─────────────────────────────────
    _pks = PKSService(db=_db, llm_router=_llm_router)
    # Publicado no app.state para quem foi construído ANTES dele (o runner
    # do navegador local, que resolve `«pks:campo»` com liberação aprovada).
    app.state.pks_service = _pks
    context.set_pks_service(_pks)
    knowledge_graph.set_pks_service(_pks)
    affect.set_pks_service(_pks)
    if settings.neo_affect_enabled:
        # Eager: WhatsApp inbound may be the first turn after a restart, and its
        # pipeline reaches affect only through the shared updater.
        from core.agent.affect_updater import AffectUpdater, set_shared_updater
        set_shared_updater(AffectUpdater(_llm_router, settings, pks=_pks, db=_db))

    # search_pks executor needs the PKS service, so it's registered here (after
    # creation). Per-request user scoping happens via set_context in AIService.
    pks_search_executor = PKSSearchExecutor(pks_service=_pks)
    _tool_executor.register_module_executor("pks_search", pks_search_executor)

    # Mercado Livre (docs/product-search-plan.md §2). É a ÚNICA porta pro ML: o
    # site responde 403 a web_fetch e o browser real toma reCAPTCHA. Registrado
    # só com credencial — sem ela as tools sumiriam do catálogo em vez de falhar
    # no meio do turno.
    if settings.ml_app_id and settings.ml_client_secret:
        from modules.meli import MELI_TOOLS, MeliClient, MeliExecutor

        _tool_registry.register_many(MELI_TOOLS)
        _tool_executor.register_module_executor(
            "meli",
            MeliExecutor(
                MeliClient(
                    app_id=settings.ml_app_id,
                    client_secret=settings.ml_client_secret,
                )
            ),
        )
        print("✅ Mercado Livre wired (catálogo: fotos/atributos/variações; sem preço)")
    else:
        print("⏭️  Mercado Livre OFF (ML_APP_ID/ML_CLIENT_SECRET ausentes no .env da raiz)")

    # get_user_location resolves the user's city (PKS → device GPS → ask) and also
    # persists it (save_city). Needs the PKS service; per-request user + GPS scoping
    # happens via set_context in AIService._handle_server_tool.
    from modules.location import LOCATION_TOOLS, LocationExecutor
    _tool_registry.register_many(LOCATION_TOOLS)
    location_executor = LocationExecutor(pks_service=_pks)
    _tool_executor.register_module_executor("location", location_executor)
    print("✅ PKS ready")
    system_pks = await _pks.ensure_system_pks()
    print(
        "✅ Neo system PKS bootstrap ready "
        f"(workspace={system_pks['workspace_id']}, agent={system_pks['agent_id']})"
    )

    # ── Memória de trabalho — o caderno da tarefa (docs/working-memory-plan.md)
    # Não registra executor global: as tools wm_* são user-scoped e saem do
    # CognitiveReadExecutor (mesmo caminho de pks_remember/conversation_recall).
    # O store aqui serve ao ÍNDICE que o seletor injeta no prompt, e ao GC.
    _working_memory = None
    _wm_gc_task = None
    if settings.working_memory_enabled:
        from core.working_memory import WorkingMemoryStore
        from core.working_memory.gc import gc_loop as wm_gc_loop

        _working_memory = WorkingMemoryStore(
            db=_db,
            max_note_bytes=settings.working_memory_note_max_bytes,
            ttl_days=settings.working_memory_ttl_days,
            max_index_notes=settings.working_memory_max_notes_in_index,
            index_auto_quota=settings.working_memory_index_auto_quota,
            read_tail_entries=settings.working_memory_read_tail_entries,
        )
        app.state.working_memory = _working_memory
        _wm_gc_task = asyncio.create_task(
            wm_gc_loop(_working_memory, settings.working_memory_gc_interval_s)
        )
        app.state.working_memory_gc_task = _wm_gc_task
        print("✅ Memória de trabalho ativa (tools wm_*, índice no prompt)")

    # ── Context Selector ─────────────────────────────────────────
    context_selector = PromptContextSelector(
        token_counter=token_counter,
        settings=settings,
        pks=_pks,
        preference_extractor=preference_extractor,
        working_memory=_working_memory,
        llm_compactacao=_llm_router,
    )
    print("✅ PromptContextSelector ready")
    context.set_context_selector(context_selector)

    # ── Barramento de eventos (docs/playlists-skill-plan.md §7) ───
    # Inscrições concretas (aparelho + aba + faixa) que deixam o Neo despachar a
    # próxima faixa de uma fila sozinho. Sem inscrição não há evento: um pedido
    # avulso de música continua custando exatamente o que custava.
    _event_registry = None
    _event_router = None
    if settings.neo_events_enabled:
        try:
            from core.events import EventRouter, SubscriptionRegistry
            from modules.events import EVENT_TOOLS, EventsExecutor

            _event_registry = SubscriptionRegistry(db=_db)

            def _dataset_service_factory():
                """DatasetService fresco por disparo (o registry é o singleton)."""
                if _dataset_registry is None:
                    return None
                from core.datasets.service import DatasetService

                return DatasetService(db=_db, registry=_dataset_registry)

            _event_router = EventRouter(
                db=_db,
                registry=_event_registry,
                skill_library=_skill_library,
                dataset_registry=_dataset_registry,
                dataset_service_factory=_dataset_service_factory,
                broker=_notification_broker,
            )
            # Registradas para DESPACHAR; ficam fora do read set do cognitivo —
            # quem as destrava é o skill_read da skill que declara `eventos:`.
            _tool_registry.register_many(EVENT_TOOLS)
            _tool_executor.register_module_executor(
                "events",
                EventsExecutor(db=_db, registry=_event_registry, router=_event_router),
            )
            _aggregator.mirror_registry(_tool_registry)
            _aggregator.bind_many(
                EVENT_TOOLS, origin="core", source="modules/events",
                tags=["evento", "inscricao"], replace=True,
            )
            app.state.event_registry = _event_registry
            app.state.event_router = _event_router
            print(f"✅ Eventos wired ({len(EVENT_TOOLS)} tools event_*)")
        except Exception as _exc:  # noqa: BLE001 — barramento fora não derruba o boot
            print(f"⚠️  Barramento de eventos indisponível ({_exc})")
            _event_registry = None
            _event_router = None
    events.set_dependencies(_event_registry, _event_router, db=_db)

    # ── Agenda (docs/scheduler-plan.md) ────────────────────────────
    # O serviço nasce antes do AIService porque é ele quem entra no toolset do
    # cognitivo; o tick e o runner vêm depois, quando o AIService já existe (o
    # turno agendado precisa dele).
    _schedule_service = None
    _scheduler_tick = None
    if settings.neo_scheduler_enabled:
        from core.scheduler import ScheduleService

        _schedule_service = ScheduleService(db=_db, job_manager=_job_manager)
        print("✅ Agenda: ScheduleService criado")

    _ai_service = AIService(
        llm_router=_llm_router,
        intent_router=intent_router,
        session_manager=persistent_session,
        tool_registry=_tool_registry,
        tool_executor=_tool_executor,
        agent_executor=_agent_executor,
        db=_db,
        preference_extractor=preference_extractor,
        pks=_pks,
        context_selector=context_selector,
        job_manager=_job_manager,
        skill_library=_skill_library,
        dataset_registry=_dataset_registry,
        # Barramento de eventos: é por ele que o turno ganha as tools event_*
        # com o alvo concreto do que acabou de tocar.
        event_router=_event_router,
        file_store=_file_store,
        # Identidade: com uma caixa cadastrada, o Neo sabe o próprio email sem
        # precisar chamar tool para descobrir (ver _neo_identity_block).
        credential_store=_cred_store,
        # Agenda: None com a flag off — as tools schedule_* nem entram no toolset.
        schedule_service=_schedule_service,
    )
    # Busca por item (docs/busca-por-item-plan.md): antes do `_job_manager.start()`,
    # porque o boot já pode reatar um lote que o reinício interrompeu.
    if _job_manager is not None and _file_store is not None:
        from core.lote.servico import ServicoDeLote

        _ai_service.lote_service = ServicoDeLote(
            db=_db, jobs=_job_manager, store=_file_store, web=_web_search_executor,
            contato=getattr(settings, "neo_wikimedia_contact", "") or "",
        )
        _job_manager.set_lote_runner(_ai_service.lote_service.rodar)
        print("✅ Busca por item wired")
    # Panel /context/prompt-preview reproduces the real turn's prompt assembly
    # (classify → recover_context → register → build_prompt) read-only.
    context.set_ai_service(_ai_service)

    # ── Skills + Notifications ─────────────────────────────────────
    _notification_broker = NotificationBroker()
    _skill_executor = SkillExecutor(
        agent_executor=_agent_executor,
        db=_db,
        notification_broker=_notification_broker,
    )

    # ── Background jobs: wire the proactive dispatcher + start the loop ──
    # Done here (not in the workbench block) because the dispatcher needs the
    # notification broker. Starting AFTER set_dispatcher lets boot-reconcile
    # notifications reach the user. See docs/workbench-background-jobs-plan.md.
    if _job_manager is not None:
        from core.jobs import ProactiveDispatcher
        from core.email_watch.actions import WatchActions

        _email_watch_actions = WatchActions(_db, _ai_service)
        _job_manager.set_email_watch_runner(_email_watch_actions.run)
        _job_manager.set_dispatcher(
            ProactiveDispatcher(
                db=_db,
                broker=_notification_broker,
                llm_router=_llm_router,
                default_model=settings.default_model,
                file_store=_file_store,
                # O resultado de um job só existe aqui: ele não passa por turno
                # cognitivo nenhum, então é o dispatcher que anota no caderno.
                # `None` com a flag desligada (o store nem é construído).
                working_memory=_working_memory,
            )
        )
        await _job_manager.start()
        print("✅ JobManager started (dispatcher wired)")

    # ── Sessão filha: o runner da etapa (docs/bots-sessao-filha-plan.md) ──
    # Depende do AIService (o turno da filha), como o da agenda. Com
    # [delegation] mode = "off" nenhum job bot_step nasce, e isto só fica de pé.
    if _job_manager is not None and _ai_service is not None:
        try:
            from core.bots.self.runner import build_bot_step_runner

            _job_manager.set_bot_step_runner(build_bot_step_runner(db=_db, ai_service=_ai_service))
        except Exception as exc:  # noqa: BLE001 — sem a sessão filha, o resto segue
            print(f"⚠️ Sessão filha sem runner: {exc}")

    # ── Agenda: runner dos disparos + o relógio ────────────────────
    # O runner precisa do AIService (turno agendado) e o JobManager precisa do
    # runner — por isso a injeção é aqui, e não na construção.
    if _schedule_service is not None:
        from core.scheduler import SchedulerTick, build_scheduled_runner

        if _job_manager is not None:
            _job_manager.set_scheduled_runner(
                build_scheduled_runner(db=_db, service=_schedule_service, ai_service=_ai_service)
            )
            _schedule_service.job_manager = _job_manager
        else:
            print("⚠️ Agenda ligada sem JobManager: os disparos ficam na fila sem rodar")
        _scheduler_tick = SchedulerTick(
            db=_db,
            service=_schedule_service,
            ai_service=_ai_service,
            tick_interval=settings.scheduler_tick_interval,
            enabled=True,
        )
        await _scheduler_tick.start()
        schedules.set_dependencies(
            _schedule_service, _scheduler_tick, db=_db, registry=_tool_registry
        )
        app.state.scheduler_tick = _scheduler_tick
        print("✅ Agenda pronta (SchedulerTick rodando)")

    # Wire skill executor into webhook route
    from api.routes.whatsapp import set_dependencies as set_whatsapp_deps
    set_whatsapp_deps(_db, _skill_executor)

    # Wire missions route
    missions.set_db(_db)
    missions.set_pipeline_factory(lambda: WhatsAppMessagingPipeline(
        agent_executor=_agent_executor,
        db=_db,
        broker=_notification_broker,
    ))

    # Wire devices route
    devices.set_db(_db)
    # Sinais de presença do Mac (docs/presence-attention-plan.md, F0): a rota
    # resolve o aparelho pelo token, pela mesma função das rotas de device.
    presence.set_db(_db)
    attention.set_db(_db)
    # Canais e blocos (docs/canais-plan.md §8, C1): leitura para a vista do desktop.
    channels.set_db(_db)
    crew.set_db(_db)
    # Fila de atenção (presence-attention F2): a entrega na volta usa o mesmo
    # broker dos jobs; o laço olha fim de silêncio/janela e expiração. Com
    # NEO_ATTENTION_MODE=off o laço dorme sem tocar no banco.
    from core.attention.release import attention_loop, set_context as _attention_ctx

    _attention_ctx(_db, _notification_broker, _llm_router)
    _attention_task = asyncio.create_task(attention_loop(_db), name="attention-loop")
    # Rotina observada (presence-attention §20.7, V4): rollup das saídas uma vez
    # por dia lógico (a 1ª passada é o backfill dos 14 dias do log). Em sombra.
    from core.presence.observed_store import rollup_loop as _observed_loop

    _observed_task = asyncio.create_task(_observed_loop(_db), name="observed-rollup")

    # Login de usuário (docs/api-auth-plan.md §5). O portão de autenticação em si
    # não precisa de wiring: ele resolve o token de aparelho pela mesma função das
    # rotas de device, e o JWT pelo segredo das settings.
    auth.set_db(_db)
    assert_secret_configured()
    print(f"✅ Auth das rotas: NEO_API_AUTH_MODE={auth_mode()}")

    # Solicitação de Liberação (docs/release-request-plan.md §11): o serviço é
    # dono do ciclo de vida; o card (notificação + WS) entra injetado, então o
    # core/release não conhece transporte. A tool `solicitar_dado` NÃO é
    # registrada no registry global de propósito — ela é inline no cognitivo
    # (que tem o usuário do turno). Registrar sem executor por-request é a
    # armadilha do "registrar ≠ ligar" (neo-job-tools-dead-on-server-tool-path).
    from core.release import ReleaseError, ReleaseService
    from core.release.notify import (
        build_decision_announcer,
        build_release_notifier,
        build_text_announcer,
    )
    from core.jobs.release_resume import build_job_resumer
    from core.release.resume import build_resumer

    _release_service = ReleaseService(_db, notifier=build_release_notifier(_db))
    # O portão consulta liberação aprovada ANTES de barrar (F4). Injetado
    # aqui para core/authority não importar core/release no topo — aquele
    # pacote é carregado sempre, este puxa db.models.
    from core.authority import set_release_service

    set_release_service(_release_service)

    _announce_text = build_text_announcer(_db)
    _announce_decision = build_decision_announcer(_db)
    _resume_release = build_resumer(
        get_ai_service=lambda: getattr(app.state, "ai_service", None),
        announce=_announce_text,
        resume_job=build_job_resumer(db=_db, job_manager=_job_manager, announce=_announce_text),
    )

    async def _announce_or_edit(row):
        from core.email_watch.edit import EDIT_RELEASE
        from core.email_watch.owner import owner_id as watch_owner_id
        from core.email_watch.send_card import SEND_RELEASE, send_approved

        if row.tool == SEND_RELEASE:
            try:
                if row.user_id != await watch_owner_id(_db):
                    result = "O dono da configuração do vigia mudou. O rascunho não foi enviado."
                else:
                    result = await send_approved(
                        row, _release_service, getattr(app.state, "credential_store", None)
                    )
            except Exception:
                result = "Não foi possível enviar o rascunho aprovado do vigia."
            return await _announce_text(row, result)
        if row.tool != EDIT_RELEASE:
            return await _announce_decision(row)
        if _email_watch_editor is None:
            return await _announce_text(row, "A biblioteca de skills está indisponível.")
        try:
            if await _email_watch_editor.apply_approved(row, _release_service):
                await _announce_text(row, f"Regra atualizada em {row.destino}.")
            else:
                await _announce_text(row, f"Alteração da regra recusada em {row.destino}.")
        except (OSError, ValueError, ReleaseError) as exc:
            await _announce_text(row, f"A regra não foi gravada. {exc}")

    async def _resume_public_release(row):
        from core.email_watch.edit import EDIT_RELEASE
        from core.email_watch.send_card import SEND_RELEASE

        if row.tool in {EDIT_RELEASE, SEND_RELEASE}:
            return False
        return await _resume_release(row)

    release.set_service(_release_service, announcer=_announce_or_edit, resumer=_resume_public_release)
    # Card de liberação que VENCE sem resposta: a tarefa que esperava por ele é
    # encerrada com aviso, em vez de ficar "esperando você" para sempre.
    from core.email_watch.decide import EmailWatchDecider
    from core.email_watch.loop import EmailWatchLoop
    from core.email_watch.notifications import warn as warn_email_watch
    from shared.ajustes import ajustes as _ajustes_neo

    _email_watch_decider = EmailWatchDecider(_db, _llm_router)
    app.state.email_watch_decider = _email_watch_decider
    _email_watch_loop = None
    if _job_manager is not None:
        from core.jobs.release_resume import build_varredura_de_vencidas

        _job_manager.add_periodic(
            build_varredura_de_vencidas(db=_db, announce=build_text_announcer(_db)),
            every_s=60,
        )

        # Vigia da caixa de suporte (G1 do docs/demo-suporte-ponta-a-ponta.md): em
        # código, sem LLM. Montado SEMPRE e dono do próprio liga/desliga
        # (`[suporte] habilitado` no neo.toml, lido a cada varredura).
        from core.suporte import build_vigia

        _job_manager.add_periodic(
            build_vigia(
                db=_db,
                get_store=lambda: getattr(app.state, "credential_store", None),
                ajustes=_ajustes_neo,
            ),
            every_s=_ajustes_neo().suporte.intervalo_s,
        )

        if _skill_library is not None:
            _email_watch_loop = EmailWatchLoop(
                db=_db,
                library=_skill_library,
                get_store=lambda: getattr(app.state, "credential_store", None),
                decider=_email_watch_decider,
                config=lambda: _ajustes_neo().email_watch,
                warn=lambda mailbox, message: warn_email_watch(_db, mailbox, message),
                actions=_email_watch_actions,
            )
            _job_manager.add_periodic(_email_watch_loop.tick, every_s=1)

        # Vigia do merge (G10): olha o PR de cada chamado aberto; visto o merge, avisa a
        # equipe por e-mail (código) e o chat. Só age com `github_credencial` no neo.toml.
        from core.suporte.fechar import build_enviar_equipe as _enviar_equipe
        from core.suporte.merge import build_avisar_no_chat, build_vigia_de_merge

        _get_store_suporte = lambda: getattr(app.state, "credential_store", None)  # noqa: E731
        _job_manager.add_periodic(
            build_vigia_de_merge(
                db=_db,
                get_store=_get_store_suporte,
                ajustes=_ajustes_neo,
                enviar_equipe=_enviar_equipe(get_store=_get_store_suporte, ajustes=_ajustes_neo),
                avisar=build_avisar_no_chat(_db),
            ),
            every_s=_ajustes_neo().suporte.merge_intervalo_s,
        )

    # Wire research route (neo-panel → aba Pesquisas)
    research.set_db(_db)
    research.set_job_manager(_job_manager)

    # Rotas internas da pesquisa web (retriever + proxy de LLM do neo-research,
    # docs/pesquisa-web-implementacao-plan.md §2.2–§2.3).
    pesquisa_interna.configurar(db=_db, llm_router=_llm_router, web_search=_web_search_executor)

    # Wire intent classifier config route (neo-panel → Config page)
    intent_config.set_dependencies(_db, _llm_router)

    # Wire subsystem model config route (neo-panel → Modelos: memory planner +
    # Deep Research volume/writer)
    model_config.set_dependencies(_db, _llm_router)

    # Wire LLM catalog CRUD (neo-panel → Providers: providers, chaves, modelos)
    llm_catalog.set_dependencies(_db, _llm_router)

    # Wire voice (TTS) config route (neo-panel → Settings page)
    voice_config.set_dependencies(_db)
    file_edit_config.set_dependencies(_db)
    # Chave do Claude Code integrado (neo-panel): o que o painel gravou vence o .env.
    from core.claude_code import chave as _chave_claude

    await _chave_claude.carregar(_db)
    claude_code_config.set_dependencies(
        _db, runner_montado=getattr(app.state, "job_manager", None) is not None
        and getattr(app.state.job_manager, "_claude_runner", None) is not None,
    )
    print(f"✅ Claude Code integrado: {'ligado' if _chave_claude.ligado() else 'desligado'} ({_chave_claude.origem()})")

    # Transcrição (neo-panel → Transcrição): chave do Groq, modelo e "só a cota gratuita".
    from core.transcricao import config as _transcricao_cfg

    await _transcricao_cfg.carregar(_db)
    transcricao_config.set_dependencies(
        _db, tool_montada=_tool_registry.exists("neo_transcrever")
    )
    print(
        f"✅ Transcrição: chave {_transcricao_cfg.origem_da_chave()}, modelo {_transcricao_cfg.modelo()}, "
        f"só cota gratuita={'sim' if _transcricao_cfg.so_gratuita() else 'não'}"
    )

    # Wire Spotify OAuth route (neo-panel → Music page)
    spotify.set_dependencies(_db)

    # Wire skills route (neo-panel → Skills page). _skill_library é None quando
    # a flag está off — a rota responde 503 em vez de sumir.
    skills.set_dependencies(_skill_library, _tool_registry)
    # Cadastros + instalador (docs/datasets-crud-plan.md). Com a flag off os dois
    # ficam None e as rotas respondem 503 — a feature não existe para o cliente.
    datasets.set_dependencies(_dataset_registry, db=_db, installer=_skill_installer)

    # ── Legacy DesktopService (REST routes) ───────────────────────
    _desktop_service = DesktopService(
        agent_executor=_agent_executor,
        session_manager=_session_manager,
        tool_registry=_tool_registry,
    )
    desktop.set_desktop_service(_desktop_service)
    desktop.set_ai_service(_ai_service)
    # Quem foi construído antes do AIService o alcança por aqui (a retomada
    # da liberação, que dispara um turno depois do seu clique).
    app.state.ai_service = _ai_service
    desktop.set_db(_db)

    providers = _llm_router.list_available_providers()
    print(f"✅ Available LLM providers: {', '.join(providers)}")
    print(f"✅ Registered tools: {_tool_registry.count()}")
    print(f"   ├─ Desktop (client-side): {len(DESKTOP_TOOLS)}")
    print(f"   └─ Weather (server-side): {len(WEATHER_TOOLS)}")
    print(f"   └─ WhatsApp Messaging (server-side): {len(WHATSAPP_MESSAGING_TOOLS)}")
    print(f"   └─ Home Assistant (server-side): {len(HOME_ASSISTANT_TOOLS)}")
    print(f"🌐 API ready on port {settings.api_port}")

    # ── Start gRPC server ─────────────────────────────────────────
    try:
        import sys, os
        sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
        from grpc_server import serve as serve_grpc

        grpc_server = await serve_grpc(
        ai_service=_ai_service,
        port=settings.grpc_port,
        notification_broker=_notification_broker,
        skill_executor=_skill_executor,
    )
        app.state.grpc_server = grpc_server
        print(f"✅ gRPC server started on port {settings.grpc_port}")
    except Exception as e:
        import traceback
        print("⚠️ Failed to start gRPC server:")
        traceback.print_exc()

    _indice_tasks = []
    if settings.openrouter_api_key:
        from core.memory.indice import IndiceDeContextoService, gravar_em_sombra

        _ai_service.indice_sombra = IndiceDeContextoService(
            _db, settings.openrouter_api_key, settings.openrouter_base_url,
            caminho_blob=_file_store.blob_path if _file_store is not None else None,
        )

        _indice_tasks.append(asyncio.create_task(
            gravar_em_sombra(_ai_service.indice_sombra),
            name="indice-contexto-sombra",
        ))
        if _file_store is not None:
            _indice_tasks.append(asyncio.create_task(
                gravar_em_sombra(_ai_service.indice_sombra, arquivos=True),
                name="indice-conteudo-arquivos",
            ))

    from core.crew.execution import loop as crew_loop
    from core.crew.outcomes import loop as crew_outcomes_loop
    from core.crew.panel import loop as crew_panel_loop
    from core.crew.planning import loop as crew_planning_loop

    crew_tasks = (
        asyncio.create_task(crew_loop(
            _db, file_store=_file_store, datasets_enabled=_dataset_registry is not None,
        ), name="crew-reconcile"),
        asyncio.create_task(crew_panel_loop(
            _db, _llm_router, file_store=_file_store, datasets_enabled=_dataset_registry is not None,
        ), name="crew-panel"),
        asyncio.create_task(crew_outcomes_loop(_db), name="crew-outcomes"),
        asyncio.create_task(crew_planning_loop(_db), name="crew-planning"),
    )
    print(f"🟢 Neo Core 2 fully initialized")
    try:
        yield
    finally:
        for task in crew_tasks:
            task.cancel()
        await asyncio.gather(*crew_tasks, return_exceptions=True)

    # ── Shutdown ──────────────────────────────────────────────────
    print("🛑 Shutting down Neo Core 2...")

    if _scheduler_tick is not None:
        try:
            await _scheduler_tick.stop()
            print("✅ SchedulerTick stopped")
        except Exception as e:
            print(f"⚠️ SchedulerTick stop error: {e}")

    if _job_manager is not None:
        try:
            await _job_manager.stop()
            print("✅ JobManager stopped")
        except Exception as e:
            print(f"⚠️ JobManager stop error: {e}")

    if _email_watch_loop is not None:
        await _email_watch_loop.stop()

    if _attention_task is not None:
        _attention_task.cancel()
        try:
            await _attention_task
        except (asyncio.CancelledError, Exception):
            pass

    if _observed_task is not None:
        _observed_task.cancel()
        try:
            await _observed_task
        except (asyncio.CancelledError, Exception):
            pass

    if _faxina_task is not None:
        _faxina_task.cancel()
        try:
            await _faxina_task
        except (asyncio.CancelledError, Exception):
            pass
        print("✅ Faxina do workspace stopped")

    _saidas_gc_task.cancel()
    await asyncio.gather(_saidas_gc_task, return_exceptions=True)

    if _files_gc_task is not None:
        _files_gc_task.cancel()
        try:
            await _files_gc_task
        except (asyncio.CancelledError, Exception):
            pass
        print("✅ File Store GC stopped")

    if _birra_sweeper_task is not None:
        _birra_sweeper_task.cancel()
        try:
            await _birra_sweeper_task
        except (asyncio.CancelledError, Exception):
            pass
        print("✅ Modo Birra sweeper stopped")

    if _wm_gc_task is not None:
        _wm_gc_task.cancel()
        try:
            await _wm_gc_task
        except (asyncio.CancelledError, Exception):
            pass
        print("✅ Working memory GC stopped")

    for task in _indice_tasks:
        task.cancel()
    await asyncio.gather(*_indice_tasks, return_exceptions=True)

    grpc_server = getattr(app.state, "grpc_server", None)
    if grpc_server is not None:
        await grpc_server.stop(0)
        print("✅ gRPC server stopped")

    if _ai_service is not None:
        await _ai_service.encerrar_indice_sombra()

    if _db:
        await _db.dispose()
        print("✅ Database pool closed")

    obs_instance = globals().get("obs")
    if obs_instance:
        await obs_instance.disconnect()

    if _session_manager:
        _session_manager.clear_all()


# Create FastAPI app
app = FastAPI(
    title="Neo Core 2 API",
    version="2.1.0",
    description="Neo Core — AI-powered orchestrator with IntentRouter, streaming LLM, persistent sessions",
    lifespan=lifespan,
)

# CORS middleware
# CORS: `allow_headers=["*"]` já cobriria, mas os nomes ficam explícitos porque
# um preflight que não liste `X-Device-Token` barra o pedido ANTES de chegar na
# rota — e o erro aparece como "falha de rede" no cliente (gotcha §7.6 do plano).
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*", "Authorization", "X-Panel-Token", "X-Device-Token", "Content-Type"],
)

# Register routers
app.include_router(health.router)
app.include_router(auth.router)  # login: fora do portão, por definição
# docs/api-auth-plan.md: `require_owner` no ROUTER, não rota por rota — assim
# rota nova nasce protegida em vez de nascer aberta e esperar alguém lembrar.
# Dependência de router SEMPRE roda, então nenhuma rota daqui pede menos.
app.include_router(desktop.router, prefix="/api/v1", dependencies=[Depends(require_owner)])
app.include_router(debug.router, prefix="/api/v1", dependencies=[Depends(require_panel_jwt)])
app.include_router(session_logs.router, prefix="/api/v1", dependencies=[Depends(require_panel_jwt)])
app.include_router(context.router, prefix="/api/v1", dependencies=[Depends(require_owner)])
app.include_router(knowledge_graph.router, prefix="/api/v1", dependencies=[Depends(require_panel_jwt)])
app.include_router(affect.router, prefix="/api/v1", dependencies=[Depends(require_panel_jwt)])
# Gasta LLM da carteira dele: pede dono, não só credencial.
app.include_router(quick_help.router, prefix="/api/v1", dependencies=[Depends(require_owner)])
app.include_router(whatsapp.router)
# Missions NÃO é só tela de administração: o desktop aprova/edita card de
# missão e dá ack em notificação por estas rotas — e fazia isso com `fetch` sem
# header nenhum, ou seja, tomando 401 em silêncio desde que o panel JWT entrou
# aqui. `require_principal` aceita as duas credenciais (painel e aparelho).
app.include_router(missions.router, dependencies=[Depends(require_principal)])
app.include_router(research.router, dependencies=[Depends(require_panel_jwt)])
# Quem chama é o contêiner neo-research, não o usuário: a autenticação é o
# segredo + job da própria rota (Bearer <NEO_RESEARCH_TOKEN>.<job_id>).
app.include_router(pesquisa_interna.router)
# File Store: guardas POR ROTA, não no router — o upload pede dono, o download
# também aceita URL assinada (âncora `<a download>` não manda header nenhum) e a
# gestão do catálogo segue no panel JWT. Ver docs/file-store-plan.md §8,
# docs/api-auth-plan.md §7.3 e o cabeçalho de api/routes/files.py.
app.include_router(files.router)
# Faixas do resumo de notícias para o player do desktop (docs/noticias-plan.md §15.6):
# mesma auth de dono do download de arquivos.
app.include_router(noticias.router)
# Presença do Mac (docs/presence-attention-plan.md §3.2): sem a dependência do
# router de propósito — a rota EXIGE token de aparelho em qualquer modo de auth
# (é nova, não tem fase permissiva), e o user_id/device_id saem só dele.
app.include_router(presence.router)
# Política de contato e fila de atenção (presence-attention F2), guarda de dono por rota.
app.include_router(attention.router)
# Canais e blocos (docs/canais-plan.md §8), guarda de dono por rota.
app.include_router(channels.router)
app.include_router(crew.router)
# Service Gateway (docs/service-gateway-dsl-plan.md §8): tela de administração
# (conexões, cofre de credenciais, auditoria) — sempre atrás do panel JWT.
app.include_router(connections.router, dependencies=[Depends(require_panel_jwt)])
argus_drive.protect_callback_logs()
app.include_router(argus_drive.router)
app.include_router(argus_drive.integrations)
app.include_router(devices.router, prefix="/api/v1", dependencies=[Depends(require_panel_jwt)])
app.include_router(devices_ws_router, prefix="/api/v1")  # WebSocket — desktop, sem JWT
app.include_router(app_logs.router, prefix="/api/v1", dependencies=[Depends(require_panel_jwt)])
app.include_router(intent_config.router, prefix="/api/v1", dependencies=[Depends(require_panel_jwt)])
app.include_router(model_config.router, prefix="/api/v1", dependencies=[Depends(require_panel_jwt)])
app.include_router(llm_catalog.router, prefix="/api/v1", dependencies=[Depends(require_panel_jwt)])
app.include_router(voice_config.router, prefix="/api/v1", dependencies=[Depends(require_panel_jwt)])
app.include_router(file_edit_config.router, prefix="/api/v1", dependencies=[Depends(require_panel_jwt)])
app.include_router(claude_code_config.router, prefix="/api/v1", dependencies=[Depends(require_panel_jwt)])
app.include_router(transcricao_config.router, prefix="/api/v1", dependencies=[Depends(require_panel_jwt)])
app.include_router(datasets.install_router)
app.include_router(datasets.router)
app.include_router(events.router)
app.include_router(schedules.router)
# Liberações: decisão exige token de APARELHO PAREADO (o painel só lê — o JWT
# dele não diz quem está olhando). Ver o cabeçalho de api/routes/release.py.
app.include_router(release.router)
app.include_router(release.panel_router)
app.include_router(skills.router, prefix="/api/v1", dependencies=[Depends(require_panel_jwt)])
app.include_router(email_watch.router, prefix="/api/v1", dependencies=[Depends(require_panel_jwt)])
# Spotify OAuth: open (the callback is a browser redirect from Spotify, no JWT);
# identity is bound via a signed `state`. See api/routes/spotify.py.
app.include_router(spotify.router, prefix="/api/v1")
