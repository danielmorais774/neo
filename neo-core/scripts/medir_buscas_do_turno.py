"""Mede, nos diários de sessão, quanto custam as buscas na web de cada turno.

Plano: docs/busca-rapida-paralela-e-suficiencia-plan.md (F0).

Roda DENTRO do contêiner, onde os diários moram, e devolve só NÚMEROS: nenhum
texto de conversa sai daqui (regra: sem cópia de conversa na VPS nem no Mac).

    docker exec -w /app neo-core python scripts/medir_buscas_do_turno.py
    docker exec -w /app -e DIAS=7 neo-core python scripts/medir_buscas_do_turno.py
    docker exec -w /app -e DESDE=2026-12-10T20:00 neo-core python scripts/medir_buscas_do_turno.py
    docker exec -w /app -e SESSOES=id1,id2 -e POR_TURNO=1 neo-core python scripts/medir_buscas_do_turno.py

Variáveis:
    DIAS       janela pelo horário de modificação do diário (padrão 30)
    DESDE      só turnos recebidos a partir deste instante UTC (ISO, sem fuso)
    SESSOES    só estas sessões (ids completos ou prefixos, separados por vírgula)
    POR_TURNO  1 = lista também uma linha de números por turno
    TODOS      1 = conta também turno sem web (padrão quando SESSOES vem: a régua mede tudo)
    LOGS       pasta dos diários (padrão /app/logs)

Busca rápida F4: ``suficiencia`` soma as chamadas do juiz (vereditos ``disse>conferido``,
p95 do tempo) e as rodadas que a parada pouparia: as que vieram depois da rodada em que o
juiz conferiu "sim", menos a da resposta.

Busca rápida F6: ``busca`` soma, do evento "Backend da busca", quem respondeu cada
``web_search`` (``backends``), as consultas, as que vieram do cache e as que caíram
de backend por falta de cota. **Régua só compara com régua do mesmo backend**: sem a
cota do Google CSE tudo cai no ddgs, mais lento e com outras fontes, e a 2ª volta
seguida repete a 1ª do cache (``cache_ttl``). Foi o que estragou a régua da F6 em 10/12.

Turno com "Erro LLM" ou sem resposta final fica fora das contas (mede o provedor, não a busca) e só
aparece em ``fora_por_erro_llm``.

Cada turno conta como **pergunta pontual** quando o classificador marcou
``speech_act=question``, ``pede_arquivo=false``, ``conjunto="nao"`` e o turno não
abriu tarefa em segundo plano; o resto é **tarefa**. É essa separação que diz se
um turno longo é desperdício (pergunta que buscou demais) ou trabalho de verdade.
⚠️ Separação FRACA, medida na régua de 10/12: o classificador marcou os 8
controles ("compara X, Y e Z", "resultados da rodada") como pergunta com
``conjunto="nao"``. No corpus, use os números de "todos"; na régua, o rótulo
P/C da própria régua é que vale.
"""

from __future__ import annotations

import glob
import json
import os
import re
import statistics
import sys
import time
from datetime import datetime

LOGS = os.environ.get("LOGS", "/app/logs")

#: Tools de leitura de um domínio que, quando seguidas de `web_search` no mesmo
#: turno, indicam que a tool não cobriu a pergunta (a classe 1 do plano).
LEITURAS_DE_DOMINIO = (
    "get_weather", "search_pks", "conversation_recall", "get_user_location",
    "list_connected_devices", "ha_get_state", "email_buscar", "fin_",
)

_RE_RECEBIDA = re.compile(r"\*\*⏱ Request recebida:\*\* `([\d:.]+) UTC`\s+\((\d{4}-\d{2}-\d{2})\)")
_RE_TOTAL = re.compile(r"\*\*Total \(neo-core\)\*\* \| \*\*`(\d+)ms`")
_RE_RODADA = re.compile(r"LLM Request — COGNITIVE \(rodada \d+\)")
_RE_CHAMADA = re.compile(r"### Cognitive Tool\n\n→ `([a-zA-Z0-9_]+)`")
_RE_RELOGIO = re.compile(r"- ⏱ \*\*(rodada \d+(?: \(retentativa\))?|tool [a-zA-Z0-9_]+)\*\* · `[\d:.]+` → `[\d:.]+` · `(\d+) ms`")
#: Lote de leituras que rodaram juntas (busca rápida F2): o tempo de parede do lote.
_RE_LOTE = re.compile(r"- ⏱ \*\*lote de (\d+) leituras\*\* · `[\d:.]+` → `[\d:.]+` · `(\d+) ms`")
#: Páginas que o próprio web_search leu (busca rápida F3).
_RE_LIDAS_NA_BUSCA = re.compile(r"Páginas lidas na busca[\s\S]{0,200}?(\d+) lida\(s\), (\d+) não lida\(s\)")
_RE_REPETIDA = re.compile(r"### (Busca sem resultado novo|Cognitive Tool repetida)")
_RE_BARRADA = re.compile(r"`web_fetch` → ERRO: web_fetch não roda")
#: Busca rápida F5: busca com os sites já vistos, leitura sem nada (erro ou vazia) e
#: o teto de rodadas com web na pergunta.
_RE_SEM_FONTE_NOVA = re.compile(r"^### Busca sem fonte nova$", re.M)
_RE_LEITURA_SEM_GANHO = re.compile(r"^### Leitura sem ganho$", re.M)
_RE_TETO_WEB = re.compile(r"^### Teto de web da pergunta$", re.M)
_RE_ERRO_LLM = re.compile(r"^### Erro LLM$", re.M)
#: Busca rápida F4: cada chamada do juiz de suficiência (a 1ª linha é ``chave=valor``).
_RE_JUIZ = re.compile(
    r"^### Juiz de suficiência\n\nrodada=(\d+) modo=(\w+)(?: quando=\S+)? responde=(\S+) conferido=(\w+) "
    r"ms=(\d+) fontes=(\d+) chars=(\d+) modelo=(\S+)(?: motivo=([^\n]+))?",
    re.M,
)
#: Busca rápida F6: quem respondeu cada ``web_search`` (o resultado no diário corta antes).
_RE_BACKEND = re.compile(
    r"^### Backend da busca\n\nbackend=(\S+) consultas=(\d+) cache=(\S+)(?: fallback=([^\n]*))?", re.M
)
_RE_JOB = re.compile(r"\"job_id\"|job_id['\"]?:\s*['\"][0-9a-f-]{8}")


def _campo(bloco: str, nome: str) -> str | None:
    m = re.search(rf'"{nome}":\s*("?)([^",\n]*)\1', bloco)
    return m.group(2) if m else None


def _classificacao(turno: str) -> dict[str, str | None]:
    i = turno.find("### 4. Classificação de Intent")
    if i < 0:
        return {}
    j = turno.find("```json", i)
    k = turno.find("```", j + 7) if j >= 0 else -1
    bloco = turno[j:k] if j >= 0 and k > j else ""
    return {c: _campo(bloco, c) for c in ("intent", "speech_act", "pede_arquivo", "conjunto", "tipo_tarefa")}


def _turnos(caminho: str):
    try:
        texto = open(caminho, encoding="utf-8", errors="ignore").read()
    except OSError:
        return
    sessao = os.path.basename(caminho)[len("session-"):-len(".md")]
    for n, turno in enumerate(texto.split("\n## Interação ")[1:], start=1):
        yield sessao, n, turno


def _medir(sessao: str, n: int, turno: str, todos: bool = False) -> dict | None:
    """Os números de um turno; ``None`` para turno sem web (a não ser com ``todos``)."""
    chamadas = _RE_CHAMADA.findall(turno)
    buscas = chamadas.count("web_search")
    leituras = chamadas.count("web_fetch")
    if not buscas and not leituras and not todos:
        return None
    m = _RE_RECEBIDA.search(turno)
    recebida = f"{m.group(2)}T{m.group(1)}" if m else None
    tot = _RE_TOTAL.search(turno)
    cls = _classificacao(turno)
    abriu_job = bool(_RE_JOB.search(turno))
    pontual = (
        cls.get("speech_act") == "question"
        and cls.get("pede_arquivo") in ("false", None)
        and cls.get("conjunto") in ("nao", None)
        and not abriu_job
    )
    relogios = _RE_RELOGIO.findall(turno)
    ms_rodadas = [int(ms) for r, ms in relogios if r.startswith("rodada")]
    ms_tools: dict[str, list[int]] = {}
    for r, ms in relogios:
        if r.startswith("tool "):
            ms_tools.setdefault(r[5:], []).append(int(ms))
    # Busca rápida F4: onde o juiz conferiu "sim" pela 1ª vez, o turno pararia (sombra)
    # ou parou (ligado); dali em diante só a rodada da resposta seria preciso.
    juiz = _RE_JUIZ.findall(turno)
    backends = _RE_BACKEND.findall(turno)
    rodadas = len(_RE_RODADA.findall(turno))
    pararia = min((int(j[0]) for j in juiz if j[3] == "sim"), default=None)
    # Classe 1: leitura de domínio e, DEPOIS dela, busca na web no mesmo turno.
    dominio_antes_da_web = None
    for i, nome in enumerate(chamadas):
        if nome.startswith(LEITURAS_DE_DOMINIO) and "web_search" in chamadas[i + 1:]:
            dominio_antes_da_web = nome
            break
    return {
        "sessao": sessao[:8],
        "turno": n,
        "recebida": recebida,
        "pontual": pontual,
        "intent": cls.get("intent"),
        "rodadas": rodadas,
        "web_search": buscas,
        "web_fetch": leituras,
        "outras_tools": len(chamadas) - buscas - leituras,
        "repetidas": len(_RE_REPETIDA.findall(turno)),
        "fetch_barrado": len(_RE_BARRADA.findall(turno)),
        "sem_fonte_nova": len(_RE_SEM_FONTE_NOVA.findall(turno)),
        "leitura_sem_ganho": len(_RE_LEITURA_SEM_GANHO.findall(turno)),
        "teto_web": bool(_RE_TETO_WEB.search(turno)),
        "total_ms": int(tot.group(1)) if tot else None,
        "erro_llm": len(_RE_ERRO_LLM.findall(turno)),
        "sem_resposta": "### 8. Resposta Final" not in turno,
        "llm_ms_relogio": sum(ms_rodadas) or None,
        "tools_ms_relogio": {k: sum(v) for k, v in ms_tools.items()} or None,
        "dominio_antes_da_web": dominio_antes_da_web,
        "lotes_paralelos": [(int(n), int(ms)) for n, ms in _RE_LOTE.findall(turno)] or None,
        "lidas_na_busca": sum(int(a) for a, _ in _RE_LIDAS_NA_BUSCA.findall(turno)),
        "nao_lidas_na_busca": sum(int(b) for _, b in _RE_LIDAS_NA_BUSCA.findall(turno)),
        "backends": _contar_backends(backends) or None,
        "buscas_do_cache": sum(c == "sim" for _, _, c, _ in backends),
        "consultas_web": sum(int(n) for _, n, _, _ in backends),
        "buscas_sem_cota": sum(_sem_cota(f) for _, _, _, f in backends),
        "juiz_chamadas": len(juiz),
        "juiz_ms": [int(j[4]) for j in juiz],
        "juiz_vereditos": [f"{j[2]}>{j[3]}" + (f" ({j[8].split(':')[0]})" if j[8] else "") for j in juiz] or None,
        "pararia_na_rodada": pararia,
        "rodadas_poupadas": max(0, rodadas - pararia - 1) if pararia is not None else 0,
    }


def _contar_backends(achados: list[tuple[str, str, str, str]]) -> dict[str, int]:
    """Buscas por backend; a busca de várias consultas que respondeu por mais de um conta em cada."""
    contagem: dict[str, int] = {}
    for nome, _, _, _ in achados:
        for b in nome.split(","):
            if b:
                contagem[b] = contagem.get(b, 0) + 1
    return contagem


def _sem_cota(fallback: str) -> bool:
    """O fallback diz que um motor ficou sem cota (o Google CSE devolve "too many requests")."""
    f = (fallback or "").lower()
    return "too many requests" in f or "quota" in f or "cota" in f


def _perc(valores: list[int], p: float) -> int | None:
    if not valores:
        return None
    v = sorted(valores)
    return v[min(len(v) - 1, int(len(v) * p))]


def _resumo(todas: list[dict]) -> dict:
    # Turno em que o provedor falhou mede o provedor, não a busca: fica fora das
    # contas e aparece só na contagem (na régua de 10/12 o 403 de cota do
    # antigravity estragou 5 dos 8 controles).
    linhas = [r for r in todas if not r["erro_llm"] and not r.get("sem_resposta")]
    tot = [r["total_ms"] for r in linhas if r["total_ms"]]
    rod = [r["rodadas"] for r in linhas]
    out = {
        "turnos": len(linhas),
        "fora_por_erro_llm": len(todas) - len(linhas),
        "total_ms": {
            "mediana": int(statistics.median(tot)) if tot else None,
            "p75": _perc(tot, 0.75),
            "p90": _perc(tot, 0.90),
        },
        "rodadas": {"mediana": statistics.median(rod) if rod else None, "p90": _perc(rod, 0.90)},
        "com_3+_buscas": sum(r["web_search"] >= 3 for r in linhas),
        "com_4+_buscas": sum(r["web_search"] >= 4 for r in linhas),
        "com_6+_buscas": sum(r["web_search"] >= 6 for r in linhas),
        "com_repeticao": sum(r["repetidas"] > 0 for r in linhas),
        "com_fetch_barrado": sum(r["fetch_barrado"] > 0 for r in linhas),
    }
    com_relogio = [r for r in linhas if r["llm_ms_relogio"]]
    if com_relogio:
        tools: dict[str, int] = {}
        for r in com_relogio:
            for k, v in (r["tools_ms_relogio"] or {}).items():
                tools[k] = tools.get(k, 0) + v
        out["relogio"] = {
            "turnos": len(com_relogio),
            "llm_ms_soma": sum(r["llm_ms_relogio"] for r in com_relogio),
            "tools_ms_soma": tools,
        }
    julgados = [r for r in linhas if r.get("juiz_chamadas")]
    if julgados:
        ms = [m for r in julgados for m in r["juiz_ms"]]
        poupadas = sum(r["rodadas_poupadas"] for r in julgados)
        todas_as_rodadas = sum(r["rodadas"] for r in linhas)
        vereditos: dict[str, int] = {}
        for r in julgados:
            for v in r["juiz_vereditos"] or ():
                vereditos[v] = vereditos.get(v, 0) + 1
        out["suficiencia"] = {
            "turnos_julgados": len(julgados),
            "chamadas": len(ms),
            "turnos_que_parariam": sum(r["pararia_na_rodada"] is not None for r in julgados),
            "rodadas_poupadas": poupadas,
            # Critério da F4: ≥30% das rodadas das perguntas pontuais (todas, julgadas ou não).
            "fracao_das_rodadas": round(poupadas / todas_as_rodadas, 3) if todas_as_rodadas else None,
            "ms": {"mediana": int(statistics.median(ms)), "p95": _perc(ms, 0.95), "max": max(ms)},
            "vereditos": vereditos,
        }
    com_backend = [r for r in linhas if r.get("backends")]
    if com_backend:
        # Régua só compara com régua feita no mesmo backend: sem a cota do Google CSE o
        # SearXNG volta vazio e tudo cai no ddgs (10/12: a base rodou no CSE, a F6 não).
        backends: dict[str, int] = {}
        for r in com_backend:
            for k, v in r["backends"].items():
                backends[k] = backends.get(k, 0) + v
        out["busca"] = {
            "backends": backends,
            "consultas": sum(r["consultas_web"] for r in com_backend),
            "do_cache": sum(r["buscas_do_cache"] for r in com_backend),
            "sem_cota": sum(r["buscas_sem_cota"] for r in com_backend),
        }
    lotes = [lote for r in linhas for lote in (r.get("lotes_paralelos") or [])]
    if lotes:
        out["lotes_paralelos"] = {
            "lotes": len(lotes),
            "chamadas": sum(n for n, _ in lotes),
            "ms_soma": sum(ms for _, ms in lotes),
        }
    return out


def main() -> int:
    dias = float(os.environ.get("DIAS", "30"))
    desde = os.environ.get("DESDE") or None
    sessoes = [s.strip() for s in os.environ.get("SESSOES", "").split(",") if s.strip()]
    por_turno = os.environ.get("POR_TURNO") == "1"
    todos = os.environ.get("TODOS", "1" if sessoes else "0") == "1"
    limite = time.time() - dias * 86400

    linhas: list[dict] = []
    for caminho in glob.glob(os.path.join(LOGS, "session-*.md")):
        nome = os.path.basename(caminho)[len("session-"):]
        if sessoes and not any(nome.startswith(s) for s in sessoes):
            continue
        if not sessoes and os.path.getmtime(caminho) < limite:
            continue
        for sessao, n, turno in _turnos(caminho):
            r = _medir(sessao, n, turno, todos)
            if r is None:
                continue
            if desde and (r["recebida"] or "") < desde:
                continue
            linhas.append(r)

    dominio: dict[str, int] = {}
    for r in linhas:
        if r["dominio_antes_da_web"]:
            dominio[r["dominio_antes_da_web"]] = dominio.get(r["dominio_antes_da_web"], 0) + 1

    saida = {
        "gerado_em": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "filtro": {"dias": dias, "desde": desde, "sessoes": len(sessoes) or None},
        "todos": _resumo(linhas),
        "pergunta_pontual": _resumo([r for r in linhas if r["pontual"]]),
        "tarefa": _resumo([r for r in linhas if not r["pontual"]]),
        "dominio_seguido_de_web": dominio,
    }
    if por_turno:
        saida["por_turno"] = sorted(linhas, key=lambda r: r["recebida"] or "")
    json.dump(saida, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
