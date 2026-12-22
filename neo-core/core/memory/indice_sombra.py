"""Executa e descreve a leitura do índice fora do caminho da resposta."""

import re
import time
from typing import Any
from uuid import UUID

from core.memory.indice import IndiceDeContextoService
from core.memory.rota_indice import RotaIndice, fundir_por_mensagem, proximo_anel, rota_indice
from shared.ajustes import IndiceDeContexto
from shared.types import RotuloIndice


def tem_fonte_indexada(rota: RotaIndice, config: IndiceDeContexto) -> bool:
    return "conversas" in rota.fontes or (
        "arquivos" in rota.fontes and (config.leituras or config.arquivos)
    )


def termos_encontrados(texto: str, termos: tuple[str, ...]) -> set[str]:
    return {
        termo for termo in termos
        if re.search(r"(?<!\w)" + re.escape(termo) + r"(?!\w)", texto, re.IGNORECASE)
    }


async def buscar_em_sombra(
    indice: IndiceDeContextoService,
    *,
    original: str,
    rotulo: RotuloIndice | None,
    dono: UUID,
    sessao: UUID,
    config: IndiceDeContexto,
    mensagem_id: UUID | None = None,
    chat_vazio: bool = False,
) -> dict[str, Any]:
    """O que a busca nova entregaria para o pedido, para o diário. Não muda a resposta.

    ``chat_vazio``: a sessão não tem mensagem anterior nem anexo (ver ``rota_indice``).
    """
    if dono not in config.contas:
        return {"status": "conta_nao_autorizada"}
    if rotulo is None:
        return {"status": "sem_rotulo"}
    rota = rota_indice(
        original, rotulo, fuso=config.fuso_preenchimento,
        n3_habilitado=config.busca_sombra_n3, max_variantes=config.busca_sombra_variantes,
        chat_vazio=chat_vazio,
    )
    saida: dict[str, Any] = {
        "nivel": rotulo.nivel, "passado": rotulo.passado, "fontes": list(rotulo.fontes),
        "chat_vazio": chat_vazio,
    }
    if rota is None:
        return {**saida, "status": "sem_busca"}
    if rota.correcoes:
        saida["correcoes"] = list(rota.correcoes)
    if not tem_fonte_indexada(rota, config):
        return {**saida, "status": "pedido_de_arquivo" if "arquivos" in rota.fontes else "so_pks"}

    resultados, busca = await buscar_na_rota(
        indice, rota, dono=dono, sessao=sessao, config=config,
        limite=config.busca_sombra_limite, mensagem_id=mensagem_id,
    )
    return {
        **saida, **busca,
        "selecionados": [
            {"mensagem": str(r["mensagem_id"]), "sessao": str(r["session_id"]) if r["session_id"] else None,
             "posicao": r["posicao"],
             **({"arquivo": str(r["arquivo_id"])} if r.get("origem") == "conteudo_arquivo" else {})}
            for r in resultados[:config.busca_sombra_limite]
        ],
    }


async def buscar_na_rota(
    indice: IndiceDeContextoService,
    rota: RotaIndice,
    *,
    dono: UUID,
    sessao: UUID,
    config: IndiceDeContexto,
    limite: int,
    mensagem_id: UUID | None = None,
    cache_vetores: dict[str, list[float]] | None = None,
    registrar_consulta: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Executa os anéis autorizados pela rota e devolve candidatos e métricas."""
    inicio = time.monotonic()
    saida: dict[str, Any] = {}
    cache = {} if cache_vetores is None else cache_vetores
    faltantes = [consulta for consulta in rota.consultas if consulta not in cache]
    inicio_embedding = time.monotonic()
    if faltantes:
        try:
            vetores = await indice.embeddings_de_busca(faltantes, dono, config)
            cache.update(zip(faltantes, vetores))
        except Exception as exc:
            saida["erro_embedding"] = type(exc).__name__
    saida["embedding_ms"] = round((time.monotonic() - inicio_embedding) * 1000, 1)

    async def anel(*, atual: bool) -> list[dict[str, Any]]:
        conversas = "conversas" in rota.fontes
        ler = atual and config.leituras
        catalogo = atual and config.arquivos and "arquivos" in rota.fontes
        filtros = {
            "sessao": sessao if atual else None,
            "exceto_sessao": None if atual else sessao,
            "limite": limite,
            "exceto_mensagem": mensagem_id,
            "inicio": rota.inicio_utc,
            "fim": rota.fim_utc,
        }
        pesquisa = {"limite": limite, "inicio": rota.inicio_utc, "fim": rota.fim_utc}
        rankings = []

        def adicionar(linhas, consulta):
            rankings.append(
                [dict(linha, consulta_evidencia=consulta) for linha in linhas]
                if registrar_consulta else linhas
            )

        for consulta in rota.consultas:
            if consulta not in cache:
                continue
            vetor = cache[consulta]
            linhas = await indice.buscar_vetor(consulta, vetor, dono, config, **filtros) if conversas else []
            if ler:
                linhas = await indice.buscar_leituras(dono, sessao, config, vetor=vetor, **pesquisa) + linhas
            if catalogo:
                linhas += await indice.buscar_arquivos(dono, config, vetor=vetor, **pesquisa)
            adicionar(sorted(linhas, key=lambda linha: linha["distancia"]) if ler or catalogo else linhas, consulta)
        if rota.termos_exatos:
            consulta = " ".join(rota.termos_exatos)
            linhas = await indice.buscar_por_palavra(rota.termos_exatos, dono, config, **filtros) if conversas else []
            if ler:
                linhas = await indice.buscar_leituras(dono, sessao, config, termos=rota.termos_exatos, **pesquisa) + linhas
            if catalogo:
                linhas += await indice.buscar_arquivos(dono, config, termos=rota.termos_exatos, **pesquisa)
            adicionar(sorted(linhas, key=lambda linha: linha["correspondencias"], reverse=True)
                      if ler or catalogo else linhas, consulta)
        return [dict(r) for r in fundir_por_mensagem(rankings, k=config.busca_sombra_rrf_k)]

    resultados = await anel(atual=True)
    aneis = {"atual": len(resultados)}
    termos_na_atual = set().union(*(
        termos_encontrados(r["trecho"], rota.termos_exatos) for r in resultados
        if r.get("origem") != "conteudo_arquivo" or r["session_id"] == sessao
    ))
    if "conversas" in rota.fontes and proximo_anel(
        rota, tem_evidencia=bool(termos_na_atual), faltam_termos=bool(set(rota.termos_exatos) - termos_na_atual),
    ):
        ampliado = await anel(atual=False)
        aneis["outras"] = len(ampliado)
        # A classificação "outra" libera o segundo anel. A similaridade
        # sozinha não comprova que os trechos locais respondem ao pedido.
        resultados = ampliado + resultados

    def correspondencias(r: dict[str, Any]) -> int:
        return len(termos_encontrados(r["trecho"], rota.termos_exatos))

    if rota.mais_recente:
        resultados.sort(key=lambda r: (correspondencias(r), r["data"]), reverse=True)
    elif rota.termos_exatos:
        resultados.sort(key=correspondencias, reverse=True)

    return resultados, {
        **saida, "status": "degradado" if "erro_embedding" in saida else "ok",
        "aneis": aneis, "consultas": len(rota.consultas),
        "busca_ms": round((time.monotonic() - inicio) * 1000, 1),
    }
