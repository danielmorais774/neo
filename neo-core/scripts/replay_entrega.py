#!/usr/bin/env python3
"""Replay determinístico, sem LLM/rede. Nunca promove página achatada a prova.

  python scripts/replay_entrega.py tests/fixtures/delivery/ranking.json
  python scripts/replay_entrega.py /corpus/job/trace.md --golden /corpus/job/golden.json

Fixture JSON: contract, events (read/observe/discard/effect/finish), expected.
Diário antigo: só textos DENTRO de links numerados têm fronteira reconstruível.
O gabarito pode declarar candidate_url_contains para selecionar candidatos rotulados.
Não testa decisões futuras de navegação nem substitui o E2E com o modelo real.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from urllib.parse import urljoin

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.entrega.adapter import DeliverySession
from core.entrega.evidencia import Reading, canonical
from core.entrega.livro import Candidate
from core.entrega.termino import confirm_effect


def replay(data: dict) -> dict:
    session = DeliverySession(data.get("contract"))
    errors = []
    termination = "done"
    for event in data.get("events", []):
        kind = event["event"]
        if kind == "read":
            session.read(event["snapshot"], tab=event.get("tab", "A"), step=event["step"])
        elif kind == "observe":
            errors.extend(session.observe(event["item"], tab=event.get("tab", "A")))
        elif kind == "discard":
            session.discard(event, tab=event.get("tab", "A"))
        elif kind == "effect":
            session.ledger.effect = confirm_effect(**event["proof"])
        elif kind == "finish":
            termination = event["termination"]
        else:
            raise ValueError("evento desconhecido: " + kind)
    result = session.finish(termination)
    result["replay_errors"] = errors
    return result


def replay_legacy(path: Path, golden: dict) -> dict:
    session = DeliverySession(golden["contract"])
    text = path.read_text()
    candidates = golden.get("candidate_url_contains", [])
    for block in re.split(r"\n## Passo ", text)[1:]:
        step = int(block.split("/", 1)[0])
        url = re.search(r"^- URL: `([^`]+)`", block, re.M)
        if not url or not url[1].startswith(("https://", "http://")):
            continue
        # Só o snapshot, jamais thought, anotar, extrato final ou resposta do agente.
        rendered = re.search(r"<details><summary>página como o modelo viu</summary>\s*```\n(.*?)\n```", block, re.S)
        if not rendered:
            continue
        anchors = re.findall(r'^\s*\[\d+\] a "(.*?)"[^\n]*? → (\S+)', rendered[1], re.M)
        linked = []
        for label, href in anchors:
            key = urljoin(url[1], href)
            if not key.startswith(("http://", "https://")):
                continue
            if candidates and not any(part in key for part in candidates):
                # O diário misturava catálogo, anúncios e vitrines. O recorte
                # rotulado é explícito; não reconstituir o universo da busca a
                # partir de todos os links que apareceram durante a navegação.
                continue
            linked.append(f"⟦→{key}⟧ {label} ⟦/→⟧")
            if candidates and any(part in key for part in candidates):
                session.ledger.candidates.setdefault(canonical(key), Candidate(canonical(key)))
        reading = Reading(url[1], "\n".join(linked), step, tab="legacy", linked=True)
        session.ledger.list_read(reading)
    result = session.finish("done")
    result["replay_errors"] = ["diário legado sem fronteiras no texto achatado; páginas de item não promovidas a conferidas"]
    return result


def verify(result: dict, expected: dict):
    if "outcome" in expected and result["outcome"] != expected["outcome"]:
        raise AssertionError(f"outcome {result['outcome']} != {expected['outcome']}")
    if "items" in expected and [item["key"] for item in result["items"]] != expected["items"]:
        raise AssertionError("ranking divergiu do gabarito")
    for key, result_key in [("gaps_contain", "gaps"), ("errors_contain", "replay_errors")]:
        for needle in expected.get(key, []):
            if not any(needle in value for value in result[result_key]):
                raise AssertionError("gabarito não reproduzido: " + needle)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--golden", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    golden = json.loads(args.golden.read_text()) if args.golden else None
    if args.source.suffix == ".json":
        fixture = json.loads(args.source.read_text())
        result = replay(fixture)
        expected = (golden or fixture).get("expected", {})
    else:
        if golden is None:
            parser.error("diário privado exige --golden com contrato e candidatos rotulados")
        result = replay_legacy(args.source, golden)
        expected = golden.get("expected", {})
    verify(result, expected)
    if args.output:
        repo = Path(__file__).resolve().parents[2]
        if args.source.suffix != ".json" and args.output.resolve().is_relative_to(repo):
            parser.error("resultado de diário privado deve ficar fora do repositório")
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps({"outcome": result["outcome"], "items": len(result["items"]),
                      "gaps": len(result["gaps"]), "errors": len(result["replay_errors"]), "golden": "ok"}))


if __name__ == "__main__":
    main()
