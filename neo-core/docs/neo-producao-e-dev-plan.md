# Neo em Produção e Dev

Dois contêineres do Neo Core na mesma VPS e dois apps no Mac. O Neo de uso diário recebe código promovido pela `main`. O Neo de desenvolvimento acompanha o checkout local pelo Mutagen e pode ser reiniciado sem interromper o de uso diário. Os dois usam o PostgreSQL já instalado, com dados e permissões separados.

| | Produção | Dev |
|---|---|---|
| Código do Core | Imagem versionada pelo SHA publicado em `origin/main` | Checkout local da `develop`, sincronizado para a VPS ao salvar |
| Core e portas no Mac | `neo-core` · HTTP/WebSocket `8000` · gRPC `50051` | `neo-core-dev` · HTTP/WebSocket `8001` · gRPC `50052` |
| PostgreSQL `neodb` | Schemas atuais `public` e `neo_data` | `neo_dev` e `neo_data_dev` |
| Desktop | **Neo Desktop**, verde, `.app` instalado | **Neo Desktop Dev**, azul, `tauri dev` |

## Ponto de partida

- O Compose atual monta o checkout da VPS em `/app` e inicia o Core com `--reload`. O Mutagen sincroniza `Documents/projects` entre Mac e VPS. O checkout sincronizado está em `local/contabo-sync`, e a `main` local fica em outro worktree. O GitHub já tem `main`, e a consulta ao remoto não encontrou `develop`. Antes de ativar o deploy, reconciliar a `main` local, a remota e o código estável em uso. [Compose atual](../../docker-compose.yml) · [Entrypoint](../entrypoint-dev.sh)
- Na conferência somente leitura de 21/12, o Core estava saudável. O `neodb` tinha 160 MB, 100 tabelas em `public`, 7 em `neo_data` e revisão Alembic `wp3c4d5e6f7a`. As portas `8001` e `50052` estavam livres na VPS e já aparecem no perfil `pks-test`. Reservá-las ao Dev ou remapear esse perfil se ele for usado em paralelo. [Configuração do túnel atual](wireguard-mac-vps.md)
- A VPS tinha 3,8 GiB de RAM disponível, 1,6 GiB de swap em uso e 16 GiB livres em disco. O Core usava cerca de 587 MiB naquele instantâneo. Começar com um único processo Dev, pool de banco menor e limites de CPU e memória ajustados após um teste com os dois Cores ativos. Fazer os builds de Produção no CI.

## F1 · Preparar o banco Dev

1. Tirar um backup fresco do `neodb` e verificar a restauração em uma instância temporária fora de Produção. O último levantamento do Zion registrou ausência de backup periódico (`fai_20261216_qwmr`). Registrar a revisão Alembic da cópia usada para montar o Dev.
2. No mesmo `neodb`, montar `neo_dev` a partir da estrutura de `public` e `neo_data_dev` a partir da estrutura de `neo_data`. Preservar chaves, índices, sequências e referências entre os schemas Dev. Preparar uma amostra pequena de dados fictícios ou desidentificados para testar login, conversa e cadastro. Criar usuário e dispositivo de teste no Dev. Excluir da carga credenciais, sessões, pareamentos, agendamentos reais e referências a arquivos reais.
3. Usar uma role Dev separada, sem vínculo com a role de Produção. Configurar o schema principal nas conexões síncronas, assíncronas e do Alembic. Parametrizar `neo_data` nos cadastros e nas migrations. Manter `alembic_version` própria em `neo_dev`. Reutilizar as extensões já instaladas em `public`, como `vector`, `pg_trgm` e `pgcrypto`. Testar efetivamente as permissões da role Dev sobre tabelas, sequências e rotinas da aplicação em Produção, inclusive os privilégios concedidos a `PUBLIC`.
4. Reproduzir uma migration no Dev e conferir o destino das tabelas e da revisão antes de conectar o Core. Criar e editar um cadastro de teste para provar que tanto o registro quanto a tabela física ficam nos schemas Dev. [Configuração do Alembic](../alembic/env.py) · [DDL dos cadastros](../core/datasets/ddl.py)

## F2 · Subir o Neo Core Dev

1. Criar `develop` a partir da linha de desenvolvimento reconciliada e usá-la no checkout que o Mutagen já sincroniza. Preservar o trabalho local durante a troca de branch. Salvar arquivo continua disparando reload no Dev, inclusive antes de commit ou push. O push da `develop` serve para registrar e compartilhar mudanças.
2. Subir `neo-core-dev` com montagem do código sincronizado, `.env` e volumes próprios. Reaproveitar o servidor Mongo com um banco separado para os logs e eventos Dev. Manter `.env` e arquivos de estado de cada ambiente em caminhos fora da sincronização de código.
3. Desligar no Dev os jobs e integrações com efeitos reais, como WhatsApp, push e agenda. Usar configurações de teste para as integrações que precisarem ser exercitadas. Começar com File Store e workspace separados e sem acesso ao Docker socket do host pelo Core Dev. Conferir também os callbacks dos serviços auxiliares antes de conectá-los ao Dev.
4. Levar `8001` e `50052` ao Mac pelo mesmo caminho privado de WireGuard e redirecionamento local. Criar `neo-dev start`, `stop`, `restart` e `status` para atuar só no serviço `neo-core-dev`. Verificar que reiniciar o Dev no meio de um chat de Produção mantém o chat funcionando.

## F3 · Fixar o Neo Core de Produção

1. Revisar e aprovar o SHA inicial que contém as migrations compatíveis com o banco atual e as funcionalidades já em uso. Criar um workflow do GitHub que, a cada atualização de `origin/main`, rode os testes, publique a imagem pelo SHA e implante o digest correspondente na VPS. A receita de Produção fica fora da árvore do Mutagen. Promover para `main` por PR revisado.
2. Executar a imagem de Produção sem bind mount do código e sem `--reload`. Manter o nome `neo-core`, as portas, os volumes e os clientes atuais. Ensaiar a imagem com dados Dev. Fazer a primeira troca numa janela curta, com apenas um Core de Produção ativo e com as integrações reais ligadas a ele.
3. Aplicar migrations de Produção como etapa explícita do deploy. Validar `/health`, HTTP/WebSocket e uma conversa gRPC. Registrar SHA e revisão Alembic. Guardar a imagem anterior para retorno rápido e validar compatibilidade da migration com ela. Se a migration exigir retorno de dados, seguir o procedimento de recuperação ensaiado antes da promoção.

## F4 · Instalar e abrir os dois Desktops

- **Neo Desktop** mantém o verde e o ID `com.neo.desktop`. Gerar um `.app` de um commit aprovado da `main`, instalar em `/Applications` e atualizar sob demanda. Como o Desktop e o Core são atualizados em momentos diferentes, testar cada promoção do Core com a versão do Desktop estável que já está instalada.
- **Neo Desktop Dev** usa `tauri dev` com configuração Tauri própria, nome visível, ID `com.neo.desktop.dev` e o azul aplicado aos acentos do tema atual. Usar `Neo Desktop Dev` no título e na bandeja para distinguir os apps mesmo sem cor. Separar configurações, tokens, pareamento e dados locais. Reservar para Produção a voz global e a ponte da extensão por padrão. Para exercitar esses recursos no Dev, usar atalhos e portas próprios. [Configuração Tauri](../../neo-desktop-tauri/src-tauri/tauri.conf.json) · [Temas](../../neo-desktop-tauri/src/styles/themes.css)
- Configurar HTTP/WebSocket e gRPC separadamente por perfil. O app instalado usa `8000` e `50051`. O Dev usa `8001` e `50052` e informa quando seu Core estiver indisponível. Validar a identidade do ambiente antes do pareamento ou envio de mensagens.
- Criar `neo-desktop open-both` para abrir o app instalado e iniciar o Dev se estiver fechado. Se já estiverem abertos, reaproveitar os processos. Quando Daniel pedir para abrir o Neo ou validar uma mudança, abrir os dois e colocar o Dev em foco para a validação.

## F5 · Conferir a separação de ponta a ponta

- Abrir os dois Desktops. Enviar uma mensagem em cada um e confirmar que cada histórico fica no ambiente correspondente. Repetir com um cadastro de teste no Dev.
- Alterar um arquivo no Mac e observar o reload no Dev. Fechar e reabrir o app Dev e parar e iniciar `neo-core-dev` durante um chat de Produção. Conferir a continuidade do chat, o SHA de Produção e os dados dos dois ambientes.
- Promover uma mudança pequena pela `main`, verificar o novo SHA em Produção e testar o retorno para a imagem anterior. Confirmar que a atualização do Core preserva o chat do Desktop estável já instalado.
