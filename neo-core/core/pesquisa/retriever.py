"""Retriever do Neo para o GPT Researcher: busca, lê e devolve o texto pronto.

docs/pesquisa-web-implementacao-plan.md §2.2. O GPT Researcher não raspa nada:
recebe ``raw_content`` daqui. Assim ele herda o que o Neo já resolveu (fallback
de backend, escada de vias anti-paywall, PDF, tabelas, bloqueio de rede privada
a cada redirect) e o contêiner dele não precisa de internet.

Decisões em código, não no SDK:
- teto de fontes por pesquisa (``[pesquisa] fontes_max``), contado no diário e
  RESERVADO antes de ler: o SDK dispara as subconsultas em paralelo, e na 1ª
  pesquisa da F3 (01/12) cada chamada via o diário antes das outras gravarem
  (12 fontes lidas com teto 8);
- fonte já entregue, em leitura por outra subconsulta ou que já falhou não é
  lida de novo (o Reddit deu 403 e foi relido a cada subconsulta);
- modo ``cadastro``: só hosts do cadastro de notícias do dono da pesquisa;
- ordem: a da busca, que é a relevância. O tier da fonte (``source_tiers``) vai
  só para o diário. Ordenar por tier ANTES da relevância trouxe, no aceite da F2
  (01/12), três páginas da Wikipédia sobre Franz Kafka para "Kafka vs RabbitMQ":
  a Wikipédia é tier 2 e a documentação oficial de software não está em lista
  nenhuma (tier 3). O Deep Research v2 tinha aprendido o mesmo no triage.
- exigência sobre as fontes (``fontes``, do pedido), cumprida aqui e não no prompt:
  no E2E 438ff5dd ela só chegava ao redator, e as 14 fontes foram blogs.
  * ``oficiais``: uma vez por pesquisa, DESCOBRE o site de cada nome do tema
    ("kafka official documentation" → kafka.apache.org; fica em ``oficiais.jsonl``
    do diário) e, em cada subconsulta, busca DENTRO deles (``site:host``). Somar
    "official documentation" à subconsulta em português trazia blogs (3 de 30
    oficiais no smoke fb40a145);
  * ``academicas``: a mesma subconsulta na categoria científica do SearXNG;
  * as PREFERIDAS (core/pesquisa/preferencia.py) passam na frente, na ordem da
    busca entre elas, e cada fonte vai para o diário com ``preferida``.
- a mesma página em outra versão (``/41/…`` e ``/43/…`` da documentação) entra uma
  vez só (``preferencia.chave_de_pagina``).
- resultado FORA DO TEMA (não cita nenhum nome forte do assunto: ``preferencia.
  sobre_o_tema``) não é lido; vai para ``fora_do_tema.jsonl`` do diário. Antes, o
  que a busca trouxesse ia ao redator: scamadviser e um site de filme pirata para
  "Redis × Memcached" (E2E a6fbe5df), xnxx para a Revolução Industrial (régua da
  F5). A 1ª versão só mandava para o fim e completava a cota com eles quando
  faltava: é justo quando a busca vem ruim que o lixo domina, e o E2E a559ad4b
  entregou 4 páginas pornográficas assim. Descartar custa ~1 em 16 resultados
  úteis sem o nome no título nem no trecho (ludismo, ElastiCache; medido em 165).
- sem exigência no pedido (``fontes=qualquer``, recorte geral), vale o modo
  ``referencia`` (``preferencia_padrao``): descobre o site oficial dos nomes do
  tema (1 busca por nome, 1 vez por pesquisa), faz 1 busca ``site:`` por
  subconsulta num desses sites (revezando) e põe na frente o site do assunto e as
  fontes de referência (tier 1 e 2). Decisão do Daniel (01/12): sem a cota do
  Google CSE, a busca entregava brainly e sites de vestibular.
- tema SEM site próprio no modo ``referencia``: busca na própria Wikipédia (API da
  wiki, ``core/pesquisa/wikipedia.py``) o artigo do tema e o da subconsulta
  (``referencia_busca_extra``). Ordenar a busca comum por tier não bastava: ela não
  trazia nenhuma fonte de referência, e "<tema> wikipedia" no ddgs trazia a versão em
  inglês (descartada pelo BM25 do SDK), outro artigo ou pornografia (P2.c5, F5).
- cada subconsulta tem prazo (``subconsulta_prazo_s``) abaixo dos 90 s do plugin:
  leitura que não terminou é abandonada. Sem isso o plugin repetia o pedido, a
  repetição achava as vagas presas e voltava vazia, e a 1ª chamada gravava fontes
  no diário depois da entrega (E2E a974103b).
- as buscas de uma pesquisa passam por uma fila (``buscas_em_paralelo``), e a que
  não teve backend nenhum de pé tenta de novo (``buscas_retentativas``). Busca que
  falhou de vez fica marcada no diário: a lacuna diz "a busca não respondeu", não
  "não achei".
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
from typing import Any, Awaitable, Callable

from core.pesquisa import leitura as _leitura
from core.pesquisa import preferencia
from core.pesquisa.conferencia import host, url_canonica
from core.pesquisa.diario import Diario
from core.pesquisa.source_tiers import tier_for

#: Origem das fontes que vêm da API da Wikipédia (``fontes.jsonl``, campo ``origem``).
_ORIGEM_WIKIPEDIA = "wikipedia (API)"

MODOS = ("web", "cadastro", "cadastro_e_web")
RECORTES = ("geral", "noticias")
_LEITURAS_EM_PARALELO = 3


class _Coordenacao:
    """Vagas e URLs reservadas pelas subconsultas EM ANDAMENTO de uma pesquisa.

    Vive no processo do neo-core: um ``--reload`` zera, e aí vale só o diário
    (as leituras daquele instante morreram junto).
    """

    def __init__(self) -> None:
        self.trava = asyncio.Lock()
        #: Uma descoberta de sites oficiais por vez (as subconsultas chegam juntas).
        self.descoberta = asyncio.Lock()
        self.reservadas = 0
        self.em_uso: set[str] = set()
        #: Fila das buscas desta pesquisa (criada com o tamanho dos ajustes).
        self.buscas: asyncio.Semaphore | None = None
        #: Vez do revezamento dos sites oficiais no modo ``referencia``.
        self.vez = 0
        # Subconsultas que seguram este objeto agora, inclusive as que ainda estão
        # buscando (sem reserva). Liberar só com zero: na régua da F3, A terminava,
        # o objeto saía com B ainda buscando, C criava outro e não via a reserva de
        # B — 11 fontes com teto 8 em 6 de 12 rodadas.
        self.usuarios = 0


_COORDENACOES: dict[str, _Coordenacao] = {}


def _do_cadastro(h: str, hosts: tuple[str, ...] | list[str]) -> bool:
    return any(h == c or h.endswith("." + c) for c in hosts)


async def buscar(
    *,
    consulta: str,
    executor: Any,
    diario: Diario,
    aj: Any,
    ler: Callable[[str], Awaitable[Any]],
    modo: str = "web",
    recorte: str = "geral",
    max_resultados: int | None = None,
    cadastro_hosts: tuple[str, ...] | list[str] = (),
    fontes: str = "qualquer",
    nomes: tuple[str, ...] | list[str] = (),
    tema: str = "",
) -> dict:
    """Uma subconsulta do GPT Researcher → fontes lidas, no formato do retriever.

    ``ler(url)`` devolve uma ``Leitura`` de ``modules.web_search.vias``. Nunca
    levanta: falha vira lista vazia com ``nota`` (e linha no diário).
    """
    consulta = (consulta or "").strip()
    if not consulta:
        return {"resultados": [], "nota": "consulta vazia"}
    modo = modo if modo in MODOS else "web"
    recorte = recorte if recorte in RECORTES else "geral"
    fontes = preferencia.normalizar_fontes(fontes)
    nomes = tuple(nomes or ())
    if fontes == "qualquer" and recorte == "geral" and modo == "web" and getattr(aj, "preferencia_padrao", False):
        fontes = "referencia"
        nomes = nomes[: int(getattr(aj, "preferencia_nomes_max", 3) or 3)]
    coord = _COORDENACOES.setdefault(diario.job_id, _Coordenacao())
    coord.usuarios += 1  # sem await entre o setdefault e aqui: atômico no event loop
    if coord.buscas is None:
        coord.buscas = asyncio.Semaphore(max(1, int(getattr(aj, "buscas_em_paralelo", 3) or 3)))
    try:
        return await _buscar(
            coord, consulta=consulta, executor=executor, diario=diario, aj=aj, ler=ler,
            modo=modo, recorte=recorte, max_resultados=max_resultados, cadastro_hosts=cadastro_hosts,
            fontes=fontes, nomes=nomes, tema=tema,
        )
    finally:
        # Toda saída (teto, busca que falhou, leitura) passa aqui: pesquisa sem
        # subconsulta em andamento não deixa nada na memória do processo.
        coord.usuarios -= 1
        if coord.usuarios == 0 and _COORDENACOES.get(diario.job_id) is coord:
            _COORDENACOES.pop(diario.job_id, None)


async def _buscar(
    coord: _Coordenacao,
    *,
    consulta: str,
    executor: Any,
    diario: Diario,
    aj: Any,
    ler: Callable[[str], Awaitable[Any]],
    modo: str,
    recorte: str,
    max_resultados: int | None,
    cadastro_hosts: tuple[str, ...] | list[str],
    fontes: str = "qualquer",
    nomes: tuple[str, ...] = (),
    tema: str = "",
) -> dict:
    def _teto() -> dict:
        diario.trace(f"teto de {aj.fontes_max} fontes atingido; `{consulta}` sem leitura")
        return {"resultados": [], "nota": f"teto de {aj.fontes_max} fontes desta pesquisa atingido"}

    inicio = time.monotonic()
    prazo = float(getattr(aj, "subconsulta_prazo_s", 0) or 0)
    if aj.fontes_max - diario.fontes_entregues() - coord.reservadas <= 0:
        return _teto()
    # O SDK busca a pergunta original para planejar e de novo como subconsulta.
    # Na 2ª vez as melhores já foram entregues: ele lia 3 páginas piores e tirava
    # vaga das outras subconsultas (smoke da F3, 01/12).
    chave = " ".join(consulta.lower().split())
    if any(" ".join(str(f.get("consulta") or "").lower().split()) == chave for f in diario.fontes()):
        diario.trace(f"`{consulta}` já foi buscada nesta pesquisa; sem leitura nova")
        return {"resultados": [], "nota": "consulta repetida nesta pesquisa"}

    # A busca (rede) fica fora da trava: as subconsultas seguem em paralelo.
    noticias = recorte == "noticias"
    ja_vistas = len(diario.urls_entregues()) + len(coord.em_uso)
    pedir = max(1, int(max_resultados or aj.resultados_por_subconsulta))
    # Subconsultas da mesma pesquisa se sobrepõem: pedir só "quer × 3" podia
    # trazer apenas fontes já entregues e a subconsulta voltava vazia.
    busca = await _pesquisar(
        coord, executor, consulta, aj=aj, diario=diario,
        recency="day" if noticias else "any",
        category="news" if noticias else "general",
        n=min(10, pedir * 3 + ja_vistas),
    )
    extra = await _busca_da_exigencia(executor, consulta, fontes=fontes, nomes=nomes, aj=aj, noticias=noticias,
                                      n=min(10, pedir * 3 + ja_vistas), diario=diario, coord=coord, tema=tema)
    hosts_oficiais = (
        tuple(h for h in diario.oficiais().values() if h) if fontes in ("oficiais", "referencia") else ()
    )
    # Os nomes da SUBCONSULTA só valem quando o tema não tem nome forte: "Atos de
    # Navegação" abria a porta para a Bíblia (diário eddb6990).
    ancoras = preferencia.ancoras_do_tema(tema) or preferencia.ancoras_do_tema(consulta)
    if busca.get("error"):
        if not extra:
            diario.trace(f"busca `{consulta}` falhou: {busca.get('message') or busca['error']}")
            diario.registrar_consulta(consulta, 0, falhou=busca.get("error") == "all_backends_failed")
            return {"resultados": [], "nota": busca.get("message") or busca["error"]}
        busca = {"results": [], "backend": None}

    # Escolha e reserva sob a trava: vaga e URL de uma subconsulta não servem a outra.
    async with coord.trava:
        restantes = aj.fontes_max - diario.fontes_entregues() - coord.reservadas
        if restantes <= 0:
            return _teto()
        quer = min(pedir, restantes)
        fora = diario.urls_entregues() | coord.em_uso | diario.urls_que_falharam()
        paginas_fora = {preferencia.chave_de_pagina(u) for u in diario.urls_entregues() | coord.em_uso}
        candidatos: list[dict] = []
        vistos: set[str] = set()
        # A busca da exigência vem antes: entre as preferidas, a ordem dela manda.
        for posicao, r in enumerate([*extra, *(busca.get("results") or [])], start=1):
            url = str(r.get("url") or "")
            c = url_canonica(url)
            if not url or c in fora or c in vistos:
                continue
            pagina_k = preferencia.chave_de_pagina(url)
            if pagina_k in paginas_fora:
                continue  # a mesma página em outra versão já entrou
            paginas_fora.add(pagina_k)
            do_cadastro = _do_cadastro(host(url), cadastro_hosts)
            if modo == "cadastro" and not do_cadastro:
                continue
            vistos.add(c)
            candidatos.append({
                **r, "_cadastro": do_cadastro, "_posicao": posicao, "_canon": c,
                # De onde veio: a busca comum e a busca a mais se misturam aqui, e o
                # diário gravava o backend da comum para todas (revisão do E2E 054d0f32).
                "_origem": r.get("_origem") or f"busca ({busca.get('backend') or '?'})",
                "_tema": preferencia.sobre_o_tema(r, ancoras),
                # Preferida = da origem exigida E sobre o assunto (preferencia.preferida_aqui).
                "_preferida": preferencia.preferida_aqui(r, fontes, nomes, hosts_oficiais, consulta, ancoras),
            })
        # A ordem da busca é a relevância e fica. Só passam na frente (sort estável:
        # entre eles, a ordem da busca continua) o cadastro no modo misto e a fonte
        # que o pedido exigiu (oficial, acadêmica).
        if modo == "cadastro_e_web":
            candidatos.sort(key=lambda r: 0 if r["_cadastro"] else 1)
        if fontes != "qualquer":
            candidatos.sort(key=lambda r: 0 if r["_preferida"] else 1)
        # Da busca na Wikipédia só fica o que passa na frente. O resto ("Idade Moderna",
        # "América Anglo-Saxônica" para uma subconsulta sobre carvão, E2E 5d9e9a05) vinha
        # antes da busca comum e gastava vaga com artigo tangencial.
        candidatos = [r for r in candidatos if r["_preferida"] or r["_origem"] != _ORIGEM_WIKIPEDIA]
        # Fora do tema não é lido, nem para completar a cota (E2E a559ad4b).
        descartadas = [r for r in candidatos if not r["_tema"]]
        candidatos = [r for r in candidatos if r["_tema"]]
        fora_do_tema = len(descartadas)
        for r in descartadas:
            diario.registrar_fora_do_tema(r, consulta)
        # Site de lição pronta, slide de aluno e cursinho também não: ocupavam a cota
        # quando a busca não trazia referência (régua P2.c5). Isentos: o cadastro, o
        # site oficial do tema e o pedido que pede esse tipo de site.
        ruido = 0
        hosts_ruido = tuple(getattr(aj, "ruido_hosts", ()) or ())
        if hosts_ruido and not preferencia.ruido_liberado(
            getattr(aj, "ruido_liberado_por", ()) or (), tema, consulta, " ".join(nomes)
        ):
            lixo = [
                r for r in candidatos
                if preferencia.e_ruido(r["url"], hosts_ruido)
                and not r["_cadastro"] and not (r["_preferida"] and fontes != "qualquer")
            ]
            if lixo:
                ids = {id(r) for r in lixo}
                candidatos = [r for r in candidatos if id(r) not in ids]
                ruido = len(lixo)
                for r in lixo:
                    diario.registrar_fora_do_tema(r, consulta, motivo="site de lição/cursinho")
        # Tema sem site próprio (nenhum oficial achado) e com referência entre os
        # candidatos: lê só a referência e as páginas sobre o tema inteiro.
        fora_da_referencia = 0
        if fontes == "referencia" and not hosts_oficiais and getattr(aj, "referencia_estrita", False):
            candidatos, sai = preferencia.so_referencia(candidatos, ancoras)
            fora_da_referencia = len(sai)
            for r in sai:
                diario.registrar_fora_do_tema(r, consulta, motivo="fora da referência")
        # Lê com folga (o dobro) porque parte das páginas falha.
        candidatos = candidatos[: quer * 2]
        coord.reservadas += quer
        reservadas_aqui = {r["_canon"] for r in candidatos}
        coord.em_uso |= reservadas_aqui

    try:
        sem = asyncio.Semaphore(_LEITURAS_EM_PARALELO)

        async def ler_um(r: dict) -> tuple[dict, Any]:
            async with sem:
                try:
                    return r, await ler(r["url"])
                except Exception as exc:  # noqa: BLE001 — uma fonte ruim não derruba a subconsulta
                    return r, exc

        tarefas = [asyncio.create_task(ler_um(r)) for r in candidatos]
        abandonadas = 0
        if tarefas:
            restante = max(1.0, prazo - (time.monotonic() - inicio)) if prazo else None
            prontas, pendentes = await asyncio.wait(tarefas, timeout=restante)
            for t in pendentes:
                t.cancel()
            await asyncio.gather(*pendentes, return_exceptions=True)
            abandonadas = len(pendentes)
            if abandonadas:
                diario.trace(f"`{consulta}`: prazo de {prazo:g} s da subconsulta; {abandonadas} leitura(s) abandonada(s)")
        lidas = [t.result() for t in tarefas if not t.cancelled() and t.done()]

        resultados: list[dict] = []
        async with coord.trava:
            entregues = diario.urls_entregues()
            finais: set[str] = set()
            for r, leitura in lidas:
                pagina = getattr(leitura, "pagina", None)
                status = getattr(getattr(leitura, "veredito", None), "status", "falhou")
                if pagina is None or status == "falhou":
                    motivo = str(getattr(getattr(leitura, "veredito", None), "motivo", leitura))
                    diario.registrar_falha(r["url"], motivo)
                    diario.trace(f"não abriu {r['url']}: {motivo[:160]}")
                    continue
                if len(resultados) >= quer:
                    continue  # leu a mais por folga; fica para outra subconsulta
                final = url_canonica(pagina.url or r["url"])
                if final in entregues or final in finais:
                    # Duas URLs da busca que levam à mesma página (redirect, versão de
                    # idioma): o aceite da F2 entregou a mesma da AWS duas vezes e o
                    # diário passou do teto de fontes.
                    diario.trace(f"{r['url']} é a mesma página que {pagina.url}; ficou de fora")
                    continue
                minimo = int(getattr(aj, "leitura_min_palavras", 0) or 0)
                conteudo = _leitura.palavras_de_conteudo(pagina.text or "")
                if conteudo < minimo:
                    # Índice, menu, página de tags: "completo" para a via, vazio para
                    # quem redige (kafka.apache.org/43/ no E2E d678d01f).
                    motivo = f"só navegação ({conteudo} palavras de texto corrido, mínimo {minimo})"
                    diario.registrar_falha(r["url"], motivo)
                    diario.trace(f"{r['url']} ficou de fora: {motivo}")
                    continue
                finais.add(final)
                # O trecho que interessa à subconsulta, não o começo da página (que
                # na documentação oficial é o menu e a introdução).
                texto = _leitura.trecho_relevante(pagina.text or "", consulta, aj.leitura_max_chars)
                item = {
                    "url": pagina.url or r["url"],
                    "raw_content": texto,
                    "title": pagina.title or r.get("title") or "",
                    "published_at": r.get("published_at"),
                    "via": getattr(leitura, "via", ""),
                    "veredito": status,
                    "fonte": r.get("source"),
                }
                sha = hashlib.sha256(texto.encode("utf-8")).hexdigest()
                diario.guardar_texto(sha, texto)
                diario.registrar_fonte({
                    "url": item["url"],
                    "url_busca": r["url"],
                    "title": item["title"],
                    "published_at": item["published_at"],
                    "via": item["via"],
                    "veredito": status,
                    "chars": len(texto),
                    "sha256": sha,
                    "consulta": consulta,
                    "backend": busca.get("backend"),
                    "origem": r["_origem"],
                    "cadastro": r["_cadastro"],
                    "preferida": r["_preferida"],
                    "sobre_o_tema": r["_tema"],
                    "trecho_busca": str(r.get("snippet") or "")[:300],
                    "tier": tier_for(item["url"]),
                    "posicao_na_busca": r["_posicao"],
                })
                resultados.append(item)
    finally:
        async with coord.trava:
            coord.reservadas -= quer
            coord.em_uso -= reservadas_aqui

    # Teto e consulta repetida saem antes: ali não faltou fonte, faltou vaga.
    # Sem fonte porque o prazo venceu no meio das leituras não é "não achei".
    diario.registrar_consulta(consulta, len(resultados), falhou=not resultados and abandonadas > 0)
    preferidas = sum(1 for r in candidatos if r["_preferida"])
    diario.trace(
        f"`{consulta}` ({modo}, {recorte}) → {len(resultados)} fonte(s) de {len(candidatos)} "
        f"candidata(s) pelo {busca.get('backend')}"
        + (f"; {preferidas} candidata(s) {fontes}" if fontes != "qualquer" else "")
        + (f"; {time.monotonic() - inicio:.0f} s" if prazo else "")
        + (f"; {fora_do_tema} fora do tema descartada(s) ({', '.join(ancoras[:4])})" if fora_do_tema else "")
        + (f"; {ruido} site(s) de lição/cursinho descartado(s)" if ruido else "")
        + (f"; {fora_da_referencia} fora da referência descartada(s)" if fora_da_referencia else "")
        + (f"; antes: {busca['fallback']}" if busca.get("fallback") else "")
    )
    return {"resultados": resultados, "backend": busca.get("backend")}


async def _busca_da_exigencia(
    executor: Any, consulta: str, *, fontes: str, nomes: tuple[str, ...], aj: Any, noticias: bool, n: int,
    diario: Diario, coord: _Coordenacao, tema: str = "",
) -> list[dict]:
    """A busca a mais que a exigência pede. ``[]`` sem exigência ou se falhar."""
    recency = "day" if noticias else "any"
    if fontes == "academicas":
        rs = await _buscar_quieto(executor, consulta, recency=recency, categoria="science", n=n,
                                  diario=diario, rotulo="acadêmicas", coord=coord, aj=aj) or []
        return [{**r, "_origem": "busca acadêmica"} for r in rs]
    if fontes not in ("oficiais", "referencia"):
        return []
    leve = fontes == "referencia"
    hosts = (await _sites_oficiais(executor, nomes, aj=aj, diario=diario, coord=coord, leve=leve))[: aj.oficiais_sites_max]
    if not hosts:
        if leve and getattr(aj, "referencia_busca_extra", False):
            return await _busca_de_referencia(consulta, tema=tema, diario=diario, aj=aj)
        return []
    if leve:
        # Uma busca a mais por subconsulta, não uma por site. O site do nome que a
        # subconsulta cita ("RabbitMQ streams" → rabbitmq.com); citando vários ou
        # nenhum, revezando, para uma comparação cobrir os dois projetos. A vez
        # conta as subconsultas do diário (a coordenação some entre chamadas).
        tokens = set(re.findall(r"[a-z0-9+#]+", preferencia._ascii(consulta)))
        host_de = {n: h for n, h in diario.oficiais().items() if h}
        citados = [host_de[n] for n in nomes if n in tokens and n in host_de]
        pool = [h for h in hosts if h in citados] or hosts
        hosts = [pool[(diario.numero_de_consultas() + coord.vez) % len(pool)]]
        coord.vez += 1
    # Palavras-chave curtas, não a frase: `site:postgresql.org <frase em português>`
    # trazia CVE, ftp e e-mails de 2005; `site:postgresql.org PostgreSQL replication`
    # traz a documentação (E2E 8df0a18b, medido na VPS).
    termos = preferencia.palavras_chave(consulta, nomes) or [aj.oficiais_termo_padrao]
    nome_de = {h: n for n, h in diario.oficiais().items() if h}
    por_site = await asyncio.gather(*(
        _buscar_quieto(executor, f"site:{h} {nome_de.get(h, '')} {' '.join(termos)}".replace("  ", " "),
                       recency=recency, categoria="general", n=n, diario=diario, rotulo="oficiais",
                       coord=coord, aj=aj)
        for h in hosts
    ))
    # Só o que é mesmo do site (o operador `site:` vaza às vezes), intercalado: numa
    # comparação, as vagas oficiais não podem ir todas para o primeiro projeto.
    listas = [
        [{**r, "_origem": f"site:{h}"} for r in (rs or []) if _no_host(str(r.get("url") or ""), h)]
        for h, rs in zip(hosts, por_site)
    ]
    intercalada: list[dict] = []
    for i in range(max((len(x) for x in listas), default=0)):
        intercalada += [x[i] for x in listas if i < len(x)]
    return intercalada


async def _busca_de_referencia(
    consulta: str, *, tema: str, diario: Diario, aj: Any
) -> list[dict]:
    """Tema sem site próprio ("Revolução Industrial"): a busca comum vem de brainly e
    sites de vestibular (régua da F5, P2.c5). Busca na própria Wikipédia
    (``core/pesquisa/wikipedia.py``): o artigo do tema (nomes com acento) e o da
    subconsulta ("cercamentos" → "Cercamento"). Passam pelo mesmo filtro de tema."""
    from core.pesquisa import wikipedia

    wiki = str(getattr(aj, "referencia_wiki", "pt") or "pt")
    do_tema = preferencia.consulta_de_referencia(tema, consulta)
    pedidos = [wikipedia.buscar(do_tema, wiki=wiki, n=1)]
    if do_tema != consulta:
        pedidos.append(wikipedia.buscar(consulta, wiki=wiki, n=2))
    respostas = await asyncio.gather(*pedidos, return_exceptions=True)
    saida: list[dict] = []
    for texto, r in zip((do_tema, consulta), respostas):
        if isinstance(r, BaseException) or r is None:
            # O motivo (429, prazo, HTTP) e não "None": no E2E 054d0f32 o diário dizia
            # só "falhou: None" 8 vezes e não dava para saber por quê.
            diario.trace(f"busca na Wikipédia `{texto}` falhou: {r or 'sem resposta'}")
            continue
        diario.trace(f"Wikipédia `{texto}` → {', '.join(x['title'].split(' – ')[0] for x in r) or 'nada'}")
        saida += [{**x, "_origem": _ORIGEM_WIKIPEDIA} for x in r if x["url"] not in {y["url"] for y in saida}]
    return saida


def _no_host(url: str, alvo: str) -> bool:
    h = host(url)
    return h == alvo or h.endswith("." + alvo)


async def _pesquisar(coord: _Coordenacao, executor: Any, q: str, *, aj: Any, diario: Diario, **kw: Any) -> dict:
    """``executor.search`` pela fila da pesquisa, com nova tentativa quando nenhum
    backend respondeu. A espera entre as tentativas fica FORA da fila."""
    tentativas = 1 + max(0, int(getattr(aj, "buscas_retentativas", 0) or 0))
    espera = float(getattr(aj, "buscas_retentativa_s", 0) or 0)
    fila = coord.buscas or asyncio.Semaphore(1)
    resultado: dict = {}
    for tentativa in range(tentativas):
        async with fila:
            resultado = await executor.search(q, **kw)
        if resultado.get("error") != "all_backends_failed" or tentativa == tentativas - 1:
            return resultado
        diario.trace(f"busca `{q}`: nenhum backend respondeu; tento de novo em {espera:g} s")
        await asyncio.sleep(espera)
    return resultado


async def _buscar_quieto(
    executor: Any, q: str, *, recency: str, categoria: str, n: int, diario: Diario, rotulo: str,
    coord: _Coordenacao, aj: Any,
) -> list[dict] | None:
    """Os resultados; ``None`` quando a BUSCA falhou (diferente de "não veio nada")."""
    try:
        r = await _pesquisar(coord, executor, q, aj=aj, diario=diario, recency=recency, category=categoria, n=n)
    except Exception as e:  # noqa: BLE001 — a busca normal ainda vale
        diario.trace(f"busca de fontes {rotulo} `{q}` quebrou: {e}")
        return None
    if r.get("error"):
        diario.trace(f"busca de fontes {rotulo} `{q}` falhou: {r.get('message') or r['error']}")
        return None
    return list(r.get("results") or [])


async def _sites_oficiais(
    executor: Any, nomes: tuple[str, ...], *, aj: Any, diario: Diario, coord: _Coordenacao, leve: bool = False
) -> list[str]:
    """Host oficial de cada nome do tema, descoberto UMA vez por pesquisa.

    Busca curta ("kafka official documentation") e fica o 1º resultado cujo rótulo
    principal é o nome. "apache official documentation" traz httpd.apache.org, de
    rótulo "httpd": não vira site oficial de uma pesquisa sobre Kafka.
    """
    async with coord.descoberta:
        conhecidos = diario.oficiais()
        for nome in [n for n in nomes[: aj.oficiais_nomes_max] if n not in conhecidos]:
            achado, alguma_respondeu = None, False
            # Mais de uma consulta: "couchbase official documentation" voltou sem o
            # site no E2E 9e247272 e a pesquisa ficou com 10 fontes do MongoDB e 1 do
            # Couchbase; minutos depois, a mesma consulta achava docs.couchbase.com.
            consultas = (f"{nome} {aj.oficiais_consulta_extra}".strip(), f"{nome} docs", nome)
            # Sem exigência (modo referência), 1 busca por nome: tema sem site
            # ("revolução official documentation") não gasta 3.
            for q in consultas[:1] if leve else consultas:
                rs = await _buscar_quieto(executor, q, recency="any", categoria="general", n=6,
                                          diario=diario, rotulo="oficiais", coord=coord, aj=aj)
                if rs is None:
                    continue
                alguma_respondeu = True
                achado = next(
                    (preferencia.host_do_nome(str(r["url"]), nome) for r in rs
                     if r.get("url") and preferencia.rotulo_principal(str(r["url"])) == nome),
                    None,
                )
                if achado:
                    break
            if not alguma_respondeu:
                # A busca caiu: não é "não existe". A próxima subconsulta tenta de novo.
                diario.trace(f"site oficial de `{nome}`: busca fora do ar, tento na próxima subconsulta")
                continue
            diario.registrar_oficial(nome, achado)
            diario.trace(f"site oficial de `{nome}`: {achado or 'não achei'}")
        hosts: list[str] = []
        for h in diario.oficiais().values():
            if h and h not in hosts:
                hosts.append(h)
        return hosts


async def fontes_do_cadastro(db: Any, user_id: Any) -> list[dict]:
    """Linhas do cadastro de notícias (``fontes_noticias``) do usuário; ``[]`` sem cadastro."""
    from core.datasets.registry import DatasetRegistry
    from core.datasets.service import DatasetService

    registry = DatasetRegistry(db=db)
    ds = await registry.get("fontes_noticias", user_id=user_id)
    if ds is None:
        return []
    return list((await DatasetService(db=db, registry=registry).list_rows(ds, user_id=user_id, limite=200))["linhas"])


async def hosts_do_cadastro(db: Any, user_id: Any) -> list[str]:
    """Hosts do cadastro de notícias (``fontes_noticias``) do usuário; ``[]`` sem cadastro.

    Usado pela rota interna (modo ``cadastro``) e pela tool ``web_pesquisa``, que
    recusa ``escopo=fontes_cadastradas`` na hora quando não há cadastro, em vez de
    abrir um job que só pode voltar vazio.
    """
    hosts = set()
    for linha in await fontes_do_cadastro(db, user_id):
        for campo in ("url", "feed_url"):
            valor = str(linha.get(campo) or "")
            if valor.startswith("http"):
                hosts.add(host(valor))
    return sorted(h for h in hosts if h)
