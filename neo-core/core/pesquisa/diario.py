"""Diário de uma pesquisa: o que o retriever entregou e o que o LLM gastou.

docs/pesquisa-web-implementacao-plan.md §2.2. Fica em
``/app/logs/pesquisa/<job_id>/``:

- ``trace.md``: o que aconteceu, legível;
- ``fontes.jsonl``: uma linha por fonte entregue ao GPT Researcher (URL pedida,
  URL final, via, data, tamanho e hash do texto);
- ``textos/<sha256>.txt``: o texto entregue de cada fonte (os números do relatório
  são conferidos contra ele);
- ``consultas.jsonl``: uma linha por subconsulta buscada, quantas fontes deu e se a
  busca falhou (nenhum backend respondeu);
- ``llm.jsonl``: uma linha por chamada ao proxy de LLM (modelo, tokens, tempo).

É arquivo, não memória do processo: o ``--reload`` do neo-core no meio de uma
pesquisa não zera o teto de fontes nem o de tokens. A conferência da entrega lê
``fontes.jsonl`` e ``textos/`` para saber o que o motor de fato viu.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from core.pesquisa.conferencia import url_canonica

RAIZ_PADRAO = Path("/app/logs/pesquisa")
_TRAVA = threading.Lock()


class Diario:
    def __init__(self, job_id: str, raiz: Path | None = None) -> None:
        self.job_id = str(job_id)
        self.dir = (raiz or RAIZ_PADRAO) / self.job_id

    def _anexar(self, nome: str, linha: str) -> None:
        with _TRAVA:
            self.dir.mkdir(parents=True, exist_ok=True)
            with open(self.dir / nome, "a", encoding="utf-8") as f:
                f.write(linha if linha.endswith("\n") else linha + "\n")

    def _linhas(self, nome: str) -> list[dict]:
        caminho = self.dir / nome
        if not caminho.exists():
            return []
        saida: list[dict] = []
        for linha in caminho.read_text(encoding="utf-8").splitlines():
            try:
                saida.append(json.loads(linha))
            except ValueError:
                continue  # linha cortada por um reinício no meio da escrita
        return saida

    def trace(self, texto: str) -> None:
        agora = datetime.now(timezone.utc).strftime("%H:%M:%S")
        self._anexar("trace.md", f"- `{agora}` {texto}")

    # ── fontes ──────────────────────────────────────────────────────────────
    def registrar_fonte(self, fonte: dict) -> None:
        self._anexar("fontes.jsonl", json.dumps(fonte, ensure_ascii=False))

    def fontes(self) -> list[dict]:
        return self._linhas("fontes.jsonl")

    def guardar_texto(self, sha256: str, texto: str) -> None:
        with _TRAVA:
            pasta = self.dir / "textos"
            pasta.mkdir(parents=True, exist_ok=True)
            (pasta / f"{sha256}.txt").write_text(texto, encoding="utf-8")

    def textos(self) -> dict[str, str]:
        """URL (a final e a pedida) → texto entregue. Fonte sem arquivo fica de fora."""
        saida: dict[str, str] = {}
        for f in self.fontes():
            caminho = self.dir / "textos" / f"{f.get('sha256')}.txt"
            if not caminho.exists():
                continue
            texto = caminho.read_text(encoding="utf-8")
            for campo in ("url", "url_busca"):
                if f.get(campo):
                    saida[f[campo]] = texto
        return saida

    # ── subconsultas ────────────────────────────────────────────────────────
    def registrar_consulta(self, consulta: str, fontes: int, *, falhou: bool = False) -> None:
        linha = {"consulta": consulta, "fontes": fontes}
        if falhou:
            linha["falhou"] = True
        self._anexar("consultas.jsonl", json.dumps(linha, ensure_ascii=False))

    def _consultas(self) -> dict[str, dict]:
        """Por subconsulta (sem caixa nem espaço repetido): texto, melhor contagem e
        se TODAS as vezes a busca falhou."""
        saida: dict[str, dict] = {}
        for c in self._linhas("consultas.jsonl"):
            texto = " ".join(str(c.get("consulta") or "").split())
            chave = texto.lower()
            if not chave:
                continue
            item = saida.setdefault(chave, {"texto": texto, "fontes": 0, "falhou": True})
            item["fontes"] = max(item["fontes"], int(c.get("fontes") or 0))
            item["falhou"] = item["falhou"] and bool(c.get("falhou"))
        return saida

    def numero_de_consultas(self) -> int:
        return len(self._consultas())

    def consultas_sem_fonte(self) -> list[str]:
        """Subconsultas buscadas que não deram fonte nenhuma, com a busca de pé."""
        return [c["texto"] for c in self._consultas().values() if c["fontes"] == 0 and not c["falhou"]]

    def consultas_que_falharam(self) -> list[str]:
        """Subconsultas sem fonte porque a busca não respondeu (não é "não existe")."""
        return [c["texto"] for c in self._consultas().values() if c["fontes"] == 0 and c["falhou"]]

    def urls_entregues(self) -> set[str]:
        """URLs canônicas já entregues (a pedida e a final, depois de redirect)."""
        urls: set[str] = set()
        for f in self.fontes():
            for campo in ("url", "url_busca"):
                if f.get(campo):
                    urls.add(url_canonica(f[campo]))
        return urls

    def fontes_entregues(self) -> int:
        return len({url_canonica(f["url"]) for f in self.fontes() if f.get("url")})

    # ── coleta de notícias (F6) ─────────────────────────────────────────────
    def marcar_coleta(self, fontes: int, falhas: list[str], busca_falhou: bool = False) -> None:
        """A coleta e a leitura terminaram. Um reload depois disto reata no redator, sem
        reler as páginas nem duplicar o diário."""
        self._anexar("coleta.jsonl", json.dumps(
            {"fontes": fontes, "falhas": falhas, "busca_falhou": busca_falhou}, ensure_ascii=False))

    def coleta_pronta(self) -> dict | None:
        linhas = self._linhas("coleta.jsonl")
        return linhas[-1] if linhas else None

    # ── falhas de leitura ───────────────────────────────────────────────────
    def registrar_falha(self, url: str, motivo: str) -> None:
        """Página que não abriu. As outras subconsultas da pesquisa não tentam de novo
        (na 1ª pesquisa da F3 o Reddit deu 403 anti-bot e foi relido a cada subconsulta)."""
        self._anexar("falhas.jsonl", json.dumps({"url": url, "motivo": motivo[:300]}, ensure_ascii=False))

    def urls_que_falharam(self) -> set[str]:
        return {url_canonica(f["url"]) for f in self._linhas("falhas.jsonl") if f.get("url")}

    # ── resultados fora do tema (não lidos) ─────────────────────────────────
    def registrar_fora_do_tema(self, resultado: dict, consulta: str, motivo: str = "fora do tema") -> None:
        """Resultado da busca descartado sem leitura: não cita nenhum nome forte do
        tema, ou é site de lição/cursinho (``motivo``)."""
        self._anexar("fora_do_tema.jsonl", json.dumps({
            "url": resultado.get("url"), "titulo": str(resultado.get("title") or "")[:200],
            "trecho": str(resultado.get("snippet") or "")[:300], "consulta": consulta,
            "motivo": motivo,
        }, ensure_ascii=False))

    def fora_do_tema(self) -> list[dict]:
        return self._linhas("fora_do_tema.jsonl")

    # ── sites oficiais descobertos (fontes=oficiais) ─────────────────────────
    def registrar_oficial(self, nome: str, host: str | None) -> None:
        """``host`` None = procurou e não achou: não procura de novo."""
        self._anexar("oficiais.jsonl", json.dumps({"nome": nome, "host": host}, ensure_ascii=False))

    def oficiais(self) -> dict[str, str | None]:
        """nome → host oficial (ou None), na ordem em que foram descobertos."""
        return {str(o.get("nome")): o.get("host") for o in self._linhas("oficiais.jsonl") if o.get("nome")}

    # ── LLM ─────────────────────────────────────────────────────────────────
    def registrar_llm(self, chamada: dict) -> None:
        self._anexar("llm.jsonl", json.dumps(chamada, ensure_ascii=False))

    def chamadas_llm(self) -> list[dict]:
        return self._linhas("llm.jsonl")

    def tokens_usados(self) -> int:
        return sum(int(c.get("entrada") or 0) + int(c.get("saida") or 0) for c in self.chamadas_llm())
