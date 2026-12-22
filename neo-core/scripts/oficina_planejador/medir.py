"""Executa a régua P3b com um modelo real do OpenRouter, sem ferramentas."""

import argparse
import asyncio
import json
import time
import sys
from pathlib import Path

import httpx
from pydantic import ValidationError

from casos import CASOS, SALA

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from core.crew.planner_intake import Extracao, PROMPT, acordo_bruto, entrada

URL = "https://openrouter.ai/api/v1/chat/completions"


async def medir(chave, modelo, paralelismo, selecionados):
    semaforo = asyncio.Semaphore(paralelismo)
    schema = Extracao.model_json_schema()
    async with httpx.AsyncClient(headers={"Authorization": f"Bearer {chave}"}, timeout=45) as client:
        async def caso(item):
            nome, mensagem, esperado = item
            async with semaforo:
                inicio = time.monotonic()
                response = await client.post(URL, json={
                    "model": modelo,
                    "temperature": 0,
                    "max_tokens": 900,
                    "messages": [
                        {"role": "system", "content": PROMPT},
                        {"role": "user", "content": entrada(mensagem, SALA)},
                    ],
                    "response_format": {"type": "json_schema", "json_schema": {
                        "name": "acordo_oficina", "strict": True, "schema": schema,
                    }},
                    "provider": {"require_parameters": True},
                })
                segundos = round(time.monotonic() - inicio, 2)
            medicao = {"caso": nome, "esperado": esperado, "segundos": segundos}
            if response.is_error:
                return {**medicao, "erro": f"HTTP {response.status_code}"}
            data = response.json()
            try:
                bruto = data["choices"][0]["message"]["content"]
                acordo, recusas = acordo_bruto(bruto, mensagem, SALA)
            except (ValidationError, TypeError, ValueError, KeyError, IndexError):
                return {**medicao, "erro": "Resposta sem JSON válido"}
            return {**medicao, "resultado": acordo, "recusas": recusas, "bruto": json.loads(bruto),
                    "modelo": data.get("model"), "provedor": data.get("provider"), "uso": data.get("usage", {})}

        return await asyncio.gather(*(caso(item) for item in selecionados))


def ler_chave(path):
    for line in path.read_text().splitlines():
        if line.startswith("OPENROUTER_API_KEY="):
            return line.partition("=")[2].strip().strip("\"'")
    raise SystemExit("Configure OPENROUTER_API_KEY no arquivo de ambiente informado.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", required=True, type=Path)
    parser.add_argument("--saida", required=True, type=Path)
    parser.add_argument("--modelo", default="google/gemini-3.1-flash-lite")
    parser.add_argument("--paralelismo", default=4, type=int)
    parser.add_argument("--caso", action="append")
    args = parser.parse_args()
    selecionados = [item for item in CASOS if not args.caso or item[0] in args.caso]
    if not selecionados or args.paralelismo < 1:
        parser.error("Informe um caso conhecido e paralelismo positivo.")
    resultados = asyncio.run(medir(ler_chave(args.env_file), args.modelo, args.paralelismo, selecionados))
    campos = ("autorizacoes", "retornos", "pergunta", "saida")
    acertos = {campo: sum(r.get("resultado", {}).get(campo) == r["esperado"][campo] for r in resultados)
               for campo in campos}
    falhas = [r["caso"] for r in resultados if r.get("resultado") != r["esperado"] or r.get("recusas")]
    relatorio = {"modelo": args.modelo, "n": len(resultados), "acertos": acertos, "falhas": falhas, "casos": resultados}
    args.saida.write_text(json.dumps(relatorio, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: relatorio[key] for key in ("modelo", "n", "acertos", "falhas")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
