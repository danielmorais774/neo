"""E4–E6: valores só entram por substituição em código; fallback verificável."""
from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal

from .evidencia import price


def markdown(value: str) -> str:
    return re.sub(r"([\\`*_{}\[\]<>()#!|])", r"\\\1", str(value)).replace("\n", " ")


def money(value: Decimal) -> str:
    return "R$ " + f"{value:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def field(item: dict, name: str) -> str:
    return str((item.get("fields", {}).get(name) or {}).get("value") or "")


def whole(item: dict) -> str:
    name = markdown(field(item, "nome") or field(item, "valor") or "Item conferido")
    link = field(item, "link")
    if link:
        # Não deixar fechar o destino markdown para injetar outro link.
        name = f"[{name}]({link.replace('(', '%28').replace(')', '%29')})"
    p = field(item, "preco")
    return name + (f", por {markdown(p)} {markdown(item['fields']['preco'].get('label', ''))}" if p else "")


def coverage(result: dict) -> str:
    if result["contract"]["tipo"] != "ranqueada":
        count = len(result["items"])
        return f"{count} " + ("item conferido" if count == 1 else "itens conferidos")
    c = result["coverage"]
    total = f" de {c['displayed']}" if c.get("displayed") is not None else ""
    if not c.get("scope_known", bool(c.get("read"))):
        visited = c.get("visited", 0)
        return (f"conferi {visited} " + ("página de item" if visited == 1 else "páginas de itens")
                + "; censo da listagem indeterminado; comparação limitada aos itens lidos")
    scope = f"li {c.get('read', 0)}{total} resultados"
    if c.get("ordered"):
        scope += ", em ordem de preço conferida"
    if not c.get("catalog"):
        scope += "; comparação limitada aos itens lidos"
    return scope


def table(result: dict) -> str:
    columns = [(name, title) for name, title in (("imagem", "Imagem"), ("nome", "Produto"), ("preco", "À vista"),
               ("parcelado", "Parcelado"), ("vendedor", "Vendedor"), ("valor", "Valor"))
               if name in result["contract"]["campos"]]
    if not columns or not result["items"]:
        return ""
    payment = result["contract"]["criterio"]["preco_tipo"]
    if payment in {"parcelado", "pix"}:
        columns = [(k, ("Parcela" if payment == "parcelado" else "Pix") if k == "preco" else t)
                   for k, t in columns]
    lines = ["| " + " | ".join(t for _, t in columns) + " |",
             "| " + " | ".join("--:" if k in {"preco", "parcelado"} else "---" for k, _ in columns) + " |"]
    for item in result["items"]:
        cells = []
        for name, _ in columns:
            value = markdown(field(item, name)) or "Não conferido"
            if name == "imagem" and field(item, "imagem"):
                url = field(item, "imagem").replace("(", "%28").replace(")", "%29")
                value = f"![{markdown(field(item, 'nome') or 'Produto')}]({url})"
            if name == "nome" and field(item, "link"):
                url = field(item, "link").replace("(", "%28").replace(")", "%29")
                value = f"[{value}]({url})"
            cells.append(value)
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def receipt(result: dict) -> str:
    times = [e["at"] for item in result["items"] + result.get("partial_items", []) for e in item["fields"].values() if e.get("at")]
    at = max(times) if times else ""
    if at:
        try:
            from zoneinfo import ZoneInfo
            at = datetime.fromisoformat(at).astimezone(ZoneInfo("America/Fortaleza")).strftime("%d/%m/%Y às %H:%M (%z)")
        except ValueError:
            at = ""
    source = "página de cada item" if result["contract"]["fonte"] == "pagina_do_item" else "lista"
    return (f"Conferido na {source}" + (f" em {at}" if at else "") + " · " + coverage(result)) if result["items"] else ""


def _o_que_a_tarefa_fez(placar: dict) -> str:
    """Quantas ESTA tarefa enviou e quais já estavam marcadas, pelo livro.

    É o código que conta: no job c8826fea o `done` do modelo disse "as 4
    pendentes" com 7 enviadas, e o cérebro, sem a conta pronta, respondeu "as
    10 foram respondidas" a quem perguntou quantas faltavam.
    """
    partes = []
    enviadas = placar.get("enviadas_nesta_tarefa") or []
    if enviadas:
        partes.append(f"Marquei e enviei {len(enviadas)} ({placar.get('enviadas_nesta_tarefa_faixas', '')}).")
    ja = placar.get("ja_estavam") or []
    if ja:
        partes.append(("Já estava marcada: " if len(ja) == 1 else "Já estavam marcadas: ")
                      + f"{placar.get('ja_estavam_faixas', '')}.")
    return " ".join(partes)


def _nome_da_tarefa(kind: str) -> str:
    """«Consulta» só é consulta na coleta: numa ação ou num download, o texto
    de loja mente sobre o que a tarefa era (classe J)."""
    return "consulta" if kind in {"coleta", "ranqueada"} else "tarefa"


def fallback(result: dict) -> tuple[str, str]:
    kind, state = result["contract"]["tipo"], result["outcome"]
    placar = result.get("progresso_placar") or {}
    fez = _o_que_a_tarefa_fez(placar) if kind == "acao" and placar.get("total") else ""
    if state == "blocked":
        conclusion = f"**A {_nome_da_tarefa(kind)} ficou bloqueada.**"
    elif state == "partial" and kind == "acao" and placar.get("total") and placar.get("nao_vistas"):
        # "Não vista" não é "sem resposta" (job b6e4f89b: as 10 já estavam
        # salvas e a tarefa só abriu três).
        feitas = placar.get("respondidas", 0)
        conclusion = (f"**Conferi {placar.get('vistas', 0)} de {placar['total']} questões "
                      f"({feitas} respondida{'' if feitas == 1 else 's'}); não abri {placar.get('nao_vistas_faixas', '')}.**")
    elif (state == "partial" and kind == "acao" and placar.get("total")
          and placar.get("nada_marcado_nesta_tarefa")
          and placar.get("pendentes") and placar.get("pendentes") == placar.get("pendentes_encontradas")):
        # Job ad9db2e9: as 10 já estavam marcadas quando a tarefa chegou, e ela
        # não tocou em nenhuma. "A página confirma 0 de 10" punha na boca da
        # página uma negativa que ela não disse: não há prova nem de que estão
        # salvas, nem de que faltam.
        n = len(placar["pendentes"])
        conclusion = (f"**{n} de {placar['total']} já estavam marcadas quando cheguei, mas a página não "
                      "mostra se estão salvas. Não marquei nem enviei nada.**")
    elif state == "partial" and kind == "acao" and placar.get("total"):
        # Questionário com contador: o placar da página É o desfecho. "Não
        # consegui confirmar a ação" com 7/10 confirmadas abaixo era meia
        # verdade (job 8aae58ee).
        conclusion = (f"**Ficou incompleto: a página confirma {placar.get('respondidas', 0)} de "
                      f"{placar['total']} respondidas." + (" " + fez if fez else "") + "**")
    elif state == "partial":
        conclusion = {"acao": "**Não consegui confirmar a ação.**", "arquivo": "**Não consegui confirmar o download.**"}.get(kind, "**Não consegui concluir a consulta.**")
    elif kind == "acao" and (result.get("effect") or {}).get("ja_estava"):
        # Cumprido ANTES da tarefa (job ad9db2e9): dizer "a página confirmou a
        # ação" faria a ação parecer desta tarefa.
        feito = (f" a página já mostrava {placar['respondidas']} de {placar['total']} respondidas"
                 if placar.get("total") else " a página já mostrava o pedido cumprido")
        conclusion = f"**Já estava feito:{feito}. Não marquei nem enviei nada.**"
    elif kind == "acao" and placar.get("total") and fez:
        conclusion = (f"**A página confirmou a ação: {placar.get('respondidas', 0)} de {placar['total']} "
                      f"respondidas. {fez}**")
    elif kind == "acao":
        conclusion = "**A página confirmou a ação.**"
    elif kind == "arquivo":
        conclusion = "**O download foi conferido.**"
    elif kind == "ranqueada" and result["items"]:
        order = result["contract"]["criterio"]["ordem"]
        conclusion = f"**{'Menor' if order == 'asc' else 'Maior'} preço conferido:** " + whole(result["items"][0]) + "."
    else:
        conclusion = "**A consulta foi conferida.**"
    parts = [table(result)]
    partial = result.get("partial_items", [])
    if partial:
        partial_table = table({**result, "items": partial})
        if partial_table:
            parts.append("Dados parciais, sem posição no ranking:\n\n" + partial_table)
    if result.get("progresso"):
        # O placar da página (contador "Questão N de M"): sem ele, a entrega do
        # job 542b36dc não dizia quantas questões ficaram salvas.
        parts.append("\n".join(markdown(linha) for linha in result["progresso"]))
    if kind == "acao":
        # Com o placar acima, "Campos preenchidos" repetiria as mesmas linhas.
        parts += [action_confirmation(result), "" if result.get("progresso") else action_fields(result)]
    if result.get("blocker"):
        bloqueio = markdown(result["blocker"]).strip().rstrip(".")
        bloqueio = bloqueio[:1].upper() + bloqueio[1:] + "."
        # Oferecer o navegador local a quem já está nele é texto de outro
        # contexto (jobs be08983a, 8f5c4fac e d129ab90, todos locais).
        parts.append(bloqueio + ("" if result.get("navegador") == "local" else " Posso tentar pelo seu navegador local?"))
    if result["gaps"]:
        parts.append(public_gaps(result))
    r = receipt(result)
    if r:
        parts.append(r)
    return conclusion, "\n\n".join(p for p in parts if p)


def action_confirmation(result: dict) -> str:
    effect = result.get("effect") or {}
    return "Confirmação lida na página: “" + markdown(effect.get("excerpt", "")) + "”." if effect.get("confirmed") else ""


def action_fields(result: dict) -> str:
    fields = (result.get("effect") or {}).get("fields", [])
    return "Campos preenchidos:\n" + "\n".join("- " + markdown(f) for f in fields) if fields else ""


def public_gaps(result: dict) -> str:
    details = result.get("gap_details", [])
    messages = []
    labels = {"nome": "nome", "preco": "preço", "link": "endereço", "imagem": "imagem", "parcelado": "parcelamento"}
    for issue in details:
        code = issue["code"]
        if code == "missing_items":
            count = issue['count']
            messages.append("Falta confirmar um item." if count == 1 else f"Falta confirmar {count} itens.")
        elif code == "coverage": messages.append("A comparação está limitada às páginas que consegui ler.")
        elif code == "item_fields" and issue.get("unopened"):
            unopened = sum(1 for i in details if i["code"] == "item_fields" and i.get("unopened"))
            ranked = result["contract"]["tipo"] == "ranqueada"
            messages.append(
                (f"A lista tinha {unopened} " + ("item" if unopened == 1 else "itens")
                 + (" mais barato" + ("" if unopened == 1 else "s") + " que o último colocado" if ranked and result["contract"]["criterio"]["ordem"] == "asc"
                    else " à frente do último colocado" if ranked else "")
                 + " que não abri nem descartei; podem não atender ao pedido.")
                if unopened else "")
        elif code == "item_fields":
            if issue.get("pix_gap"):
                gap = str(issue["pix_gap"])
                messages.append(gap[:1].upper() + gap[1:] + ".")
            names = ", ".join(labels.get(f, "dados da página") for f in issue["fields"])
            messages.append("Há páginas de candidatos com " + names + " ainda sem confirmação.")
        elif code == "effect_unconfirmed" and (result.get("progresso_placar") or {}).get("total"):
            placar = result["progresso_placar"]
            encontradas = placar.get("pendentes_encontradas") or []
            minhas = placar.get("pendentes_minhas_faixas", placar.get("pendentes_faixas"))
            if minhas:
                messages.append(f"Sem envio confirmado pela página: {minhas}.")
            if encontradas:
                messages.append("Já estavam marcadas quando cheguei, sem prova de que estão salvas: "
                                f"{placar.get('pendentes_encontradas_faixas', '')}.")
            if placar.get("nao_vistas_faixas"):
                messages.append("As que não abri podem já estar respondidas: esta tarefa não as viu.")
            if not placar.get("pendentes_faixas") and not placar.get("nao_vistas_faixas"):
                messages.append("As que estão sem ✓ não tiveram o envio confirmado pela página.")
        elif code == "effect_unconfirmed": messages.append("O comando de envio foi executado, mas não encontrei uma confirmação nova." if issue.get("clicked") else "Nada foi enviado nesta tarefa.")
        elif code == "download_unconfirmed": messages.append("Não consegui confirmar que o arquivo terminou de baixar com o tamanho e o tipo esperados.")
        elif code in {"fields_missing", "operation_missing"}: messages.append("Falta informação para confirmar a ação com segurança.")
    termination = result.get("termination", "done")
    failure = result.get("failure") or {}
    nome = _nome_da_tarefa(result["contract"]["tipo"])
    cause = {"round_limit": f"A {nome} atingiu o limite de rodadas sem conseguir avançar nas leituras pendentes.",
             "reader_incompatible": "O leitor do navegador precisa ser atualizado para conferir esses preços. Reinicie o aplicativo desktop e tente novamente.",
             "action_limit": f"A {nome} atingiu o limite de ações antes de terminar.",
             "evidence_exhausted": "Não consegui comprovar os campos pendentes nas leituras da página; encerrei as tentativas repetidas.",
             "protocol_error": "Não consegui interpretar a resposta do agente após as tentativas de recuperação. Nenhuma ação dessa resposta foi executada.",
             # O freio de recusas: as travas do navegador barraram as ações
             # seguidas. "Não conseguiu corrigir os argumentos" escondia QUAL
             # trava foi (job 542b36dc: a do envio único).
             "validation_error": ("Parei depois de várias ações seguidas recusadas pelas travas do navegador"
                                  + (f" (a primeira: {markdown(failure['motivo'])})" if failure.get("motivo") else "")
                                  + ".")}.get(failure.get("code"))
    if cause:
        messages.append(cause)
    elif termination != "done":
        messages.append({"timeout": "O tempo disponível acabou.", "stopped": "A execução foi interrompida.", "cancelled": "A execução foi cancelada.", "waiting": f"A {nome} aguarda sua resposta.", "give_up": f"Não consegui avançar na {nome}."}.get(termination, "A execução encontrou um problema antes de terminar."))
    if not messages and result.get("gaps") and not result.get("blocker"):
        messages.append("Ainda faltam informações verificadas para concluir o pedido.")
    return "\n".join(dict.fromkeys(messages))


def compact_result(result: dict) -> dict:
    """Só a projeção necessária à prosa; provas completas ficam na conferência."""
    return {"contract": result["contract"], "outcome": result["outcome"], "coverage": result["coverage"],
            "failure": result.get("failure", {}),
            "blocker": result.get("blocker", ""), "limitations": public_gaps(result),
            # O código acrescenta o placar ao relatório; aqui é só para a
            # introdução não contradizê-lo.
            "progress": list(result.get("progresso") or []),
            "items": [{"ref": "{{" + str(i) + "}}", "fields": {k: e["value"] for k, e in item["fields"].items()}}
                      for i, item in enumerate(result["items"], 1)],
            # Sem as fichas {{confirmacao}}/{{campos}}: o relatório já cola os
            # dois blocos, e no meio da frase eles quebravam a introdução.
            "effect": {"confirmed": bool(result.get("effect", {}).get("confirmed"))}}


def tokens(result: dict) -> dict[str, str]:
    values = {str(i): whole(item) for i, item in enumerate(result["items"], 1)}
    values.update(tabela=table(result), cobertura=coverage(result),
                  quantidade_pedida=str(result["contract"]["quantidade"]),
                  quantidade_confirmada=str(len(result["items"])),
                  quantidade_faltante=str(max(0, result["contract"]["quantidade"] - len(result["items"]))),
                  lacunas=public_gaps(result),
                  descartados="; ".join(markdown(c["key"] + ": " + c["discarded"]) for c in result["candidates"] if c["discarded"]),
                  divergencias="; ".join(markdown(c["key"]) for c in result["candidates"] if len({p["value"] for p in c["prices"]}) > 1))
    if result["contract"]["tipo"] == "acao":
        # Fora de uma ação estes blocos saem VAZIOS: "não houve confirmação de
        # nem de ." foi parar no chat do cd34a86c. Token que não cabe no tipo
        # de entrega não existe.
        values.update(confirmacao=action_confirmation(result), campos=action_fields(result))
    amounts = [price(field(item, "preco")) for item in result["items"] if field(item, "preco")]
    if len(amounts) == len(result["items"]) and amounts:
        values["total"] = money(sum(amounts, Decimal("0")))
        for a, left in enumerate(amounts, 1):
            for b, right in enumerate(amounts, 1):
                values[f"dif {a} {b}"] = money(abs(left - right)) + (" mais barato" if left < right else " mais caro" if left > right else " de diferença")
    return values


def check_draft(draft: str, result: dict) -> list[str]:
    known = tokens(result)
    refs = re.findall(r"\{\{([^{}]+)\}\}", draft)
    issues = ["referência desconhecida: " + ref for ref in refs if ref not in known]
    issues += ["referência vazia: " + ref for ref in refs if ref in known and not str(known[ref]).strip()]
    # Frase que NEGA a confirmação só pode contar o que falta. "os
    # {{quantidade_pedida}} produtos não puderam ser confirmados" saiu em cima de
    # uma tabela com os três conferidos (cd34a86c).
    missing = int(known.get("quantidade_faltante") or 0)
    for sentence in re.split(r"[.!?\n]", normalize_prose(draft)):
        if not re.search(r"\bn[aã]o\b[^.]*\b(confirm|confer|comprov|verific)", sentence):
            continue
        if re.search(r"\{\{(quantidade_pedida|quantidade_confirmada)\}\}", sentence):
            issues.append("frase nega a confirmação com a contagem dos itens conferidos; use quantidade_faltante")
        elif "{{quantidade_faltante}}" in sentence and not missing:
            issues.append("frase nega a confirmação de itens, mas nenhum item pedido ficou faltando")
    prose = re.sub(r"\{\{[^{}]+\}\}", "", draft)
    # Uma referência permitida também precisa ter o tipo certo na frase.
    for match in re.finditer(r"\{\{(total|dif \d+ \d+|\d+)\}\}\s*(?:dos?\s+)?(?:itens|produtos|ofertas|resultados|pessoas|campos|paginas)\b", normalize_prose(draft)):
        issues.append("valor ou item usado como contagem; use quantidade_pedida, quantidade_confirmada ou quantidade_faltante")
    if "{{" in prose or "}}" in prose:
        issues.append("referência malformada")
    if re.search(r"\d|r\$|https?://|www\.", prose, re.I):
        issues.append("valor escrito à mão fora dos blocos")
    for sentence in re.split(r"[.!?\n]", draft):
        if len(set(re.findall(r"\{\{(\d+)\}\}", sentence))) > 1:
            issues.append("frase mistura itens")
    if re.search(r"mais barat|menor pre[cç]o|mais em conta|maior pre[cç]o", prose, re.I):
        if "{{1}}" not in draft or not result["coverage"].get("catalog"):
            issues.append("superlativo sem cobertura do catálogo")
    if result["outcome"] != "complete" and re.search(r"\b(enviei|baixei|conferi|conclu[ií]|terminei)\b", prose, re.I):
        issues.append("conclusão incompatível com o desfecho")
    kind = result["contract"]["tipo"]
    if re.search(r"\b(enviei|enviad[oa]|submeti|publiquei)\b", prose, re.I) and kind != "acao":
        issues.append("afirma efeito em uma entrega que não é de ação")
    if re.search(r"\b(baixei|download conclu[ií]do)\b", prose, re.I) and kind != "arquivo":
        issues.append("afirma download em uma entrega que não é de arquivo")
    counts = {"dois": 2, "duas": 2, "tres": 3, "três": 3, "quatro": 4, "cinco": 5,
              "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10}
    for m in re.finditer(r"\b(dois|duas|tr[eê]s|quatro|cinco|seis|sete|oito|nove|dez)\s+(?:itens|produtos|ofertas|resultados)\b", prose, re.I):
        if counts[m[1].casefold()] != len(result["items"]):
            issues.append("contagem não bate com os itens conferidos")
    if result["gaps"] and "{{lacunas}}" not in draft:
        issues.append("faltam as lacunas")
    return list(dict.fromkeys(issues))


def normalize_prose(text: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))


def render_draft(draft: str, result: dict) -> str:
    issues = check_draft(draft, result)
    if issues:
        raise ValueError("; ".join(issues))
    values = tokens(result)
    return re.sub(r"\{\{([^{}]+)\}\}", lambda m: values[m[1]], draft)
