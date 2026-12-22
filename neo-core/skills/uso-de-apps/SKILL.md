---
name: uso-de-apps
description: >
  Quanto tempo você passou em cada app e categoria no Mac (hoje, ontem, 7 dias):
  o que mais usou, tempo num app, como anda o fluxo de trabalho.
instead: >
  ls /Applications e ps mostram o instalado ou aberto, não o uso.
# Vieram do `contato` (docs/descoberta-de-ferramentas-plan.md §4.4): nenhuma nova.
keywords: [quanto tempo fiquei, quanto tempo passei, quanto tempo usei, tempo de uso, o que eu mais usei]
kind: tool_backed
tools: [activity_summary]
enabled: true
version: 1
---

# Uso de apps no Mac

`activity_summary` traz o tempo que a Presença mediu no Mac (app em frente E com uso),
por app e por categoria: é o mesmo cartão "Uso de apps" da tela Presença.

- "quanto tempo fiquei no Figma hoje?" → `activity_summary(period="hoje", app="figma")`
- "o que eu mais usei ontem?" → `activity_summary(period="ontem")`
- "quais programas venho usando muito?", "como anda meu fluxo de trabalho?" →
  `activity_summary(period="7d")`

Responda com os tempos que vieram, do maior para o menor, e as categorias se ajudarem.
Você não sabe o que foi feito dentro do app: não invente tarefa, projeto nem conteúdo.
Resultado vazio = a Presença não registrou uso no período; diga isso, sem chutar.
