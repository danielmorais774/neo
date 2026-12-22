"""Busca que já lê (docs/busca-rapida-paralela-e-suficiencia-plan.md, F3).

Na session-b8a91f73 a pergunta custou 4 ``web_search`` quase iguais e 3
``web_fetch``, uma chamada por rodada, cada rodada reenviando ~15 mil tokens de
prompt. Aqui uma chamada só faz as duas coisas:

- **variações juntas:** ``consultas`` (até ``[web] busca_consultas_max``) rodam ao
  mesmo tempo e voltam numa lista só, fundida por URL pela posição recíproca
  (a URL que aparece no topo de várias consultas sobe);
- **leitura das primeiras páginas:** o código escolhe as URLs no resultado (nada
  montado pelo modelo) e lê pelo mesmo caminho do ``web_fetch``, com prazo. A
  que não chega a tempo volta marcada e continua lendo para o cache, e um
  ``web_fetch`` posterior nela sai do cache.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Iterable

from modules.web_search.formato import familia_pela_url

logger = logging.getLogger(__name__)

#: Constante da fusão por posição recíproca (o valor usual da literatura).
_K_FUSAO = 60

#: Folga para o resto do resultado (chaves, títulos, aviso) no teto do que volta inline.
_FOLGA_CHARS = 1500


def consultas_do_pedido(arguments: dict[str, Any], maximo: int) -> list[str]:
    """``query`` e ``consultas`` numa lista só, sem repetição e com o teto."""
    brutas: list[Any] = [arguments.get("query")]
    extra = arguments.get("consultas")
    if isinstance(extra, str):
        extra = [extra]
    if isinstance(extra, (list, tuple)):
        brutas.extend(extra)
    vistas: set[str] = set()
    saida: list[str] = []
    for c in brutas:
        texto = " ".join(str(c or "").split())
        if texto and texto.lower() not in vistas:
            vistas.add(texto.lower())
            saida.append(texto)
    return saida[: max(1, maximo)]


def fundir_por_posicao(consultas: list[str], payloads: list[dict[str, Any]], n: int) -> dict[str, Any]:
    """Uma lista só a partir das buscas de cada consulta, ordenada pela posição recíproca."""
    pontos: dict[str, float] = {}
    primeiro: dict[str, dict[str, Any]] = {}
    ordem: dict[str, int] = {}
    backends: list[str] = []
    falhas: list[str] = []
    for consulta, payload in zip(consultas, payloads):
        if payload.get("error"):
            falhas.append(f"{consulta}: {payload.get('message') or payload['error']}")
            continue
        if payload.get("backend") and payload["backend"] not in backends:
            backends.append(payload["backend"])
        for pos, r in enumerate(payload.get("results") or []):
            url = r.get("url") or ""
            if not url:
                continue
            pontos[url] = pontos.get(url, 0.0) + 1.0 / (_K_FUSAO + pos + 1)
            if url not in primeiro:
                primeiro[url] = r
                ordem[url] = len(ordem)
    if not primeiro and len(falhas) == len(consultas):
        # Nenhuma consulta respondeu: devolve a primeira falha, com as outras junto.
        base = dict(payloads[0])
        base["details"] = list(base.get("details") or []) + falhas[1:]
        return base
    urls = sorted(primeiro, key=lambda u: (-pontos[u], ordem[u]))[:n]
    saida: dict[str, Any] = {
        "results": [primeiro[u] for u in urls],
        "backend": ",".join(backends),
        "consultas": consultas,
    }
    datas = [p.get("searched_at") for p in payloads if p.get("searched_at")]
    if datas:
        saida["searched_at"] = max(datas)
    if falhas:
        saida["consultas_falharam"] = falhas
    if not urls:
        saida["note"] = "Nenhum resultado em nenhuma das consultas. Tente reformular."
    return saida


def escolher_para_ler(results: Iterable[dict[str, Any]], quantas: int) -> list[str]:
    """As primeiras URLs de página (não arquivo de mídia nem PDF) da lista."""
    escolhidas: list[str] = []
    for r in results:
        if len(escolhidas) >= quantas:
            break
        url = str(r.get("url") or "")
        if not url.startswith(("http://", "https://")) or url in escolhidas:
            continue
        caminho = url.split("?", 1)[0].lower()
        if familia_pela_url(url) or caminho.endswith(".pdf"):
            continue
        escolhidas.append(url)
    return escolhidas


def trecho_pela_consulta(texto: str, consultas: list[str], limite: int) -> tuple[str, bool]:
    """O começo da página e os parágrafos com mais termos da consulta, até ``limite``.

    Os primeiros caracteres de uma página costumam ser apresentação: no P7 da régua
    (bitcoin) os 2.500 primeiros diziam o que é bitcoin, e a cotação estava depois.
    Devolve ``(texto, recortado)``; ``recortado`` diz que saiu parágrafo do meio.
    """
    if len(texto) <= limite:
        return texto, False
    from modules.web_search.pertinencia import _normalizar, termos

    ts = {t for c in consultas for t in termos(c)}
    paragrafos = [p for p in (x.strip() for x in texto.split("\n")) if p]
    if not ts or len(paragrafos) < 2:
        return texto[:limite], False

    def pontos(par: str) -> tuple[int, int]:
        norm = _normalizar(par)
        acertos = sum(1 for t in ts if t in norm)
        return acertos, int(acertos > 0 and any(ch.isdigit() for ch in par))

    escolhidos: set[int] = set()
    usados = 0
    # O começo (título, lead, data) entra sempre, até um sexto do limite.
    for k, par in enumerate(paragrafos):
        if usados + len(par) > max(300, limite // 6):
            break
        escolhidos.add(k)
        usados += len(par) + 1
    ordem = sorted(
        (k for k in range(len(paragrafos)) if k not in escolhidos and pontos(paragrafos[k])[0] > 0),
        key=lambda k: (-pontos(paragrafos[k])[0], -pontos(paragrafos[k])[1], k),
    )
    for k in ordem:
        par = paragrafos[k]
        if usados + len(par) + 4 > limite:
            continue
        escolhidos.add(k)
        usados += len(par) + 4
    if not ordem:
        return texto[:limite], False
    partes: list[str] = []
    anterior = -1
    for k in sorted(escolhidos):
        if anterior >= 0 and k != anterior + 1:
            partes.append("[…]")
        partes.append(paragrafos[k])
        anterior = k
    if anterior < len(paragrafos) - 1:
        partes.append("[…]")
    return "\n".join(partes)[:limite], True


def em_leitura(executor: Any) -> dict[str, "asyncio.Task[Any]"]:
    """Leituras da busca ainda rodando, por URL: o ``web_fetch`` espera a dela."""
    mapa = getattr(executor, "_em_leitura", None)
    if mapa is None:
        mapa = {}
        executor._em_leitura = mapa
    return mapa


def _falhou(resultado: Any) -> bool:
    pagina = resultado[0] if isinstance(resultado, tuple) else resultado
    return getattr(pagina, "text", None) is None


async def ler_paginas(
    executor: Any,
    candidatos: list[str],
    *,
    quantas: int,
    chars: int,
    prazo_s: float,
    orcamento_chars: int,
    consultas: list[str],
) -> dict[str, Any]:
    """Lê as primeiras ``quantas`` páginas de ``candidatos`` pelo caminho do ``web_fetch``.

    Começa ``quantas`` leituras; a que falha (anti-bot, sem texto) dá a vaga ao
    próximo candidato; sai quando ``quantas`` chegaram ou o prazo acabou. A que
    estourou o prazo segue rodando: o ``web_fetch`` nela espera esta leitura
    (``em_leitura``) e o resultado entra no cache dele.

    Devolve ``paginas_lidas`` (texto delimitado, como no ``web_fetch``) e
    ``nao_lidas`` (URL e motivo).
    """
    if not candidatos or quantas <= 0:
        return {}
    loop = asyncio.get_running_loop()
    fim = loop.time() + max(0.1, prazo_s)
    mapa = em_leitura(executor)
    try:
        from core.authority.turn import current_authority

        autoridade = current_authority()
    except Exception:  # noqa: BLE001
        autoridade = None

    async def ler(url: str) -> Any:
        # Sem `max_chars`: o limite padrão do `web_fetch` é a chave do cache dele.
        direto = await executor.fetch(url)
        return await executor._subir_para_render(url, direto, None)

    def comecar(url: str) -> "asyncio.Task[Any]":
        if autoridade is not None:
            try:
                autoridade.note_page_read(url)
            except Exception:  # noqa: BLE001 — anotação não derruba a leitura
                logger.debug("[web_search] página lida não anotada", exc_info=True)
        tarefa = mapa.get(url)
        if tarefa is None or tarefa.done():
            tarefa = asyncio.create_task(ler(url))
            mapa[url] = tarefa
            tarefa.add_done_callback(lambda t, u=url: (mapa.pop(u, None) if mapa.get(u) is t else None))
            tarefa.add_done_callback(lambda t: t.cancelled() or t.exception())
        return tarefa

    fila = list(candidatos)
    rodando: dict["asyncio.Task[Any]", str] = {}
    while fila and len(rodando) < quantas:
        url = fila.pop(0)
        rodando[comecar(url)] = url
    prontas: list[tuple[str, Any]] = []
    nao_lidas: list[dict[str, str]] = []
    while rodando and len(prontas) < quantas:
        resta = fim - loop.time()
        if resta <= 0:
            break
        feitas, _ = await asyncio.wait(rodando, timeout=resta, return_when=asyncio.FIRST_COMPLETED)
        for tarefa in feitas:
            url = rodando.pop(tarefa)
            if tarefa.cancelled() or tarefa.exception() is not None:
                motivo = "cancelada" if tarefa.cancelled() else str(tarefa.exception())[:200]
                nao_lidas.append({"url": url, "motivo": motivo})
            elif _falhou(tarefa.result()):
                pagina = tarefa.result()[0]
                nao_lidas.append({
                    "url": url,
                    "motivo": f"{getattr(pagina, 'error', 'falhou')}: {str(getattr(pagina, 'message', ''))[:160]}",
                })
            else:
                prontas.append((url, tarefa.result()))
                continue
            # Falhou rápido: a vaga passa para o próximo da lista.
            if fila and len(prontas) + len(rodando) < quantas:
                proxima = fila.pop(0)
                rodando[comecar(proxima)] = proxima
    for url in rodando.values():
        # Segue rodando: um `web_fetch` nela espera esta leitura.
        nao_lidas.append({"url": url, "motivo": f"não lida a tempo ({prazo_s:g} s); continua carregando"})

    saida: dict[str, Any] = {}
    if prontas:
        por_pagina = max(300, min(chars, orcamento_chars // len(prontas)))
        lidas: list[dict[str, Any]] = []
        for url, (pagina, extra) in prontas:
            corpo = pagina.text
            tabelas = getattr(pagina, "tabelas", None) or []
            if tabelas and len(corpo) < por_pagina:
                corpo += "\n\nTabelas da página (células separadas por |):\n" + "\n\n".join(tabelas)
            trecho, recortado = trecho_pela_consulta(corpo, consultas, por_pagina)
            endereco = getattr(pagina, "url", None) or url
            lida: dict[str, Any] = {
                "url": endereco,
                "title": getattr(pagina, "title", "") or "",
                "text": f'<web_content url="{endereco}">\n{trecho}\n</web_content>',
                "truncated": bool(len(corpo) > por_pagina or getattr(pagina, "truncated", False)),
            }
            if recortado:
                lida["recorte"] = "começo da página e os parágrafos com os termos da busca ([…] = trecho pulado)"
            if extra.get("via"):
                lida["via"] = extra["via"]
            lidas.append(lida)
        saida["paginas_lidas"] = lidas
        saida["leitura"] = (
            f"{len(lidas)} página(s) da lista já lidas em paginas_lidas (até {por_pagina} caracteres "
            "cada). Se o texto já responde, responda com ele, citando a página; web_fetch só para o "
            "resto de uma delas (truncated) ou para outra página."
        )
    if nao_lidas:
        saida["nao_lidas"] = nao_lidas
    return saida


def orcamento_de_leitura(resto: dict[str, Any]) -> int:
    """Caracteres que sobram para o texto das páginas sem passar do teto inline."""
    try:
        from shared.ajustes import ajustes

        teto = int(ajustes().tool_output.inline_max_chars)
    except Exception:  # noqa: BLE001
        teto = 12000
    return max(0, teto - len(str(resto)) - _FOLGA_CHARS)
