"""Reenvio e aproveitamento das saídas de tool (indice-de-contexto-plan.md §3.7).

"Aproveitado" = o mesmo número, link, id ou nome aparece na saída e na resposta final.
Paráfrase não conta; resposta entregue por job ou por passo seguinte sai como zero. Só leitura.
Rodar: ssh <vps> "docker exec -i neo-core python3 -" < scripts/medir_uso_saida_tools.py
"""
import glob, os, re, time, json, collections as C
DIAS=14; lim=time.time()-DIAS*86400
fs=[f for f in glob.glob('/app/logs/session-*.md') if os.path.getmtime(f)>=lim]
RE_FULL=re.compile(r'^<summary>Mensagem \[(\d+)\] — (\w+) \((\d+) chars\) #(\w+)</summary>')
RE_SHORT=re.compile(r'^- Mensagem \[(\d+)\] — (\w+) \((\d+) chars\) = #(\w+)')
FATO=re.compile(r'https?://[^\s\'"\)\]>,]+|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|\b\d{1,3}(?:[.,]\d{3})+(?:,\d+)?\b|\b\d+[.,]\d+\b|\b\d{3,}\b|\b[A-ZÁÉÍÓÚ][\wáéíóúâêôãõç]{3,}(?:\s+[A-ZÁÉÍÓÚ][\wáéíóúâêôãõç]{2,})+')
def fatos(t): return {x.rstrip('.') for x in FATO.findall(t)}
uso=C.defaultdict(lambda:[0,0,0,0])  # saidas, saidas_citadas, fatos_total, fatos_citados
reenvio_total=0; unico_total=0
amostra=C.defaultdict(list)
for f in fs:
    try: L=open(f,encoding='utf-8',errors='replace').read().split('\n')
    except Exception: continue
    tools=[]; sizes={}; i=0
    def fecha(resp):
        for t,c in tools:
            ft=fatos(c)
            if not ft:
                uso[t][0]+=1; continue
            cit={x for x in ft if x in resp}
            u=uso[t]; u[0]+=1; u[1]+=bool(cit); u[2]+=len(ft); u[3]+=len(cit)
    while i<len(L):
        ln=L[i]
        if ln.startswith('## Interação'): tools=[]
        m=RE_FULL.match(ln)
        if m:
            j=i+1
            while j<len(L) and not L[j].startswith('```'): j+=1
            k=j+1; buf=[]
            while k<len(L) and L[k]!='```': buf.append(L[k]); k+=1
            c='\n'.join(buf)
            if m.group(2)=='user' and c.startswith('Tool: '):
                sizes[m.group(4)]=int(m.group(3)); unico_total+=int(m.group(3)); reenvio_total+=int(m.group(3))
                for b in re.split(r'\n\n(?=Tool: )',c):
                    mm=re.match(r'Tool: ([\w.]+)\n',b)
                    if mm: tools.append((mm.group(1),b))
            i=k
        m=RE_SHORT.match(ln)
        if m and m.group(4) in sizes: reenvio_total+=sizes[m.group(4)]
        if ln.startswith('### 8. Resposta Final'):
            j=i+1
            while j<len(L) and not L[j].startswith('```'): j+=1
            k=j+1; buf=[]
            while k<len(L) and L[k]!='```': buf.append(L[k]); k+=1
            fecha('\n'.join(buf)); tools=[]; i=k
        i+=1
out={'chars_de_tool_enviados':reenvio_total,'chars_de_tool_unicos':unico_total,'fator_reenvio':round(reenvio_total/max(1,unico_total),2)}
lin=[]
for t,(n,nc,ft,fc) in sorted(uso.items(),key=lambda z:-z[1][0]):
    if n>=8: lin.append({'tool':t,'saidas':n,'com_fato_citado_%':round(100*nc/n),'fatos_citados_%':round(100*fc/max(1,ft),1),'fatos_por_saida':round(ft/n,1)})
out['aproveitamento']=lin[:22]
print(json.dumps(out,ensure_ascii=False,indent=1))
