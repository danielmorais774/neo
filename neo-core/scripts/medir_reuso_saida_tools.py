"""O que uma tool trouxe volta a ser preciso depois? (indice-de-contexto-plan.md, F9c)

Para cada dado (número, link, id ou nome) que aparece na resposta ou no pedido de um turno e que
uma tool já tinha trazido num turno ANTERIOR, conta:
  - de onde veio: mesma conversa até 24 h (a saída da F3b ainda existe), mesma conversa depois de
    24 h, ou outra conversa (só um índice alcança);
  - se a resposta do turno de origem já tinha usado o dado (então o índice das mensagens já o tem);
  - por onde voltou: o pedido dele, a tool de novo, o contexto do prompt (histórico, memória,
    busca) ou nenhum (o dado está na resposta sem estar no prompt).
Também conta chamadas repetidas (mesma tool e argumentos em turno anterior) e duas sondas de
frase, só para achar casos e ler: pedido que aponta para algo que uma tool trouxe e resposta que
diz não ter mais o conteúdo.

Só leitura. Devolve agregados e uma amostra curta.
Rodar: ssh contabo-neo "docker exec -i -w /app neo-core python3 -B -" < scripts/medir_reuso_saida_tools.py
Variáveis: DIAS (14), AMOSTRA (40), DF_MAX (8: dado em saídas de mais conversas que isso é genérico),
LISTA=1 (em vez dos agregados, um turno por linha dos casos de outra conversa ou depois de 24 h,
para ler e classificar à mão: teste repetido, página que muda, coincidência, memória ou caso real).
"""
import collections as C
import datetime as D
import glob
import json
import os
import re
import time

DIAS = int(os.environ.get("DIAS", "14"))
AMOSTRA = int(os.environ.get("AMOSTRA", "40"))
DF_MAX = int(os.environ.get("DF_MAX", "8"))
LIM = time.time() - DIAS * 86400
DESDE = D.datetime.utcfromtimestamp(LIM)

RE_FULL = re.compile(r"^<summary>Mensagem \[(\d+)\] — (\w+) \((\d+) chars\) #(\w+)</summary>")
RE_SHORT = re.compile(r"^- Mensagem \[(\d+)\] — (\w+) \((\d+) chars\) = #(\w+)")
RE_TS = re.compile(r"^\*\*⏱ Request recebida:\*\* `(\d\d:\d\d:\d\d)[^`]*`\s*\((\d{4}-\d\d-\d\d)\)")
RE_CALL = re.compile(r"^→ `([\w.]+)` ?(.*)$")
RE_SOURCE = re.compile(r'"source":\s*"([^"]+)"')

FATO = re.compile(
    r"https?://[^\s'\"\)\]>,`|]+"
    r"|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r"|\b\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?\b|\b\d+[.,]\d+\b|\b\d{3,}\b"
    r"|\b[A-ZÁÉÍÓÚÂÊÔÃÕ][\wáéíóúâêôãõç]{3,}(?:\s+[A-ZÁÉÍÓÚÂÊÔÃÕ][\wáéíóúâêôãõç]{2,})+"
)
_NUM = re.compile(r"^[\d.,]+$")

# Acompanhamento de página que muda (Portwatch), separado na lista porque buscar de novo é o certo.
TEMA = re.compile(r"portwatch|leonida|recomp|gta ?(vi|6)|tracker", re.I)

# Tools cuja saída já é memória ou controle: o dado voltar depois não pede o índice da F9c.
MEMORIA = re.compile(r"^(search_pks|conversation_recall|wm_\w+|zion_\w+|pks_\w+|memory_\w+)$")

U_PROBE = re.compile(
    r"\b(aquel[ea]s?|ess[ea]s?|naquel[ea]|nesse|nessa|daquel[ea]|dess[ea])\s+"
    r"(p[áa]gina|link|site|e-?mail|resultado|pesquisa|busca|tabela|lista|not[íi]cia|v[íi]deo|"
    r"pre[çc]o|valor|produto|an[úu]ncio|sa[íi]da|relat[óo]rio)s?\b"
    r"|\bque voc[êe] (viu|abriu|leu|achou|encontrou|pesquisou|buscou|trouxe|mandou|listou|mostrou)\b",
    re.I,
)
A_PROBE = re.compile(
    r"n[ãa]o (tenho|guardei|encontro|vejo|achei) (mais )?(o |a |esse |essa |aquel[ea] )?"
    r"(link|p[áa]gina|conte[úu]do|resultado|e-?mail|lista|dado|sa[íi]da)"
    r"|(preciso|vou|tenho que) (abrir|buscar|consultar|pesquisar|ler) (de novo|novamente)",
    re.I,
)


def canon(x: str) -> str | None:
    x = x.rstrip(".,;:")
    if x.startswith("http"):
        return x.rstrip("/").lower()
    if _NUM.match(x):
        if re.fullmatch(r"(19|20)\d\d", x):
            return None  # ano
        partes = re.split(r"[.,]", x)
        if len(partes) > 1 and len(partes[-1]) != 3:
            n = "".join(partes[:-1]) + "." + partes[-1]
            n = n.rstrip("0").rstrip(".")
        else:
            n = "".join(partes)
        n = n.lstrip("0") or "0"
        if "." not in n and len(n) < 3:
            return None
        return "#" + n
    return x


def fatos(t: str) -> frozenset:
    out = set()
    for m in FATO.findall(t or ""):
        c = canon(m)
        if c:
            out.add(c)
    return frozenset(out)


_CACHE: dict[str, frozenset] = {}


def fatos_h(h: str, txt: str) -> frozenset:
    f = _CACHE.get(h)
    if f is None:
        f = _CACHE[h] = fatos(txt)
    return f


def bloco(L, i):
    j = i + 1
    while j < len(L) and not L[j].startswith("```"):
        j += 1
    k = j + 1
    buf = []
    while k < len(L) and L[k] != "```":
        buf.append(L[k])
        k += 1
    return "\n".join(buf), k


def ler(f):
    sess = os.path.basename(f)[8:-3]
    try:
        L = open(f, encoding="utf-8", errors="replace").read().split("\n")
    except Exception:
        return []
    turnos, cur, conteudo, onde = [], None, {}, {}
    i = 0
    while i < len(L):
        ln = L[i]
        if ln.startswith("## Interação"):
            cur = dict(sess=sess, n=len(turnos), ts=None, src="", inp="", tools=[], pf=set(),
                       replay=set(), calls=[], ans="")
            turnos.append(cur)
        elif cur is not None:
            m = RE_TS.match(ln)
            if m and cur["ts"] is None:
                cur["ts"] = D.datetime.fromisoformat(f"{m.group(2)}T{m.group(1)}")
            elif not cur["src"] and '"source":' in ln:
                ms = RE_SOURCE.search(ln)
                cur["src"] = ms.group(1) if ms else ""
            elif ln.startswith("### 1. Input Recebido"):
                cur["inp"], i = bloco(L, i)
            elif ln.startswith("### 8. Resposta Final"):
                cur["ans"], i = bloco(L, i)
            else:
                m = RE_FULL.match(ln)
                if m:
                    role, h = m.group(2), m.group(4)
                    txt, i = bloco(L, i)
                    conteudo[h] = (role, txt)
                    onde.setdefault(h, cur["n"])
                    cur["pf"] |= fatos_h(h, txt)
                    if role == "user" and txt.startswith("Tool: "):
                        for b in re.split(r"\n\n(?=Tool: )", txt):
                            mm = re.match(r"Tool: ([\w.]+)\n", b)
                            if mm:
                                cur["tools"].append((mm.group(1), b[:60000]))
                else:
                    m = RE_SHORT.match(ln)
                    if m and m.group(4) in conteudo:
                        h = m.group(4)
                        role, txt = conteudo[h]
                        cur["pf"] |= fatos_h(h, txt)
                        if role == "user" and txt.startswith("Tool: ") and onde.get(h, cur["n"]) < cur["n"]:
                            cur["replay"].add(h)
                    else:
                        mc = RE_CALL.match(ln)
                        if mc:
                            cur["calls"].append((mc.group(1), mc.group(2)[:300]))
        i += 1
    return [t for t in turnos if t["ts"] and t["ts"] >= DESDE]


def trecho(txt, alvo, raio=70):
    """Janela curta em volta da primeira ocorrência crua do dado."""
    a = alvo.lstrip("#")
    p = txt.lower().find(a.lower())
    if p < 0 and alvo.startswith("#"):
        p = txt.find(a.split(".")[0])
    if p < 0:
        return txt[: 2 * raio].replace("\n", " ")
    return txt[max(0, p - raio): p + len(a) + raio].replace("\n", " ")


arquivos = [f for f in glob.glob("/app/logs/session-*.md") if os.path.getmtime(f) >= LIM]
turnos = []
for f in arquivos:
    turnos.extend(ler(f))
turnos.sort(key=lambda t: t["ts"])

# df: em quantas conversas o dado aparece em saída de tool
df = C.defaultdict(set)
for t in turnos:
    for _, txt in t["tools"]:
        for x in fatos(txt):
            df[x].add(t["sess"])

visto = {}  # dado -> lista de (sess, n, ts, tool, usado) das saídas anteriores (últimas 3)
chamadas = {}  # (tool, args) -> (sess, n, ts)
agg = C.Counter()
por_tool = C.defaultdict(C.Counter)
turnos_cat = C.defaultdict(set)
amostra_longe, amostra_perto, sondas_u, sondas_a = [], [], [], []
rep = C.defaultdict(C.Counter)
por_turno = {}
base = C.Counter()

for t in turnos:
    base["turnos"] += 1
    base["turnos_com_tool"] += bool(t["tools"])
    base["saidas_de_tool"] += len(t["tools"])
    base["turnos_agenda"] += t["src"] == "schedule"
    fa, fu = fatos(t["ans"]), fatos(t["inp"])
    tf = set()
    for _, txt in t["tools"]:
        tf |= fatos(txt)
    chave_turno = (t["sess"], t["n"])

    # 1) demanda: dado do pedido ou da resposta que uma tool trouxe ANTES
    for x in fa | fu:
        if len(df.get(x, ())) > DF_MAX:
            continue
        ant = [s for s in visto.get(x, ()) if (s[0], s[1]) != chave_turno]
        if not ant:
            continue
        s = ant[-1]
        sess0, n0, ts0, tool0, usado0 = s
        gap_h = (t["ts"] - ts0).total_seconds() / 3600
        if sess0 != t["sess"]:
            origem = "outra_conversa"
        elif gap_h <= 24:
            origem = "mesma_ate_24h"
        else:
            origem = "mesma_depois_24h"
        if x in fu:
            via = "pedido_dele"
        elif x in tf:
            via = "tool_de_novo"
        elif x in t["pf"]:
            via = "contexto_do_prompt"
        else:
            via = "fora_do_prompt"
        grupo = "memoria" if MEMORIA.match(tool0) else "tool"
        cat = (origem, "usado" if usado0 else "nao_usado", via, grupo)
        agg[cat] += 1
        turnos_cat[cat].add(chave_turno)
        por_tool[tool0][(origem, "usado" if usado0 else "nao_usado", via)] += 1
        if grupo == "tool" and origem != "mesma_ate_24h":
            ct = por_turno.setdefault(chave_turno, dict(
                ts=f"{t['ts']:%m-%d %H:%M}", agenda=t["src"] == "schedule", sess=t["sess"][:8], turno=t["n"] + 1,
                tema="portwatch" if TEMA.search(t["inp"] + " " + t["ans"][:400]) else "",
                vias=set(), usado=set(), tools=set(), dados=[], gap_h=[],
                pedido=t["inp"][:110].replace("\n", " ")))
            ct["vias"].add(via); ct["usado"].add("usado" if usado0 else "nao_usado"); ct["tools"].add(tool0)
            ct["gap_h"].append(round(gap_h)); ct["dados"].append(x[:40])
        if grupo == "tool":
            caso = dict(cat="/".join(cat[:3]), tool=tool0, dado=x[:70], gap_h=round(gap_h, 1),
                        agenda=t["src"] == "schedule", sess=t["sess"][:8], turno=t["n"] + 1,
                        sess_origem=sess0[:8], turno_origem=n0 + 1,
                        pedido=t["inp"][:140].replace("\n", " "),
                        na_resposta=trecho(t["ans"], x) if x in fa else "")
            (amostra_longe if origem != "mesma_ate_24h" else amostra_perto).append(caso)

    # 2) chamadas repetidas em turno anterior
    for nome, args in t["calls"]:
        k = (nome, args)
        if k in chamadas and chamadas[k][:2] != chave_turno:
            s0, n0, ts0 = chamadas[k]
            gap_h = (t["ts"] - ts0).total_seconds() / 3600
            o = "outra_conversa" if s0 != t["sess"] else ("mesma_ate_24h" if gap_h <= 24 else "mesma_depois_24h")
            rep[nome][o + ("_agenda" if t["src"] == "schedule" else "")] += 1
        chamadas[k] = (t["sess"], t["n"], t["ts"])

    # 3) sondas de frase (só para achar casos e ler)
    if t["src"] != "schedule" and t["n"] > 0 and U_PROBE.search(t["inp"] or ""):
        m = U_PROBE.search(t["inp"])
        sondas_u.append(dict(sess=t["sess"][:8], turno=t["n"] + 1,
                             pedido=t["inp"][max(0, m.start() - 90): m.end() + 90].replace("\n", " "),
                             tools=[c[0] for c in t["calls"]][:8],
                             resposta=t["ans"][:160].replace("\n", " ")))
    if t["src"] != "schedule" and A_PROBE.search(t["ans"] or ""):
        m = A_PROBE.search(t["ans"])
        sondas_a.append(dict(sess=t["sess"][:8], turno=t["n"] + 1,
                             pedido=t["inp"][:120].replace("\n", " "),
                             resposta=t["ans"][max(0, m.start() - 90): m.end() + 90].replace("\n", " ")))

    # 4) registra as saídas deste turno
    for nome, txt in t["tools"]:
        for x in fatos(txt):
            lst = visto.setdefault(x, [])
            lst.append((t["sess"], t["n"], t["ts"], nome, x in fa))
            if len(lst) > 3:
                del lst[0]

resumo = C.defaultdict(lambda: [0, 0])
for cat, n in agg.items():
    resumo["/".join(cat)][0] += n
    resumo["/".join(cat)][1] = len(turnos_cat[cat])

out = {
    "janela": f"{DESDE:%Y-%m-%d} a hoje", "arquivos": len(arquivos), **base,
    "df_max": DF_MAX,
    "reuso (origem/usado na origem/via/grupo): [dados, turnos]": dict(sorted(resumo.items(), key=lambda z: -z[1][1])),
    "turnos com reuso por origem (só grupo tool)": {
        o: len({k for cat, ks in turnos_cat.items() if cat[0] == o and cat[3] == "tool" for k in ks})
        for o in ("mesma_ate_24h", "mesma_depois_24h", "outra_conversa")},
    "turnos com reuso de dado NAO usado na origem, fora das 24h, via tool/contexto/fora (grupo tool)": {
        v: len({k for cat, ks in turnos_cat.items()
                if cat[0] != "mesma_ate_24h" and cat[1] == "nao_usado" and cat[2] == v and cat[3] == "tool" for k in ks})
        for v in ("pedido_dele", "tool_de_novo", "contexto_do_prompt", "fora_do_prompt")},
    "por tool de origem (dados)": {k: {"/".join(c): n for c, n in v.most_common(6)} for k, v in
                                   sorted(por_tool.items(), key=lambda z: -sum(z[1].values()))[:18]},
    "chamadas repetidas em turno anterior": {k: dict(v) for k, v in
                                             sorted(rep.items(), key=lambda z: -sum(z[1].values()))[:15]},
    "sonda pedido aponta para o que a tool trouxe": len(sondas_u),
    "sonda resposta diz nao ter o conteudo": len(sondas_a),
    "amostra fora das 24h ou outra conversa": amostra_longe[:AMOSTRA],
    "amostra mesma conversa ate 24h": amostra_perto[: AMOSTRA // 2],
    "amostra sonda pedido": sondas_u[:AMOSTRA],
    "amostra sonda resposta": sondas_a[: AMOSTRA // 2],
}
if os.environ.get("LISTA"):
    out = {"turnos_fora_24h": [dict(v, vias=sorted(v["vias"]), usado=sorted(v["usado"]), tools=sorted(v["tools"]),
                                    dados=v["dados"][:4], gap_h=min(v["gap_h"])) for v in por_turno.values()]}
print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
