# Operar o Neo em Dev e Produção

| Tarefa | Comando no Mac |
|---|---|
| Subir o Core de desenvolvimento | `~/.local/bin/neo-dev start` |
| Abrir o Desktop Dev azul | `~/.local/bin/neo-desktop open-dev` |
| Abrir o Desktop instalado verde | `~/.local/bin/neo-desktop open-prod` |
| Abrir os dois para validar uma mudança | `~/.local/bin/neo-desktop open-both` |

O [AGENTS.md](../../AGENTS.md) tem o mapa rápido para os agentes nos checkouts.

## Neo Panel

| Perfil | URL no Mac | Core | Comando dentro de `neo-panel` |
|---|---|---|---|
| Produção, no checkout atual `~/Documents/projects/neo` | `http://127.0.0.1:5173` | `8000` | `npm run dev -- --host 127.0.0.1 --port 5173 --strictPort` |
| Dev, no checkout `~/Neo/crew/dev/neo-develop` | `http://127.0.0.1:5174` | `8001` | `npm run dev:isolated` |

O Panel Dev identifica o perfil na aba e no login. Os dois endereços têm sessões independentes. O Panel de Produção mantém os controles de voz, sirene e Neo Vision locais. Os dois servidores do painel rodam no Mac via Vite.

## Desenvolvimento

Edite o checkout `~/Neo/crew/dev/neo-develop` no Mac. A sessão Mutagen `neo-core-dev` envia a pasta `neo-core` para o checkout Dev da Contabo e o Uvicorn recarrega ao salvar. Os arquivos de credenciais ficam em `~/.config/neo/core-dev` em cada máquina. O projeto Compose Dev fica nesse diretório na VPS.

```sh
docker/neo-core-dev/neo-dev status
docker/neo-core-dev/neo-dev stop
docker/neo-core-dev/neo-dev start
docker/neo-core-dev/neo-dev restart
```

O túnel do Mac atende HTTP e WebSocket em `127.0.0.1:8001` e gRPC em `127.0.0.1:50052`. O `/health` deve retornar `environment=development`. As migrations usam a role `neo_dev`, a revisão em `neo_dev.alembic_version` e o schema `neo_data_dev` para os cadastros. Se a infraestrutura de dados for recriada, reconecte `neo-postgres` e `neo-mongo` à rede Docker `neo_dev_data` antes de iniciar o Core Dev.

Os dois Cores podem usar as mesmas chaves dos provedores de modelo. O Dev recebe sua configuração de inferência pelo `core.env` privado na VPS. Em uma rotação, atualize a credencial nos dois ambientes. As credenciais de banco, sessão, pareamento e integrações seguem vinculadas a cada ambiente.

Para gerar o app estável no Mac, rode `npm run app:stable` em `neo-desktop-tauri` a partir do commit aprovado e copie o `.app` resultante para `/Applications`. O Dev usa seu próprio pareamento e as portas Dev. A voz e a ponte da extensão ficam com o estável por padrão.

## Primeira promoção

Antes de ativar o deploy automático, selecione um SHA aprovado que inclua a revisão Alembic do banco em uso e teste a imagem com os schemas Dev. Tire um `pg_dump -Fc` atual, guarde o arquivo fora da VPS e da pasta sincronizada, e ensaie a restauração com `pg_restore --exit-on-error --single-transaction` em PostgreSQL compatível e isolado.

Na VPS, instale `docker/neo-core-prod/compose.yml` e `receive-release` em um diretório dedicado fora do Mutagen. Prepare `core.env` com as variáveis de Produção e `overrides.toml` com os ajustes privados. O Core aplica esse TOML sobre os ajustes versionados, permitindo que novas versões atualizem os padrões sem expor dados de instalação. Confirme a rede, os volumes e as portas preservados pelo Compose. Prepare a imagem validada de retorno antes de substituir o Core atual. Promova em uma janela curta e grave o SHA e o ID da imagem em `current-release` depois de confirmar HTTP e gRPC.

Configure os segredos `NEO_PRODUCTION_SSH_TARGET`, `NEO_PRODUCTION_SSH_KEY` e `NEO_PRODUCTION_KNOWN_HOSTS` no ambiente GitHub `neo-production` e permita apenas a branch `main`. A chave da automação deve usar um comando SSH restrito ao `receive-release` no diretório de Produção. Um push na `main` dispara o workflow que testa, envia e implanta a imagem do SHA publicado. Para repetir a entrega, execute **Neo Core Production** com a ref `main`. Teste cada migration com o binário anterior antes de aprovar a promoção. Quando o código anterior precisar da estrutura antiga, prepare o procedimento de recuperação de dados antes do deploy.
