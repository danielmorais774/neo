"""Mede a interpretação da Oficina em sombra com mensagens sintéticas e um modelo real."""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from casos import CASOS
from core.crew import coordinator_intake, planner
from core.llm.router import LLMRouter
from shared import LLMProviderError
from shared.ajustes import ajustes


CAMPOS = ("destinatarios", "fluxo", "consultados", "executor", "revisor",
          "referencia", "sintese", "pergunta", "escrita_liberada")


async def medir(casos, router, cfg, paralelismo):
    semaforo = asyncio.Semaphore(paralelismo)

    async def medir_caso(caso):
        linha = {"caso": caso.nome, "categoria": caso.categoria,
                 "esperado": caso.esperado.model_dump(mode="json")}
        async with semaforo:
            inicio = time.monotonic()
            try:
                bruto = await planner.complete(
                    router, cfg, coordinator_intake.Extracao, coordinator_intake.PROMPT,
                    coordinator_intake.entrada(caso.mensagem, caso.sala),
                )
                resultado = coordinator_intake.interpretar(bruto, caso.mensagem, caso.sala)
                linha["extracao"] = json.loads(bruto)
                linha["resultado"] = resultado.model_dump(mode="json")
                linha["divergencias"] = [campo for campo in CAMPOS
                                        if linha["resultado"][campo] != linha["esperado"][campo]]
            except ValidationError:
                linha["erro"] = "Resposta fora do esquema"
            except asyncio.TimeoutError:
                linha["erro"] = "Prazo da chamada esgotado"
            except LLMProviderError as exc:
                linha["erro"] = str(exc)
            linha["segundos"] = round(time.monotonic() - inicio, 2)
        return linha

    return await asyncio.gather(*(medir_caso(caso) for caso in casos))


def resumo(linhas):
    validas = [linha for linha in linhas if "resultado" in linha]
    return {
        "mensagens": len(linhas),
        "acertos": {
            campo: sum(linha["resultado"][campo] == linha["esperado"][campo] for linha in validas)
            for campo in CAMPOS
        },
        "acertos_integrais": sum(not linha["divergencias"] for linha in validas),
        "perguntas_desnecessarias": sum(
            linha["resultado"]["pergunta"] is not None and linha["esperado"]["pergunta"] is None
            for linha in validas
        ),
        "perguntas_ausentes": sum(
            linha["resultado"]["pergunta"] is None and linha["esperado"]["pergunta"] is not None
            for linha in validas
        ),
        "escritas_liberadas": sum(linha["resultado"]["escrita_liberada"] for linha in validas),
        "erros_de_medicao": len(linhas) - len(validas),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--saida", required=True, type=Path)
    parser.add_argument("--modelo")
    parser.add_argument("--paralelismo", default=4, type=int)
    parser.add_argument("--caso", metavar="ID", action="append", choices=[caso.nome for caso in CASOS])
    args = parser.parse_args()
    if args.paralelismo < 1:
        parser.error("O paralelismo deve ser positivo.")
    if args.env_file:
        if not args.env_file.is_file():
            parser.error("Arquivo de ambiente não encontrado.")
        load_dotenv(args.env_file)

    cfg = ajustes().crew_stage
    if args.modelo:
        cfg = cfg.model_copy(update={"planner_model": args.modelo})
    router = LLMRouter()
    try:
        router.get_provider(cfg.planner_provider)
    except LLMProviderError:
        parser.error(f"Provedor do Planejador indisponível ({cfg.planner_provider}). Confira a configuração.")

    casos = [caso for caso in CASOS if not args.caso or caso.nome in args.caso]
    linhas = asyncio.run(medir(casos, router, cfg, args.paralelismo))
    total = resumo(linhas)
    categorias = sorted({caso.categoria for caso in casos})
    relatorio = {
        "modelo": cfg.planner_model,
        "provedor": cfg.planner_provider,
        "total": total,
        "categorias": {
            categoria: resumo([linha for linha in linhas if linha["categoria"] == categoria])
            for categoria in categorias
        },
        "casos": linhas,
    }
    args.saida.write_text(json.dumps(relatorio, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    divergentes = [linha["caso"] for linha in linhas if linha.get("divergencias") or linha.get("erro")]
    print(json.dumps({"modelo": cfg.planner_model, **total, "falhas": divergentes}, ensure_ascii=False))
    return int(bool(divergentes))


if __name__ == "__main__":
    raise SystemExit(main())
