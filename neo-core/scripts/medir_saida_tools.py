"""Peso das saídas de tool no payload do cérebro (indice-de-contexto-plan.md §3.7).

Lê os diários /app/logs/session-*.md dos últimos DIAS e mede, por chamada ao modelo,
quanto é saída de tool, por tool e quanto se repete entre turnos. Só leitura.
Rodar: ssh <vps> "docker exec -i -e DIAS=14 neo-core python3 -" < scripts/medir_saida_tools.py
"""
import glob, os, re, time, json, statistics as st, collections as C
DIAS=int(os.environ.get('DIAS','14'))
lim=time.time()-DIAS*86400
fs=[f for f in glob.glob('/app/logs/session-*.md') if os.path.getmtime(f)>=lim]
RE_SHORT=re.compile(r'^- Mensagem \[(\d+)\] — (\w+) \((\d+) chars\) = #(\w+)')
RE_FULL=re.compile(r'^<summary>Mensagem \[(\d+)\] — (\w+) \((\d+) chars\) #(\w+)</summary>')
RE_REQ=re.compile(r'^### 6\. LLM Request — (\w+) \(rodada (\d+)\)')
RE_TOOL=re.compile(r'^→ `([\w.]+)` (.*)$')
hash_tools={}   # hash -> list of (tool, size)
def tools_in(content):
    out=[]
    blocos=re.split(r'(?:^|\n\n)(?=Tool: )',content)
    for b in blocos:
        m=re.match(r'Tool: ([\w.]+)\n',b)
        if m: out.append((m.group(1),len(b)))
    return out
reqs=[]  # dicts
por_tool=C.defaultdict(list)
repet=C.Counter(); chamadas=C.Counter(); repet_ex=C.defaultdict(list)
turnos=0
for f in fs:
    try: L=open(f,encoding='utf-8',errors='replace').read().split('\n')
    except Exception: continue
    sid=os.path.basename(f)[8:16]
    cur=None; inter=0; vistos={}  # (tool,args)->inter
    i=0
    while i<len(L):
        ln=L[i]
        if ln.startswith('## Interação'):
            inter+=1; turnos+=1
        m=RE_REQ.match(ln)
        if m:
            cur={'f':sid,'inter':inter,'rod':int(m.group(2)),'kind':m.group(1),'msgs':[]}; reqs.append(cur)
        m=RE_SHORT.match(ln)
        if m and cur is not None:
            cur['msgs'].append((m.group(2),int(m.group(3)),m.group(4)))
        m=RE_FULL.match(ln)
        if m and cur is not None:
            role,n,h=m.group(2),int(m.group(3)),m.group(4)
            # conteúdo entre ``` e ```
            j=i+1
            while j<len(L) and not L[j].startswith('```'): j+=1
            k=j+1; buf=[]
            while k<len(L) and L[k]!='```': buf.append(L[k]); k+=1
            content='\n'.join(buf)
            if role=='user' and content.startswith('Tool: '):
                ts=tools_in(content)
                if ts:
                    hash_tools[h]=ts
                    for t,sz in ts: por_tool[t].append(sz)
            cur['msgs'].append((role,n,h)); i=k
        m=RE_TOOL.match(ln)
        if m and L[i-2].startswith('### Cognitive Tool') and 'Result' not in L[i-2]:
            key=(m.group(1),m.group(2)[:300]); chamadas[m.group(1)]+=1
            if key in vistos and vistos[key]!=inter:
                repet[m.group(1)]+=1
                if len(repet_ex[m.group(1)])<3: repet_ex[m.group(1)].append(sid)
            vistos.setdefault(key,inter)
        i+=1
def q(xs,p):
    xs=sorted(xs); return xs[min(len(xs)-1,int(p*len(xs)))] if xs else 0
res={'sessoes':len(fs),'turnos':turnos,'requests':len(reqs)}
tot=[];toolc=[];sysc=[];share=[]; ult={}
for r in reqs:
    t=sum(n for _,n,_ in r['msgs']); tc=sum(n for role,n,h in r['msgs'] if role=='user' and h in hash_tools)
    s=sum(n for role,n,_ in r['msgs'] if role=='system')
    tot.append(t); toolc.append(tc); sysc.append(s)
    if t: share.append(tc/t)
    ult[(r['f'],r['inter'])]=r
res['req_total_chars']={'p50':q(tot,.5),'p90':q(tot,.9),'max':max(tot)}
res['req_system_chars']={'p50':q(sysc,.5),'p90':q(sysc,.9)}
res['req_tool_chars']={'p50':q(toolc,.5),'p90':q(toolc,.9),'p99':q(toolc,.99),'max':max(toolc)}
res['req_tool_share']={'p50':round(q(share,.5),3),'p90':round(q(share,.9),3),'max':round(max(share),3)}
# última rodada de cada turno: acumulado
rods=[r['rod'] for r in ult.values()]
acc=[sum(n for role,n,h in r['msgs'] if role=='user' and h in hash_tools) for r in ult.values()]
res['turno_rodadas']={'p50':q(rods,.5),'p90':q(rods,.9),'max':max(rods),'com_tool':sum(1 for a in acc if a)}
res['turno_tool_chars_ultima_rodada']={'p50':q([a for a in acc if a],.5),'p90':q([a for a in acc if a],.9),'max':max(acc),'>20k':sum(1 for a in acc if a>20000),'>50k':sum(1 for a in acc if a>50000)}
pt=[]
for t,v in por_tool.items():
    pt.append((sum(v),t,len(v),q(v,.5),q(v,.9),max(v)))
pt.sort(reverse=True)
res['por_tool_top']=[{'tool':t,'n':n,'soma':s,'p50':a,'p90':b,'max':m} for s,t,n,a,b,m in pt[:18]]
res['repeticao_entre_turnos']=[{'tool':t,'repetidas':n,'chamadas':chamadas[t],'ex':repet_ex[t]} for t,n in repet.most_common(12)]
print(json.dumps(res,ensure_ascii=False,indent=1))
