"""``neo_buscar_por_item``: a lista é do modelo, as buscas e o recibo são do código."""
from __future__ import annotations

import logging
import time
from typing import Any

from core.liveness import avisar_andamento, touch_progress
from core.lote import recibo
from core.lote.imagem import MIDIAS
from core.lote.livro import ENTREGUE, Lote
from core.lote.servico import ServicoDeLote
from shared.ajustes import ajustes
from shared.types import ToolParameter, ToolResult, ToolSchema

logger = logging.getLogger(__name__)

TOOL_NAME = "neo_buscar_por_item"

LOTE_TOOLS: list[ToolSchema] = [
    ToolSchema(
        # Literal: tests/authority/test_risk_cobre_o_registry.py varre o fonte.
        name="neo_buscar_por_item",
        description=(
            "Uma busca para CADA item de uma lista, em paralelo: 'uma foto de cada raça', 'imagens "
            "de X, Y e Z', 'a bandeira de cada estado em arquivos separados'. Mande a lista inteira "
            "numa chamada só; o servidor busca item por item, confere se a foto é dele, tenta outras "
            "fontes e guarda os arquivos. Use no lugar de web_search ou neo_imagem_licenciada com "
            "vários nomes juntos: uma consulta com a lista dentro não acha nada. Lista aberta ('raças "
            "comuns no Brasil'): escreva você os nomes. Não serve para UMA imagem com vários itens nem "
            "para juntar as fotos que ele já recebeu (isso é a skill composicao-imagens), nem para um item só."
        ),
        module="lote",
        execution="server-side",
        timeout=300,
        parameters={
            "itens": ToolParameter(
                type="array", items={"type": "string"}, required=True,
                description=(
                    "O nome de cada item, como o título do artigo na Wikipédia em português "
                    "('Pastor-alemão', 'Golden retriever'). Com so_faltantes, mande []."
                ),
            ),
            "tipo": ToolParameter(
                type="string", enum=["imagem"], required=True, description="O que buscar de cada item.",
            ),
            "contexto": ToolParameter(
                type="string", required=True,
                description=(
                    "O que TODOS os itens são, em poucas palavras ('raça de cachorro', 'capital do Nordeste'). "
                    "Desempata nome ambíguo e prova que a foto é da coisa certa."
                ),
            ),
            "contexto_en": ToolParameter(
                type="string", required=True, description="O mesmo em inglês ('dog breed').",
            ),
            "midia": ToolParameter(
                type="string", enum=["foto", "bandeira", "brasao", "logo"],
                description=(
                    "foto (padrão) é a imagem da própria coisa. bandeira, brasao ou logo: em 'itens' vai o DONO "
                    "do símbolo ('Ceará', 'Petrobras'), não 'Bandeira do Ceará'."
                ),
            ),
            "uso": ToolParameter(
                type="string", enum=["qualquer", "comercial"],
                description="'comercial' só quando ele disser que vai publicar ou vender: exige licença conferida.",
            ),
            "so_faltantes": ToolParameter(
                type="boolean", description="true quando ele pede para tentar de novo o que faltou na última lista.",
            ),
            "lote_id": ToolParameter(type="string", description="Opcional, com so_faltantes: o lote. Omitido, o último."),
        },
    ),
]
LOTE_TOOL_NAMES = frozenset({TOOL_NAME})


def na_mesa() -> bool:
    return ajustes().lote.mesa == "sempre"


def _recusa(erro: str, mensagem: str) -> dict[str, Any]:
    return {"ok": False, "erro": erro, "mensagem": mensagem}


class LoteToolExecutor:
    """Por turno: o lote nasce com dono, conversa e a mensagem que o pediu."""

    def __init__(
        self, servico: ServicoDeLote, *, user_id: Any, session_id: Any, turn_id: Any = None, mostra_imagens: bool = True,
    ) -> None:
        self.servico, self.user_id, self.session_id, self.turn_id = servico, user_id, session_id, turn_id
        self.mostra_imagens = mostra_imagens

    async def execute_tool_call(self, tool_call: Any) -> ToolResult:
        inicio = time.monotonic()
        try:
            resultado = await self._buscar(tool_call.arguments or {})
        except Exception:  # noqa: BLE001 — falha interna nunca vira pergunta ao usuário
            logger.exception("[lote] %s falhou", tool_call.name)
            resultado = _recusa("falha_interna", "A busca por item falhou por dentro. Diga isso; não peça detalhes a ele.")
        return ToolResult(
            tool_call_id=tool_call.id, name=tool_call.name, result=resultado,
            execution_time=time.monotonic() - inicio,
        )

    async def _buscar(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.user_id is None or self.session_id is None:
            return _recusa("sem_contexto", "A busca por item precisa do usuário e da conversa do turno.")
        cfg = ajustes().lote
        uso = args.get("uso") if args.get("uso") in ("qualquer", "comercial") else "qualquer"
        if args.get("so_faltantes"):
            anterior = await self.servico.ultimo(self.session_id, self.user_id, str(args.get("lote_id") or ""))
            if anterior is None:
                return _recusa("sem_lote", "Esta conversa ainda não tem busca por item. Mande a lista em 'itens'.")
            job, velho = anterior
            if not velho.terminado:
                return _recusa("em_andamento", f"A última lista ainda está rodando (job {job.id}). Avise que falta terminar.")
            if not velho.faltantes:
                return _recusa("nada_faltou", "Na última lista todos os itens foram entregues.")
            lote = Lote.de_nomes(
                velho.tipo, [i.nome for i in velho.faltantes],
                contexto=velho.contexto, contexto_en=velho.contexto_en, midia=velho.midia,
                uso=uso if args.get("uso") else velho.uso,
            )
        else:
            nomes = args.get("itens")
            # Modelo que manda a lista num texto só cai no mesmo defeito que a tool conserta.
            if isinstance(nomes, str):
                nomes = nomes.replace("\n", ",").replace(";", ",").split(",")
            lote = Lote.de_nomes(
                "imagem", [str(n) for n in nomes or []],
                contexto=" ".join(str(args.get("contexto") or "").split())[:120],
                contexto_en=" ".join(str(args.get("contexto_en") or "").split())[:120], uso=uso,
                midia=args.get("midia") if args.get("midia") in MIDIAS else "foto",
            )
            if not lote.itens:
                return _recusa("itens_vazios", "Mande em 'itens' o nome de cada item. O servidor não escreve a lista.")
            if len(lote.itens) > cfg.itens_max:
                return _recusa(
                    "itens_demais",
                    f"São {len(lote.itens)} itens e o limite é {cfg.itens_max} por chamada. Divida a lista em chamadas.",
                )
            entregue = await self.servico.ja_entregue(self.session_id, self.user_id, lote)
            if entregue is not None:
                return self._repetida(str(entregue[0].id), entregue[1])
        job = await self.servico.abrir(lote, user_id=self.user_id, session_id=self.session_id, turn_id=self.turn_id)

        def andou(texto: str) -> None:
            touch_progress()
            avisar_andamento(texto, TOOL_NAME)

        lote, segue = await self.servico.esperar(job, ao_andar=andou)
        return self._resultado(str(job.id), lote, segue)

    def _repetida(self, job_id: str, lote: Lote) -> dict[str, Any]:
        """A lista já foi entregue nesta conversa: devolve os mesmos arquivos, sem buscar e sem
        pôr as fotos na resposta outra vez (por isso não há ``desfecho``)."""
        mostrar = (
            "Se ele quer VER de novo, escreva uma linha `[[IMAGE:file:<file_id>|nome]]` por foto."
            if self.mostra_imagens else "Se ele quer os arquivos de novo, use file_offer."
        )
        return {
            "ok": True, "ja_entregue": True, "lote_id": job_id, "total": len(lote.itens), "entregues": len(lote.itens),
            "itens": [{"item": i.nome, "estado": i.estado, "file_id": i.resultado["file_id"]} for i in lote.itens],
            "proximo_passo": (
                "Ele JÁ recebeu estas fotos nesta conversa; nenhuma busca nova rodou. Para juntar numa imagem só: "
                "composicao_fotos(ultima_busca=true), da skill composicao-imagens (skill_read se ela não estiver "
                "na mesa). Para o sandbox: file_stage com todos os ids em file_ids, numa chamada só. " + mostrar
                + " Se ele quer OUTRAS fotos dos mesmos itens, esta busca devolve sempre as mesmas: use web_search."
            ),
        }

    def _resultado(self, job_id: str, lote: Lote, segue: bool) -> dict[str, Any]:
        prontos = lote.com(ENTREGUE)
        return {
            "ok": bool(prontos) or segue,
            "lote_id": job_id, "job_id": job_id, "em_segundo_plano": segue,
            "total": len(lote.itens), "entregues": len(prontos),
            "itens": [
                {"item": i.nome, "estado": i.estado, **(
                    {k: i.resultado.get(k) for k in ("file_id", "fonte", "rotulo", "licenca", "atribuicao") if i.resultado.get(k)}
                    if i.estado == ENTREGUE else {"motivo": recibo.motivo(i, lote.tipo)} if i.terminal else {}
                )}
                for i in lote.itens
            ],
            "arquivos": recibo.arquivos(prontos),
            # Cliente que não desenha `[[IMAGE:…]]` recebe o cartão de download.
            "cartoes": [] if self.mostra_imagens else recibo.arquivos(prontos),
            "desfecho": recibo.desfecho(lote, job_id, segue=segue, com_imagens=self.mostra_imagens),
            "proximo_passo": (
                "A contagem, as fotos com o nome na legenda e o que faltou entram na resposta pelo código. "
                "Escreva só uma ou duas frases suas, sem marcador de imagem, sem lista, sem tabela e sem link: "
                "file_id é para outra tool (file_stage), nunca para a resposta. Não diga que faltou um item "
                "entregue, e não busque de novo por conta própria o que faltou."
                + (" O que falta segue em segundo plano e chega sozinho: não fique consultando." if segue else "")
            ),
        }


def resumo_para_o_historico(resultado: dict[str, Any]) -> dict[str, Any]:
    """A linha do ``tool_trace``: com ela o turno seguinte acha os arquivos sem refazer a busca."""
    if resultado.get("ja_entregue"):
        # Sem `arquivos`: eles já estão no registro da conversa desde a primeira vez.
        return {
            "tool": TOOL_NAME, "ok": True, "lote_id": resultado.get("lote_id"),
            "summary": f"os {resultado.get('total')} itens já tinham sido entregues; nenhuma busca nova",
        }
    prontos = [i for i in resultado.get("itens") or [] if i.get("file_id")]
    faltam = [i["item"] for i in resultado.get("itens") or [] if i.get("estado") in ("nao_encontrado", "falhou")]
    return {
        "tool": TOOL_NAME, "ok": bool(resultado.get("ok")), "lote_id": resultado.get("lote_id"),
        # O código conta a entrega (`_entrega_contada_pelo_codigo`). Recusa não tem recibo.
        **({"recibo": True} if resultado.get("desfecho") else {}),
        "summary": f"{resultado.get('entregues')} de {resultado.get('total')} itens entregues"
                   + (f"; faltou {', '.join(faltam)}" if faltam else ""),
        "arquivos": [{"item": i["item"], "file_id": i["file_id"]} for i in prontos],
        **({"async_job": True, "job_id": resultado.get("job_id"), "job_title": "busca por item"}
           if resultado.get("em_segundo_plano") else {}),
    }


__all__ = ["LOTE_TOOLS", "LOTE_TOOL_NAMES", "TOOL_NAME", "LoteToolExecutor", "na_mesa", "resumo_para_o_historico"]
