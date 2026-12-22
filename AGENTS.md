# Ambientes do Neo

| Objetivo | Onde agir | Comando no Mac |
|---|---|---|
| Desenvolver ou testar mudanças | Checkout `~/Neo/crew/dev/neo-develop`, branch `develop`, com Mutagen exclusivo do Core Dev | `~/.local/bin/neo-dev start` e `~/.local/bin/neo-desktop open-dev` |
| Abrir o Neo de uso diário | `/Applications/Neo Desktop.app`, app verde ligado ao Core de Produção atual | `~/.local/bin/neo-desktop open-prod` |
| Validar uma mudança com os dois apps abertos | Deixe o Desktop Dev em foco e use o Core Dev para testes | `~/.local/bin/neo-desktop open-both` |

- **Dev, azul.** HTTP/WebSocket `127.0.0.1:8001`, gRPC `127.0.0.1:50052`. Confirme `environment=development` em `/health`. Use `neo-dev status`, `stop` e `restart` para controlar esse Core. Role `neo_dev`, schemas `neo_dev` e `neo_data_dev`.
- **Produção, verde.** HTTP/WebSocket `127.0.0.1:8000`, gRPC `127.0.0.1:50051`. Até a primeira promoção da `main`, salvar no checkout `~/Documents/projects/neo` ainda pode recarregar o Core de Produção. Reserve esse checkout para operações de Produção e faça mudanças de desenvolvimento no checkout `develop`.
- **Neo Panel.** Use `http://127.0.0.1:5174` para desenvolver e testar com o Core Dev. O Panel de Produção fica em `http://127.0.0.1:5173`. Se o painel estiver parado, use os comandos de cada checkout descritos no runbook.
- Os perfis guardam dados, tokens do Neo e pareamento separadamente. As credenciais de inferência podem ser compartilhadas via configuração privada. Consulte `neo-core/docs/neo-operacao-dos-ambientes.md` no checkout Dev para operações e deploy.
