# Oficina · U0 · Contrato do Workspace

## 19/12/2026

O merge `dd6838f` chegou ao checkout `local/contabo-sync` pelo fluxo do Mutagen. O Core permaneceu saudável e o Alembic em `dc1a2b3c4d5e`. No Desktop reiniciado, o Relator respondeu na sala Planejador — teste. A carta da etapa foi aprovada, a revisão 2 foi salva e comparada com a primeira. A tela bloqueou a aprovação final enquanto faltavam os pareceres obrigatórios. A etapa descartável foi cancelada e a tela Permissões do Relator abriu.

A U0 foi implementada em `oficina/workspace-permissoes`, derivada de `main`. Os candidatos vêm do Zion para salas Git que já usaram um repositório ou têm um padrão. A confirmação cria o vínculo individual. O mesmo UUID pode ser vinculado em mais de uma sala. O Mac valida a origem no cadastro Git local e grava um registro privado por UUID, associado ao dispositivo e ao diretório canônico.

### Verificação em bancada

- Postgres 16 descartável. Upgrade e downgrade entre `dc1a2b3c4d5e` e `wp1a2b3c4d5e` concluídos. O Alembic tem um head.
- Testes de chat e do guard: 16 aprovados em 3,89 s. O despacho com `repo` singular conserva o payload legado. O teste de integração confirmou o vínculo manual, o alias sem distinção de caixa, o compartilhamento entre salas e a rejeição de revisão antiga.
- `crew-host`: 24 testes aprovados. O host confirmou a origem pelo UUID, recusou disponibilidade em outro dispositivo ou após a troca do diretório e manteve o arquivo em modo `0600`.
