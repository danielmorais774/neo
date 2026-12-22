"""Completa o histórico no índice novo dentro de um teto de gasto. Cada lote confirmado fica gravado.

Uso, na VPS e dentro da janela de [indice] (inicio_preenchimento a fim_preenchimento):

    docker exec -w /app neo-core python -m scripts.preencher_indice_contexto --teto-usd 0.10

Só envia mensagens das contas de [indice] contas. Não depende de [indice] modo: o laço de fundo
continua desligado. Primeiro o histórico, depois a fila das mensagens novas dessas contas.
Saída: 0 quando acabou, 2 fora da janela ou sem conta/chave, 3 no teto, 1 em erro.
Pode parar e rodar de novo: continua de onde parou.
"""

import argparse
import asyncio
import json
from decimal import Decimal, InvalidOperation

from core.memory.indice import (
    FalhaDoProvedor,
    IndiceDeContextoService,
    TetoDeCusto,
    janela_preenchimento,
)
from db.async_client import AsyncPostgresClient
from shared.ajustes import ajustes
from shared.config import get_settings


def _emitir(status: str, **campos: object) -> None:
    print(json.dumps({"status": status, **campos}, default=str), flush=True)


def _teto(valor: str) -> Decimal:
    try:
        teto = Decimal(valor)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("use um valor em dólares, como 0.10") from exc
    if not teto.is_finite() or teto <= 0:
        raise argparse.ArgumentTypeError("o teto deve ser maior que zero")
    return teto


async def main(teto: Decimal) -> int:
    config = ajustes().indice
    if not config.contas:
        _emitir("sem_contas_autorizadas")
        return 2
    if not janela_preenchimento(config):
        _emitir("fora_da_janela")
        return 2
    settings = get_settings()
    if not settings.openrouter_api_key:
        _emitir("chave_openrouter_ausente")
        return 2
    db = AsyncPostgresClient(settings.database_url)
    indice = IndiceDeContextoService(
        db, settings.openrouter_api_key, settings.openrouter_base_url, teto_execucao_usd=teto,
    )
    try:
        async with indice:
            for historico in (True, False):
                mensagens = trechos = 0
                while True:
                    if not janela_preenchimento(config):
                        _emitir("janela_encerrada", custo_usd=indice.gasto_execucao)
                        return 2
                    lote = await indice.processar_lote(config, historico=historico)
                    if lote is None:  # o laço de fundo está com a fila
                        await asyncio.sleep(config.intervalo_s)
                    elif not lote[0]:
                        break
                    else:
                        mensagens += lote[0]
                        trechos += lote[1]
                        print(json.dumps({
                            "historico": historico, "mensagens": mensagens, "trechos": trechos,
                            "custo_usd": str(indice.gasto_execucao),
                        }), flush=True)
                        await asyncio.sleep(config.pausa_lote_s)
                    config = ajustes().indice
            _emitir(
                "concluido", custo_usd=indice.gasto_execucao, pendencias=await indice.pendencias(config),
            )
            return 0
    except TetoDeCusto as exc:
        _emitir("teto_alcancado", motivo=str(exc), custo_usd=indice.gasto_execucao)
        return 3
    except FalhaDoProvedor as exc:
        _emitir("falha_do_provedor", motivo=str(exc), custo_usd=indice.gasto_execucao)
        return 1
    except Exception as exc:
        _emitir("erro", tipo=type(exc).__name__, custo_usd=indice.gasto_execucao)
        return 1
    finally:
        await db.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--teto-usd", type=_teto, required=True, help="gasto máximo desta execução")
    raise SystemExit(asyncio.run(main(parser.parse_args().teto_usd)))
