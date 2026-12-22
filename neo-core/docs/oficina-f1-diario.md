# Oficina · F1 · Diário de implementação

14/12/2026. Branch local de desenvolvimento oficina/f1. Plano Zion pln_20261214_3ana.

A Oficina ganhou tabelas Postgres, API para salas, elenco, contas e propostas, painel do Zion e abas no Desktop. As salas automáticas dependem das raízes Git confirmadas pelo Mac. O Mac consulta apenas versão, login e Git. As tarefas da F1 são propostas, sem atribuição ou despacho.

A flag [crew].enabled vem desligada. Em instalação com várias contas, [crew].owner_username identifica a conta dona da memória particular do Zion. A migration cr1a2b3c4d5e está pronta para aplicação por Daniel.

## Verificações locais

- PostgreSQL nativo 16.12 descartável, com a revisão anterior registrada em Alembic. Upgrade, downgrade e novo upgrade passaram. O ChannelStore da revisão anterior preservou os canais da fixture e seus IDs após o upgrade.
- Testes da Oficina e do cliente Zion com 42 casos aprovados. Os casos da Oficina cobrem duas sincronizações paralelas, isolamento entre contas, rejeição de grafo cíclico e pedido externo, cadastro de sala por domínio, repetição de POST, flag desligada e indisponibilidade do Zion. Nenhuma atribuição foi criada para a proposta.
- TypeScript e Cargo em modo de desenvolvimento passaram. O build emitiu avisos dos auxiliares nativos de notch, notificações e imagem. O teste de roteamento de canais com data fixa, registrado em fai_20261209_t6fz, também falhou no checkout de base.
- Playwright headless com respostas do Tauri simuladas. A Oficina exibiu sala, plano, falha, sessão parada, versão de agente e proposta. A aba escolhida persistiu após recarregar. Com a flag desligada, o Neo ficou idêntico pixel a pixel em 560 × 820 e 1280 × 820. Evidência local em ~/Neo/crew/f1-verificacao.BT51vY.
- No Mac, as sondagens dos executáveis confirmaram Claude Code 2.1.346 e Codex 0.177.4 com login. O cadastro ativo do domínio neo passou a incluir neo-browser e neo-vision pelos caminhos locais, sem remote.

## Verificação integrada no Mac

O teste usou a interface do Desktop numa janela Tauri nativa isolada, os comandos Rust da Oficina, as rotas reais do Core com autenticação de aparelho e PostgreSQL 16.12 descartável. O leitor Zion rodou no Mac em loopback, em modo somente leitura, sobre a réplica dos registros reais.

- A janela criou sozinha as salas Argus, Forno Azul, Neo e Zion. O domínio Neo apresentou os três repositórios cadastrados.
- O painel Neo mostrou oito planos, oito falhas abertas e oito sessões paradas. O Mac confirmou versão e login de Claude Code 2.1.346 e Codex 0.177.4.
- Uma proposta enviada pela interface apareceu como proposta no Desktop e ficou em proposed no Postgres. As tabelas de atribuições, eventos e pedidos ficaram vazias.
- A API recusou credenciais ausentes ou inválidas e também um aparelho pareado à outra conta de teste.

A evidência resumida está em ~/Neo/crew/f1-integracao.BWZQGd/verification-summary.json. A migration foi aplicada ao banco descartável. A aplicação na instalação e a liberação da aba para uso cotidiano continuam pendentes.

## Repetir os testes da API

Use um banco descartável na revisão anterior e execute o Alembic na pasta neo-core. O endereço síncrono do banco entra em DATABASE_URL_SYNC. Para os testes, CREW_F1_TEST_DSN recebe o DSN do mesmo banco com o driver asyncpg.

    alembic upgrade head
    python -m pytest -q tests/crew tests/zion
