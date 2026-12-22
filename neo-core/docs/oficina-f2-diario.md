# Oficina · F2 · Solo com Claude pelo ACP

14/12/2026. Plano Zion pln_20261214_3ana. Implementação nas branches locais oficina/f2, no Neo, e oficina/domain-scope, no Zion.

O cartão pede aprovação da corrida com repositório, revisão da proposta, SHA de base e versão do perfil. O Core reserva a atribuição por conta e sala e envia pelo canal de controle do Mac. O host registra o recebimento antes de iniciar o ACP. As consultas ao diário trazem eventos numerados e permitem recuperar uma corrida depois de perder o ACK ou reiniciar o Core.

O Claude usa a sandbox nativa do Agent SDK no macOS e hooks para restringir ferramentas de arquivo ao worktree. O host usa um perfil Claude dedicado e um token Zion de escrita preso ao domínio. O checkpoint da sessão é vinculado ao ID do ACP. O host registra o commit e o Core verifica o checkpoint e a evidência do Git antes de marcar a entrega. O Desktop abre o diff, o worktree e o histórico locais. A reabertura pelo Terminal usa o perfil da corrida em modo de planejamento com ferramentas de leitura.

## Evidência do laboratório

- O Forno Azul executou a correção real da entrega grátis de R$ 80 numa cópia descartável. O commit a341ad5107c4f92ccbd3803e665f0c88ddb3a57f ficou no branch da tarefa. O Vitest passou 22 testes no snapshot desse SHA. O checkout de origem do laboratório manteve o HEAD e a árvore limpa.
- A perda intencional do ACK fez a atribuição passar por unknown. O Core consultou o diário, recuperou os eventos e marcou delivered. O canal enviou um único início para essa atribuição. A segunda corrida permaneceu em execução até a parada confirmada pelo host.
- Numa janela Tauri nativa, aprovei a execução pelo cartão e acompanhei as leituras, edições e a verificação até Entregue. O snapshot do commit 9a87d66d49616327a0f698afd9cfd3ef0268caff também passou os 22 testes do Forno Azul.
- Em outro ensaio, o Core foi reiniciado durante uma corrida real. A conexão autenticada reabriu, o Core consultou a mesma atribuição, e a parada encerrou o processo do grupo ACP, conferido pelo sistema operacional. Nenhum novo início foi enviado.
- Os testes do Zion cobrem o isolamento entre domínios, os tokens de leitura e de escrita e a associação da sessão MCP ao token inicial. Os testes do Neo cobrem dois workers concorrentes, aprovação que perde validade quando o SHA muda, lacuna e repetição de eventos, checkpoint antigo, parada e bloqueios do hook. As suítes passaram com 100, 77 e 22 testes no Zion, no Core e no Forno Azul, respectivamente.
- Evidências sob ~/Neo/crew/f2-lab.LHCzAU em integration-proof.json, native-desktop-result.json e restart-proof.json. O laboratório usou Node, PostgreSQL, Claude e Tauri nativos no Mac.

## Configuração da instalação

A migration cr2a3b4c5d6e sucede a migration da F1. Daniel aplica as migrations na instalação conforme o plano. O Core continua consultando o Zion de leitura para verificar a identidade e o checkpoint da corrida.

No Mac, o diretório ~/Neo/crew/oficina-host é privado. O arquivo host.json desse diretório tem os caminhos absolutos claude, node, adapter e profile, a URL zion_url do endpoint MCP e a lista repos. Cada repositório tem domain, name e path e deve corresponder ao cadastro do Zion. Use o adaptador Claude ACP fixado na F0 e um perfil dedicado autenticado. O SDK ACP do host requer Rust 1.88 ou posterior. O token de escrita de cada domínio fica no arquivo privado zion-tokens/<domínio> na mesma pasta. Os worktrees e diários ficam nesse diretório do host, fora da árvore sincronizada.

Na instalação de escrita do Zion, os digests dos tokens de domínio ficam num arquivo privado apontado por ZION_SCOPED_TOKEN_FILE. O token administrativo continua separado. A F2 aceita corridas solo do Claude. O Codex entra no fluxo de execução na F3.
