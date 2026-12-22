"""O passo a passo do agente, legível fora do container (sem depender da lib).

Até 28/11 o que o agente pensava e fazia só existia no stdout deste container:
o painel de tarefas mostrava "Browser trabalhando…" até o fim, e uma tarefa que
acabava os passos sem `done` levava junto o que já tinha coletado — na sessão
04a88f81 o `results.md` tinha a lista de um item e o usuário recebeu
"terminou sem resultado textual". Daqui saem os passos (para o diário do
neo-core) e os arquivos que o agente escreveu.

Puro e tolerante: a superfície do histórico muda entre versões da browser-use,
então tudo é lido por `getattr` e nada levanta.
"""

from __future__ import annotations

from typing import Any

#: Arquivo de controle do próprio agente (o plano), não resultado.
_ARQUIVOS_DE_CONTROLE = frozenset({"todo.md"})
_TEXTO_MAX = 600
_ARQUIVO_MAX = 6000


def _corta(valor: Any, teto: int = _TEXTO_MAX) -> str:
    texto = " ".join(str(valor or "").split())
    return texto if len(texto) <= teto else texto[: teto - 1] + "…"


def _acoes(saida: Any) -> list[dict]:
    acoes: list[dict] = []
    for acao in getattr(saida, "action", None) or []:
        try:
            bruto = acao.model_dump(exclude_none=True)
        except Exception:  # noqa: BLE001
            bruto = {}
        for nome, args in (bruto or {}).items():
            if isinstance(args, dict):
                args = {k: _corta(v, 200) for k, v in args.items()}
            acoes.append({"nome": str(nome), "args": args})
    return acoes


def historico_de(agent: Any) -> Any:
    """O ``AgentHistoryList`` do agente: ``agent.history`` (0.13) ou ``agent.state.history``.

    Ler só o caminho antigo devolvia vazio sem erro nenhum — e o diagnóstico de
    timeout (`_partial_diagnosis`) ficou mudo assim desde a troca de versão.
    """
    for dono in (agent, getattr(agent, "state", None)):
        hist = getattr(dono, "history", None)
        if hist is not None and hasattr(hist, "history"):
            return hist
    return None


def passos(agent: Any, desde: int = 0) -> list[dict]:
    """Os passos do histórico a partir de ``desde`` (0 = todos)."""
    historico = getattr(historico_de(agent), "history", None)
    saida: list[dict] = []
    for i, item in enumerate(list(historico or [])[desde:], start=desde + 1):
        modelo = getattr(item, "model_output", None)
        estado = getattr(item, "state", None)
        erros = [
            _corta(getattr(r, "error", ""), 300)
            for r in getattr(item, "result", None) or []
            if getattr(r, "error", None)
        ]
        lidos = [
            _corta(getattr(r, "extracted_content", ""), 300)
            for r in getattr(item, "result", None) or []
            if getattr(r, "extracted_content", None) and not getattr(r, "error", None)
        ]
        controle = getattr(agent, "_neo_controle", None)
        esperas = [p for p in (controle.esperas if controle else []) if p.get("n") == i]
        encerramentos = [p for p in (controle.encerramentos if controle else []) if p.get("n") == i]
        saida.append({
            "n": i,
            "url": str(getattr(estado, "url", "") or ""),
            "avaliacao": _corta(getattr(modelo, "evaluation_previous_goal", "")),
            "memoria": _corta(getattr(modelo, "memory", "")),
            "objetivo": _corta(getattr(modelo, "next_goal", "")),
            "acoes": _acoes(modelo),
            "resultados": lidos[:3],
            "erros": erros[:3],
            **({"espera": esperas[-1]} if esperas else {}),
            **({"encerramento": encerramentos[-1]} if encerramentos else {}),
        })
    return saida


def arquivos(agent: Any) -> dict[str, str]:
    """Os arquivos que o agente escreveu (resultado parcial), sem o plano dele."""
    sistema = getattr(agent, "file_system", None)
    if sistema is None:
        return {}
    saida: dict[str, str] = {}
    try:
        nomes = list(sistema.list_files())
    except Exception:  # noqa: BLE001
        return {}
    for nome in nomes:
        if nome in _ARQUIVOS_DE_CONTROLE:
            continue
        try:
            conteudo = str(getattr(sistema.get_file(nome), "content", "") or "").strip()
        except Exception:  # noqa: BLE001
            continue
        if conteudo:
            saida[nome] = conteudo[:_ARQUIVO_MAX]
    return saida
