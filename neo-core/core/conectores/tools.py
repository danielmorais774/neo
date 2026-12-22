"""Conectores especializados da pesquisa (F10): imagem com licença e dado oficial.

Duas tools do cérebro (prefixo ``neo_``), cada uma com a sua flag em
``[pesquisa.conectores]`` do neo.toml. Ligam só depois do aceite do conector.

- ``neo_imagem_licenciada``: Openverse. Licença, autor e atribuição prontos, e o
  link conferido como imagem.
- ``neo_dado_oficial``: BCB SGS e IBGE SIDRA. Série, período, valor, unidade e fonte,
  conferido nas duas fontes quando as duas publicam a série.

Não usam o sandbox: são HTTP direto a APIs públicas, com o ``User-Agent`` único do
Neo (``fetch.wikimedia_user_agent``).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from shared import ToolParameter, ToolSchema

from core.conectores import dados_oficiais, openverse

logger = logging.getLogger(__name__)

CONECTORES_TOOLS: list[ToolSchema] = [
    ToolSchema(
        # Literal: tests/authority/test_risk_cobre_o_registry.py varre o fonte.
        name="neo_imagem_licenciada",
        description=(
            "Acha imagens que se PODE usar, no Openverse (Creative Commons e domínio público): "
            "devolve a licença, o que ela exige, o autor e uma linha de atribuição pronta, com o "
            "link do arquivo conferido como imagem. Use quando o pedido for imagem/foto/ilustração "
            "'livre', 'com licença', 'para usar no site/slide/post', ou quando for entregar uma "
            "imagem e o direito de uso importar. Para só VER como é algo, use web_search "
            "(category=images). Nunca diga a licença de uma imagem de cabeça: use a desta tool."
        ),
        module="conectores",
        execution="server-side",
        timeout=40,
        parameters={
            "consulta": ToolParameter(
                type="string",
                description="O que a imagem mostra, em poucas palavras (inglês acha mais no catálogo).",
                required=True,
            ),
            "uso": ToolParameter(
                type="string",
                description=(
                    "'comercial' (a licença permite uso comercial), 'modificar' (permite adaptar) ou "
                    "'qualquer' (padrão: sem filtro, a licença vem em cada item)."
                ),
                enum=list(openverse.USO),
                required=False,
            ),
            "quantidade": ToolParameter(
                type="integer", description="Quantas imagens (padrão 5, máx 10).", required=False
            ),
        },
    ),
    ToolSchema(
        name="neo_dado_oficial",
        description=(
            "Valor OFICIAL de um indicador econômico brasileiro, da API do Banco Central (SGS) e do "
            "IBGE (SIDRA), com série, período, valor, unidade e fonte: IPCA (mensal e 12 meses), INPC, "
            "IGP-M, meta da Selic e câmbio PTAX (venda) do dólar, euro, libra, iene, franco suíço, "
            "dólares australiano e canadense e coroas dinamarquesa, norueguesa e sueca. Use SEMPRE "
            "que um número desses entrar na resposta, numa planilha ou num relatório: nunca de memória nem de snippet de busca. Quando o IBGE "
            "também publica a série (IPCA, INPC), as duas fontes são comparadas. Sem `periodo` "
            "devolve o último valor publicado."
        ),
        module="conectores",
        execution="server-side",
        timeout=40,
        parameters={
            "serie": ToolParameter(
                type="string",
                description="Qual indicador.",
                enum=list(dados_oficiais.CHAVES),
                required=True,
            ),
            "periodo": ToolParameter(
                type="string",
                description=(
                    "AAAA-MM (o mês), AAAA-MM-DD (o dia, nas séries diárias) ou AAAA-MM..AAAA-MM "
                    "(intervalo). Omita para o último publicado. Ex.: '2025-10' = IPCA de outubro de 2025."
                ),
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="neo_codigo_trecho",
        description=(
            "Mostra ONDE um projeto de código aberto implementa algo, numa VERSÃO exata, com o trecho "
            "e o permalink: acha o repositório oficial pelo pacote (PyPI/npm) ou pelo nome, avisa se o "
            "repositório é fork e lê o oficial, clona a tag da versão pedida e localiza a definição. "
            "Use para 'onde o X implementa Y', 'mostre o código de Y na versão Z', 'como Y funciona por "
            "dentro'. Sem `versao`, lê a branch padrão (diga isso). Nunca monte link de código de "
            "cabeça: use o `permalink` desta tool."
        ),
        module="conectores",
        execution="server-side",
        timeout=240,
        parameters={
            "simbolo": ToolParameter(
                type="string",
                description="Função, classe ou método (ex.: 'Depends', 'APIRouter.include_router').",
                required=True,
            ),
            "pacote": ToolParameter(
                type="string",
                description="Nome do pacote no PyPI ou npm (ex.: 'fastapi', 'express'). Use este OU `repo`.",
                required=False,
            ),
            "ecossistema": ToolParameter(
                type="string", description="Onde o pacote está publicado.", enum=["pypi", "npm"], required=False
            ),
            "repo": ToolParameter(
                type="string",
                description="Repositório, quando ele citar (ex.: 'fastapi/fastapi' ou a URL do GitHub/GitLab).",
                required=False,
            ),
            "versao": ToolParameter(
                type="string",
                description="Versão (ex.: '0.115.0'), tag, branch ou SHA de 40 caracteres. Omita para a atual.",
                required=False,
            ),
            "caminho": ToolParameter(
                type="string", description="Pasta ou arquivo para restringir a procura (opcional).", required=False
            ),
            "usar_fork": ToolParameter(
                type="boolean",
                description="Só quando ele pedir o código DO FORK. Padrão: lê o repositório oficial.",
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="neo_codigo_versoes",
        description=(
            "Versões publicadas de um projeto de código aberto, com a ESTÁVEL e a PRÉVIA separadas "
            "(beta, rc, dev), data e link das notas: releases do repositório oficial e o registro do "
            "pacote (PyPI/npm). Avisa se o repositório dado é fork. Use para 'qual a versão atual de X', "
            "'saiu versão nova de X?', 'quando saiu a X.Y'. Nunca diga a versão atual de memória."
        ),
        module="conectores",
        execution="server-side",
        timeout=40,
        parameters={
            "pacote": ToolParameter(
                type="string", description="Nome do pacote no PyPI ou npm. Use este OU `repo`.", required=False
            ),
            "ecossistema": ToolParameter(
                type="string", description="Onde o pacote está publicado.", enum=["pypi", "npm"], required=False
            ),
            "repo": ToolParameter(
                type="string", description="Repositório (ex.: 'rabbitmq/rabbitmq-server' ou a URL).", required=False
            ),
        },
    ),
]

CONECTORES_TOOL_NAMES = frozenset(t.name for t in CONECTORES_TOOLS)

#: Tool → flag que a liga em ``[pesquisa.conectores]``.
FLAG_DA_TOOL = {
    "neo_imagem_licenciada": "openverse",
    "neo_dado_oficial": "dados_oficiais",
    "neo_codigo_trecho": "codigo",
    "neo_codigo_versoes": "codigo",
}


def _aj() -> Any:
    from shared.ajustes import ajustes

    return ajustes().pesquisa.conectores


def ligada(tool: str) -> bool:
    """A flag da tool em ``[pesquisa.conectores]``."""
    return bool(getattr(_aj(), FLAG_DA_TOOL[tool], False))


def tools_ligadas() -> list[ToolSchema]:
    """Só as tools cujo conector passou no aceite e está ligado."""
    return [t for t in CONECTORES_TOOLS if ligada(t.name)]


def _ua() -> str:
    from modules.web_search.fetch import wikimedia_user_agent

    return wikimedia_user_agent()


class ConectoresExecutor:
    """Executor de módulo (``execute(nome, args) -> dict``) do ``ToolExecutor`` global.

    O ``sandbox`` só é usado pelo conector de código (clone e ``git grep``).
    """

    def __init__(self, *, sandbox: Any = None) -> None:
        self.sandbox = sandbox

    async def execute(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool_name not in CONECTORES_TOOL_NAMES:
            raise ValueError(f"tool desconhecida no módulo conectores: {tool_name}")
        if not ligada(tool_name):
            return {
                "ok": False,
                "erro": "este conector está desligado ([pesquisa.conectores] no neo.toml)",
                "proximo_passo": "Use web_search e diga ao Daniel que o dado não veio da fonte oficial.",
            }
        args = arguments or {}
        if tool_name == "neo_imagem_licenciada":
            return await self.imagem(
                str(args.get("consulta") or ""), str(args.get("uso") or "qualquer"), args.get("quantidade")
            )
        if tool_name == "neo_codigo_trecho":
            from core.conectores.codigo_tool import trecho

            return await trecho(self.sandbox, args, _aj(), _ua())
        if tool_name == "neo_codigo_versoes":
            from core.conectores.codigo_tool import versoes

            return await versoes(args, _aj(), _ua())
        return await self.dado(str(args.get("serie") or ""), args.get("periodo"))

    # ── imagem com licença ───────────────────────────────────────────────────

    async def imagem(self, consulta: str, uso: str, quantidade: Any) -> dict[str, Any]:
        consulta = consulta.strip()
        if not consulta:
            return {"ok": False, "erro": "passe 'consulta' (o que a imagem mostra)."}
        aj = _aj()
        try:
            n = max(1, min(int(quantidade or aj.openverse_itens), 10))
        except (TypeError, ValueError):
            n = aj.openverse_itens
        uso = uso if uso in openverse.USO else "qualquer"
        itens, total, erro = await openverse.buscar(
            consulta, uso=uso, n=n, prazo_s=aj.prazo_s, user_agent=_ua()
        )
        if erro:
            return {
                "ok": False,
                "erro": erro,
                "proximo_passo": (
                    "Não afirme licença nenhuma. Tente web_search (category=images) e diga ao Daniel que "
                    "essas imagens NÃO tiveram a licença conferida."
                ),
            }
        itens = [{k: v for k, v in i.items() if k != "etiquetas"} for i in await self._conferir(itens, aj)][:n]
        if not itens:
            return {
                "ok": False,
                "erro": f"o Openverse não tem imagem com arquivo acessível para '{consulta}'",
                "total_no_catalogo": total,
                "proximo_passo": (
                    "Tente UMA vez com outras palavras (em inglês, mais genérico). Se não houver, diga isso: "
                    "não ofereça imagem sem licença conhecida como se fosse livre."
                ),
            }
        return {
            "ok": True,
            "consulta": consulta,
            "uso": uso,
            "total_no_catalogo": total,
            "imagens": itens,
            "fonte": "Openverse (api.openverse.org), catálogo de obras com licença aberta",
            "proximo_passo": (
                "A licença e a atribuição de cada item vêm do catálogo: repita-as como estão. 'exige' diz "
                "o que o uso pede (crédito, não comercial…); se o uso do Daniel não couber, diga em vez de "
                "oferecer. Ao usar a imagem, inclua a linha de `atribuicao`."
            ),
        }

    async def _conferir(self, itens: list[dict[str, Any]], aj: Any) -> list[dict[str, Any]]:
        """Lê o começo de cada arquivo: o que serve página, ou outro tipo, sai da lista."""
        from modules.web_search import formato

        alvo = itens[: aj.openverse_conferir_max]
        feitos = await asyncio.gather(
            *(formato.conferir(i["arquivo"], esperada="image", prazo_s=aj.conferir_prazo_s) for i in alvo)
        )
        saida: list[dict[str, Any]] = []
        for item, f in zip(alvo, feitos):
            if f.estado == "recusado":
                logger.info("[conectores] imagem recusada (%s): %s", f.motivo, item["arquivo"])
                continue
            saida.append({**item, "formato_conferido": f.rotulo()})
        # O que passou do limite de conferência segue, dito como não conferido.
        saida += [{**i, "formato_conferido": formato.NAO_CONFERIDO} for i in itens[aj.openverse_conferir_max:]]
        # Arquivo conferido antes do que não deu para conferir.
        saida.sort(key=lambda i: i["formato_conferido"] == formato.NAO_CONFERIDO)
        return saida

    # ── dado oficial ─────────────────────────────────────────────────────────

    async def dado(self, serie: str, periodo: Any) -> dict[str, Any]:
        s = dados_oficiais.serie_por_nome(serie)
        if s is None:
            return {
                "ok": False,
                "erro": f"série '{serie}' não existe aqui",
                "series": {x.chave: x.nome for x in dados_oficiais.CATALOGO},
                "proximo_passo": (
                    "Escolha uma das séries acima. Para um indicador que não está na lista, use "
                    "web_search e diga que o valor não veio da API oficial."
                ),
            }
        aj = _aj()
        try:
            return await dados_oficiais.consultar(
                s, str(periodo) if periodo else None, prazo_s=aj.prazo_s,
                pontos_max=aj.dados_pontos_max, user_agent=_ua(),
            )
        except dados_oficiais.PeriodoInvalido as e:
            return {"ok": False, "erro": str(e), "proximo_passo": "Corrija o período e chame de novo."}
