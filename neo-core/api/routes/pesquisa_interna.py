"""Rotas internas da pesquisa web: retriever e proxy de LLM do ``neo-research``.

docs/pesquisa-web-implementacao-plan.md §2.2–§2.4 (F2). Quem chama é o contêiner
do GPT Researcher, nunca o usuário. Por isso a autenticação é própria e não o
``require_owner``:

- ``Authorization: Bearer <NEO_RESEARCH_TOKEN>.<job_id>``. O segredo é comparado
  em tempo constante; o job tem de existir, ser ``research`` e não ter terminado.
  Pesquisa cancelada ou vencida não gasta mais nada.
- ``[pesquisa] internos = false`` → 404 em tudo.

A porta 8000 também chega pelo túnel WireGuard: sem segredo configurado, as
rotas recusam tudo (503), nunca ficam abertas.
"""

from __future__ import annotations

import hmac
import json
import logging
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from core.pesquisa import proxy_llm, retriever
from core.pesquisa.diario import Diario

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/internal", tags=["pesquisa-interna"])

_TERMINAIS = {"completed", "failed", "timeout", "cancelled"}
_deps: dict[str, Any] = {}


def configurar(*, db: Any, llm_router: Any, web_search: Any) -> None:
    """Injetado pela ``main.py`` depois do boot (mesmo padrão do ``research.set_db``)."""
    _deps.update(db=db, llm_router=llm_router, web_search=web_search)


def _segredo() -> str:
    from shared.config import get_settings

    return get_settings().neo_research_token or ""


def _aj() -> Any:
    from shared.ajustes import ajustes

    return ajustes().pesquisa


async def _job_autorizado(request: Request) -> Any:
    if not _aj().internos:
        raise HTTPException(status_code=404, detail="Not Found")
    segredo = _segredo()
    if not segredo:
        raise HTTPException(status_code=503, detail="NEO_RESEARCH_TOKEN não configurado")
    auth = request.headers.get("authorization") or ""
    if not auth.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="credencial ausente")
    token, _, job_txt = auth[7:].strip().rpartition(".")
    if not token or not hmac.compare_digest(token.encode(), segredo.encode()):
        raise HTTPException(status_code=401, detail="credencial inválida")
    try:
        job_id = uuid.UUID(job_txt)
    except ValueError:
        raise HTTPException(status_code=401, detail="credencial inválida")
    db = _deps.get("db")
    job = await db.get_agent_job(job_id) if db is not None else None
    if job is None or job.kind != "research":
        raise HTTPException(status_code=404, detail="pesquisa não encontrada")
    if job.status in _TERMINAIS:
        raise HTTPException(status_code=409, detail=f"pesquisa já terminou ({job.status})")
    return job


async def _cadastro_hosts(user_id: Any) -> list[str]:
    """Hosts do cadastro de notícias do dono da pesquisa (modo ``cadastro``)."""
    return await retriever.hosts_do_cadastro(_deps["db"], user_id)


def _aj_do_job(job: Any) -> Any:
    """Os ajustes com os limites que a TOOL gravou no job (profundidade → teto de
    fontes e de tokens). O job da régua, sem ``limites``, fica com os gerais."""
    aj = _aj()
    limites = ((getattr(job, "spec_json", None) or {}).get("limites") or {})
    troca: dict = {}
    for chave, campo in (
        ("fontes_max", "fontes_max"),
        ("tokens_max", "tokens_max_por_pesquisa"),
        ("leitura_max_chars", "leitura_max_chars"),
    ):
        try:
            valor = int(limites.get(chave) or 0)
        except (TypeError, ValueError):
            valor = 0
        if valor > 0:
            troca[campo] = valor
    return aj.model_copy(update=troca) if troca else aj


async def _buscar(job: Any, *, consulta: str, modo: str, recorte: str, max_resultados: int | None) -> dict:
    from modules.web_search.vias import MemoriaDeVias, ler_artigo

    web = _deps.get("web_search")
    if web is None:
        raise HTTPException(status_code=503, detail="busca web desligada")
    memoria = MemoriaDeVias(_deps["db"])
    hosts = await _cadastro_hosts(job.user_id) if modo in ("cadastro", "cadastro_e_web") else []
    spec = getattr(job, "spec_json", None) or {}
    if modo == "cadastro" and not hosts:
        raise HTTPException(status_code=422, detail="o dono desta pesquisa não tem cadastro de fontes")
    return await retriever.buscar(
        consulta=consulta,
        executor=web,
        diario=Diario(str(job.id)),
        aj=_aj_do_job(job),
        ler=lambda url: ler_artigo(url, memoria=memoria),
        modo=modo,
        recorte=recorte,
        max_resultados=max_resultados,
        cadastro_hosts=hosts,
        fontes=spec.get("fontes") or "qualquer",
        nomes=tuple(spec.get("nomes") or ()),
        tema=str(spec.get("tema") or ""),
    )


@router.post("/pesquisa/buscar")
async def buscar_post(request: Request) -> dict:
    """Retriever do plugin do Neo: ``{consulta, modo, recorte, max_resultados}``."""
    job = await _job_autorizado(request)
    corpo = await request.json()
    return await _buscar(
        job,
        consulta=str(corpo.get("consulta") or corpo.get("query") or ""),
        modo=str(corpo.get("modo") or "web"),
        recorte=str(corpo.get("recorte") or "geral"),
        max_resultados=corpo.get("max_resultados"),
    )


@router.get("/pesquisa/buscar")
async def buscar_get(request: Request, query: str = "", modo: str = "web", recorte: str = "geral") -> list[dict]:
    """Formato do ``RETRIEVER=custom`` do GPT Researcher: lista de ``{url, raw_content}``."""
    job = await _job_autorizado(request)
    r = await _buscar(job, consulta=query, modo=modo, recorte=recorte, max_resultados=None)
    return [{"url": x["url"], "raw_content": x["raw_content"], "title": x["title"]} for x in r["resultados"]]


@router.get("/llm/v1/models")
async def modelos(request: Request) -> dict:
    await _job_autorizado(request)
    return {"object": "list", "data": [{"id": a, "object": "model", "owned_by": "neo"} for a in proxy_llm.APELIDOS]}


def _sse(resposta: dict):
    """Resposta inteira num pedaço só, para o cliente que pediu ``stream=true``."""
    base = {k: resposta[k] for k in ("id", "created", "model")}
    texto = resposta["choices"][0]["message"]["content"]
    fim = resposta["choices"][0]["finish_reason"]
    pedacos = [
        {**base, "object": "chat.completion.chunk",
         "choices": [{"index": 0, "delta": {"role": "assistant", "content": texto}, "finish_reason": None}]},
        {**base, "object": "chat.completion.chunk",
         "choices": [{"index": 0, "delta": {}, "finish_reason": fim}], "usage": resposta["usage"]},
    ]

    async def gerar():
        for p in pedacos:
            yield f"data: {json.dumps(p, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(gerar(), media_type="text/event-stream")


@router.post("/llm/v1/chat/completions")
async def chat_completions(request: Request):
    job = await _job_autorizado(request)
    corpo = await request.json()
    try:
        resposta = await proxy_llm.completar(
            corpo=corpo,
            router=_deps["llm_router"],
            db=_deps["db"],
            diario=Diario(str(job.id)),
            aj=_aj_do_job(job),
        )
    except proxy_llm.ErroDoProxy as e:
        return JSONResponse(
            status_code=e.status,
            content={"error": {"message": e.mensagem, "type": "neo_proxy", "code": e.status}},
        )
    if corpo.get("stream"):
        return _sse(resposta)
    return resposta
