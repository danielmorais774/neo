"""neo-browser-agent — wrapper FastAPI do subagente browser-use.

Fino de propósito: o "background" (fila, retry, aviso proativo) é papel do
JobManager do neo-core; aqui é só sessão persistente + rodar o Agent e devolver
o resultado (docs/browser-agent-plan.md §3.1). Sem porta pública — só a rede
docker `browser-net` alcança este serviço.
"""

from __future__ import annotations

import logging
import os
import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, model_validator
from typing import Literal

import assentar
import conclusao
import formato

import render
import shots
from session_manager import SessionBusyError, SessionManager

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("neo-browser-agent")

#: Default do modelo — só vale quando o neo-core NÃO manda um no corpo da task.
#: O dono da escolha é o role `browser_agent` do painel (modules/model_config no
#: neo-core); aqui é o piso, para o serviço subir sozinho e para o /health ter o
#: que mostrar. Enquanto isto era a ÚNICA fonte, trocar o modelo exigia mexer no
#: compose e recriar o container.
LLM_MODEL = os.environ.get("NEO_BROWSER_LLM", "google/gemini-2.5-flash")
LLM_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
LLM_BASE_URL = os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
CHROMIUM = os.environ.get("NEO_BROWSER_CHROMIUM", "/usr/bin/chromium")
TTL_S = int(os.environ.get("NEO_BROWSER_SESSION_TTL", "900"))
MAX_WARM = int(os.environ.get("NEO_BROWSER_MAX_WARM", "1"))
MAX_QUEUE = int(os.environ.get("NEO_BROWSER_MAX_QUEUE", "2"))
TASK_TIMEOUT_S = int(os.environ.get("NEO_BROWSER_TASK_TIMEOUT", "570"))
MAX_STEPS_CAP = int(os.environ.get("NEO_BROWSER_MAX_STEPS_CAP", "100"))

_SID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")

manager = SessionManager(
    profiles_root="/data/profiles",
    chromium_path=CHROMIUM,
    ttl_s=TTL_S,
    max_warm=MAX_WARM,
    max_queue=MAX_QUEUE,
    task_timeout_s=TASK_TIMEOUT_S,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    manager.start_reaper()
    logger.info(
        "up — llm=%s ttl=%ss max_warm=%s key=%s",
        LLM_MODEL, TTL_S, MAX_WARM, "ok" if LLM_API_KEY else "AUSENTE",
    )
    yield
    await manager.shutdown()


app = FastAPI(title="neo-browser-agent", lifespan=lifespan)


class TaskRequest(BaseModel):
    task: str = Field(min_length=3)
    #: Modelo desta task (ID do OpenRouter). Ausente/vazio = usa o LLM_MODEL.
    model: str | None = None
    context: str | None = None
    sensitive_data: dict | None = None  # F3: {dominio: {placeholder: valor}}
    max_steps: int | None = None
    # Prints da tela (shots.py): "auto" = só quando dá erro (default), "always" =
    # também no fim de uma task bem-sucedida, "never" = nenhum.
    screenshots: str | None = None
    max_screenshots: int | None = None
    # Teto de saída e de RACIOCÍNIO de cada chamada ao modelo. Modelo que é
    # obrigado a raciocinar (GLM 5.3) gastava os 4096 padrão pensando e o JSON
    # da ação saía cortado (sessões 04a88f81 e 56629bdc). Quem decide os
    # números é o neo-core (config/neo.toml, [navegador.servidor]).
    #: Herdar a tarefa anterior desta sessão no prompt (o neo-core decide: só na
    #: mesma conversa). Cookies, login e a aba continuam de qualquer jeito.
    carry_over: bool = True
    max_completion_tokens: int | None = None
    #: O campo `reasoning` do OpenRouter como o painel escolheu
    #: ({"enabled": false} | {"max_tokens": N} | ausente = o modelo decide).
    reasoning: dict | None = None
    #: Teto de reserva: com `enabled: false` num modelo que exige raciocínio, a
    #: chamada é refeita com ele em vez de falhar o passo.
    reasoning_max_tokens: int | None = None

    espera_modo: Literal["off", "medir", "ligado"] = "off"
    assentar_max_s: float = Field(8.0, ge=0.1, le=60)
    assentar_estavel_s: float = Field(1.5, ge=0.1, le=10)
    done_idade_min_s: float = Field(12.0, ge=0, le=60)
    done_recusas_max: int = Field(2, ge=0, le=5)
    reserva_final_s: float = Field(30.0, ge=5, le=120)
    exigir_saida_estruturada: bool = False
    conclusao_modo: Literal["off", "medir", "ligado"] = "off"
    conclusao_recusas_max: int = Field(2, ge=0, le=5)
    read_only: bool = False
    delivery_contract: dict | None = None
    delivery_config: dict | None = None
    operation_id: str = ""

    @model_validator(mode="after")
    def espera_consistente(self):
        if self.assentar_estavel_s > self.assentar_max_s:
            raise ValueError("assentar_estavel_s supera assentar_max_s")
        return self


def _exige_raciocinio(exc: Exception) -> bool:
    texto = str(getattr(exc, "message", "") or exc).lower()
    return "reasoning" in texto and "mandatory" in texto


def _make_llm(
    model: str | None = None,
    *,
    max_completion_tokens: int | None = None,
    reasoning: dict | None = None,
    reasoning_max_tokens: int | None = None,
    exigir_saida_estruturada: bool = False,
    stats: dict | None = None,
    segredos: tuple = (),
):
    # Import tardio: browser-use resolve exports em lazy __getattr__; manter o
    # boot do wrapper rápido e o erro de config legível.
    from browser_use import ChatOpenAI

    if reasoning is None and reasoning_max_tokens:
        reasoning = {"max_tokens": int(reasoning_max_tokens)}
    reserva = {"max_tokens": int(reasoning_max_tokens)} if reasoning_max_tokens else {}
    estado = {"pedido": dict(reasoning) if reasoning else None}

    stats = stats if stats is not None else {}

    class _ComRaciocinioDoPainel(ChatOpenAI):
        """Raciocínio, roteamento e diagnóstico por task, sem estado global."""

        def get_client(self):
            cliente = super().get_client()
            original = cliente.chat.completions.create

            async def _create(*args, **kwargs):
                pedido = estado["pedido"]
                extra = dict(kwargs.get("extra_body") or {})
                extra.setdefault("usage", {"include": True})
                if pedido is not None:
                    extra.setdefault("reasoning", pedido)
                if exigir_saida_estruturada:
                    extra["provider"] = {**extra.get("provider", {}), "require_parameters": True}
                if extra:
                    kwargs["extra_body"] = extra
                try:
                    resposta = await original(*args, **kwargs)
                except Exception as exc:
                    classe = formato.classe_do_erro(exc)
                    stats["chamadas"] = stats.get("chamadas", 0) + 1
                    falhas = stats.setdefault("falhas", {})
                    falhas[classe] = falhas.get(classe, 0) + 1
                    if exigir_saida_estruturada and classe == "modelo_incompativel":
                        stats["modelo_incompativel"] = True
                    if pedido and pedido.get("enabled") is False and _exige_raciocinio(exc):
                        logger.warning("[%s] exige raciocínio — seguindo com teto %s", self.model, reserva)
                        estado["pedido"] = reserva or None
                        extra.pop("reasoning", None)
                        if reserva:
                            extra["reasoning"] = reserva
                        kwargs["extra_body"] = extra
                        # A retentativa usa o mesmo caminho de observabilidade.
                        return await _create(*args, **kwargs)
                    raise
                formato.registrar(stats, resposta, segredos)
                return resposta

            cliente.chat.completions.create = _create
            return cliente

    kw = {"max_completion_tokens": int(max_completion_tokens)} if max_completion_tokens else {}
    return _ComRaciocinioDoPainel(
        model=(model or "").strip() or LLM_MODEL,
        api_key=LLM_API_KEY,
        base_url=LLM_BASE_URL,
        **kw,
    )


def _check_sid(sid: str) -> str:
    if not _SID_RE.match(sid):
        raise HTTPException(status_code=400, detail="sid inválido (use [a-zA-Z0-9_-]{1,64})")
    return sid


@app.get("/health")
async def health():
    return {
        "ok": True,
        # É o DEFAULT, não necessariamente o que a última task usou: o neo-core
        # manda o modelo por task. Dizer "llm_model" e nada mais foi o que fez
        # este valor parecer a verdade única do subsistema.
        "llm_model_default": LLM_MODEL,
        "llm_model": LLM_MODEL,
        "llm_configured": bool(LLM_API_KEY),
        "warm_sessions": manager.warm_sessions(),
    }


@app.post("/sessions/{sid}/tasks")
async def run_task(sid: str, req: TaskRequest):
    _check_sid(sid)
    if not LLM_API_KEY:
        raise HTTPException(status_code=503, detail="OPENROUTER_API_KEY não configurada")
    max_steps = max(3, min(req.max_steps or 40, MAX_STEPS_CAP))
    stats: dict = {}
    segredos = tuple(str(v) for grupo in (req.sensitive_data or {}).values()
                     for v in (grupo.values() if isinstance(grupo, dict) else [grupo]) if v)
    try:
        result = await manager.run_task(
            sid,
            task=req.task,
            llm=_make_llm(
                req.model,
                max_completion_tokens=req.max_completion_tokens,
                reasoning=req.reasoning,
                reasoning_max_tokens=req.reasoning_max_tokens,
                exigir_saida_estruturada=req.exigir_saida_estruturada,
                stats=stats, segredos=segredos,
            ),
            context=req.context,
            sensitive_data=req.sensitive_data,
            max_steps=max_steps,
            screenshots=shots.normalize_mode(req.screenshots),
            max_screenshots=shots.normalize_max(req.max_screenshots),
            carry_over=req.carry_over,
            espera=assentar.Config(**{k: getattr(req, k) for k in assentar.Config.__dataclass_fields__}),
            formato_stats=stats,
            conclusao_cfg=conclusao.Config(modo=req.conclusao_modo, recusas_max=req.conclusao_recusas_max),
            read_only=req.read_only,
            delivery_contract=req.delivery_contract,
            delivery_config=req.delivery_config,
            operation_id=req.operation_id,
        )
    except SessionBusyError as e:
        raise HTTPException(status_code=429, detail=str(e))
    result["formato"] = stats
    return result


@app.get("/sessions/{sid}/steps")
async def task_steps(sid: str, since: int = 0):
    """Os passos da tarefa que está rodando nesta sessão (o diário ao vivo do neo-core)."""
    _check_sid(sid)
    return manager.steps(sid, since=max(0, since))


@app.post("/sessions/{sid}/screenshot")
async def take_screenshot(sid: str):
    """Print da tela agora (sem rodar task) — o "me mostra o que tá aí" do chat."""
    _check_sid(sid)
    return await manager.screenshot(sid)


@app.get("/sessions/{sid}")
async def session_state(sid: str):
    _check_sid(sid)
    return await manager.state(sid)


@app.delete("/sessions/{sid}")
async def close_session(sid: str, purge: bool = False):
    _check_sid(sid)
    return await manager.close(sid, purge=purge)


class RenderRequest(BaseModel):
    url: str = Field(min_length=8, max_length=4000)
    #: Tempo virtual para o JavaScript da página rodar (ms).
    wait_ms: int = Field(8000, ge=500, le=30000)
    timeout_s: float = Field(30.0, ge=5, le=90)
    max_bytes: int = Field(3_000_000, ge=10_000, le=10_000_000)
    lang: str = Field("pt-BR,pt,en", max_length=64)


@app.post("/render")
async def render_page(req: RenderRequest):
    """A página depois do JavaScript, sem LLM e sem sessão (render.py)."""
    try:
        return await render.render(
            req.url, wait_ms=req.wait_ms, timeout_s=req.timeout_s,
            max_bytes=req.max_bytes, lang=req.lang,
        )
    except render.RenderError as e:
        status = {"bad_url": 400, "blocked_private": 403, "timeout": 504}.get(e.code, 502)
        raise HTTPException(status_code=status, detail={"error": e.code, "message": e.message})
