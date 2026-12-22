# Oficina · F8 · Paridade e chamados externos

14/12/2026. Plano Zion `pln_20261214_3ana`. A F7 já estava verificada no início deste trabalho.

A D8 foi decidida pela opção (a). O coder e o revisor de um chamado externo rodam sem acesso ao Zion. Uma proposta externa só pode vir do fluxo interno de suporte e exige um repositório fixo e aprovação no cartão. O Mac exporta o SHA revisado e executa a suíte definida pelo operador em `external_verifications` do `host.json`. A aprovação vincula a suíte à corrida. O Core só entrega depois de confirmar o encerramento do host, o SHA, o veredito e a execução de toda a suíte nesse SHA. As tarefas internas continuam exigindo o checkpoint do Zion.

## Piloto reversível

A migration `cr4a5b6c7d8e` guarda o repositório escolhido e cria o histórico de cota. Depois de aplicá-la, `[crew].claude_task_pilot_enabled` permite encaminhar ao cartão da Oficina os pedidos do dono para repositórios já cadastrados. O piloto cobre `claude_reply` e `claude_enviar` quando o alvo é uma sessão da própria Oficina com entrega confirmada. A continuação reaproveita a sessão e a aprovação continua obrigatória. Desligar a opção volta a criação de novas tarefas para o caminho anterior. As propostas e as sessões já criadas continuam acessíveis com a Oficina ligada.

O resultado do piloto é gravado no bloco `crew:<id>` de `#geral` e gera um aviso para a ilha. O cartão da Oficina guarda o estado detalhado. Pedidos sem repositório cadastrado, com seleção explícita de modelo ou com continuação automática pelo Neo continuam no fluxo anterior durante o piloto.

O suporte diário ainda usa o fluxo atual. A publicação da issue e do PR precisa passar por um publicador vinculado ao SHA já revisado, com controle de repetição. A entrada por sessões pessoais do Claude e a remoção de `claude_cli.rs` também ficaram para a conclusão da paridade.

## Medição

Ligue `[crew].parity_metrics_enabled` no começo do piloto após a migration. O relatório cobre o volume e os resultados por receita, as voltas de revisão iniciadas, a duração p50 e p90, o pico horário de cota por conta e as decisões de pedidos. Também inclui os jobs do caminho anterior no mesmo intervalo. As contas sem amostra ficam identificadas sem estimativa de uso. A coluna de duração da Oficina vai do primeiro despacho à conclusão, ou da aprovação quando não houve despacho.

Na instalação com acesso ao banco, rode `python -m scripts.oficina_paridade --user <uuid> --since <data ISO 8601 com fuso>` a partir de `neo-core`. O relatório é somente leitura. `--until` fixa o fim exclusivo. O intervalo padrão termina no sétimo dia ou no instante de coleta, o que acontecer primeiro. A semana de paridade está registrada abaixo.

## Ensaios locais

- O ensaio com adaptadores nativos, canal de controle autenticado e PostgreSQL descartável entregou um commit com veredito favorável e teste aprovado nesse SHA. Um segundo chamado recebeu o parecer e ficou parcial porque o teste configurado falhou. A bancada confirmou que uma proposta externa pela API comum é recusada e que o repositório da proposta interna não pode ser trocado. A pasta privada do host não tinha tokens do Zion.
- O ensaio de aviso concorrente registrou uma única mensagem no bloco de `#geral` e gerou um payload para a ilha. A sessão aberta de chat ficou fora do envio. A bancada conferiu o payload, sem visualização da ilha ao vivo.
- Passaram 69 testes Python da Oficina e das ferramentas do Claude com PostgreSQL descartável. O relatório foi executado sobre o banco da bancada. O host passou em testes Rust e o desktop passou em TypeScript e `cargo check`. O check do desktop registrou falhas de compilação nos auxiliares Swift de notch, notificação e scanner.

Evidências da bancada em `~/Neo/crew/f6-lab.bTyv4m/native-f8-evidence.json`, `outcomes-f8-evidence.json` e `parity-f8-evidence.json`.

## Produção · banco e linha de base

Em 14/12/2026, o Alembic de produção avançou de `ew1a2b3c4d5e` para `cr4a5b6c7d8e` com as quatro revisões da Oficina registradas em `main` no commit `1f185dd`. O banco confirmou 11 tabelas da Oficina e o Core permaneceu saudável.

A linha de base de 7 a 14 de dezembro, no fuso de Fortaleza e com fim exclusivo, trouxe zero jobs Claude no fluxo antigo e zero corridas da Oficina. Uma consulta independente ao Postgres confirmou a ausência de jobs Claude nessa janela. O relatório agregado está em `~/Neo/crew/verificacoes/f8-paridade-baseline.qpWQYm`.

## Produção · piloto ativo no Forno Azul

O Core recebeu a Oficina em `2388a5a`, e o Desktop foi recompilado em modo dev. O Zion writer e o reader usam a versão `90630d6`. O writer conferiu os três escopos do Forno Azul. O Mac usa o host privado em `~/Neo/crew/oficina-host` e as imagens anteriores do Zion estão etiquetadas como `zion:writer-pre-oficina-20261214` e `zion:reader-pre-oficina-20261214` para reversão.

Com as flags do piloto e da medição desligadas, a tarefa de validação `d0468d23-1aa8-41f7-9d1e-75c1dadfaaa0` passou pelo canal autenticado do Desktop, por aprovação, Claude e revisão Codex. O checkout do Forno Azul ficou limpo. O teste conferiu o único arquivo esperado e o SHA `3d3a288afcc1f436b0b6656318f434d5a839ee12`. As sessões Zion foram `ses_20261214_qh4d` (Claude) e `ses_20261214_zdet` (Codex). A primeira corrida tinha omitido um ponto no arquivo de teste. A segunda usou um marcador inequívoco e cumpriu o critério de conteúdo.

O Core confirmou a configuração `da6ad4f` às 19h43min54s de 14/12 no fuso de Fortaleza. A janela de sete dias termina às 19h43min54s de 21/12. A entrada `claude_task` do piloto está restrita ao domínio `forno-azul`. Para pausar novas entradas durante o piloto, desligue `claude_task_pilot_enabled`. `parity_metrics_enabled` controla a coleta separadamente. A migração de publicação de issues e PRs do suporte continua em aberto.

Recibos locais em `~/Neo/crew/verificacoes/f8-rollout-evidence.json` e `~/Neo/crew/verificacoes/f8-paridade-inicio.json`.
