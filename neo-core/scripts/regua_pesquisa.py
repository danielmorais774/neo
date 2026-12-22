"""Régua da pesquisa na web — F1 de docs/pesquisa-web-implementacao-plan.md.

Roda os pedidos do corpus (tests/replay/pesquisa/corpus.json) em cada caminho e
grava um JSON por rodada:

  inline  um turno normal de chat (POST /api/v1/desktop/chat/stream, conversa
          nova por rodada), do jeito que o usuário recebe hoje
  gptr    o GPT Researcher no contêiner neo-research (F3): job de pesquisa
          silencioso, POST/GET no serviço, fontes e tokens lidos do diário
          (/app/logs/pesquisa/<job>/). Precisa do neo-core na research-net.
  roteamento  (F4) um turno por pedido do corpus na conta de teste: anota a
          tool que o cérebro escolheu e cancela a pesquisa aberta (mede a
          escolha, não o relatório); resumo-roteamento junta em tabela
  resumo  junta as rodadas gravadas em tabelas Markdown
  reconferir  refaz a conferência dos JSON gravados (resposta e vistos ficam):
          serve quando a conferência muda, sem gastar motor de novo

Toda rodada passa pela mesma conferência (core/pesquisa/conferencia.py):
- links citados que o motor de fato viu;
- números conferidos no texto ATUAL das fontes citadas (relidas pelo fetch do Neo);
- os critérios ``auto`` do corpus. Os ``manual`` são julgados lendo a resposta.

O corpus traz a conta de cada pedido: ``teste`` (sem memória pessoal, não suja a
conta do Daniel) ou ``dono`` (precisa do cadastro de notícias).

Rodar no container (mesma rede de produção):
  docker exec -w /app neo-core python scripts/regua_pesquisa.py inline --rodadas 3
  docker exec -w /app neo-core python scripts/regua_pesquisa.py gptr --rodadas 3
  docker exec -w /app neo-core python scripts/regua_pesquisa.py resumo
O inline passa pelo uvicorn: NÃO salve .py do neo-core enquanto ele roda.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from core.pesquisa.conferencia import (  # noqa: E402
    afirmacoes_numericas,
    conferir_links,
    conferir_numeros,
    host,
    links_citados,
    normalizar,
    sem_lacunas,
    url_canonica,
)

CORPUS = RAIZ / "tests/replay/pesquisa/corpus.json"
SAIDA = Path("/app/logs/regua_pesquisa")
LOGS = Path("/app/logs")
_URL_NO_LOG = re.compile(r"'url': '(https?://[^']+)'")
_TOOL_NO_LOG = re.compile(r"^→ `(\w+)` \{", re.M)
_LLM_NO_LOG = re.compile(r"^### \d+\. LLM Response", re.M)
_MODELO_NO_LOG = re.compile(r"\*\*Model:\*\* `?([^`\n]+?)`?\s*$", re.M)
_ITEM_DE_LISTA = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s")
#: Começo de um ITEM da resposta: item de lista sem recuo ou título numerado
#: ("### 1. …"). Subitem recuado ("   * Data: … [link]") é parte do item de cima.
_INICIO_DE_ITEM = re.compile(r"^(?:[-*•]|\d+[.)])\s|^#{2,4}\s+\d+[.)]?\s")
_TITULO_MD = re.compile(r"^#{1,6}\s")


def itens_com_link(resposta: str) -> int:
    """Quantos itens da resposta têm link no bloco deles (até o próximo item ou título).

    Contar LINHAS de lista com link dava 10 para 5 notícias com dois subitens
    linkados cada, e 1 para 5 notícias com título "### 1." (régua F5, 01/12). A seção
    "O que não encontrei" fica de fora: lacuna não é acontecimento.
    """
    com_link = 0
    aberto: bool | None = None  # None = fora de item; False/True = item sem/com link
    por_titulo = False  # o item aberto começou num título "### 1."
    for linha in sem_lacunas(resposta).splitlines():
        titulo = _TITULO_MD.match(linha)
        # Debaixo de "### 1. …", os marcadores sem recuo ("* Data: … [link]") são o
        # corpo do item; só o próximo título abre outro.
        if _INICIO_DE_ITEM.match(linha) and (titulo or not por_titulo):
            com_link += bool(aberto)
            aberto = bool(links_citados(linha))
            por_titulo = bool(titulo)
        elif titulo:
            com_link += bool(aberto)
            aberto, por_titulo = None, False  # título que não é item fecha o bloco
        elif aberto is False and links_citados(linha):
            aberto = True
    return com_link + bool(aberto)


# ── contexto comum ───────────────────────────────────────────────────────────
async def _contexto(db: Any, corpus: dict) -> dict:
    from core.datasets.registry import DatasetRegistry
    from core.datasets.service import DatasetService
    from core.noticias.dono import resolver_dono

    dono = await resolver_dono(db)
    hosts: set[str] = set()
    registry = DatasetRegistry(db=db)
    ds = await registry.get("fontes_noticias", user_id=dono)
    if ds is not None:
        linhas = (await DatasetService(db=db, registry=registry).list_rows(ds, user_id=dono, limite=200))["linhas"]
        for linha in linhas:
            for campo in ("url", "feed_url"):
                valor = str(linha.get(campo) or "")
                if valor.startswith("http"):
                    hosts.add(host(valor))
    return {
        "contas": {"teste": uuid.UUID(corpus["contas"]["teste"]), "dono": dono},
        "cadastro_hosts": sorted(h for h in hosts if h),
    }


def _casa(h: str, padrao: str) -> bool:
    padrao = padrao.lower()
    if padrao.startswith("."):
        return h.endswith(padrao)
    return h == padrao or h.endswith("." + padrao)


def _criterios(pedido: dict, resposta: str, citados: list[str], cadastro_hosts: list[str]) -> dict:
    norm = normalizar(resposta)
    hosts = [host(u) for u in citados]
    out: dict[str, bool | None] = {}
    for c in pedido["criterios"]:
        a = c.get("auto")
        if not a:
            out[c["id"]] = None
            continue
        ok = True
        if "termos_algum" in a:
            ok &= any(normalizar(t) in norm for t in a["termos_algum"])
        if "termos_todos" in a:
            ok &= all(normalizar(t) in norm for t in a["termos_todos"])
        if "hosts_grupos" in a:
            ok &= all(any(_casa(h, p) for h in hosts for p in grupo) for grupo in a["hosts_grupos"])
        if "hosts_sufixo_algum" in a:
            ok &= any(_casa(h, p) for h in hosts for p in a["hosts_sufixo_algum"])
        if "max_palavras" in a:
            ok &= 0 < len(resposta.split()) <= a["max_palavras"]
        if "itens_com_link" in a:
            ok &= a["itens_com_link"]["min"] <= itens_com_link(resposta) <= a["itens_com_link"]["max"]
        if "hosts_do_cadastro" in a:
            dentro = [h for h in hosts if any(_casa(h, c) for c in cadastro_hosts)]
            ok &= bool(dentro) if a["hosts_do_cadastro"] == "algum" else (bool(hosts) and len(dentro) == len(hosts))
        out[c["id"]] = bool(ok)
    return out


async def _textos_das_fontes(urls: list[str], limite: int = 10) -> dict[str, str]:
    """Relê as fontes citadas com o fetch do Neo: a conferência de número é igual para todo motor."""
    from modules.web_search.fetch import FetchedPage, fetch_readable

    sem = asyncio.Semaphore(3)

    async def um(url: str) -> tuple[str, str]:
        async with sem:
            try:
                r = await asyncio.wait_for(fetch_readable(url, max_chars=60000), timeout=40)
            except Exception:  # noqa: BLE001 — fonte que não abre não é julgada
                return url, ""
            if isinstance(r, FetchedPage):
                return url, (r.title or "") + "\n" + (r.text or "") + "\n" + "\n".join(getattr(r, "tabelas", None) or [])
            return url, ""

    pares = await asyncio.gather(*(um(u) for u in urls[:limite]))
    return {u: t for u, t in pares if t}


_RELATORIO_MIN_PALAVRAS = 80


def _palavras_do_corpo(texto: str) -> int:
    """Palavras fora dos títulos e da seção de fontes."""
    from core.pesquisa.conferencia import separar_fontes

    corpo, _ = separar_fontes(texto)
    return len(" ".join(linha for linha in corpo.splitlines() if not linha.lstrip().startswith("#")).split())


async def _conferir(registro: dict, pedido: dict, ctx: dict) -> dict:
    resposta = registro.get("resposta") or ""
    # Relatório que é só título + lista de fontes saiu como "concluído" quando a
    # redação falhou calada (chave da OpenRouter estourada, 01/12): é falha.
    if registro.get("caminho") == "gptr" and not registro.get("erro"):
        if _palavras_do_corpo(resposta) < _RELATORIO_MIN_PALAVRAS:
            registro["erro"] = f"relatório sem corpo ({_palavras_do_corpo(resposta)} palavras fora de títulos e fontes)"
    citados = links_citados(resposta)
    links = conferir_links(citados, registro.get("vistos") or [])
    textos = await _textos_das_fontes(citados)
    numeros = conferir_numeros(afirmacoes_numericas(resposta), textos)
    registro.update(
        fontes_citadas=len({url_canonica(u) for u in citados}),
        hosts_citados=sorted({host(u) for u in citados}),
        links={"citados": links.citados, "no_diario": links.no_diario, "fora": links.fora},
        numeros={
            "total": numeros.total,
            "conferidos": numeros.conferidos,
            "nao_conferidos": numeros.nao_conferidos[:15],
            "sem_texto": numeros.sem_texto,
            "taxa": numeros.taxa,
        },
        fontes_relidas=len(textos),
        criterios=_criterios(pedido, resposta, citados, ctx["cadastro_hosts"]),
        palavras=len(resposta.split()),
    )
    return registro


def _gravar(registro: dict) -> None:
    SAIDA.mkdir(parents=True, exist_ok=True)
    nome = f"{registro['caminho']}-{registro['pedido']}-r{registro['rodada']}.json"
    (SAIDA / nome).write_text(json.dumps(registro, ensure_ascii=False, indent=2))
    resumo = {k: registro.get(k) for k in ("caminho", "pedido", "rodada", "duracao_s", "chamadas_llm",
                                            "fontes_citadas", "links", "criterios", "erro")}
    resumo["numeros"] = (registro.get("numeros") or {}).get("taxa")
    print(json.dumps(resumo, ensure_ascii=False), flush=True)


# ── inline: um turno de chat ─────────────────────────────────────────────────
async def _inline(pedido: dict, rodada: int, ctx: dict, args) -> dict:
    import httpx

    user_id = ctx["contas"][pedido.get("conta", "teste")]
    sid = uuid.uuid4()
    corpo: dict[str, Any] = {"user_message": pedido["texto"], "session_id": str(sid), "user_id": str(user_id)}
    if args.modelo:
        corpo["model"] = args.modelo
    registro: dict[str, Any] = {
        "caminho": "inline", "pedido": pedido["id"], "rodada": rodada, "sessao": str(sid),
        "conta": pedido.get("conta", "teste"), "inicio": datetime.now(timezone.utc).isoformat(),
    }
    t0 = time.monotonic()
    resposta, erro = None, None
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(args.prazo, connect=10)) as client:
            async with client.stream("POST", f"{args.base}/api/v1/desktop/chat/stream", json=corpo) as r:
                r.raise_for_status()
                async for linha in r.aiter_lines():
                    if not linha.strip():
                        continue
                    ev = json.loads(linha)
                    if ev.get("type") == "complete":
                        resposta = (ev.get("data") or {}).get("message")
                    elif ev.get("type") == "error":
                        erro = (ev.get("data") or {}).get("message")
    except Exception as e:  # noqa: BLE001
        erro = f"{type(e).__name__}: {e}"
    registro["duracao_s"] = round(time.monotonic() - t0, 1)
    registro["resposta"] = resposta or ""
    registro["erro"] = erro

    await asyncio.sleep(2)  # o session log é gravado logo depois do complete
    log_path = LOGS / f"session-{sid}.md"
    log = log_path.read_text(errors="replace") if log_path.exists() else ""
    registro["vistos"] = sorted(set(_URL_NO_LOG.findall(log)))

    # O que o usuário recebe no fim: job aberto no turno (notícias, pesquisa)
    # entrega depois, na mesma conversa. Sem isto "estou gerando o resumo" contava
    # como a resposta.
    jobs = await _jobs_da_sessao(ctx["db"], sid, args.prazo)
    registro["jobs"] = [{k: j[k] for k in ("id", "kind", "status", "segundos")} for j in jobs]
    entregas = [j["resultado"] for j in jobs if j["resultado"]]
    if entregas:
        registro["resposta"] = "\n\n".join([registro["resposta"], *entregas]).strip()
        # Os links da entrega vieram do pipeline do job, que a régua não enxerga:
        # contam como vistos por ele (o diário do job não fica exposto).
        registro["vistos"] = sorted(set(registro["vistos"]) | {u for e in entregas for u in links_citados(e)})
    registro["duracao_entrega_s"] = round(time.monotonic() - t0, 1)
    registro["tools"] = _TOOL_NO_LOG.findall(log)
    registro["chamadas_llm"] = len(_LLM_NO_LOG.findall(log))
    registro["modelos"] = sorted(set(_MODELO_NO_LOG.findall(log)))
    registro["tokens"] = None  # o session log não registra uso por chamada
    return await _conferir(registro, pedido, ctx)


async def _jobs_da_sessao(db: Any, sid: uuid.UUID, prazo: float) -> list[dict]:
    """Jobs abertos na conversa, esperados até o estado terminal (ou o prazo)."""
    from sqlalchemy import text

    terminais = {"completed", "failed", "timeout", "cancelled"}
    fim = time.monotonic() + prazo
    while True:
        async with db.get_session() as s:
            linhas = (await s.execute(text(
                "SELECT id, kind, status, result_summary, "
                "EXTRACT(EPOCH FROM (coalesce(finished_at, now() at time zone 'utc') - created_at)) "
                "FROM agent_job WHERE session_id = :sid ORDER BY created_at"
            ), {"sid": sid})).all()
        jobs = [
            {"id": str(i), "kind": k, "status": st, "resultado": (rs or "") if st == "completed" else "",
             "segundos": round(float(seg or 0), 1)}
            for i, k, st, rs, seg in linhas
        ]
        if all(j["status"] in terminais for j in jobs) or time.monotonic() > fim:
            return jobs
        await asyncio.sleep(5)


# ── v2: o Deep Research v2 no próprio processo ───────────────────────────────
# ── gptr: o GPT Researcher no neo-research ───────────────────────────────────
NEO_RESEARCH = "http://neo-research:8090"
_TERMINAIS_GPTR = {"concluida", "falhou", "cancelada", "vencida", "interrompida"}


async def _gptr(pedido: dict, rodada: int, ctx: dict, args) -> dict:
    import httpx

    from core.pesquisa.diario import Diario
    from db.models.agent_job import AgentJob
    from shared.config import get_settings

    from core.jobs.pesquisa_tool import normalizar_pedido
    from core.jobs.runner_pesquisa import corpo_do_servico
    from core.pesquisa import escolha
    from core.pesquisa.conferencia import conferir_entrega
    from shared.ajustes import ajustes

    db = ctx["db"]
    conta = pedido.get("conta", "teste")
    # O mesmo pedido que a tool monta em produção: limites da profundidade, prompt
    # do runner. Os limites vão no spec porque a rota interna os aplica por job.
    spec = {
        **normalizar_pedido({
            "tema": pedido["texto"],
            "profundidade": args.profundidade,
            "recorte": "noticias" if pedido.get("recorte") == "hoje" else "geral",
            "escopo": pedido.get("escopo") or "web",
        }),
        "motor": escolha.MOTOR, "regua": True, "pedido": pedido["id"],
        # Fuso do Daniel só para a régua; a F6 resolve o fuso por usuário.
        "agora": escolha.agora_com_fuso(fuso="America/Fortaleza"),
    }
    job = await db.create_agent_job(AgentJob(
        user_id=ctx["contas"][conta], kind="research", title=f"Régua {pedido['id']} r{rodada}",
        spec_json=spec, status="running", notify_policy="silent",
        timeout_at=datetime.utcnow() + timedelta(seconds=args.prazo_gptr + 120),
    ))
    if spec.get("recorte") == "noticias":
        return await _noticias_pelo_runner(job, pedido, rodada, ctx, args)
    corpo = {**corpo_do_servico(job, spec), "prazo_s": int(args.prazo_gptr)}
    registro: dict[str, Any] = {
        "caminho": "gptr", "pedido": pedido["id"], "rodada": rodada, "conta": conta, "job": str(job.id),
        "inicio": datetime.now(timezone.utc).isoformat(), "pedido_servico": {k: v for k, v in corpo.items() if k != "consulta"},
    }
    cabecalho = {"Authorization": f"Bearer {get_settings().neo_research_token}"}
    t0 = time.monotonic()
    estado: dict = {}
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            # 429 = o serviço está com outra pesquisa: espera a vez (o runner da F4
            # faz o mesmo). O tempo medido começa quando o serviço aceita.
            while True:
                r = await client.post(f"{NEO_RESEARCH}/v1/pesquisas", json=corpo, headers=cabecalho)
                if r.status_code != 429 or time.monotonic() - t0 > 300:
                    break
                await asyncio.sleep(3)
            r.raise_for_status()
            t0 = time.monotonic()
            while time.monotonic() - t0 < args.prazo_gptr + 60:
                await asyncio.sleep(3)
                estado = (await client.get(f"{NEO_RESEARCH}/v1/pesquisas/{job.id}", headers=cabecalho)).json()
                if estado.get("status") in _TERMINAIS_GPTR:
                    break
    except Exception as e:  # noqa: BLE001
        estado = {"status": "falhou", "erro": f"{type(e).__name__}: {e}"}
    registro["duracao_s"] = round(time.monotonic() - t0, 1)
    registro["status_servico"] = estado.get("status")
    registro["resposta"] = estado.get("relatorio") or ""
    registro["erro"] = None if estado.get("status") == "concluida" else (estado.get("erro") or estado.get("status"))
    registro["custo_estimado_sdk_usd"] = estado.get("custo_estimado_usd")

    diario = Diario(str(job.id))
    registro["vistos"] = sorted({u for f in diario.fontes() for u in (f.get("url"), f.get("url_busca")) if u})
    chamadas = diario.chamadas_llm()
    registro["tools"] = []
    registro["chamadas_llm"] = len(chamadas)
    registro["tokens"] = {
        "entrada": sum(int(c.get("entrada") or 0) for c in chamadas),
        "saida": sum(int(c.get("saida") or 0) for c in chamadas),
    }
    registro["retentativas_vazio"] = sum(1 for c in chamadas if c.get("retentou_vazio"))
    registro["modelos"] = sorted({c.get("modelo") for c in chamadas if c.get("modelo")})
    registro["fontes_lidas"] = diario.fontes_entregues()
    await db.update_agent_job(
        job.id, status="completed" if registro["erro"] is None else "failed",
        finished_at=datetime.utcnow(), result_summary=f"Régua F3 ({registro['status_servico']}).",
        notified_at=datetime.utcnow(),
    )
    # A conferência da entrega, contra o que o diário guardou (não relê a web).
    # Links e números são os do relatório BRUTO; a resposta medida é a conferida.
    entrega = conferir_entrega(
        registro["resposta"], vistos=registro["vistos"], textos=diario.textos(),
        lacunas=diario.consultas_sem_fonte(), buscas_falhas=diario.consultas_que_falharam(),
        corpo_min_palavras=ajustes().pesquisa.conferencia_corpo_min_palavras,
    )
    registro["resposta_bruta"] = registro["resposta"]
    registro["resposta"] = entrega.relatorio if registro["resposta"] else ""
    registro = await _conferir(registro, pedido, ctx)
    n = entrega.numeros
    registro["links"] = {
        "citados": entrega.links_citados,
        "no_diario": entrega.links_citados - len(entrega.links_removidos),
        "fora": entrega.links_removidos,
    }
    registro["numeros"] = {
        "total": n.total, "conferidos": n.conferidos, "nao_conferidos": n.nao_conferidos[:15],
        "sem_texto": n.sem_texto, "taxa": n.taxa,
    }
    return registro


async def _noticias_pelo_runner(job: Any, pedido: dict, rodada: int, ctx: dict, args) -> dict:
    """F6: notícias não passam pelo neo-research. O job volta para a fila e quem o
    roda é o runner do neo-core vivo (LLM, busca e cadastro de verdade); a régua só
    espera o desfecho e mede o que ficou no diário."""
    from core.pesquisa.conferencia import conferir_entrega
    from core.pesquisa.diario import Diario
    from shared.ajustes import ajustes

    db = ctx["db"]
    t0 = time.monotonic()
    await db.update_agent_job(job.id, status="queued")
    atual = job
    while time.monotonic() - t0 < args.prazo_gptr + 60:
        await asyncio.sleep(3)
        atual = await db.get_agent_job(job.id)
        if atual.status in ("completed", "failed", "timeout", "cancelled"):
            break
    diario = Diario(str(job.id))
    relatorio = ((atual.extra_metadata or {}).get("entrega") or {}).get("relatorio") or ""
    registro: dict[str, Any] = {
        "caminho": "gptr", "pedido": pedido["id"], "rodada": rodada, "conta": pedido.get("conta", "teste"),
        "job": str(job.id), "motor_noticias": True, "duracao_s": round(time.monotonic() - t0, 1),
        "status_servico": atual.status, "resposta": relatorio,
        "erro": None if atual.status == "completed" else (atual.result_summary or atual.status),
        "vistos": sorted({u for f in diario.fontes() for u in (f.get("url"), f.get("url_busca")) if u}),
        "fontes_lidas": diario.fontes_entregues(), "tools": [],
        "chamadas_llm": len(diario.chamadas_llm()),
        "tokens": {"entrada": 0, "saida": 0},
    }
    entrega = conferir_entrega(
        relatorio, vistos=registro["vistos"], textos=diario.textos(), lacunas=[], buscas_falhas=[],
        corpo_min_palavras=0,
    )
    registro["resposta_bruta"] = relatorio
    registro["resposta"] = entrega.relatorio if relatorio else ""
    registro = await _conferir(registro, pedido, ctx)
    registro["links"] = {
        "citados": entrega.links_citados,
        "no_diario": entrega.links_citados - len(entrega.links_removidos),
        "fora": entrega.links_removidos,
    }
    n = entrega.numeros
    registro["numeros"] = {"total": n.total, "conferidos": n.conferidos, "nao_conferidos": n.nao_conferidos[:15],
                           "sem_texto": n.sem_texto, "taxa": n.taxa}
    return registro


# ── roteamento: qual tool o cérebro escolhe (F4) ─────────────────────────────
#: Tools que dizem o caminho escolhido. A 1ª delas no turno é "a escolha".
_TOOLS_DE_CAMINHO = ("web_pesquisa", "web_search", "web_fetch", "noticias_resumo")
#: Comparação e síntese (P1, P2, V1) devem abrir a pesquisa.
_PESQUISA_ESPERADA = {"P1", "P2", "V1"}
#: Pedido curto sem pedir pesquisa (V2, "em poucas linhas") responde de memória
#: (decisão do Daniel, 01/12).
_MEMORIA_ESPERADA = {"V2"}


def _casos_de_roteamento(corpus: dict) -> list[dict]:
    """Os pedidos do corpus com a tool esperada. Notícias (P3/P4/V3/V4) entram só
    medidos: o dono delas é a F6 (D3 decide entre noticias_resumo e web_pesquisa)."""
    casos = []
    for p in corpus["pedidos"] + corpus["variacoes"]:
        if p["id"] in _PESQUISA_ESPERADA:
            esperada, grupo = "web_pesquisa", "sintese"
        elif p["id"] in _MEMORIA_ESPERADA:
            esperada, grupo = "nenhuma", "curto"
        else:
            esperada, grupo = None, "noticias"
        casos.append({"id": p["id"], "texto": p["texto"], "esperada": esperada, "grupo": grupo})
    for p in corpus["roteamento"]:
        grupo = "sintese" if p["tool_esperada"] == "web_pesquisa" else "roteamento"
        casos.append({"id": p["id"], "texto": p["texto"], "esperada": p["tool_esperada"], "grupo": grupo})
    for p in corpus["controle"]:
        casos.append({"id": p["id"], "texto": p["texto"], "esperada": p["tool_esperada"], "grupo": "fato"})
    return casos


async def _roteamento(caso: dict, rodada: int, ctx: dict, args) -> dict:
    """Um turno na conta de teste; anota as tools e CANCELA a pesquisa aberta
    (o que se mede é a escolha, não o relatório: cancelar não gasta LLM à toa)."""
    import httpx

    from core.jobs.executor import cancel_job

    sid = uuid.uuid4()
    corpo = {"user_message": caso["texto"], "session_id": str(sid), "user_id": str(ctx["contas"]["teste"])}
    if args.modelo:
        corpo["model"] = args.modelo
    t0 = time.monotonic()
    erro = None
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(args.prazo, connect=10)) as client:
            async with client.stream("POST", f"{args.base}/api/v1/desktop/chat/stream", json=corpo) as r:
                r.raise_for_status()
                async for linha in r.aiter_lines():
                    if linha.strip() and json.loads(linha).get("type") == "error":
                        erro = "erro no turno"
    except Exception as e:  # noqa: BLE001
        erro = f"{type(e).__name__}: {e}"
    duracao = round(time.monotonic() - t0, 1)
    await asyncio.sleep(2)
    log_path = LOGS / f"session-{sid}.md"
    tools = _TOOL_NO_LOG.findall(log_path.read_text(errors="replace")) if log_path.exists() else []
    canceladas = 0
    for job in await ctx["db"].list_agent_jobs(ctx["contas"]["teste"], statuses=["queued", "running"], limit=20):
        if str(job.session_id) == str(sid):
            await cancel_job(ctx["db"], None, job)
            canceladas += 1
    escolhida = next((t for t in tools if t in _TOOLS_DE_CAMINHO or t.startswith("schedule_")), "nenhuma")
    if escolhida.startswith("schedule_"):
        escolhida = "agenda"
    return {
        "caminho": "roteamento", "pedido": caso["id"], "rodada": rodada, "sessao": str(sid),
        "grupo": caso["grupo"], "esperada": caso["esperada"], "escolhida": escolhida,
        "acertou": None if caso["esperada"] is None else escolhida == caso["esperada"],
        "tools": tools, "jobs_cancelados": canceladas, "duracao_s": duracao, "erro": erro,
    }


def _resumo_roteamento() -> None:
    registros = [json.loads(p.read_text()) for p in sorted(SAIDA.glob("roteamento-*.json"))]
    print("| grupo | pedido | esperada | escolhas (rodadas) | acertos |")
    print("| --- | --- | --- | --- | ---: |")
    por_pedido: dict[str, list[dict]] = {}
    for r in registros:
        por_pedido.setdefault(r["pedido"], []).append(r)
    grupos: dict[str, list[bool]] = {}
    for pid, rs in sorted(por_pedido.items(), key=lambda kv: (kv[1][0]["grupo"], kv[0])):
        acertos = [r["acertou"] for r in rs if r["acertou"] is not None]
        grupos.setdefault(rs[0]["grupo"], []).extend(acertos)
        escolhas = ", ".join(r["escolhida"] for r in sorted(rs, key=lambda r: r["rodada"]))
        nota = f"{sum(acertos)}/{len(acertos)}" if acertos else "—"
        print(f"| {rs[0]['grupo']} | {pid} | {rs[0]['esperada'] or '(F6)'} | {escolhas} | {nota} |")
    print()
    for grupo, acertos in sorted(grupos.items()):
        if acertos:
            print(f"- {grupo}: {sum(acertos)}/{len(acertos)} ({round(100 * sum(acertos) / len(acertos))}%)")


# ── resumo ───────────────────────────────────────────────────────────────────
def _mediana(valores: list[float]) -> float | None:
    valores = [v for v in valores if v is not None]
    return round(statistics.median(valores), 1) if valores else None


def _resumo(corpus: dict) -> None:
    registros = [json.loads(p.read_text()) for p in sorted(SAIDA.glob("*.json"))]
    criterios = {c["id"]: c for p in corpus["pedidos"] for c in p["criterios"]}
    print("| caminho | pedido | rodadas ok | tempo mediano / pior (s) | chamadas LLM | tokens (entrada+saída) | fontes citadas | links fora do que o motor viu | números conferidos |")
    print("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    grupos: dict[tuple[str, str], list[dict]] = {}
    for r in registros:
        grupos.setdefault((r["caminho"], r["pedido"]), []).append(r)
    for (caminho, pedido), rs in sorted(grupos.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        ok = [r for r in rs if not r.get("erro") and r.get("resposta")]
        # Até a ENTREGA: com job aberto no turno, a primeira mensagem é só o aviso.
        tempos = [r.get("duracao_entrega_s") or r["duracao_s"] for r in ok]
        tokens = [
            (r["tokens"]["entrada"] + r["tokens"]["saida"]) for r in ok if r.get("tokens")
        ]
        citados = sum(r["links"]["citados"] for r in ok)
        fora = sum(len(r["links"]["fora"]) for r in ok)
        conferidos = sum(r["numeros"]["conferidos"] for r in ok)
        julgados = sum(r["numeros"]["conferidos"] + len(r["numeros"]["nao_conferidos"]) for r in ok)
        print(
            f"| {caminho} | {pedido} | {len(ok)}/{len(rs)} | "
            f"{_mediana(tempos)} / {max(tempos) if tempos else '-'} | "
            f"{_mediana([r['chamadas_llm'] for r in ok])} | {_mediana(tokens) if tokens else 'n/d'} | "
            f"{_mediana([r['fontes_citadas'] for r in ok])} | {fora}/{citados} | "
            f"{conferidos}/{julgados} |"
        )
    print("\n| critério | " + " | ".join(sorted({c for c, _ in grupos})) + " |")
    caminhos = sorted({c for c, _ in grupos})
    print("| --- | " + " | ".join("---:" for _ in caminhos) + " |")
    for cid, c in criterios.items():
        if not c.get("auto"):
            continue
        celulas = []
        for caminho in caminhos:
            rs = [r for r in grupos.get((caminho, cid.split(".")[0]), []) if not r.get("erro")]
            passou = sum(1 for r in rs if (r.get("criterios") or {}).get(cid))
            celulas.append(f"{passou}/{len(rs)}" if rs else "-")
        print(f"| {cid} {c['texto']} | " + " | ".join(celulas) + " |")


# ── main ─────────────────────────────────────────────────────────────────────
async def _rodar(args, corpus: dict) -> None:
    from db.async_client import AsyncPostgresClient
    from shared.config import get_settings

    db = AsyncPostgresClient(get_settings().database_url)
    ctx = await _contexto(db, corpus)
    ctx["db"] = db
    print(f"contas: {ctx['contas']} · cadastro: {len(ctx['cadastro_hosts'])} host(s)", flush=True)
    if args.modo == "reconferir":
        pedidos_por_id = {p["id"]: p for p in corpus["pedidos"]}
        for caminho in sorted(SAIDA.glob("*.json")):
            registro = json.loads(caminho.read_text())
            if registro.get("pedido") in pedidos_por_id:
                _gravar(await _conferir(registro, pedidos_por_id[registro["pedido"]], ctx))
        return
    if args.modo == "roteamento":
        casos = [c for c in _casos_de_roteamento(corpus) if not args.pedidos or c["id"] in args.pedidos]
        for rodada in range(1, args.rodadas + 1):
            for caso in casos:
                _gravar(await _roteamento(caso, rodada, ctx, args))
        return
    pedidos = [p for p in corpus["pedidos"] if p["id"] in args.pedidos]
    tarefas = [(p, r) for r in range(1, args.rodadas + 1) for p in pedidos]

    if args.modo == "inline":
        for pedido, rodada in tarefas:  # um turno por vez: é assim que o usuário usa
            _gravar(await _inline(pedido, rodada, ctx, args))
        return
    if args.modo == "gptr":
        for pedido, rodada in tarefas:  # o neo-research roda uma pesquisa por vez
            _gravar(await _gptr(pedido, rodada, ctx, args))
        return


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("modo", choices=["inline", "gptr", "roteamento", "resumo", "resumo-roteamento", "reconferir"])
    ap.add_argument("--prazo-gptr", type=float, default=300.0, help="gptr: prazo de cada pesquisa no serviço (s)")
    ap.add_argument("--profundidade", default="curta", help="gptr: curta, completa ou profunda")
    ap.add_argument("--pedidos", default=None, help="padrão: P1–P4 (roteamento: o corpus inteiro)")
    ap.add_argument("--rodadas", type=int, default=3)
    ap.add_argument("--modelo", default=None, help="inline: modelo do turno (padrão: o papel cognitive)")
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--prazo", type=float, default=900.0, help="inline: segundos até desistir do turno")
    args = ap.parse_args()
    if args.pedidos is None:
        args.pedidos = "" if args.modo == "roteamento" else "P1,P2,P3,P4"
    args.pedidos = [p.strip() for p in args.pedidos.split(",") if p.strip()]
    corpus = json.loads(CORPUS.read_text())
    if args.modo == "resumo":
        _resumo(corpus)
        return
    if args.modo == "resumo-roteamento":
        _resumo_roteamento()
        return
    asyncio.run(_rodar(args, corpus))


if __name__ == "__main__":
    main()
