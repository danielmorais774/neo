import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from medir_compactacao import medir  # noqa: E402


def _turno(compactacao: dict) -> str:
    diario = {"modo": "sombra", "compactacao": compactacao}
    return (
        "## Interação 1\n\n**⏱ Request recebida:** `10:00:00.000 UTC` (2026-12-07)\n\n"
        f"### Consolidador de Evidências em Sombra\n\n```json\n{json.dumps(diario)}\n```\n"
    )


def test_agrega_por_modo_com_prazo_separado_e_perda_da_candidata_contra_o_ranking(tmp_path):
    base = {"modo": "sombra", "tokens_antes_do_orcamento": 5000, "excesso_tokens": 2000, "provedor_chamado": True}
    ok = {**base, "estado": "extraida", "ms": 900.0,
          "auditoria": {"candidata": {"perdidos": []}, "ranking_puro": {"perdidos": [2]}}}
    prazo = {**base, "estado": "fallback_prazo", "ms": 2000.0,
             "auditoria": {"candidata": {"perdidos": [1]}, "ranking_puro": {"perdidos": [1]}}}
    falha = {**base, "estado": "fallback_falha", "ms": 300.0,
             "falha": {"motivo": "infra", "status": 400, "mensagem": "x is not a valid model ID"}}
    pre_corte = {**base, "estado": "extraida", "ms": 1100.0, "pre_cortada": True, "tokens_enviados": 5800,
                 "auditoria": {"candidata": {"perdidos": []}, "ranking_puro": {"perdidos": []}}}
    sem_chamada = {**base, "provedor_chamado": False, "estado": "fallback_teto_entrada", "ms": 150.0,
                   "pre_cortada": True,
                   "auditoria": {"candidata": {"perdidos": []}, "ranking_puro": {"perdidos": []}}}
    abaixo = {"modo": "sombra", "tokens_antes_do_orcamento": 800, "excesso_tokens": 0}
    for i, c in enumerate((ok, prazo, falha, pre_corte, sem_chamada, abaixo)):
        (tmp_path / f"session-{i}.md").write_text(_turno(c))

    resultado = medir(tmp_path, datetime(2026, 12, 6, tzinfo=timezone.utc), set())
    modo = resultado["por_modo"]["sombra"]

    assert (modo["turnos"], modo["acima_do_disparo"], modo["chamadas"]) == (6, 5, 4)
    assert modo["fallback_prazo"] == 1 and modo["fallback_outras_causas"] == 2
    assert modo["estados"]["extraida"] == 2
    assert modo["falhas"] == {"infra:400": 1}
    assert modo["pre_cortadas"] == 2 and modo["tokens_enviados_p95"] == 5800
    # O fallback sem chamada (150 ms) fica fora da latência do provedor.
    assert modo["ms_p50"] == 900.0 and modo["ms_p95"] == 2000.0
    assert modo["ms_sem_chamada_p95"] == 150.0
    assert (modo["com_perda_candidata"], modo["com_perda_ranking_puro"], modo["sem_auditoria"]) == (1, 2, 1)
