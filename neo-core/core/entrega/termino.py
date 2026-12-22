"""E3: desfecho da entrega independente do estado da fila."""
from __future__ import annotations

from .evidencia import contains, locate, normalize, price


def gap_details(ledger) -> list[dict]:
    c = ledger.contract
    if c.tipo == "livre":
        return []
    if c.tipo == "acao":
        e = ledger.effect
        if not e.get("confirmed"):
            # `attempted`: o transporte começou e pode ter chegado; não é "nada enviado".
            issue = {"code": "effect_unconfirmed", "clicked": bool(e.get("clicked") or e.get("attempted"))}
            progresso = getattr(ledger, "effect_progress", None)
            if progresso and progresso.get("total"):
                # Questionário com contador: a prova é o placar, que o código
                # fecha sozinho. Pedir `confirmacao` depois de cada "Responder"
                # levou o job eb2843da a gastar duas notas recusadas no fim.
                issue["progresso"] = dict(progresso)
            return [issue]
        if not e.get("operation_id"):
            return [{"code": "operation_missing"}]
        if not e.get("fields"):
            return [{"code": "fields_missing"}]
        return []
    if c.tipo == "arquivo":
        if not ledger.downloads:
            return [{"code": "download_unconfirmed"}]
        return []
    chosen = ledger.ranked()[:c.quantidade]
    issues = []
    if len(chosen) < c.quantidade:
        issues.append({"code": "missing_items", "count": c.quantidade - len(chosen)})
    if c.tipo == "ranqueada":
        threshold = price(chosen[-1].current("preco").value) if chosen else None
        if len(chosen) < c.quantidade:
            seen = sorted((price(e.value) for item in ledger.candidates.values() if not item.discarded
                           and (e := item.current("preco")) is not None), reverse=c.criterio.ordem == "desc")
            threshold = seen[c.quantidade - 1] if len(seen) >= c.quantidade else None
        for item in ledger.candidates.values():
            ahead = threshold is None or not item.prices or any((price(p.value) <= threshold if c.criterio.ordem == "asc" else price(p.value) >= threshold)
                        for p in item.prices)
            if ahead and not item.discarded and ledger.missing(item):
                issues.append(_item_issue(ledger, item))
        if not ledger.coverage.get("catalog"):
            issues.append({"code": "coverage", **ledger.coverage})
    elif c.tipo in {"coleta", "resposta"}:
        for item in ledger.candidates.values():
            if not item.discarded and ledger.missing(item):
                issues.append(_item_issue(ledger, item))
    return issues


def _item_issue(ledger, item) -> dict:
    # `unopened`: só a lista falou deste candidato. Não é "falta o preço dele":
    # é "ninguém olhou", e a saída é abrir a página ou descartar com motivo.
    opened = any(e.source == "pagina_do_item" for e in list(item.fields.values()) + item.prices)
    issue = {"code": "item_fields", "url": item.key, "fields": ledger.missing(item),
             # Tentou abrir e falhou ("acesso") não é ruído da lista: é pendência própria.
             "unopened": not opened and ledger.contract.fonte == "pagina_do_item" and "acesso" not in item.errors}
    if item.errors.get("pix") and "preco" in issue["fields"]:
        issue["pix_gap"] = item.errors["pix"]
        issue["unopened"] = False
    if issue["unopened"]:
        issue["title"] = item.title
        listed = item.current("preco")
        issue["list_price"] = listed.value if listed else ""
    return issue


def render_gap(issue: dict) -> str:
    code = issue["code"]
    if code == "missing_items": return f"faltam {issue['count']} itens com todos os campos conferidos"
    if code == "item_fields" and issue.get("pix_gap"):
        return f"conferir {issue['url']}: {issue['pix_gap']}"
    if code == "item_fields": return f"conferir {issue['url']}: {', '.join(issue['fields'])}"
    if code == "coverage":
        if not issue.get("scope_known", bool(issue.get("read"))):
            return "censo da listagem indeterminado; falta cobertura do catálogo"
        return f"alcance limitado aos {issue['read']} itens lidos; falta cobertura do catálogo"
    # A recusa diz COMO provar: no job 8aae58ee o modelo recebeu a mesma frase
    # três vezes e saiu navegando entre as questões, sem saber o que faltava.
    # O "como provar" só cabe quando houve envio. Sem envio, pedir a
    # `confirmacao` empurrou o modelo do job b6e4f89b a procurar um botão de
    # envio só para ter prova: um portão nunca pode pedir um efeito.
    if code == "effect_unconfirmed" and issue.get("progresso"):
        placar = issue["progresso"]
        return (f"o placar da série está em {placar.get('respondidas', 0)} de {placar['total']} com envio "
                "confirmado pela página (SEU PROGRESSO): faça as que faltam; quando a série fechar, o "
                "código confirma o efeito sozinho. Não registre `confirmacao` e não envie nem finalize "
                "só para produzir prova")
    return {"effect_unconfirmed": ("executei o comando final, mas não vi confirmação nova na página. Para provar, "
                                   # Vale para os dois navegadores: o local anota com
                                   # `note` + `confirmacao`; o do servidor devolve o campo.
                                   "registre como `confirmacao` o trecho NOVO e exato que a página mostrou depois do envio")
                                  if issue.get("clicked") else
                                  "nada foi enviado nesta tarefa, então o efeito pedido não foi confirmado. Não envie "
                                  "nem finalize só para produzir prova",
            "operation_missing": "falta a chave de autorização única da ação", "fields_missing": "falta a leitura dos campos no fim",
            "download_unconfirmed": "o download não chegou ao registro com tamanho e tipo conferidos"}.get(code, "consulta não concluída")


def gaps(ledger) -> list[str]:
    # Compatibilidade dos portões/diários; a interface usa os códigos estruturados.
    details = gap_details(ledger)
    unopened = [i for i in details if i["code"] == "item_fields" and i.get("unopened")]
    lines = [render_gap(i) for i in details if not (i["code"] == "item_fields" and i.get("unopened"))]
    if unopened:
        # UMA linha para os candidatos que só a lista mostrou. Uma por item, com
        # "nome, preco, link, imagem" em cada, eram 69 linhas de tinta e cabo no
        # cd34a86c: o livro estourava o teto do prompt e o modelo nunca via o que
        # faltava de verdade nem o "contrato cumprido".
        names = [ledger.short_key(i["url"]) + (f" ({i['title'][:40]})" if i.get("title") else "") for i in unopened]
        line = (f"{len(unopened)} candidato(s) da lista sem página aberta nem descarte"
                + (" com preço até o do último colocado" if ledger.contract.tipo == "ranqueada" else "")
                + ": abra a página dos que atendem ao pedido; os fora do critério saem com "
                + "descartar {\"chaves\": [...], \"motivo\": \"fora_do_criterio:<restrição>\"}: " + "; ".join(names))
        at = next((n for n, i in enumerate(d for d in details if not (d["code"] == "item_fields" and d.get("unopened")))
                   if i["code"] == "coverage"), len(lines))
        lines.insert(at, line)
    return lines


# O laço parou por um freio dele (recusas, limite, erro, prazo), não por uma
# decisão de alguém. Com o livro sem pendência, isso não tira nada da entrega:
# o contrato é cumprido pelos fatos provados, não pelo `done` do modelo.
LOOP_STOPS = frozenset({"failed", "error", "round_limit", "action_limit", "timeout"})


def outcome(ledger, *, termination: str, judge: bool | None = None) -> tuple[str, list[str]]:
    missing = gaps(ledger)
    if termination != "done" and not (termination in LOOP_STOPS and not missing):
        missing.append(f"a execução terminou por {termination}")
    if judge is False:
        missing.append("o verificador da tarefa não aprovou")
    if not missing:
        return "complete", []
    has_data = any(c.fields or c.prices for c in ledger.candidates.values()) or ledger.effect.get("confirmed") or ledger.downloads
    # blocked descreve impedimento real; vazio sem diagnóstico continua parcial.
    return ("blocked" if ledger.blocker and not has_data else "partial"), missing + ([ledger.blocker] if ledger.blocker else [])


def confirm_effect(*, before: str, after: str, excerpt: str, clicked: bool,
                   operation_id: str, fields: list[str]) -> dict:
    """Amostras da mesma região ou da página que substituiu o formulário."""
    needle = normalize(excerpt)
    import re
    actual = normalize(after)
    # Mesma regra das provas: espaço não é prova (ver evidencia.locate).
    spans = locate(needle, actual, bounded=False) if needle else []
    valid = any(not re.search(r"\b(nao|not|erro|error|falha\w*|failed|cancelad\w*|cannot)\b",
                              actual[max(0, a-40):min(len(actual), b+40)]) for a, b in spans)
    confirmed = bool(clicked and needle and valid and not contains(normalize(before), needle))
    return {"confirmed": confirmed, "clicked": bool(clicked), "excerpt": excerpt if confirmed else "", "operation_id": operation_id,
            "fields": list(fields)}


class Gate:
    def __init__(self, *, max_refusals: int = 3, extra_steps: int = 8):
        self.max_refusals, self.extra_steps = max_refusals, extra_steps
        self.refusals = 0
        self.first_step: int | None = None

    def check(self, ledger, step: int) -> list[str]:
        missing = gaps(ledger)
        if not missing:
            return []
        if self.first_step is None:
            self.first_step = step
        if self.refusals >= self.max_refusals or step - self.first_step >= self.extra_steps:
            return []  # aceita o término, mas outcome continua partial
        self.refusals += 1
        return missing
