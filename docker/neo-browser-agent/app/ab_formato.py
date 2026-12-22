"""A/B de rota com request real do agente em página sintética.

Consome no máximo 8 chamadas por braço (A/B, C só se necessário). Antes de
gastar, limita a estimativa conservadora ao saldo menos reserva de US$ 0,25.
Não salva prompts nem respostas; o request vive apenas na memória do processo.
"""
import asyncio
import argparse
import functools
import json
import os
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import httpx
from browser_use import ChatOpenAI

import contrato_browser_use as contrato
from formato import classificar


async def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--only", choices=("A","B","C"))
    parser.add_argument("--reasoning-comparison", action="store_true",
                        help="A/C na rota atual; não repete B, já incompatível")
    parser.add_argument("--with-vision", action="store_true",
                        help="Inclui screenshot sintético e a mesma política do wrapper")
    args=parser.parse_args()
    model = os.environ.get("AB_BROWSER_MODEL")
    if not model:
        raise SystemExit("Defina AB_BROWSER_MODEL com o modelo efetivo do painel")
    base = os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
    headers = {"Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"]}
    async with httpx.AsyncClient(headers=headers, timeout=90) as client:
        r = await client.get(base + "/key"); r.raise_for_status()
        saldo = r.json()["data"]["limit_remaining"]
        r = await client.get(base + "/models"); r.raise_for_status()
        modelo = next(m for m in r.json()["data"] if m["id"] == model)
        capturado = {}
        schemas = []

        class Captura(ChatOpenAI):
            def get_client(self):
                sdk = super().get_client()
                async def create(**kwargs):
                    capturado.update(kwargs)
                    raise RuntimeError("captura local sem envio")
                sdk.chat.completions.create = create
                return sdk

        original = contrato.Roteiro.ainvoke
        async def com_captura(self, messages, output_format=None, **kwargs):
            if self.chamadas == 2:
                schemas.append(output_format)
                try:
                    await Captura(model=model, api_key="nao-enviada", max_completion_tokens=8192).ainvoke(
                        messages, output_format=output_format,
                    )
                except Exception:
                    if not capturado: raise
            return await original(self, messages, output_format=output_format, **kwargs)
        contrato.Roteiro.ainvoke = com_captura
        handler = functools.partial(contrato.Silencioso, directory=str(Path(__file__).parent / "fixtures"))
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            await contrato.executar(f"http://127.0.0.1:{server.server_port}", "painel", "off",
                                   visao=args.with_vision, politica=args.with_vision)
        finally:
            server.shutdown(); server.server_close()
            contrato.Roteiro.ainvoke = original
        assert capturado.get("response_format", {}).get("type") == "json_schema"
        extra = capturado.pop("extra_body", {})
        pedido = {**capturado, **extra}
        pedido["usage"] = {"include": True}
        pedido["reasoning"] = {"enabled": False}
        pricing = modelo["pricing"]
        # Um token por byte do request (incluindo screenshot base64 quando
        # presente) limita conservadoramente este fixture. Inclui 24 máximos.
        bytes_request = len(json.dumps(pedido).encode())
        teto = 24 * (bytes_request * float(pricing["prompt"]) + 8192 * float(pricing["completion"]))
        print("ORCAMENTO " + json.dumps({"saldo": saldo, "teto_estimado_24_chamadas": teto, "bytes_request": bytes_request}), flush=True)
        if saldo is None or saldo < teto + 0.25:
            raise SystemExit("Saldo insuficiente: A/B não iniciado. Requer decisão do Daniel.")
        resultados = []
        bracos = ("A", "C") if args.reasoning_comparison else ((args.only,) if args.only else ("A", "B", "C"))
        for braco in bracos:
            if not args.only and not args.reasoning_comparison and braco == "C" and not resultados[-1]["classes"].get("texto_antes"):
                break
            metrica = {"braco": braco, "chamadas": 0, "invalidos": 0, "classes": {}, "custo_usd": 0,
                       "prompt_tokens": 0, "completion_tokens": 0, "providers": {},
                       "visao": args.with_vision, "require_parameters": braco != "A" and not args.reasoning_comparison}
            for i in range(8):
                payload = dict(pedido)
                if metrica["require_parameters"]: payload["provider"] = {"require_parameters": True}
                if braco == "C": payload["reasoning"] = {"max_tokens": 2000}
                resposta = await client.post(base + "/chat/completions", json=payload)
                metrica["chamadas"] += 1
                if resposta.status_code >= 400:
                    classe = "http_" + str(resposta.status_code)
                    metrica["classes"][classe] = metrica["classes"].get(classe, 0)+1
                    if resposta.status_code in (402, 404, 429):
                        try:
                            metrica["erro"] = str(resposta.json().get("error", {}).get("message", ""))[:300]
                        except ValueError:
                            metrica["erro"] = "Resposta HTTP sem JSON"
                        print("AB_INTERROMPIDO " + json.dumps(metrica), flush=True)
                        raise SystemExit("A/B interrompido por saldo, incompatibilidade ou limite do provedor")
                    metrica["invalidos"] += 1
                    continue
                data = resposta.json(); choice = data["choices"][0]
                classe = classificar(choice["message"].get("content"), choice.get("finish_reason"))
                if classe == "valido":
                    try:
                        schemas[0].model_validate_json(choice["message"]["content"])
                    except Exception:
                        classe = "schema_invalido"
                metrica["classes"][classe] = metrica["classes"].get(classe, 0)+1
                metrica["invalidos"] += int(classe != "valido")
                uso=data.get("usage") or {}
                metrica["custo_usd"] += uso.get("cost") or 0
                metrica["prompt_tokens"] += uso.get("prompt_tokens") or 0
                metrica["completion_tokens"] += uso.get("completion_tokens") or 0
                provedor = data.get("provider") or "nao_informado"
                metrica["providers"][provedor] = metrica["providers"].get(provedor, 0)+1
            resultados.append(metrica)
            print("AB_RESULTADO " + json.dumps(metrica), flush=True)
        print("AB_FINAL " + json.dumps({"model": model, "resultados": resultados}), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
