"""API do neo-research: o GPT Researcher atrás de um contrato pequeno e idempotente.

docs/pesquisa-web-implementacao-plan.md §2.4 (F3). Só o neo-core alcança
(rede ``research-net``, ``internal``, sem internet). Contrato:

- ``POST /v1/pesquisas`` ``{id, consulta, tipo, palavras, subconsultas,
  resultados_por_subconsulta, prazo_s, modo, recorte, idioma}`` → 202 com o
  estado. O MESMO ``id`` devolve o estado que já existe e nunca abre uma
  segunda pesquisa paga (o runner do Neo pode repetir o pedido depois de um
  reload). Acima da concorrência: 429.
- ``GET /v1/pesquisas/{id}`` → estado, mais relatório e fontes quando concluída.
- ``DELETE /v1/pesquisas/{id}`` → mata o processo (o gasto para) e marca ``cancelada``.
- ``GET /saude``.

Autenticação: ``Authorization: Bearer <NEO_RESEARCH_TOKEN>``.

Cada pesquisa roda em ``executar.py``, num processo com ambiente próprio: a
credencial carrega o id do job, então o neo-core sabe a quem atribuir cada
busca e cada token de LLM, e o teto por pesquisa vale.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import os
import signal
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

DADOS = Path(os.environ.get("NEO_RESEARCH_DADOS", "/data/pesquisas"))
NEO_CORE = os.environ.get("NEO_CORE_URL", "http://neo-core:8000").rstrip("/")
CONCORRENCIA = int(os.environ.get("NEO_RESEARCH_CONCORRENCIA", "1"))
EXECUTAR = Path(__file__).with_name("executar.py")
_TERMINAIS = {"concluida", "falhou", "cancelada", "vencida", "interrompida"}

app = FastAPI(title="neo-research")
_processos: dict[str, asyncio.subprocess.Process] = {}


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _segredo() -> str:
    return os.environ.get("NEO_RESEARCH_TOKEN", "")


def _autorizar(request: Request) -> None:
    segredo = _segredo()
    auth = request.headers.get("authorization") or ""
    if not segredo or not auth.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="credencial ausente")
    if not hmac.compare_digest(auth[7:].strip().encode(), segredo.encode()):
        raise HTTPException(status_code=401, detail="credencial inválida")


def _pasta(pid: str) -> Path:
    try:
        return DADOS / str(uuid.UUID(pid))
    except ValueError:
        raise HTTPException(status_code=400, detail="id precisa ser um UUID (o id do job no Neo)")


def _ler_estado(pasta: Path) -> dict:
    caminho = pasta / "estado.json"
    return json.loads(caminho.read_text()) if caminho.exists() else {}


def _gravar_estado(pasta: Path, **campos) -> dict:
    atual = _ler_estado(pasta)
    atual.update(campos)
    tmp = pasta / ".estado.json.tmp"
    tmp.write_text(json.dumps(atual, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(pasta / "estado.json")
    return atual


def _ambiente(pid: str, pedido: dict) -> dict:
    credencial = f"{_segredo()}.{pid}"
    env = {k: v for k, v in os.environ.items() if not k.upper().endswith("_PROXY")}
    env.update({
        # LLM: o proxy do neo-core decide o modelo e conta o custo por pesquisa.
        "OPENAI_BASE_URL": f"{NEO_CORE}/internal/llm/v1",
        "OPENAI_API_KEY": credencial,
        "FAST_LLM": "openai:neo-rapido",
        "SMART_LLM": "openai:neo-redator",
        "STRATEGIC_LLM": "openai:neo-estrategico",
        # Busca e leitura: o retriever do Neo (plugin `neo`).
        "RETRIEVER": "neo",
        "NEO_RETRIEVER_URL": f"{NEO_CORE}/internal/pesquisa/buscar",
        "NEO_RETRIEVER_TOKEN": credencial,
        "NEO_MODO": str(pedido.get("modo") or "web"),
        "NEO_RECORTE": str(pedido.get("recorte") or "geral"),
        # Sem embeddings: o filtro de contexto por palavra-chave não chama modelo nenhum.
        "CONTEXT_FILTER": "keyword",
        "LANGUAGE": str(pedido.get("idioma") or "portuguese"),
        "TOTAL_WORDS": str(int(pedido.get("palavras") or 400)),
        # max_tokens da redação: o padrão do SDK (12.000) não cabe um relatório
        # profundo de milhares de palavras com links. O neo-core calcula pelo tamanho.
        "SMART_TOKEN_LIMIT": str(int(pedido.get("tokens_redacao") or 12000)),
        "MAX_ITERATIONS": str(int(pedido.get("subconsultas") or 3)),
        "MAX_SUBTOPICS": str(int(pedido.get("subconsultas") or 3)),
        "MAX_SEARCH_RESULTS_PER_QUERY": str(int(pedido.get("resultados_por_subconsulta") or 3)),
    })
    return env


async def _vigiar(pid: str, pasta: Path, proc: asyncio.subprocess.Process, prazo_s: float) -> None:
    try:
        await asyncio.wait_for(proc.wait(), timeout=prazo_s)
    except asyncio.TimeoutError:
        _matar(proc)
        await proc.wait()
        _gravar_estado(pasta, status="vencida", erro=f"passou do prazo de {int(prazo_s)} s", fim=_agora())
    finally:
        _processos.pop(pid, None)
    estado = _ler_estado(pasta)
    if estado.get("status") == "rodando":
        # O processo saiu sem dizer como terminou (morto por fora, sem memória).
        _gravar_estado(pasta, status="falhou", erro=f"processo saiu com código {proc.returncode}", fim=_agora())


def _matar(proc: asyncio.subprocess.Process) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


@app.on_event("startup")
async def _ao_subir() -> None:
    DADOS.mkdir(parents=True, exist_ok=True)
    # Contêiner reiniciado: nenhum processo sobreviveu. Quem estava rodando foi interrompido.
    for pasta in DADOS.iterdir():
        if pasta.is_dir() and _ler_estado(pasta).get("status") == "rodando":
            _gravar_estado(pasta, status="interrompida", erro="o neo-research reiniciou", fim=_agora())


@app.get("/saude")
async def saude() -> dict:
    ativas = [p for p in _processos if _ler_estado(DADOS / p).get("status") == "rodando"]
    return {"ok": True, "rodando": len(ativas), "processos": len(_processos), "concorrencia": CONCORRENCIA}


@app.post("/v1/pesquisas", status_code=202)
async def criar(request: Request):
    _autorizar(request)
    pedido = await request.json()
    pid = str(pedido.get("id") or "")
    pasta = _pasta(pid)
    if (pasta / "estado.json").exists():
        return JSONResponse(status_code=200, content=_ler_estado(pasta))
    if not str(pedido.get("consulta") or "").strip():
        raise HTTPException(status_code=400, detail="consulta vazia")
    # Ativa é a que ainda está "rodando" no estado. O processo que já gravou
    # "concluida" leva alguns segundos para sair, e contá-lo dava 429 para a
    # pesquisa seguinte (régua da F3, 01/12: 3 de 7 rodadas recusadas).
    ativas = [p for p in _processos if _ler_estado(DADOS / p).get("status") == "rodando"]
    if len(ativas) >= CONCORRENCIA:
        raise HTTPException(status_code=429, detail=f"{len(ativas)} pesquisa(s) rodando; limite {CONCORRENCIA}")
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "pedido.json").write_text(json.dumps(pedido, ensure_ascii=False, indent=2), encoding="utf-8")
    estado = _gravar_estado(pasta, id=pid, status="rodando", inicio=_agora(), consulta=pedido["consulta"])
    log = open(pasta / "processo.log", "ab")
    proc = await asyncio.create_subprocess_exec(
        sys.executable, str(EXECUTAR), str(pasta),
        env=_ambiente(pid, pedido), stdout=log, stderr=log, start_new_session=True,
    )
    _processos[pid] = proc
    asyncio.create_task(_vigiar(pid, pasta, proc, float(pedido.get("prazo_s") or 180)))
    return estado


@app.get("/v1/pesquisas/{pid}")
async def ler(pid: str, request: Request) -> dict:
    _autorizar(request)
    pasta = _pasta(pid)
    estado = _ler_estado(pasta)
    if not estado:
        raise HTTPException(status_code=404, detail="pesquisa não encontrada")
    if estado.get("status") == "concluida" and (pasta / "relatorio.md").exists():
        estado["relatorio"] = (pasta / "relatorio.md").read_text(encoding="utf-8")
    eventos = pasta / "eventos.jsonl"
    if eventos.exists():
        linhas = eventos.read_text(encoding="utf-8").splitlines()
        estado["eventos"] = len(linhas)
        estado["ultimo_evento"] = json.loads(linhas[-1]) if linhas else None
    return estado


@app.delete("/v1/pesquisas/{pid}")
async def cancelar(pid: str, request: Request) -> dict:
    _autorizar(request)
    pasta = _pasta(pid)
    estado = _ler_estado(pasta)
    if not estado:
        raise HTTPException(status_code=404, detail="pesquisa não encontrada")
    if estado.get("status") in _TERMINAIS:
        return estado
    proc = _processos.get(pid)
    if proc is not None:
        _matar(proc)
    return _gravar_estado(pasta, status="cancelada", fim=_agora())
