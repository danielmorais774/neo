# Oficina · Validação de conversas diretas em guias

A branch `oficina/conversas-diretas-em-guias` partiu da `main` local em `9949941`.

## Core e migração

| Verificação | Resultado |
| --- | --- |
| Migração `dc1a2b3c4d5e` em PostgreSQL descartável | Históricos com e sem projeto foram vinculados às conversas padrão. A atribuição em andamento, o ID da tarefa e a chave de envio foram preservados. A conversa coletiva conservou seu próprio vínculo. Aplicação, reversão e reaplicação passaram. |
| Volume sintético | 50.000 turnos em 100 grupos foram vinculados a 100 conversas em 1,005 s na bancada local. |
| API | Criação, renomeação, histórico, atividade e isolamento por conta passaram. Clientes antigos com e sem projeto leram e gravaram a conversa padrão. Reenvios concorrentes devolveram uma única tarefa e a mesma chave em outra conversa recebeu `409`. |
| Histórico enviado aos bots | Os testes do Neo conferiram o prompt persistido. Os testes de Claude e Codex conferiram o prompt da atribuição e registraram respostas por um host simulado. Em ambos os casos, as mensagens da outra guia ficaram fora do histórico. |

Passaram 39 testes nos arquivos `test_direct_conversations.py`, `test_room_threads.py`, `test_chat.py`, `test_thread_chat.py`, `test_f6_panel.py`, `test_bot_identity.py` e `test_bot_models.py`. [Testes de conversas diretas](../tests/crew/test_direct_conversations.py)

## Desktop

- O teste de interação montou o componente `CrewDesk` real em DOM simulado, com respostas controladas para a ponte Tauri. Cobriu criação com Neo e Codex, seleção de projeto, rascunhos por guia, confirmação atrasada, reenvio com a mesma chave, troca pelo teclado, fechamento, recuperação e restauração após remontar a interface.
- Passaram o build do frontend, o ESLint dos arquivos alterados e `cargo check --locked`. O build Rust emitiu avisos ao compilar auxiliares macOS do Notch, de notificações e de imagem.

## Desktop pareado com bots reais

19 de dezembro de 2026. A bancada usou o frontend e os comandos Rust da branch `c1c5507` em uma janela Tauri de desenvolvimento. O Core e o PostgreSQL eram descartáveis. O host ACP usou os perfis já configurados de Claude e Codex. O Neo chamou `google/gemini-2.5-flash-lite` pelo OpenRouter. As mensagens foram enviadas pela interface, com observação pela árvore de acessibilidade do macOS. A sessão de verificação no Zion é `ses_20261219_2ufb`.

| Cenário | Resultado |
| --- | --- |
| Neo sem projeto | Duas conversas receberam marcadores diferentes. Na retomada, cada resposta trouxe seu marcador. Os prompts persistidos continham o histórico da própria conversa. |
| Claude sem projeto | Duas conversas responderam `CLAUDE-ALFA-114` e `CLAUDE-BETA-889`. Ao voltar e perguntar de novo, cada uma recuperou o marcador correto. |
| Codex sem projeto | Duas conversas responderam `CODEX-ALFA-356` e `CODEX-BETA-987`. Cada retomada recuperou seu marcador. A segunda guia foi fechada enquanto o Codex respondia e, ao reabri-la, a resposta estava disponível. |
| Neo com o mesmo projeto | As conversas `5d6d2917-6d8f-4ba7-b94c-097b095ea686` e `6fab9a95-3d0b-4563-8eab-4f9efdebc21f` usaram a mesma sala de teste. As retomadas `01747014-3b8d-4aaf-8a1e-7c0cdc4da517` e `a4f30580-8a4f-4170-9b5a-b2a1ddb1e950` receberam e devolveram apenas seus respectivos marcadores. |
| Reinício | Ao fechar e abrir a janela novamente, as guias, a seleção ativa e um rascunho foram restaurados. |

Foram 16 turnos, todos entregues. A consulta aos prompts confirmou que cada retomada continha o marcador da conversa correspondente e não continha o marcador da outra conversa. O status **Resposta nova** apareceu em guias inativas e no catálogo da conversa fechada.

O Codex informou 88% de uso e o limite preventivo de 85% pausou um turno. Para concluir a bancada, o limite foi elevado para 100% somente no arquivo TOML descartável do teste. O turno prosseguiu e o indicador de cota foi observado. A falha de confirmação e o reenvio idempotente foram testados no Core e na interface com ponte simulada, conforme as seções anteriores.
