"""O texto que o navegador LEU vira um arquivo, e quem grava é o código.

"abre localhost:3000 e salva num .txt o que aparece na tela" (job 76e9ae23,
fai_20261203_4zqw): o cérebro abriu o job com o contrato ``arquivo``, que é o de
BAIXAR o que a página oferece. O agente do navegador não grava arquivo, leu o
texto, anotou e desistiu. O texto estava pronto, e a entrega disse que não
conseguiu confirmar o download.

São três decisões, todas em código:

1. **É texto num arquivo?** (`formato_pedido`) O formato solto nas palavras dele
   (".txt", "num txt", ".md"), que não muda com o idioma, ou o tipo ``texto`` do
   contrato. Nome de arquivo ("baixa o notas.txt") não conta: esse já existe.
2. **O contrato deixa de ser download** (`contrato_sem_download`), e o agente
   recebe a `ORDEM`: copiar o texto por extenso, sem procurar como gravar.
3. **No fim, o código grava e entrega** (`entregar`), com o botão de download na
   própria mensagem do job, com ou sem modelo por perto.

Com ``then``, quem entrega é a continuação, como já era (`_itens_em_arquivo`).
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from db.models.agent_job import AgentJob

logger = logging.getLogger(__name__)

#: O formato SOLTO. Colado num nome, num caminho ou numa URL é um arquivo que já
#: existe. ``md`` só com o ponto: "responde em md" não é pedido de arquivo.
_FORMATO = re.compile(r"(?<![\w./~\\-])(?:\.?(txt)|\.(md))(?![\w/-]|\.\w)", re.IGNORECASE)
_MIME = {"txt": "text/plain", "md": "text/markdown"}

#: O que o agente do navegador precisa saber. Vai no contexto, e não na tarefa: a
#: tarefa é comparada com a de outros jobs para não abrir duas iguais.
ORDEM = (
    "SOBRE O ARQUIVO DE TEXTO: quem cria o arquivo é o Neo, em código, com o que você "
    "entregar. Você não precisa criar arquivo nenhum, e não ter como criar não é motivo "
    "para desistir. Sua parte é copiar POR EXTENSO, sem resumir, todo o texto pedido "
    "(no navegador dele, com `note`; no navegador do servidor, no resultado final) e "
    "terminar com sucesso."
)

#: Estados em que a tarefa parou esperando o Daniel: ela ainda vai continuar.
_ESPERANDO = frozenset({"waiting"})


def _formato(texto: Any) -> str:
    m = _FORMATO.search(str(texto or ""))
    return (m.group(1) or m.group(2)).lower() if m else ""


def _tipo_bruto(contrato: Any) -> str:
    try:
        dados = json.loads(contrato) if isinstance(contrato, str) and contrato.strip() else contrato
    except ValueError:
        return ""
    return str(dados.get("tipo") or "").strip().lower() if isinstance(dados, dict) else ""


def formato_pedido(contrato_bruto: Any, contrato: Any, *, pedido: str, task: str) -> str:
    """``"txt"``/``"md"`` quando o pedido é gravar o texto lido; senão ``""``.

    ``pedido`` são as palavras DELE (vazio num turno do sistema). A ``task`` é do
    cérebro e só vale quando ele próprio já disse que a entrega é um arquivo.
    Ação, ranking e coleta com campos ficam de fora: lá o formato solto é outra
    coisa ("sobe o .txt no formulário") ou a entrega já é uma tabela.
    """
    try:
        from shared.ajustes import ajustes

        if not ajustes().jobs.texto_em_arquivo:
            return ""
    except Exception:  # noqa: BLE001 — ajuste ilegível: como era antes
        return ""
    if _tipo_bruto(contrato_bruto) == "texto":
        return _formato(pedido) or _formato(task) or "txt"
    if contrato.tipo == "arquivo":
        return _formato(pedido) or _formato(task)
    if contrato.tipo == "livre":
        return _formato(pedido)
    return ""


def contrato_sem_download(contrato: Any) -> Any:
    """O mesmo lugar, sem a exigência de um download que não vai existir."""
    from core.entrega.contrato import Contract

    return Contract(tipo="livre", onde=list(contrato.onde))


def com_ordem(context: str, spec: dict) -> str:
    """O contexto do agente, com a `ORDEM` na frente quando o job é destes."""
    if not spec.get("texto_em_arquivo"):
        return context
    return f"{ORDEM}\n\n{context}".strip()


async def entregar(
    terminal: dict, job: AgentJob, store: Any, *, trechos: list[str], baixou: bool = False,
) -> dict:
    """Grava os ``trechos`` num arquivo e o pendura na entrega do job. Nunca levanta.

    Se a página acabou oferecendo um arquivo e ele foi baixado, a entrega é ele.
    O que não deu para gravar é DITO: o pedido era o arquivo, e a mensagem não
    pode parecer completa sem ele.
    """
    spec = job.spec_json or {}
    formato = str(spec.get("texto_em_arquivo") or "")
    if (
        not formato or baixou or terminal.get("status") in _ESPERANDO
        or str(spec.get("then") or "").strip()
    ):
        return terminal
    meta = terminal.setdefault("extra_metadata", {})
    entrega = meta.setdefault("entrega", {})
    textos = [t for t in (str(t or "").strip() for t in trechos) if t]
    if not textos:
        return _dizer(terminal, entrega, "Não li nenhum texto na página, então não há arquivo para entregar.")

    from core.jobs.manager import _nome_de_arquivo

    nome = f"{_nome_de_arquivo(job.title)}.{formato}"
    try:
        if store is None:
            raise RuntimeError("o catálogo de arquivos está desligado")
        guardado = await store.ingest_bytes(
            ("\n\n".join(textos) + "\n").encode("utf-8"),
            name=nome, origin="job", mime=_MIME.get(formato, "text/plain"),
            user_id=job.user_id, session_id=job.session_id,
            # Como no `file_save`: é entrega, e o botão tem de continuar valendo.
            retention="perm",
            source={"kind": job.kind, "job_id": str(job.id), "texto_da_pagina": True},
        )
    except Exception as exc:  # noqa: BLE001 — o texto ainda vai no cartão
        logger.warning("[Jobs] texto do job %s não virou arquivo: %s", job.id, exc)
        return _dizer(terminal, entrega, f"Li o texto, mas não consegui gravar o arquivo {nome}. Ele está abaixo.")
    meta["files"] = [*(meta.get("files") or []), {
        "file_id": str(guardado.id), "name": guardado.name,
        "size_bytes": guardado.size_bytes, "mime": guardado.mime,
    }]
    parcial = terminal.get("status") != "completed"
    _dizer(
        terminal, entrega,
        f"Arquivo: {guardado.name}" + (" (só com o que li antes de parar)" if parcial else ""),
    )
    logger.info("[Jobs] texto do job %s entregue em %s (%s)", job.id, guardado.name, guardado.id)
    return terminal


def _dizer(terminal: dict, entrega: dict, linha: str) -> dict:
    """A linha vai íntegra ao balão (``fatos``) e ao cérebro (``result_summary``)."""
    entrega["fatos"] = [*(entrega.get("fatos") or []), linha]
    terminal["result_summary"] = f"{terminal.get('result_summary') or ''}\n\n{linha}".strip()
    return terminal


def ja_entregue(terminal: dict) -> str:
    """O nome do arquivo que ESTE job já entregou no chat (``""`` se nenhum)."""
    arquivos = (terminal.get("extra_metadata") or {}).get("files") or []
    return next((str(f.get("name") or "") for f in arquivos if isinstance(f, dict) and f.get("file_id")), "")
