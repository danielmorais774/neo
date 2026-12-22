"""Uma pesquisa do GPT Researcher, num processo só.

Chamado pela API (``app.py``) com a pasta da pesquisa e um ambiente PRÓPRIO
(credencial com o job, retriever, idioma, limites). Matar este processo é
cancelar de verdade: o gasto de LLM para junto.

Grava na pasta:
- ``estado.json``: rodando → concluida | falhou, com início, fim, fontes e custo;
- ``relatorio.md``: o relatório;
- ``eventos.jsonl``: os eventos do SDK (subconsulta, fonte recebida), para o
  progresso no Neo.
"""

from __future__ import annotations

import asyncio
import json
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _gravar(pasta: Path, nome: str, conteudo: str) -> None:
    tmp = pasta / f".{nome}.tmp"
    tmp.write_text(conteudo, encoding="utf-8")
    tmp.replace(pasta / nome)


def _estado(pasta: Path, **campos) -> None:
    atual = json.loads((pasta / "estado.json").read_text()) if (pasta / "estado.json").exists() else {}
    atual.update(campos)
    _gravar(pasta, "estado.json", json.dumps(atual, ensure_ascii=False, indent=2))


async def pesquisar(pasta: Path) -> None:
    pedido = json.loads((pasta / "pedido.json").read_text())
    eventos = open(pasta / "eventos.jsonl", "a", encoding="utf-8")

    def observar(evento: str, **campos) -> None:
        linha = {"t": _agora(), "evento": evento}
        linha.update({k: v for k, v in campos.items() if isinstance(v, (str, int, float, bool)) or v is None})
        eventos.write(json.dumps(linha, ensure_ascii=False) + "\n")
        eventos.flush()

    from gpt_researcher import GPTResearcher

    pesquisador = GPTResearcher(
        query=pedido["consulta"],
        report_type=pedido.get("tipo") or "research_report",
        report_source="web",
        verbose=False,
        research_observer=observar,
    )
    observar("neo_fase", fase="buscando")
    await pesquisador.conduct_research()
    observar("neo_fase", fase="escrevendo")
    # O formato do relatório é do Neo (core/pesquisa/prompts.py): o prompt padrão
    # do SDK trata TOTAL_WORDS como mínimo e escreveu 1181 palavras num pedido curto.
    relatorio = await pesquisador.write_report(custom_prompt=pedido.get("prompt_relatorio") or "")
    _gravar(pasta, "relatorio.md", relatorio or "")
    _estado(
        pasta,
        status="concluida" if (relatorio or "").strip() else "falhou",
        erro=None if (relatorio or "").strip() else "relatório vazio",
        fim=_agora(),
        fontes=pesquisador.get_source_urls(),
        custo_estimado_usd=pesquisador.get_costs(),
    )
    eventos.close()


def main() -> int:
    pasta = Path(sys.argv[1])
    try:
        asyncio.run(pesquisar(pasta))
        return 0
    except Exception as exc:  # noqa: BLE001 — o motivo vai para o estado, não some
        _estado(pasta, status="falhou", erro=f"{type(exc).__name__}: {exc}"[:2000], fim=_agora(),
                rastro=traceback.format_exc()[-4000:])
        return 1


if __name__ == "__main__":
    sys.exit(main())
