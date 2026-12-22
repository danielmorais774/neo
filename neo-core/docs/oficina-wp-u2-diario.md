# Oficina · U2 · Recursos da tarefa

## Bancada no Desktop

Num par de repositórios descartáveis, a tarefa recebeu `app` para edição em `eea0aa3b40a7` e `biblioteca` para leitura em `6053ac4cc9e9`. O Claude leu o marcador da biblioteca e o gravou em `workspace-prova.txt`, dentro de `app`. O host entregou `3d8fa9440a55` em `oficina/acbfeadf-1f87-4b8c-8679-a62c5aa2fdb9`, com recibo no journal. O Desktop mostrou 14 s de execução. Sessão Zion `ses_20261219_zyhx`.

Na primeira rodada, o Read foi recusado pelo ACP mesmo com a raiz autorizada no guard. A segunda rodada incluiu o snapshot nos diretórios adicionais da sessão e manteve a proibição de escrita no sandbox. O checkout original da biblioteca ficou intacto.

Na rodada com revisão, o Claude entregou `6aeb25fc51ea` e o Codex aprovou esse SHA na tentativa 2. O Core confirmou as sessões Zion `ses_20261219_hnum` e `ses_20261219_wrum`. A tarefa foi criada no Desktop. A aprovação da composição foi enviada à API local de teste após o seletor nativo travar na automação.

## Verificações

- O teste HTTP avança a base de edição após a aprovação, confirma que o despacho fica bloqueado e reabre o escopo para aprovação na revisão seguinte.
- O teste do host recupera o mesmo commit pelo recibo e repete a consulta de estado. A revisão simulada recebe a cópia do commit entregue, o diff do host e o snapshot de referência. O checkout de origem avança durante o teste sem trocar essas bases.
- O sandbox do Codex 0.179.0 leu o arquivo da revisão e recusou a leitura fora da pasta e a escrita dentro dela.
- O Alembic fez ida e volta entre `wp1a2b3c4d5e` e `wp3c4d5e6f7a` em banco descartável. Depois que uma tarefa tiver tentativas com o mesmo número em revisões diferentes, o downgrade que recria a restrição antiga é recusado pelo Postgres. A reversão do código pode conservar a migração.
