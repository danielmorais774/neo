# Oficina por mensagem · Fase 3

20/12/2026 · Painel Detalhes da [proposta técnica](oficina-coordenacao-por-mensagem.md#entrada-gradual-e-aceite).

Abra **Detalhes** no cabeçalho da sala ou use **Ver detalhes** no cartão de um pedido. O cabeçalho recupera a última seleção daquele fio. Na primeira abertura, escolhe um trabalho ativo ou, na ausência de um, o mais recente. O seletor mostra os pedidos carregados na conversa. Fechar o painel encerra a consulta da interface e o Core continua a execução. O fluxo também dá acesso às Etapas de planejamento.

- **Fluxo** mostra o responsável, o ticket, as tentativas, os bloqueios e a evidência registrada. Uma nova verificação aparece separada da anterior. As ações continuam usando os controles da Oficina.
- **Prompts** mostra a versão do template registrado e as entradas visíveis para a etapa escolhida. Tentativas anteriores à gravação desse material aparecem sem prompt registrado. A resposta do painel contém uma seleção explícita de campos e não inclui o pacote de despacho.
- **Zion** mostra as referências do pedido. Um checkpoint ausente aparece como indisponível. Uma referência ou critério obrigatório em falta aparece como pendência. Ao abrir um registro, o Core confere o vínculo com o pedido e o domínio da sala.

Registro do pedido, testes, revisão e entrega aparecem vinculados ao cartão no fio para as correções por mensagem. A consulta geral ao Zion continua no painel da sala.

O teste HTTP em Postgres exercitou dois pedidos no mesmo fio, o avanço da execução sem consultar o painel, a reabertura do pedido antigo e a abertura de uma sessão e seu checkpoint. O teste também recusou um registro não vinculado e outro de domínio diferente. No DOM simulado, a interface abriu e fechou o painel durante a execução, alternou entre os pedidos e as abas e voltou ao pedido antigo. A verificação foi local.

Passaram 161 testes da Oficina no Core, a checagem TypeScript do Desktop e `cargo check --locked` do aplicativo.
