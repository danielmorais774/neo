# Oficina por mensagem · Fase 2

20/12/2026 · Executor comum da [proposta técnica](oficina-coordenacao-por-mensagem.md#entrada-gradual-e-aceite).

Uma sala com **Roteamento por mensagem** pode receber um pedido de correção no chat. Por exemplo, `@claude, corrija o CASO-01 no repositório da sala` ou `Peça ao @codex para corrigir o CASO-01 no repositório da sala e ao @claude para revisar`. O Core registra um acordo curto com o alvo autorizado, os critérios do ticket, os bots e a política de verificação. O repositório da sala precisa estar configurado. Na ausência de autorização, referência ou critérios suficientes, o cartão mostra a pendência e a Oficina não despacha escrita.

Um ticket pode ser indicado pelo ID no Zion ou por um identificador no começo do título, como `CASO-01: Recibo do teste`. O Core exige uma correspondência na sala e lê a seção **Critérios de aceite** do registro, com um item de lista por critério. Os critérios também podem constar dessa seção na mensagem do dono. O ticket informa o que conferir. A autorização para alterar o repositório vem do pedido autenticado.

O executor reaproveita as tentativas persistidas do Planejador. O implementador precisa do perfil **Dev local**. O revisor precisa de acesso ao repositório e de um ID diferente do implementador. O Mac grava o commit e verifica o SHA em uma cópia isolada. A revisão, quando pedida ou exigida pela sala, recebe o resultado da verificação para o mesmo commit. Se ela pedir ajustes, o novo SHA passa por nova verificação antes da próxima revisão. Uma correção simples termina ao aceitar a verificação. Se a sala permitir e o pedido não exigir testes, a falta de suíte aparece como **Sem suíte configurada**.

As instruções da skill Zion acompanham os bots autorizados. O Codex pode abrir a própria sessão. O host vincula a sessão do Claude à tentativa para limitar o checkpoint a esse ID. Quando disponíveis, a sessão e o checkpoint seguem para a próxima tentativa junto do ID do ticket. A ausência de checkpoint não substitui nem invalida o recibo Git ou o resultado da verificação.

## Verificação

O CASO-01 sintético passou pelas rotas reais do Core em Postgres 16 descartável, com o Zion e os recibos do Mac simulados. Os cenários cobrem correção simples, inspeção com ou sem suíte, Codex implementando e Claude revisando, autorrevisão recusada, critérios ausentes, transformação de um achado em ajuste, verificação do novo SHA, reenvio, espera por cota e reconciliação depois de perder a comunicação com o Mac. A régua de interpretação voltou a acertar 34 de 34 mensagens.

No Mac, os adaptadores reais concluíram a correção simples com Claude e a correção com Codex implementando e Claude revisando. O host gravou os commits, executou a suíte nos dois casos e conferiu que o parecer citava o mesmo SHA testado. O teste do perfil do Codex também confirmou que a escrita funciona no worktree e que o sandbox recusa escrita fora dele, alteração direta de `.git` e acesso à rede. O ensaio usou um repositório descartável com o ticket já resolvido e sem credenciais do Zion.

Passaram 160 testes do Core, 29 testes do host e a checagem TypeScript do Desktop. Em três chamadas adicionais ao Gemini, os dois pedidos com alvo explícito autorizaram a correção e uma menção ao bot homônimo, sem alvo de edição explícito, não autorizou escrita.

Para repetir os testes do host no Mac, a partir de `neo-desktop-tauri/src-tauri`:

```sh
cargo test --locked -p crew-host
NEO_OFICINA_TEST_HOST_CONFIG=/caminho/para/host.json \
  cargo test --locked -p crew-host room_correction_with_live_adapters -- --ignored
```
