"""Sonda da busca do Neo — F0 de docs/pesquisa-web-implementacao-plan.md.

Modos:
  cadeia   roda o corpus pela cadeia do ``web_search`` (SearXNG → ddgs), do jeito
           que o cérebro recebe: quantas consultas voltam com resultado, por qual
           backend, depois de qual falha, e o p50/p95 do tempo.
  motores  pergunta direto ao SearXNG, por categoria, e soma quem trouxe
           resultado e quem ficou fora. É a medida que decide o settings.yml.

O corpus é fixo de propósito: a régua só compara se a pergunta não muda.

Rodar no container (mesma rede e mesmo IP de produção):
  docker exec -w /app neo-core python scripts/saude_busca.py cadeia
  docker exec -w /app neo-core python scripts/saude_busca.py motores --categorias general,news

Cada consulta gasta cota dos motores (o Google CSE tem cota diária): a pausa
padrão de 1 s entre consultas e o corpus curto são intencionais.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

GERAL = [
    "Kafka vs RabbitMQ diferenças",
    "Primeira Revolução Industrial resumo",
    "python asyncio kafka client library",
    "resultado do último jogo do Flamengo",
    "Windows XP error sound wav",
    "FastAPI Depends source code",
    "IPCA outubro 2025 IBGE",
    "RabbitMQ 4.0 release notes",
    "lista de países por população",
    "hino nacional da Espanha",
]
NOTICIAS = [
    "inteligência artificial",
    "energia solar Brasil",
    "OpenAI",
    "economia brasileira",
    "Petrobras",
    "futebol",
    "tecnologia",
    "previsão do tempo chuva",
    "Banco Central juros",
    "Copa do Mundo",
]
POR_CATEGORIA = {
    "general": GERAL,
    "news": NOTICIAS,
    "science": ["kafka stream processing", "industrial revolution economic history",
                "solar energy Brazil", "transformer language model", "dengue vaccine"],
    "images": ["kafka logo", "gato", "bandeira do Japão", "wallpaper montanha", "ícone de email"],
    "videos": ["kafka tutorial", "receita de bolo", "gol do Brasil", "documentário espaço", "aula python"],
    "music": ["hino da espanha", "bossa nova", "beethoven 5", "lofi", "samba"],
}


def _quantil(valores: list[float], q: float) -> float:
    if not valores:
        return 0.0
    ordenados = sorted(valores)
    i = min(len(ordenados) - 1, max(0, round(q * (len(ordenados) - 1))))
    return ordenados[i]


async def _cadeia(args) -> list[dict]:
    from modules.web_search import WebSearchExecutor
    from shared.config import get_settings

    s = get_settings()
    ex = WebSearchExecutor(
        searxng_url=s.searxng_url,
        backends_order=s.web_search_backends,
        cache_ttl=s.web_search_cache_ttl,
        fetch_max_chars=s.web_fetch_max_chars,
    )
    linhas: list[dict] = []
    casos = (
        [("general", "any", q) for q in GERAL]
        + [("news", "day", q) for q in NOTICIAS]
        + [(c, "any", q) for c in ("images", "videos", "music") for q in POR_CATEGORIA[c]]
    )
    for categoria, recencia, consulta in casos:
        if categoria not in args.categorias:
            continue
        t0 = time.monotonic()
        out = await ex.search(consulta, recency=recencia, category=categoria, n=5)
        linha = {
            "categoria": categoria,
            "consulta": consulta,
            "n": len(out.get("results") or []),
            "backend": out.get("backend") or out.get("error"),
            "fallback": out.get("fallback", ""),
            "s": round(time.monotonic() - t0, 2),
        }
        linhas.append(linha)
        print(json.dumps(linha, ensure_ascii=False), flush=True)
        await asyncio.sleep(args.pausa)

    print("\n| categoria | com resultado | backends | com fallback | p50 s | p95 s |")
    print("| --- | ---: | --- | ---: | ---: | ---: |")
    for categoria in args.categorias:
        grupo = [linha for linha in linhas if linha["categoria"] == categoria]
        if not grupo:
            continue
        com = sum(1 for linha in grupo if linha["n"] > 0)
        backends = Counter(linha["backend"] for linha in grupo)
        com_fallback = sum(1 for linha in grupo if linha["fallback"])
        tempos = [linha["s"] for linha in grupo]
        print(
            f"| {categoria} | {com}/{len(grupo)} | "
            f"{', '.join(f'{b} {n}' for b, n in backends.most_common())} | {com_fallback} | "
            f"{_quantil(tempos, 0.5):.1f} | {_quantil(tempos, 0.95):.1f} |"
        )
    return linhas


async def _motores(args) -> list[dict]:
    import httpx

    from shared.config import get_settings

    base = get_settings().searxng_url.rstrip("/")
    linhas: list[dict] = []
    async with httpx.AsyncClient(timeout=25) as client:
        versao = (await client.get(f"{base}/config")).json().get("version")
        print(f"SearXNG {versao}", flush=True)
        for categoria in args.categorias:
            trouxe: Counter[str] = Counter()
            fora: Counter[str] = Counter()
            com = 0
            consultas = POR_CATEGORIA.get(categoria, GERAL)[: args.por_categoria]
            for consulta in consultas:
                params = {"q": consulta, "format": "json", "categories": categoria,
                          "language": "all", "safesearch": 0}
                if categoria == "news":
                    params["time_range"] = "day"
                dados = (await client.get(f"{base}/search", params=params)).json()
                resultados = dados.get("results") or []
                com += 1 if resultados else 0
                trouxe.update(str(r.get("engine")) for r in resultados)
                fora.update(
                    f"{item[0]}: {item[1]}" if isinstance(item, list) and len(item) > 1 else str(item)
                    for item in dados.get("unresponsive_engines") or []
                )
                await asyncio.sleep(args.pausa)
            linha = {
                "categoria": categoria,
                "com_resultado": f"{com}/{len(consultas)}",
                "trouxe": dict(trouxe.most_common()),
                "fora": dict(fora.most_common()),
            }
            linhas.append(linha)
            print(json.dumps(linha, ensure_ascii=False), flush=True)
    return linhas


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("modo", choices=["cadeia", "motores"])
    ap.add_argument("--categorias", default=None,
                    help="lista separada por vírgula (padrão: general,news na cadeia; todas em motores)")
    ap.add_argument("--por-categoria", type=int, default=5, help="consultas por categoria no modo motores")
    ap.add_argument("--pausa", type=float, default=1.0, help="segundos entre consultas")
    ap.add_argument("--gravar", type=Path, help="grava as linhas em JSON")
    args = ap.parse_args()
    padrao = "general,news" if args.modo == "cadeia" else ",".join(POR_CATEGORIA)
    args.categorias = [c.strip() for c in (args.categorias or padrao).split(",") if c.strip()]

    linhas = asyncio.run(_cadeia(args) if args.modo == "cadeia" else _motores(args))
    if args.gravar:
        args.gravar.write_text(json.dumps(linhas, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
