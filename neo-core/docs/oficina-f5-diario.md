# Oficina · F5 · Zion como motor

14/12/2026. Plano Zion `pln_20261214_3ana`.

O painel propõe a execução de uma fase ou a retomada de uma sessão. A aprovação no Mac vincula a proposta ao repositório, ao perfil e ao alvo no Zion. A Oficina obtém o lease antes de liberar o prompt do coder e encerra o grupo do adaptador se o Zion deixar de confirmar a posse. O Zion registra a sessão e o lease com um diário que completa uma gravação interrompida antes da próxima escrita.

Na receita `plan_phase`, o Codex revisa o SHA registrado pelo host. Após o parecer favorável, o host executa os comandos do checkpoint numa cópia desse SHA, com a sandbox nativa do Mac, sem acesso à rede ou às credenciais do host. O token de host atualiza a fase depois da revisão e dos testes. O Core só entrega após reler no Zion o SHA, as sessões, a tarefa e os testes. A reconciliação de uma resposta perdida repete apenas a confirmação da fase.

A retomada usa `session/resume` no Claude e `session/load` no Codex. Ela reaproveita o worktree e o ID do adaptador, exige um checkpoint novo e mantém o Codex no perfil de leitura. O Mac exige que seu diário tenha confirmado o encerramento da árvore ACP anterior. Sessões externas ou sem esse registro ficam fora dessa retomada.

## Ensaio no Mac

- A rota da Oficina despachou Claude e Codex nativos em um repositório Git descartável, com PostgreSQL e Zion locais. O host executou `/usr/bin/grep -Fx "Modo: validado." README.md` no SHA revisado `c020a5b77783c918b0a4791a7310aec6d9deb0e6`. O teste saiu com código 0 e o Core confirmou a fase `implemented` após uma perda de resposta simulada na atualização. Houve um despacho de implementação e um de revisão.
- As sessões Zion `ses_20261214_rwp2` e `ses_20261214_47ph` retomaram os IDs ACP originais de Claude e Codex, respectivamente. O Core confirmou um checkpoint novo em cada sessão.
- O ensaio recusou um lease ocupado, interrompeu o Claude quando outra sessão assumiu a tarefa e reteve a entrega quando o Zion recusou a atualização de uma fase. Os dois ensaios de falha registraram entrega parcial e um único despacho do coder.
- A regressão do Zion simulou a interrupção entre as duas gravações e verificou que o titular concorrente continuou bloqueado. A regressão do executor conferiu que ele lê os arquivos do commit e que a sandbox bloqueia um arquivo fora da cópia.
- Evidência consolidada em `~/Neo/crew/f5-lab.BEFZPz/f5-evidence.json`. O ensaio usou as rotas de proposta e aprovação, o canal de controle do Core e o host nativo em modo de desenvolvimento.

## Instalação

A instalação cotidiana requer as migrations F1/F2 e os runtimes autenticados dos providers. Na instalação do Zion com escrita, cadastre um token distinto com escopo `host` para cada domínio que usa a F5. Guarde o token em `zion-host-tokens/<domínio>` dentro da pasta privada do host no Mac, com modo 0600. O Core continua consultando a réplica de leitura do Zion. Os comandos de verificação precisam funcionar com os executáveis do sistema e os arquivos do commit disponíveis na sandbox.
