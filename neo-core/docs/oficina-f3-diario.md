# Oficina · F3 · Codex e revisão de entregas

14/12/2026. Plano Zion `pln_20261214_3ana`. Implementação local nas branches `oficina/f3` (Neo) e `oficina/domain-scope` (Zion).

O Core usa uma atribuição por etapa. A conclusão de uma etapa e o enfileiramento da seguinte ocorrem na mesma transação. A aprovação da corrida fixa o repositório, o branch de destino, a base, os perfis e o limite de ajustes. O host apresenta ao revisor o worktree limpo no SHA entregue. O Codex recebe somente o token Zion de leitura do domínio e usa um perfil derivado de `:read-only`. O host vincula a sessão ao checkpoint do coder por `session_resume(mode="review")` e grava o checkpoint da revisão após validar a resposta. Uma resposta fora do contrato recebe uma única oportunidade de correção.

O cartão libera **Trazer branch** após um veredito `approve` para o SHA entregue. A ação pede confirmação e verifica novamente o SHA, a base, o branch de destino e o checkout. O host testa o merge com `git merge-tree` antes de integrar o SHA com `--no-ff`.

## Verificação no Mac

- O Core, o Zion, o host ACP e o cartão Tauri executaram a correção dos R$ 80 numa cópia descartável do Forno Azul, sem Docker ou microVM. O Claude entregou a correção da regra. O Codex solicitou o teste de fronteira. O Claude o adicionou e o Codex aprovou o novo SHA. O cartão confirmou o merge de `ab8dea9e21cda1426de30f3f7f7aabef3857de9b` em `3788e4456ff60e1e12ad140e4133e2122709a18b`. Os 22 testes passaram no snapshot do SHA revisado.
- Uma segunda verificação pela API confirmou o bloqueio de SHA incorreto e de base alterada, além da repetição do pedido de merge sem nova integração. O teste Rust criou duas alterações conflitantes e conferiu que o checkout de destino ficou limpo após a recusa.
- Os testes do Core cobrem o formato estrito do JSON e o limite de ajustes. O ensaio do perfil nativo gerado pelo host confirmou leitura do worktree e bloqueio de escrita no worktree e no checkout. O perfil também bloqueou a leitura do canário privado e impediu merge e push em repositórios de teste.
- Passaram 56 testes da Oficina e do cliente Zion no Core com PostgreSQL 16.12 descartável, 100 testes do Zion e o teste de preflight do host Rust. TypeScript e lint dos arquivos de interface também passaram. Evidências em `~/Neo/crew/f3-lab.DeTWeI/`: `native-desktop-result.json`, `native-review-result.json` e `native-sandbox-proof.json`.

## Instalação

A F3 usa as migrations da F1 e F2. Para habilitar a receita na instalação, use a versão do Zion com revisão no escopo de domínio. Configure o runtime no arquivo privado `host.json` do Mac. A entrada `reviewers.codex` recebe os caminhos absolutos `binary`, `adapter` e `profile`. Use o adaptador fixado no descritor e um perfil dedicado privado com `auth.json` no modo 0600. O host usa uma cópia em diretório privado por corrida, gera o `config.toml` do sandbox e remove a cópia da credencial ao terminar.

Cadastre também o digest do token `read` do domínio no Zion e guarde o token no arquivo privado `zion-read-tokens/<domínio>` do host. O token de escrita continua em `zion-tokens/<domínio>`. A aplicação das migrations e a configuração da instalação cotidiana continuam pendentes.
