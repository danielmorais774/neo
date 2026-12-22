"""Diagnóstico do transporte JSON. Nunca corrige nem executa resposta inválida."""
import json
import re


class ModeloIncompativel(Exception):
    pass


def classificar(content, finish_reason=None):
    if finish_reason == "length":
        return "cortado"
    if not isinstance(content, str):
        return "outro"
    texto = content.strip()
    if not texto.startswith("{"):
        return "texto_antes"
    try:
        objeto, fim = json.JSONDecoder().raw_decode(texto)
    except (ValueError, TypeError):
        return "outro"
    resto = texto[fim:].strip()
    if not resto:
        return "valido" if isinstance(objeto, dict) else "outro"
    try:
        if json.loads(resto) == objeto:
            return "texto_depois_copia"
    except (ValueError, TypeError):
        pass
    return "texto_depois"


def classe_do_erro(exc):
    status = getattr(exc, "status_code", None)
    texto = str(exc).lower()
    if status == 400 and ("flagged" in texto or "moderation" in texto):
        return "modelo_recusou_prompt"
    if status == 404 and ("no endpoints" in texto or "no endpoint" in texto):
        return "modelo_incompativel"
    return "transporte"


def limpar(texto, segredos=()):
    texto = str(texto or "")
    for segredo in sorted((str(s) for s in segredos if s), key=len, reverse=True):
        texto = texto.replace(segredo, "[oculto]")
        texto = texto.replace(json.dumps(segredo, ensure_ascii=False)[1:-1], "[oculto]")
    return re.sub(r"<secret>.*?</secret>", "[credencial]", texto, flags=re.S)


def registrar(stats, resposta, segredos=()):
    choice = (getattr(resposta, "choices", None) or [None])[0]
    content = getattr(getattr(choice, "message", None), "content", None)
    fim = getattr(choice, "finish_reason", None)
    classe = classificar(content, fim)
    stats["chamadas"] = stats.get("chamadas", 0) + 1
    uso = getattr(resposta, "usage", None)
    if uso is not None:
        soma = stats.setdefault("uso_reportado", {"prompt_tokens": 0, "completion_tokens": 0, "custo_usd": 0.0, "chamadas_com_custo": 0})
        for campo in ("prompt_tokens", "completion_tokens"):
            soma[campo] += getattr(uso, campo, 0) or 0
        custo = getattr(uso, "cost", None)
        if custo is not None:
            soma["custo_usd"] += float(custo)
            soma["chamadas_com_custo"] += 1
    provider = getattr(resposta, "provider", None) or "nao_informado"
    providers = stats.setdefault("provedores", {})
    providers[str(provider)] = providers.get(str(provider), 0) + 1
    if classe != "valido":
        falhas = stats.setdefault("falhas", {})
        falhas[classe] = falhas.get(classe, 0) + 1
        texto = limpar(content, segredos)
        stats.setdefault("diagnosticos", []).append({
            "classe": classe, "finish_reason": fim, "provider": provider,
            "tamanho": len(content or ""), "inicio": texto[:80], "fim": texto[-80:],
        })
