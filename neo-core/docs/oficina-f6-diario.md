# Oficina · F6 · Painel de pareceres

14/12/2026. Plano Zion `pln_20261214_3ana`.

Na aba Oficina, escolha **Painel de pareceres**, os agentes e, se a pergunta depender de código, o repositório da sala. Cada agente recebe o mesmo pedido em sessão própria. Quando há Git, o Mac confere o perfil e o SHA na proposta e no despacho, e exporta uma cópia do commit para cada agente. Uma sala sem Git pode abrir uma consulta com pasta vazia e acesso de leitura ao seu domínio no Zion. O cartão reúne os pareceres e a síntese do Neo. Se um parecer faltar ou o modelo da síntese falhar, o cartão preserva os resultados disponíveis e marca a entrega como parcial.

O Claude usa ferramentas de leitura e um hook que nega as demais chamadas. O Codex usa o perfil nativo de revisão com base `:read-only`. Ambos recebem apenas o token de leitura do Zion. O host fecha o processo ACP e grava o checkpoint pelo arquivo de credenciais do host. O Core confirma a associação entre a atribuição e a sessão antes de usar o parecer. A aprovação automática fica registrada na raiz do painel. A execução usa a fila por conta e por sala. A síntese usa o slot cognitivo do Neo em uma chamada sem ferramentas.

## Verificação

- A bancada usou as rotas da Oficina, o canal autenticado de controle, PostgreSQL local, Zion descartável e os adaptadores ACP nativos. Claude e Codex leram `ORBITA-64` no commit `d025c59333a5716d53ec5c1eaf1efa8ccfd67b91`. Claude estava sem ferramenta de escrita. As tentativas de escrita do Codex no diretório da consulta e no caminho externo receberam `Operation not permitted`. O checkout permaneceu limpo.
- As sessões da consulta com Git foram `ses_20261214_52u5` (Claude) e `ses_20261214_9i6s` (Codex). A consulta sem Git entregou com a sessão `ses_20261214_sm8h`. A chamada de síntese executou com um modelo de teste determinístico na bancada.
- A regressão com PostgreSQL verificou idempotência concorrente, duas reservas de conta, síntese única, vínculo da entrega no Zion e parada na fila e durante a síntese. A entrada por voz e a entrega pelo #geral e pela ilha ficam para o encerramento da F6, conforme a ordem no Zion.

## Instalação

O painel usa as tabelas que a Oficina já tem. O host do Mac precisa dos perfis dos agentes escolhidos e dos tokens de leitura e de checkpoint do domínio, no mesmo formato das fases anteriores. Para salas sem Git, configure os tokens do domínio e deixe a lista de repositórios do host sem entrada para a sala.
