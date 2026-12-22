# Oficina · F4 · Pedidos ao vivo e cota

14/12/2026. Plano Zion `pln_20261214_3ana`. Implementação local na branch `oficina/f4`.

A Oficina mostra os pedidos do ACP no cartão, em blocos no #geral e na ilha da notch. Os três usam o mesmo pedido e a mesma decisão do Core. A prévia de execução disponibiliza a aprovação também no #geral e na ilha depois que o dono confere a base no cartão. A aprovação expira e o Core confere base, perfil e revisão novamente antes de enfileirar.

Para comandos supervisionados, o host exige confirmação de uso único. Os comandos aptos a pedir confirmação são `/bin/pwd` e a conferência de diff do Git indicada em `review_commands.txt`. O hook e o sandbox nativo continuam aplicando os limites do worktree. A ilha permite aprovar ou recusar comandos diretamente. As perguntas com formulário podem ser respondidas no cartão e no #geral. A ilha abre o formulário no #geral.

O tempo-limite vem de `request_timeout_min`. Uma decisão concorrente perde para a primeira transação concluída dentro do prazo. O Mac recusa localmente quando o prazo vence. Se o adaptador morre durante o pedido e o host confirma o fim do grupo de processos, a entrega fica parcial e o pedido fecha.

A barra usa as janelas de cota observadas pelo ACP. A fila segura a conta até o último reinício de janela acima de `quota_hold_pct`, ou até a amostra vencer quando o adaptador omite o horário de reinício. `quota_sample_ttl_min` controla essa validade. A cota passa a aparecer depois da primeira amostra da conta.

## Verificação

- Laboratório local com PostgreSQL nativo, Zion local, adaptadores ACP nativos e cópia descartável do Forno Azul.
- O hit test do botão **Permitir** da ilha nativa emitiu a ação esperada. O ensaio encaminhou a decisão à API real e o Claude concluiu a entrega. Uma segunda execução expirou sozinha. Uma terceira teve o grupo ACP encerrado durante o pedido e terminou parcial. Uma pergunta real do Claude recebeu resposta estruturada e a execução concluiu.
- Duas respostas simultâneas à mesma permissão produziram um aceite e um conflito. O teste com PostgreSQL manteve a atribuição na fila enquanto a cota estava acima do limite e liberou a reserva após uma nova amostra.
- A janela Tauri nativa mostrou o pedido no cartão e no #geral. A autorização pelo #geral fez o pedido sair do bloco, a entrega apareceu no cartão e a barra de cota exibiu a amostra.
- A regressão de `build_review` entregou o SHA `69510dd5b5d9899bf59e7e9174c64f26b19c769c`, aprovado pelo Codex. As contas do Claude e do Codex receberam amostras dos respectivos adaptadores.
- Passaram 59 testes da Oficina e do cliente Zion no Core. O teste do host Rust, o check completo do Desktop em modo de desenvolvimento, a compilação Swift, o TypeScript e o lint dos componentes também passaram.
- Evidências em `~/Neo/crew/f4-lab.TpHaTc/` nos arquivos `live-proof.json`, `live-initial-proof.json`, `native-desktop-result.json` e `review-regression.json`.

## Instalação

A F4 usa as tabelas introduzidas nas migrations da F1 e da F2. A verificação aplicou as migrations no banco descartável. A aplicação das migrations e a configuração da instalação cotidiana seguem pendentes.
