"""Diário da tarefa no navegador do SERVIDOR: o passo a passo visível no painel.

O agente do servidor (container neo-browser-agent) pensava e agia só no stdout
dele. O painel de tarefas lê o diário pelo `log_path` do job, e sem diário
mostrava "Browser trabalhando…" até o fim (sessões 04a88f81 e 56629bdc). Aqui
os passos que o container devolve viram um `trace.md` no disco do neo-core, no
mesmo lugar e formato que o painel e o `job_logs` já leem para o navegador local.
"""

from __future__ import annotations

import json
import logging
import shutil
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)


def _linha(texto: str) -> str:
    return " ".join(str(texto or "").split())


def _acao(acao: dict) -> str:
    args = acao.get("args")
    if isinstance(args, dict):
        corpo = ", ".join(f"{k}: {v}" for k, v in args.items() if v not in ("", None))
    else:
        corpo = _linha(args)
    return f"`{acao.get('nome')}`" + (f" {corpo}" if corpo else "")


def passo_em_markdown(passo: dict) -> str:
    """Um passo do container (``diario.passos``) como bloco do diário."""
    linhas = [f"## Passo {passo.get('n')}", ""]
    if passo.get("url"):
        linhas.append(f"- URL: `{passo['url']}`")
    for rotulo, chave in (("leu do passo anterior", "avaliacao"), ("lembra", "memoria"),
                          ("vai fazer", "objetivo")):
        if passo.get(chave):
            linhas.append(f"- {rotulo}: {_linha(passo[chave])}")
    for acao in passo.get("acoes") or []:
        linhas.append(f"- ▶ {_acao(acao)}")
    for lido in passo.get("resultados") or []:
        linhas.append(f"  - resultado: {_linha(lido)}")
    for erro in passo.get("erros") or []:
        linhas.append(f"- **erro:** {_linha(erro)}")
    for campo in ("espera", "encerramento"):
        if passo.get(campo):
            linhas.append(f"- {campo}: " + json.dumps(passo[campo], ensure_ascii=False))
    if len(linhas) == 2:
        linhas.append("- (o modelo não devolveu uma decisão neste passo)")
    return "\n".join(linhas) + "\n\n"


def coletado_em_texto(arquivos: dict | None, teto: int) -> str:
    """Os arquivos que o agente gravou, para o resumo quando ele não chegou ao `done`."""
    partes = []
    for nome, conteudo in (arquivos or {}).items():
        conteudo = str(conteudo or "").strip()
        if conteudo:
            partes.append(f"[{nome}]\n{conteudo}")
    texto = "\n\n".join(partes)
    return texto if len(texto) <= teto else texto[: teto - 1] + "…"


class DiarioDoServidor:
    """Um `trace.md` por job. Nunca levanta: diário não derruba tarefa."""

    def __init__(self, raiz: str | Path, job_id: str, *, manter: int = 20) -> None:
        self.dir = Path(raiz) / str(job_id)
        self.path = self.dir / "trace.md"
        self.escritos = 0
        self.fechado = False
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            self._podar(Path(raiz), manter)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[Browser] diário indisponível em %s: %s", self.dir, exc)

    @staticmethod
    def _podar(raiz: Path, manter: int) -> None:
        pastas = sorted(
            (p for p in raiz.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime
        )
        for velha in pastas[: max(0, len(pastas) - manter)]:
            shutil.rmtree(velha, ignore_errors=True)

    def _anexar(self, texto: str) -> None:
        try:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(texto)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[Browser] não escrevi no diário %s: %s", self.path, exc)

    def cabecalho(self, *, tarefa: str, modelo: str | None, sessao: str, limites: str) -> None:
        self._anexar(
            f"# Tarefa no navegador do servidor — `{self.dir.name}`\n\n"
            f"**tarefa:** {tarefa}\n"
            f"**sessão:** {sessao}\n"
            f"**modelo:** {modelo or '(o padrão do container)'}\n"
            f"**limites por chamada:** {limites}\n"
            f"**início (UTC):** {datetime.utcnow().isoformat(timespec='seconds')}\n\n---\n\n"
        )

    def passos(self, passos: list[dict]) -> int:
        """Anexa os passos ainda não escritos; devolve quantos já estão no diário."""
        novos = [p for p in passos or [] if int(p.get("n") or 0) > self.escritos]
        for passo in novos:
            self._anexar(passo_em_markdown(passo))
            self.escritos = max(self.escritos, int(passo.get("n") or 0))
        return self.escritos

    def fim(self, *, estado: str, resumo: str) -> None:
        self.fechado = True
        self._anexar(f"---\n\n## Fim\n\n- estado: **{estado}**\n\n```\n{resumo}\n```\n")

    def telemetria(self, payload: dict) -> None:
        """Campos opcionais do wrapper novo; o antigo segue sem bloco extra."""
        dados = {k: payload[k] for k in ("espera", "encerramentos", "conclusao", "juiz", "uso", "formato") if payload.get(k) is not None}
        if dados:
            self._anexar("## Telemetria do navegador\n\n```json\n" + json.dumps(dados, ensure_ascii=False, default=str) + "\n```\n\n")
