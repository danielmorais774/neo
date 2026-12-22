"""A entrega de um job em camadas: conclusão, resultado e bastidores.

Ver docs/resposta-final-e-bastidores-plan.md. Antes, uma string só servia a
quatro leitores: o balão, o cérebro, a voz do Live e o notch. O que só o cérebro
precisa (aba, diário, uuid de retomada) aparecia para o Daniel, e o que é tela
(prints, o bloco de itens) ia para a voz. Medido em 30 dias de prod (27/11): nas
entregas do navegador a prosa tinha ~265 caracteres e a mensagem ~1.315; 128 de
143 levavam o caminho do diário.

O princípio continua o do dispatcher: **o modelo escreve, o código entrega**. O
que muda é para onde. Cada pedaço nasce com a camada certa no runner, e cada
superfície desenha a sua:

* **conclusão**: 1 a 2 frases do redator (balão, voz, notch, WhatsApp);
* **fatos**: linhas íntegras que o Daniel precisa ver junto da conclusão
  (download ainda vindo, o que foi para o cofre, a pergunta que ficou no ar);
* **resultado**: o que a tarefa produziu, íntegro (itens do caderno, campos
  lidos) ou um relatório literal (Claude Code, roteiro das notícias), num cartão
  abaixo da conclusão;
* **bastidores**: rodapés (aba, diário), instruções ao cérebro (uuid da
  retomada) e os prints que não couberam no balão. Ficam no ⓘ do balão e vão
  para o cérebro como nota de sistema no histórico (``nota_de_bastidores``).

Tudo aqui é puro (sem banco, sem LLM), para ser testado sozinho.
"""

from __future__ import annotations

import re
from typing import Any

#: Chaves de `extra_metadata["entrega"]` que dizem "este runner já declara as
#: camadas". Sem nenhuma delas, vale o caminho antigo do `_com_itens` (separação
#: por glifo), e nada regride para quem não foi mexido.
_CHAVES_DE_CAMADA = ("fatos", "bastidores", "cerebro", "relatorio", "conclusao")

#: Tool que abre job → `kind` do job. Vai no `JobRef` (o proto só tem id e kind)
#: e no histórico; o desktop usa o kind para o ícone da trilha e o Claude para o
#: botão do processo. Tool fora daqui vai com o próprio nome.
_KIND_DA_TOOL = {
    # As que abriram job em 60 dias de prod (27/11): browser_local_task 150,
    # claude_task 9, noticias_resumo 6, neo_bash_background 3, browser_task 3.
    "browser_local_task": "browser_local",
    "browser_task": "browser",
    "claude_task": "claude_code",
    "claude_reply": "claude_code",
    "claude_enviar": "claude_sessao",
    "neo_bash_background": "sandbox_task",
    "neo_bash": "sandbox_task",  # o neo_bash longo que virou job sozinho
    "noticias_resumo": "noticias",
    "web_pesquisa": "research",
    # A resposta do pai que abriu a sessão filha (docs/bots-sessao-filha-plan.md).
    "delegate": "bot_step",
}


def declara_camadas(entrega: Any) -> bool:
    """O runner declarou a entrega em camadas (e não só `fecho` + `itens`)?"""
    return isinstance(entrega, dict) and any(k in entrega for k in _CHAVES_DE_CAMADA)


def _linhas(valor: Any) -> list[str]:
    return [str(i).strip() for i in (valor or []) if str(i).strip()]


def camadas_da_entrega(entrega: Any) -> dict[str, Any]:
    """`extra_metadata["entrega"]` → as camadas, normalizadas.

    Devolve sempre as mesmas chaves (listas vazias quando faltam), para quem lê
    não precisar conferir uma a uma.
    """
    e = entrega if isinstance(entrega, dict) else {}
    return {
        "conclusao": str(e.get("conclusao") or "").strip(),
        "fatos": _linhas(e.get("fatos")),
        "itens": _linhas(e.get("itens")),
        "relatorio": str(e.get("relatorio") or "").strip(),
        # O relatório vem aberto por padrão (é a resposta); quem declara fechado
        # é o runner (o roteiro das notícias: o player já é a entrega).
        "relatorio_aberto": e.get("relatorio_aberto", True) is not False,
        "bastidores": _linhas(e.get("bastidores")),
        "cerebro": _linhas(e.get("cerebro")),
        "conferencia": e.get("conferencia"),
    }


def texto_do_balao(prosa: str, camadas: dict[str, Any]) -> str:
    """O `content` da entrega: conclusão + fatos + resultado, sem bastidores.

    É o texto que o cérebro lê como "o que eu disse", que a busca da conversa
    indexa e que um cliente antigo (ou o WhatsApp) desenha. Os bastidores ficam
    fora: vão no ``metadata.delivery`` e voltam ao cérebro pela nota de sistema.
    """
    partes = [prosa.strip()] if prosa.strip() else []
    if camadas["fatos"]:
        partes.append("\n".join(camadas["fatos"]))
    if camadas["relatorio"]:
        partes.append(camadas["relatorio"])
    if camadas["itens"]:
        partes.append("\n".join(f"- {i}" for i in camadas["itens"]))
    return "\n\n".join(partes)


def repartir_imagens(images: Any, max_no_balao: int) -> tuple[list[dict], list[dict]]:
    """`(no balão, nos bastidores)`.

    Quem decide é o runner (`where`): com janela, o print do fim vai para os
    bastidores porque ele assistiu. Imagem sem `where` (runner antigo) entra no
    balão até o teto, e o resto vai para os bastidores. O teto vale para todos.
    """
    balao: list[dict] = []
    bastidores: list[dict] = []
    for img in images or []:
        if not isinstance(img, dict) or not str(img.get("file_id") or "").strip():
            continue
        if img.get("where") == "backstage" or len(balao) >= max(0, int(max_no_balao)):
            bastidores.append(img)
        else:
            balao.append(img)
    return balao, bastidores


def montar_delivery(
    *,
    job: Any,
    prosa: str,
    camadas: dict[str, Any] | None,
    imagens_bastidores: list[dict],
    result_open_min_items: int,
    result_preview_items: int,
) -> dict[str, Any]:
    """O objeto que vai em `msg_metadata.delivery` e no payload da notificação."""
    c = camadas or camadas_da_entrega(None)
    duracao = None
    if getattr(job, "started_at", None) and getattr(job, "finished_at", None):
        duracao = round((job.finished_at - job.started_at).total_seconds())
    if c["relatorio"]:
        aberto = c["relatorio_aberto"]
    else:
        aberto = len(c["itens"]) >= max(1, int(result_open_min_items))
    return {
        "v": 2 if c.get("conferencia") else 1,
        "conclusion": prosa.strip(),
        "facts": c["fatos"],
        "result": c["itens"],
        "report": c["relatorio"],
        "result_open": bool(aberto),
        "result_preview": max(1, int(result_preview_items)),
        "backstage": {
            "conferencia": c.get("conferencia"),
            "footers": c["bastidores"],
            "for_brain": c["cerebro"],
            "images": [
                {"file_id": str(i.get("file_id")), "caption": str(i.get("caption") or "")[:120]}
                for i in imagens_bastidores
            ],
            "job": {
                "id": str(getattr(job, "id", "") or ""),
                "kind": str(getattr(job, "kind", "") or ""),
                "title": str(getattr(job, "title", "") or ""),
                "status": str(getattr(job, "status", "") or ""),
                "duration_s": duracao,
            },
        },
    }


# ── conferência da conclusão ────────────────────────────────────────────

_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
_URL = re.compile(r"https?://|\bwww\.[a-z0-9-]+\.", re.I)
#: Caminho de arquivo: dois ou mais segmentos com barra (`logs/browser_local/x`,
#: `~/Downloads/a.pdf`). "e/ou" e "R$ 10/mês" têm um segmento só e passam.
_CAMINHO = re.compile(r"(?:~|\.{1,2})?/?(?:[\w.-]+/){2,}[\w.-]*")
#: Palavras de bastidor: o Daniel não pediu diário nem bloco, e "segue o bloco"
#: era a frase que anunciava o despejo (job ef9ea89a).
_BASTIDOR = re.compile(r"\b(di[áa]rio|bloco|passo a passo|job_id|continue_job)\b", re.I)


def problemas_da_conclusao(texto: str, max_chars: int) -> list[str]:
    """O que a conclusão tem que não devia ter (lista vazia = limpa).

    Determinístico e barato: é a guarda que roda depois do redator, como as
    guardas anti-promessa do turno. Cada item é uma frase que vai de volta ao
    redator no pedido de reescrita.
    """
    t = texto or ""
    problemas: list[str] = []
    if len(t) > max_chars:
        problemas.append(f"passou de {max_chars} caracteres ({len(t)})")
    if _UUID.search(t):
        problemas.append("tem um identificador (uuid)")
    if _URL.search(t):
        problemas.append("tem um endereço de site")
    if _CAMINHO.search(t):
        problemas.append("tem um caminho de arquivo")
    m = _BASTIDOR.search(t)
    if m:
        problemas.append(f"fala de bastidor ('{m.group(0)}')")
    return problemas


_NUMERO = re.compile(r"\d+(?:[.,:/]\d+)*")


def numeros_fora_do_material(texto: str, material: str) -> list[str]:
    """Números da conclusão que não estão no que o redator leu.

    É o que segura a paráfrase quando ele lê os itens: preço arredondado, data
    trocada e contagem feita de cabeça são números que não existem no material.
    Separador de milhar não importa (1.234 = 1234).
    """
    so_digitos = {re.sub(r"\D", "", n) for n in _NUMERO.findall(material or "")}
    return [
        n for n in dict.fromkeys(_NUMERO.findall(texto or ""))
        if not re.search(rf"(?<!\d){re.escape(n)}(?!\d)", material or "")
        and re.sub(r"\D", "", n) not in so_digitos
    ]


# ── papel de cada mensagem na conversa (trilha de pensamento) ───────────


def jobs_abertos(tool_trace: Any) -> list[dict[str, str]]:
    """`[{"id", "kind"}]` dos jobs em segundo plano que a resposta abriu."""
    vistos: set[str] = set()
    saida: list[dict[str, str]] = []
    for e in tool_trace or []:
        if not isinstance(e, dict) or not e.get("async_job"):
            continue
        job_id = str(e.get("job_id") or "").strip()
        if not job_id or job_id in vistos:
            continue
        vistos.add(job_id)
        tool = str(e.get("tool") or "")
        saida.append({"id": job_id, "kind": _KIND_DA_TOOL.get(tool, tool or "job")})
    return saida


def papel_da_mensagem(role: str, metadata: dict[str, Any] | None) -> dict[str, Any] | None:
    """`{"role": progress|question|final, "group": [job_ids]}` ou ``None``.

    Decisão em código, a partir do que está gravado:

    * entrega de job (`source=agent_job`, inclusive a calada da agenda) → final;
    * mensagem do meio do job: a pergunta (`pergunta=True`) espera o Daniel e
      fica balão normal; o aviso é andamento;
    * resposta de turno que abriu job em segundo plano → andamento. Ela se
      recolhe no ⓘ da entrega quando a entrega do grupo chegar (D4).
    """
    meta = metadata or {}
    if role != "assistant":
        return None
    source = meta.get("source")
    job_id = str(meta.get("job_id") or "").strip()
    if source == "agent_job" and job_id:
        return {"role": "final", "group": [job_id]}
    if source == "agent_job_ao_vivo" and job_id:
        return {"role": "question" if meta.get("pergunta") else "progress", "group": [job_id]}
    abertos = jobs_abertos(meta.get("tool_trace"))
    if abertos:
        return {"role": "progress", "group": [j["id"] for j in abertos]}
    return None


# ── bastidores para o cérebro ───────────────────────────────────────────


def nota_de_bastidores(delivery: Any, max_chars: int) -> str:
    """As linhas que o cérebro precisa e que saíram do texto do balão.

    Vai como nota de sistema logo depois da entrega (`tool_note`). O uuid da
    retomada mora aqui agora: "o cérebro só aprende este uuid lendo a mensagem
    entregue" continua verdade, só que a mensagem que ele lê é esta nota.
    """
    if not isinstance(delivery, dict):
        return ""
    bs = delivery.get("backstage") or {}
    job = bs.get("job") or {}
    linhas = [*_linhas(bs.get("for_brain")), *_linhas(bs.get("footers"))]
    if not linhas:
        return ""
    cabeca = (
        f"- bastidores da entrega do job '{job.get('title') or '?'}' "
        f"(job_id={job.get('id') or '?'}, {job.get('status') or '?'}) — o usuário NÃO vê isto:"
    )
    return "\n".join([cabeca, *(f"  · {linha}" for linha in linhas)])[:max_chars]


def jobs_da_mensagem(tool_trace: Any, base: list[dict[str, str]] | None = None) -> list[dict[str, str]]:
    """`base` (as tarefas do Claude, que já existiam) + todo job que a resposta abriu.

    É o `jobs` da resposta ao vivo (`AgentResponse.jobs`) e do histórico: com ele
    o desktop sabe que a resposta é ANDAMENTO de um job e a recolhe quando a
    entrega daquele job chegar. O Claude continua com o kind dele (botão do
    processo no balão).
    """
    saida = [dict(j) for j in (base or []) if isinstance(j, dict) and j.get("id")]
    vistos = {str(j["id"]) for j in saida}
    for j in jobs_abertos(tool_trace):
        if j["id"] not in vistos:
            vistos.add(j["id"])
            saida.append(j)
    return saida
