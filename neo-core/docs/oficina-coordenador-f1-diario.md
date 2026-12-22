# Oficina por mensagem · Fase 1

20/12/2026 · Cargo e roteamento da [proposta técnica](oficina-coordenacao-por-mensagem.md#entrada-gradual-e-aceite).

Em **Configurações da sala**, escolha um **Coordenador** e ative **Roteamento por mensagem**. A vaga continua persistida em `planner_id`. A ativação exige um bot conversacional local com cérebro Neo que esteja no elenco da sala. O compositor indica o destinatário padrão e o Core resolve as menções pelos aliases da sala.

Com o roteamento ativo, mensagens sem destinatário entram no chat do Coordenador no fio de origem. Uma menção inicial a outro bot usa o chat já existente. Menções citadas ou no corpo da mensagem não mudam o destinatário inicial. Nesta fase, a menção direta ao próprio Coordenador continua abrindo o fluxo do Planejador. Os atalhos de trabalhos existentes e os modos de execução continuam disponíveis.

A configuração valida o cargo dentro da trava da sala. O Desktop envia a revisão que leu ao abrir a configuração. Se dois dispositivos salvarem alterações no elenco ou no cargo sobre a mesma revisão, só o primeiro salva. A troca ou remoção do Coordenador exige que os trabalhos ativos sejam pausados ou encerrados e que o Mac confirme as execuções pendentes. O histórico mantém o responsável original.

## Verificação

Ativei uma única sala fictícia, `coordenador-piloto`, num Postgres 16 local descartável. Enviei uma mensagem sem destinatário pelo endpoint de chat. O Core registrou a tarefa para o Coordenador e o Gemini 3.1 Flash Lite respondeu no fio. Sala `55b8a142-4722-41b3-95e3-d9f5d17bebc2`, turno `f47deebf-39e6-4335-9dd5-7cc33f2e194e`, estado `delivered`.

Os [testes HTTP com Postgres](../tests/crew/test_planner.py) verificam a entrega no fio, a menção direta ao Codex com o host simulado, o reenvio com a mesma chave, a ausência de cargo elegível, a configuração concorrente, a troca durante um trabalho ativo e a desativação enquanto uma mensagem está sendo preparada. Os 150 testes da Oficina passaram, a régua da fase 0 voltou a acertar as 34 mensagens e o TypeScript do Desktop passou. A ativação foi feita apenas no ambiente local de teste.
