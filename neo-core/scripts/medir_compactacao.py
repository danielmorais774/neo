"""Conta turnos do piloto F8c sem exportar prompts ou evidências."""

import argparse
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path

_INTERACAO = re.compile(r"^## Interação \d+$", re.MULTILINE)
_HORA = re.compile(r"^\*\*⏱ Request recebida:\*\* `([\d:.]+) UTC` +\(([\d-]+)\)", re.MULTILINE)
_DIARIO = re.compile(
    r"^### Consolidador de Evidências(?: em Sombra)?\n\n```json\n(.*?)\n```",
    re.MULTILINE | re.DOTALL,
)


def _percentil(valores: list[float], p: float) -> float | None:
    ordenados = sorted(valores)
    return ordenados[math.ceil(len(ordenados) * p) - 1] if ordenados else None


def medir(pasta: Path, desde: datetime, excluir: set[str]) -> dict:
    excedentes: list[int] = []
    tamanhos: list[int] = []
    turnos_f8b = incompletos = 0
    por_modo: dict[str, dict] = {}
    for arquivo in pasta.glob("session-*.md"):
        if any(arquivo.name.startswith(f"session-{sessao}") for sessao in excluir):
            continue
        try:
            if arquivo.stat().st_mtime < desde.timestamp():
                continue
            texto = arquivo.read_text(errors="replace")
        except FileNotFoundError:
            continue
        for turno in _INTERACAO.split(texto):
            quando = _HORA.search(turno)
            if not quando or datetime.fromisoformat(
                f"{quando[2]}T{quando[1]}",  # o diário usa UTC
            ).replace(tzinfo=timezone.utc) < desde:
                continue
            eventos = _DIARIO.findall(turno)
            if not eventos:
                continue
            turnos_f8b += 1
            try:
                obj = json.loads(eventos[-1])
            except ValueError:
                incompletos += 1
                continue
            dados = obj.get("compactacao") if isinstance(obj, dict) else None
            if not isinstance(dados, dict) or obj.get("status") in {"erro", "amostra_incompleta"}:
                incompletos += 1
                continue
            bruto, excesso = dados.get("tokens_antes_do_orcamento"), dados.get("excesso_tokens")
            if type(bruto) is not int or type(excesso) is not int or not 0 <= excesso <= bruto:
                incompletos += 1
                continue
            tamanhos.append(bruto)
            if excesso:
                excedentes.append(excesso)
            modo = por_modo.setdefault(str(dados.get("modo")), {
                "turnos": 0, "acima_do_disparo": 0, "chamadas": 0, "estados": {}, "falhas": {},
                "pre_cortadas": 0, "ms": [], "ms_sem_chamada": [], "tokens_enviados": [],
                "com_perda_candidata": 0, "com_perda_ranking_puro": 0, "sem_auditoria": 0,
            })
            modo["turnos"] += 1
            if not excesso:
                continue
            modo["acima_do_disparo"] += 1
            chamado = bool(dados.get("provedor_chamado"))
            modo["chamadas"] += chamado
            modo["pre_cortadas"] += dados.get("pre_cortada") is True
            estado = str(dados.get("estado"))
            modo["estados"][estado] = modo["estados"].get(estado, 0) + 1
            falha = dados.get("falha")
            if isinstance(falha, dict):
                # Infraestrutura por status: um 400 de ID errado e um 403 de saldo pedem consertos diferentes.
                chave = str(falha.get("motivo")) + (f":{falha['status']}" if "status" in falha else "")
                modo["falhas"][chave] = modo["falhas"].get(chave, 0) + 1
            if isinstance(dados.get("ms"), (int, float)):
                # O tempo sem chamada é processamento local: não entra na latência do provedor.
                modo["ms" if chamado else "ms_sem_chamada"].append(float(dados["ms"]))
            if type(dados.get("tokens_enviados")) is int:
                modo["tokens_enviados"].append(dados["tokens_enviados"])
            auditoria = dados.get("auditoria")
            if not isinstance(auditoria, dict):
                modo["sem_auditoria"] += 1
                continue
            modo["com_perda_candidata"] += bool(auditoria["candidata"]["perdidos"])
            modo["com_perda_ranking_puro"] += bool(auditoria["ranking_puro"]["perdidos"])
    ordenados = sorted(tamanhos)
    return {
        "desde_utc": desde.isoformat(),
        "turnos_f8b": turnos_f8b,
        "turnos_medidos": len(tamanhos),
        "sem_medicao_completa": incompletos,
        "acima_do_disparo": len(excedentes),
        "tokens_p95": ordenados[math.ceil(len(ordenados) * 0.95) - 1] if ordenados else None,
        "tokens_max": max(tamanhos, default=None),
        "excesso_total_tokens": sum(excedentes),
        "excesso_max_tokens": max(excedentes, default=None),
        # Por modo. Fallback por prazo (fallback_prazo) separado das outras causas, e a
        # incidência é sobre os turnos medidos. "perda" = item pedido sem nenhuma frase mantida.
        # ms_p50/ms_p95: só turnos que chamaram o provedor; o resto em ms_sem_chamada_p95.
        "por_modo": {
            nome: {
                **{k: v for k, v in m.items() if k not in {"ms", "ms_sem_chamada", "tokens_enviados"}},
                "ms_p50": _percentil(m["ms"], 0.5), "ms_p95": _percentil(m["ms"], 0.95),
                "ms_sem_chamada_p95": _percentil(m["ms_sem_chamada"], 0.95),
                "tokens_enviados_p95": _percentil(m["tokens_enviados"], 0.95),
                "fallback_prazo": m["estados"].get("fallback_prazo", 0),
                "fallback_outras_causas": sum(
                    n for e, n in m["estados"].items() if e.startswith("fallback") and e != "fallback_prazo"
                ),
            }
            for nome, m in por_modo.items()
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pasta", type=Path)
    parser.add_argument("--desde", required=True, type=datetime.fromisoformat)
    parser.add_argument("--excluir-sessao", action="append", default=[])
    args = parser.parse_args()
    if args.desde.tzinfo is None:
        parser.error("--desde exige fuso horário, por exemplo +00:00")
    print(json.dumps(medir(args.pasta, args.desde.astimezone(timezone.utc), set(args.excluir_sessao))))
