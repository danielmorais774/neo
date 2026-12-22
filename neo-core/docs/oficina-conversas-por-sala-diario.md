# Oficina · Diário de conversas por sala

## F1 · Persistência e compatibilidade

17 de dezembro de 2026. A worktree `oficina/conversas-por-sala` partiu da `main` local em `5a335da` e recebeu a base de Etapas e Planejador de `oficina/planejador-integracao` em `6d07ecd`.

| Cenário | Resultado |
| --- | --- |
| Migração de `st5e6f7a8b9c` para `th1a2b3c4d5e`, seguida de downgrade e nova aplicação | **Geral** recebeu o corte, o resumo, as raízes e a etapa existente. Mensagem, atribuição em execução, revisão, sessão do Zion e chave de envio do turno excluído conservaram os valores antigos. As conversas diretas ficaram fora do histórico da sala, inclusive com contexto do projeto. |
| Sincronização e envios concorrentes | Uma **Geral** por sala. Oito envios simultâneos na mesma conversa receberam as posições de 1 a 8. Reenvio com a chave legada encontrou a mesma raiz. Reutilizar a chave em outra conversa ou após excluir o turno gerou conflito. |
| Etapas, retomadas e isolamento | A etapa manual usou a conversa selecionada. A etapa ligada ao Planejador e a retomada de uma sessão registrada na Oficina herdaram a conversa da raiz. Uma sessão sem origem local usou **Geral**. O Core rejeitou IDs de outra sala ou conta e o banco rejeitou o vínculo cruzado. |
| Sessão de bot | O banco permitiu uma sessão ativa por bot em cada conversa. Depois de marcar uma sessão como perdida, a mesma conversa aceitou uma nova. |
| Volume sintético, Postgres 16 local | `alembic upgrade th1a2b3c4d5e` levou 1,19 s de parede, incluindo a inicialização do Alembic. Foram vinculadas 50.000 raízes e 1.000 etapas em 100 salas. Cada **Geral** ficou com 500 posições. |

Amostra do teste de volume na sala `room-1`. Sala `fe187a64-142b-407d-9d68-39af34d116c1`, conversa `ac533a80-bf6d-4f7a-8345-2bc3a9324448`, primeira raiz `3cb033ef-1c52-4083-b57e-d419eaf265e5`.

A suíte `python -m pytest -q tests/crew -rs --tb=short` passou com 112 testes em 25,22 s. A bancada usou Postgres 16 com pgvector, as migrações da Oficina a partir da revisão `ew1a2b3c4d5e` e as tabelas auxiliares de Agenda, Arquivos, conjuntos de dados, Cofre e gateway. A migração antiga de `connected_device` exige a tabela legada ao preparar um banco vazio, conforme `fai_20261206_47qg` no Zion. Os quatro testes dedicados ficam em [test_room_threads.py](../tests/crew/test_room_threads.py).

A suíte ampla do Core, com `python -m pytest -q --tb=short`, teve 8.759 aprovações, 25 falhas, 17 testes ignorados e uma falha esperada em 108,07 s. A repetição dos 25 casos em `6d07ecd`, a base de Etapas e Planejador, reproduziu as mesmas 25 falhas.

Para aplicar a F1, pausar os processos do Core que escrevem na Oficina, rodar `alembic upgrade th1a2b3c4d5e` e reiniciar os processos na revisão com a F1. A migração bloqueia as tabelas de salas, tarefas e etapas até concluir a transferência e validar as restrições. A medição foi feita em um banco descartável.

A F2 expõe as rotas de conversas e aceita `thread_id` nos envios, filtra as listagens e os controles do Planejador e implementa o protocolo de sessão, **Responder** e **Tirar dúvida**. A validação pelo Desktop e as medições por turno entram nas fases seguintes.

## F2 · Chat, Etapas e Planejador

17 de dezembro de 2026. Implementada na worktree da F1. A migração `th2b3c4d5e6f` acrescenta o registro ordenado das respostas, promoções e avisos. O Core usa duas posições ao confirmar a entrega. Uma acompanha as mensagens do usuário até a pergunta em execução. A outra acompanha as respostas dos bots na ordem em que chegaram. Assim, uma resposta atrasada ainda pode entrar no pacote seguinte, e uma pergunta que está na fila espera seu turno.

| Cenário | Resultado |
| --- | --- |
| Rotas da conversa | Criação, listagem e renomeação por sala. Sem seleção, as rotas legadas usam **Geral**. Tarefas, Etapas, histórico e controles do Planejador respeitam a conversa indicada. Cartões e chaves de envio de outra conversa são rejeitados. |
| Compactação durante novo envio | O contexto compactado preservou a mensagem enviada após o corte e excluiu a dúvida que ainda estava fora da conversa. A próxima entrega abriu sessão com o resumo e a mensagem posterior. |
| **A → B → A** e fila do bot | O host simulado recebeu sessões distintas para A e B. Voltando a A, recebeu o mesmo ID, pasta e sessão do Zion. Um segundo envio para o mesmo bot em A esperou, enquanto B iniciou. O parecer tardio de Codex entrou no pacote seguinte de Claude. |
| Base, perfil e sessão perdida | O pacote informou o SHA anterior e o atual sem abandonar a sessão. Alterar o perfil encerrou a sessão anterior. Uma falha na retomada gerou aviso na conversa e o turno seguinte abriu outra sessão. |
| **Responder** e **Tirar dúvida** | A citação veio do banco. O teste cobriu seleção pelo autor, seleção por menção, citação abreviada e texto inteiro após compactar. A dúvida usou um turno independente e apareceu no pacote seguinte exatamente uma vez após a promoção. |
| Compatibilidade do despacho | O Core só enviou a extensão de sessão quando a inspeção do host anunciou suporte. O formato anterior continuou funcionando quando o host omitiu a capacidade. |

A migração passou por aplicação, downgrade e reaplicação em PostgreSQL 16 descartável. A suíte `python -m pytest -q tests/crew --tb=short` passou com 119 testes em 22,33 s, incluindo os testes de API e do host simulado. [Casos do chat](../tests/crew/test_thread_chat.py) · [Casos do Planejador](../tests/crew/test_planner.py)

A suíte ampla contou 8.768 aprovações, 25 falhas, 17 testes ignorados e uma falha esperada em 101,50 s. Os 25 casos que falharam são os mesmos da F1.

### Contrato para a F3

- `crew.panel.inspect` anuncia `conversation_sessions: true` quando o host suporta todos os modos. O Core mantém o formato atual para hosts sem a capacidade.
- `crew.panel.start` recebe o pacote em `request` e a extensão em `step.conversation_session`. Em `open` e `resume`, a extensão identifica sessão, conversa, bot e atribuição de origem. A retomada também leva o ID do provedor, ID do Zion, modelo, pasta e SHA anterior disponíveis no Core. `approval.base_sha` traz o SHA confirmado no envio.
- A resposta `panel_answered` confirma o modo, o ID e a pasta em `result.conversation_session`, além dos campos existentes. Na retomada, os IDs do provedor e do Zion e a pasta devem permanecer. O registro do Zion continua vinculado à atribuição que abriu a sessão. Para a retomada perdida, o host pode devolver `lost`. Uma dúvida usa `mode: "aside"` e pode responder sem sessão do Zion.
- Mudanças no repositório selecionado ou no Mac exigem outra sessão. Caso as atualizações ultrapassem o teto do pacote, o Core registra um aviso e abre uma sessão com o histórico recente. O teto e os limites de histórico e citação ficam em `neo.toml`.
- A F3 liga o ACP real, lida com a pasta e sua limpeza após o encerramento e devolve as métricas por turno. A interface e o teste com o Desktop pareado são da F4.

## F3 · Sessão contínua no host

17 de dezembro de 2026. Bancada nativa no Mac com Claude Code e Codex reais, um repositório Git descartável e um servidor Zion local com dados descartáveis. O binário `control_fixture` exercitou os mesmos comandos do host que o Desktop encaminha.

- No cenário **A → B → A**, os dois provedores abriram outro ID e outra sessão Zion em B. Na volta a A, retomaram o ID do provedor e o ID do Zion originais no mesmo diretório. O bot recuperou o marcador de A, e o marcador de B ficou fora da resposta.
- A nova base removeu um arquivo e adicionou outro. O host exportou a árvore no mesmo caminho, informou o SHA anterior e o atual, e os bots leram o arquivo novo. O arquivo removido deixou de aparecer na cópia.
- A dúvida avulsa do Codex respondeu em outro ID de sessão. Ao remover o histórico ACP da sessão descartável de A, o host devolveu `lost`. O Zion manteve quatro sessões no total, duas por provedor.
- Encerrar as sessões removeu as cópias no Mac, inclusive o perfil de sessão do Codex. Repetir o encerramento devolveu a mesma confirmação. Enquanto o adaptador está ativo ou o Mac está offline, o Core mantém a limpeza pendente e tenta novamente.

| Provedor | Turno | Tempo no host | Entrada sem cache | Cache lido | Cache escrito | Saída | Custo reportado |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Claude | Abertura A | 1,780 s | 2 | 4.156 | 829 | 4 | USD 0,0075512 |
| Claude | Abertura B | 2,426 s | 2 | 4.156 | 831 | 4 | USD 0,0078555 |
| Claude | Retomada A após atualizar a base | 5,361 s | 8 | 14.912 | 899 | 324 | USD 0,0169235 |
| Codex | Abertura A | 3,930 s | 3.070 | 11.392 | 0 | 5 | — |
| Codex | Abertura B | 4,621 s | 3.051 | 11.392 | 0 | 5 | — |
| Codex | Retomada A após atualizar a base | 8,145 s | 6.214 | 29.954 | 0 | 110 | — |
| Codex | Dúvida avulsa | 4,367 s | 2.701 | 11.392 | 0 | 7 | — |

A amostra mede chamadas consecutivas. As retomadas incluíram uma leitura de arquivo e abarcam o custo dessa consulta. Nesse runtime, os recibos do Codex continham os tokens. A medição após o prazo do cache fica para o teste com o Desktop.

Na sala sintética `f3-conversas`, o Claude retomou `d3d7a2d4-cc21-467d-b10e-ca5c76c93ee2` com Zion `ses_20261217_bbmg`, da base `da15185af8c8a60fd7b5053ea58a7638106113dd` para `ae84d35eeaba8a65a39ddff76ad7f13fdaaddb18`. O Codex retomou `01a2859f-3915-7d73-b471-13be66ab03a2` com Zion `ses_20261217_bcmg`, dessa última base para `2eb35cd364dff98692cdf0d02583624e385c31b3`. O teste com Zion descartável também confirmou o identificador canônico `claude_code` usado ao validar a sessão original.

`cargo test --locked -p crew-host` teve 14 aprovações. A migração `th3c4d5e6f7a` foi aplicada, revertida e reaplicada em Postgres 16. A suíte da Oficina passou com 120 testes em 23,61 s. A suíte ampla teve 8.769 aprovações, 25 falhas, 17 testes ignorados e uma falha esperada em 105,80 s. A lista de falhas é a mesma da F2.

A interface da F4 vai exibir as conversas, os avisos de sessão e as dúvidas recolhíveis. A validação pelo Desktop pareado inclui sala migrada, alternância durante trabalho em execução e resposta nova na conversa de origem.

## F4 · Desktop e validação de ponta a ponta

17 de dezembro de 2026. A bancada abriu a interface completa da Oficina em uma janela Tauri com WebKit no Mac. O shell de teste carregou os comandos Rust `crew_request` e `channels` da worktree e usou um token de dispositivo pareado a um Core local. O Core enviou despachos pelo WebSocket de controle ao mesmo `crew-host` do Desktop, com Claude Code e Codex reais. PostgreSQL 16, Zion e o repositório de leitura eram descartáveis. `GET /api/v1/crew/status` sem a credencial retornou `401`.

A sala `d0376cd2-c173-4579-9d5d-c5cd58f2a59d` foi criada antes da migração, com um resumo, um corte de contexto, um turno (`f840bc5d-84d8-40a4-a20d-70e31827b8ab`) e uma etapa manual (`83e6ba27-2d7d-4503-a5dd-b7271ab33a3c`). O Desktop abriu **Geral** (`9f868592-b7bc-485b-9a26-0c8d78b83c8d`) com a pergunta, a resposta e a etapa. O teste criou **Refatorar a busca** (`7522ce36-7d66-47a2-a90c-daa0295fb4e7`) e **Investigar erro de login** (`8fb6a59f-95a8-4e2e-8006-bd879cf96de2`), com chat e Etapas vazios. A etapa manual inserida em B apareceu só em B.

O log HTTP registrou `201` e o `thread_id` selecionado nos envios da interface a `POST /api/v1/crew/rooms/{room_id}/chat`. O primeiro envio a A exibiu **Em andamento**, e o Desktop passou a B enquanto o host respondia. A ficou com **Resposta nova** até a resposta aparecer na volta a A. A promoção da dúvida avulsa registrou `200` na rota de promoção com o mesmo `thread_id`. A citação persistida veio do banco e apareceu acima do pedido enviado.

| Conversa | Turno | Tarefa | Tempo no host | Entrada sem cache | Cache lido | Cache escrito | Saída | Custo reportado |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | Claude · abertura | `78f6320b-fcf8-4743-9170-0744077b346f` | 2,671 s | 2 | 5.756 | 532 | 8 | USD 0,0055752 |
| B | Codex · abertura | `0efb522d-04d2-46eb-ae7b-9a7e3462ee8d` | 4,967 s | 3.269 | 11.392 | 0 | 8 | — |
| A | Claude · retomada citada | `eed419f1-0b61-4a06-b745-505d74cb9b3f` | 2,145 s | 4 | 5.756 | 779 | 15 | USD 0,0076992 |
| A | Claude · dúvida avulsa | `2eb4bafe-575c-4a33-be25-3d32f3302b6c` | 1,291 s | 2 | 4.156 | 1.383 | 10 | USD 0,0121032 |

A abertura e a retomada em A usaram `29bed3b4-5f38-4a7c-9857-f995ec3c749a` e `ses_20261217_ymzi`. B abriu `01a285b1-6671-75e0-8a51-2f7ab315f7d5` e `ses_20261217_34eg`. A dúvida abriu `9db25982-c991-4c6a-96bb-3f6aae3f3e30`. Na interface, medimos 7,916 s do envio de A até **Resposta nova** em B, com uma espera controlada de 4 s no despacho para garantir a troca durante execução. A resposta de Codex apareceu em 6,349 s, a retomada citada em 4,290 s e a dúvida foi respondida, recolhida e promovida em 6,571 s.

Depois de fechar e reabrir a janela nativa, a Oficina manteve B selecionada. A bancada moveu o histórico do perfil descartável do Codex de B e enviou outro turno pela interface. A tarefa `848f700b-533b-4255-ab95-ab8af997e808` registrou a perda e o Desktop exibiu o aviso em B. O próximo envio concluído (`a8e9e8bd-1006-4ce1-884b-0329edeb1d98`) abriu `01a285b4-fe74-7e30-a272-3bfbc7b6983f` e `ses_20261217_wtk9`. Excluir o histórico de B, pela confirmação do Desktop, devolveu `200` com o ID de B. A e Geral ainda exibiram suas respostas. A etapa manual de B (`9afd7086-cf46-4286-937e-04488f6bdca5`) permaneceu vinculada a B.

A suíte da Oficina cobre compactação isolada, comandos do Planejador e compatibilidade das submissões antigas. A regressão da F4 verifica que o seletor ignora as dúvidas avulsas até a promoção e deixa de sinalizar uma resposta que foi excluída. O registro desta verificação no Zion é `ses_20261217_gcps`.

Após 6 min 19 s desde a conclusão da retomada citada, uma nova mensagem em A recuperou o marcador e manteve o ID do Claude, o ID do Zion e a pasta. A tarefa `905b0ae9-0f65-4ee2-8086-cb1be0d63dfb` levou 3,568 s no host e 6,400 s até aparecer no Desktop. O recibo registrou 4 tokens de entrada sem cache, 6.535 lidos do cache, 251 escritos, 22 de saída e USD 0,003771. A retomada tardia ainda teve leitura de cache. A expiração efetiva permanece sem amostra.

`pytest -q tests/crew` passou os 121 testes em 35,67 s. `cargo test --locked -p crew-host` passou os 14 testes. `npm run build`, TypeScript e o ESLint dos arquivos alterados passaram.
