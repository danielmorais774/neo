"""A tool `noticias_resumo`: entregar o guardado ou gerar um novo (docs/noticias-plan.md §11).

Quem decide é o CÓDIGO: resumo mais novo que `idade_max_horas` é entregue na hora
(texto + cartão do áudio); senão — ou se o usuário pediu para atualizar — abre o
job `noticias`. A agenda chama esta mesma tool com `origem="agenda"`: o job sai
calado e só grava.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from core.noticias.cadastros import CATEGORIAS, Cadastros, quando

logger = logging.getLogger(__name__)

_NOMES = {"tecnologia": "tecnologia", "ia": "IA", "politica": "política"}


def _idade(gerado: datetime, agora: datetime) -> str:
    minutos = max(0, int((agora - gerado).total_seconds() // 60))
    if minutos < 60:
        return f"há {minutos} min"
    h, m = divmod(minutos, 60)
    return f"há {h} h" + (f" {m:02d} min" if m else "")


def _ja_na_conversa(entregas: list[dict], agora: dict) -> bool:
    """Alguma entrega recente desta conversa já cobre estas categorias desta edição?

    "Só política" depois do resumo inteiro: a linha de política tem o mesmo
    `gerado_em` da edição e a categoria está nela — já está colado.
    """
    cats, gerados = set(agora.get("categorias") or []), set(agora.get("gerado_em") or [])
    return any(
        cats <= set(e.get("categorias") or []) and gerados <= set(e.get("gerado_em") or [])
        for e in entregas
    )


class NoticiasResumo:
    def __init__(
        self, *, db: Any, job_manager: Any, user_id: Any, session_id: Any,
        dataset_registry: Any = None, file_store: Any = None,
    ) -> None:
        self.db = db
        self.jm = job_manager
        self.user_id = user_id
        self.session_id = session_id
        self.registry = dataset_registry
        self.store = file_store

    async def executar(self, args: dict[str, Any]) -> dict[str, Any]:
        from shared.ajustes import ajustes

        if self.user_id is None:
            return {"ok": False, "error": "noticias_resumo precisa de um usuário identificado."}
        pedidas = args.get("categorias") or []
        if isinstance(pedidas, str):
            pedidas = [pedidas]
        categorias = [c for c in CATEGORIAS if c in {str(p).strip().lower() for p in pedidas}]
        categorias = categorias or list(CATEGORIAS)
        todas = set(categorias) == set(CATEGORIAS)
        origem = "agenda" if str(args.get("origem") or "") == "agenda" else "pedido"
        atualizar = bool(args.get("atualizar"))

        if origem == "agenda":
            return await self._enfileirar(list(CATEGORIAS), forcar=False, origem="agenda")

        if not atualizar and self.registry is not None:
            agora = datetime.now(timezone.utc)
            desde = agora - timedelta(hours=ajustes().noticias.idade_max_horas)
            cad = Cadastros(db=self.db, registry=self.registry, user_id=self.user_id)
            try:
                if todas:
                    edicao = await cad.ultimo_resumo("edicao", desde=desde)
                    if edicao is not None:
                        return await self._guardado([edicao], agora)
                linhas = [await cad.ultimo_resumo(c, desde=desde) for c in categorias]
                if all(linhas):
                    return await self._guardado(linhas, agora)
            except Exception as exc:  # noqa: BLE001 — sem o guardado, gera um novo
                logger.warning("[noticias] leitura do guardado falhou: %s", exc)

        return await self._enfileirar(categorias, forcar=atualizar, origem="pedido")

    async def _entregas_recentes(self, minutos: int) -> list[dict]:
        """O que já foi colado NESTA conversa na janela (spec `entregue` dos jobs de entrega)."""
        if self.session_id is None or minutos <= 0 or not hasattr(self.db, "get_session"):
            return []
        from sqlalchemy import text

        try:
            async with self.db.get_session() as s:
                rows = (await s.execute(
                    text(
                        "SELECT spec_json->'entregue' FROM agent_job WHERE kind = 'noticias' "
                        # spec_json é `json` (não jsonb): sem o operador `?`.
                        "AND session_id = :sid AND spec_json->'entregue' IS NOT NULL "
                        "AND created_at > (now() AT TIME ZONE 'utc') - make_interval(mins => :m) "
                        "ORDER BY created_at DESC LIMIT 20"
                    ),
                    {"sid": str(self.session_id), "m": int(minutos)},
                )).scalars().all()
        except Exception as exc:  # noqa: BLE001 — sem a consulta, entrega como antes
            logger.warning("[noticias] consulta de entregas recentes falhou: %s", exc)
            return []
        return [r for r in rows if isinstance(r, dict)]

    async def _guardado(self, linhas: list[dict], agora: datetime) -> dict[str, Any]:
        from shared.ajustes import ajustes

        gerado = min(quando(l.get("gerado_em")) or agora for l in linhas)
        idade = _idade(gerado, agora)
        titulos = [
            m.group(1) for l in linhas
            for m in re.finditer(r"^\d+\. \*\*(.+?)\*\*", str(l.get("resumo") or ""), re.M)
        ]
        cats = sorted({c for l in linhas
                       for c in (CATEGORIAS if l.get("categoria") == "edicao" else [l.get("categoria")])})
        gerados = sorted({str(l.get("gerado_em")) for l in linhas})
        entregue = {"categorias": cats, "gerado_em": gerados}
        if _ja_na_conversa(await self._entregas_recentes(ajustes().noticias.reentrega_min), entregue):
            return {
                "ok": True, "guardado": True, "ja_na_conversa": True,
                "gerado_em": gerado.isoformat(), "idade": idade, "topicos": titulos,
                "note": (
                    f"Este resumo (gerado {idade}) JÁ está colado nesta conversa — nada foi colado "
                    "de novo. NÃO repita o conteúdo e não chame noticias_resumo outra vez. Se ele "
                    "quer ouvir, focar numa categoria ou repetir uma notícia, use `player_noticias` "
                    "(se estiver disponível); senão responda em UMA frase."
                ),
            }
        arquivos, expirou = [], False
        for l in linhas:
            fid = l.get("audio")
            if not fid:
                continue
            entrada = None
            if self.store is not None:
                try:
                    entrada = await self.store.get(fid)
                except Exception:  # noqa: BLE001
                    entrada = None
            if entrada is None or getattr(entrada, "status", "available") != "available":
                expirou = True
                continue
            arquivos.append({"file_id": str(fid), "name": entrada.name,
                             "size_bytes": getattr(entrada, "size_bytes", None)})
        fiel = all(l.get("audio_fiel") is not False for l in linhas if l.get("audio"))
        texto = "\n\n".join(str(l.get("resumo") or "") for l in linhas)
        # O texto vai para a conversa pela ENTREGA LITERAL de job (o mesmo caminho
        # do resumo gerado), não pela boca do modelo. Medido na session-713feffe
        # (22/11): copiando 16 mil caracteres, o modelo levou 16 s e "corrigiu" uma
        # URL do Valor (`sem-previso-de-alta` → `sem-previsao-…`), quebrando o link.
        entrega = await self._enfileirar(
            [], forcar=False, origem="pedido",
            entrega={"texto": texto, "arquivos": arquivos}, entregue=entregue,
        )
        nota = (
            f"O resumo guardado (gerado {idade}) está sendo colado na conversa pelo sistema, "
            "logo abaixo da sua resposta, exatamente como foi gerado"
            + (", com o áudio" if arquivos else "")
            + ". Responda só UMA frase curta (ex.: 'Aqui está o resumo de hoje, gerado "
            f"{idade}.'). NÃO repita, NÃO resuma e NÃO liste o conteúdo."
        )
        if arquivos:
            nota += (" Se a tool `player_noticias` estiver disponível, chame "
                     "`player_noticias(acao=\"tocar\")` antes de responder: o player do notch toca "
                     "uma faixa por notícia.")
        if expirou:
            nota += " Diga também que o áudio deste resumo expirou (fica 7 dias) e ofereça gerar um novo."
        if not fiel:
            nota += " Avise que o áudio pode ter pequenas diferenças do texto."
        return {
            "ok": True, "guardado": True, "gerado_em": gerado.isoformat(), "idade": idade,
            "job_id": entrega.get("job_id"), "title": entrega.get("title"),
            "topicos": titulos, "audio_fiel": fiel, "note": nota,
        }

    async def _enfileirar(
        self, categorias: list[str], *, forcar: bool, origem: str, entrega: dict | None = None,
        entregue: dict | None = None,
    ) -> dict[str, Any]:
        from db.models.agent_job import AgentJob

        if entrega is not None:
            rotulo = "entrega do guardado"
        else:
            rotulo = "todas" if set(categorias) == set(CATEGORIAS) else ", ".join(_NOMES[c] for c in categorias)
        job = await self.db.create_agent_job(
            AgentJob(
                id=uuid.uuid4(), user_id=self.user_id,
                session_id=None if origem == "agenda" else self.session_id,
                kind="noticias", title=f"Resumo de notícias: {rotulo}"[:256],
                spec_json={"categorias": categorias, "forcar": forcar, "origem": origem,
                           **({"entrega": entrega} if entrega is not None else {}),
                           # o que foi colado, para não colar de novo (`_ja_na_conversa`)
                           **({"entregue": entregue} if entregue is not None else {})},
                status="queued", notify_policy="silent" if origem == "agenda" else "chat",
            )
        )
        try:
            self.jm.poke()
        except Exception:  # noqa: BLE001
            pass
        out = {"ok": True, "job_id": str(job.id), "title": job.title}
        if origem == "pedido" and entrega is None:
            out["note"] = (
                "Gerando o resumo agora (leva 1 a 2 minutos). Diga ao usuário em UMA frase que "
                "vai entregar quando terminar e encerre a resposta — o resumo chega sozinho."
            )
        return out
