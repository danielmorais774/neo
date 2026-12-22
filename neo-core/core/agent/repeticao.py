"""Chamada repetida e fim das rodadas: as peças que os DOIS laços do cérebro usam.

O laço cognitivo (``modules/desktop/ai_service.py``) e o ``AgentExecutor`` (o
SERVER_TOOL, as skills, os pipelines) são o mesmo cérebro rodando em trilhos
diferentes. Até 28/11 só o cognitivo tinha a política de repetição; o executor
reagia a um laço recomeçando do zero, sem os resultados que já tinha, e na
session-ff2477c3 isso deu três rodadas do agente no mesmo turno, a segunda
perdida atrás de outro plano e a terceira repetindo o job de navegador
(docs/alcance-e-memoria-do-agente-plan.md, C1). Os textos moram aqui para os dois
dizerem a mesma coisa ao modelo.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit


def chave_da_chamada(nome: str, argumentos: Any) -> tuple[str, str]:
    """O que torna duas chamadas "a mesma": nome e argumentos, sem ordem de chave."""
    try:
        args = json.dumps(argumentos, sort_keys=True, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        args = str(argumentos)
    return nome, args


def aviso_de_repeticao(
    nome: str, argumentos: Any, resultado_anterior: str, trecho_max: int
) -> str:
    """O que o modelo lê quando repete uma chamada idêntica no mesmo turno.

    O histórico do loop é texto: o assistente aparece vazio e o resultado chega
    como "Tool: X / Result: …", então o modelo não vê os argumentos que mandou.
    Responder só "já consultado" deixava ele sem saber QUAL chamada repetiu: na
    session-3229310a foram 12 rodadas mandando o mesmo `neo_bash`. Aqui vai a
    chamada (começo e fim) e o começo do resultado que ela já deu
    (`trecho_max` caracteres; a chamada leva a metade).
    """
    try:
        args = json.dumps(argumentos, ensure_ascii=False)
    except (TypeError, ValueError):
        args = str(argumentos)
    args_max = max(2, trecho_max // 2)
    if len(args) > args_max:
        # Começo E fim: os scripts de um turno costumam abrir com o mesmo
        # helper, e o começo sozinho era igual em todas as chamadas
        # (session-607c5313). O que repetiu está no fim, onde o script muda.
        cabeca = args_max // 4
        args = args[:cabeca] + " … " + args[-(args_max - cabeca):]
    anterior = (resultado_anterior or "").strip()
    if len(anterior) > trecho_max:
        anterior = anterior[:trecho_max] + "…"
    return (
        f"Tool: {nome}\n"
        "Result: NÃO RODOU — chamada REPETIDA: você já mandou exatamente esta "
        "chamada (mesmos argumentos) neste turno, e rodar de novo dá o mesmo "
        "resultado. Mude os argumentos (corrija o comando) ou responda com o que já tem.\n"
        f"Chamada repetida: {args}\n"
        f"Resultado que ela já deu: {anterior or '(vazio)'}"
    )


AVISO_FIM_DAS_RODADAS = (
    "Acabaram as rodadas de ferramenta deste turno: NÃO há mais tools. Responda "
    "agora em texto, com o que já tem: o que ficou pronto, o que faltou e onde "
    "parou. Não chame ferramenta."
)

AVISO_FIM_POR_REPETICAO = (
    "Você mandou a MESMA chamada de ferramenta {vezes} rodadas seguidas e o "
    "resultado não muda. Acabaram as rodadas de ferramenta deste turno: NÃO há "
    "mais tools. Responda agora em texto, com o que já tem: o que ficou pronto, o "
    "que faltou e onde parou. Não chame ferramenta."
)

#: Fim pela conta de rodadas sem avanço quando nela entrou uma ida à máquina do
#: usuário que devolveu o que o pedido já tinha (fai_20261207_sgj5): ali o modelo
#: não mandou "a mesma chamada", mandou outra que deu o mesmo.
AVISO_FIM_SEM_AVANCO = (
    "As últimas {vezes} rodadas não trouxeram nada novo: chamadas repetidas ou "
    "comandos na máquina do usuário que devolveram o que você já tinha. Acabaram as "
    "rodadas de ferramenta deste turno: NÃO há mais tools. Responda agora em texto, "
    "com o que já tem: o que ficou pronto, o que faltou e onde parou. Não chame ferramenta."
)

#: A busca se esgotou e ainda há fonte da mesma família sem tentar: em vez da
#: rodada final, uma rodada só com essas fontes (fai_20261207_mfnz). ``{esgotadas}``
#: e ``{alternativas}`` são nomes de tool entre crases.
AVISO_TROCA_DE_FONTE = (
    "A busca em {esgotadas} se esgotou: as últimas chamadas não trouxeram nada novo. "
    "Antes de responder, consulte outra fonte que ainda não foi tentada neste turno "
    "({alternativas}), com os termos do pedido. Nesta rodada só elas estão na mesa. "
    "Se também não tiverem o que falta, responda com o que já apurou e diga o que não achou."
)


def _nome(tool: Any) -> str:
    return str(getattr(tool, "name", "") or "")


def fontes_alternativas(tools: list[Any], esgotadas: set[str], usadas: set[str]) -> list[Any]:
    """Tools da MESMA família de evidência das esgotadas que o turno ainda não tentou.

    A família é a ``ToolSchema.fonte`` declarada por cada tool de leitura, e só o
    que já está na mesa entra: o filtro de conta, canal e liga/desliga (o Zion
    desligado nem chega aqui) já foi aplicado na montagem do toolset. Ordem da mesa.
    """
    familias = {getattr(t, "fonte", None) for t in tools if _nome(t) in esgotadas} - {None, ""}
    if not familias:
        return []
    return [
        t for t in tools
        if getattr(t, "fonte", None) in familias
        and _nome(t) not in esgotadas
        and _nome(t) not in usadas
    ]


def aviso_de_troca(esgotadas: set[str], alternativas: list[Any]) -> str:
    return AVISO_TROCA_DE_FONTE.format(
        esgotadas=", ".join(f"`{n}`" for n in sorted(esgotadas)),
        alternativas=", ".join(f"`{_nome(t)}`" for t in alternativas),
    )


#: Fim pelo detector de laço do ``AgentExecutor`` (alternância, resultados que não
#: mudam, teto de chamadas). ``{motivo}`` vem de :data:`MOTIVO_DO_LACO`.
AVISO_FIM_DO_LACO = (
    "As rodadas de ferramenta pararam de avançar ({motivo}). Acabaram as rodadas "
    "de ferramenta deste turno: NÃO há mais tools. Responda agora em texto, com o "
    "que já tem: o que ficou pronto, o que faltou e onde parou. Não chame ferramenta."
)

MOTIVO_DO_LACO = {
    "generic_repeat": "a mesma chamada se repetiu",
    "ping_pong": "você alternou entre as mesmas duas chamadas",
    "no_progress": "os resultados das últimas rodadas foram iguais",
    "circuit_breaker": "o turno chegou ao teto de chamadas de ferramenta",
}


def nota_de_tarefas_abertas(tarefas: list[tuple[str, str]]) -> str:
    """O que a resposta final precisa dizer sobre os jobs que o turno abriu.

    ``tarefas``: (título, job_id). Um job aberto segue rodando depois do turno e
    avisa sozinho quando termina; a resposta que o esquece faz o Daniel achar que
    nada aconteceu, e a que o repete abre outro.
    """
    if not tarefas:
        return ""
    linhas = "\n".join(f"- {titulo or 'tarefa'} (job_id={job_id})" for titulo, job_id in tarefas)
    return (
        "Tarefas que este turno JÁ ABRIU e que seguem rodando por fora (não abra de "
        "novo; o resultado de cada uma chega sozinho quando ela terminar):\n" + linhas
    )


# ── Busca rápida F5: ganho por chamada, busca sem fonte nova e teto da pergunta ──
# docs/busca-rapida-paralela-e-suficiencia-plan.md §F5. A conta de "sem avanço"
# só via a chamada idêntica e o conjunto idêntico de resultados. Na régua de 10/12,
# o P7 (bitcoin) fez 10 buscas que voltavam com o mesmo punhado de sites, cada vez
# numa versão de idioma diferente da página (só 1 das 10 repetiu as URLs), e o
# P11 (iPhone) consultou a mesma página 4 vezes, 3 delas sem achar nada.

#: Rótulos de segundo nível de país (``com.br``, ``gov.br``, ``co.uk``): o site é o
#: rótulo antes deles.
_SEGUNDO_NIVEL = frozenset({
    "com", "net", "org", "gov", "edu", "mil", "co", "ac", "art", "blog", "jus",
    "leg", "mp", "nom", "ind", "inf", "eco", "tur", "app", "ne", "or", "go",
})


def site_da_url(url: Any) -> str | None:
    """O site de uma URL: o domínio registrado, sem ``www.``, idioma ou região.

    ``br.investing.com`` e ``www.investing.com`` são o mesmo site; ``www.ce.gov.br``
    é ``ce.gov.br``. Aproximação sem a lista pública de sufixos.
    """
    try:
        host = urlsplit(str(url or "").strip()).hostname
    except ValueError:
        return None
    if not host:
        return None
    partes = [p for p in host.lower().rstrip(".").split(".") if p]
    if len(partes) <= 2 or all(p.isdigit() for p in partes):
        return ".".join(partes) or None
    if len(partes[-1]) == 2 and partes[-2] in _SEGUNDO_NIVEL:
        return ".".join(partes[-3:])
    return ".".join(partes[-2:])


def urls_do_resultado(resultado: Any, schema: Any) -> list[str]:
    """As URLs que a busca devolveu, pela lista que a tool declara na ``assinatura``.

    Só a tool cuja assinatura identifica o acerto por ``url`` entra: é a busca na
    web, e não depende do nome da tool.
    """
    campos = getattr(schema, "assinatura", None)
    if not campos or not isinstance(resultado, dict):
        return []
    lista, chaves = campos
    if "url" not in chaves:
        return []
    itens = resultado.get(lista)
    if not isinstance(itens, list):
        return []
    return [str(item["url"]) for item in itens if isinstance(item, dict) and item.get("url")]


def leitura_da_web(nome: str, argumentos: Any, schema: Any, leituras: Iterable[str]) -> bool:
    """A chamada lê a web: é leitura e busca por URL (assinatura) ou abre uma ``url``."""
    if nome not in set(leituras):
        return False
    campos = getattr(schema, "assinatura", None)
    if campos and "url" in campos[1]:
        return True
    return isinstance(argumentos, dict) and bool(str(argumentos.get("url") or "").strip())


def pode_ler_a_web(schema: Any, leituras: Iterable[str]) -> bool:
    """A tool pode ler a web, qualquer que seja a chamada (``leitura_da_web`` sem os argumentos).

    É o que sai da mesa numa passada nova de um pedido que já parou no teto de rodadas
    com web (`_EstadoDoLaco.parou_no_teto_web`).
    """
    if getattr(schema, "name", None) not in set(leituras):
        return False
    campos = getattr(schema, "assinatura", None)
    if campos and "url" in campos[1]:
        return True
    return "url" in (getattr(schema, "parameters", None) or {})


@dataclass(frozen=True)
class SemFonteNova:
    """A busca que voltou com os sites que o turno já tinha visto."""

    sites: int
    ja_vistos: int
    novos: int


def busca_sem_fonte_nova(
    urls: Iterable[str], vistos: set[str], sobreposicao: float, novos_min: int
) -> SemFonteNova | None:
    """Avalia a busca pelos sites e os anota em ``vistos``.

    Sem fonte nova: pelo menos ``sobreposicao`` dos sites já apareceram no turno e
    vieram menos de ``novos_min`` sites novos. A primeira busca do turno nunca é.
    """
    sites = list(dict.fromkeys(s for s in map(site_da_url, urls) if s))
    if not sites:
        return None
    havia = bool(vistos)
    ja = sum(1 for s in sites if s in vistos)
    vistos.update(sites)
    novos = len(sites) - ja
    if havia and ja / len(sites) >= sobreposicao and novos < novos_min:
        return SemFonteNova(len(sites), ja, novos)
    return None


def leitura_vazia(resultado: Any, schema: Any) -> bool:
    """A leitura rodou e não achou nada.

    Duas origens: ``vazio: True`` do executor (ele sabe quando não achou, como o
    ``output_query`` sem trecho) e a lista da ``assinatura`` vazia.
    """
    if not isinstance(resultado, dict):
        return False
    if resultado.get("vazio") is True:
        return True
    campos = getattr(schema, "assinatura", None)
    if campos and not resultado.get("redirect"):
        itens = resultado.get(campos[0])
        return isinstance(itens, list) and not itens
    return False


@dataclass(frozen=True)
class GanhoDaChamada:
    """O que uma chamada que rodou trouxe para a conta de rodadas sem avanço."""

    sem_ganho: bool = False
    #: ``erro``, ``vazia`` ou ``sem_fonte_nova``.
    motivo: str | None = None
    #: Aviso que vai colado ao resultado que o modelo lê.
    nota: str | None = None
    sites: SemFonteNova | None = None


def nota_de_busca_sem_fonte_nova(av: SemFonteNova) -> str:
    return (
        "(aviso do sistema) Esta busca voltou com os mesmos sites das anteriores "
        f"({av.ja_vistos} de {av.sites} já vistos neste turno). Outra formulação tende "
        "a trazer o mesmo. Se o que o pedido precisa já está nos resultados e nas "
        "páginas lidas, responda com eles; se as fontes divergem, mostre a divergência."
    )


def ganho_da_chamada(
    nome: str,
    argumentos: Any,
    resultado: Any,
    erro: Any,
    schema: Any,
    *,
    leituras: Iterable[str],
    sites_vistos: set[str],
    sobreposicao: float,
    novos_min: int,
) -> GanhoDaChamada:
    """Se a chamada, que rodou, trouxe algo novo. Só leitura entra na conta.

    Fora das leituras (``[cerebro] paralelo_tools``) nada muda: o erro de um
    comando no sandbox é o passo de quem depura, não falta de avanço.
    """
    if nome not in set(leituras):
        return GanhoDaChamada()
    if erro or (isinstance(resultado, dict) and resultado.get("ok") is False):
        return GanhoDaChamada(True, "erro")
    if isinstance(argumentos, dict):
        site = site_da_url(argumentos.get("url"))
        if site:
            sites_vistos.add(site)
    if leitura_vazia(resultado, schema):
        return GanhoDaChamada(True, "vazia")
    av = busca_sem_fonte_nova(
        urls_do_resultado(resultado, schema), sites_vistos, sobreposicao, novos_min
    )
    if av is not None:
        return GanhoDaChamada(True, "sem_fonte_nova", nota_de_busca_sem_fonte_nova(av), av)
    return GanhoDaChamada()


#: Fim pelo teto de rodadas com leitura da web num pedido que é pergunta
#: (``[cerebro] pergunta_rodadas_web_max``).
AVISO_FIM_POR_TETO_WEB = (
    "Esta pergunta já teve {vezes} rodadas de busca e leitura na web. Acabaram as "
    "rodadas de ferramenta deste turno: NÃO há mais tools. Responda agora com o que "
    "as fontes lidas trazem, dizendo de onde veio cada dado. Se as fontes divergem, "
    "mostre a divergência. Se faltou alguma parte, diga o que não achou e ofereça "
    "aprofundar a pesquisa. Não chame ferramenta."
)
