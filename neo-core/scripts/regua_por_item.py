"""Régua do rótulo ``conjunto``: quem acha os pedidos que cobrem um conjunto de itens?

docs/busca-por-item-plan.md (F0) e docs/cobertura-do-conjunto-plan.md (F0/F1). O corpus
(``scripts/corpus/por_item.json``) guarda só o id e o rótulo das mensagens reais: o texto é
lido do banco na hora e não é impresso. Os exemplos sintéticos trazem o texto, porque foram
escritos para a régua.

Rótulos do corpus: ``imagem``/``audio``/``pagina`` (uma busca por item), ``pasta`` (ler todo
arquivo de uma pasta do Mac), ``anexos`` (ler todo anexo da mensagem) e ``nao``.

Detectores:
  • ``regex``: a linha de base da busca por item ("de cada", "cada um", "separado"). Só
    responde pelos rótulos de busca; pasta e anexos contam como negativos para ele;
  • ``rede``: só o código de ``core/cobertura/rotulo.py``, sem o modelo (pasta e anexos);
  • ``classificador`` (``--classificador``): o ``IntentRouter`` de verdade, mesmo prompt e
    mesmo modelo do servidor, lendo o campo ``conjunto``. Os anexos da mensagem real vêm do
    ``metadata["attachments"]`` dela, como no turno (o bloco "ARQUIVOS ANEXADOS NESTA
    MENSAGEM"); os sintéticos trazem os nomes no campo ``anexos``. Cada caso é uma chamada
    ao modelo;
  • ``classificador+codigo``: o rótulo que o turno usa (``conjunto_do_pedido``), sobre as
    MESMAS respostas do classificador.

    docker exec -w /app neo-core python scripts/regua_por_item.py
    docker exec -w /app neo-core python scripts/regua_por_item.py --classificador --erros
    docker exec -w /app neo-core python scripts/regua_por_item.py --classificador --grupos reais,sinteticos

``--prompt-de <arquivo>`` troca o prompt do classificador por outro (mesmo molde do
``ROUTER_SYSTEM_PROMPT``) para comparar uma variante antes de publicá-la.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CORPUS = Path(__file__).resolve().parent / "corpus" / "por_item.json"

#: Rótulo do corpus → valor do campo ``conjunto`` do classificador.
CONJUNTO_DO_ROTULO = {
    "nao": "nao",
    "imagem": "busca_imagem",
    "audio": "busca_audio",
    "pagina": "busca_pagina",
    "pasta": "pasta",
    "anexos": "anexos",
}
_BUSCA = frozenset({"imagem", "audio", "pagina"})

_CADA = re.compile(
    r"\b(?:de|pra|para|por) cada\b|\bcada (?:um|uma)\b|\buma? por\b|\bseparad[oa]s?\b|\bindividualmente\b"
)


@dataclass
class Caso:
    ident: str
    texto: str
    rotulo: str
    anexos: list[str] = field(default_factory=list)


def regex(caso: Caso) -> str:
    """Linha de base: frase que reparte o pedido ("de cada", "cada um", "separado")."""
    sem_acento = unicodedata.normalize("NFKD", caso.texto.lower()).encode("ascii", "ignore").decode()
    return "busca" if _CADA.search(sem_acento) else "nao"


def rede(caso: Caso) -> str:
    """Só o código: o rótulo final quando o classificador não disse nada."""
    from core.cobertura.rotulo import conjunto_do_pedido

    return conjunto_do_pedido(None, caso.texto, len(caso.anexos)) or "nao"


def _eval_router():
    """Reaproveita o registry e a detecção de fallback do eval do roteador."""
    spec = importlib.util.spec_from_file_location("eval_router", ROOT / "scripts" / "eval_router.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["eval_router"] = mod
    spec.loader.exec_module(mod)
    return mod


def _bloco_de_anexos(nomes: list[str]) -> str | None:
    """O bloco que o turno real põe no contexto do classificador (ai_service, anexos frescos)."""
    if not nomes:
        return None
    linhas = [f"- {nome} — arquivo, 120 KB, id=00000000-0000-4000-8000-{n:012d}" for n, nome in enumerate(nomes)]
    return (
        "## ARQUIVOS ANEXADOS NESTA MENSAGEM\n" + "\n".join(linhas)
        + "\n\"esse/este/desse arquivo\" nesta mensagem = o anexo acima: é ele o "
        "alvo do pedido, não um arquivo de outra conversa."
    )


async def classificador(prompt_de: str | None, paralelo: int):
    """O detector do classificador: devolve ``async (Caso) -> rótulo | None`` (None = provider falhou)."""
    ev = _eval_router()
    from core.router import intent_router as router_mod
    from db import AsyncPostgresClient
    from modules.llm_catalog.store import roteador_como_o_servidor
    from shared.config import get_settings

    if prompt_de:
        router_mod.ROUTER_SYSTEM_PROMPT = Path(prompt_de).read_text(encoding="utf-8")
    # Com o banco, o classificador é o que o painel escolheu (``intent_config``), como no servidor.
    router = router_mod.IntentRouter(
        llm_router=(await roteador_como_o_servidor())[0], tool_registry=ev.build_registry(),
        db=AsyncPostgresClient(get_settings().database_url),
    )
    print(f"classificador: {' / '.join(await router._resolve_classifier())}")
    vez = asyncio.Semaphore(paralelo)

    async def detectar(caso: Caso) -> str | None:
        async with vez:
            d = await router.classify(caso.texto, system_context=_bloco_de_anexos(caso.anexos))
        if ev.came_from_fallback(d):
            return None
        return d.conjunto or "nao"

    return detectar


def _ids_de_anexo(metadata: object) -> list[str]:
    """Os anexos DESTA mensagem, como o turno os lê (``metadata["attachments"]``, lista ou JSON)."""
    bruto = metadata.get("attachments") if isinstance(metadata, dict) else None
    if isinstance(bruto, str):
        try:
            bruto = json.loads(bruto)
        except ValueError:
            return []
    if not isinstance(bruto, list):
        return []
    return [str(a.get("file_id") if isinstance(a, dict) else a) for a in bruto if a]


async def _do_banco(ids: list[str]) -> dict[str, tuple[str, list[str]]]:
    """``{id: (texto, nomes dos anexos daquela mensagem)}``."""
    from sqlalchemy import text

    from db import AsyncPostgresClient
    from shared.config import get_settings

    db = AsyncPostgresClient(get_settings().database_url)
    async with db.get_session() as s:
        linhas = (await s.execute(
            text("select id::text, content, msg_metadata from conversation_message where id::text = any(:ids)"),
            {"ids": ids},
        )).all()
        anexos = {i: _ids_de_anexo(md) for i, _, md in linhas}
        todos = sorted({a for lista in anexos.values() for a in lista})
        nomes = dict((await s.execute(
            text("select id::text, name from stored_file where id::text = any(:ids)"), {"ids": todos}
        )).all()) if todos else {}
    return {i: (c, [nomes.get(a, f"anexo-{n + 1}") for n, a in enumerate(anexos[i])]) for i, c, _ in linhas}


@dataclass
class Medida:
    achou: int = 0
    certo: int = 0
    positivos: int = 0
    falsos: int = 0
    negativos: int = 0
    falhou: int = 0
    erros: list[str] = field(default_factory=list)
    disse: dict[str, int] = field(default_factory=dict)


def medir(caso: Caso, disse: str | None, cobre: frozenset[str] | None, m: Medida) -> None:
    """Soma um caso. ``cobre`` = rótulos que o detector diz ver (None = todos)."""
    if disse is None:
        m.falhou += 1
        return
    m.disse[disse] = m.disse.get(disse, 0) + 1
    devia = caso.rotulo != "nao" and (cobre is None or caso.rotulo in cobre)
    viu = disse != "nao"
    m.positivos += devia
    m.negativos += not devia
    m.achou += devia and viu
    m.falsos += viu and not devia
    certo = devia and (disse == CONJUNTO_DO_ROTULO[caso.rotulo] or cobre is not None)
    m.certo += certo
    if devia and not viu:
        m.erros.append(f"{caso.ident} (perdeu {caso.rotulo})")
    elif devia and not certo:
        m.erros.append(f"{caso.ident} ({caso.rotulo} rotulado {disse})")
    elif viu and not devia:
        m.erros.append(f"{caso.ident} (falso positivo: {disse})")


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--erros", action="store_true", help="lista os ids que cada detector errou")
    ap.add_argument("--classificador", action="store_true", help="roda também o classificador (uma chamada por caso)")
    ap.add_argument("--grupos", default="reais,sorteadas,sinteticos", help="grupos do corpus a medir")
    ap.add_argument("--prompt-de", help="arquivo com uma variante do prompt do classificador")
    ap.add_argument("--paralelo", type=int, default=4)
    args = ap.parse_args()
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    pedidos = [g.strip() for g in args.grupos.split(",") if g.strip()]
    reais = [g for g in pedidos if g in ("reais", "sorteadas")]
    banco = await _do_banco([i for g in reais for i in corpus[g]])
    grupos: dict[str, list[Caso]] = {
        g: [Caso(i[:8], banco[i][0], r, banco[i][1]) for i, r in corpus[g].items() if i in banco] for g in reais
    }
    if "sinteticos" in pedidos:
        grupos["sinteticos"] = [
            Caso(f"s{n}", c["texto"], c["rotulo"], c.get("anexos", [])) for n, c in enumerate(corpus["sinteticos"])
        ]
    sumiram = sum(len(corpus[g]) for g in reais) - sum(len(grupos[g]) for g in reais)
    if sumiram:
        print(f"{sumiram} mensagens do corpus não estão mais no banco (conversa apagada)")

    from core.cobertura.rotulo import conjunto_do_pedido

    detectores: list[tuple[str, object, frozenset[str] | None]] = [
        ("regex", regex, _BUSCA), ("rede", rede, frozenset({"pasta", "anexos"})),
    ]
    if args.classificador:
        detectores.append(("classificador", await classificador(args.prompt_de, args.paralelo), None))
        detectores.append(("classificador+codigo", "classificador", None))

    falhas = 0
    respostas: dict[str, list[str | None]] = {}
    for nome, detector, cobre in detectores:
        print(f"== {nome}")
        for grupo, casos in grupos.items():
            if detector == "classificador":
                # As mesmas respostas do modelo, passadas pela conferência do código.
                ditos = [
                    None if d is None else (conjunto_do_pedido(d, c.texto, len(c.anexos)) or "nao")
                    for c, d in zip(casos, respostas[grupo])
                ]
            elif asyncio.iscoroutinefunction(detector):
                ditos = await asyncio.gather(*(detector(c) for c in casos))
                respostas[grupo] = list(ditos)
            else:
                ditos = [detector(c) for c in casos]
            m = Medida()
            for caso, disse in zip(casos, ditos):
                medir(caso, disse, cobre, m)
            if detector != "classificador":
                falhas += m.falhou
            certo = f" (rótulo certo {m.certo})" if cobre is None else ""
            print(
                f"  {grupo:<10} achou {m.achou} de {m.positivos}{certo} · falsos positivos {m.falsos} de {m.negativos}"
                + (f" · provider falhou {m.falhou}" if m.falhou else "")
            )
            if cobre is None:
                print("    disse: " + ", ".join(f"{k}={v}" for k, v in sorted(m.disse.items())))
            if args.erros and m.erros:
                print("    " + ", ".join(m.erros))
    if falhas:
        print(f"ATENÇÃO: {falhas} classificação(ões) vieram do fallback (provider falhou) — rode de novo.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
