# Oficina · F7 · Consultas entre agentes

14/12/2026. Plano Zion `pln_20261214_3ana`.

O Claude pode pedir uma consulta ao Codex durante um turno aprovado das receitas `solo`, `build_review` e `plan_phase`. A consulta roda no perfil de revisão, em uma cópia do commit base aprovado. O Codex recebe a pergunta e registra a resposta com `crew_reply`. O Core disponibiliza a resposta depois de confirmar o encerramento do ACP no Mac e a sessão da consulta no Zion. O Claude usa `crew_result` para receber a resposta no turno em curso. A revisão da entrega continua vinculada ao SHA final.

O MCP `neo-crew` usa um token por atribuição. O Core grava o hash, limita o acesso à atribuição na sala e revoga o token no fim ou na parada. A solicitação usa um UUID de repetição para recuperar a mesma consulta. O validador verifica o grafo e aplica os limites da raiz dentro da transação que inclui a nova consulta. O despacho usa as reservas de conta e sala da Oficina.

## Ensaio no Mac

- O ensaio abriu a corrida pela API de aprovação, pelo canal de controle autenticado e pelo host Rust nativo. O Claude pediu ao Codex que lesse o README do commit base e gravou `AURORA-57` em `RESULTADO.md` depois da resposta. O Core entregou a raiz no SHA `e9d02389141eefd26b7f725813d32a87ae96ea88` com dois despachos, um coder e uma consulta. Os dois tokens receberam HTTP 401 depois do encerramento. O diário do host não continha o token do MCP.
- A regressão com PostgreSQL verificou idempotência, isolamento de tarefas na mesma sala, profundidade, publicação única da resposta e revogação no fim e na parada. Das oito chamadas concorrentes depois da primeira consulta, sete foram aceitas e uma foi recusada pelo limite da raiz.
- A descoberta do MCP ocorre durante `starting`, antes do primeiro prompt do Claude. No Codex ACP 2.14.1, a configuração do perfil temporário autoriza explicitamente só `crew_reply` no MCP da Oficina. O token chega ao adaptador por ambiente e fica excluído do ambiente de comandos do Codex.
- Evidência em `~/Neo/crew/f7-lab.RQdr6S/native-evidence.json`. A bancada usou PostgreSQL e Zion descartáveis. A interface Tauri passou na compilação e na checagem TypeScript.

## Instalação

Integre o Neo sobre a F5 e mantenha as configurações de runtimes e do Zion descritas no diário da F5. Aplique a migration `cr3a4b5c6d7e` e ligue `[crew].delegation_enabled` no `neo.toml`. O Mac usa a URL do Core do canal de controle para chegar a `/api/v1/crew/mcp`. O endpoint usa HTTPS fora do loopback. A F6, que cobre a entrada pelo Neo e a receita `panel`, está pendente.
