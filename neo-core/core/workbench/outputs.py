"""Saída grande de tool: o que o modelo vê no lugar dela (docs/saida-grande-plan.md, C2).

A saída inteira fica guardada em ``/workspace/.outputs`` (``WorkbenchSandbox.spill``) e o
modelo recebe uma PRÉVIA pelo tipo, que é o que deixa ele pedir o pedaço certo:

- JSON → a **forma**: chave → tipo, tamanho das listas, as chaves do 1º item, escalares curtos,
  e exemplos de ``output_query`` com os caminhos reais;
- NDJSON / CSV / TSV → cabeçalho (ou chaves), primeiras linhas e o total;
- texto / log → o começo e o FIM (no log, o erro está no fim);
- binário → só o tamanho.

Medido em 25/11 (Portwatch): os primeiros 60 KB de um JSON de 283 KB eram `news` e
`efforts`; o ranking (`history`, `changes`) vinha depois do corte e o modelo anunciou o
líder errado em todas as execuções. Tudo aqui é puro (sem Docker): testável à parte.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

#: Onde as saídas grandes ficam (a faxina apaga depois de ``[faxina] outputs_horas``).
OUTPUTS_DIR = "/workspace/.outputs"

_SCALAR_MAX = 48
_KEYS_MAX = 14
#: Itens de uma lista olhados para juntar as chaves (um campo que só alguns têm, como
#: `nuked` no tracker, aparece com "?").
_ITEMS_SCANNED = 200
_ITEM_KEYS_MAX = 40
_NESTED_KEYS_MAX = 12
_TEXT_TAIL_SHARE = 0.3


@dataclass
class Preview:
    #: json | ndjson | csv | tsv | text | binary
    kind: str
    #: O texto que vai no lugar da saída.
    body: str
    lines: int
    examples: list[str] = field(default_factory=list)


def output_name(kind: str, now: datetime | None = None) -> str:
    """``20261125-182440-a1b2c3.json``: ordenável e sem colisão entre turnos paralelos."""
    ext = {"json": "json", "ndjson": "ndjson", "csv": "csv", "tsv": "tsv"}.get(kind, "txt")
    return f"{(now or datetime.utcnow()).strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}.{ext}"


def detect_kind(text: str) -> tuple[str, Any]:
    """O tipo da saída e, para JSON, o valor já carregado (para não parsear duas vezes)."""
    if "\x00" in text[:8192]:
        return "binary", None
    corpo = text.strip()
    if corpo[:1] in ("{", "["):
        try:
            return "json", json.loads(corpo)
        except ValueError:
            pass
    linhas = [ln for ln in corpo.splitlines()[:6] if ln.strip()]
    if len(linhas) >= 2 and all(_is_json_object(ln) for ln in linhas[:3]):
        return "ndjson", None
    for kind, sep in (("tsv", "\t"), ("csv", ","), ("csv", ";")):
        contagens = [ln.count(sep) for ln in linhas]
        if len(linhas) >= 3 and contagens[0] >= 1 and len(set(contagens)) == 1:
            return kind, sep
    return "text", None


def _is_json_object(line: str) -> bool:
    s = line.strip()
    if not (s.startswith("{") and s.endswith("}")):
        return False
    try:
        return isinstance(json.loads(s), dict)
    except ValueError:
        return False


# ── JSON: a forma ─────────────────────────────────────────────────────────────


def _scalar(value: Any) -> str:
    if isinstance(value, str):
        curto = value if len(value) <= _SCALAR_MAX else value[: _SCALAR_MAX - 1] + "…"
        return json.dumps(curto, ensure_ascii=False)
    return json.dumps(value, ensure_ascii=False)


def _keys(obj: dict) -> str:
    chaves = list(obj.keys())
    mais = f", …(+{len(chaves) - _KEYS_MAX})" if len(chaves) > _KEYS_MAX else ""
    return ", ".join(str(k) for k in chaves[:_KEYS_MAX]) + mais


def _item_keys(items: list) -> str:
    """As chaves dos itens de uma lista de objetos, com um nível de aninhamento.

    Sessão b727e462 (25/11): a forma mostrava `{id, name, …, gta, …(+7)}` e o modelo gastou 4
    rodadas chutando `.score`, `.overall` e `.rank`, que não existem; o que existe está em
    `gta{…, render, fps, stability}`. Com os campos à vista, não há o que chutar.
    """
    dicts = [x for x in items[:_ITEMS_SCANNED] if isinstance(x, dict)]
    ordem: list[str] = []
    contagem: dict[str, int] = {}
    exemplo: dict[str, Any] = {}
    for item in dicts:
        for k, v in item.items():
            if k not in contagem:
                ordem.append(k)
                contagem[k] = 0
                exemplo[k] = v
            contagem[k] += 1
            if exemplo[k] in (None, "", [], {}) and v not in (None, "", [], {}):
                exemplo[k] = v
    partes = []
    for k in ordem[:_ITEM_KEYS_MAX]:
        v = exemplo[k]
        nome = f"{k}?" if contagem[k] < len(dicts) else str(k)
        if isinstance(v, dict) and v:
            sub = list(v)[:_NESTED_KEYS_MAX]
            mais = ", …" if len(v) > _NESTED_KEYS_MAX else ""
            partes.append(f"{nome}{{{', '.join(map(str, sub))}{mais}}}")
        elif isinstance(v, list) and v and isinstance(v[0], dict):
            sub = list(v[0])[:8]
            partes.append(f"{nome}[{{{', '.join(map(str, sub))}}}]")
        elif isinstance(v, list):
            partes.append(f"{nome}[]")
        else:
            partes.append(nome)
    if len(ordem) > _ITEM_KEYS_MAX:
        partes.append(f"…(+{len(ordem) - _ITEM_KEYS_MAX})")
    return ", ".join(partes)


_RE_DATA = re.compile(r"^\d{4}-\d{2}-\d{2}")


def _campo_de_data(items: list) -> str | None:
    """O campo de data dos itens (string ISO em quase todos), ou ``None``."""
    dicts = [x for x in items[:_ITEMS_SCANNED] if isinstance(x, dict)]
    if len(dicts) < 2:
        return None
    for k in dicts[0]:
        com_data = sum(1 for d in dicts if isinstance(d.get(k), str) and _RE_DATA.match(d[k]))
        if com_data >= 0.9 * len(dicts):
            return str(k)
    return None


def list_order(items: list) -> tuple[str, str] | None:
    """``(campo, "crescente" | "decrescente" | "fora de ordem")`` de uma lista datada.

    Sessão 764c3932 (26/11): `history: [6 × {date, …}]` não dizia que o mais novo é o
    último; o modelo leu `.history[0]` (21/11) como o estado de hoje e o aviso saiu com o
    líder de cinco dias antes. A ordem é contada aqui, item por item, não suposta.
    """
    campo = _campo_de_data(items)
    if campo is None:
        return None
    datas = [x[campo] for x in items if isinstance(x, dict) and isinstance(x.get(campo), str)]
    if len(datas) < 2 or datas[0] == datas[-1]:
        return None
    if all(a <= b for a, b in zip(datas, datas[1:])):
        return campo, "crescente"
    if all(a >= b for a, b in zip(datas, datas[1:])):
        return campo, "decrescente"
    return campo, "fora de ordem"


def _ordem_txt(items: list) -> str:
    ordem = list_order(items)
    # Fora de ordem não ganha dica: lista que não é série no tempo (o `efforts` do
    # tracker, com `assessedAt`) apareceria com uma ordem que ninguém precisa.
    if ordem is None or ordem[1] == "fora de ordem":
        return ""
    campo, sentido = ordem
    datas = [x[campo] for x in items if isinstance(x, dict) and isinstance(x.get(campo), str)]
    faixa = f"{campo} {datas[0][:19]} → {datas[-1][:19]}"
    dica = (
        "crescente: o mais novo é o ÚLTIMO, [-1]" if sentido == "crescente"
        else "decrescente: o mais novo é o primeiro, [0]"
    )
    return f" · {faixa} ({dica})"


def _summary(value: Any) -> str:
    """Uma linha: o que é este valor, sem abrir mais de um nível."""
    if isinstance(value, dict):
        return f"{{{len(value)} chaves: {_keys(value)}}}"
    if isinstance(value, list):
        if not value:
            return "[] (vazia)"
        primeiro = value[0]
        if isinstance(primeiro, dict):
            return f"[{len(value)} × {{{_item_keys(value)}}}]{_ordem_txt(value)}"
        if isinstance(primeiro, list):
            return f"[{len(value)} × lista]"
        return f"[{len(value)} × {type(primeiro).__name__}, ex.: {_scalar(primeiro)}]"
    return _scalar(value)


def json_shape(data: Any) -> str:
    """A forma de um JSON: o topo inteiro, cada filho resumido numa linha."""
    if isinstance(data, dict):
        linhas = ["{"]
        for chave, valor in data.items():
            linhas.append(f"  {chave}: {_summary(valor)}")
        linhas.append("}")
        return "\n".join(linhas)
    if isinstance(data, list):
        cabeca = _summary(data)
        if data and isinstance(data[0], dict):
            filhos = "\n".join(f"  {k}: {_summary(v)}" for k, v in list(data[0].items())[:30])
            return f"{cabeca}\n1º item:\n{{\n{filhos}\n}}"
        return cabeca
    return _scalar(data)


def jq_examples(data: Any, ref: str) -> list[str]:
    """Chamadas prontas de ``output_query`` com caminhos que EXISTEM nesta saída.

    Prioriza as listas de objetos (é onde estão os dados) e mostra os três padrões que
    resolvem quase tudo: um item, uma coluna, e uma busca (``select``).
    """
    filtros: list[str] = []
    if isinstance(data, dict):
        listas = [
            (k, v) for k, v in data.items()
            if _plain_key(k) and isinstance(v, list) and v and isinstance(v[0], dict)
        ]
        if listas:
            k1, v1 = listas[0]
            k2, v2 = listas[-1]
            filtros.append(f".{k1}[-1]" if _crescente(v1) else f".{k1}[0]")
            # O item mais novo da primeira lista datada em ordem crescente: é o `[-1]`,
            # e o exemplo com `[0]` levou o modelo ao item mais velho (sessão 764c3932).
            datada = next((k for k, v in listas if k != k1 and _crescente(v)), None)
            if datada:
                filtros.append(f".{datada}[-1]")
            campo = _first_scalar_field(v2[0])
            if campo:
                filtros.append(f"[.{k2}[] | .{campo}]")
                filtros.append(f'[.{k2}[] | select(.{campo} | tostring | test("termo"; "i"))]')
        else:
            filtros += [f".{k}" for k in data if _plain_key(k)][:2]
        filtros.append("keys")
    elif isinstance(data, list) and data:
        filtros.append(".[-1]" if _crescente(data) else ".[0]")
        campo = _first_scalar_field(data[0]) if isinstance(data[0], dict) else None
        if campo:
            filtros.append(f"[.[] | .{campo}]")
            filtros.append(f'[.[] | select(.{campo} | tostring | test("termo"; "i"))]')
        filtros.append("length")
    return [f"output_query(output={ref!r}, jq={f!r})" for f in filtros]


def _crescente(items: list) -> bool:
    ordem = list_order(items)
    return ordem is not None and ordem[1] == "crescente"


def _first_scalar_field(obj: dict) -> str | None:
    return next((k for k, v in obj.items() if _plain_key(k) and not isinstance(v, (dict, list))), None)


def _plain_key(key: Any) -> bool:
    return isinstance(key, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) is not None


# ── Texto, tabela, NDJSON ────────────────────────────────────────────────────


def _fit_lines(lines: list[str], budget: int) -> list[str]:
    out, usado = [], 0
    for ln in lines:
        custo = len(ln.encode("utf-8")) + 1
        if usado + custo > budget:
            break
        out.append(ln)
        usado += custo
    return out


def text_preview(text: str, max_bytes: int) -> str:
    """Começo + fim, com quantas linhas ficaram de fora no meio."""
    linhas = text.splitlines()
    cabe_tudo = _fit_lines(linhas, max_bytes)
    if len(cabe_tudo) == len(linhas):
        return text
    fim_orc = int(max_bytes * _TEXT_TAIL_SHARE)
    inicio = _fit_lines(linhas, max_bytes - fim_orc)
    fim = list(reversed(_fit_lines(list(reversed(linhas[len(inicio):])), fim_orc)))
    omitidas = len(linhas) - len(inicio) - len(fim)
    return "\n".join([*inicio, f"… {omitidas} linhas omitidas …", *fim])


def table_preview(text: str, max_bytes: int) -> str:
    linhas = text.splitlines()
    corpo = _fit_lines(linhas[:6], max_bytes)
    return "\n".join([*corpo, f"… {max(0, len(linhas) - len(corpo))} linhas a mais (total {len(linhas)})"])


def ndjson_preview(text: str, max_bytes: int) -> str:
    linhas = [ln for ln in text.splitlines() if ln.strip()]
    chaves = _keys(json.loads(linhas[0])) if linhas else ""
    corpo = _fit_lines(linhas[:3], max_bytes)
    return "\n".join([f"{len(linhas)} objetos JSON, um por linha; chaves do 1º: {chaves}", *corpo])


# ── Entrada única ─────────────────────────────────────────────────────────────


def build_preview(
    text: str, *, ref: str, max_bytes: int = 8000, detected: tuple[str, Any] | None = None,
) -> Preview:
    """A prévia de ``text`` (a saída inteira) para o modelo, até ``max_bytes``.

    ``detected``: o ``detect_kind`` já feito (o JSON de 20 MB não é parseado duas vezes).
    """
    kind, extra = detected or detect_kind(text)
    total_linhas = text.count("\n") + (0 if text.endswith("\n") or not text else 1)
    if kind == "binary":
        return Preview(kind, f"saída binária ({len(text.encode('utf-8', 'ignore'))} bytes)", total_linhas)
    if kind == "json":
        corpo = json_shape(extra)
        exemplos = jq_examples(extra, ref)
        if len(corpo.encode("utf-8")) > max_bytes:
            corpo = text_preview(corpo, max_bytes)
        return Preview(kind, corpo, total_linhas, exemplos)
    exemplos = [
        f'output_query(output="{ref}", grep="palavra")',
        f'output_query(output="{ref}", lines="1-200")',
    ]
    if kind == "ndjson":
        return Preview(kind, ndjson_preview(text, max_bytes), total_linhas, exemplos)
    if kind in ("csv", "tsv"):
        return Preview(kind, table_preview(text, max_bytes), total_linhas, exemplos)
    return Preview("text", text_preview(text, max_bytes), total_linhas, exemplos)
