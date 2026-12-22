"""As três tools do Neo para ler o Zion (docs/zion-integracao-plan.md §7.2).

O Zion é a memória de TRABALHO do Daniel: os projetos (com a pasta de cada um
no Mac), e o que os agentes dele (Claude Code, Codex) aprenderam e deixaram
pendente em cada um. O PKS continua sendo a memória PESSOAL. As descriptions
dizem isso, porque é o modelo que escolhe entre as duas.

Só leitura, por construção: o neo-core fala com o ``neo-zion``, que roda com
``--read-only`` e a pasta montada ``:ro``. Este arquivo nem conhece tool de
escrita do Zion.

Liga/desliga em ``[zion] consulta_habilitada`` (``config/neo.toml``), lido a
cada turno. Desligada, as tools somem do cérebro e do roteador
(:func:`visivel`) e o executor recusa.

Registro nos DOIS lugares (gotcha do cofre e do e-mail): registry + executor no
``api/main.py`` e a entrada no ``cognitive_tools_for``. O executor fala os dois
contratos (``execute`` e ``execute_tool_call``).

O resultado chega ao modelo NA LÍNGUA DO NEO (docs/alcance-e-memoria-do-agente-plan.md,
C2): o Zion foi escrito para o Claude Code no Mac, e as dicas dele (``next``,
``omitted``) citam as tools dele, com argumentos que o Neo não tinha, e mandam "ler o
arquivo" — um arquivo do Mac, que o servidor não alcança. Medido 28/11: 36 dicas em 5
turnos, nenhuma executável; na session-ff2477c3 o Neo foi ler o plano pelo navegador
com file://, com o corpo inteiro guardado no próprio Zion. Agora:

- as tools espelham a leitura do Zion (``sort``/``since``/``status``/``limit`` na
  busca; ``full``/``secao``/``checkpoints`` no ``zion_get``);
- toda dica é traduzida em código para uma chamada do Neo, e a que não tem
  equivalente sai (``tests/zion/test_zion_ponteiros.py`` trava o contrato);
- filtro de tipo inválido é erro com a lista, não resultado vazio;
- documento grande volta como sumário + seção (``shared/secoes_markdown.py``),
  nunca cortado no começo.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from typing import Any

from core.zion.cliente import ClienteZion, ZionIndisponivel, ZionRecusou
from shared import ToolCall, ToolParameter, ToolResult, ToolSchema
from shared import secoes_markdown
from shared.alcance import MAC, lugar_do_caminho

logger = logging.getLogger(__name__)

# A fronteira entre as duas memórias é pela ORIGEM do registro, não pelo assunto:
# tarefa pessoal que o Daniel tocou com os agentes fica no Zion, e a versão
# anterior ("a vida pessoal fica no PKS") mandava o modelo embora do Zion num
# pedido sobre essa tarefa (fai_20261207_mfnz).
_FRONTEIRA = (
    "O Zion guarda o que os agentes (Claude Code, Codex) fizeram COM o Daniel: "
    "projetos, decisões, falhas, planos e sessões, inclusive tarefa pessoal que ele "
    "tocou com eles. Fato pessoal que ele te contou (preferência, pessoa, rotina) fica "
    "no PKS (search_pks)."
)

ZION_TOOLS: list[ToolSchema] = [
    ToolSchema(
        name="zion_overview",
        description=(
            "Abre o Zion, a memória de TRABALHO do Daniel, onde os agentes dele (Claude "
            "Code, Codex) guardam o que sabem de cada projeto. SEM `domain`: a lista de "
            "projetos (domains), com a pasta de cada um no Mac dele e o remote do git — "
            "para 'quais projetos eu tenho', 'onde fica o projeto X'. COM `domain` (o slug "
            "que a lista devolve): o resumo daquele projeto — regras, falhas abertas, "
            "planos e em que fase estão, sessões para retomar, memórias recentes. "
            + _FRONTEIRA
            + " Só leitura."
        ),
        router_summary=(
            "Memória de trabalho do Daniel (Zion): projetos, pasta de cada um no Mac, "
            "regras, falhas, planos"
        ),
        module="zion",
        execution="server-side",
        timeout=30,
        fonte="memoria",
        parameters={
            "domain": ToolParameter(
                type="string",
                description=(
                    "Slug do projeto, como a lista devolve (ex.: 'neo'). Omita para "
                    "listar os projetos."
                ),
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="zion_search",
        description=(
            "Busca no Zion, a memória de TRABALHO do Daniel: memórias (decisões, "
            "armadilhas, regras, procedimentos, referências, estado), planos, tarefas, "
            "falhas e sessões dos agentes. Para 'o que decidimos sobre Y', 'teve falha "
            "com Z', 'qual é a regra de W', 'em que pé está o plano P'. Para 'o último / o "
            "mais recente …' use sort='recent' (lista pela data; a query fica opcional). O "
            "resultado traz `confidence`; se não for 'high', siga o `next` (já vem com as "
            "chamadas prontas) ou abra um id com zion_get. " + _FRONTEIRA
        ),
        router_summary="Busca decisões, regras, falhas e planos dos projetos do Daniel no Zion",
        module="zion",
        execution="server-side",
        timeout=30,
        fonte="memoria",
        parameters={
            "query": ToolParameter(
                type="string",
                description="O que procurar, em palavras-chave. Opcional com sort='recent'.",
                required=False,
            ),
            "domain": ToolParameter(
                type="string",
                description="Slug do projeto, para buscar só nele (opcional).",
                required=False,
            ),
            "kinds": ToolParameter(
                type="array",
                description=(
                    "Filtro de tipo (opcional): memory, plan, task, failure, session, ou "
                    "um tipo de memória (decision, gotcha, rule, procedure, reference, state)."
                ),
                required=False,
                items={"type": "string"},
            ),
            "sort": ToolParameter(
                type="string",
                description="'relevance' (padrão) ou 'recent' (pela data, mais novo primeiro).",
                enum=["relevance", "recent"],
                required=False,
            ),
            "since": ToolParameter(
                type="string",
                description="Só o que mudou desde esta data (ISO, ex.: '2026-11-20').",
                required=False,
            ),
            "status": ToolParameter(
                type="array",
                description="Filtro de estado (ex.: active, paused, open, in_progress).",
                required=False,
                items={"type": "string"},
            ),
            "limit": ToolParameter(
                type="integer",
                description="Quantos registros trazer (padrão do Neo; no máximo 20).",
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="zion_get",
        description=(
            "Abre um registro do Zion pelo id que apareceu numa busca ou num resumo "
            "(mem_…, pln_…, fai_…, tsk_…, ses_…), ou um projeto pelo slug. Volta "
            "compacto, e `omitted` diz o que ficou de fora e a chamada que traz. O corpo "
            "de um plano copiado de um .md fica GUARDADO no Zion: secao='4.2' traz só "
            "aquela seção (pelo número ou pelo título); full=true traz o corpo (grande "
            "demais, volta o sumário com as seções). Só leitura."
        ),
        router_summary="Abre um registro do Zion pelo id (mem_, pln_, fai_, tsk_, ses_)",
        module="zion",
        execution="server-side",
        timeout=30,
        fonte="memoria",
        parameters={
            "id": ToolParameter(
                type="string",
                description="O id exato, como apareceu num resultado do Zion. Nunca invente.",
                required=True,
            ),
            "secao": ToolParameter(
                type="string",
                description=(
                    "Uma seção do corpo, pelo número ('4.2', '§4.4', 'F1') ou por parte do "
                    "título. Volta só ela."
                ),
                required=False,
            ),
            "full": ToolParameter(
                type="boolean",
                description="true: o registro inteiro, com o corpo (grande demais, volta o sumário).",
                required=False,
            ),
            "checkpoints": ToolParameter(
                type="integer",
                description="Numa sessão: quantos checkpoints trazer por inteiro (padrão 3).",
                required=False,
            ),
        },
    ),
]

ZION_TOOL_NAMES = frozenset(t.name for t in ZION_TOOLS)


def consulta_ligada() -> bool:
    """``[zion] consulta_habilitada`` do neo.toml. Sem ajustes legíveis, desligada."""
    try:
        from shared.ajustes import ajustes

        return bool(ajustes().zion.consulta_habilitada)
    except Exception:  # noqa: BLE001 — na dúvida, a memória dele fica fechada
        return False


def visivel(nome: str) -> bool:
    """Esta tool pode aparecer neste turno? (as do Zion só com a consulta ligada)"""
    return nome not in ZION_TOOL_NAMES or consulta_ligada()


def _texto(valor: Any) -> str:
    return str(valor or "").strip()


#: Os tipos que a busca do Zion conhece: os de registro e os de memória.
KINDS = (
    "memory", "plan", "task", "failure", "session",
    "decision", "gotcha", "rule", "procedure", "reference", "state",
)
#: O prefixo do id, e plurais: o classificador copia "pln" do `pln_…` e o Zion, em
#: vez de recusar, devolvia vazio ("no word matched") — e o Neo concluía que o plano
#: não existia (session-274353e9).
_KIND_ALIAS = {
    "mem": "memory", "pln": "plan", "fai": "failure", "tsk": "task", "ses": "session",
    "memories": "memory", "plans": "plan", "tasks": "task", "failures": "failure",
    "sessions": "session", "decisions": "decision", "gotchas": "gotcha", "rules": "rule",
    "procedures": "procedure", "references": "reference", "states": "state",
    "plano": "plan", "planos": "plan", "falha": "failure", "falhas": "failure",
    "tarefa": "task", "tarefas": "task", "sessao": "session", "sessão": "session",
    "regra": "rule", "regras": "rule", "decisao": "decision", "decisão": "decision",
}
_LIMITE_MAX = 20


def normalizar_kinds(kinds: Any) -> list[str]:
    """Os tipos pedidos, com apelido resolvido. Tipo desconhecido levanta com a lista."""
    if isinstance(kinds, str):
        kinds = kinds.replace(";", ",").split(",")
    if not isinstance(kinds, list):
        return []
    saida: list[str] = []
    for k in kinds:
        bruto = _texto(k).lower()
        if not bruto:
            continue
        tipo = _KIND_ALIAS.get(bruto, bruto)
        if tipo not in KINDS:
            raise ValueError(
                f"tipo '{bruto}' não existe no Zion. Use um destes em `kinds`: {', '.join(KINDS)}."
            )
        if tipo not in saida:
            saida.append(tipo)
    return saida


def _texto_lista(valor: Any) -> list[str]:
    if isinstance(valor, str):
        valor = valor.replace(";", ",").split(",")
    if not isinstance(valor, list):
        return []
    return [_texto(v) for v in valor if _texto(v)]


def traduzir(nome: str, argumentos: dict[str, Any] | None, *, limite_busca: int) -> tuple[str, dict[str, Any]]:
    """(tool do Zion, argumentos) para uma tool do Neo. Levanta ``ValueError`` com a correção."""
    args = argumentos or {}
    if nome == "zion_overview":
        dominio = _texto(args.get("domain"))
        return ("context_get", {"domain": dominio}) if dominio else ("domain_list", {})
    if nome == "zion_search":
        query = _texto(args.get("query"))
        sort = _texto(args.get("sort")).lower()
        if sort and sort not in ("relevance", "recent"):
            raise ValueError("`sort` é 'relevance' ou 'recent'.")
        if not query and sort != "recent":
            raise ValueError("diga o que procurar em `query`, ou use sort='recent' para listar pela data.")
        try:
            limite = int(args.get("limit") or limite_busca)
        except (TypeError, ValueError):
            limite = limite_busca
        saida: dict[str, Any] = {"limit": max(1, min(limite, _LIMITE_MAX))}
        if query:
            saida["query"] = query
        if sort:
            saida["sort"] = sort
        dominio = _texto(args.get("domain"))
        if dominio:
            saida["domain"] = dominio
        kinds = normalizar_kinds(args.get("kinds"))
        if kinds:
            saida["kinds"] = kinds
        desde = _texto(args.get("since"))
        if desde:
            saida["since"] = desde
        status = _texto_lista(args.get("status"))
        if status:
            saida["status"] = status
        return "memory_search", saida
    if nome == "zion_get":
        ident = _texto(args.get("id"))
        if not ident:
            raise ValueError("passe em `id` um id que apareceu num resultado do Zion.")
        saida = {"id": ident}
        # A seção sai do corpo inteiro: ela é recortada aqui, não no Zion.
        if _sim(args.get("full")) or _texto(args.get("secao")):
            saida["full"] = True
        try:
            checkpoints = int(args.get("checkpoints") or 0)
        except (TypeError, ValueError):
            checkpoints = 0
        if checkpoints > 0:
            saida["checkpoints"] = checkpoints
        return "record_get", saida
    raise ValueError(f"tool desconhecida: {nome}")


def _sim(valor: Any) -> bool:
    if isinstance(valor, str):
        return valor.strip().lower() in ("true", "1", "sim", "yes")
    return bool(valor)


# ── ponteiros: as dicas do Zion na língua do Neo ─────────────────────────────

#: Tool do Zion → tool do Neo, e os argumentos que a do Neo aceita.
_TOOL_DO_NEO = {
    "memory_search": "zion_search",
    "record_get": "zion_get",
    "context_get": "zion_overview",
    "domain_list": "zion_overview",
}
_ARGS_DO_NEO = {t.name: set(t.parameters) for t in ZION_TOOLS}


def _ponteiro(chamada: Any, *, record_id: str = "") -> dict[str, Any] | None:
    """Uma dica ``{"tool", "args"}`` do Zion como chamada do Neo, ou ``None`` se não tem."""
    if not isinstance(chamada, dict):
        return None
    neo = _TOOL_DO_NEO.get(str(chamada.get("tool") or ""))
    if neo is None:
        return None
    args = dict(chamada.get("args") or {})
    if "kinds" in args:
        try:
            kinds = normalizar_kinds(args.pop("kinds"))
        except ValueError:
            kinds = []
        if kinds:
            args["kinds"] = kinds
    if neo == "zion_get" and record_id and not args.get("id"):
        args["id"] = record_id
    aceitos = _ARGS_DO_NEO[neo]
    return {"tool": neo, "args": {k: v for k, v in args.items() if k in aceitos}}


def _onde(caminho: str) -> str:
    if lugar_do_caminho(caminho) == MAC:
        return "no Mac do Daniel: o servidor (onde você roda) não abre este caminho"
    return ""


def traduzir_ponteiros(valor: Any) -> Any:
    """O resultado do Zion com as dicas reescritas para as tools do Neo.

    - ``next``: cada dica vira chamada do Neo; sem equivalente (``record_related``), sai.
    - ``omitted``: a chamada que traz o que foi cortado vira a do Neo. O corpo de
      plano copiado de um .md ("read that file") passa a apontar para a cópia que o
      Zion guarda — ``zion_get(id, secao=…)`` —, não para o arquivo do Mac.
    - ``source_path`` do Mac ganha ``source_onde`` dizendo que o servidor não o abre.
    - ``brief`` (texto): os nomes das tools do Zion citados viram os do Neo.
    """
    if not isinstance(valor, dict):
        return valor
    saida = dict(valor)
    record_id = str(saida.get("id") or "")
    if isinstance(saida.get("next"), list):
        dicas = []
        for dica in saida["next"]:
            traduzida = _ponteiro(dica)
            if traduzida is None:
                continue
            if isinstance(dica, dict) and dica.get("why"):
                traduzida["why"] = dica["why"]
            dicas.append(traduzida)
        if dicas:
            saida["next"] = dicas
        else:
            saida.pop("next")
    if isinstance(saida.get("omitted"), dict):
        cortes: dict[str, Any] = {}
        for campo, corte in saida["omitted"].items():
            if not isinstance(corte, dict):
                cortes[campo] = corte
                continue
            novo = dict(corte)
            chamada = _ponteiro(corte.get("call"), record_id=record_id)
            motivo = str(corte.get("reason") or "")
            if campo == "body" and "read that file" in motivo:
                novo["reason"] = (
                    "o corpo é a cópia do .md que o Zion GUARDA; o arquivo original "
                    "está no Mac do Daniel, que o servidor não abre — leia a cópia"
                )
                chamada = {"tool": "zion_get", "args": {"id": record_id, "secao": "<número ou título da seção>"}}
                novo["alt"] = {"tool": "zion_get", "args": {"id": record_id, "full": True}}
            if chamada:
                novo["call"] = chamada
            else:
                novo.pop("call", None)
            cortes[campo] = novo
        saida["omitted"] = cortes
    caminho = str(saida.get("source_path") or "")
    if caminho and _onde(caminho):
        saida["source_onde"] = _onde(caminho)
    if isinstance(saida.get("brief"), str):
        saida["brief"] = re.sub(
            r"\b(memory_search|record_get|context_get)\(",
            lambda m: _TOOL_DO_NEO[m.group(1)] + "(",
            saida["brief"],
        )
    return saida


def _corpo_por_partes(valor: dict[str, Any], args: dict[str, Any], *, max_chars: int, max_titulos: int) -> dict[str, Any]:
    """``zion_get`` com ``secao``/``full``: a seção pedida, ou o corpo, ou o sumário.

    Nada vai para disco: o corpo vem do Zion a cada pedido (uma ida local, ~50 ms) e
    o recorte é feito em memória.
    """
    corpo = valor.get("body")
    if not isinstance(corpo, str) or not corpo.strip():
        return valor
    cabeca = {k: valor[k] for k in ("id", "kind", "domain", "title", "status", "updated_at", "source_relpath") if k in valor}
    pedida = _texto(args.get("secao"))
    if pedida:
        achada = secoes_markdown.achar(corpo, pedida)
        if achada is None:
            # Seção que não existe não é erro: o modelo recebe o documento (ou o
            # sumário, se não couber) e o aviso. A versão de erro cortava a lista
            # de seções em 600 caracteres e, em documento sem títulos, dizia só
            # "Seções: " — o modelo chutava outro nome (session-2d66817b).
            saida = _inteiro_ou_sumario(valor, corpo, max_chars=max_chars, max_titulos=max_titulos)
            titulos = [l.strip() for l in secoes_markdown.sumario(corpo, max_titulos)]
            veio = (
                "o sumário" if "sumario" in saida
                else "o começo do documento" if "aviso" in saida
                else "o documento inteiro"
            )
            saida["aviso_secao"] = (
                f"não há seção '{pedida}' neste documento"
                + (f" (seções: {' | '.join(titulos)})" if titulos else ", que não tem seções")
                + f": veio {veio}. Não peça outra seção dele"
                + (" que não esteja nessa lista." if titulos else ".")
            )
            return saida
        texto = secoes_markdown.trecho(corpo, achada)
        saida = {**cabeca, "secao": achada.titulo, "linhas": f"{achada.linha_ini}–{achada.linha_fim}", "texto": texto}
        if len(json.dumps(saida, ensure_ascii=False)) > max_chars:
            dentro = secoes_markdown.sumario(texto, max_titulos)[1:]
            saida["texto"] = texto[: max(500, max_chars - 1500)]
            saida["aviso"] = (
                f"a seção tem {len(texto)} caracteres, mais que o teto: veio o começo. "
                + ("Peça uma subseção: " + " | ".join(l.strip() for l in dentro) if dentro else "")
            )
        return saida
    return _inteiro_ou_sumario(valor, corpo, max_chars=max_chars, max_titulos=max_titulos)


def _inteiro_ou_sumario(valor: dict[str, Any], corpo: str, *, max_chars: int, max_titulos: int) -> dict[str, Any]:
    """``full=true``: o registro inteiro se couber; senão, sem o corpo e com o sumário."""
    if len(json.dumps(valor, ensure_ascii=False)) <= max_chars:
        return dict(valor)
    sem_corpo = {k: v for k, v in valor.items() if k != "body"}
    sumario = secoes_markdown.sumario(corpo, max_titulos)
    if not sumario:
        # Sem títulos não há seção para pedir: vai o começo do corpo.
        sobra = max(500, max_chars - len(json.dumps(sem_corpo, ensure_ascii=False)) - 300)
        sem_corpo["body"] = corpo[:sobra]
        sem_corpo["aviso"] = (
            f"o corpo tem {len(corpo)} caracteres, mais que o teto de {max_chars}, e não "
            "tem seções: veio o começo."
        )
        return sem_corpo
    sem_corpo["sumario"] = sumario
    sem_corpo["aviso"] = (
        f"o corpo tem {len(corpo)} caracteres, mais que o teto de {max_chars}: veio o "
        "sumário. Peça a seção com zion_get(id, secao='<número ou título>')."
    )
    return sem_corpo


def _assinatura_da_busca(valor: Any) -> str | None:
    """Os ids que a busca devolveu, em hash curto. None quando não há lista."""
    if not isinstance(valor, dict) or "error" in valor:
        return None
    itens = valor.get("results")
    if not isinstance(itens, list):
        return None
    ids = sorted({str(i.get("id")) for i in itens if isinstance(i, dict) and i.get("id")})
    return hashlib.sha256(json.dumps(ids).encode()).hexdigest()[:16]


def caber(valor: Any, max_chars: int) -> dict[str, Any]:
    """O resultado do Zion como resultado de tool, dentro do teto de caracteres.

    Erro do próprio Zion (``{"error": código, "message": …}``, ex. id que não
    existe) vira ``ok: false`` com a mensagem dele, que já diz o que fazer.
    """
    if isinstance(valor, dict) and isinstance(valor.get("error"), str) and "message" in valor:
        return {"ok": False, "error": f"{valor['error']}: {valor.get('message')}"[:600]}
    texto = json.dumps(valor, ensure_ascii=False)
    if len(texto) <= max_chars:
        return {"ok": True, "zion": valor}
    return {
        "ok": True,
        "zion_cortado": texto[:max_chars],
        "aviso": (
            f"resultado cortado em {max_chars} de {len(texto)} caracteres. Peça algo mais "
            "específico (domain, kinds) ou abra um id com zion_get."
        ),
    }


def _max_titulos() -> int:
    try:
        from shared.ajustes import ajustes

        return int(ajustes().tool_output.sumario_max_titulos)
    except Exception:  # noqa: BLE001
        return 60


class ZionToolExecutor:
    """Executa ``zion_overview``/``zion_search``/``zion_get`` contra o ``neo-zion``.

    O cliente é refeito quando a URL ou o prazo mudam no neo.toml. Nunca levanta:
    Zion fora do ar vira ``{"ok": false, "error": "a memória do Zion não respondeu: …"}``.
    """

    def __init__(self, *, transport: Any = None) -> None:
        self._transport = transport
        self._cliente: ClienteZion | None = None

    def _cliente_para(self, url: str, timeout_s: float) -> ClienteZion:
        atual = self._cliente
        if atual is None or atual.url != url or atual.timeout_s != timeout_s:
            atual = ClienteZion(url, timeout_s=timeout_s, transport=self._transport)
            self._cliente = atual
        return atual

    async def execute(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        from shared.ajustes import ajustes

        cfg = ajustes().zion
        if not cfg.consulta_habilitada:
            return {
                "ok": False,
                "error": "a consulta ao Zion está desligada ([zion] consulta_habilitada no neo.toml).",
            }
        try:
            tool_zion, args = traduzir(tool_name, arguments, limite_busca=cfg.limite_busca)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        try:
            valor = await self._cliente_para(cfg.url, cfg.timeout_s).chamar(tool_zion, args)
        except ZionIndisponivel as exc:
            logger.warning("[zion] %s → %s: %s", tool_name, tool_zion, exc)
            return {"ok": False, "error": f"a memória do Zion não respondeu: {exc}"[:500]}
        except ZionRecusou as exc:
            return {"ok": False, "error": f"o Zion recusou a chamada: {exc}"[:500]}
        except Exception as exc:  # noqa: BLE001 — nunca derruba o turno
            logger.exception("[zion] %s falhou", tool_name)
            return {"ok": False, "error": f"falha ao consultar o Zion: {exc}"[:400]}
        assinatura = _assinatura_da_busca(valor) if tool_name == "zion_search" else None
        if tool_name == "zion_get" and isinstance(valor, dict) and "error" not in valor:
            if _texto((arguments or {}).get("secao")) or _sim((arguments or {}).get("full")):
                valor = _corpo_por_partes(
                    valor, arguments or {}, max_chars=cfg.max_chars,
                    max_titulos=_max_titulos(),
                )
        saida = caber(traduzir_ponteiros(valor), cfg.max_chars)
        if assinatura is not None and saida.get("ok"):
            # O laço do cognitivo reconhece a busca que trouxe o mesmo conjunto
            # (rodada sem ganho → troca de fonte). Calculada antes do corte: o
            # resultado cortado chega ao modelo como texto e não tem lista.
            saida["assinatura_acertos"] = assinatura
        return saida

    async def execute_tool_call(self, tool_call: ToolCall) -> ToolResult:
        start = asyncio.get_event_loop().time()
        result = await self.execute(tool_call.name, tool_call.arguments or {})
        return ToolResult(
            tool_call_id=tool_call.id,
            name=tool_call.name,
            result=result,
            error=None if result.get("ok") else str(result.get("error") or "")[:500],
            execution_time=asyncio.get_event_loop().time() - start,
        )
