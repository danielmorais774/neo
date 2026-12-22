#!/usr/bin/env python3
"""Roteiro do portão de atenção em segundos, contra o neo-core de verdade.

Em vez de bloquear o Mac 16 minutos, simula (docs/presence-attention-plan.md §17):

1. saída simulada → o estado vira ``away``;
2. notificação de teste (resultado) → o portão SEGURA;
3. volta simulada "depois de N min" → chegada + UM contato com o resumo, e a
   notificação segurada entra no chat em silêncio;
4. notificação de teste com ele presente → sai na hora.

Tudo pelo mesmo caminho de produção (rotas → ``deliver()`` → ``release_if_due``):
o popup e a bolha aparecem no Mac. Precisa do ``NEO_ATTENTION_MODE=on``.

    neo-core/.venv/bin/python neo-core/scripts/attention_e2e.py
    neo-core/.venv/bin/python neo-core/scripts/attention_e2e.py --away-min 20 --card

Com auth em ``enforce``, passe ``--token`` (token de aparelho ou access token).
"""

from __future__ import annotations

import argparse
import sys
import time

import httpx

OK, FAIL = "✓", "✗"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--away-min", type=float, default=16.0, help="minutos fingidos fora (padrão 16)")
    ap.add_argument("--card", action="store_true", help="também um aviso 'espera você' (volta COM popup)")
    ap.add_argument("--user-id", default=None)
    ap.add_argument("--token", default=None)
    args = ap.parse_args()

    headers = {}
    if args.token:
        headers["X-Device-Token" if args.token.count(".") != 2 else "Authorization"] = (
            args.token if args.token.count(".") != 2 else f"Bearer {args.token}"
        )
    params = {"user_id": args.user_id} if args.user_id else {}
    c = httpx.Client(base_url=args.base, headers=headers, params=params, timeout=20)
    falhas = 0
    t0 = time.monotonic()

    def passo(nome: str, cond: bool, detalhe: str) -> None:
        nonlocal falhas
        falhas += 0 if cond else 1
        print(f"{OK if cond else FAIL} {nome:<38} {detalhe}")

    def call(method: str, path: str, **kw):
        r = c.request(method, path, **kw)
        if r.status_code >= 400:
            print(f"{FAIL} {method} {path} → {r.status_code}: {r.text[:200]}")
            sys.exit(2)
        return r.json()

    pol = call("GET", "/api/v1/attention/policy")
    print(f"  portão={pol['portao']} modo={pol['modo']} janela_agora={pol['janela_ativa_agora']} "
          f"guardados={pol['guardados']}")
    if pol["portao"] != "on":
        print(f"{FAIL} o portão não está 'on' (NEO_ATTENTION_MODE): nada seria segurado")
        return 2

    s = call("POST", "/api/v1/presence/simulate", json={"event": "leave"})
    passo("saída simulada", s["state"] == "away", s["line"])

    n = call("POST", "/api/v1/attention/test", json={"notification_class": "result"})
    passo("resultado com você fora → segura", not n["pushed"], n["reason"])
    if args.card:
        n2 = call("POST", "/api/v1/attention/test", json={"notification_class": "awaits_owner"})
        passo("'espera você' fora → segura", not n2["pushed"], n2["reason"])

    v = call("POST", "/api/v1/presence/simulate", json={"event": "return", "away_min": args.away_min})
    kinds = [t["kind"] for t in v["triggers"]]
    passo("volta simulada → chegada", "arrival" in kinds, f"gatilhos={kinds} estado={v['state']}")
    passo("um contato com o resumo", bool(v["contact_id"]), str(v["contact_id"]))
    if v["contact_id"]:
        ct = call("GET", "/api/v1/attention/contacts", params={**params, "limit": 1})["contacts"][0]
        print("    " + ct["text"].replace("\n", "\n    "))

    n3 = call("POST", "/api/v1/attention/test", json={"notification_class": "result"})
    passo("resultado com você presente → envia", n3["pushed"], f"{n3['reason']} ({n3['devices']} aparelho(s))")

    print(f"\n{'tudo certo' if not falhas else f'{falhas} falha(s)'} em {time.monotonic() - t0:.1f}s")
    return 1 if falhas else 0


if __name__ == "__main__":
    raise SystemExit(main())
