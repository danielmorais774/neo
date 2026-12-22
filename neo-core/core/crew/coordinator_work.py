"""Prepara o acordo curto da Oficina a partir de um pedido e de uma referência da sala."""

from __future__ import annotations

import re
from types import SimpleNamespace

from core.crew import bot_access, coordinator_intake as intake
from core.crew.planner_intake import mensagem_visivel
from core.crew.stage import Carta, Criterio
from core.zion.cliente import ZionIndisponivel, ZionRecusou

_ID = re.compile(r"(?:tsk|fai)_[a-z0-9_]+", re.I)
_ACEITE = re.compile(r"^#{1,6}\s+(?:crit[eé]rios\s+de\s+aceite|aceite)\s*:?\s*$", re.I | re.M)
_LISTA = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(.+)$")
_NATIVOS = {"claude", "codex"}


def inspect_options(agreement):
    correction = agreement.get("correcao")
    if not correction:
        return {"review": True, "planner": True}
    roles = correction["roles"]
    review = roles["reviewer"]
    return {"review": review is not None, "planner": True, "correction": {
        "writer": roles["writer"]["provider"], "reviewer": review["provider"] if review else None,
        "tests_optional": correction["tests_optional"],
    }}

PERGUNTAS = {
    "destinatario": "Qual bot da sala deve receber o pedido?",
    "pedido": "Qual alteração você quer entregar?",
    "executor": "Qual bot da sala, com Dev local, deve implementar?",
    "revisor": "Qual bot da sala deve fazer a revisão?",
    "autorrevisao": "Escolha outro bot para revisar a alteração.",
    "referencia": "Qual é o ticket que devo corrigir?",
    "referencia_ambigua": "Há mais de um ticket com essa referência. Qual é o ID do ticket?",
    "referencia_indisponivel": "Não consegui confirmar os critérios no Zion. Qual é o ID do ticket da sala?",
    "criterios": "Quais são os critérios de aceite? Inclua-os no ticket ou no pedido.",
    "alvo": "Em qual repositório da sala você autoriza a correção?",
}


def participantes(roster: list[dict], *, read_only=False) -> dict[str, SimpleNamespace]:
    return {
        str(bot["id"]): SimpleNamespace(id=bot["id"], provider=bot["provider"],
                                       permission_profile=bot["spec"].get("permission_profile", "readonly"),
                                       zion=bot_access.BotAccess.from_spec(bot["spec"]).allow_zion,
                                       revision=bot["spec"].get("profile_revision", 0))
        for bot in roster
        if not read_only and bot["enabled"] and bot["provider"] in _NATIVOS
        and not bot["spec"].get("published_scope") and bot_access.BotAccess.from_spec(bot["spec"]).allow_repo
    }


def elegivel(bot, ref, *, writer=False) -> bool:
    return (bot is not None and bot.provider == ref["provider"] and bot.revision == ref["revision"]
            and (not writer or bot.permission_profile == "writer")
            and (not ref["zion"] or bot.zion))


def _ref(bot):
    return {"id": str(bot.id), "provider": bot.provider, "revision": bot.revision, "zion": bot.zion}


def _preferido(bots, provider):
    candidates = sorted(bots, key=lambda bot: (bot.provider != provider, str(bot.id)))
    return candidates[0] if candidates else None


def papeis(resultado, bots):
    writer = (bots.get(resultado.executor) if resultado.executor else
              _preferido([b for b in bots.values() if b.permission_profile == "writer"], "claude"))
    if writer is None:
        return None, "executor"
    review = None
    if resultado.fluxo == "corrigir_e_revisar":
        review = (bots.get(resultado.revisor) if resultado.revisor else
                  _preferido([b for b in bots.values() if b.id != writer.id], "codex"))
        if review is None:
            return None, "revisor"
        if review.id == writer.id:
            return None, "autorrevisao"
    return {"writer": _ref(writer), "reviewer": _ref(review) if review else None}, None


def _criterios(body):
    if not isinstance(body, str) or not (section := _ACEITE.search(body)):
        return []
    block = re.split(r"^#{1,6}\s+", body[section.end():], maxsplit=1, flags=re.M)[0]
    return [match[1].strip() for line in block.splitlines() if (match := _LISTA.match(line)) and match[1].strip()]


async def _ticket(zion, domain, ref):
    try:
        if _ID.fullmatch(ref):
            wanted = ref.lower()
        else:
            matches = await zion.chamar("memory_search", {
                "domain": domain, "query": ref, "kinds": ["task", "failure"], "limit": 30,
            })
            pattern = re.compile(rf"^{re.escape(ref)}(?=$|[\s:–—])", re.I)
            ids = {item["id"] for item in (matches.get("results", []) if isinstance(matches, dict) else [])
                   if item.get("domain") == domain and pattern.match(item.get("title") or "")
                   and _ID.fullmatch(item.get("id", ""))}
            if len(ids) > 1:
                return None, "referencia_ambigua"
            if not ids:
                return None, "referencia_indisponivel"
            wanted, = ids
        record = await zion.chamar("record_get", {"id": wanted, "full": True})
    except (ZionIndisponivel, ZionRecusou):
        return None, "referencia_indisponivel"
    if (not isinstance(record, dict) or record.get("domain") != domain or record.get("id") != wanted
            or not isinstance(record.get("title"), str) or not record["title"].strip()
            or record.get("kind") not in ("task", "failure")):
        return None, "referencia_indisponivel"
    return record, None


async def preparar(proposta, mensagem, room, roster, zion):
    settings = room["settings"]
    bots = participantes(roster, read_only=bool(settings.get("read_only")))
    sala = intake.Sala(
        bots=roster, coordenador=settings["planner_id"],
        executores=frozenset(key for key, bot in bots.items() if bot.permission_profile == "writer"),
        revisores=frozenset(bots), referencias={},
        revisao_obrigatoria=bool(settings.get("coordinator_review_required")),
    )
    result = intake.resolver(proposta, mensagem, sala, piloto=True)
    pergunta = result.pergunta if result.pergunta != "referencia_indisponivel" else None
    roles, missing = papeis(result, bots) if not pergunta else (None, None)
    pergunta = pergunta or missing
    title = "Correção da Oficina"
    carta = None
    ticket = result.referencia
    if not pergunta:
        record, pergunta = await _ticket(zion, room["zion_domain"], ticket)
        if record:
            ticket = record["id"]
            title = record["title"][:120]
            items = _criterios(mensagem_visivel(mensagem)) or _criterios(record.get("body"))
            if not items or len(items) > 40 or any(len(i) > 1000 for i in items) or len(set(items)) != len(items):
                pergunta = "criterios"
            else:
                carta = Carta(objetivo=title, criterios=[
                    Criterio(id=f"C{index}", texto=item, verificacao="Conferir no commit e nas evidências da suíte da sala.")
                    for index, item in enumerate(items, 1)
                ])
    return {"title": title, "carta": carta, "pergunta": pergunta, "contract": {
        "ticket": ticket, "roles": roles, "review": result.fluxo == "corrigir_e_revisar",
        "tests_optional": bool(settings.get("coordinator_tests_optional")
                               and not re.search(r"\b(?:testes?|testar|su[ií]te)\b", mensagem_visivel(mensagem), re.I)),
    }}
