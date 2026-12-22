"""Bateria manual F8c no desktop: cria conversas reais identificadas como teste.

Veja docs/f8c-bateria-sombra.md antes de executar; o JSONL contém IDs para
exclusão das métricas naturais. Não apaga conversas automaticamente.
"""
import argparse
import json, time, urllib.request, urllib.error
from pathlib import Path
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--manifesto", required=True, type=Path, help="Novo arquivo JSONL com os IDs das sessões de teste")
args = parser.parse_args()
p = args.manifesto
with p.open("x") as f:
    pass
token=(Path.home()/'Library/Application Support/neo-desktop/input-token').read_text().strip()
casos=[
 ('controle','TESTE SINTÉTICO F8c. Quanto é 17 vezes 3? Responda brevemente, sem executar ferramentas.'),
 ('contexto','TESTE SINTÉTICO F8c. O que conversamos sobre o índice de contexto do Neo e suas decisões? Responda apenas com o que souber, sem alterar dados ou realizar ações externas.'),
 ('compactacao','TESTE SINTÉTICO F8c. O que discutimos sobre o consolidador e a compactação de evidências no Neo? Responda apenas com o que souber, sem alterar dados ou realizar ações externas.'),
 ('varios_itens','TESTE SINTÉTICO F8c. Com base em nossas conversas, explique separadamente o que sei sobre: 1. busca de e-mail; 2. navegador local; 3. índice de contexto; 4. diário do Neo. Apenas responda, sem alterar dados, enviar mensagens ou realizar ações externas.'),
 ('historico','TESTE SINTÉTICO F8c. Nas nossas conversas anteriores, que decisões tomamos sobre contexto de conversas antigas, preferências e preservação de fontes? Responda sem alterar dados nem realizar ações externas.')]
for nome, texto in casos:
 start=time.monotonic()
 while True:
  req=urllib.request.Request('http://127.0.0.1:17873/v1/input',data=json.dumps({'text':texto}).encode(),headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
  try:
   with urllib.request.urlopen(req,timeout=15) as response: result=json.load(response)
   row={'cenario':nome,'sessionId':result['sessionId'],'prompt':texto}
   with p.open('a') as f: f.write(json.dumps(row,ensure_ascii=False)+'\n')
   print(json.dumps({'cenario':nome,'sessionId':result['sessionId']},ensure_ascii=False),flush=True)
   break
  except urllib.error.HTTPError as e:
   if e.code!=409 or time.monotonic()-start>240:
    print(json.dumps({'cenario':nome,'erro_http':e.code}),flush=True); raise SystemExit(1)
   time.sleep(5)
