"""Runner de jobs ``kind="noticias"`` — gera, grava e (se pedido) entrega o resumo.

docs/noticias-plan.md §9.4. Fluxo: fontes devidas → manchetes → matérias pela
escada de vias → resumo por categoria (LLM sem tools) → áudio de até 5 min →
`resumos_noticias` + marcação das fontes. A agenda roda calada; o pedido do chat
entrega o texto LITERAL (sem o redator do dispatcher) com o cartão do áudio.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from db.models.agent_job import AgentJob
from shared import Message, MessageRole

logger = logging.getLogger(__name__)

DEFAULT_PROVIDER = "openrouter"
DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash@fireworks"
_LLM_TIMEOUT_S = 180
_VINHETAS = {"tecnologia": "Em tecnologia.", "ia": "Em inteligência artificial.", "politica": "Em política."}
_MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
          "setembro", "outubro", "novembro", "dezembro")


_DIAS = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")
_NOMES_FALADOS = {"tecnologia": "tecnologia", "ia": "inteligência artificial", "politica": "política"}


def _abertura(agora: datetime, categorias: list[str]) -> str:
    """Medido 22/11: "Resumo das notícias de 22 de novembro" fazia o TTS INVENTAR
    manchetes (fidelidade 0,06–0,20 em 6 tentativas); "Esta é a sua edição de…"
    leu 1,0 em 3 de 3."""
    from core.noticias.resumo import FUSO

    local = agora.astimezone(FUSO)
    saudacao = "Bom dia" if local.hour < 12 else ("Boa tarde" if local.hour < 18 else "Boa noite")
    nomes = [_NOMES_FALADOS[c] for c in categorias if c in _NOMES_FALADOS]
    lista = ", ".join(nomes[:-1]) + (" e " if len(nomes) > 1 else "") + nomes[-1] if nomes else "notícias"
    return (f"{saudacao}. Esta é a sua edição de {_DIAS[local.weekday()]}, {local.day} de "
            f"{_MESES[local.month - 1]}, com {lista}.")


_FECHAMENTO = "Os links e a lista completa estão no texto do resumo."


def build_noticias_runner(
    *,
    db: Any,
    llm_router: Any,
    get_file_store: Callable[[], Any] = lambda: None,
    get_dataset_registry: Callable[[], Any] = lambda: None,
    openrouter_key: str | None = None,
    completar_factory: Callable[[], Awaitable[Callable[[str, str, int], Awaitable[str]]]] | None = None,
) -> Callable[[AgentJob], Awaitable[dict]]:
    """Fecha as dependências e devolve ``run(job) -> dict``.

    ``completar_factory`` troca o LLM do resumo (testes); o padrão é o slot
    ``document_reader`` do painel, resolvido a cada job.
    """

    async def _completar_factory() -> Callable[[str, str, int], Awaitable[str]]:
        from modules.model_config import get_model_config

        cfg = await get_model_config(
            db, "document_reader", fallback_provider=DEFAULT_PROVIDER, fallback_model=DEFAULT_MODEL
        )
        try:
            provider = llm_router.get_provider(cfg["provider"])
            modelo = cfg.get("model")
        except Exception as exc:  # noqa: BLE001
            logger.warning("[noticias] slot document_reader indisponível (%s) — usando o do cérebro", exc)
            brain = await get_model_config(db, "cognitive")
            provider, modelo = llm_router.get_provider(brain["provider"]), brain.get("model")

        async def completar(sistema: str, usuario: str, max_tokens: int) -> str:
            resp = await asyncio.wait_for(
                provider.complete(
                    messages=[
                        Message(role=MessageRole.SYSTEM, content=sistema),
                        Message(role=MessageRole.USER, content=usuario),
                    ],
                    model=modelo, temperature=0.2, max_tokens=max_tokens,
                    disable_thinking=True, response_format={"type": "json_object"},
                ),
                timeout=_LLM_TIMEOUT_S,
            )
            return resp.get_content() or ""

        return completar

    async def run(job: AgentJob) -> dict:
        from core.noticias.cadastros import CATEGORIAS, Cadastros, quando
        from shared.ajustes import ajustes

        spec = job.spec_json or {}
        if isinstance(spec.get("entrega"), dict):
            # Entrega do resumo GUARDADO (core/noticias/tool.py): nada a gerar, só
            # colar o texto literal e o cartão do áudio na conversa.
            entrega = spec["entrega"]
            texto = str(entrega.get("texto") or "")
            meta = {
                **(job.extra_metadata or {}), "texto_literal": texto,
                # O player é a entrega; o roteiro vem num cartão FECHADO (D6).
                "entrega": {
                    "conclusao": "Aqui está o resumo de notícias guardado, como foi gerado.",
                    "relatorio": texto, "relatorio_aberto": False,
                },
            }
            if entrega.get("arquivos"):
                meta["files"] = list(entrega["arquivos"])
            try:
                await db.update_agent_job(job.id, extra_metadata=meta)
            except Exception as exc:  # noqa: BLE001
                return {"status": "failed", "result_summary": f"Entrega do resumo falhou: {exc}"}
            return {"status": "completed", "result_summary": texto}
        categorias = [c for c in (spec.get("categorias") or CATEGORIAS) if c in CATEGORIAS] or list(CATEGORIAS)
        forcar = bool(spec.get("forcar"))
        origem = "agenda" if spec.get("origem") == "agenda" else "pedido"
        aj = ajustes().noticias
        agora = datetime.now(timezone.utc)
        execucao = str(job.id)

        async def progresso(nota: str) -> None:
            try:
                await db.update_agent_job(job.id, progress_note=nota[:500], heartbeat_at=datetime.utcnow())
            except Exception:  # noqa: BLE001 — observabilidade
                pass

        try:
            await db.update_agent_job(
                job.id, timeout_at=datetime.utcnow() + timedelta(seconds=aj.job_timeout_s),
                heartbeat_at=datetime.utcnow(), progress_note="Escolhendo as fontes",
            )
        except Exception:  # noqa: BLE001
            pass

        registry = get_dataset_registry()
        if registry is None or job.user_id is None:
            return {"status": "failed", "result_summary": "Cadastros indisponíveis (registry ou usuário ausente)."}
        cad = Cadastros(db=db, registry=registry, user_id=job.user_id)
        try:
            resultado = await asyncio.wait_for(
                _gerar(cad, categorias, forcar, origem, agora, execucao, aj, progresso, quando, job.user_id),
                timeout=aj.job_timeout_s,
            )
        except asyncio.TimeoutError:
            return {"status": "timeout", "result_summary": f"O resumo passou de {aj.job_timeout_s}s."}
        except Exception as exc:  # noqa: BLE001
            logger.exception("[noticias] job %s quebrou", job.id)
            return {"status": "failed", "result_summary": f"O resumo falhou: {exc}"}

        if origem == "agenda":
            return {"status": "completed", "result_summary": resultado["linha"], "notify_policy": "silent"}
        meta = {**(job.extra_metadata or {}), "texto_literal": resultado["texto"]}
        if resultado.get("conclusao"):
            # O balão abre com uma linha e o roteiro vem num cartão FECHADO (D6):
            # o player já é a entrega, e o texto inteiro (8,7 mil caracteres na
            # mediana de novembro) enchia a conversa.
            meta["entrega"] = {
                "conclusao": resultado["conclusao"], "relatorio": resultado["texto"],
                "relatorio_aberto": False,
            }
        if resultado["arquivos"]:
            meta["files"] = resultado["arquivos"]
        try:
            await db.update_agent_job(job.id, extra_metadata=meta)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[noticias] extra_metadata não gravou: %s", exc)
        return {"status": "completed", "result_summary": resultado["texto"]}

    async def _gerar(cad, categorias, forcar, origem, agora, execucao, aj, progresso, quando, user_id) -> dict:
        from core.noticias.coleta import coletar_fonte, deduplicar
        from core.noticias.resumo import Item, renderizar, resumir_categoria
        from modules.web_search.vias import MemoriaDeVias, ler_artigo

        fontes = await cad.fontes_devidas(categorias, forcar=forcar, agora=agora)
        if not fontes:
            msg = "Nenhuma fonte devida agora: todas foram lidas dentro do intervalo delas."
            return {"texto": msg, "linha": msg, "arquivos": []}

        await progresso(f"Lendo as manchetes de {len(fontes)} fontes")
        sem = asyncio.Semaphore(aj.paralelo_fontes)

        async def coleta(f: dict):
            horas = max(24, int(f.get("intervalo_horas") or 20))
            desde = quando(f.get("ultima_analise")) or (agora - timedelta(hours=horas))
            async with sem:
                return f, await coletar_fonte(
                    f, desde=desde, limite=aj.manchetes_por_fonte, hn_pontos_min=aj.hn_pontos_min,
                )

        coletas = await asyncio.gather(*(coleta(f) for f in fontes))
        erros = {f["id"]: erro for f, (_, erro) in coletas if erro}
        via_da_fonte = {f["id"]: (f.get("acesso_via") or "auto") for f in fontes}

        memoria = MemoriaDeVias(db)
        travas: dict[str, asyncio.Semaphore] = {}
        melhor_leitura: dict[str, tuple[str, str]] = {}
        topicos_por_cat: dict[str, list] = {}
        itens_por_cat: dict[str, list] = {}
        falhas: list[str] = [f"{f['nome']}: {erros[f['id']]}" for f, _ in coletas if f["id"] in erros]

        for categoria in categorias:
            manchetes = deduplicar([m for f, (ms, _) in coletas if f["categoria"] == categoria for m in ms])
            if not manchetes:
                # Nada novo desde a última leitura: a categoria ainda ganha a linha
                # dela ("nada novo"), senão a edição do dia não sai e o "me fala o
                # resumo" não acha o que entregar.
                topicos_por_cat[categoria] = []
                itens_por_cat[categoria] = []
                continue
            ordenadas = sorted(
                manchetes, key=lambda m: (m.publicado_em is None, -(m.publicado_em or agora).timestamp())
            )
            # Corpos: as mais novas, uma por fonte na 1ª passada, sem as "só manchete".
            escolhidas, vistas = [], set()
            for passada in (1, 2):
                for m in ordenadas:
                    if len(escolhidas) >= aj.corpos_por_categoria:
                        break
                    if m in escolhidas or via_da_fonte.get(m.fonte_id) == "so_manchete":
                        continue
                    if passada == 1 and m.fonte_id in vistas:
                        continue
                    escolhidas.append(m)
                    vistas.add(m.fonte_id)

            await progresso(f"{categoria}: lendo {len(escolhidas)} matérias")
            from urllib.parse import urlparse

            async def ler(m):
                host = (urlparse(m.url).hostname or "").lower()
                trava = travas.setdefault(host, asyncio.Semaphore(1))
                via = via_da_fonte.get(m.fonte_id)
                async with sem, trava:
                    return m, await ler_artigo(
                        m.url, override=None if via in (None, "", "auto") else via, memoria=memoria,
                    )

            leituras = dict((id(m), l) for m, l in await asyncio.gather(*(ler(m) for m in escolhidas)))
            itens = []
            for m in ordenadas:
                l = leituras.get(id(m))
                if l is None:
                    itens.append(Item(m))
                    continue
                corpo = l.pagina.text if (l.pagina is not None and l.veredito.status != "falhou") else ""
                itens.append(Item(m, corpo=corpo, leitura=l.veredito.status, via=l.via))
                atual = melhor_leitura.get(m.fonte_id)
                if atual is None or l.veredito.status == "completo":
                    melhor_leitura[m.fonte_id] = (l.via, l.veredito.status)

            await progresso(f"{categoria}: resumindo {len(itens)} itens")
            try:
                completar = await (completar_factory or _completar_factory)()
                topicos_por_cat[categoria] = await resumir_categoria(completar, categoria, itens, agora, aj)
                itens_por_cat[categoria] = itens
            except Exception as exc:  # noqa: BLE001 — uma categoria não derruba as outras
                logger.warning("[noticias] resumo de %s falhou: %s", categoria, exc)
                falhas.append(f"resumo de {categoria}: {exc}")

        textos = {c: renderizar(c, t, agora) for c, t in topicos_por_cat.items()}

        # ── áudio ────────────────────────────────────────────────────────
        audio = await _audio(topicos_por_cat, agora, aj, falhas, progresso, user_id)

        # ── gravar ───────────────────────────────────────────────────────
        await progresso("Gravando o resumo")
        arquivos: list[dict] = []
        fontes_lidas = len([f for f, _ in coletas if f["id"] not in erros])
        base = {"gerado_em": agora.isoformat(), "execucao": execucao, "origem": origem,
                "fontes_lidas": fontes_lidas, "fontes_falharam": "\n".join(falhas)}
        for c, topicos in topicos_por_cat.items():
            itens_json = [
                {"fonte": it.manchete.fonte_nome, "titulo": it.manchete.titulo, "url": it.manchete.url,
                 "publicado_em": it.manchete.publicado_em.isoformat() if it.manchete.publicado_em else None,
                 "via": it.via, "completude": it.leitura}
                for it in itens_por_cat.get(c, [])
            ]
            campos = {**base, "categoria": c, "resumo": textos[c], "itens": itens_json}
            info = (audio or {}).get(c)
            if info:
                campos.update(info["campos"])
                arquivos.append(info["arquivo"])
            await cad.gravar_resumo(campos)

        # Edição = a execução cobriu as 3 categorias (a da agenda sempre cobre),
        # mesmo que uma delas não tenha tido nada novo.
        completa = set(categorias) == {"tecnologia", "ia", "politica"} and bool(topicos_por_cat)
        texto_total = "\n\n".join(textos[c] for c in categorias if c in textos) or "Nada novo nas fontes."
        if completa:
            campos = {**base, "categoria": "edicao", "resumo": texto_total, "itens": []}
            info = (audio or {}).get("edicao")
            if info:
                campos.update(info["campos"])
            await cad.gravar_resumo(campos)
        arquivo_entrega = []
        if audio and completa and audio.get("edicao"):
            arquivo_entrega = [audio["edicao"]["arquivo"]]
        elif arquivos:
            arquivo_entrega = arquivos

        for f, _ in coletas:
            campos = {"ultima_falha": erros.get(f["id"], "")[:300]}
            if f["id"] not in erros:
                campos["ultima_analise"] = agora.isoformat()
            lida = melhor_leitura.get(f["id"])
            if lida:
                campos["acesso_aprendido"] = f"{lida[0]} · {lida[1]} · {agora:%d/%m}"
            try:
                await cad.marcar_fonte(f["id"], campos)
            except Exception as exc:  # noqa: BLE001
                logger.warning("[noticias] não marcou a fonte %s: %s", f.get("nome"), exc)

        n_topicos = sum(len(t) for t in topicos_por_cat.values())
        segundos = round((audio or {}).get("_segundos", 0))
        linha = f"{fontes_lidas} fontes, {n_topicos} tópicos, áudio de {segundos}s" + (
            f", {len(falhas)} falha(s)" if falhas else "")
        conclusao = f"Seu resumo de notícias está pronto: {n_topicos} tópico(s)" + (
            f", com áudio de {max(1, round(segundos / 60))} min" if segundos else "") + "."
        return {"texto": texto_total, "linha": linha, "arquivos": arquivo_entrega, "conclusao": conclusao}

    async def _audio(topicos_por_cat, agora, aj, falhas, progresso, user_id) -> dict | None:
        from core.noticias.audio import ErroHttpTts, Fala, falar, montar, pcm_para_audio

        store = get_file_store()
        if not openrouter_key or store is None or not topicos_por_cat:
            if topicos_por_cat:
                falhas.append("áudio: sem chave do OpenRouter ou sem catálogo de arquivos")
            return None
        tts = aj.tts
        await progresso("Gravando o áudio")
        sem = asyncio.Semaphore(tts.paralelo)
        fila_interrompida = False
        trechos_ignorados = 0

        async def uma(texto: str) -> Fala:
            nonlocal fila_interrompida, trechos_ignorados
            async with sem:
                if fila_interrompida:
                    trechos_ignorados += 1
                    return Fala(texto)
                try:
                    return await falar(texto, api_key=openrouter_key, aj=tts)
                except Exception as exc:  # noqa: BLE001 — trecho que falha fica de fora
                    if isinstance(exc, ErroHttpTts) and exc.status in (402, 429):
                        fila_interrompida = True
                    falhas.append(f"áudio de '{texto[:40]}…': {exc}")
                    return Fala(texto)

        # A vinheta vai COLADA no 1º tópico da categoria: sozinha ("Em política.")
        # ela virou convite e o modelo improvisou (fidelidade 0,06, 22/11). O
        # lugar de vinheta avulsa em `audio.montar` fica com uma Fala vazia.
        pedidos: list[tuple[str, int, str]] = []
        for c, topicos in topicos_por_cat.items():
            if not topicos:
                continue
            pedidos += [
                (c, i + 1, (f"{_VINHETAS.get(c, c)} {t.falado}" if i == 0 else t.falado))
                for i, t in enumerate(topicos)
            ]
        cats = [c for c in topicos_por_cat if topicos_por_cat[c]]
        abertura_t, fechamento_t = _abertura(agora, cats), _FECHAMENTO
        # Prioriza as notícias se o limite do provedor interromper a fila.
        falas = await asyncio.gather(*(uma(t) for _, _, t in pedidos), uma(abertura_t), uma(fechamento_t))
        resto, abertura, fechamento = falas[:-2], falas[-2], falas[-1]
        if trechos_ignorados:
            falhas.append(f"áudio: fila interrompida pelo limite do provedor ({trechos_ignorados} trecho(s) pendente(s))")
        infieis = [f.texto[:50] for f in falas if f.pcm and not f.fiel]
        if infieis:
            # Fora do áudio (ver `audio.montar`); o tópico continua no texto.
            falhas.append(f"áudio: {len(infieis)} trecho(s) não lido(s) fielmente ficaram de fora: "
                          + " / ".join(infieis))
        if not any(f.pcm and f.fiel for f in resto):
            falhas.append("áudio: nenhum tópico foi gravado fielmente — resumo sem áudio")
            return None
        blocos: dict[str, list[Fala]] = {}
        # Rótulo de cada fala para a faixa (§15.5): por identidade, porque a
        # montagem devolve as próprias `Fala`s na ordem do áudio.
        rotulo: dict[int, tuple[str, str]] = {id(abertura): ("abertura", "Abertura"),
                                              id(fechamento): ("fechamento", "Fechamento")}
        for (c, i, _t), f in zip(pedidos, resto):
            blocos.setdefault(c, [Fala(_VINHETAS.get(c, c))]).append(f)
            rotulo[id(f)] = (c, topicos_por_cat[c][i - 1].titulo)
        mont = montar(blocos, abertura, fechamento, tts)

        from core.noticias.resumo import FUSO

        carimbo = agora.astimezone(FUSO).strftime("%Y-%m-%d-%Hh%M")
        saida: dict[str, Any] = {"_segundos": mont.segundos}

        async def guardar(chave: str, pcm: bytes, textos: list[str], falas_usadas: list[Fala]) -> None:
            dados, mime, ext = await pcm_para_audio(pcm, kbps=tts.mp3_kbps)
            entrada = await store.ingest_bytes(
                dados, name=f"noticias-{chave}-{carimbo}.{ext}", origin="job", mime=mime,
                user_id=user_id, retention="temp",
            )
            saida[chave] = {
                "campos": {
                    "audio": str(entrada.id),
                    "audio_segundos": round(len(pcm) / 48_000),
                    "audio_fiel": all(f.fiel for f in falas_usadas if f.pcm),  # só entram fiéis
                    "roteiro_falado": " ".join(textos),
                },
                "arquivo": {"file_id": str(entrada.id), "name": entrada.name,
                            "size_bytes": getattr(entrada, "size_bytes", None)},
            }

        for c, pcm in mont.pcm_por_categoria.items():
            usadas = [blocos[c][0]] + [blocos[c][i] for i in mont.incluidos[c]]
            await guardar(c, pcm, mont.roteiro[c], usadas)
        if len(mont.pcm_por_categoria) > 0:
            textos = [f.texto for f in mont.falas_incluidas]
            await guardar("edicao", mont.pcm_edicao, textos, mont.falas_incluidas)
            faixas = await _faixas(mont.falas_incluidas, rotulo, carimbo, tts, store, user_id, falhas)
            saida["edicao"]["campos"]["faixas"] = faixas
            for c in mont.pcm_por_categoria:
                saida[c]["campos"]["faixas"] = [
                    {**x, "ordem": k} for k, x in enumerate((x for x in faixas if x["categoria"] == c), 1)
                ]
        return saida

    async def _faixas(falas, rotulo, carimbo, tts, store, user_id, falhas) -> list[dict]:
        """Uma faixa (mp3) por fala do áudio, na ordem da edição (§15.5).

        A vinheta da categoria já vai colada na 1ª notícia dela. Faixa que
        falha ao gravar fica fora da lista; o áudio inteiro continua valendo.
        """
        from core.noticias.audio import pcm_para_audio

        faixas: list[dict] = []
        por_cat: dict[str, int] = {}
        for f in falas:
            c, titulo = rotulo.get(id(f), ("", f.texto[:80]))
            por_cat[c] = por_cat.get(c, 0) + 1
            try:
                dados, mime, ext = await pcm_para_audio(f.pcm, kbps=tts.mp3_kbps)
                entrada = await store.ingest_bytes(
                    dados, name=f"noticias-{c}-{por_cat[c]:02d}-{carimbo}.{ext}", origin="job",
                    mime=mime, user_id=user_id, retention="temp",
                )
            except Exception as exc:  # noqa: BLE001
                falhas.append(f"faixa de '{titulo[:40]}': {exc}")
                continue
            faixas.append({"ordem": len(faixas) + 1, "categoria": c, "titulo": titulo,
                           "file_id": str(entrada.id), "segundos": round(f.segundos, 1)})
        return faixas

    return run
