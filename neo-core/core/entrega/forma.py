"""Forma do turno em código. A guarda sem job mede; não bloqueia a resposta."""
from __future__ import annotations

import re
from .evidencia import normalize


def turn_shape(*, voice=False, has_job=False, short=False, has_material=False) -> str:
    if voice:
        return "voz"
    if has_job:
        return "andamento"
    if short:
        return "curta"
    return "rica" if has_material else "texto"


def shape_guide(shape: str, config) -> str:
    if shape in {"voz", "curta"}:
        return "Responda com a conclusão, em uma frase curta, sem tabela nem títulos."
    if shape == "andamento":
        return f"A tarefa será entregue pelo job. Responda com uma frase de andamento, até {config.andamento_max_chars} caracteres, sem antecipar resultado."
    if shape != "rica":
        return ""
    return ("Forma da resposta final: comece com a conclusão em negrito. "
            "Se houver ao menos dois itens e dois atributos comparáveis, use uma tabela. "
            f"Use ### somente com pelo menos {config.titulos_min_partes} partes e {config.titulos_min_chars} caracteres. "
            f"Prefira até {config.bullets_max} itens em listas. Use links com nome, pt-BR e no máximo uma ressalva. "
            "Não transforme andamento em resposta final nem acrescente fatos só para preencher uma tabela.")


def shadow_audit(text: str, material: str) -> dict:
    """Sinal de presença, sem declarar valor correto só porque ele aparece no texto."""
    seen = normalize(material)
    facts = re.findall(r"https?://[^\s)]+|R\$\s*[\d.,]+", text)
    missing = sum(1 for value in facts if normalize(value) not in seen)
    # Só contagens vão ao diário. Nenhum bloqueio nem reescrita na fase sombra.
    return {"mode": "sombra", "facts": len(facts), "unlinked": missing}
